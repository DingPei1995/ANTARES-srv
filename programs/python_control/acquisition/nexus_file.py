# -*- coding: utf-8 -*-
"""
One NeXus file (.nxs, HDF5) per scan, written by this program point by point IN THE ANTARES (COOX) LAYOUT, the one
ARPES viewer's loader reads (arpes_viewer/loader/beamlines/antares.py): the files open there like the files of the
beamline. Config: config/acquisition.json "nexus_file". Dry runs and analyser test runs write none.

Where (the SOLEIL recording chain is NOT used): the folder of the data connection (acquisition/ruche_link.py):
    <project folder on Ruche>/<folder chosen>/<prefix>_<YYYY-MM-DD_HH-MM-SS>.nxs (the time of this computer at the
    start of the scan; a proposal's file is written in the srv5 staging folder first and moved there after the scan).
    Without the data connection (development, simulation): the local folder ($ANTARES_NEXUS_FALLBACK, test_data/ on
    the servers; else nexus_file.fallback_folder; else scan_results/nexus), named <YYYYmmdd_HHMMSS>_<scan id>.nxs.
    $ANTARES_NEXUS_DIR forces one folder (tests).

The points are handed to a BACKGROUND THREAD that writes them (the scan never waits for the network disk; at most
nexus_file.queue_points points wait in memory). The file is OPENED, ONE POINT WRITTEN AND CLOSED again at every
point: between two points it is a complete, closed HDF5 file, so a scan stopped, failed or cut by a crash keeps
every point written before. HDF5 file locking is off (it fails on NFS). Points not measured keep 0 (as in the
beamline's files of a stopped scan; the loader cuts them off).

THE DATA DISK LOST DURING A SCAN (stability check, 2026-12-15). Before each point the writer checks that its folder
answers (os.stat in a helper thread, at most nexus_file.probe_timeout_s): a network folder that hangs then blocks
the helper, never the scan nor h5py. A folder that does not answer or a write that fails (EIO, stale handle,
disk full) -> the file is CONTINUED in a RESCUE FILE on this computer (nexus_file.rescue_folders, default the local
folder below, then /var/tmp/antares_rescue): <name>_rescue.nxs, file attributes rescue_of (the first file),
rescue_from_point, rescue_reason. The points before stay in the first file; the scan goes on; the scan log and the
Data storage light say where each part is (copy the rescue file to the project folder when the disk is back).
nexus_file.rescue false: the scan stops at the first failure, as before.
A disk that hangs DURING the write of a point (rare: the folder answered just before): h5py lets the other threads
run (the windows, STOP) but lets no other h5py call through until it returns, so nothing can be written in HDF5
meanwhile. After nexus_file.stall_s without a point finished, the scan thread stops waiting: the points still in
memory are saved without h5py (numpy .npy + a .jsonl of their records) in the rescue folder, and the scan ends with
a message saying where (the analyser is stopped as after any failure).

One top-level entry per region (and per sample position / photon energy of the outer loop), as COOX's NewFile.
The layout of an entry follows what the scan measures (the loader's case numbers):

  2D scan, cut at every point (SPEM, Focus, Motor scan 2D)           "SPEM_0001"  case 2
      scan_data/data_12   [y][x][angle][energy] (x = the slow axis X of the scan, y = the fast axis Y)
      scan_data/data_11   [y][x][angle] (summed over the energy),  data_01  [y][x][energy] (summed over the angle)
      scan_data/data_04, 05, 06 = Escale min, mult, max;  data_07, 08, 09 = Xscale (angle) min, mult, max
      scan_config/trajectory/actuator_1_1 (X), actuator_2_1 (Y): name (Tango attribute), from, to, delta
  1D scan, cut at every point (Map/Cut on DeflX, Motor scan 1D)     "MapCut_0001"  case 4 (one point: a Cut)
      scan_data/actuator_1_1  the scanned values (attribute long_name: the Tango attribute)
      scan_data/data_04..09   the scales at every point;  data_11  [point][angle][energy]
  Photon energy scan                                                  "Phd_0001", "Phd_0002"... case 6, one per hv
      <entry>/MBS_0_0/Image32_1 [angle][energy], Escale_Min_1, _Mult_1, _Max_1, Xscale_..., hv
      (since 2026-12-16 also Energy_shift_eV: the window moved with hv from the one of hv initial; and, with the
      gold Fermi-edge calibration, Fermi_level_KE: the Fermi edge's kinetic energy at this hv)
  Scans without a cut (Total intensity, EDC, MCP, photodiodes)       case 7
      scan_data/actuator_1_1 (fast / only axis), actuator_2_1 (slow); data_01, data_02... one number per point
      (attribute long_name: total, mcp_intensity, a diode...); [slow][fast] for 2D scans
Every entry with a cut also has ANTARES/MBSAcquisition_1/xscale_name (the analyser's XScaleName, when read: 'Y
Angle(Degrees)', 'Y Position(mm)' in the spatial lens mode L4MSpat5) and slit_axis (the label of that axis: 'Angle (deg)' or
'Position along slit (mm)'; data_07..09 / Xscale_* are then in mm, not degrees).
Every entry also has: title, start_time, end_time, ANTARES/MBSAcquisition_1 (the region settings, with center_ke:
the kinetic energy at the centre, which ARPES viewer's k conversion takes), ANTARES/i12-m-c04-op-mono1/energy
(the photon energy), and the beamline's state at the start of the step as COOX writes it (read_snapshot,
config nexus_file.snapshot): every motor as ANTARES/<device, '-' for '/'>/position (the piezo stage as
ANTARES/i12-m-cx1-ex-pi/x, y, z), the sample temperature (i12-m-cx1-ex-tc.2/temperature), the ring current
(ans-ca-machinestatus/current), the polarisation of the undulator in use (hu60 / hu256 polarisation); a position
the scan itself sets replaces the one read at the start. The attributes read at EVERY point (card Data format,
acquisition/data_format.py; none by default): scan_data/data_NN, one value per point on the grid of the scan
(from data_13 in the entries with a cut, after the sensors otherwise; long_name = the Tango attribute; NaN when not
read; the first value also in the entry's ANTARES group when the start snapshot has not got it, so ARPES viewer's
Exp info and Auto Exp. Log keep one value as in COOX's files); a photon-energy entry (one point) has them in its
ANTARES group. pythoncontrol/: the point records as JSON (the read-back
positions of every point), and, for scans that keep the EDC without the cut, the EDCs (edc_energy, and edc
[point][energy] against one motor, [x][y][energy] against two, as the sensors), which ARPES viewer opens as
<entry>#edc: a cut (motor, energy), or a map (x, y, energy) for an EDC-based SPEM. File attributes: scan, title, state (running / finished /
stopped / failed), points_done, setup, parameters (JSON), creator.
"""
import json
import logging
import os
import queue
import threading
import time

