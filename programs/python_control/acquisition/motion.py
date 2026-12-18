# -*- coding: utf-8 -*-
"""
Moves and motor commands of the one-key lists (one-key positions, config/presets.json, and one-key homing,
config/homing.json), and the small runner both use.

A one-key list moves its axes one after the other. A PowerPMAC / Galil axis often goes to DISABLE for a while
after a move (its motor cools down) and refuses a new position or command until it is STANDBY again; an axis
that stayed DISABLE too long may switch itself OFF (white in ATK). The list therefore WAITS for such an axis
instead of stopping (as the scans do, acquisition/engine.py):

  before every write / command   OFF -> its On command (as in its ATK panel), DISABLE -> wait until it is ready
  a write refused "in DISABLE"   wait, then try again (at most disable_retries times)
  end of a move                  the state leaves moving_states; DISABLE then is normal (the next step waits)

Settings ("motion" of the configuration file, the same names as motors of config/acquisition.json):
moving_states, move_timeout_s, wait_states (DISABLE), disable_wait_s, disable_retries, off_states (OFF),
switch_on_when_off, on_command (On), on_wait_s, on_retries, poll_s, start_delay_s.
"""
import threading
import time

from tango_access import errors
from tango_access.gateway import ReadOnlyError

DEFAULTS = {"moving_states": ["MOVING", "RUNNING"], "move_timeout_s": 300, "wait_states": ["DISABLE"],
            "disable_wait_s": 600, "disable_retries": 5, "off_states": ["OFF"], "switch_on_when_off": True,
            "on_command": "On", "on_wait_s": 30, "on_retries": 2, "poll_s": 0.2, "start_delay_s": 0.3,
            "unknown_states": ["UNKNOWN", "INIT"], "unknown_wait_s": 30}
FAULT_STATES = ("FAULT",)


class MotionError(Exception):
    pass


class Stopped(MotionError):
    pass


