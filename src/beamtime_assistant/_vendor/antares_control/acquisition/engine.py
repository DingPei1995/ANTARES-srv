# -*- coding: utf-8 -*-
"""
Runs one scan at a time in a background thread.

ScanContext   what a scan may do: move an axis, set the photon energy, drive
              the analyser, read counters, record. In a DRY RUN the same scan
              code runs but nothing is sent: every action is only listed.
ScanManager   start / pause / resume / stop, progress, log, result file.

Everything that acts goes through the Gateway, so the read-only switch
applies. A real scan refuses to start while read-only is on; a dry run is
always allowed.

Stopping a scan stops the loop and asks the analyser to abort. It does not
move anything back: axes stay where they are.
"""
import json
import logging
import os
import threading
import time

from beamtime_assistant._vendor.antares_control.tango_access.gateway import ReadOnlyError

from . import livedata
from .analyser import AnalyserError, make_analyser, region_mode

log = logging.getLogger("antares.scan")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "scan_results")


LIVE_DIR = os.path.join(RESULTS, "_live")
LIVE_FILE = os.path.join(LIVE_DIR, "live.jsonl")
FRAME_FILE = "frame.npy"                    # the cut being integrated now (full size), in LIVE_DIR


def check_axis_value(config, axis, value, what=""):
    """Refuse a position outside the limits of the axis (config/acquisition.json, motors.axes.<axis>.limits)."""
    spec = config.get("motors", {}).get("axes", {}).get(axis) or {}
    limits = spec.get("limits")
    if value is None or not limits:
        return
    low, high = float(min(limits)), float(max(limits))
    if not low <= float(value) <= high:
        raise ScanError("%s%s = %g is outside the limits of %s (%g .. %g %s)" % (
            what + ": " if what else "", axis, float(value), axis, low, high, spec.get("unit", "")))


class LiveFile(object):
    """What the running scan produces, one JSON object per line, for the Data viewer (a separate
    program: it follows this file, so that large data never slows the control windows down).
    A scratch file: it is emptied at the start of every scan or test run, and the 2D cuts of the
    previous scan (.npy next to it, see livedata.py) are removed. Errors are ignored."""

    def __init__(self, path=None):
        self.path, self._fh, self._lock = path or LIVE_FILE, None, threading.Lock()

    def write(self, kind, record, new=False):
        with self._lock:
            self._write(kind, record, new)

    def _write(self, kind, record, new):
        try:
            if new or self._fh is None:
                self.close()
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                if new:
                    livedata.purge(os.path.dirname(self.path))
                self._fh = open(self.path, "w" if new else "a", encoding="utf-8")
            self._fh.write(json.dumps(dict(record, type=kind)) + "\n")
            self._fh.flush()
        except (OSError, TypeError, ValueError):
            pass

    def close(self):
        try:
            if self._fh is not None:
                self._fh.close()
        except OSError:
            pass
        self._fh = None


class ScanStopped(Exception):
    pass


class ScanError(Exception):
    pass


def load_config():
    with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


