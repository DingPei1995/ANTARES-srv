"""The simplified control: Python Control's gateway and scan engine (programs/python_control, used where it is),
without its windows.

Everything that acts goes through the Gateway of Python Control (its tango_access): the read-only switch,
logs/actions.log (REFUSED / SENT / OK / FAILED), the backend's second lock. On top of it this module adds the assistant's own gate (`agent_control_enabled` for the real beamline) and:

* `positions()`  the stage, the optic and the photon energy, read from the beamline;
* `move()`       several axes, one after the other in a safe order, each waited for (as Python Control's scans);
* `start_scan()` / `wait_scan()` the scans of Python Control's Data acquisition (spem, focus, map_cut ...);
* `stop()`       stop the scan and every axis now.

Backends: "twin" (twin/world.py: nothing real, always allowed to act), "tango" (the beamline, PyTango needed) and
"manual" (control/manual.py: no Tango, no data acquisition; the person moves and measures on the beamline PC, the
positions come from the files, a scan is the person's new file in the data folder).
Result files of the scans go to <data_folder>/assistant_scans (Python Control format, plus the stage positions
before the scan under "assistant").
"""
from __future__ import annotations

import json
import os
import threading
import time

from .. import python_control
from ..settings import ROOT, resolve

python_control.ensure()                                 # Python Control itself (programs/python_control), no copy
from acquisition import engine                                          # noqa: E402
from acquisition.motion import Motion, MotionError, Stopped             # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.gateway import Gateway, ReadOnlyError                 # noqa: E402

STAGE_AXES = {"st": "S-T", "sz": "S-Z", "sn": "S-N", "srn": "S-Rn", "srz": "S-Rz", "pix": "PI X", "piy": "PI Y"}
OPTIC_AXES = {"capillary": "CAP S", "zone plate + OSA": "ZP S"}


class _FastTime:
    """engine's `time` for the twin: the waits between polls are cut to a millisecond (nothing really moves)."""

    def __getattr__(self, name):
        return getattr(time, name)

    @staticmethod
    def sleep(seconds):
        time.sleep(min(float(seconds), 0.001))


class ControlRefused(Exception):
    """The assistant's own gate refused an action (agent control off, read-only)."""


