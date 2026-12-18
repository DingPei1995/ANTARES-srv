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

The acquisition mode (config/acquisition.json "acquisition_mode", acquisition/modes.py) decides
how the analyser is reached (Tango device, or the TCP server of GenAcqTE.vi) and where the data go
(acquisition/storage.py: RecordingManager on the server, or files on this PC). The scans do not
know the mode: they call the same context methods.
"""
import json
import logging
import os
import threading
import time

from tango_access.gateway import ReadOnlyError

from . import (beam_watch, comm, data_format, livedata, modes, nexus_file, position_lock, preflight, ruche_link,
               scan_lock, scan_timing, scanserver, storage)
from .analyser import AnalyserError, make_analyser, region_mode

log = logging.getLogger("antares.scan")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "scan_results")


# The live folder is where the Data viewer (a program of its own) reads the scan in progress: a program hosting the
# engine (the Beamtime Assistant) must not move it, or the viewer sees nothing. ANTARES_LIVE_DIR: tests only.
LIVE_DIR = os.environ.get("ANTARES_LIVE_DIR") or os.path.join(RESULTS, "_live")
LIVE_FILE = os.path.join(LIVE_DIR, "live.jsonl")
FRAME_FILE = "frame.npy"                    # the cut being integrated now (full size), in LIVE_DIR
# ScanManager.setup: the end station as it is (config "setup"): beam and focusing optic, beam without optic (ZP and
# capillary parked), or neither (a test without beam)
SETUPS = ("normal", "beam_no_optic", "no_beam_no_optic")
SETUP_TITLES = {"normal": "Normal: beam on the sample, ZP or capillary in place",
                "beam_no_optic": "Beam, no optic: ZP and capillary parked",
                "no_beam_no_optic": "Test: no beam, no ZP / capillary"}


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


def resolve_polarisation(config, undulator, value):
    """(device, number, name) for a polarisation given by name (LH, LV, CR...) or number, on the undulator
    in use. The two undulators number the polarisations differently (config/acquisition.json, "polarisation")."""
    spec = config.get("polarisation") or {}
    undulators = spec.get("undulators") or {}
    if not undulators:
        raise ScanError("No 'polarisation' block in config/acquisition.json")
    if undulator not in undulators:
        raise ScanError("Polarisation: select the undulator in use first (HU60 or HU256, in the Beamline window); "
                        "now: %s" % (undulator or "none"))
    values = undulators[undulator]["values"]
    text = str(value).strip()
    names = {k.upper(): k for k in values}
    if text.upper() in names:
        name = names[text.upper()]
        return undulators[undulator]["device"], int(values[name]), name
    try:
        number = int(float(text))
    except ValueError:
        number = None
    for name, code in values.items():
        if number is not None and int(code) == number and float(text) == number:
            return undulators[undulator]["device"], number, name
    raise ScanError("Polarisation '%s' is not known for %s. Accepted: %s" % (
        text, undulator, ", ".join("%s (%d)" % (k, v) for k, v in values.items())))


def polarisation_warning(config, undulator, polarisation, energies):
    """Text of a warning when, on that undulator, the polarisation (name) cannot be reached at one of the photon
    energies (eV) ('energy_ranges', flux curves) or the beam intensity drops a lot there ('intensity_drop_above');
    from config/acquisition.json. None when all is fine or not known."""
    energies = [float(e) for e in energies if e is not None]
    spec = (config.get("polarisation") or {}).get("undulators", {}).get(undulator)
    if not spec or not energies:
        return None
    out = []
    names = {k.upper(): k for k in spec.get("values", {})}
    name = names.get(str(polarisation).strip().upper()) if polarisation else None
    ranges = spec.get("energy_ranges", {})
    if name is None:                                    # not given, or not a polarisation of this undulator
        pass
    elif name not in ranges:
        out.append("WARNING: no known energy range for polarisation %s on %s: check that it can be reached at %s eV."
                   % (name, undulator, " .. ".join("%g" % e for e in sorted({min(energies), max(energies)}))))
    else:
        low, high = float(min(ranges[name])), float(max(ranges[name]))
        outside = sorted({e for e in energies if not low <= e <= high})
        if outside:
            out.append("WARNING: polarisation %s of %s gives flux only from %g to %g eV (flux curves); %s eV %s "
                       "outside: little or no beam. %s" % (
                           name, undulator, low, high, ", ".join("%g" % e for e in outside[:5]) +
                           (" ..." if len(outside) > 5 else ""), "is" if len(outside) == 1 else "are",
                           _possible(spec, energies, undulator)))
    drop = spec.get("intensity_drop_above")
    if drop is not None and max(energies) > float(drop):
        out.append("WARNING: %s above %g eV (here up to %g eV): the beam intensity drops a lot." % (
            undulator, float(drop), max(energies)))
    return " ".join(out) or None


def _possible(spec, energies, undulator):
    ranges, values = spec.get("energy_ranges", {}), spec.get("values", {})
    good = [n for n, r in ranges.items() if n in values and all(min(r) <= e <= max(r) for e in energies)]
    return ("Possible on %s here: %s." % (undulator, ", ".join(good))) if good else \
        "No polarisation of %s covers these energies." % undulator


def dry_run_dir():
    """Where dry runs write (never into the viewer's live folder): scan_results/_dry_run/."""
    return os.path.join(RESULTS, "_dry_run")


class LiveFile(object):
    """What the running scan produces, one JSON object per line, for the Data viewer (a separate
    program: it follows this file, so that large data never slows the control windows down).
    A scratch file: it is emptied at the start of every scan or test run, and the 2D cuts of the
    previous scan (.npy next to it, see livedata.py) are removed. Errors are ignored.
    The folder is taken when the file is opened (LIVE_DIR, or dry_run_dir() for dry runs), so that a
    program or a test that moves LIVE_DIR moves the file too."""

    def __init__(self, path=None, dry=False):
        self._path, self.dry, self._fh, self._lock = path, dry, None, threading.Lock()

    @property
    def path(self):
        if self._path:
            return self._path
        return os.path.join(dry_run_dir() if self.dry else LIVE_DIR, "live.jsonl")

    def write(self, kind, record, new=False):
        with self._lock:
            self._write(kind, record, new)

    def _write(self, kind, record, new):
        try:
            if new or self._fh is None:
                self.close()
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                if new and not self.dry:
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


def errors_short(exc):
    from tango_access import errors
    return errors.short(exc)


class ScanStopped(Exception):
    pass


class ScanRewind(Exception):
    """The beam is back after a loss: the scan loop goes back a few points (generic._Runner); raised by
    ScanContext.checkpoint only inside a loop that can go back."""


class ScanError(Exception):
    pass


def load_config():
    """config/acquisition.json, with the parts that depend on the acquisition mode filled in."""
    with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
        config = json.load(fh)
    try:                                                # the place (config/site.json): its acquisition settings
        from config import site
        config = site.merge(config, site.overlay("acquisition"))
    except ImportError:                                 # a copy without config/site.py
        pass
    try:                                                # the motor limits typed by the staff, when switched on
        from config import motor_limits
        config = motor_limits.apply(config)
    except ImportError:
        pass
    return modes.apply_mode(config)


class PointTiming(object):
    """Where the time of the points of one scan step goes (the scan log: after points 1 and 10, every 100 points,
    at the end), to find on the beamline what makes a scan slow: the moves, the analyser itself (from Start to its
    end, against the time set: Frames x NoScans), the reading of its image (and its size), the live frames read
    while it integrates, the saving of the point (files, Data viewer), and the rest (DeflX, waits, reads)."""
    PARTS = (("moves", "moves"), ("analyser", "analyser"), ("image", "image read"), ("frames", "live frames"),
             ("recorded", "recorded"), ("saving", "saving"))

    def __init__(self):
        self.start, self.points, self.sums, self.expected, self.shape, self.frames = time.time(), 0, {}, 0.0, None, 0

    def add(self, part, seconds):
        self.sums[part] = self.sums.get(part, 0.0) + max(0.0, float(seconds))

    def acquired(self, timing):
        """The "_timing" of an analyser result (analyser.acquire)."""
        if not timing:
            return
        self.add("analyser", timing.get("analyser_s") or 0.0)
        self.add("image", timing.get("image_s") or 0.0)
        self.add("frames", timing.get("frames_s") or 0.0)
        self.frames += int(timing.get("frames") or 0)
        self.expected += float(timing.get("expected_s") or 0.0)
        self.shape = timing.get("image_shape") or self.shape

    def due(self):
        return self.points in (1, 10) or (self.points and self.points % 100 == 0)

    def line(self):
        n = self.points
        if not n:
            return None
        wall = (time.time() - self.start) / n
        parts = []
        for key, label in self.PARTS:
            if key not in self.sums:
                continue
            text = "%s %.3f s" % (label, self.sums[key] / n)
            if key == "analyser" and self.expected:
                text += " (set %.3f s)" % (self.expected / n)
            elif key == "image" and self.shape:
                text += " (%s)" % " x ".join(str(v) for v in self.shape)
            elif key == "frames":
                text += " (%.1f per point)" % (self.frames / float(n))
            parts.append(text)
        other = wall - sum(self.sums.values()) / n
        parts.append("other %.3f s" % max(0.0, other))
        return "time per point (mean of %d): %.3f s = %s" % (n, wall, ", ".join(parts))


SIMULATED = ("simulation", "twin")     # nothing moves: no scan lock (twin: the Beamtime Assistant's digital twin)


class ScanContext(object):
    def __init__(self, manager, gateway, config, analyser, dry):
        self.manager, self.gateway, self.config, self._analyser, self.dry = manager, gateway, config, analyser, dry
        self.positions = {}                 # axis name -> last value set by the scan
        self.read_positions = {}            # axis name -> position read back after its last move
        self.photon_energy = None
        self.polarisation = None            # name of the last polarisation set by the scan list
        self.exit_slit = None               # last exit slit aperture set by an energy-dependent scan
        self.exit_slit_before = None        # the aperture read before the energy-dependent scan (its default)
        self.actions = 0
        self.scan_id = None
        self.store = storage.NoStorage()                # where the points of the current step are written
        self.nexus = None                               # the .nxs file of the current step (nexus_file.py)
        self.plan = None                                # the generic plan being run (generic.execute)
        self._acquired = False                          # the next point() follows an analyser acquisition
        self.timing = PointTiming()                     # where the time of the points goes (scan log)
        self.step_points = 0                            # points of the current step recorded (beam loss: going back)
        self.rewind_ok = False                          # inside a loop that can go back (generic._Runner)
        self.recorded = []                              # Data format: the attributes read at every point

    # ---- the storage of one scan step ---------------------------------------
    @property
    def points_by_scanserver(self):
        """The ScanServer makes the points of this scan (scanserver.scans.<id>.points_by, tango mode). Not in
        simulation: the ScanServer is not simulated, so the scan is stepped by this program there."""
        if not scanserver.uses_scanserver(self.config, self.scan_id):
            return False
        if self.gateway.backend.name == "simulation":
            if not getattr(self, "_said_sim_scanserver", False):
                self._said_sim_scanserver = True
                self.say("simulation: the points are stepped by this program (on the beamline the ScanServer "
                         "makes them)")
            return False
        return True

    def begin_scan(self, scan, params):
        """Called by the manager before each scan step."""
        self.scan_id = scan.id
        self.step_points = 0
        self.timing = PointTiming()
        self.counter = scan_timing.Counter()             # moves and waits of this step (scan_timing.record)
        self._step = (scan, params)
        self.store = storage.NoStorage()
        if self.config.get("_mode", {}).get("storage") == "local" and scan.save_result:
            if self.dry:
                self.say("[dry run] data would be saved on this PC in %s" % modes.local_folder(self.config))
            else:
                self.store = storage.LocalStorage(self.config, self.config["_mode"].get("label", "direct"))
                self.store.begin(scan, params)
                self.say("data saved on this PC: %s" % self.store.where)
        self.nexus, self.plan = None, None
        fmt = data_format.current(self.config)          # the card Data format (the config's lists by default)
        self.recorded = fmt["per_point"] if scan.save_result else []
        if self.recorded:
            self.say("read at every point (Data format): %s" % ", ".join(data_format.name_of(i) for i in self.recorded))
        if scan.save_result and nexus_file.enabled(self.config):
            if self.dry:
                link = ruche_link.current()
                self.say("[dry run] a NeXus file would be written in %s" % (
                    "the Ruche project folder (%s)" % link.describe() if link.connected else
                    nexus_file.folder_of(self.config)))
            else:
                try:
                    link = ruche_link.current()
                    if link.connected and not os.environ.get("ANTARES_NEXUS_DIR"):
                        # the data connection alone: nothing is read from the SOLEIL data recorder (RecordingManager)
                        folder = link.staging_dir()     # srv5 staging moved to Ruche after; com-antares: Ruche itself
                        where = ("Ruche project folder directly (com-antares): %s" if link.direct else
                                 "srv5 staging, moved to Ruche at the end: %s") % link.describe()
                        paths = {"root_file_name": link.prefix or link.default_prefix(),
                                 "source": "the data connection (file name prefix)"}
                    else:                               # no data connection (development, simulation): local
                        folder, where = nexus_file.choose_folder(self.config)
                        paths = {"root_file_name": "", "source": "no data connection"}
                    self.nexus = nexus_file.NexusFile(self.config, folder, paths.get("root_file_name", ""))
                    self.nexus.begin(scan, params, {"setup": self.manager.setup, "backend": self.gateway.backend.name,
                                                    "mode": self.config.get("_mode", {}).get("mode", ""),
                                                    "data_format": fmt})
                    try:                                # the positions not scanned, as COOX's files have them
                        undulator = self._undulator()
                        self.nexus.set_snapshot(nexus_file.read_snapshot(
                            self.config, self.gateway, undulator,
                            self.manager.current_polarisation(undulator) if undulator else None, fmt["snapshot"]))
                    except Exception as exc:            # noqa: BLE001 (the data matter more than the positions)
                        self.say("NeXus file: the beamline's positions were not read (%s)" % exc)
                    self.say("NeXus file (written point by point, in the background): %s   [%s; names from %s]" % (
                        self.nexus.path, where, paths.get("source") or "nothing"))
                    if link.connected:
                        link.busy("writing", "scan running: writing %s" % self.nexus.path)
                except Exception as exc:                # noqa: BLE001 (no h5py, no folder, disk full...)
                    self.nexus = None
                    if ruche_link.current().connected:
                        ruche_link.current().failed("writing", "the NeXus file cannot be written: %s" % exc)
                    if (self.config.get("nexus_file") or {}).get("required", True):
                        raise ScanError("the NeXus file cannot be written (%s: %s); the scan was NOT started. "
                                        "Folder: %s" % (type(exc).__name__, exc, nexus_file.folder_of(self.config)))
                    self.say("WARNING: NO NeXus file for this scan (%s: %s)" % (type(exc).__name__, exc))
        return self.store

    def end_scan(self, state, message):
        if not self.dry and self.timing.points and not self.timing.due():
            self.say(self.timing.line())
        try:
            self.store.end(state, message)
        except Exception as exc:                        # the scan is over: report, never raise
            self.say("local data: closing failed (%s)" % exc)
        where, self.store = self.store.where, storage.NoStorage()
        if self.nexus is not None:
            try:
                path = self.nexus.end(state, message)
                self.say("NeXus file closed: %s (%d points, %s)" % (path, self.nexus.count, state))
            except Exception as exc:                    # noqa: BLE001 (its points are already in the file)
                self.say("NeXus file: closing failed (%s); its points are in the file" % exc)
            self._nexus_notices()
            folder, nexus, self.nexus = self.nexus.folder, self.nexus, None
            if not self.dry and getattr(self, "_step", None) is not None:
                try:                                    # how long it really took (scan_timing.py)
                    scan_timing.record(self, self._step[0], self._step[1], state, nexus.path)
                except Exception as exc:                # noqa: BLE001 (a record must never disturb the scan's end)
                    self.say("scan timing not recorded (%s)" % exc)
            link = ruche_link.current()
            link.idle("writing")
            if nexus.rescue is not None:                # the end of the scan is in a rescue file on this computer
                self.say("DATA IN TWO FILES: points 1 to %d in %s, points %d to %d in the RESCUE FILE %s (this "
                         "computer). Copy the rescue file to the project folder when the data disk is back."
                         % (nexus.rescue["from_point"] - 1, nexus.rescue["first_path"], nexus.rescue["from_point"],
                            nexus.count, nexus.rescue["path"]))
                self.manager.sync_thread = None
                return where
            link.succeeded("writing")
            if link.connected and os.path.abspath(folder) == os.path.abspath(link.staging_dir()):
                self.manager.sync_thread = link.after_scan(nexus.path, self.say)
            else:
                self.manager.sync_thread = None
        return where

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
        """Call between steps: honours Stop and Pause (and, after a beam loss, going back a few points)."""
        self.manager._wait_if_paused()
        if self.manager._stop.is_set():
            raise ScanStopped()
        if self.rewind_ok and self.manager._rewind is not None:
            raise ScanRewind()

    def take_rewind(self):
        """After a beam loss: the number of points of this step to keep (the others are measured again), or None."""
        with self.manager._lock:
            keep, self.manager._rewind = self.manager._rewind, None
        return keep

    def forget(self, drop):
        """The last `drop` points of this step are measured again: out of the data (local storage, NeXus file,
        the result, the Data viewer)."""
        drop = min(int(drop), self.step_points)
        if drop <= 0:
            return 0
        keep = self.step_points - drop
        self.step_points = keep
        manager = self.manager
        del manager.points[len(manager.points) - min(drop, len(manager.points)):]
        try:
            self.store.rewind(keep)
        except Exception as exc:                        # noqa: BLE001 (the data of the points measured again follow)
            self.say("local data: the points measured again could not be removed (%s)" % exc)
        if self.nexus is not None:
            self.nexus.drop(drop)
        done = getattr(manager, "_offset", 0) + keep
        with manager._lock:
            manager._status.update(done=done)
        manager.live.write("rewind", {"drop": drop, "_done": done})
        self.say("BEAM: going back %d point(s): measured again from point %d" % (drop, keep + 1))
        return drop

    def _act(self, text):
        self.actions += 1
        if self.dry:
            self.say("[dry run] " + text)
        return not self.dry

    def point(self, record, done, total):
        """One finished point. First the storage of the mode gets it (full image), then the Data viewer
        and the result (binned cut)."""
        counter = getattr(self, "counter", None)
        if counter is not None and (self._acquired or record.get("by") == "scanserver"):
            counter.measure_s += getattr(self, "_region_s", 0.0)    # the time asked: step time x Nb scans
            if getattr(self, "_region_swept", False):                # (x the energy steps of a sweep)
                counter.swept_measure_s += getattr(self, "_region_s", 0.0)
        self._acquired = False
        record = dict(record)
        lock = getattr(self.manager, "_position_lock", None)
        note = lock.take_note() if lock is not None else None
        if note:                                        # a correction was made just before this point
            record["correction"] = note
        record.setdefault("positions", dict(self.positions))
        if self.read_positions:
            record.setdefault("read", dict(self.read_positions))
        plan = getattr(self, "plan", None)
        if plan is not None and plan.axes:              # the exact position of the point (read back), not only the
            for key, axis in zip(("x", "y"), plan.axes):  # commanded value
                if axis.name in self.read_positions and key in record:
                    record.setdefault(key + "_read", self.read_positions[axis.name])
        if self.photon_energy is not None:
            record.setdefault("photon_energy", self.photon_energy)
        if getattr(self, "recorded", None) and not self.dry:     # Data format: read at every point
            reading = time.time()
            # merged with what the scan itself recorded (the detectors of a Beamline scan)
            record["recorded"] = dict(data_format.read_point(self.gateway, self.recorded), **(record.get("recorded") or {}))
            self.timing.add("recorded", time.time() - reading)
        saving = time.time()
        self.step_points = done
        if not self.dry:
            try:
                self.store.point(done, record)
            except Exception as exc:                    # a full disk must not leave the analyser running
                raise ScanError("local data of point %d not written: %s" % (done, exc))
            if self.nexus is not None:
                try:
                    self.nexus.point(done, record, getattr(self, "plan", None))
                except Exception as exc:                # noqa: BLE001 (the points before stay in the file)
                    self._nexus_notices()
                    raise ScanError("NeXus file: point %d not written (%s: %s)" % (done, type(exc).__name__, exc))
                self._nexus_notices()
        self.manager._point(record, done, total)
        if not self.dry:
            self.timing.add("saving", time.time() - saving)
            self.timing.points += 1
            if self.timing.due():
                self.say(self.timing.line())

    def _nexus_notices(self):
        """What the NeXus writer has to say (the data disk lost, a rescue file): in the scan log and on the Data
        storage light."""
        for line in self.nexus.take_notices() if self.nexus is not None else []:
            self.say(line)
            try:
                link = ruche_link.current()
                if link.connected:
                    link.failed("writing", line)
            except Exception:                           # noqa: BLE001 (the log line is what matters)
                pass

    def between_points(self, plan):
        """The automatic corrections (position_lock.py), after a point is measured and written, before the next one.
        True when the analyser was used (the caller sets its region again)."""
        lock = getattr(self.manager, "_position_lock", None)
        if lock is None or self.dry:
            return False
        self.checkpoint()
        return lock.between_points(self, plan)

    # ---- motion ----------------------------------------------------------
    def _grace(self):
        return comm.grace_of(self.config)

    def _unknown_states(self):
        """States that say nothing about the move: the device lost its controller (UNKNOWN), or is starting again
        (INIT). Waited for like a lost contact (communication.grace_s), never taken as the end of the move."""
        return {s.upper() for s in (self.config.get("communication") or {}).get("unknown_states", ["UNKNOWN", "INIT"])}

    def _wait_idle(self, device, moving, timeout):
        """Until `device` leaves the moving states. A state that cannot be read (timeout, server unreachable) or is
        UNKNOWN / INIT is NOT the end of the move: it is waited for, at most communication.grace_s (stability check,
        2026-12-15: before, one read that failed ended the scan, and UNKNOWN was taken as 'arrived'). FAULT ends the
        scan at once. Still moving after `timeout`: the axis is stopped (motors.stop_on_timeout) and the scan ends."""
        deadline = time.time() + float(timeout)
        moving = {str(s).upper() for s in moving}
        grace, lost, why = self._grace(), None, ""
        time.sleep(0.05)
        while True:
            self.checkpoint()
            try:
                state = str(self.gateway.read_state(device)[0]).upper()
                why = state
            except Exception as exc:                    # noqa: BLE001 (a connection error is waited for)
                if not comm.transient(exc):
                    raise
                state, why = None, errors_short(exc)
            if state == "FAULT":
                raise ScanError("%s is in FAULT" % device)
            if state is None or state in self._unknown_states():
                now = time.time()
                if lost is None:
                    lost = now
                    self.say("CONTACT LOST: %s %s while waiting for the end of its move; waiting up to %.0f s"
                             % (device, why, grace))
                elif now - lost >= grace:
                    raise ScanError("%s: no valid state for %.0f s (%s) while waiting for the end of its move: the "
                                    "scan stopped here. The points measured before are saved. Check the device "
                                    "(ATK panel, Astor) before starting again." % (device, now - lost, why))
                time.sleep(0.5)
                continue
            if lost is not None:
                self.say("contact back: %s is %s after %.1f s" % (device, state, time.time() - lost))
                lost = None
            if state not in moving:
                return
            if time.time() > deadline:
                self._stop_axis(device, "still %s after %s s" % (state, timeout))
                raise ScanError("%s did not finish moving within %s s" % (device, timeout))
            time.sleep(0.1)

    def _stop_axis(self, device, why):
        """A move that does not end: the axis is stopped (motors.stop_command, default Stop) before the scan ends, so
        that nothing keeps moving with nobody watching (motors.stop_on_timeout, default true)."""
        motors = self.config.get("motors") or {}
        if not motors.get("stop_on_timeout", True):
            return
        command = motors.get("stop_command", "Stop")
        try:
            self.gateway.command(device, command)
            self.say("%s %s: %s sent" % (device, why, command))
        except Exception as exc:                        # noqa: BLE001 (the scan ends anyway; the log says so)
            self.say("%s %s: %s NOT sent (%s): stop it by hand" % (device, why, command, errors_short(exc)))

    def move(self, axis, value):
        """Move one named axis (config/acquisition.json, "motors") and wait for the end."""
        if value is None:
            return
        start = time.time()
        try:
            return self._move(axis, value)
        finally:
            if not self.dry:
                self.timing.add("moves", time.time() - start)

    def _move(self, axis, value):
        motors = self.config["motors"]
        if axis not in motors["axes"]:
            raise ScanError("Unknown axis '%s'" % axis)
        spec = motors["axes"][axis]
        check_axis_value(self.config, axis, value)
        self.checkpoint()
        before = self.positions.get(axis, self.read_positions.get(axis))
        start_at = before                               # the scan timing's start (read when not known yet)
        if before is None and not self.dry:             # the first move of this axis: from where (scan timing)
            try:
                start_at = float(self.gateway.read_attribute(spec["device"], spec.get("read_attribute")
                                                           or spec["attribute"])["value"])
            except Exception:                           # noqa: BLE001 (not read: its distance is not counted)
                start_at = None
        self.positions[axis] = float(value)
        if self._act("move %s to %g   (%s/%s)" % (axis, value, spec["device"], spec["attribute"])):
            counter = getattr(self, "counter", None)
            began = time.time()
            waits = counter.disable_wait_s + counter.off_wait_s if counter is not None else 0.0
            self._write_when_enabled(axis, spec, float(value))
            written = time.time()
            self._wait_idle(spec["device"], set(motors["moving_states"]), motors["move_timeout_s"])
            self._settle(axis, spec, before, float(value), written)
            self._read_back(axis, spec)
            if counter is not None:                     # the move alone: the DISABLE / OFF waits are counted apart
                waited = counter.disable_wait_s + counter.off_wait_s - waits
                counter.moved(axis, start_at, float(value), time.time() - began - waited)

    # The piezo stage (PI X / PI Y / PI Z) is an analogue output (i12-m-cx1/ex/pi over the card i12-m-cx1/ex/mao.1):
    # its state never shows MOVING and its read-back (Xmao ...) is the voltage written, not a sensor (Tango library,
    # srv12 2026-12-07). So the scan waits a time that grows with the step: motors.axes.<axis>.settle
    # {"base_s", "per_um_s", "max_s"}: base_s + per_um_s x |step|, at most max_s, counted from the write
    # (tools/pi_timing_test.sh measures it). The first move of a scan (step not known): max_s.
    @staticmethod
    def settle_time(settle, step):
        if not settle:
            return 0.0
        top = float(settle.get("max_s", 0.0) or 0.0)
        if step is None:
            return top
        wait = float(settle.get("base_s", 0.0) or 0.0) + float(settle.get("per_um_s", 0.0) or 0.0) * abs(step)
        return min(wait, top) if top > 0 else wait

    def _settle(self, axis, spec, before, value, written):
        settle = spec.get("settle")
        if not settle:
            return
        step = None if before is None else value - float(before)
        wait = self.settle_time(settle, step) - (time.time() - written)
        if axis not in getattr(self, "_settle_said", set()):
            self._settle_said = getattr(self, "_settle_said", set()) | {axis}
            self.say("%s: after each move the scan waits %g s + %g s/um x step (at most %g s), from the write "
                     "(motors.axes.%s.settle)" % (axis, float(settle.get("base_s", 0)), float(settle.get("per_um_s", 0)),
                                                  float(settle.get("max_s", 0)), axis))
        end = time.time() + max(0.0, wait)
        while time.time() < end:
            self.checkpoint()
            time.sleep(min(0.01, max(0.0, end - time.time())))

    # A PowerPMAC axis goes to DISABLE for a while after a move (its motor cools down) and refuses a new position
    # until it is STANDBY again ("Axis position is not writable in DISABLE state!", srv12 2026-12-01). The scan
    # waits for it and moves then, instead of failing.
    def _disabled_states(self):
        return {s.upper() for s in self.config["motors"].get("wait_states", ["DISABLE"])}

    # An axis that stayed DISABLE too long may switch itself OFF (white in ATK); on the beamline it is switched ON
    # again in its ATK panel (command On: back to STANDBY) and the scan goes on (owner, 2026-12-02). The scan does
    # the same (motors.switch_on_when_off, default on): it sends motors.on_command to the axis, waits for it to
    # leave OFF (motors.on_wait_s), and carries on; at most motors.on_retries times per move, then it stops.
    def _off_states(self):
        return {s.upper() for s in self.config["motors"].get("off_states", ["OFF"])}

    def _switch_on(self, axis, device):
        """Axis `device` is OFF: its On command, then wait until it is no longer OFF. ScanError if it stays OFF."""
        motors = self.config["motors"]
        if not motors.get("switch_on_when_off", True):
            raise ScanError("%s is OFF: switch it ON (its ATK panel, command On) and start the scan again "
                            "(config motors.switch_on_when_off is off)" % axis)
        command = motors.get("on_command", "On")
        limit = float(motors.get("on_wait_s", 30))
        self.say("%s is OFF (it stayed disabled too long): sending %s/%s, as in its ATK panel" % (
            axis, device, command))
        self.manager._set(waiting="%s OFF: switching it ON" % axis)
        began = time.time()
        try:
            self.gateway.command(device, command)
            start = time.time()
            while True:
                self.checkpoint()
                state = self._state_of(device)
                if state is not None and state not in self._off_states():
                    self.say("%s is %s after %s (%.1f s): the scan goes on" % (axis, state, command,
                                                                            time.time() - start))
                    return state
                if time.time() - start > limit:
                    raise ScanError("%s stayed OFF %.0f s after the %s command: the scan stopped here. Check the "
                                    "motor in its ATK panel." % (axis, limit, command))
                time.sleep(float(motors.get("disable_poll_s", 0.5)))
        finally:
            self.manager._set(waiting=None)
            if getattr(self, "counter", None) is not None:
                self.counter.off_wait_s += time.time() - began

    def _moving_states(self):
        return {s.upper() for s in self.config["motors"].get("moving_states", ["MOVING", "RUNNING"])}

    def _wait_not_moving(self, axis, device, why):
        """Waits until `device` leaves moving_states before a position write (e.g. PowerPMAC DISABLE -> MOVING)."""
        motors = self.config["motors"]
        limit = float(motors.get("move_timeout_s", 120))
        start = time.time()
        self.say("%s is MOVING (%s): waiting until it stops before writing, at most %.0f s" % (axis, why, limit))
        while True:
            self.checkpoint()
            state = self._state_of(device)
            if state is not None and state not in self._moving_states():
                return state
            if time.time() - start > limit:
                raise ScanError("%s stayed MOVING for more than %.0f s before writing: the scan stopped here."
                                % (axis, limit))
            time.sleep(float(motors.get("poll_s", 0.2)))

    def _ready(self, axis, device, why):
        """Before a write: OFF -> switched ON; DISABLE / MOVING -> waited for."""
        for _ in range(int(self.config["motors"].get("on_retries", 2)) + 1):
            state = self._state_of(device)
            if state in self._moving_states():
                state = self._wait_not_moving(axis, device, why)
            if state in self._off_states():
                state = self._switch_on(axis, device)
            if state in self._disabled_states():
                state = self._wait_enabled(axis, device, why)
            if state in self._moving_states():
                state = self._wait_not_moving(axis, device, why)
            if state not in self._off_states() and state not in self._disabled_states() and state not in self._moving_states():
                return
        raise ScanError("%s keeps going OFF: the scan stopped here. Check the motor in its ATK panel." % axis)

    def _state_of(self, device):
        try:
            state = self.gateway.read_state(device)
        except Exception:                               # noqa: BLE001 (not read: the write tells)
            return None
        state = state[0] if isinstance(state, (tuple, list)) else state
        return str(state).upper()

    def _wait_enabled(self, axis, device, why):
        """Waits until `device` leaves the DISABLE state (motors.wait_states), at most motors.disable_wait_s."""
        motors = self.config["motors"]
        limit = float(motors.get("disable_wait_s", 600))
        start = time.time()
        self.say("%s is %s (%s): waiting until it is ready (STANDBY) again, at most %.0f s" % (
            axis, "DISABLE", why, limit))
        self.manager._set(waiting="%s DISABLE (cooling): waiting" % axis)
        try:
            while True:
                self.checkpoint()
                state = self._state_of(device)
                if state in self._off_states():
                    self.say("%s went OFF while disabled (after %.1f s)" % (axis, time.time() - start))
                    return state
                if state is not None and state not in self._disabled_states():
                    self.say("%s is %s again after %.1f s: the scan goes on" % (axis, state, time.time() - start))
                    return state
                if time.time() - start > limit:
                    raise ScanError("%s stayed DISABLE for more than %.0f s (config motors.disable_wait_s): the scan "
                                    "stopped here. Check the motor (cooling, amplifier) in its panel." % (axis, limit))
                time.sleep(float(motors.get("disable_poll_s", 0.5)))
        finally:
            self.manager._set(waiting=None)
            if getattr(self, "counter", None) is not None:
                self.counter.disable_wait_s += time.time() - start

    def _write_when_enabled(self, axis, spec, value):
        device = spec["device"]
        self._ready(axis, device, "motor cooling after the last move")
        tries = int(self.config["motors"].get("disable_retries", 5))
        max_transient = int(self.config["motors"].get("transient_retries", 3))
        disable_attempts = 0
        transient_attempts = 0
        lost = None
        while True:
            try:
                self.gateway.write_attribute(device, spec["attribute"], value)
                return
            except ReadOnlyError:
                raise
            except Exception as exc:                    # noqa: BLE001 (Tango error)
                if comm.transient(exc):
                    lost = lost or time.time()
                    if self._written_anyway(axis, device, exc, lost):
                        return
                    transient_attempts += 1
                    if transient_attempts > max_transient:
                        raise ScanError("%s: position %g not accepted after %d transient retries (%s)"
                                        % (axis, value, transient_attempts, errors_short(exc)))
                    continue
                text = str(exc)
                upper = text.upper()
                state = self._state_of(device)
                off = state in self._off_states()
                moving = state in self._moving_states() or "IN MOVING STATE" in upper
                if ("DISABLE" not in upper and not off and not moving) or disable_attempts >= tries:
                    raise
                disable_attempts += 1
                self._ready(axis, device, "refused the position: %s" % (
                    "OFF" if off else "MOVING" if moving
                    else "not writable in DISABLE state" if "not writable" in text else "DISABLE"))

    def _written_anyway(self, axis, device, exc, lost):
        """A position write that failed with a connection error (timeout...): it may have arrived. Wait until the
        device answers again (communication.grace_s at most, counted from `lost`): moving -> the write arrived (True);
        not moving -> write it again (False; a position is absolute, writing it twice moves it once)."""
        grace = self._grace()
        self.say("CONTACT LOST while writing the position of %s (%s); waiting up to %.0f s"
                 % (axis, errors_short(exc), grace))
        moving = {s.upper() for s in self.config["motors"].get("moving_states", ["MOVING", "RUNNING"])}
        while True:
            self.checkpoint()
            state = self._state_of(device)
            if state is not None and state not in self._unknown_states():
                self.say("contact back: %s is %s after %.1f s%s" % (axis, state, time.time() - lost,
                                                                     ": the position arrived" if state in moving
                                                                     else ": the position is written again"))
                return state in moving
            if time.time() - lost >= grace:
                raise ScanError("%s: no answer for %.0f s after writing its position (%s): the scan stopped here. "
                                "The points measured before are saved. Check the motor (ATK panel, Astor)."
                                % (axis, time.time() - lost, errors_short(exc)))
            time.sleep(0.5)

    def _read_back(self, axis, spec):
        """The position the axis really reached (its read value), for the points and the windows."""
        try:
            value = self.gateway.read_attribute(spec["device"], spec.get("read_attribute") or spec["attribute"])["value"]
            self.read_positions[axis] = float(value)
        except Exception:                               # noqa: BLE001 (the commanded value stays)
            self.read_positions.pop(axis, None)

    def is_there(self, axis, value):
        """True when the axis is already at `value` (its read position, within motors.axes.<axis>.tolerance,
        default motors.tolerance 0.0005): the move can be left out (no write, no DISABLE wait). Dry run: False."""
        if value is None or self.dry:
            return value is None
        spec = self.config["motors"]["axes"].get(axis)
        if not spec:
            return False
        tolerance = float(spec.get("tolerance", self.config["motors"].get("tolerance", 0.0005)))
        try:
            now = float(self.gateway.read_attribute(spec["device"], spec.get("read_attribute") or spec["attribute"])["value"])
        except Exception:                               # noqa: BLE001 (not read: move it)
            return False
        if abs(now - float(value)) <= tolerance:
            self.positions[axis] = float(value)
            self.read_positions[axis] = now
            self.say("%s is already at %g (read %g): not moved" % (axis, float(value), now))
            return True
        return False

    def set_photon_energy(self, value):
        spec = self.config["photon_energy"]
        self.checkpoint()
        before, self.photon_energy = self.photon_energy, float(value)
        if self._act("set photon energy to %g eV   (%s/%s)" % (value, spec["device"], spec["attribute"])):
            began = time.time()
            self.gateway.write_attribute(spec["device"], spec["attribute"], float(value))
            self._wait_idle(spec["device"], set(spec["moving_states"]), spec["move_timeout_s"])
            if getattr(self, "counter", None) is not None:
                self.counter.moved("hv", before, float(value), time.time() - began)

    def read_exit_slit(self):
        """At the start of an energy-dependent scan: read the exit slit aperture (mono1/exitSlitAperture). It is the
        default of the scan: without measured values (exit_slit.points) the aperture is kept at this reading."""
        from . import generic
        spec = generic.exit_slit_spec(self.config)
        self.exit_slit_before = self.exit_slit = self._read_exit_slit(spec)
        if spec.get("device"):
            self.say("%s before the scan: %s" % (spec.get("label", "Exit slit aperture"), "unreadable"
                     if self.exit_slit_before is None else "%.1f %s" % (self.exit_slit_before, spec.get("unit", ""))))
        return self.exit_slit_before

    def _read_exit_slit(self, spec):
        try:
            return float(self.gateway.read_attribute(spec["device"], spec["attribute"])["value"])
        except Exception:                               # noqa: BLE001 (unreadable: the aperture is not moved)
            return None

    def set_exit_slit_for(self, hv):
        """The exit slit aperture (mono1/exitSlitAperture) for the photon energy hv (energy-dependent scans;
        config/acquisition.json energy_dependent_scans.exit_slit: the values measured at a few photon energies,
        linear in between). No values: the reading before the scan (read_exit_slit), kept constant; unreadable:
        not moved. Written only when the aperture read now differs from it (tolerance, default 0.05 um)."""
        from . import generic
        spec = generic.exit_slit_spec(self.config)
        value, note = generic.exit_slit_for(spec, hv)
        if value is None:
            value = getattr(self, "exit_slit_before", None)
        elif note:
            self.say("WARNING: exit slit: %s" % note)
        if value is None or not spec.get("device"):
            return None
        now = self._read_exit_slit(spec) if not self.dry else None
        if now is None:
            now = self.exit_slit
        if now is not None and abs(now - value) <= float(spec.get("tolerance", 0.05)):
            self.exit_slit = value
            return value
        self.checkpoint()
        self.exit_slit = value
        if self._act("set %s to %.1f %s for %.1f eV   (%s/%s)" % (
                spec.get("label", "exit slit aperture"), value, spec.get("unit", ""), float(hv),
                spec["device"], spec["attribute"])):
            self.gateway.write_attribute(spec["device"], spec["attribute"], float(value))
            self._wait_idle(spec["device"], set(spec.get("moving_states", ["MOVING", "RUNNING"])),
                            spec.get("move_timeout_s", 120))
        return value

    def set_polarisation(self, value):
        """Polarisation: the integer attribute of the energy device of the undulator in use
        (config/acquisition.json, "polarisation"). value: a name (LH, LV, CR...) or its number."""
        device, code, name = resolve_polarisation(self.config, self._undulator(), value)
        spec = self.config["polarisation"]
        self.checkpoint()
        self.polarisation = name
        if self._act("set polarisation to %s = %d   (%s/%s)" % (name, code, device, spec["attribute"])):
            self.gateway.write_attribute(device, spec["attribute"], code)
            self._wait_idle(device, set(spec.get("moving_states", ["MOVING", "RUNNING"])),
                            spec.get("move_timeout_s", 600))
        return name

    def warn_beam(self, energies, polarisation=None):
        """Says a WARNING in the scan log when the polarisation (the one given, else the last one set, else the
        undulator's read-back) cannot be reached at these photon energies. Never stops the scan."""
        try:
            undulator = self._undulator()
            name = polarisation or self.polarisation or self.manager.current_polarisation(undulator)
            text = polarisation_warning(self.config, undulator, name, energies)
        except Exception:                               # a warning must never stop the scan
            text = None
        if text:
            self.say(text)
        return text

    def _undulator(self):
        """The undulator selected in the program (exclusive group 'undulator'), or None."""
        interlock = getattr(self.gateway, "interlock", None)
        group = (self.config.get("polarisation") or {}).get("group", "undulator")
        return interlock.selected(group) if interlock is not None else None

    # ---- analyser --------------------------------------------------------
    def configure(self, region, detector=None):
        self.checkpoint()
        kind = region_mode(region)
        mode = "swept %g..%g eV step %g" % (region.get("low_energy") or 0, region.get("high_energy") or 0,
                                           region.get("energy_step") or 0) if kind == "swept" \
            else "%s at %g eV" % (kind, region.get("fix_energy") or 0)
        window = {k: v for k, v in (detector or {}).items() if v is not None}
        names = (("first_x", "StartX"), ("last_x", "EndX"), ("first_y", "StartY"), ("last_y", "EndY"),
                 ("slices", "NoSlices"))
        window_text = ", detector %s" % ", ".join("%s %s" % (n, window[k]) for k, n in names if k in window) \
            if window else ""
        if self._act("configure analyser: %s, pass energy %s, lens %s, step time %s ms x %s scans%s" % (
                mode, region.get("pass_energy"), region.get("lens_mode"), region.get("step_time_ms"),
                region.get("n_scans"), window_text)):
            self.analyser.configure(region, detector)
        # the detector axis along the slit: angle, or position in a spatial lens mode (the Data viewer's label)
        self.manager.lens_mode = region.get("lens_mode") or self.manager.lens_mode
        from . import generic
        self._region_s = generic.region_seconds(region)     # Swept: x the energy steps of the sweep
        self._region_swept = generic.sweep_steps(region) > 1
        if livedata.is_spatial(region.get("lens_mode")):
            self.say("Lens mode %s is SPATIAL: the detector axis along the slit is the position on the sample (mm, "
                     "+-2.5 mm), not the angle; A1Soft keeps DeflX at 0 in this mode." % region.get("lens_mode"))

    def set_deflector_x(self, value):
        self.checkpoint()
        if self._act("set analyser DeflX to %g" % value):
            began = time.time()
            self.analyser.set_deflector_x(value)
            if getattr(self, "counter", None) is not None:
                self.counter.moved("DeflX", getattr(self, "_deflx", None), float(value), time.time() - began)
        self._deflx = float(value)

    def acquire(self, dwell_s=None, x=None, y=None):
        self.checkpoint()
        self.actions += 1
        self._acquired = True
        if self.dry:
            return {"spectrum": [], "axis": [], "total": 0.0}
        # SPEM / Focus (raster view): no frames while a point integrates. Each is a read of the whole image (800 slices:
        # about 3 MB through Tango) for a cut seen for a second; the cut of every point is shown when it ends.
        frames = getattr(self.manager, "_view", None) != "raster" or bool(self.config.get("analyser", {}).get("live_image_in_raster"))
        result = self.analyser.acquire(dwell_s, {"photon_energy": self.photon_energy, "x": x, "y": y,
                                                 "positions": dict(self.positions),
                                                 "stop_asked": self.manager._stop.is_set, "log": self.say,
                                                 "on_frame": self.manager._frame if frames else None})
        self.timing.acquired(result.pop("_timing", None))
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

    # ---- the regions of a scan --------------------------------------------------
    def start_region(self, region_number, region=None):
        """Before the points of one region: its settings go to the NeXus file (and to scan.json in the direct
        mode)."""
        if not self.dry:
            self.store.region(region_number, region)
            if self.nexus is not None:
                try:
                    self.nexus.region(region_number, region)
                except Exception as exc:                # noqa: BLE001 (only the settings of the region)
                    self.say("NeXus file: region %s not written (%s)" % (region_number, exc))

    # ---- points made by the ScanServer (scanserver.py, optional, tango mode) ------
    def scanserver_line(self, values, integration_s, on_point):
        """One line of points made by the ScanServer for the current scan (see scanserver.py)."""
        return scanserver.run_line(self, self.scan_id, values, integration_s, on_point)


class ScanManager(object):
    """One per process. States: idle, running, paused, stopping, finished, stopped, failed."""

    def __init__(self, gateway, config=None, results_dir=None):
        from . import scans
        self.gateway = gateway
        self.config = config or load_config()
        self.results_dir = results_dir
        if "_mode" not in self.config:
            modes.apply_mode(self.config)
        self.scans = {s.id: s for s in scans.ALL}
        from . import scan_guard
        scan_guard.register(self)                       # no hand moves of the main chamber motors during its scans
        self._lock = threading.RLock()
        self._stop, self._resume = threading.Event(), threading.Event()
        self._resume.set()
        self._thread = None
        self._listeners = []
        self._status = {"state": "idle", "scan": None, "dry_run": False, "done": 0, "total": 0,
                        "message": "", "result_file": None, "started": None, "log": [],
                        "queue": None}             # queue: {"index", "count", "title"} while a scan list runs
        self.points = []                    # records of the current / last scan
        self.lens_mode = None               # the lens mode of the region being measured (axis label of the cuts)
        self._live_real = LiveFile()        # the same records, for the Data viewer program
        self._live_dry = LiveFile(dry=True)  # a dry run: its own file, the viewer's data stay as they are
        self._dry = False
        self._actions = None                # the list of the actions of a dry run (text file)
        self._data_seen = False             # the first cut / point of the scan has been announced ("data" event)
        self.sync_thread = None             # the move of the last NeXus file to Ruche (ruche_link.after_scan)
        self.setup = SETUPS[0] if self.config.get("setup") not in SETUPS else self.config["setup"]
        # after a beam loss: close VS.10, pause, open again and go on when the beam is back (beam_watch.py). The
        # Data acquisition window's check box "Restart the scan after a beam loss" (off at every start).
        self.beam_restart = False
        self._beam = None                   # the BeamWatch of the scan running
        self._ctx = None                    # the ScanContext of the scan running
        self._rewind = None                 # after a beam loss: the points of the step to keep (ScanContext)
        self._lost_at = None                # points of the step recorded when the beam was lost
        self._paused_by_user = False
        self._beam_losses = 0               # beam losses of this run (a position-lock check during one is not used)
        # the automatic corrections between two points (position_lock.py): the two check boxes of the Data
        # acquisition window next to the beam loss one, OFF at every start. drift_lock: the settings of the reference
        # SPEM dialog (position_lock.drift_settings), or None.
        self.m1a_lock = False
        self.drift_lock = None
        self._position_lock = None          # the PositionLock of the run in progress

    # ---- the setup of the end station: normal, or a test without beam and without focusing optic -----------
    def set_setup(self, name):
        """Setup "normal": beam on the sample, ZP or capillary in place. "beam_no_optic": beam, but no focusing optic
        (ZP and capillary in their parking positions): anti-collision without optic bodies, no sample point kept in
        rotations (no focus). "no_beam_no_optic": the same without beam (a test): VS.10 is not asked either."""
        if name not in SETUPS:
            raise ScanError("Unknown setup '%s'. Known: %s" % (name, ", ".join(SETUPS)))
        if self.is_busy():
            raise ScanError("A scan is running: the setup is changed after it")
        self.setup = name
        return self.setup

    def no_beam(self):
        return self.setup == "no_beam_no_optic"

    def no_optic(self):
        return self.setup in ("beam_no_optic", "no_beam_no_optic")

    @property
    def live(self):
        """Where the records of the scan in progress go: the viewer's live file, or, for a dry run, the
        dry-run folder (a dry run measures nothing: it must never replace what the viewer shows)."""
        return self._live_dry if self._dry or getattr(self, "_quiet", False) else self._live_real

    # ---- the beam shutter VS.10 (CX0): open before the analyser / MCP measure --------------------------------
    def shutter_config(self):
        return dict({"device": "i12-m-cx0/vi/vs.10", "label": "VS.10 (CX0)", "open_command": "Open",
                     "open_states": ["OPEN"], "wait_s": 20.0}, **(self.config.get("beam_shutter") or {}))

    def beam_needed(self, scan_ids):
        """True when one of these scans measures with the analyser or the MCP (not the photodiodes); never in
        the test setup without beam."""
        return not self.no_beam() and any(getattr(self.scans.get(s), "needs_beam", False) for s in scan_ids)

    def beam_shutter(self):
        """{"device", "label", "state", "open", "known"} of VS.10, read now (reading only)."""
        cfg = self.shutter_config()
        out = {"device": cfg["device"], "label": cfg["label"], "state": "?", "open": False, "known": False}
        try:
            state = self.gateway.read_state(cfg["device"])
            state = state[0] if isinstance(state, (tuple, list)) else state
            out.update(state=str(state).upper(), known=True,
                       open=str(state).upper() in [s.upper() for s in cfg["open_states"]])
        except Exception as exc:                        # noqa: BLE001 (not read: the window says so)
            out["state"] = "not read (%s)" % str(exc).strip().splitlines()[0][:120]
        return out

    def open_beam_shutter(self):
        """Open VS.10 (through the Gateway: refused in read-only mode, logged) and wait until it is open."""
        cfg = self.shutter_config()
        self.gateway.command(cfg["device"], cfg["open_command"])
        end = time.time() + float(cfg["wait_s"])
        while time.time() < end:
            if self.beam_shutter()["open"]:
                return self.beam_shutter()
            time.sleep(0.2)
        state = self.beam_shutter()
        raise ScanError("%s was asked to open but is %s after %g s" % (cfg["label"], state["state"], cfg["wait_s"]))

    def beamline_scan(self):
        """Is the ScanServer running a scan that this program did not start (COOX)? Reads its state only.
        Simulation: never (the ScanServer is not simulated)."""
        device = (self.config.get("scanserver") or {}).get("device", "i12-m-c00/ex/scan.1")
        if self.gateway.backend.name == "simulation":
            return {"device": device, "busy": False, "state": "not simulated"}
        try:
            state, status = self.gateway.read_state(device)
        except Exception as exc:
            return {"device": device, "busy": False, "state": "NO ANSWER", "error": " ".join(str(exc).split())[:200]}
        out = {"device": device, "state": state, "status": " ".join(str(status).split())[:200],
               "busy": state in ("MOVING", "RUNNING") and not self.is_busy()}
        if out["busy"]:
            try:
                out["run_name"] = self.gateway.read_attribute(device, "runName")["value"]
            except Exception:
                pass
        return out

    def dry_run_actions(self, last=None):
        """The lines of the last dry run (every action it would do), or []."""
        path = self.dry_run_list()
        if not path:
            return []
        with open(path, "r", encoding="utf-8") as fh:
            lines = [l.rstrip("\n") for l in fh]
        return lines[-int(last):] if last else lines

    def dry_run_list(self):
        """The text file listing every action of the last dry run, or None."""
        path = os.path.join(dry_run_dir(), "actions.txt")
        return path if os.path.isfile(path) else None

    # ---- public ----------------------------------------------------------
    def listen(self, callback):
        """callback(event, payload) is called from the scan thread.
        event: "status" (payload = status dict) or "point" (payload = point record)."""
        self._listeners.append(callback)

    def describe(self, include_queue_only=True):
        return [s.schema(self.config) for s in self.scans.values() if include_queue_only or not s.queue_only]

    def mode(self):
        """The acquisition mode (tango / direct), where the data go, and what GenAcqTE.vi is set to."""
        return modes.describe(self.config)

    def status(self):
        with self._lock:
            out = dict(self._status)
            out["log"] = list(self._status["log"][-40:])
            return out

    def is_busy(self):
        return self._thread is not None and self._thread.is_alive()

    # ---- polarisation / photon energy warnings (config/acquisition.json, "polarisation" energy_ranges) ----
    def current_polarisation(self, undulator=None):
        """Name of the polarisation of the undulator in use, read back (currentPolarisation), or None."""
        spec = self.config.get("polarisation") or {}
        interlock = getattr(self.gateway, "interlock", None)
        undulator = undulator or (interlock.selected(spec.get("group", "undulator")) if interlock else None)
        device = spec.get("undulators", {}).get(undulator, {}).get("device")
        if not device or not spec.get("readback"):
            return None
        try:
            return str(self.gateway.read_attribute(device, spec["readback"])["value"]).strip() or None
        except Exception:
            return None

    def current_photon_energy(self):
        spec = self.config.get("photon_energy") or {}
        try:
            return float(self.gateway.read_attribute(spec["device"], spec["attribute"])["value"])
        except Exception:
            return None

    def beam_warnings(self, items):
        """Warnings for a scan or a scan list before it starts (the form, the scan list, the start box): the lens
        modes (lens_warnings), then the polarisation. Never raises."""
        return self.lens_warnings(items) + self._polarisation_warnings(items)

    def lens_warnings(self, items):
        """A spatial lens mode (L4MSpat5) in a Map: A1Soft keeps DeflX at 0 in the spatial modes, so the deflector
        does not move and every cut is the same (the detector shows the position along the slit). Never raises."""
        out = []
        for number, item in enumerate(items, 1):
            try:
                scan = self.scans.get(item.get("scan"))
                if scan is None:
                    continue
                params = item.get("parameters") or {}
                for region in params.get("regions") or []:
                    if not region.get("enabled", True) or not livedata.is_spatial(region.get("lens_mode")):
                        continue
                    low, high = region.get("deflx_from"), region.get("deflx_to")
                    try:
                        moves = low not in (None, "") and high not in (None, "") and float(low) != float(high)
                    except (TypeError, ValueError):
                        moves = False
                    if moves:
                        text = ("Lens mode %s is spatial: A1Soft keeps DeflX at 0 in this mode, so the DeflX map "
                                "(%s .. %s) gives the same cut at every step (position along the slit, not angle)."
                                % (region.get("lens_mode"), low, high))
                        out.append(text if len(items) == 1 else "Step %d (%s): %s" % (number, scan.title, text))
                        break
            except Exception:
                continue
        return out

    def _polarisation_warnings(self, items):
        """Is the polarisation of the undulator in use reachable at every photon energy the steps use? Follows the
        steps (a 'set_beam' step changes the polarisation and / or the energy). Never raises."""
        out = []
        try:
            spec = self.config.get("polarisation") or {}
            interlock = getattr(self.gateway, "interlock", None)
            undulator = interlock.selected(spec.get("group", "undulator")) if interlock else None
            if undulator not in spec.get("undulators", {}):
                return out
            polarisation, energy = self.current_polarisation(undulator), self.current_photon_energy()
            for number, item in enumerate(items, 1):
                scan = self.scans.get(item.get("scan"))
                if scan is None:
                    continue
                try:
                    params = scan.clean(item.get("parameters") or {}, self.config)
                except Exception:
                    continue
                energies = scan.photon_energies(params, energy)
                if scan.id == "set_beam" and params.get("polarisation"):
                    try:
                        polarisation = resolve_polarisation(self.config, undulator, params["polarisation"])[2]
                    except ScanError as exc:
                        out.append("Step %d: %s" % (number, exc))
                        continue
                text = polarisation_warning(self.config, undulator, polarisation, energies)
                if text:
                    out.append(text if len(items) == 1 else "Step %d (%s): %s" % (number, scan.title, text))
                if energies:
                    energy = energies[-1]
        except Exception:
            pass
        return out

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
            if self.no_optic():                         # ZP and capillary parked (or a test without them)
                params["_no_optic"] = True
            try:                                        # on the positions read now: anti-collision, 2D size
                params["_preflight"] = scan.preflight(self.gateway, self.config, params)
            except preflight.PreflightError as exc:
                raise ScanError(str(exc) if single else "Step %d (%s): %s" % (number, scan.title, exc))
            if self.no_optic():
                params["_preflight"].insert(0, "SETUP: %s ZP / capillary parked (anti-collision without optic, "
                                               "no sample point kept)" % ("TEST without beam, " if self.no_beam()
                                                                         else "beam without focusing optic,"))
            if not self.no_beam() and getattr(scan, "needs_beam", False):   # analyser / MCP: VS.10 open? (a note;
                #                                                       the window asks; not in a test without beam)
                shutter = self.beam_shutter()
                if shutter["known"] and not shutter["open"]:
                    params["_preflight"].append("WARNING: %s is %s: no beam on the sample / the MCP"
                                                % (shutter["label"], shutter["state"]))
            total += count
            plan.append((scan, params, count))
        if total > int(self.config.get("max_points", 20000)):
            raise ScanError("%d points: more than max_points (%s)" % (total, self.config.get("max_points")))
        if not dry_run and self.gateway.read_only:
            raise ReadOnlyError("Read-only mode: the scan was NOT started. A dry run is possible.")
        if not dry_run and any(scan.save_result for scan, _p, _c in plan) and ruche_link.required(
                self.config, self.gateway.backend.name) and not ruche_link.current().check_alive():
            raise ScanError("The data are not connected: the scan was NOT started. Connect the data first "
                            "(Beamtime Assistant > Data storage: the proposal number and its password).")
        if not dry_run:
            beamline = self.beamline_scan()
            if beamline.get("busy"):
                raise ScanError("A scan runs on the beamline (ScanServer %s, %s), not started by this program: "
                                "the scan was NOT started. Wait for its end."
                                % (beamline.get("state"), beamline.get("run_name") or "?"))
        with self._lock:
            if self.is_busy():
                raise ScanError("A scan is already running")
            token = None
            if not dry_run and self.uses_lock():        # one scan at a time on the beamline (srv11, srv12, ...)
                try:
                    token = scan_lock.acquire(plan[0][0].title if single else "Scan sequence")
                except scan_lock.LockHeld as exc:
                    raise ScanError("Another Data acquisition program is scanning: %s. The scan was NOT started: "
                                    "wait for its end, or press STOP SCAN (any Data acquisition program stops it)."
                                    % exc)
            self._lock_token = token
            self._stop.clear()
            self._resume.set()
            self.points = []
            self.lens_mode = None
            self._status.update(state="running", scan=plan[0][0].id if single else "custom", dry_run=bool(dry_run),
                                done=0, total=total, message="", result_file=None,
                                started=time.strftime("%Y-%m-%d %H:%M:%S"), log=[], eta_s=None, ends_at=None,
                                elapsed_s=0.0, waiting=None,
                                queue=None if single else {"index": 0, "count": len(plan), "title": ""})
            self._t0 = time.time()
            self._thread = threading.Thread(target=self._run, args=(plan, bool(dry_run), single, token),
                                            name="scan", daemon=True)
            try:
                self._thread.start()
            except Exception:
                if token:
                    scan_lock.release(token)
                raise
        return self.status()

    def pause(self):
        if self.is_busy():
            self._paused_by_user = True
            self._resume.clear()
            self._set(state="paused")
            self.live.write("status", {"state": "paused"})
        return self.status()

    def resume(self):
        if self.is_busy():
            self._paused_by_user = False
            with self._lock:
                lost = self._lost_at is not None
            if lost:                                    # Resume by hand during a beam loss: manual priority wins
                if self._beam is not None:
                    self._beam.resumed_by_hand()
                self._log("Resume by hand during the beam loss: the last points are measured again")
                self._set_rewind()
            self._resume.set()
            self._set(state="running")
            self.live.write("status", {"state": "running"})
        return self.status()

    def stop(self):
        """STOP SCAN: this program's scan; else the scan of another Data acquisition program (the lock)."""
        if self.is_busy():
            if self._beam is not None:
                self._beam.stopped_by_hand()
            self._stop.set()
            self._resume.set()
            self._set(state="stopping")
            self.live.write("status", {"state": "stopping"})
        elif self.uses_lock():
            owner = scan_lock.request_stop()
            if owner is not None:
                self._log("STOP sent to the scan of another program: %s (it stops within %.0f s)"
                          % (scan_lock.describe(owner), scan_lock.BEAT_S + 1))
        return self.status()

    def uses_lock(self):
        """The cross-program scan lock (scan_lock.py): on the beamline, not in simulation."""
        return bool((self.config.get("scan_lock") or {}).get("enabled", True)) \
            and self.gateway.backend.name not in SIMULATED

    def other_scan(self):
        """The scan of ANOTHER Data acquisition program (srv11 / srv12 / the Assistant), or None."""
        if not self.uses_lock():
            return None
        owner = scan_lock.holder()
        if owner is None or owner.get("token") == getattr(self, "_lock_token", None):
            return None
        return owner

    def _keep_lock(self, token, done):
        """While the scan runs: the lock refreshed; a STOP from another program stops this scan.
        If another program holds the lock for 3 consecutive beats, stop this scan (transient NFS errors alone do not)."""
        stolen = 0
        while not done.wait(scan_lock.BEAT_S):
            if scan_lock.beat(token):
                stolen = 0
            else:
                owner = scan_lock.holder()
                if owner is not None and owner.get("token") != token:
                    stolen += 1
                    self._log("WARNING: the scan lock was taken by another program (%s) [%d/3]"
                              % (scan_lock.describe(owner), stolen))
                    if stolen >= 3:
                        self._log("ERROR: scan lock lost to another program (%s): stopping scan"
                                  % scan_lock.describe(owner))
                        self.stop()
                        return
                else:
                    stolen = 0
                    self._log("WARNING: could not refresh scan lock (transient disk/NFS issue); retrying")
            by = scan_lock.stop_requested(token)
            if by:
                self._log("STOP from another Data acquisition program (%s)" % by)
                self.stop()

    # ---- scan thread -----------------------------------------------------
    def _run(self, plan, dry, single, token=None):
        done = threading.Event()
        if token:
            threading.Thread(target=self._keep_lock, args=(token, done), name="scan-lock", daemon=True).start()
        try:
            self._run_scan(plan, dry, single)
        finally:
            done.set()
            if token:
                scan_lock.release(token)
                self._lock_token = None

    def _run_scan(self, plan, dry, single):
        ctx = ScanContext(self, self.gateway, self.config, None, dry)
        self._dry = dry
        # a step the Data viewer does not show (Go to position): the viewer keeps the scan it shows
        self._quiet = all(not getattr(scan, "live_view", True) for scan, _p, _c in plan)
        if dry:                                         # the full list of actions, as a text file
            try:
                os.makedirs(dry_run_dir(), exist_ok=True)
                self._actions = open(os.path.join(dry_run_dir(), "actions.txt"), "w", encoding="utf-8")
                self._actions.write("DRY RUN started %s: nothing is sent; every action it would do:\n"
                                    % time.strftime("%Y-%m-%d %H:%M:%S"))
            except OSError:
                self._actions = None
        elif not self._quiet:                           # the viewer's live folder belongs to this scan now
            livedata.claim(LIVE_DIR, {"by": "Data acquisition", "scan": plan[0][0].id if single else "custom",
                                      "started": time.strftime("%Y-%m-%d %H:%M:%S")})
        self._ctx, self._rewind, self._lost_at, self._paused_by_user = ctx, None, None, False
        self._beam = beam_watch.BeamWatch(self, self.config).start() if self.beam_watch_wanted(plan, dry) else None
        self._position_lock = self._make_position_lock(dry)
        try:
            self._run_plan(ctx, plan, dry, single)
        finally:
            if self._beam is not None:
                self._beam.stop()
                self._beam = None
            self._ctx, self._lost_at = None, None
            self._last_corrections = self._position_lock.summary() if self._position_lock is not None else []
            self._position_lock = None
            if dry:
                with self._lock:
                    fh, self._actions = self._actions, None
                if fh is not None:
                    try:
                        fh.close()
                    except OSError:
                        pass
            if not dry and not self._quiet:
                livedata.release(LIVE_DIR)

    def _make_position_lock(self, dry):
        """The automatic corrections of this run, when one of their boxes is ticked; never in a dry run or without
        beam (said in the log). The drift correction only while it is offered (position_lock.drift.offered:
        hidden since 2026-12-17)."""
        drift = self.drift_lock if position_lock.drift_offered(self.config) else None
        if not (self.m1a_lock or drift):
            return None
        titles = [t for on, t in ((self.m1a_lock, position_lock.M1A_TITLE), (drift, position_lock.DRIFT_TITLE))
                  if on]
        if dry:
            self._log("[dry run] ticked: %s. Nothing is checked in a dry run" % "; ".join(titles))
            return None
        if self.no_beam():
            self._log("test setup without beam: %s NOT used" % "; ".join(titles))
            return None
        self._log("ticked: %s. Checked between two points, after the point is saved" % "; ".join(titles))
        if drift:
            self._log("drift correction: %s" % position_lock.describe(drift, position_lock.config_of(self.config)["drift"]))
        return position_lock.PositionLock(self, self.m1a_lock, drift)

    def _run_plan(self, ctx, plan, dry, single):
        state, message, result_file, done_before = "finished", "", None, 0
        grand_total = sum(c for _, _, c in plan)
        for number, (scan, params, count) in enumerate(plan, 1):
            # first: the Data viewer learns that a scan (or a step of the list) starts; its log lines follow
            self._view, self._last_frame, self._data_seen = scan.view_for(params), 0.0, False
            self.live.write("start", {"scan": scan.id, "title": scan.title, "dry_run": dry, "step": number,
                                      "view": self._view,
                                      "steps": len(plan), "saved": bool(scan.save_result and not dry),
                                      "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                                      "backend": self.gateway.backend.name, "total": grand_total,
                                      "mode": self.config.get("_mode", {}).get("mode"),
                                      "setup": self.setup,
                                      "parameters": {k: v for k, v in params.items() if not k.startswith("_")}},
                            new=number == 1)
            if not single:
                with self._lock:
                    self._status["queue"] = {"index": number, "count": len(plan), "title": scan.title}
                self._log("---- step %d of %d: %s" % (number, len(plan), scan.title))
            self._log("%s%s" % (scan.title, "  (dry run: nothing is sent)" if dry else ""))
            for note in params.get("_preflight") or []:
                self._log("checked before the start: %s" % note)
            self._offset = done_before
            first_point = len(self.points)
            try:
                ctx.begin_scan(scan, params)                # local storage (direct mode): folder of this step
                summary = scan.run(ctx, params)             # a scan may return a one-line result
                state, message = "finished", "%d points" % (len(self.points) - first_point)
                if summary and not scan.uses_analyser and len(self.points) == first_point:
                    message = summary                   # e.g. Go to position: "moved to ..."
                elif summary:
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
            self._data_folder = ctx.end_scan(state, message)
            if self._data_folder:
                self._log("data on this PC: %s" % self._data_folder)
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
            message += "  -  dry run: %d actions listed, nothing sent (button 'Dry-run list', or %s)" % (
                ctx.actions, os.path.join("scan_results", "_dry_run", "actions.txt"))
        self._log("%s: %s" % (state.upper(), message))
        self._set(state=state, message=message, result_file=result_file,
                  data_folder=getattr(self, "_data_folder", None), mode=self.config.get("_mode", {}).get("mode"))
        self.live.write("status", {"state": state, "message": message, "final": True})

    def _save(self, scan, params, state, points):
        results_dir = self.results_dir or RESULTS
        os.makedirs(results_dir, exist_ok=True)
        stem = "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), scan.id)
        path = os.path.join(results_dir, stem + ".json")
        cuts_file = self._save_cuts(os.path.join(results_dir, stem + ".npz"), points)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"scan": scan.id, "title": scan.title, "view": scan.view, "state": state,
                       "backend": self.gateway.backend.name,
                       "mode": self.config.get("_mode", {}).get("mode"), "setup": self.setup,
                       "data_folder": getattr(self, "_data_folder", None),
                       "started": self._status["started"], "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "parameters": {k: v for k, v in params.items() if not k.startswith("_")},
                       "cuts_file": cuts_file, "points": points,
                       "corrections": self._position_lock.summary() if self._position_lock is not None else []}, fh)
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

    # ---- beam loss (beam_watch.py): called by the watch thread ----------------------------------------------
    def beam_watch_wanted(self, plan, dry):
        """The beam is watched for this scan: the check box is ticked, a real scan, the beam measured."""
        return (self.beam_restart and not dry and not self.no_beam()
                and any(getattr(scan, "needs_beam", False) for scan, _p, _c in plan))

    def beam_is_down(self):
        return self._lost_at is not None

    def _beam_lost(self, why):
        """The beam is lost: VS.10 closed first, then the scan paused (after the point being measured)."""
        ctx = self._ctx
        self._lost_at = ctx.step_points if ctx is not None else 0
        spec = beam_watch.config_of(self.config)
        self._beam_losses += 1
        self._log("BEAM DOWN (%s) after point %d" % (why, self._lost_at))
        if spec["close_shutter"]:
            cfg = self.shutter_config()
            try:
                self.gateway.command(cfg["device"], spec["shutter_close_command"])
                self._log("BEAM DOWN: %s %s sent" % (cfg["label"], spec["shutter_close_command"]))
            except Exception as exc:                    # noqa: BLE001 (read-only, refused: said, the scan pauses)
                self._log("BEAM DOWN: %s NOT closed: %s" % (cfg["label"], " ".join(str(exc).split())[:200]))
        self._resume.clear()
        self._set(state="paused", message="BEAM DOWN: paused, goes on by itself when the beam is back")
        self.live.write("status", {"state": "paused"})

    def _set_rewind(self):
        back = int(beam_watch.config_of(self.config)["rewind_points"])
        with self._lock:
            if self._lost_at is None:
                return False
            self._rewind = max(0, self._lost_at - back)
            self._lost_at = None
            return True

    def _beam_back(self):
        """Front end and VS.10 open again: go back a few points and resume (unless stopped or paused by hand)."""
        if self._stop.is_set():
            return
        if not self._set_rewind():                      # already resumed by hand meanwhile
            return
        if self._paused_by_user:
            self._log("beam back: the scan was paused by hand before: it stays paused (Resume)")
            self._set(message="beam back; paused by hand")
            return
        self._log("beam back: the scan goes on")
        self._resume.set()
        self._set(state="running", message="")
        self.live.write("status", {"state": "running"})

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
        session = os.environ.get("ANTARES_SCAN_SESSION")     # the server tests: every line of every scan, in a file
        if session:
            try:
                with open(session, "a", encoding="utf-8") as fh:
                    fh.write("%s %s%s\n" % (time.strftime("%Y-%m-%d"), "[dry run] " if self._dry else "", line))
            except OSError:
                pass
        self.live.write("log", {"line": line})
        with self._lock:
            fh = self._actions
            if fh is not None:
                try:
                    fh.write(line + "\n")
                except (OSError, ValueError):
                    pass
        if self._dry:
            now = time.monotonic()
            if now - getattr(self, "_last_dry_emit", 0.0) < 0.1:
                return
            self._last_dry_emit = now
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
        self._first_data()
        self.live.write("frame", {"frame": FRAME_FILE, "energies": energies, "angles": angles,
                                  "angle_label": livedata.slit_axis_label(None, self.lens_mode),
                                  "point": len(self.points) + 1, "total": float(arr.sum()), "final": False})

    def _take_cut(self, record):
        """A point that carries the analyser image: the image goes to the live folder (full size as the
        last frame, binned as cut_<n>.npy), the record keeps only the file name and the axes."""
        image = record.pop("image", None)
        energies, angles = record.pop("energies", None), record.pop("angles", None)
        record["angle_label"] = livedata.slit_axis_label(record.get("angle_name"), self.lens_mode)
        arr = livedata.as_image(image)
        if arr is None:
            return
        cfg = self.config.get("live_data", {})
        raster = getattr(self, "_view", "") == "raster"
        # SPEM / Focus (raster view): no full-size image per point (a few MB written on the scan thread at every point,
        # and read again by the Data viewer): the viewer shows the binned cut of the point (cut_<n>.npy) instead.
        if (not raster or self.config.get("analyser", {}).get("live_image_in_raster")) and \
                livedata.save_array(os.path.join(LIVE_DIR, FRAME_FILE), arr):
            self.live.write("frame", {"frame": FRAME_FILE, "energies": energies, "angles": angles,
                                      "angle_label": record["angle_label"],
                                      "point": len(self.points) + 1, "total": float(arr.sum()), "final": True})
        small, angles, energies = livedata.reduce_cut(
            arr, angles, energies,
            cfg.get("raster_max_angles" if raster else "max_angles", 60 if raster else livedata.DEFAULT_MAX_ANGLES),
            cfg.get("raster_max_energies" if raster else "max_energies", 200 if raster else livedata.DEFAULT_MAX_ENERGIES))
        name = "cut_%05d.npy" % (len(self.points) + 1)
        if livedata.save_array(os.path.join(LIVE_DIR, name), small):
            record.update(cut=name, energies=energies, angles=angles)

    def _first_data(self):
        """The first cut or point of a (real) scan: the windows open the Data viewer now ("data" event)."""
        if not self._data_seen and not self._dry:
            self._data_seen = True
            self._emit("data", self.status())

    def _point(self, record, done, total):
        if "image" in record:
            self._take_cut(record)
        self._first_data()
        self.points.append(record)
        estimate = self._estimate(getattr(self, "_offset", 0) + done, self._status.get("total") or 0)
        self.live.write("point", dict(record, _done=getattr(self, "_offset", 0) + done, _eta_s=estimate["eta_s"],
                                      _ends_at=estimate["ends_at"]))
        with self._lock:
            self._status.update(done=getattr(self, "_offset", 0) + done)
            self._status.update(self._estimate(self._status["done"], self._status["total"]))
        self._emit("point", record)
        self._emit("status", self.status())

    def _estimate(self, done, total):
        """Time left, from the mean time per point so far (moves, waits and acquisitions included)."""
        elapsed = time.time() - getattr(self, "_t0", time.time())
        out = {"elapsed_s": elapsed, "eta_s": None, "ends_at": None}
        if done > 0 and total >= done:
            left = elapsed / float(done) * (total - done)
            out.update(eta_s=left, ends_at=time.strftime("%H:%M:%S", time.localtime(time.time() + left)))
        return out

    def _emit(self, event, payload):
        for callback in list(self._listeners):
            try:
                callback(event, payload)
            except Exception:
                pass