class ScanContext(object):
    def __init__(self, manager, gateway, config, analyser, dry):
        self.manager, self.gateway, self.config, self._analyser, self.dry = manager, gateway, config, analyser, dry
        self.positions = {}                 # axis name -> last value set by the scan
        self.photon_energy = None
        self.actions = 0

    @property
    def analyser(self):
        """Created when a scan first needs it (the beamline alignment never does)."""
        if self._analyser is None:
            self._analyser = make_analyser(self.gateway, self.config)
            self.say("analyser: %s" % self._analyser.describe())
        return self._analyser

    # ---- bookkeeping -----------------------------------------------------
    def say(self, text):
        self.manager._log(text)

    def checkpoint(self):
        """Call between steps: honours Stop and Pause."""
        self.manager._wait_if_paused()
        if self.manager._stop.is_set():
            raise ScanStopped()

    def _act(self, text):
        self.actions += 1
        if self.dry:
            self.say("[dry run] " + text)
        return not self.dry

    def point(self, record, done, total):
        self.manager._point(record, done, total)

    # ---- motion ----------------------------------------------------------
    def _wait_idle(self, device, moving, timeout):
        deadline = time.time() + float(timeout)
        time.sleep(0.05)
        while True:
            self.checkpoint()
            state = self.gateway.read_state(device)[0]
            if state in ("FAULT",):
                raise ScanError("%s is in FAULT" % device)
            if state not in moving:
                return
            if time.time() > deadline:
                raise ScanError("%s did not finish moving within %s s" % (device, timeout))
            time.sleep(0.1)

    def move(self, axis, value):
        """Move one named axis (config/acquisition.json, "motors") and wait for the end."""
        if value is None:
            return
        motors = self.config["motors"]
        if axis not in motors["axes"]:
            raise ScanError("Unknown axis '%s'" % axis)
        spec = motors["axes"][axis]
        check_axis_value(self.config, axis, value)
        self.checkpoint()
        self.positions[axis] = float(value)
        if self._act("move %s to %g   (%s/%s)" % (axis, value, spec["device"], spec["attribute"])):
            self.gateway.write_attribute(spec["device"], spec["attribute"], float(value))
            self._wait_idle(spec["device"], set(motors["moving_states"]), motors["move_timeout_s"])

    def set_photon_energy(self, value):
        spec = self.config["photon_energy"]
        self.checkpoint()
        self.photon_energy = float(value)
        if self._act("set photon energy to %g eV   (%s/%s)" % (value, spec["device"], spec["attribute"])):
            self.gateway.write_attribute(spec["device"], spec["attribute"], float(value))
            self._wait_idle(spec["device"], set(spec["moving_states"]), spec["move_timeout_s"])

    def set_polarisation(self, value):
        """Polarisation through the beamline energy device (config/acquisition.json, "polarisation")."""
        spec = self.config.get("polarisation") or {}
        if not spec.get("device"):
            raise ScanError("No 'polarisation' block in config/acquisition.json")
        self.checkpoint()
        if self._act("set polarisation to %s   (%s/%s)" % (value, spec["device"], spec["command"])):
            self.gateway.command(spec["device"], spec["command"], value)
            self._wait_idle(spec["device"], set(spec.get("moving_states", ["MOVING", "RUNNING"])),
                            spec.get("move_timeout_s", 600))

    # ---- analyser --------------------------------------------------------
    def configure(self, region, detector=None):
        self.checkpoint()
        kind = region_mode(region)
        mode = "swept %g..%g eV step %g" % (region.get("low_energy") or 0, region.get("high_energy") or 0,
                                           region.get("energy_step") or 0) if kind == "swept" \
            else "%s at %g eV" % (kind, region.get("fix_energy") or 0)
        if self._act("configure analyser: %s, pass energy %s, lens %s, step time %s ms x %s scans" % (
                mode, region.get("pass_energy"), region.get("lens_mode"), region.get("step_time_ms"),
                region.get("n_scans"))):
            self.analyser.configure(region, detector)

    def set_deflector_x(self, value):
        self.checkpoint()
        if self._act("set analyser DeflX to %g" % value):
            self.analyser.set_deflector_x(value)

    def acquire(self, dwell_s=None, x=None, y=None):
        self.checkpoint()
        self.actions += 1
        if self.dry:
            return {"spectrum": [], "axis": [], "total": 0.0}
        result = self.analyser.acquire(dwell_s, {"photon_energy": self.photon_energy, "x": x, "y": y,
                                                 "positions": dict(self.positions),
                                                 "stop_asked": self.manager._stop.is_set,
                                                 "on_frame": self.manager._frame})
        if self.manager._stop.is_set():                 # STOP during the acquisition: the analyser was stopped
            raise ScanStopped()
        return result

    def wait(self, seconds):
        """Integration or settling time. Skipped in a dry run."""
        self.checkpoint()
        if seconds and self._act("wait %.3g s" % seconds):
            end = time.time() + float(seconds)
            while time.time() < end:
                self.checkpoint()
                time.sleep(min(0.1, max(0.0, end - time.time())))

    def read_value(self, device, attribute):
        """Read one attribute (reading is always allowed). Returns None in a dry run."""
        self.actions += 1
        if self.dry:
            self.say("[dry run] read %s/%s" % (device, attribute))
            return None
        return self.gateway.read_attribute(device, attribute)["value"]

    def read_counters(self, names):
        out = {}
        if self.dry:
            return out
        for name in names:
            spec = self.config.get("counters", {}).get(name)
            if isinstance(spec, dict):
                try:
                    out[name] = self.gateway.read_attribute(spec["device"], spec["attribute"])["value"]
                except Exception as exc:
                    out[name] = None
                    self.say("counter %s not read: %s" % (name, str(exc).splitlines()[0]))
        return out

    # ---- recording -------------------------------------------------------
    def record(self, command):
        """One RecordingManager command (StartRecording, NewFile...), if recording is enabled."""
        spec = self.config.get("recording", {})
        if not spec.get("enabled"):
            return
        if self._act("recording: %s   (%s)" % (command, spec["device"])):
            self.gateway.command(spec["device"], command)

    def record_write(self, attribute, value):
        """Write one RecordingManager attribute (expName, acqName, rootNode, mbsRegion), if recording is enabled."""
        spec = self.config.get("recording", {})
        if not spec.get("enabled") or value is None:
            return
        if self._act("recording: %s = %r   (%s)" % (attribute, value, spec["device"])):
            self.gateway.write_attribute(spec["device"], attribute, value)

    def start_recording(self, scan_id):
        """As the COOX sequences (.moml, 2026-11-12): expName, acqName, rootNode, then StartRecording."""
        names = (self.config.get("recording", {}).get("names") or {}).get(scan_id) or {}
        for attribute in ("expName", "acqName", "rootNode"):
            self.record_write(attribute, names.get(attribute))
        self.record("StartRecording")

    def start_region(self, region_number):
        """Before the points of one region, as Multi_ARPES_DeflX.moml: mbsRegion, RecordDefaultList,
        then wait until the RecordingManager is STANDBY again (10 s at most)."""
        spec = self.config.get("recording", {})
        self.record_write("mbsRegion", int(region_number))
        self.record("RecordDefaultList")
        if spec.get("enabled") and not self.dry:
            deadline = time.time() + 10.0
            while time.time() < deadline:
                self.checkpoint()
                try:
                    if self.gateway.read_state(spec["device"])[0] == "STANDBY":
                        break
                except Exception:
                    break
                time.sleep(0.2)

    def end_recording(self):
        self.record("RecordPostAcqList")
        self.record("EndRecording")


