# -*- coding: utf-8 -*-
"""
Beam loss during a scan (owner, 2026-12-03): config/acquisition.json "beam_loss".

While a real scan measuring the beam (analyser or MCP; not a dry run, not the test setup without beam) runs, a
thread reads the state of the front end (TDL, tdl-i12-m/vi/tdl.1) every poll_s seconds.

- Beam down = the front end goes into one of down_states (DISABLE: closed by the machine, not by hand; a front end
  closed by hand, CLOSE, or by the CLOSE FRONT END button is NOT a beam loss and nothing is done), or the ring current
  (the front end's attribute "current", mA) falls below current_min_mA (200; at a beam loss it is 0, owner
  2026-12-04): VS.10 (CX0) is closed at once (the valve in front of the main chamber) and the scan is paused (after
  the point being measured).
- Beam back = for back_settle_s seconds the front end is out of down_states AND the current is above current_min_mA:
  the front end is opened if it is not open (its Open command, open_attempts tries, open_wait_s each), then VS.10 is
  opened, then the scan goes back rewind_points points
  (the point being measured when the beam was lost and the rewind_points before it are measured again: they replace
  the points in the data) and resumes. A scan paused by hand before the beam loss stays paused (Resume by hand; the
  points are measured again then too).
- The front end or VS.10 does not open: the scan stays paused and the log says so; open them by hand and press
  Resume (the points are measured again). Resume by hand during a beam loss: the same (the watch stops waiting).
- STOP during a beam loss stops the scan as usual.

Nothing is sent in read-only mode (the Gateway refuses: the log says so; the scan stays paused).
Seen on srv12 2026-12-07 at a beam down (tools/test_beam_down.sh): front end DISABLE ("Front End Locked by Machine
Operator", frontEndStateValue 20), current about 0 mA: both criteria see it (beam_loss.verified true). Not yet tried:
the Open after a real beam loss.
"""
import threading
import time

DEFAULTS = {"enabled": True, "verified": False,
            "front_end": {"device": "tdl-i12-m/vi/tdl.1", "label": "Front end (TDL)", "open_command": "Open",
                          "open_states": ["OPEN"], "down_states": ["DISABLE"],
                          "current_attribute": "current", "current_min_mA": 200.0},
            "close_shutter": True, "shutter_close_command": "Close",
            "rewind_points": 2, "poll_s": 1.0, "back_settle_s": 5.0,
            "open_attempts": 3, "open_wait_s": 30.0, "open_retry_s": 20.0}


def config_of(config):
    """The "beam_loss" section of config/acquisition.json with its defaults."""
    spec = dict(DEFAULTS, **{k: v for k, v in (config.get("beam_loss") or {}).items() if not k.startswith("_")})
    spec["front_end"] = dict(DEFAULTS["front_end"], **(spec.get("front_end") or {}))
    return spec


def _state(gateway, device):
    state = gateway.read_state(device)
    state = state[0] if isinstance(state, (tuple, list)) else state
    return str(state).upper()