class Beamline:
    def __init__(self, settings: dict, optic: str, world=None, data=None):
        self.settings = settings
        self.data = data
        config_path = (resolve(settings["acquisition_config"]) if settings.get("acquisition_config")
                       else python_control.config_file("acquisition.json", settings))
        with open(config_path, "r", encoding="utf-8") as fh:
            self.config = json.load(fh)
        self.optic_axis = OPTIC_AXES.get(optic, "CAP S")
        results = os.path.join(settings["work_folder"] or settings["data_folder"], "assistant_scans")
        os.makedirs(results, exist_ok=True)
        # the engine and the gateway take their folders from module constants: the result files go to ours. NOT the
        # live folder: it is where the Data viewer (a program of its own) reads the scan in progress, and Data
        # acquisition runs in this process (ui/acquisition_host.py): moved, the viewer showed no live data (2026-12-03)
        engine.RESULTS = results
        gateway_module.ROOT = str(ROOT)
        self.world = world
        if settings["backend"] == "twin":
            from ..twin.world import TwinAnalyser, TwinBackend
            backend = TwinBackend(world, self.config)
            self.analyser = TwinAnalyser(world, float(settings["twin"].get("point_time_s", 0.0)))
            read_only, allow_unlock = False, True
            self.agent_control = True
            engine.time = _FastTime()
            # the twin has no ScanServer: every scan (Map/Cut included) is stepped by the engine itself
            ss = self.config.setdefault("scanserver", {})
            ss["points_by"] = "python"
            for spec in (ss.get("scans") or {}).values():
                spec["points_by"] = "python"
        elif settings["backend"] == "manual":
            from .manual import ManualBackend
            backend = ManualBackend(self.config)
            self.analyser = None
            read_only, allow_unlock = False, True          # nothing can be sent: every action is the person's
            self.agent_control = True
        else:
            from tango_access.backend_tango import TangoBackend
            t = settings["tango"]
            backend = TangoBackend(t.get("tango_host") or None, int(t.get("timeout_ms", 3000)))
            self.analyser = None
            read_only, allow_unlock = bool(t.get("read_only", True)), bool(t.get("allow_unlock", False))
            self.agent_control = bool(t.get("agent_control_enabled", False))
        original = engine.make_analyser
        mine = self.analyser
        engine.make_analyser = (lambda gw, cfg: mine) if mine is not None else original
        # Python Control's own anti-collision check before a scan (acquisition/preflight.py, its stage_model/) is
        # off here: every move and scan of the assistant goes through control/safety.py (QuickAlignment model,
        # order, limits). Its other checks (limits, size of 2D scans) stay.
        self.config.setdefault("collision_check", {})["enabled"] = False
        self.gateway = Gateway(backend, read_only=read_only, allow_unlock=allow_unlock)
        self.scans = engine.ScanManager(self.gateway, self.config)
        self._stop = threading.Event()
        self._busy = threading.Lock()
        self.last_move = None

    # ------------------------------------------------------------------ state
    @property
    def backend_name(self) -> str:
        return self.gateway.backend.name

    def can_act(self) -> tuple[bool, str]:
        if self.gateway.read_only:
            return False, "read-only (configs/assistant.json: tango.read_only)"
        if not self.agent_control:
            return False, "agent control is off (configs/assistant.json: tango.agent_control_enabled)"
        return True, ""

    def _axis_spec(self, axis: str) -> dict:
        spec = self.config["motors"]["axes"].get(axis)
        if not spec:
            raise ValueError(f"Axis {axis!r} is not in Python Control's config/acquisition.json")
        return spec

    def read_axis(self, axis: str) -> float | None:
        spec = self._axis_spec(axis)
        try:
            value = self.gateway.read_attribute(spec["device"], spec["attribute"])["value"]
            return None if value is None else float(value)
        except Exception:                                   # noqa: BLE001 (a failed read is logged by the gateway)
            return None

    def positions(self) -> dict:
        """{"st", "sz", "sn", "srn", "srz", "pix", "piy", "optic", "hv"}: None where a read fails."""
        out = {k: self.read_axis(a) for k, a in STAGE_AXES.items()}
        out["optic"] = self.read_axis(self.optic_axis)
        pe = self.config.get("photon_energy") or {}
        try:
            out["hv"] = float(self.gateway.read_attribute(pe["device"], pe["attribute"])["value"])
        except Exception:                                   # noqa: BLE001
            out["hv"] = None
        return out

    def limits(self, axis: str):
        spec = self.config["motors"]["axes"].get(axis) or {}
        lim = spec.get("limits")
        return (float(min(lim)), float(max(lim))) if lim else None

    def tolerance(self, axis: str, default: float = 1e-4) -> float:
        """What counts as 'already there' for an axis (its read position within this of the target): the axis's own
        `tolerance` in Python Control's config/acquisition.json (motors.axes.<axis>), else `default`. The rotations
        S-Rn / S-Rz do not come back to the value written, the motor is only so accurate."""
        spec = self.config["motors"]["axes"].get(axis) or {}
        try:
            return float(spec.get("tolerance", default))
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ acting
    def _check_allowed(self):
        ok, why = self.can_act()
        if not ok:
            raise ControlRefused(f"Nothing sent: {why}.")

    def move(self, steps: list[tuple[str, float]], on_step=None) -> dict:
        """Move axes one after the other ([(axis name, value), ...], in that order), each waited for. Stops at
        stop(). Returns what was done."""
        self._check_allowed()
        from acquisition import scan_guard              # no hand moves of the main chamber motors during a scan
        for axis, value in steps:
            why = scan_guard.refusal(self._axis_spec(axis).get("device"), "Moving %s to %g" % (axis, float(value)))
            if why:
                raise ControlRefused(why)
        if not self._busy.acquire(blocking=False):
            raise ControlRefused("Another move is running.")
        self._stop.clear()
        done = []
        try:
            motors = self.config["motors"]
            twin = self.backend_name == "twin"
            # an axis in DISABLE (cooling after a rotation) is waited for before the write, one that went OFF is
            # switched ON, a write refused for that reason is tried again: as the scans of Python Control
            motion = Motion(self.gateway, dict(motors, **({"poll_s": 0.005, "start_delay_s": 0.01} if twin else {})),
                            say=lambda text: self.gateway.log_action("move: " + text), stopped=self._stop.is_set)
            for axis, value in steps:
                if self._stop.is_set():
                    return {"state": "stopped", "done": done}
                spec = self._axis_spec(axis)
                engine.check_axis_value(self.config, axis, value)
                now = self.read_axis(axis)
                if now is not None and abs(now - float(value)) <= self.tolerance(axis, 0.0):
                    done.append((axis, float(value)))           # in place within the motor's accuracy: no write
                    if on_step:
                        on_step(axis, float(value))
                    continue
                try:
                    motion.write(axis, spec["device"], spec["attribute"], float(value))
                except Stopped:
                    return {"state": "stopped", "done": done}
                except MotionError as exc:
                    raise RuntimeError(str(exc))
                timeout = float(motors.get("move_timeout_s", 300))
                deadline = time.time() + timeout
                time.sleep(0.02 if self.backend_name == "twin" else 0.1)
                while True:
                    if self._stop.is_set():
                        return {"state": "stopped", "done": done}
                    state = self.gateway.read_state(spec["device"])[0]
                    if state == "FAULT":
                        raise RuntimeError(f"{axis} is in FAULT")
                    if state not in set(motors.get("moving_states", ["MOVING", "RUNNING"])):
                        break
                    if time.time() > deadline:
                        raise RuntimeError(f"{axis} did not finish moving within {timeout:g} s")
                    time.sleep(0.01 if self.backend_name == "twin" else 0.1)
                done.append((axis, float(value)))
                if on_step:
                    on_step(axis, float(value))
            return {"state": "finished", "done": done}
        finally:
            self.last_move = done
            self._busy.release()

    @property
    def manual(self) -> bool:
        return self.backend_name == "manual"

    def set_from_file(self, motors: dict) -> list[str]:
        """Manual: the positions of a file's experiment info (st, sz, ..., optic, hv) become the current ones."""
        b = self.gateway.backend
        names = dict(STAGE_AXES, optic=self.optic_axis, hv="hv")
        set_ = []
        for key, value in (motors or {}).items():
            if key in names and value is not None:
                b.values[names[key]] = float(value)
                set_.append(key)
        return set_

    def check_new_data(self, kind: str | None, known: dict) -> dict:
        """Manual: one look for the person's new file (not in `known`, the folder when the scan was proposed; no
        waiting); its positions become the current ones."""
        from .manual import find_new_file
        out = find_new_file(self.data, kind, known)
        d = out.pop("dataset", None)
        if d is not None:
            self.set_from_file(d.motors)
        return out

    def start_scan(self, scan_id: str, params: dict, dry_run: bool = False) -> dict:
        if not dry_run:
            self._check_allowed()
        self._before = self.positions()
        if self.manual and not dry_run:                # the person measures on the beamline PC: wait for the file
            self._stop.clear()
            self._manual_scan = (scan_id, getattr(self, "manual_known", {}))
            return {"state": "waiting for the file"}
        return self.scans.start(scan_id, params, dry_run=dry_run)

    def wait_scan(self, timeout_s: float = 600.0) -> dict:
        """Wait until the scan ends (or `timeout_s`); its status. A finished scan's result file gets the
        positions before the scan written in, under "assistant". Manual: the person's new file in the data
        folder, looked for once (none yet: "no_new_data"); its positions become the current ones."""
        if self.manual:
            from .manual import KIND_OF_SCAN
            scan_id, known = getattr(self, "_manual_scan", (None, {}))
            return self.check_new_data(KIND_OF_SCAN.get(scan_id), known)
        end = time.time() + float(timeout_s)
        while self.scans.is_busy() and time.time() < end:
            time.sleep(0.05)
        status = self.scans.status()
        if not self.scans.is_busy() and status.get("result_file") and not status.get("dry_run"):
            self._annotate(status["result_file"])
        return status

    def _annotate(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if "assistant" in data:
                return
            data["assistant"] = {"motors": {k: v for k, v in (getattr(self, "_before", {}) or {}).items()
                                            if v is not None},
                                 "optic_axis": self.optic_axis, "backend": self.backend_name}
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        except (OSError, ValueError):
            return
        try:                                       # the same scan as an ARPES viewer file, beside it
            from ..data.native import write_native
            write_native(path)
        except Exception:                          # noqa: BLE001 (the result itself is written)
            pass

    def stop(self) -> dict:
        """Stop now: the running scan, the running move, and a Stop to every stage / optic axis (always sent,
        except while read-only, where nothing is sent at all)."""
        self._stop.set()
        self.scans.stop()
        sent, failed = [], []
        if self.manual:
            return {"stopped": True, "stop_sent_to": [], "failed": [],
                    "note": "Manual mode: nothing can be sent from this PC. Stop the motors and the scan on the "
                            "beamline PC (COOX / Python Control) yourself."}
        if not self.gateway.read_only:
            devices = {self._axis_spec(a)["device"] for a in list(STAGE_AXES.values()) + [self.optic_axis]}
            for device in sorted(devices):
                try:
                    self.gateway.emergency_command(device, "Stop", "assistant stop")
                    sent.append(device)
                except Exception as exc:                    # noqa: BLE001
                    failed.append(f"{device}: {str(exc).splitlines()[0]}")
        return {"stopped": True, "stop_sent_to": sent, "failed": failed}

    def describe_scans(self) -> list[str]:
        return sorted(self.scans.scans)


def read_only_error(exc: Exception) -> bool:
    return isinstance(exc, (ReadOnlyError, ControlRefused))