from . import livedata

os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")    # HDF5's file locks fail on NFS (/nfs/srv5)

log = logging.getLogger("antares.nexus")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# numbers of a point record that are not sensors (positions, indices, the outer loop)
BOOKKEEPING = {"ix", "iy", "x", "y", "nx", "ny", "region", "position", "hv", "photon_energy", "exposure_ms",
               "S-T", "S-N", "S-Z", "x_read", "y_read", "energy_shift", "fermi_level_ke"}           # x_read / y_read: the positions read back
ARRAYS = ("image", "spectrum", "axis", "energies", "angles", "series", "cut", "positions")
PREFIX = {"map_cut": "MapCut", "photon_energy": "Phd", "spem": "SPEM", "focus": "Focus", "motor_scan": "MotorScan",
          "rotation": "Rotation", "beamline_alignment": "Alignment", "sigray_mcp": "SigRay",
          "beamline_scan": "BeamlineScan"}


# region settings that are the form's, not the analyser's (which sample positions; the row ticked)
NOT_ANALYSER = {"position", "enabled"}


def group_name(device):
    """The group of a Tango device in an entry's ANTARES group, as COOX names it: i12-m-cx1/ex/sample-mt_sz ->
    i12-m-cx1-ex-sample-mt_sz."""
    return str(device).strip().replace("/", "-")


def snapshot_items(config, extra=None):
    """What read_snapshot reads: [(axis or None, device, attribute, group, name)]. The motors of motors.axes
    (their attribute 'position', the piezo stage's X / Y / Z as x / y / z, as in COOX's files), then the devices
    of `extra` (the card Data format, acquisition/data_format.py), else of nexus_file.snapshot."""
    out, seen = [], set()
    for axis, spec in sorted(((config.get("motors") or {}).get("axes") or {}).items()):
        if not isinstance(spec, dict) or not spec.get("device"):
            continue
        attribute = spec.get("attribute", "position")
        key = (spec["device"].lower(), attribute.lower())
        if key not in seen:
            seen.add(key)
            out.append((axis, spec["device"], attribute, group_name(spec["device"]), attribute.lower()))
    for spec in ((config.get("nexus_file") or {}).get("snapshot") or []) if extra is None else extra:
        if isinstance(spec, dict) and spec.get("device") and spec.get("attribute"):
            key = (spec["device"].lower(), spec["attribute"].lower())
            if key not in seen:
                seen.add(key)
                out.append((None, spec["device"], spec["attribute"], group_name(spec["device"]),
                            spec["attribute"].lower()))
    return out


def read_snapshot(config, gateway, undulator=None, polarisation=None, extra=None):
    """The beamline's state now, for the entries of a scan step: [(axis or None, group, name, value)]. An item
    that cannot be read is left out (never raises). `polarisation`: the name read back from `undulator`; `extra`:
    the attributes besides the motors (snapshot_items)."""
    out = []
    for axis, device, attribute, group, name in snapshot_items(config, extra):
        try:
            value = gateway.read_attribute(device, attribute)["value"]
        except Exception:                               # noqa: BLE001 (a device off: its value is not written)
            continue
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            out.append((axis, group, name, float(value)))
        elif isinstance(value, str) and value.strip():
            out.append((axis, group, name, value.strip()))
    if undulator and polarisation:
        out.append((None, str(undulator).lower(), "polarisation", str(polarisation)))
    return out


def center_ke(region):
    """The kinetic energy at the centre of a region: fix_energy (Fixed), the middle of low..high (Swept)."""
    try:
        if str(region.get("mode", "")).strip().lower() == "swept":
            return 0.5 * (float(region["low_energy"]) + float(region["high_energy"]))
        return float(region["fix_energy"])
    except (KeyError, TypeError, ValueError):
        return None


def h5open(path, mode):
    import h5py
    try:
        return h5py.File(path, mode, locking=False)
    except TypeError:                                   # h5py older than 3.5: HDF5_USE_FILE_LOCKING above
        return h5py.File(path, mode)


def local_folder(config):
    """The local folder (no data connection): $ANTARES_NEXUS_FALLBACK, else nexus_file.fallback_folder
    (relative to Python Control's folder), else scan_results/nexus."""
    spec = config.get("nexus_file") or {}
    folder = os.environ.get("ANTARES_NEXUS_FALLBACK") or spec.get("fallback_folder")
    if not folder:
        from . import engine                            # scan_results/ (moved by the tests)
        return os.path.join(engine.RESULTS, "nexus")
    return folder if os.path.isabs(folder) else os.path.join(ROOT, folder)


def choose_folder(config):
    """(folder, where) for the file of a scan WITHOUT the data connection: $ANTARES_NEXUS_DIR, else the local
    folder."""
    if os.environ.get("ANTARES_NEXUS_DIR"):
        return os.environ["ANTARES_NEXUS_DIR"], "ANTARES_NEXUS_DIR"
    return local_folder(config), "local folder (no data connection)"


def folder_of(config):
    """Where the files go, in words (dry runs, messages)."""
    if os.environ.get("ANTARES_NEXUS_DIR"):
        return os.environ["ANTARES_NEXUS_DIR"]
    return "the folder of the data connection (Data storage), else %s" % local_folder(config)