class BeamWatch(object):
    """One per real scan that needs the beam (ScanManager._run_scan)."""

    def __init__(self, manager, config):
        self.manager, self.gateway = manager, manager.gateway
        self.spec = config_of(config)
        fe = self.spec["front_end"]
        self.device, self.label = fe["device"], fe.get("label", fe["device"])
        self.down_states = {s.upper() for s in fe["down_states"]}
        self.open_states = {s.upper() for s in fe["open_states"]}
        self.current_attribute = fe.get("current_attribute") or None
        self.current_min = float(fe["current_min_mA"]) if fe.get("current_min_mA") is not None else None
        self.phase = "watching"                 # watching | down | recovering | manual
        self.last = None                        # the last reading: (state, current) or None
        self._lock = threading.Lock()
        self._end = threading.Event()
        self._thread = None

    # ---- the thread --------------------------------------------------------------------------------------
    def start(self):
        self._thread = threading.Thread(target=self._run, name="beam-watch", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._end.set()
        if self._thread is not None:
            self._thread.join(5.0)

    def _is_recovering(self):
        with self._lock:
            return self.phase == "recovering" and not self._end.is_set() and not self.manager._stop.is_set()

    def _read_state(self):
        try:
            return _state(self.gateway, self.device)
        except Exception:                       # noqa: BLE001 (not read: try again at the next poll)
            return None

    def _read(self):
        """(state, current in mA or None), or None when the state is not read."""
        state = self._read_state()
        if state is None:
            return None
        current = None
        if self.current_attribute and self.current_min is not None:
            try:
                current = float(self.gateway.read_attribute(self.device, self.current_attribute)["value"])
            except Exception:                   # noqa: BLE001 (the state alone then)
                current = None
        return state, current

    def is_down(self, reading):
        if reading is None:
            return False
        state, current = reading
        return state in self.down_states or (current is not None and current < self.current_min)

    def describe(self, reading):
        if reading is None:
            return "not read"
        state, current = reading
        return "%s, ring current %s" % (state, "%.1f mA" % current if current is not None else "not read")

    def _criteria(self):
        out = "/".join(sorted(self.down_states))
        if self.current_min is not None:
            out += " or current < %g mA" % self.current_min
        return out

    def _run(self):
        self.last = self._read()
        say = self.manager._log
        if self.is_down(self.last):
            say("beam watch: %s %s at the start (no beam): the watch acts when it changes"
                % (self.label, self.describe(self.last)))
        else:
            say("beam watch: %s %s; a beam loss (%s) closes %s and pauses the scan, which goes on by itself when "
                "the beam is back (%d points measured again)" % (
                    self.label, self.describe(self.last), self._criteria(),
                    self.manager.shutter_config()["label"], int(self.spec["rewind_points"])))
        back_since = None
        while not self._end.wait(float(self.spec["poll_s"])):
            if self.manager._stop.is_set():
                return
            reading = self._read()
            if reading is None:
                continue
            action = None
            with self._lock:
                phase = self.phase
                last = self.last
                if phase == "watching":
                    if self.is_down(reading) and not self.is_down(last):
                        self.phase = "down"
                        back_since = None
                        action = "lost"
                elif phase == "down":
                    if self.is_down(reading):
                        back_since = None
                    elif back_since is None:
                        back_since = time.time()
                        action = "settling"
                    elif time.time() - back_since >= float(self.spec["back_settle_s"]):
                        self.phase = "recovering"
                        action = "recover"
                self.last = reading
            if action == "lost":
                self.manager._beam_lost("%s %s" % (self.label, self.describe(reading)))
            elif action == "settling":
                say("beam watch: %s %s (no longer %s): the front end is opened in %g s"
                    % (self.label, self.describe(reading), self._criteria(), float(self.spec["back_settle_s"])))
            elif action == "recover":
                self._recover()

    # ---- beam back ---------------------------------------------------------------------------------------
    def _wait_for(self, states, seconds):
        end = time.time() + float(seconds)
        while time.time() < end and self._is_recovering():
            reading = self._read()
            if reading is not None and (reading[0] in states or self.is_down(reading)):
                return reading
            time.sleep(0.3)
        return self._read()

    def _recover(self):
        say, spec = self.manager._log, self.spec
        if not self._is_recovering():
            return
        reading = self._read()
        state = reading[0] if reading else None
        if state in self.open_states:
            say("beam back: %s is already %s" % (self.label, state))
        for attempt in range(1, int(spec["open_attempts"]) + 1):
            if state in self.open_states:
                break
            if not self._is_recovering():       # manual resume or stop took priority
                return
            say("beam back: %s %s (try %d of %d)" % (self.label, spec["front_end"]["open_command"], attempt,
                                                      int(spec["open_attempts"])))
            try:
                self.gateway.command(self.device, spec["front_end"]["open_command"])
            except Exception as exc:            # noqa: BLE001 (read-only, refused: the log says so)
                say("beam back: %s NOT opened: %s" % (self.label, " ".join(str(exc).split())[:200]))
            reading = self._wait_for(self.open_states, spec["open_wait_s"])
            if not self._is_recovering():       # manual resume or stop took priority during wait
                return
            state = reading[0] if reading else None
            if self.is_down(reading):           # lost again
                say("beam watch: %s %s again: waiting for the beam" % (self.label, self.describe(reading)))
                with self._lock:
                    if self.phase == "recovering":
                        self.phase = "down"
                return
            if state in self.open_states:
                break
            if attempt < int(spec["open_attempts"]):
                self._end.wait(float(spec["open_retry_s"]))
        if not self._is_recovering():
            return
        if state not in self.open_states:
            with self._lock:
                if self.phase == "recovering":
                    self.phase = "manual"
            say("beam back, but %s is %s after %d tries: the scan STAYS PAUSED. Open the front end and %s by hand, "
                "then press Resume (the last %d points are measured again)" % (
                    self.label, state, int(spec["open_attempts"]), self.manager.shutter_config()["label"],
                    int(spec["rewind_points"])))
            return
        say("beam back: %s is %s" % (self.label, state))
        # Respect manual shutter opening: if VS.10 is already open, do not send a redundant Open
        try:
            shutter_now = self.manager.beam_shutter()
            if shutter_now.get("open"):
                say("beam back: %s is already %s" % (shutter_now["label"], shutter_now["state"]))
            else:
                if not self._is_recovering():
                    return
                shutter = self.manager.open_beam_shutter()
                say("beam back: %s is %s" % (shutter["label"], shutter["state"]))
        except Exception as exc:                # noqa: BLE001
            with self._lock:
                if self.phase == "recovering":
                    self.phase = "manual"
            say("beam back, but %s NOT opened (%s): the scan STAYS PAUSED. Open it by hand, then press Resume"
                % (self.manager.shutter_config()["label"], " ".join(str(exc).split())[:200]))
            return
        with self._lock:
            if self.phase != "recovering" or self._end.is_set() or self.manager._stop.is_set():
                return                          # manual resume or stop won while shutter opened
            self.phase = "watching"
            self.last = self._read()
        self.manager._beam_back()

    def resumed_by_hand(self):
        """Resume pressed during a beam loss: manual priority wins immediately; stop waiting/recovering."""
        with self._lock:
            if self.phase != "watching":
                self.phase = "watching"
                self.last = self._read()

    def stopped_by_hand(self):
        """Stop pressed during a beam loss: manual priority wins immediately; abort recovery."""
        with self._lock:
            self._end.set()
            self.phase = "manual"