class Motion(object):
    """Writes and commands with the DISABLE / OFF handling. say(text) tells the operator what happens;
    stopped() is True when the operator stopped the list."""

    def __init__(self, gateway, settings, say, stopped, waiting=None):
        self.gateway = gateway
        self.cfg = dict(DEFAULTS, **{k: v for k, v in (settings or {}).items() if not k.startswith("_")})
        self.say, self.stopped = say, stopped
        self.waiting = waiting or (lambda text: None)

    def _set(self, name):
        return {s.upper() for s in self.cfg[name]}

    def checkpoint(self, what=""):
        if self.stopped():
            raise Stopped("stopped by the operator%s" % (" " + what if what else ""))

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.checkpoint()
            time.sleep(min(0.05, max(0.0, end - time.time())))

    def state(self, device):
        try:
            state = self.gateway.read_state(device)
        except Exception:                               # noqa: BLE001 (not read: the write tells)
            return None
        state = state[0] if isinstance(state, (tuple, list)) else state
        return str(state).upper()

    # ---- before a write / command ---------------------------------------
    def switch_on(self, name, device):
        if not self.cfg["switch_on_when_off"]:
            raise MotionError("%s is OFF: switch it ON (its ATK panel, command On) and start again" % name)
        command, limit = self.cfg["on_command"], float(self.cfg["on_wait_s"])
        self.say("%s is OFF: sending %s/%s, as in its ATK panel" % (name, device, command))
        self.waiting("%s OFF: switching it ON" % name)
        try:
            self.gateway.command(device, command)
            start = time.time()
            while True:
                self.checkpoint()
                state = self.state(device)
                if state is not None and state not in self._set("off_states"):
                    self.say("%s is %s after %s" % (name, state, command))
                    return state
                if time.time() - start > limit:
                    raise MotionError("%s stayed OFF %.0f s after the %s command. Check it in its ATK panel."
                                      % (name, limit, command))
                time.sleep(float(self.cfg["poll_s"]))
        finally:
            self.waiting(None)

    def wait_enabled(self, name, device, why):
        limit = float(self.cfg["disable_wait_s"])
        start = time.time()
        self.say("%s is DISABLE (%s): waiting until it is ready again, at most %.0f s" % (name, why, limit))
        self.waiting("%s DISABLE (cooling): waiting" % name)
        try:
            while True:
                self.checkpoint()
                state = self.state(device)
                if state in self._set("off_states"):
                    self.say("%s went OFF while disabled (after %.1f s)" % (name, time.time() - start))
                    return state
                if state is not None and state not in self._set("wait_states"):
                    self.say("%s is %s again after %.1f s" % (name, state, time.time() - start))
                    return state
                if time.time() - start > limit:
                    raise MotionError("%s stayed DISABLE for more than %.0f s (motion.disable_wait_s). Check the "
                                      "motor (cooling, amplifier) in its panel." % (name, limit))
                time.sleep(float(self.cfg["poll_s"]))
        finally:
            self.waiting(None)

    def ready(self, name, device, why="motor cooling after the last move"):
        for _ in range(int(self.cfg["on_retries"]) + 1):
            state = self.state(device)
            if state in self._set("off_states"):
                state = self.switch_on(name, device)
            if state in self._set("wait_states"):
                state = self.wait_enabled(name, device, why)
            if state not in self._set("off_states"):
                return state
        raise MotionError("%s keeps going OFF. Check the motor in its ATK panel." % name)

    def _send(self, name, device, call):
        """call() after ready(); a refusal because of DISABLE / OFF: wait and try again."""
        self.ready(name, device)
        tries = int(self.cfg["disable_retries"])
        for attempt in range(tries + 1):
            self.checkpoint()
            try:
                return call()
            except ReadOnlyError:
                raise
            except Exception as exc:                    # noqa: BLE001 (Tango error)
                text = str(exc)
                off = self.state(device) in self._set("off_states")
                if ("DISABLE" not in text.upper() and not off) or attempt >= tries:
                    raise
                self.ready(name, device, "refused: %s" % ("OFF" if off else "not writable in DISABLE state"))

    # ---- acting ------------------------------------------------------------
    def write(self, name, device, attribute, value):
        return self._send(name, device, lambda: self.gateway.write_attribute(device, attribute, value))

    def command(self, name, device, command, argument=None):
        return self._send(name, device, lambda: self.gateway.command(device, command, argument))

    def wait_end(self, name, device, accept=()):
        """Waits until the device leaves the moving states. FAULT stops; ALARM stops unless in `accept`
        (a Forward / Backward / reference ending on a limit switch). Returns the end state."""
        moving = self._set("moving_states")
        accept = {s.upper() for s in accept}
        timeout = float(self.cfg["move_timeout_s"])
        deadline = time.time() + timeout
        # UNKNOWN / INIT (the device lost its controller, or restarts) is NOT the end of the move: the next axis of
        # the list must not start (stability check, 2026-12-15). Waited for at most unknown_wait_s, then stopped.
        unknown, lost = {s.upper() for s in self.cfg.get("unknown_states", ["UNKNOWN", "INIT"])}, None
        self._sleep(float(self.cfg["start_delay_s"]))
        while True:
            self.checkpoint("while %s was moving" % name)
            state = self.state(device)
            if state in FAULT_STATES or (state == "ALARM" and state not in accept):
                raise MotionError("%s is in %s" % (device, state))
            if state in unknown:
                lost = lost or time.time()
                if time.time() - lost > float(self.cfg.get("unknown_wait_s", 30)):
                    raise MotionError("%s is %s for %.0f s: the end of its move is not known, the next axes were NOT "
                                      "moved. Check it in its ATK panel." % (name, state, time.time() - lost))
            elif state is not None and state not in moving:
                return state
            if time.time() > deadline:
                raise MotionError("%s did not finish within %g s (motion.move_timeout_s)" % (name, timeout))
            time.sleep(float(self.cfg["poll_s"]))

    def read(self, device, attribute):
        return self.gateway.read_attribute(device, attribute)["value"]


class Runner(object):
    """Status, log, listeners and the worker thread of a one-key list."""

    IDLE = {"state": "idle", "group": None, "preset": None, "label": "", "step": 0, "steps": 0, "message": "",
            "waiting": None, "log": []}

    def __init__(self, gateway):
        self.gateway = gateway
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._listeners = []
        self._status = dict(self.IDLE, log=[])

    def listen(self, callback):
        self._listeners.append(callback)

    def unlisten(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _emit(self):
        snapshot = self.status()
        for callback in list(self._listeners):
            try:
                callback(snapshot)
            except Exception:                           # noqa: BLE001
                pass

    def _say(self, text, **changes):
        with self._lock:
            self._status.update(changes)
            self._status["message"] = text
            self._status["log"] = (self._status["log"] + ["%s  %s" % (time.strftime("%H:%M:%S"), text)])[-200:]
        self._emit()

    def _waiting(self, text):
        with self._lock:
            self._status["waiting"] = text
        self._emit()

    def status(self):
        with self._lock:
            return dict(self._status, log=list(self._status["log"]))

    def is_busy(self):
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def abort(self):
        """Ends the list WITHOUT sending anything (program closing, emergency buttons, STOP of the group)."""
        self._stop.set()

    def new_motion(self, settings):
        return Motion(self.gateway, settings, self._say, self._stop.is_set, self._waiting)

    def _launch(self, target, args, status, busy_error=None):
        with self._lock:
            if busy_error is not None and self._thread is not None and self._thread.is_alive():
                raise busy_error(self._status.get("label", ""))
            self._stop.clear()
            self._status = dict(self.IDLE, log=[], **status)
            self._thread = threading.Thread(target=target, args=args, name="one-key", daemon=True)
            self._thread.start()


def short(exc):
    return str(exc) if isinstance(exc, (MotionError, ReadOnlyError)) else errors.short(exc)