def enabled(config):
    return bool((config.get("nexus_file") or {}).get("enabled", True))


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _scale(axis, n):
    """(min, mult, max) of an analyser axis given as [first, step, n] (acquisition/analyser.py), or a plain list."""
    if axis is None:
        return 0.0, 1.0, float(n - 1)
    axis = list(axis)
    if len(axis) == 3 and float(axis[2]) == int(float(axis[2])) and int(float(axis[2])) == n:
        first, step = float(axis[0]), float(axis[1])
    elif len(axis) == n and n > 1:
        first, step = float(axis[0]), (float(axis[-1]) - float(axis[0])) / (n - 1)
    else:
        first, step = float(axis[0]) if axis else 0.0, 1.0
    return first, step, first + step * (n - 1)


def _sensors(record):
    out = {}
    for key, value in record.items():
        if key in BOOKKEEPING or key in ARRAYS or key.startswith("_"):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = float(value)
    return out


class FolderLost(OSError):
    """The folder of the file does not answer (a network disk gone or hanging)."""


def folder_answers(folder, timeout_s=10.0, to_make=False):
    """(True, "") when os.stat(folder) returns within timeout_s, else (False, why). The stat runs in a daemon
    thread: on a network disk that hangs, that thread stays blocked, the caller does not (h5py would block every
    other h5py call of the program). to_make: a folder not made yet answers when its nearest existing parent does."""
    result = {}

    def probe():
        path = os.path.abspath(folder)
        try:
            while True:
                try:
                    os.stat(path)
                    break
                except FileNotFoundError:
                    parent = os.path.dirname(path)
                    if not to_make or parent == path:
                        raise
                    path = parent
            return True, ""
        except OSError as exc:
            return False, "%s: %s" % (folder, exc)

    req_q = _get_probe_queue()
    reply_q = queue.Queue(maxsize=1)
    req_q.put((probe, reply_q))
    try:
        return reply_q.get(timeout=float(timeout_s))
    except queue.Empty:
        _reset_probe_queue(req_q)
        return False, "%s does not answer (no reply for %g s)" % (folder, float(timeout_s))


_PROBE_LOCK = threading.Lock()
_PROBE_QUEUE = None


def _probe_loop(req_q):
    while True:
        fn, reply_q = req_q.get()
        try:
            reply_q.put(fn())
        except Exception as exc:                            # noqa: BLE001
            reply_q.put((False, str(exc)))


def _get_probe_queue():
    global _PROBE_QUEUE
    with _PROBE_LOCK:
        if _PROBE_QUEUE is None:
            q = queue.Queue()
            t = threading.Thread(target=_probe_loop, args=(q,), name="nexus-folder-probe", daemon=True)
            t.start()
            _PROBE_QUEUE = q
        return _PROBE_QUEUE


def _reset_probe_queue(old_q):
    global _PROBE_QUEUE
    with _PROBE_LOCK:
        if _PROBE_QUEUE is old_q:
            _PROBE_QUEUE = None


def rescue_folders(config):
    """Where a file goes on when its own folder is lost: nexus_file.rescue_folders, else the local folder and
    /var/tmp/antares_rescue (a disk of this computer)."""
    spec = config.get("nexus_file") or {}
    folders = spec.get("rescue_folders") or [local_folder(config), os.path.join("/var/tmp", "antares_rescue")]
    return [f if os.path.isabs(f) else os.path.join(ROOT, f) for f in folders]


