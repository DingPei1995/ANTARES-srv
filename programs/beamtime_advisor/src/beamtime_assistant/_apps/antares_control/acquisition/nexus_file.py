# -*- coding: utf-8 -*-
"""
One NeXus file (.nxs, HDF5) per scan, written by this program point by point IN THE ANTARES (COOX) LAYOUT, the one
ARPES viewer's loader reads (arpes_viewer/loader/beamlines/antares.py): the files open there like the files of the
beamline. Config: config/acquisition.json "nexus_file". Dry runs and analyser test runs write none.

Where (choose_folder; the SOLEIL recording chain is NOT used, acquisition/data_sync.py):
    on srv5, as the data storage always wrote:  <spoolProjectPath>/<dataSubDirectory>/<rootFileName>_<YYYY-MM-DD_
    HH-MM-SS>.nxs, e.g. /nfs/srv5/spool1/tangorecorder/20262169/30TMG/S30TMG_2026-11-24_14-19-32.nxs (names read from
    the RecordingManager, read only, else remembered); when srv5 cannot be written: the local fallback folder
    ($ANTARES_NEXUS_FALLBACK, test_data/ on the servers; else nexus_file.fallback_folder; else scan_results/nexus),
    copied to srv5 after the scan. $ANTARES_NEXUS_DIR forces one folder (tests).
    Without a root file name: <YYYYmmdd_HHMMSS>_<scan id>.nxs.

The points are handed to a BACKGROUND THREAD that writes them (the scan never waits for the network disk; at most
nexus_file.queue_points points wait in memory). The file is OPENED, ONE POINT WRITTEN AND CLOSED again at every
point: between two points it is a complete, closed HDF5 file, so a scan stopped, failed or cut by a crash keeps
every point written before. HDF5 file locking is off (it fails on NFS). Points not measured keep 0 (as in the
beamline's files of a stopped scan; the loader cuts them off).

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
  Scans without a cut (Total intensity, EDC, MCP, photodiodes)       case 7
      scan_data/actuator_1_1 (fast / only axis), actuator_2_1 (slow); data_01, data_02... one number per point
      (attribute long_name: total, mcp_intensity, a diode...); [slow][fast] for 2D scans
Every entry also has: title, start_time, end_time, ANTARES/MBSAcquisition_1 (the region settings),
ANTARES/i12-m-c04-op-mono1/energy (the photon energy when known), pythoncontrol/ (the point records as JSON, the
EDCs). File attributes: scan, title, state (running / finished / stopped / failed), points_done, setup,
parameters (JSON), creator.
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
               "S-T", "S-N", "S-Z"}
ARRAYS = ("image", "spectrum", "axis", "energies", "angles", "series", "cut", "positions")
PREFIX = {"map_cut": "MapCut", "photon_energy": "Phd", "spem": "SPEM", "focus": "Focus", "motor_scan": "MotorScan",
          "rotation": "Rotation", "beamline_alignment": "Alignment", "sigray_mcp": "SigRay"}


def h5open(path, mode):
    import h5py
    try:
        return h5py.File(path, mode, locking=False)
    except TypeError:                                   # h5py older than 3.5: HDF5_USE_FILE_LOCKING above
        return h5py.File(path, mode)


def local_folder(config):
    """The local fallback folder (srv5 not writable): $ANTARES_NEXUS_FALLBACK, else nexus_file.fallback_folder
    (relative to Python Control's folder), else scan_results/nexus."""
    spec = config.get("nexus_file") or {}
    folder = os.environ.get("ANTARES_NEXUS_FALLBACK") or spec.get("fallback_folder")
    if not folder:
        from . import engine                            # scan_results/ (moved by the tests)
        return os.path.join(engine.RESULTS, "nexus")
    return folder if os.path.isabs(folder) else os.path.join(ROOT, folder)


def choose_folder(config, paths):
    """(folder, where) for the file of the scan starting now: $ANTARES_NEXUS_DIR; srv5 (the data storage's folder of
    the project); or the local fallback folder, with the reason."""
    from . import data_sync
    if os.environ.get("ANTARES_NEXUS_DIR"):
        return os.environ["ANTARES_NEXUS_DIR"], "ANTARES_NEXUS_DIR"
    spool = data_sync.data_folder(paths, "spool")
    ok, why = data_sync.writable_folder(spool)
    if ok:
        return spool, "srv5 (data storage folder of project %s)" % (paths.get("project") or "?")
    return local_folder(config), "LOCAL fallback: srv5 not usable (%s); copied to srv5 after the scan when it is" % why


def folder_of(config):
    """Where the files go, in words (dry runs, messages)."""
    if os.environ.get("ANTARES_NEXUS_DIR"):
        return os.environ["ANTARES_NEXUS_DIR"]
    return "<spoolProjectPath>/<dataSubDirectory> on srv5 (else %s)" % local_folder(config)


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


class NexusFile(object):
    def __init__(self, config, folder=None, root_name=""):
        import h5py                                     # noqa: F401 (fails early when h5py is missing)
        self.config = config
        self.folder = folder or os.environ.get("ANTARES_NEXUS_DIR") or local_folder(config)
        self.root_name = root_name
        self.path = None
        self.count = 0
        spec = config.get("nexus_file") or {}
        self._queue = queue.Queue(maxsize=max(1, int(spec.get("queue_points", 20))))
        self._error = None
        self._thread = None
        self.flush_timeout_s = float(spec.get("flush_timeout_s", 300))
        self.scan_id = ""
        self.entries = {}                               # key -> {"name", "kind", ...} of the entries written
        self.regions = {}                               # region number -> settings
        self.region_now = None
        self.photon_energy = None

    # ---- names of the actuators ----------------------------------------------------------------------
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
        os.makedirs(self.folder, exist_ok=True)
        self.scan_id = info.get("scan_id") or scan.id
        stem = ("%s_%s" % (self.root_name, time.strftime("%Y-%m-%d_%H-%M-%S")) if self.root_name
                else "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), self.scan_id))
        self.path = os.path.join(self.folder, stem + ".nxs")
        k = 2
        while os.path.exists(self.path):                # two steps in the same second
            self.path = os.path.join(self.folder, "%s_%d.nxs" % (stem, k))
            k += 1
        with h5open(self.path, "w") as fh:
            fh.attrs.update({"NX_class": "NXroot", "creator": "ANTARES Python Control (acquisition/nexus_file.py)",
                             "file_time": _now(), "scan": scan.id, "title": scan.title, "state": "running",
                             "message": "", "points_done": 0, "setup": info.get("setup", ""),
                             "acquisition_mode": info.get("mode", ""), "backend": info.get("backend", ""),
                             "start_time": _now(), "end_time": "",
                             "parameters": json.dumps({k: _jsonable(v) for k, v in params.items()
                                                       if not k.startswith("_")})})
        self._thread = threading.Thread(target=self._work, name="nexus-writer", daemon=True)
        self._thread.start()
        return self.path

    # ---- the background writer ---------------------------------------------------------------------------
    def _work(self):
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                if self._error is None:
                    try:
                        item[0](*item[1:])
                    except Exception as exc:            # noqa: BLE001 (given to the scan at its next point)
                        log.exception("NeXus file %s", self.path)
                        self._error = exc
            finally:
                self._queue.task_done()

    def _put(self, *item):
        if self._error is not None:
            raise self._error
        self._queue.put(item)                           # waits only when queue_points points are not written yet

    def pending(self):
        return self._queue.qsize()

    def wait(self):
        """Until every point handed over so far is in the file (tests, the server test)."""
        self._queue.join()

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

    def _point(self, index, record, image, plan):
        import h5py
        np = livedata.np
        if record.get("photon_energy") is not None:
            self.photon_energy = record["photon_energy"]
        with h5open(self.path, "a") as fh:
            entry = self._entry(fh, record, image, plan)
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
            spectrum = record.get("spectrum")
            if spectrum and np is not None:            # EDCs: beside the ANTARES layout (the loader ignores them)
                own = g.require_group("pythoncontrol")
                spec = np.asarray(spectrum, dtype=float).ravel()
                self._grow(own, "edc", spec, spec.shape, "f8")
                if record.get("axis") is not None and "edc_energy" not in own:
                    own.create_dataset("edc_energy", data=np.asarray(record["axis"], dtype=float))
            own = g.require_group("pythoncontrol")
            self._grow(own, "record_json", json.dumps({k: _jsonable(v) for k, v in record.items()
                                                       if k not in ARRAYS and not k.startswith("_")}),
                       (), h5py.string_dtype())
            self._text(g, "end_time", _now())
            self.count += 1
            fh.attrs["points_done"] = self.count
            fh.attrs["end_time"] = _now()

    def end(self, state, message):
        """Wait until the writer has written every point (flush_timeout_s at most), then the final state."""
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(self.flush_timeout_s)
            if self._thread.is_alive():
                raise OSError("%d point(s) still not written after %g s (network disk?); they are written as the "
                              "disk answers, the state stays 'running'" % (self.pending(), self.flush_timeout_s))
        with h5open(self.path, "a") as fh:
            fh.attrs.update({"state": state, "message": message or "", "points_done": self.count,
                             "end_time": _now()})
        if self._error is not None:
            raise OSError("some points were not written: %s" % self._error)
        return self.path

    # ---- helpers -------------------------------------------------------------------------------------
    @staticmethod
    def _text(group, name, value):
        if name in group:
            del group[name]
        group.create_dataset(name, data=str(value))

    @staticmethod
    def _grow(group, name, value, shape=(), dtype="f8", attrs=None):
        """Append one row to a resizable dataset of rows of `shape`."""
        if name not in group:
            extra = {"compression": "gzip", "compression_opts": 4} if shape else {}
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
        for k, v in (self.regions.get(region) or {}).items():
            if isinstance(v, (int, float, str)) and not isinstance(v, bool) and v != "":
                mbs.create_dataset(str(k), data=v)
        energy = record.get("hv") if record.get("hv") is not None else self.photon_energy
        if energy is not None:
            antares.create_group("i12-m-c04-op-mono1").create_dataset("energy", data=float(energy))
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
        self._grow(sd, "actuator_1_1", float(record.get("x") or 0.0),
                   attrs={"long_name": self.actuator_name(axis)})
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
                    sd["actuator_%d_1" % k].attrs["long_name"] = self.actuator_name(axis)
                for name, dataset in entry["sensors"].items():
                    sd.create_dataset(dataset, shape=(nx, ny), dtype="f8", fillvalue=float("nan"))
                    sd[dataset].attrs["long_name"] = name
            for name, dataset in entry["sensors"].items():
                sd[dataset][int(record["ix"]), int(record["iy"])] = sensors.get(name, float("nan"))
            return
        axis = entry["axes"][0][0] if entry["axes"] else "point"
        x = record.get("x") if record.get("x") is not None else float(self.count + 1)
        self._grow(sd, "actuator_1_1", float(x), attrs={"long_name": self.actuator_name(axis)})
        for name, dataset in entry["sensors"].items():
            self._grow(sd, dataset, sensors.get(name, float("nan")), attrs={"long_name": name})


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
