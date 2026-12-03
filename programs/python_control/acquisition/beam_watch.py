# -*- coding: utf-8 -*-
"""
Beam loss during a scan (owner, 2026-12-03): config/acquisition.json "beam_loss".

While a real scan measuring the beam (analyser or MCP; not a dry run, not the test setup without beam) runs, a
thread reads the state of the front end (TDL, tdl-i12-m/vi/tdl.1) every poll_s seconds.

- Beam down = the front end goes into one of down_states (DISABLE: closed by the machine, not by hand; a front end
  closed by hand, CLOSE, or by the CLOSE FRONT END button is NOT a beam loss and nothing is done): VS.10 (CX0) is
  closed at once (the valve in front of the main chamber) and the scan is paused (after the point being measured).
- Beam back = the front end has left down_states for back_settle_s seconds: the front end is opened (its Open
  command, open_attempts tries, open_wait_s each), then VS.10 is opened, then the scan goes back rewind_points points
  (the point being measured when the beam was lost and the rewind_points before it are measured again: they replace
  the points in the data) and resumes. A scan paused by hand before the beam loss stays paused (Resume by hand; the
  points are measured again then too).
- The front end or VS.10 does not open: the scan stays paused and the log says so; open them by hand and press
  Resume (the points are measured again). Resume by hand during a beam loss: the same (the watch stops waiting).
- STOP during a beam loss stops the scan as usual.

Nothing is sent in read-only mode (the Gateway refuses: the log says so; the scan stays paused).
verified = false: the state of the front end at a beam loss (DISABLE) is to be confirmed on the beamline (the
server test reports it).
"""
import threading
import time

DEFAULTS = {"enabled": True, "verified": False,
            "front_end": {"device": "tdl-i12-m/vi/tdl.1", "label": "Front end (TDL)", "open_command": "Open",
                          "open_states": ["OPEN"], "down_states": ["DISABLE"]},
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
        self.phase = "watching"                 # watching | down | recovering | manual
        self.last = None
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

    def _read(self):
        try:
            return _state(self.gateway, self.device)
        except Exception:                       # noqa: BLE001 (not read: try again at the next poll)
            return None

    def _run(self):
        self.last = self._read()
        say = self.manager._log
        if self.last in self.down_states:
            say("beam watch: %s is %s at the start (no beam): the watch acts when it changes"
                % (self.label, self.last))
        else:
            say("beam watch: %s %s; a beam loss (%s) closes %s and pauses the scan, which goes on by itself when "
                "the beam is back (%d points measured again)" % (
                    self.label, self.last or "not read", "/".join(sorted(self.down_states)),
                    self.manager.shutter_config()["label"], int(self.spec["rewind_points"])))
        back_since = None
        while not self._end.wait(float(self.spec["poll_s"])):
            if self.manager._stop.is_set():
                return
            state = self._read()
            if state is None:
                continue
            if self.phase == "watching":
                if state in self.down_states and self.last not in self.down_states:
                    self.phase = "down"
                    back_since = None
                    self.manager._beam_lost("%s is %s" % (self.label, state))
            elif self.phase == "down":
                if state in self.down_states:
                    back_since = None
                elif back_since is None:
                    back_since = time.time()
                    say("beam watch: %s is %s (no longer %s): the front end is opened in %g s"
                        % (self.label, state, "/".join(sorted(self.down_states)), float(self.spec["back_settle_s"])))
                elif time.time() - back_since >= float(self.spec["back_settle_s"]):
                    self.phase = "recovering"
                    self._recover()
            self.last = state

    # ---- beam back ---------------------------------------------------------------------------------------
    def _wait_for(self, states, seconds):
        end = time.time() + float(seconds)
        while time.time() < end and not self._end.is_set() and not self.manager._stop.is_set():
            state = self._read()
            if state in states:
                return state
            if state in self.down_states:
                return state
            time.sleep(0.3)
        return self._read()

    def _recover(self):
        say, spec = self.manager._log, self.spec
        state = None
        for attempt in range(1, int(spec["open_attempts"]) + 1):
            if self.phase != "recovering" or self._end.is_set() or self.manager._stop.is_set():
                return
            say("beam back: %s %s (try %d of %d)" % (self.label, spec["front_end"]["open_command"], attempt,
                                                      int(spec["open_attempts"])))
            try:
                self.gateway.command(self.device, spec["front_end"]["open_command"])
            except Exception as exc:            # noqa: BLE001 (read-only, refused: the log says so)
                say("beam back: %s NOT opened: %s" % (self.label, " ".join(str(exc).split())[:200]))
            state = self._wait_for(self.open_states, spec["open_wait_s"])
            if state in self.open_states:
                break
            if state in self.down_states:       # lost again
                say("beam watch: %s is %s again: waiting for the beam" % (self.label, state))
                self.phase = "down"
                return
            if attempt < int(spec["open_attempts"]):
                self._end.wait(float(spec["open_retry_s"]))
        if state not in self.open_states:
            self.phase = "manual"
            say("beam back, but %s is %s after %d tries: the scan STAYS PAUSED. Open the front end and %s by hand, "
                "then press Resume (the last %d points are measured again)" % (
                    self.label, state, int(spec["open_attempts"]), self.manager.shutter_config()["label"],
                    int(spec["rewind_points"])))
            return
        say("beam back: %s is %s" % (self.label, state))
        try:
            shutter = self.manager.open_beam_shutter()
            say("beam back: %s is %s" % (shutter["label"], shutter["state"]))
        except Exception as exc:                # noqa: BLE001
            self.phase = "manual"
            say("beam back, but %s NOT opened (%s): the scan STAYS PAUSED. Open it by hand, then press Resume"
                % (self.manager.shutter_config()["label"], " ".join(str(exc).split())[:200]))
            return
        self.phase = "watching"
        self.last = state
        self.manager._beam_back()

    def resumed_by_hand(self):
        """Resume pressed during a beam loss: stop waiting; a new loss is seen when the front end changes again."""
        if self.phase != "watching":
            self.phase = "watching"
            self.last = self._read()