class NexusFile(object):
    def __init__(self, config, folder=None, root_name=""):
        import h5py                                     # noqa: F401 (fails early when h5py is missing)
        self.config = config
        self.folder = folder or os.environ.get("ANTARES_NEXUS_DIR") or local_folder(config)
        self.root_name = root_name
        self.path = None
        self.count = 0
        spec = config.get("nexus_file") or {}
        self._size = max(1, int(spec.get("queue_points", 20)))
        self._queue = queue.Queue(maxsize=self._size)
        self._error = None
        self._thread = None
        self.flush_timeout_s = float(spec.get("flush_timeout_s", 300))
        self.probe_timeout_s = float(spec.get("probe_timeout_s", 10))
        self.stall_s = float(spec.get("stall_s", 60))
        self.rescue_enabled = bool(spec.get("rescue", True))
        self.rescue = None                              # {"path", "first_path", "from_point", "reason"} after a switch
        self.notices = []                               # lines for the scan log (taken by the engine)
        self._gen = 0                                   # the writer thread in use (an abandoned one stops)
        self._current = None                            # the item the writer is on
        self._progress = time.time()                    # when the writer last finished an item
        self._wlock = threading.RLock()
        self._stuck = False                             # the writer is stuck inside h5py (see the module text)
        self._head = {}                                 # the file attributes at the start (for a rescue file)
        self._file_base = 0                             # points written before the file in use
        self.scan_id = ""
        self.entries = {}                               # key -> {"name", "kind", ...} of the entries written
        self.regions = {}                               # region number -> settings
        self.region_now = None
        self.photon_energy = None
        self.snapshot = []                              # read_snapshot: the beamline at the start of the step
        # the first data_NN of the values read at every point (Data format "per_point"), in the entries with a cut
        self.recorded_from = 13

    # ---- names of the actuators ----------------------------------------------------------------------
    def actuator_attrs(self, axis):
        """long_name (the Tango attribute) and, when known, units of an actuator dataset (ARPES viewer titles the
        axis with both)."""
        attrs = {"long_name": self.actuator_name(axis)}
        unit = {"DeflX": "deg", "hv": "eV"}.get(axis) or \
            (((self.config.get("motors") or {}).get("axes") or {}).get(axis) or {}).get("unit")
        if unit:
            attrs["units"] = unit
        return attrs

    def actuator_name(self, axis):
        """The Tango attribute of an axis of the scan (what the beamline's files record)."""
        if axis == "DeflX":
            mode = self.config.get("_mode") or {}
            device = mode.get("analyser_device") or (self.config.get("analyser") or {}).get("device", "")
            return "%s/deflx" % device if device else "DeflX"
        if axis == "hv":
            spec = self.config.get("photon_energy") or {}
            return "%s/%s" % (spec.get("device"), spec.get("attribute")) if spec.get("device") else "hv"
        spec = ((self.config.get("motors") or {}).get("axes") or {}).get(axis)
        if spec and spec.get("device"):
            return "%s/%s" % (spec["device"], spec.get("attribute", "position"))
        return str(axis)

    # ---- the steps of a scan -----------------------------------------------------------------------------
    def begin(self, scan, params, info):
        ok, why = folder_answers(self.folder, self.probe_timeout_s, to_make=True)   # hanging disk: refused, not stuck
        if not ok:
            raise FolderLost(why)
        os.makedirs(self.folder, exist_ok=True)
        self.scan_id = info.get("scan_id") or scan.id
        stem = ("%s_%s" % (self.root_name, time.strftime("%Y-%m-%d_%H-%M-%S")) if self.root_name
                else "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), self.scan_id))
        self.path = os.path.join(self.folder, stem + ".nxs")
        k = 2
        while os.path.exists(self.path):                # two steps in the same second
            self.path = os.path.join(self.folder, "%s_%d.nxs" % (stem, k))
            k += 1
        self._head = {"NX_class": "NXroot", "creator": "ANTARES Python Control (acquisition/nexus_file.py)",
                      "file_time": _now(), "scan": scan.id, "title": scan.title, "state": "running",
                      "message": "", "points_done": 0, "setup": info.get("setup", ""),
                      "acquisition_mode": info.get("mode", ""), "backend": info.get("backend", ""),
                      "start_time": _now(), "end_time": "",
                      "data_format": json.dumps(info.get("data_format") or {}),
                      "parameters": json.dumps({k: _jsonable(v) for k, v in params.items()
                                                if not k.startswith("_")})}
        with h5open(self.path, "w") as fh:
            fh.attrs.update(self._head)
        self._start_writer(self._queue)
        return self.path

    # ---- the background writer ---------------------------------------------------------------------------
    def _start_writer(self, q):
        with self._wlock:
            self._gen += 1
            self._queue = q
            self._progress = time.time()
            self._thread = threading.Thread(target=self._work, args=(self._gen, q), name="nexus-writer", daemon=True)
            self._thread.start()

    def _work(self, gen, q):
        while True:
            item = q.get()
            try:
                with self._wlock:
                    if gen != self._gen:                # given up while stuck: what it holds is saved apart
                        if item is not None:
                            self._dump_unwritten([item], "late")
                        return
                    if item is None:
                        return
                    self._current = item
                if self._error is None:
                    try:
                        self._apply(item)
                    except Exception as exc:            # noqa: BLE001 (given to the scan at its next point)
                        if gen != self._gen:
                            return
                        log.exception("NeXus file %s", self.path)
                        if self._failover(exc):
                            try:                        # the same point again, in the rescue file
                                self._apply(item)
                            except Exception as again:  # noqa: BLE001
                                log.exception("NeXus rescue file %s", self.path)
                                self._error = again
                        else:
                            self._error = exc
                with self._wlock:
                    if gen == self._gen:
                        self._current = None
                        self._progress = time.time()
            finally:
                q.task_done()

    def _apply(self, item):
        """One item of the queue; the folder is checked first when it touches the file."""
        if item[0] in (self._point, self._drop, self._note_correction):
            ok, why = folder_answers(self.folder, self.probe_timeout_s)
            if not ok:
                raise FolderLost(why)
        item[0](*item[1:])

    def _rescue_folder(self):
        """The first rescue folder that answers (made if needed), or None."""
        for folder in rescue_folders(self.config):
            if os.path.abspath(folder) == os.path.abspath(self.folder):
                continue
            if not folder_answers(folder, self.probe_timeout_s, to_make=True)[0]:
                continue
            try:
                os.makedirs(folder, exist_ok=True)
                return folder
            except OSError:
                continue
        return None

    def _failover(self, exc):
        """(writer thread) The file is continued in a rescue file on this computer (see the module text). False when
        not possible (switched off, already in a rescue file, no rescue folder answers)."""
        with self._wlock:
            if not self.rescue_enabled or self.rescue is not None or self._stuck:
                return False
            reason = "%s: %s" % (type(exc).__name__, " ".join(str(exc).split())[:300])
            stem = os.path.splitext(os.path.basename(self.path))[0]
            folder = self._rescue_folder()
            if folder is None:
                return False
            try:
                path, k = os.path.join(folder, stem + "_rescue.nxs"), 2
                while os.path.exists(path):
                    path, k = os.path.join(folder, "%s_rescue_%d.nxs" % (stem, k)), k + 1
                head = dict(self._head, rescue_of=self.path, rescue_from_point=self.count + 1, rescue_reason=reason,
                            file_time=_now())
                with h5open(path, "w") as fh:
                    fh.attrs.update(head)
            except Exception:                           # noqa: BLE001 (no rescue: the scan stops as before)
                log.exception("NeXus rescue file in %s", folder)
                return False
            self.rescue = {"path": path, "first_path": self.path, "from_point": self.count + 1, "reason": reason}
            self.notices.append(
                "DATA DISK LOST (%s). Points 1 to %d are in %s; from point %d on the scan goes on in a RESCUE FILE on "
                "this computer: %s. Copy it to the project folder when the disk is back."
                % (reason, self.count, self.path, self.count + 1, path))
            self.path, self.folder = path, folder
            self.entries, self._order, self._file_base = {}, [], self.count
            return True

    def _dump_unwritten(self, items, why):
        """Points that h5py cannot write (a disk hanging inside a write blocks every h5py call): their images (.npy)
        and records (.jsonl) in the rescue folder, without h5py. Returns a line for the scan log."""
        points = [it for it in items if it and it[0] == self._point]
        if not points:
            return "no point was waiting"
        folder = self._rescue_folder()
        if folder is None:
            return "%d point(s) LOST: no rescue folder answers" % len(points)
        stem = os.path.join(folder, os.path.splitext(os.path.basename(self.path))[0] + "_unwritten")
        np = livedata.np
        saved = 0
        for _fn, index, record, image, _plan in points:
            try:
                line = dict({k: _jsonable(v) for k, v in record.items() if k not in ARRAYS},
                            point=index, image_file=None, why=why)
                if image is not None and np is not None:
                    name = "%s_point%05d.npy" % (stem, int(index))
                    np.save(name, np.asarray(image))
                    line["image_file"] = os.path.basename(name)
                for key in ("spectrum", "axis", "energies", "angles", "positions"):
                    if record.get(key) is not None:
                        line[key] = _jsonable(record[key])
                with open(stem + ".jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(line) + "\n")
                saved += 1
            except Exception:                           # noqa: BLE001 (the next point)
                log.exception("unwritten point %s", index)
        return "%d of %d point(s) not in the file were saved apart (numpy + JSON, no h5py): %s.jsonl" % (
            saved, len(points), stem)

    def _give_up_stuck(self, why):
        """(scan thread) The writer is stuck inside h5py: the points waiting are saved apart and the scan is told
        (its next point raises). The stuck thread ends when (if ever) its call returns."""
        with self._wlock:
            if self._stuck:
                return
            old = self._queue
            items = [self._current] if self._current is not None else []
            while True:
                try:
                    item = old.get_nowait()
                except queue.Empty:
                    break
                old.task_done()
                if item is not None:
                    items.append(item)
            self._gen += 1
            self._stuck = True
            try:
                old.put_nowait(None)
            except queue.Full:
                pass
            dumped = self._dump_unwritten(items, why)
            self._error = OSError("%s. The file %s keeps the points written before; %s" % (why, self.path, dumped))
            self.notices.append("DATA DISK NOT ANSWERING: %s" % self._error)

    def _put(self, *item):
        """Hand an item to the writer (no item: the end mark). The scan waits only while queue_points items are
        waiting, and never longer than stall_s without the writer finishing one (STOP keeps working meanwhile)."""
        while True:
            if self._error is not None and item:
                raise self._error
            if self._stuck:
                return
            try:
                self._queue.put(item or None, timeout=0.5)
                return
            except queue.Full:
                pass
            if time.time() - self._progress > self.stall_s:
                self._give_up_stuck("the data disk did not finish writing one point in %.0f s (%s)"
                                    % (time.time() - self._progress, self.folder))

    def pending(self):
        return self._queue.qsize()

    def wait(self):
        """Until every point handed over so far is in the file (tests, the server test)."""
        self._queue.join()

    def set_snapshot(self, items):
        """The beamline's state at the start of the step (read_snapshot), for the entries made after this."""
        self._put(self._set_snapshot, list(items or []))

    def _set_snapshot(self, items):
        self.snapshot = items

    def note_correction(self, event):
        """A correction made during the scan (acquisition/position_lock.py), in order with the points: the file
        attributes "corrections" (JSON list) and "corrections_text" (one line each: between which two points)."""
        self._put(self._note_correction, dict(event))

    def _note_correction(self, event):
        with h5open(self.path, "a") as fh:
            try:
                done = json.loads(fh.attrs.get("corrections") or "[]")
            except (TypeError, ValueError):
                done = []
            done.append({k: _jsonable(v) for k, v in event.items()})
            fh.attrs["corrections"] = json.dumps(done)
            # the point numbers of THIS file (a scan list: one file per step)
            after = int(event.get("step_point") or 0)
            line = "%s  %s %s: %s" % (event.get("time", ""), event.get("kind", ""),
                                      "between points %d and %d" % (after, after + 1) if after else
                                      "before the first point", event.get("text", ""))
            text = fh.attrs.get("corrections_text") or ""
            text = text.decode() if isinstance(text, bytes) else str(text)
            fh.attrs["corrections_text"] = (text + "\n" if text else "") + line

    def region(self, number, region):
        self._put(self._region, number, dict(region or {}))

    def _region(self, number, region):
        self.regions[number] = region
        self.region_now = number

    def point(self, index, record, plan=None):
        """Hand one point to the writer thread (the image is taken now: the engine moves it away after this)."""
        from .storage import _raw_image
        image = _raw_image(record.get("image"))
        light = {k: v for k, v in record.items() if k != "image"}
        self._put(self._point, index, light, image, plan)

    def drop(self, count):
        """After a beam loss: the last `count` points are measured again; they leave the file first (in order with
        the points handed over before)."""
        self._put(self._drop, int(count))

    def _drop(self, count):
        """Every growing dataset (one row per point) of the entry of each point dropped loses its last row; an
        entry left without points is removed. Fixed grids (SPEM [y][x]...) are written over when measured again."""
        import h5py
        order = getattr(self, "_order", [])
        with h5open(self.path, "a") as fh:
            for _ in range(min(count, len(order))):
                key = order.pop()
                entry = self.entries.get(key)
                if entry is None or entry["name"] not in fh:
                    continue
                g = fh[entry["name"]]
                n = entry.get("n", 1)
                growing = []
                g.visititems(lambda name, obj: growing.append(obj) if isinstance(obj, h5py.Dataset)
                             and obj.maxshape and obj.maxshape[0] is None and obj.shape[0] == n else None)
                for data in growing:
                    data.resize((n - 1,) + data.shape[1:])
                entry["n"] = n - 1
                if entry["n"] <= 0:
                    del fh[entry["name"]]
                    del self.entries[key]
                self.count = max(0, self.count - 1)
            fh.attrs["points_done"] = self.count - self._file_base

    def _point(self, index, record, image, plan):
        import h5py
        np = livedata.np
        if record.get("photon_energy") is not None:
            self.photon_energy = record["photon_energy"]
        with h5open(self.path, "a") as fh:
            entry = self._entry(fh, record, image, plan)
            entry["n"] = entry.get("n", 0) + 1          # the points of this entry, in order (beam loss: _drop)
            if not hasattr(self, "_order"):
                self._order = []
            self._order.append(next(k for k, e in self.entries.items() if e is entry))
            kind = entry["kind"]
            g = fh[entry["name"]]
            if kind == "spem":
                self._spem_point(g, entry, record, image)
            elif kind == "map":
                self._map_point(g, entry, record, image)
            elif kind == "phd":
                self._phd_point(g, entry, record, image)
            else:
                self._sensor_point(g, entry, record)
            if record.get("recorded"):
                self._recorded_point(g, entry, record, kind)
            spectrum = record.get("spectrum")
            if spectrum and image is None and np is not None:   # an EDC scan: its only spectra (ARPES viewer:
                # <entry>#edc); with a cut, the EDC is the cut summed over the angle, already in data_11
                own = g.require_group("pythoncontrol")
                spec = np.asarray(spectrum, dtype=float).ravel()
                if record.get("nx") is not None and record.get("ny") is not None:
                    # two motors: on the grid of the sensors, [x (slow)][y (fast)][energy], NaN where not measured
                    if "edc" not in own:
                        own.create_dataset("edc", shape=(int(record["nx"]), int(record["ny"]), spec.size), dtype="f8",
                                           fillvalue=float("nan"), chunks=(1, 1, spec.size), compression="gzip",
                                           compression_opts=4)
                    own["edc"][int(record["ix"]), int(record["iy"])] = spec
                else:
                    self._grow(own, "edc", spec, spec.shape, "f8")
                if record.get("axis") is not None and "edc_energy" not in own:
                    own.create_dataset("edc_energy", data=np.asarray(record["axis"], dtype=float))
            own = g.require_group("pythoncontrol")
            self._grow(own, "record_json", json.dumps({k: _jsonable(v) for k, v in record.items()
                                                       if k not in ARRAYS and not k.startswith("_")}),
                       (), h5py.string_dtype())
            self._text(g, "end_time", _now())
            self.count += 1
            fh.attrs["points_done"] = self.count - self._file_base
            fh.attrs["end_time"] = _now()

    def end(self, state, message):
        """Wait until the writer has written every point (flush_timeout_s at most), then the final state. A writer
        stuck inside h5py: nothing more is asked of h5py (it would wait as well)."""
        self._put()                                     # the end mark, as the points
        thread = self._thread
        if thread is not None and not self._stuck:
            deadline = time.time() + self.flush_timeout_s     # the points waiting are written; a writer that does
            while thread.is_alive() and time.time() < deadline:   # not finish one in stall_s is stuck
                thread.join(0.5)
                if time.time() - self._progress > self.stall_s:
                    break
            if thread.is_alive():
                self._give_up_stuck("%d point(s) still not written after %g s (network disk?)"
                                    % (self.pending() + (1 if self._current is not None else 0), self.flush_timeout_s))
        if self._stuck:
            raise OSError(str(self._error))
        ok, why = folder_answers(self.folder, self.probe_timeout_s)
        if not ok:
            raise OSError("the final state was not written: %s" % why)
        with h5open(self.path, "a") as fh:
            fh.attrs.update({"state": state, "message": message or "", "points_done": self.count - self._file_base,
                             "end_time": _now()})
        if self.rescue is not None:                     # the first part: its state says where the rest is
            first = self.rescue["first_path"]
            if folder_answers(os.path.dirname(first), self.probe_timeout_s)[0]:
                try:
                    with h5open(first, "a") as fh:
                        fh.attrs.update({"state": "continued in %s" % self.path, "end_time": _now()})
                except Exception:                       # noqa: BLE001 (the disk is still away: said in the log)
                    pass
        if self._error is not None:
            raise OSError("some points were not written: %s" % self._error)
        return self.path

    def take_notices(self):
        with self._wlock:
            out, self.notices = self.notices, []
        return out

    # ---- helpers -------------------------------------------------------------------------------------
    @staticmethod
    def _text(group, name, value):
        if name in group:
            del group[name]
        group.create_dataset(name, data=str(value))

    def _grow(self, group, name, value, shape=(), dtype="f8", attrs=None):
        """Append one row to a resizable dataset of rows of `shape`."""
        if name not in group:
            level = int((self.config.get("nexus_file") or {}).get("compression_level", 4))
            extra = ({"compression": "gzip", "compression_opts": max(1, min(9, level))}
                     if shape and level > 0 else {})
            data = group.create_dataset(name, shape=(0,) + tuple(shape), maxshape=(None,) + tuple(shape),
                                        dtype=dtype, chunks=(1,) + tuple(shape) if shape else True, **extra)
            for key, item in (attrs or {}).items():
                data.attrs[key] = item
        data = group[name]
        n = data.shape[0]
        data.resize((n + 1,) + data.shape[1:])
        data[n] = value

    def _entry(self, fh, record, image, plan):
        """The entry of this point (made at its first point): one per region, sample position, photon energy."""
        region = record.get("region", self.region_now)
        if self.scan_id == "photon_energy" and image is not None:
            key, kind = ("phd", len(self.entries)), "phd"          # one entry per photon energy (and region)
        else:
            key = (record.get("position"), region, record.get("hv"))
            two_d = record.get("nx") is not None and record.get("ny") is not None
            kind = ("spem" if two_d else "map") if image is not None else "sensor"
        if key in self.entries:
            return self.entries[key]
        prefix = PREFIX.get(self.scan_id, "Scan")
        name = "%s_%04d" % (prefix, len([e for e in self.entries.values() if e["name"].startswith(prefix)]) + 1)
        g = fh.create_group(name)
        g.attrs["NX_class"] = "NXentry"
        self._text(g, "title", "%s (ANTARES Python Control)" % fh.attrs.get("title", ""))
        self._text(g, "start_time", _now())
        self._text(g, "end_time", _now())
        antares = g.create_group("ANTARES")
        antares.attrs["NX_class"] = "NXinstrument"
        mbs = antares.create_group("MBSAcquisition_1")
        settings = self.regions.get(region) or {}
        for k, v in settings.items():
            if isinstance(v, (int, float, str)) and not isinstance(v, bool) and v != "" and k not in NOT_ANALYSER:
                mbs.create_dataset(str(k), data=v)
        if settings and "center_ke" not in mbs and center_ke(settings) is not None:
            mbs.create_dataset("center_ke", data=center_ke(settings))
        if image is not None:                       # the detector axis along the slit: angle, or position (spatial)
            if record.get("angle_name"):
                mbs.create_dataset("xscale_name", data=str(record["angle_name"]))
            mbs.create_dataset("slit_axis", data=livedata.slit_axis_label(record.get("angle_name"),
                                                                          settings.get("lens_mode")))
        energy = record.get("hv") if record.get("hv") is not None else self.photon_energy
        if energy is not None:
            antares.create_group("i12-m-c04-op-mono1").create_dataset("energy", data=float(energy))
        self._write_snapshot(antares, record)
        entry = {"name": name, "kind": kind, "region": region}
        axes = list(plan.axes) if plan is not None else []
        region_spec = (self.regions.get(region) or None)
        entry["axes"] = []
        for a in axes:
            try:
                entry["axes"].append((a.name, [float(v) for v in a.values(region_spec)]))
            except Exception:                           # noqa: BLE001 (values of another region: none known)
                entry["axes"].append((a.name, []))
        self.entries[key] = entry
        return entry

    def _write_snapshot(self, antares, record):
        """The beamline's state into a new entry (COOX's layout): what was read at the start of the step, a
        position the scan sets (read back, else as set) instead of the one read then. What the entry already
        has (the photon energy of the scan) is kept."""
        moved = dict(record.get("positions") or {})
        moved.update(record.get("read") or {})
        for axis, group, name, value in self.snapshot:
            if axis is not None and isinstance(moved.get(axis), (int, float)) and not isinstance(moved[axis], bool):
                value = float(moved[axis])
            target = antares.require_group(group)
            if name not in target:
                target.create_dataset(name, data=value)

    def _scales(self, sd, record, image, n=None):
        """data_04..09: the energy and angle scales (one value, or one per point when n is given)."""
        e = _scale(record.get("energies"), image.shape[1])
        a = _scale(record.get("angles"), image.shape[0])
        for name, value in zip(("data_04", "data_05", "data_06", "data_07", "data_08", "data_09"), e + a):
            if n is None:
                if name not in sd:
                    sd.create_dataset(name, data=float(value))
            else:
                self._grow(sd, name, float(value))

    def _trajectory(self, g, index, axis, values):
        t = g.require_group("scan_config").require_group("trajectory").require_group("actuator_%d_1" % index)
        self._text(t, "name", self.actuator_name(axis))
        step = (values[1] - values[0]) if len(values) > 1 else 0.0
        for k, v in (("from", values[0] if values else 0.0), ("to", values[-1] if values else 0.0), ("delta", step)):
            if k in t:
                del t[k]
            t.create_dataset(k, data=float(v))

    # case 2: [y][x][angle][energy]
    def _spem_point(self, g, entry, record, image):
        sd = g.require_group("scan_data")
        nx, ny = int(record["nx"]), int(record["ny"])
        na, ne = image.shape
        if "data_12" not in sd:
            axes = entry["axes"]
            xs = axes[0][1] if len(axes) > 0 else list(range(nx))
            ys = axes[1][1] if len(axes) > 1 else list(range(ny))
            self._trajectory(g, 1, axes[0][0] if axes else "X", [float(v) for v in xs])
            self._trajectory(g, 2, axes[1][0] if len(axes) > 1 else "Y", [float(v) for v in ys])
            sd.create_dataset("data_12", shape=(ny, nx, na, ne), dtype=image.dtype, chunks=(1, 1, na, ne),
                              compression="gzip", compression_opts=4)
            sd.create_dataset("data_11", shape=(ny, nx, na), dtype="f8")
            sd.create_dataset("data_01", shape=(ny, nx, ne), dtype="f8")
            self._scales(sd, record, image)
        ix, iy = int(record["ix"]), int(record["iy"])
        sd["data_12"][iy, ix] = image
        sd["data_11"][iy, ix] = image.sum(axis=1)
        sd["data_01"][iy, ix] = image.sum(axis=0)

    # case 4: actuator_1_1 [point], data_11 [point][angle][energy]
    def _map_point(self, g, entry, record, image):
        sd = g.require_group("scan_data")
        axis = entry["axes"][0][0] if entry["axes"] else "DeflX"
        self._grow(sd, "actuator_1_1", float(record.get("x") or 0.0), attrs=self.actuator_attrs(axis))
        self._scales(sd, record, image, n=True)
        self._grow(sd, "data_11", image, image.shape, image.dtype)

    # case 6: one entry per photon energy
    def _phd_point(self, g, entry, record, image):
        mbs = g.require_group("MBS_0_0")
        mbs.create_dataset("Image32_1", data=image, compression="gzip", compression_opts=4)
        e = _scale(record.get("energies"), image.shape[1])
        a = _scale(record.get("angles"), image.shape[0])
        for name, value in zip(("Escale_Min_1", "Escale_Mult_1", "Escale_Max_1", "Xscale_Min_1", "Xscale_Mult_1",
                                "Xscale_Max_1"), e + a):
            mbs.create_dataset(name, data=float(value))
        hv = record.get("x") if record.get("x") is not None else record.get("photon_energy")
        if hv is not None:
            mbs.create_dataset("hv", data=float(hv))
            mono = g["ANTARES"].require_group("i12-m-c04-op-mono1")
            if "energy" in mono:
                del mono["energy"]
            mono.create_dataset("energy", data=float(hv))
        # Photon Energy: the energy window moved with hv (owner 2026-12-16). Energy_shift_eV: how far from the window
        # of hv initial; Fermi_level_KE: the gold Fermi edge's kinetic energy at this hv (the calibration), which
        # ARPES viewer takes as the frame's Fermi level (without it: E_kin - hv + its work function, as before)
        if record.get("energy_shift") is not None:
            mbs.create_dataset("Energy_shift_eV", data=float(record["energy_shift"]))
        if record.get("fermi_level_ke") is not None:
            mbs.create_dataset("Fermi_level_KE", data=float(record["fermi_level_ke"]))

    # case 7: one number per point and sensor
    def _sensor_point(self, g, entry, record):
        np = livedata.np
        sd = g.require_group("scan_data")
        sensors = _sensors(record)
        if "sensors" not in entry:                      # the sensors of the first point: data_01, data_02...
            entry["sensors"] = {name: "data_%02d" % (i + 1) for i, name in enumerate(sorted(sensors))}
        two_d = record.get("nx") is not None and record.get("ny") is not None
        if two_d:
            nx, ny = int(record["nx"]), int(record["ny"])
            if "actuator_1_1" not in sd:
                axes = entry["axes"]
                for k, (axis, values) in ((1, axes[1]), (2, axes[0])):     # actuator_1_1 = the fast one
                    sd.create_dataset("actuator_%d_1" % k, data=np.asarray(values, dtype=float))
                    sd["actuator_%d_1" % k].attrs.update(self.actuator_attrs(axis))
                for name, dataset in entry["sensors"].items():
                    sd.create_dataset(dataset, shape=(nx, ny), dtype="f8", fillvalue=float("nan"))
                    sd[dataset].attrs["long_name"] = name
            for name, dataset in entry["sensors"].items():
                sd[dataset][int(record["ix"]), int(record["iy"])] = sensors.get(name, float("nan"))
            return
        axis = entry["axes"][0][0] if entry["axes"] else "point"
        x = record.get("x") if record.get("x") is not None else float(self.count + 1)
        self._grow(sd, "actuator_1_1", float(x), attrs=self.actuator_attrs(axis))
        for name, dataset in entry["sensors"].items():
            self._grow(sd, dataset, sensors.get(name, float("nan")), attrs={"long_name": name})

    # the values read at every point (Data format "per_point", acquisition/data_format.py)
    def _recorded_point(self, g, entry, record, kind):
        recorded = record["recorded"]

        def number(value):
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else float("nan")
        if kind == "phd":                               # one point per entry: in its ANTARES group, as the snapshot
            antares = g.require_group("ANTARES")
            for name, value in recorded.items():
                device, attribute = name.rsplit("/", 1)
                target = antares.require_group(group_name(device))
                if attribute.lower() in target:
                    del target[attribute.lower()]
                if value is not None:
                    target.create_dataset(attribute.lower(), data=value if isinstance(value, str) else number(value))
                    target[attribute.lower()].attrs["recorded"] = "every point (Data format)"
                    target[attribute.lower()].attrs["long_name"] = name
            return
        if "recorded" not in entry:                     # the first value also in the ANTARES group (COOX's single
            antares = g.require_group("ANTARES")        # value: ARPES viewer's Exp info and Auto Exp. Log read it),
            for name, value in recorded.items():        # unless the start snapshot already wrote it
                if value is None:
                    continue
                device, attribute = name.rsplit("/", 1)
                target = antares.require_group(group_name(device))
                if attribute.lower() not in target:
                    target.create_dataset(attribute.lower(), data=value if isinstance(value, str) else number(value))
        sd = g.require_group("scan_data")
        if "recorded" not in entry:                     # data_NN of each attribute, at the first point of the entry
            k = self.recorded_from if kind in ("spem", "map") else len(entry.get("sensors") or {}) + 1
            entry["recorded"] = {}
            for name in recorded:
                while "data_%02d" % k in sd or "data_%02d" % k in entry["recorded"].values():
                    k += 1
                entry["recorded"][name] = "data_%02d" % k
                k += 1
        grid = record.get("nx") is not None and record.get("ny") is not None
        for name, dataset in entry["recorded"].items():
            value = number(recorded.get(name))
            if grid:
                nx, ny, ix, iy = int(record["nx"]), int(record["ny"]), int(record["ix"]), int(record["iy"])
                spem = kind == "spem"                   # SPEM cubes are [y][x]; the sensors' grids [x][y]
                if dataset not in sd:
                    sd.create_dataset(dataset, shape=(ny, nx) if spem else (nx, ny), dtype="f8",
                                      fillvalue=float("nan"))
                    sd[dataset].attrs["long_name"] = name
                    sd[dataset].attrs["recorded"] = "every point (Data format)"
                sd[dataset][(iy, ix) if spem else (ix, iy)] = value
            else:
                self._grow(sd, dataset, value, attrs={"long_name": name, "recorded": "every point (Data format)"})


def summary(path):
    """A few lines about one .nxs file (server tests): state, points, the entries and their data. Never raises."""
    try:
        with h5open(path, "r") as fh:
            a = fh.attrs

            def text(name):
                value = a.get(name, "")
                return value.decode() if isinstance(value, bytes) else str(value)
            lines = ["%s: %s, state %s, %d point(s), %s .. %s, setup %s" % (
                os.path.basename(path), text("scan"), text("state"), int(a.get("points_done", 0)),
                text("start_time"), text("end_time"), text("setup"))]
            if text("message"):
                lines.append("   message: %s" % text("message"))
            for name in fh:
                g = fh[name]
                parts = []
                for sub in ("scan_data", "MBS_0_0"):
                    if sub in g:
                        for key in sorted(g[sub]):
                            item = g[sub][key]
                            if hasattr(item, "shape") and item.ndim >= 1 and item.size > 1:
                                parts.append("%s/%s %s" % (sub, key, list(item.shape)))
                lines.append("   entry %s: %s" % (name, ", ".join(parts) or "(scalars only)"))
            return lines
    except Exception as exc:                            # noqa: BLE001 (a report line, never an error)
        return ["%s: NOT READABLE (%s: %s)" % (os.path.basename(path), type(exc).__name__, exc)]
