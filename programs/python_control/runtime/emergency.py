# -*- coding: utf-8 -*-
"""
The two emergency actions of the title bar: CLOSE FRONT END and STOP ALL MOTORS
(config/emergency.json).

Priority
    1. CLOSE FRONT END    2. STOP ALL MOTORS    3. everything else of this program
One worker thread serves a priority queue, so a front-end close requested while
motors are being stopped is sent next, before the remaining stop commands'
results are even collected. Before the first command leaves, the one-key
position and the scan running in this process are aborted (their loops end,
so they cannot send a new move after the stop).

The commands go through Gateway.emergency_command: the exclusive groups are
ignored, the read-only switch is NOT (read-only = nothing is sent, ever).
No Qt here; the window listens with `listen(callback)` (called from the worker thread).
"""
import json
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from tango_access import errors
from tango_access.gateway import ReadOnlyError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONT_END, STOP_MOTORS = "close_front_end", "stop_all_motors"
PRIORITY = {FRONT_END: 0, STOP_MOTORS: 1}
TITLE = {FRONT_END: "CLOSE FRONT END", STOP_MOTORS: "STOP ALL MOTORS"}


def load_config():
    with open(os.path.join(ROOT, "config", "emergency.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


class EmergencyManager(object):
    def __init__(self, gateway, presets=None, scans=None, config=None, homing=None):
        self.gateway, self.presets, self.scans, self.homing = gateway, presets, scans, homing
        self.config = config or load_config()
        self._queue = queue.PriorityQueue()
        self._count = 0
        self._listeners = []
        self._lock = threading.Lock()
        self.last = {}                          # kind -> last result
        self._thread = threading.Thread(target=self._loop, name="emergency", daemon=True)
        self._thread.start()

    # ---- description -----------------------------------------------------
    def targets(self, kind):
        if kind == FRONT_END:
            return [dict(self.config[FRONT_END], what="Front end")]
        return [dict(t) for t in self.config.get(STOP_MOTORS, [])]

    def needs_confirmation(self, kind):
        """config/emergency.json "confirm": {"close_front_end": true, "stop_all_motors": false} (or one bool)."""
        confirm = self.config.get("confirm")
        if isinstance(confirm, dict):
            return bool(confirm.get(kind))
        return bool(confirm)

    def describe(self):
        return {"priority": [TITLE[FRONT_END], TITLE[STOP_MOTORS]], "confirm": {k: self.needs_confirmation(k) for k in (FRONT_END, STOP_MOTORS)},
                "verified": bool(self.config.get("verified")), "read_only": self.gateway.read_only,
                FRONT_END: self.targets(FRONT_END), STOP_MOTORS: self.targets(STOP_MOTORS), "last": dict(self.last)}

    def listen(self, callback):
        self._listeners.append(callback)

    def unlisten(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    # ---- requests (any thread) -------------------------------------------
    def request(self, kind):
        """Queue the action. Returns at once; the result comes through the listeners."""
        if kind not in PRIORITY:
            raise ValueError("Unknown emergency action '%s'" % kind)
        with self._lock:
            self._count += 1
            self._queue.put((PRIORITY[kind], self._count, kind))

    def run_now(self, kind):
        """Do the action in the calling thread and return its result (API, tests)."""
        return self._execute(kind)

    # ---- worker ----------------------------------------------------------
    def _loop(self):
        while True:
            _priority, _number, kind = self._queue.get()
            try:
                result = self._execute(kind)
            except Exception as exc:            # never let the emergency thread die
                result = {"kind": kind, "title": TITLE[kind], "ok": False, "read_only": False, "sent": [],
                          "failed": [{"device": "-", "command": "-", "what": "internal error",
                                      "error": "%s: %s" % (type(exc).__name__, exc)}],
                          "aborted": [], "time": time.strftime("%H:%M:%S")}
            self.last[kind] = result
            for callback in list(self._listeners):
                try:
                    callback(result)
                except Exception:
                    pass

    def _abort_local(self):
        """End the loops of this program that could send a move after the stop."""
        aborted = []
        if self.presets is not None and self.presets.is_busy():
            self.presets.abort()
            aborted.append("one-key position")
        if self.homing is not None and self.homing.is_busy():
            self.homing.abort()
            aborted.append("one-key homing")
        if self.scans is not None and self.scans.is_busy():
            self.scans.stop()
            aborted.append("scan")
        else:
            try:
                from acquisition import scan_lock
                if scan_lock.request_stop("STOP ALL MOTORS") is not None:
                    aborted.append("scan (another program)")
            except Exception:
                pass
        return aborted

    def _execute(self, kind):
        result = {"kind": kind, "title": TITLE[kind], "ok": False, "read_only": False, "sent": [], "failed": [],
                  "aborted": [], "time": time.strftime("%H:%M:%S")}
        if kind == STOP_MOTORS:
            result["aborted"] = self._abort_local()     # allowed even in read-only: it sends nothing
        if self.gateway.read_only:
            result["read_only"] = True
            self.gateway.log_action("REFUSED (read-only) EMERGENCY %s" % TITLE[kind])
            return result
        targets = self.targets(kind)

        def send(target):
            try:
                self.gateway.emergency_command(target["device"], target["command"], TITLE[kind])
                return target, None
            except ReadOnlyError as exc:
                return target, str(exc)
            except Exception as exc:
                return target, errors.short(exc)

        if not targets:
            answers = []
        elif len(targets) == 1:
            answers = [send(targets[0])]
        else:
            with ThreadPoolExecutor(max_workers=min(16, len(targets))) as pool:
                answers = list(pool.map(send, targets))
        for target, problem in answers:
            if problem is None:
                result["sent"].append(target)
            else:
                result["failed"].append(dict(target, error=problem))
        result["ok"] = bool(result["sent"]) and not result["failed"]
        return result


def summary(result):
    """Text for the message box shown after an emergency action."""
    lines = [result["title"], ""]
    if result["aborted"]:
        lines += ["Stopped in this program: %s." % ", ".join(result["aborted"]), ""]
    if result["read_only"]:
        lines += ["READ-ONLY MODE IS ON: NOTHING WAS SENT TO THE BEAMLINE.", "",
                  "Use the COOX interface or the ATK panels, or turn read-only off."]
        return "\n".join(lines)
    if result["sent"]:
        lines.append("Sent (%d):" % len(result["sent"]))
        lines += ["   %-26s %s / %s" % (t.get("what", ""), t["device"], t["command"]) for t in result["sent"]]
    if result["failed"]:
        lines += ["", "NOT DONE (%d):" % len(result["failed"])]
        lines += ["   %-26s %s / %s\n        %s" % (t.get("what", ""), t["device"], t["command"], t["error"])
                  for t in result["failed"]]
    lines += ["", "Details: logs/actions.log"]
    return "\n".join(lines)