class ScanManager(object):
    """One per process. States: idle, running, paused, stopping, finished, stopped, failed."""

    def __init__(self, gateway, config=None):
        from . import scans
        self.gateway = gateway
        self.config = config or load_config()
        self.scans = {s.id: s for s in scans.ALL}
        self._lock = threading.RLock()
        self._stop, self._resume = threading.Event(), threading.Event()
        self._resume.set()
        self._thread = None
        self._listeners = []
        self._status = {"state": "idle", "scan": None, "dry_run": False, "done": 0, "total": 0,
                        "message": "", "result_file": None, "started": None, "log": [],
                        "queue": None}             # queue: {"index", "count", "title"} while a scan list runs
        self.points = []                    # records of the current / last scan
        self.live = LiveFile()              # the same records, for the Data viewer program

    # ---- public ----------------------------------------------------------
    def listen(self, callback):
        """callback(event, payload) is called from the scan thread.
        event: "status" (payload = status dict) or "point" (payload = point record)."""
        self._listeners.append(callback)

    def describe(self, include_queue_only=True):
        return [s.schema(self.config) for s in self.scans.values() if include_queue_only or not s.queue_only]

    def set_recording(self, flag):
        """NeXus recording through the RecordingManager for the next scans (not written to the file)."""
        self.config.setdefault("recording", {})["enabled"] = bool(flag)

    def recording_enabled(self):
        return bool(self.config.get("recording", {}).get("enabled"))

    def status(self):
        with self._lock:
            out = dict(self._status)
            out["log"] = list(self._status["log"][-40:])
            return out

    def is_busy(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, scan_id, params, dry_run=False):
        """One scan."""
        return self.start_queue([{"scan": scan_id, "parameters": params or {}}], dry_run, single=True)

    def start_queue(self, items, dry_run=False, single=False):
        """A list of scans run one after the other: items = [{"scan": id, "parameters": {...}}, ...].
        Every item is checked before the first one starts."""
        if not items:
            raise ScanError("The scan list is empty")
        plan, total = [], 0
        for number, item in enumerate(items, 1):
            scan_id = item.get("scan")
            if scan_id not in self.scans:
                raise ScanError("Unknown scan '%s'. Known: %s" % (scan_id, ", ".join(sorted(self.scans))))
            scan = self.scans[scan_id]
            if not single and not scan.in_queue:
                raise ScanError("Step %d: '%s' cannot be put in a scan list" % (number, scan.title))
            try:
                params = scan.clean(item.get("parameters") or {}, self.config)   # validation, defaults
            except ScanError as exc:
                raise ScanError(str(exc) if single else "Step %d (%s): %s" % (number, scan.title, exc))
            count = scan.count(params)
            if count <= 0:
                raise ScanError("%sNothing to do: no point in this scan (check the enabled rows and the ranges)"
                                % ("" if single else "Step %d (%s): " % (number, scan.title)))
            total += count
            plan.append((scan, params, count))
        if total > int(self.config.get("max_points", 20000)):
            raise ScanError("%d points: more than max_points (%s)" % (total, self.config.get("max_points")))
        if not dry_run and self.gateway.read_only:
            raise ReadOnlyError("Read-only mode: the scan was NOT started. A dry run is possible.")
        with self._lock:
            if self.is_busy():
                raise ScanError("A scan is already running")
            self._stop.clear()
            self._resume.set()
            self.points = []
            self._status.update(state="running", scan=plan[0][0].id if single else "custom", dry_run=bool(dry_run),
                                done=0, total=total, message="", result_file=None,
                                started=time.strftime("%Y-%m-%d %H:%M:%S"), log=[],
                                queue=None if single else {"index": 0, "count": len(plan), "title": ""})
            self._thread = threading.Thread(target=self._run, args=(plan, bool(dry_run), single),
                                            name="scan", daemon=True)
            self._thread.start()
        return self.status()

    def pause(self):
        if self.is_busy():
            self._resume.clear()
            self._set(state="paused")
            self.live.write("status", {"state": "paused"})
        return self.status()

    def resume(self):
        if self.is_busy():
            self._resume.set()
            self._set(state="running")
            self.live.write("status", {"state": "running"})
        return self.status()

    def stop(self):
        if self.is_busy():
            self._stop.set()
            self._resume.set()
            self._set(state="stopping")
            self.live.write("status", {"state": "stopping"})
        return self.status()

    # ---- scan thread -----------------------------------------------------
    def _run(self, plan, dry, single):
        ctx = ScanContext(self, self.gateway, self.config, None, dry)
        self._dry = dry
        state, message, result_file, done_before = "finished", "", None, 0
        grand_total = sum(c for _, _, c in plan)
        for number, (scan, params, count) in enumerate(plan, 1):
            # first: the Data viewer learns that a scan (or a step of the list) starts; its log lines follow
            self._view, self._last_frame = scan.view, 0.0
            self.live.write("start", {"scan": scan.id, "title": scan.title, "dry_run": dry, "step": number,
                                      "view": scan.view,
                                      "steps": len(plan), "saved": bool(scan.save_result and not dry),
                                      "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                                      "backend": self.gateway.backend.name, "total": grand_total,
                                      "parameters": {k: v for k, v in params.items() if not k.startswith("_")}},
                            new=number == 1)
            if not single:
                with self._lock:
                    self._status["queue"] = {"index": number, "count": len(plan), "title": scan.title}
                self._log("---- step %d of %d: %s" % (number, len(plan), scan.title))
            self._log("%s%s" % (scan.title, "  (dry run: nothing is sent)" if dry else ""))
            self._offset = done_before
            first_point = len(self.points)
            try:
                summary = scan.run(ctx, params)             # a scan may return a one-line result
                state, message = "finished", "%d points" % (len(self.points) - first_point)
                if summary:
                    message += ".  " + summary
            except ScanStopped:
                state, message = "stopped", "Stopped by the user after %d points" % (len(self.points) - first_point)
            except ReadOnlyError as exc:
                state, message = "failed", str(exc)
            except (ScanError, AnalyserError) as exc:
                state, message = "failed", str(exc)
            except Exception as exc:                        # Tango errors, bugs: report, never crash the program
                log.exception("scan failed")
                state, message = "failed", "%s: %s" % (type(exc).__name__, str(exc).strip().splitlines()[0]
                                                      if str(exc).strip() else "")
            if state != "finished" and ctx._analyser is not None and not dry:
                ctx._analyser.abort()
            if not dry and len(self.points) > first_point and not scan.save_result:
                self._log("test run: nothing saved")
            elif not dry and len(self.points) > first_point:
                try:
                    result_file = self._save(scan, params, state, self.points[first_point:])
                    self._log("saved: %s" % os.path.basename(result_file))
                except OSError as exc:
                    message += "  (result not saved: %s)" % exc
            self.live.write("end", {"scan": scan.id, "state": state, "message": message,
                                    "result_file": os.path.basename(result_file) if result_file else None})
            done_before += count
            if not single:
                self._log("step %d %s: %s" % (number, state.upper(), message))
            if state != "finished":
                if not single and number < len(plan):
                    message += "  -  the %d remaining step(s) of the list were NOT run" % (len(plan) - number)
                break
        if not single and state == "finished":
            message = "%d steps done, %d points" % (len(plan), len(self.points))
        if dry:
            message += "  -  dry run: %d actions listed, nothing sent" % ctx.actions
        self._log("%s: %s" % (state.upper(), message))
        self._set(state=state, message=message, result_file=result_file)
        self.live.write("status", {"state": state, "message": message, "final": True})

    def _save(self, scan, params, state, points):
        os.makedirs(RESULTS, exist_ok=True)
        stem = "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), scan.id)
        path = os.path.join(RESULTS, stem + ".json")
        cuts_file = self._save_cuts(os.path.join(RESULTS, stem + ".npz"), points)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"scan": scan.id, "title": scan.title, "view": scan.view, "state": state,
                       "backend": self.gateway.backend.name,
                       "started": self._status["started"], "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "parameters": {k: v for k, v in params.items() if not k.startswith("_")},
                       "cuts_file": cuts_file, "points": points}, fh)
        return path

    def _save_cuts(self, path, points):
        """The binned 2D cuts of the saved points, in one compressed .npz (keys = the "cut" names
        of the points). None if there are none or saving them is switched off."""
        if not self.config.get("live_data", {}).get("save_cuts", True) or livedata.np is None:
            return None
        arrays = {}
        for record in points:
            name = record.get("cut")
            if name:
                arr = livedata.load_array(os.path.join(LIVE_DIR, name))
                if arr is not None:
                    arrays[name[:-4]] = arr
        if not arrays:
            return None
        try:
            livedata.np.savez_compressed(path, **arrays)
        except OSError as exc:
            self._log("2D cuts not saved: %s" % exc)
            return None
        return os.path.basename(path)

    def _wait_if_paused(self):
        while not self._resume.wait(0.2):
            if self._stop.is_set():
                return

    def _log(self, text):
        line = "%s  %s" % (time.strftime("%H:%M:%S"), text)
        with self._lock:
            self._status["log"].append(line)
            del self._status["log"][:-500]
        log.info(text)
        self.live.write("log", {"line": line})
        self._emit("status", self.status())

    def _set(self, **changes):
        with self._lock:
            self._status.update(changes)
        self._emit("status", self.status())

    def _frame(self, image, energies=None, angles=None):
        """The cut being integrated (called by the analyser during an acquisition): full size to
        frame.npy, and a "frame" record so that the Data viewer reloads it. At most one per second
        (analyser.live_image_period_s)."""
        period = float(self.config.get("analyser", {}).get("live_image_period_s", 1.0))
        if time.time() - getattr(self, "_last_frame", 0.0) < period * 0.5:
            return
        arr = livedata.as_image(image)
        if arr is None or not livedata.save_array(os.path.join(LIVE_DIR, FRAME_FILE), arr):
            return
        self._last_frame = time.time()
        self.live.write("frame", {"frame": FRAME_FILE, "energies": energies, "angles": angles,
                                  "point": len(self.points) + 1, "total": float(arr.sum()), "final": False})

    def _take_cut(self, record):
        """A point that carries the analyser image: the image goes to the live folder (full size as the
        last frame, binned as cut_<n>.npy), the record keeps only the file name and the axes."""
        image = record.pop("image", None)
        energies, angles = record.pop("energies", None), record.pop("angles", None)
        arr = livedata.as_image(image)
        if arr is None:
            return
        if livedata.save_array(os.path.join(LIVE_DIR, FRAME_FILE), arr):
            self.live.write("frame", {"frame": FRAME_FILE, "energies": energies, "angles": angles,
                                      "point": len(self.points) + 1, "total": float(arr.sum()), "final": True})
        cfg = self.config.get("live_data", {})
        raster = getattr(self, "_view", "") == "raster"
        small, angles, energies = livedata.reduce_cut(
            arr, angles, energies,
            cfg.get("raster_max_angles" if raster else "max_angles", 60 if raster else livedata.DEFAULT_MAX_ANGLES),
            cfg.get("raster_max_energies" if raster else "max_energies", 200 if raster else livedata.DEFAULT_MAX_ENERGIES))
        name = "cut_%05d.npy" % (len(self.points) + 1)
        if livedata.save_array(os.path.join(LIVE_DIR, name), small):
            record.update(cut=name, energies=energies, angles=angles)

    def _point(self, record, done, total):
        if "image" in record:
            self._take_cut(record)
        self.points.append(record)
        self.live.write("point", dict(record, _done=getattr(self, "_offset", 0) + done))
        with self._lock:
            self._status.update(done=getattr(self, "_offset", 0) + done)
        self._emit("point", record)
        self._emit("status", self.status())

    def _emit(self, event, payload):
        for callback in list(self._listeners):
            try:
                callback(event, payload)
            except Exception:
                pass
