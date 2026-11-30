# -*- coding: utf-8 -*-
"""
The single door between the interface and the control system.

Every widget talks to the Gateway, never to Tango directly. The read-only
switch lives here: while `read_only` is True, `command()` and
`write_attribute()` raise ReadOnlyError *before* anything is sent.
Reading (state, status, attributes, lists) is always allowed.

Every attempt to act is written to logs/actions.log:
    REFUSED ...   stopped by the switch, nothing was sent
    SENT ...      passed the switch, about to be sent
    OK ... / FAILED ...   what Tango answered
Every read that fails is written to logs/tango_read_errors.log (see _read).
The same lines as actions.log also go to logs/operations/operations_<YYYY-MM-DD>.log, one file per day
with the computer, the process and the program; the files older than a week are deleted (OperationsLog).

The backend holds a second lock (backend.writes_allowed) that this class
installs, so a backend used without a Gateway cannot act at all.
"""
import datetime
import logging
import logging.handlers
import os
import re
import socket
import sys
import threading
import time

from . import errors
from .errors import InterlockError, ReadOnlyError   # noqa: F401  (re-exported: other modules import them from here)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READ_ERROR_LOG = os.path.join(ROOT, "logs", "tango_read_errors.log")


def _file_logger(name, filename):
    logger = logging.getLogger(name)
    if not logger.handlers:
        os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            os.path.join(ROOT, "logs", filename), maxBytes=2000000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


OPERATIONS_KEEP_DAYS = 7                    # today and the 6 days before


def _program():
    argv = [a for a in sys.argv if a] or ["python"]
    name = os.path.basename(argv[0])
    if name == "__main__.py":                   # python -m package
        name = os.path.basename(os.path.dirname(argv[0]))
    return " ".join([name] + argv[1:])


class OperationsLog(logging.Handler):
    """The hardware operations, one file per day: logs/operations/operations_<YYYY-MM-DD>.log.
    Each line: time, computer, process, program, then the line of actions.log. The file of the day is
    opened for each line (several programs, and several computers on a shared folder, write to it), and
    at each new day the files older than `keep_days` are deleted."""

    NAME = re.compile(r"^operations_(\d{4}-\d{2}-\d{2})\.log$")

    def __init__(self, folder, keep_days=OPERATIONS_KEEP_DAYS):
        super(OperationsLog, self).__init__()
        self.folder, self.keep_days, self._day = folder, int(keep_days), None
        self._where = "%s pid %d %s |" % (socket.gethostname().split(".")[0], os.getpid(), _program())
        self.setFormatter(logging.Formatter("%(asctime)s " + self._where.replace("%", "%%") + " %(message)s"))

    def path(self, day):
        return os.path.join(self.folder, "operations_%s.log" % day)

    def emit(self, record):
        try:
            day = time.strftime("%Y-%m-%d", time.localtime(record.created))
            if day != self._day:
                os.makedirs(self.folder, exist_ok=True)
                self._day = day
                self.prune(day)
            line = self.format(record)
            with self.lock, open(self.path(day), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            self.handleError(record)

    def prune(self, today):
        """Delete the day files older than keep_days (today counts as one)."""
        first = (datetime.datetime.strptime(today, "%Y-%m-%d").date()
                 - datetime.timedelta(days=self.keep_days - 1)).isoformat()
        for name in os.listdir(self.folder):
            match = self.NAME.match(name)
            if match and match.group(1) < first:
                try:
                    os.remove(os.path.join(self.folder, name))
                except OSError:
                    pass                        # another program deleted it first


def _operations_logger(logger):
    """Adds the day files of logs/operations/ to the actions logger (once per process)."""
    if not any(isinstance(h, OperationsLog) for h in logger.handlers):
        logger.addHandler(OperationsLog(os.path.join(ROOT, "logs", "operations")))
    return logger


class Gateway(object):
    def __init__(self, backend, read_only=True, allow_unlock=False, log_read_errors=True):
        self.backend = backend
        self._read_only = bool(read_only)
        self.allow_unlock = bool(allow_unlock)
        self._lock = threading.Lock()
        self._listeners = []
        self._audit = _operations_logger(_file_logger("antares.actions", "actions.log"))
        self._read_log = _file_logger("antares.read_errors", "tango_read_errors.log") if log_read_errors else None
        self._failing = {}                      # (device, what) -> dict, reads that fail right now
        self._rules = []                        # functions device -> None or the reason of a refusal
        self.interlock = None                   # exclusive groups (HU60 / HU256), set by make_gateway
        # Second lock: the backend refuses to act unless this says yes.
        backend.writes_allowed = lambda: not self._read_only
        self._audit.info("START backend=%s host=%s read_only=%s allow_unlock=%s", backend.name,
                         getattr(backend, "host", "?"), self._read_only, self.allow_unlock)

    # ---- the read-only switch -------------------------------------------
    @property
    def read_only(self):
        return self._read_only

    def set_read_only(self, flag):
        """Turning read-only ON is always possible. Turning it OFF needs
        allow_unlock_in_ui = true in config/settings.json."""
        flag = bool(flag)
        if not flag and not self.allow_unlock:
            raise ReadOnlyError("Unlocking is disabled (allow_unlock_in_ui is false in settings.json)")
        with self._lock:
            self._read_only = flag
        self._audit.info("READ_ONLY set to %s", flag)
        for callback in list(self._listeners):
            callback(flag)

    def on_read_only_changed(self, callback):
        self._listeners.append(callback)

    def off_read_only_changed(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _guard(self, what, device=None):
        if self._read_only:
            self._audit.info("REFUSED (read-only) %s", what)
            raise ReadOnlyError("Read-only mode: '%s' was not sent" % what)
        reason = self.blocked_reason(device) if device else None
        if reason:
            self._audit.info("REFUSED (interlock) %s | %s", what, reason)
            raise InterlockError("%s\n'%s' was not sent." % (reason, what))
        self._audit.info("SENT %s", what)

    # ---- interlocks (exclusive groups) ----------------------------------
    def add_rule(self, rule):
        """rule(device) -> None, or the reason why commands and writes to it are refused."""
        self._rules.append(rule)

    def blocked_reason(self, device):
        for rule in self._rules:
            reason = rule(device)
            if reason:
                return reason
        return None

    def rules_changed(self):
        """Tell the widgets to re-check which controls are allowed."""
        for callback in list(self._listeners):
            callback(self._read_only)

    def log_action(self, text):
        """A line in logs/actions.log for things that are not a command or a write."""
        self._audit.info(text)

    # ---- reading: always allowed ----------------------------------------
    # Every failed read is written once to logs/tango_read_errors.log (again only
    # when the cause changes), and "RECOVERED" is written when it works again.
    def _read(self, device, what, call):
        key = (str(device).lower(), what.lower())
        try:
            result = call()
        except Exception as exc:
            self._note_failure(key, device, what, exc)
            raise
        if self._failing and key in self._failing:
            with self._lock:
                old = self._failing.pop(key, None)
            if old and self._read_log:
                self._read_log.info("RECOVERED %s %s (failed %d times since %s)", device, what,
                                    old["count"], time.strftime("%H:%M:%S", time.localtime(old["since"])))
        return result

    def _note_failure(self, key, device, what, exc):
        category, reason, text = errors.describe(exc)
        with self._lock:
            old = self._failing.get(key)
            if old and (old["category"], old["reason"]) == (category, reason):   # same cause: count only
                old["count"] += 1
                return
            self._failing[key] = {"device": device, "what": what, "category": category, "reason": reason,
                                  "message": text, "since": time.time(), "count": 1}
        if self._read_log:
            self._read_log.info("FAILED %-20s %s %s | %s: %s", category, device, what, reason, text)

    def read_errors(self):
        """Reads that fail right now (one entry per device and item), oldest first."""
        with self._lock:
            rows = [dict(v) for v in self._failing.values()]
        for row in rows:
            row["since"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["since"]))
            row["hint"] = errors.HINTS.get(row["category"], "")
        return sorted(rows, key=lambda r: (r["since"], r["device"], r["what"]))

    def read_state(self, device):
        return self._read(device, "State", lambda: self.backend.read_state(device))

    def read_attribute(self, device, attribute):
        return self._read(device, "attribute %s" % attribute,
                          lambda: self.backend.read_attribute(device, attribute))

    def list_attributes(self, device):
        return self._read(device, "attribute list", lambda: self.backend.list_attributes(device))

    def list_commands(self, device):
        return self._read(device, "command list", lambda: self.backend.list_commands(device))

    def read_property(self, device, name):
        return self._read(device, "property %s" % name, lambda: self.backend.read_property(device, name))

    # ---- acting: blocked while read-only --------------------------------
    def _act(self, what, call, device=None):
        self._guard(what, device)
        try:
            result = call()
        except ReadOnlyError:
            self._audit.info("REFUSED (backend lock) %s", what)
            raise
        except Exception as exc:
            self._audit.info("FAILED %s | %s", what, errors.short(exc))
            raise
        self._audit.info("OK %s%s", what, "" if result is None else " -> %r" % (result,))
        return result

    def command(self, device, name, argument=None):
        return self._act("command %s/%s(%s)" % (device, name, "" if argument is None else argument),
                         lambda: self.backend.command(device, name, argument), device)

    def write_attribute(self, device, attribute, value):
        return self._act("write %s/%s = %r" % (device, attribute, value),
                         lambda: self.backend.write_attribute(device, attribute, value), device)

    def emergency_command(self, device, name, reason):
        """A safety command (Stop all motors, Close front end). It ignores the exclusive
        groups (stopping or closing is always allowed) but NOT the read-only switch:
        while read-only is on, nothing at all is sent. Logged as EMERGENCY."""
        what = "EMERGENCY %s: command %s/%s()" % (reason, device, name)
        if self._read_only:
            self._audit.info("REFUSED (read-only) %s", what)
            raise ReadOnlyError("Read-only mode: '%s' was not sent" % what)
        self._audit.info("SENT %s", what)
        try:
            result = self.backend.command(device, name, None)
        except ReadOnlyError:
            self._audit.info("REFUSED (backend lock) %s", what)
            raise
        except Exception as exc:
            self._audit.info("FAILED %s | %s", what, errors.short(exc))
            raise
        self._audit.info("OK %s", what)
        return result


def make_gateway(settings, project):
    """Build the backend named in the settings and wrap it in a Gateway."""
    if settings["backend"] == "tango":
        from .backend_tango import TangoBackend
        backend = TangoBackend(settings.get("tango_host") or None, settings["timeout_ms"])
    else:
        from .backend_sim import SimBackend
        backend = SimBackend(project)
    backend = _route_direct_analyser(backend)
    gateway = Gateway(backend, settings["read_only"], settings["allow_unlock_in_ui"],
                      settings.get("log_read_errors", True))
    from config.layout import load_layout_file
    from .interlock import Interlock
    gateway.interlock = Interlock(load_layout_file().get("exclusive", {}))
    gateway.add_rule(gateway.interlock.blocked_reason)
    gateway.interlock.on_change(lambda group, option: (
        gateway.log_action("EXCLUSIVE %s set to %s" % (group, option)), gateway.rules_changed()))
    return gateway


def _route_direct_analyser(backend):
    """Acquisition mode "direct" (config/acquisition.json): the analyser pseudo device is served by the
    TCP server of GenAcqTE.vi (acquisition/mbs_tcp.py), the rest by `backend`. The connection is only
    opened when something reads the analyser. Simulation: unchanged (the simulated analyser is used).
    Any problem with the acquisition configuration leaves the backend as it is."""
    if backend.name == "simulation":
        return backend
    try:
        from acquisition import engine, modes
        config = engine.load_config()
        device = modes.direct_device(config)
        if not device:
            return backend
        from acquisition.mbs_tcp import MbsTcpBackend
        from .backend_route import RoutingBackend
        return RoutingBackend(backend, {device: MbsTcpBackend(config.get("direct", {}))})
    except Exception as exc:                    # never stop the main panel for the acquisition settings
        logging.getLogger("antares").warning("direct analyser link not installed: %s", exc)
        return backend


def now():
    return time.strftime("%H:%M:%S")
