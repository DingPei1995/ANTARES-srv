# -*- coding: utf-8 -*-
"""
One NeXus file (.nxs, HDF5) per scan, written by this program point by point (config/acquisition.json
"nexus_file"). Independent of the acquisition mode and of the RecordingManager: every real scan step that saves a
result writes one; dry runs and analyser test runs do not.

Where: $ANTARES_NEXUS_DIR (on the beamline servers site/sitecustomize.py sets it to test_data/ of the repository),
else nexus_file.folder (relative to Python Control's folder), else scan_results/nexus/.
Name:  <YYYYmmdd_HHMMSS>_<scan id>.nxs

The file is OPENED, ONE POINT APPENDED AND CLOSED again at every point: between two points it is a complete,
closed HDF5 file. A scan stopped, failed or cut by a crash keeps every point measured before (entry/state stays
"running" when the program could not close it, "stopped" / "failed" otherwise).

Layout (NeXus base classes in the NX_class attributes):
    /entry                      NXentry   attributes default = "data"
        title, scan, program, start_time, end_time, state, message, setup, acquisition_mode, backend,
        parameters              the settings of the scan window (JSON text)
        points_done             the number of points written
        instrument              NXinstrument
            analyser            NXcollection: region_<n> = the region settings (JSON text)
        points                  NXcollection: one row per point
            index               point number (1, 2, ...)
            time                when the point ended (text)
            <name>              every number of the point record: x, y, ix, iy, total, region, photon_energy,
                                S-T..., positions_<axis> (NaN where a point has none)
            record_json         the whole record of the point without its arrays (JSON text)
        data                    NXdata (the cut of every point, when the scan keeps the cuts)
            data                [point][angle][energy], int32 or float32
            point               the point number of each cut
            angle, energy       the axes of the first cut (when the analyser gives them)
        data_2, data_3 ...      cuts of another shape (another region), same layout
        edc                     NXdata: data [point][energy], point, energy (scans keeping the EDC)
"""
import json
import logging
import os
import time

from . import livedata

log = logging.getLogger("antares.nexus")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ("image", "spectrum", "axis", "energies", "angles", "series", "cut")


def folder_of(config):
    spec = config.get("nexus_file") or {}
    folder = os.environ.get("ANTARES_NEXUS_DIR") or spec.get("folder")
    if not folder:
        from . import engine                            # scan_results/ (moved by the tests)
        return os.path.join(engine.RESULTS, "nexus")
    return folder if os.path.isabs(folder) else os.path.join(ROOT, folder)


def enabled(config):
    return bool((config.get("nexus_file") or {}).get("enabled", True))


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _numbers(record):
    """{column name: float} of the numbers of a point record (one level of dicts flattened: positions_S-T)."""
    out = {}
    for key, value in record.items():
        if key in SKIP or key.startswith("_"):
            continue
        if isinstance(value, bool):
            out[key] = float(value)
        elif isinstance(value, (int, float)):
            out[key] = float(value)
        elif isinstance(value, dict):
            for sub, item in value.items():
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    out["%s_%s" % (key, sub)] = float(item)
    return {k.replace("/", "_"): v for k, v in out.items()}


class NexusFile(object):
    def __init__(self, config):
        import h5py                                     # noqa: F401 (fails early when h5py is missing)
        self.config = config
        self.folder = folder_of(config)
        self.path = None
        self.count = 0

    # ---- helpers -------------------------------------------------------------------------------------
    def _open(self):
        import h5py
        return h5py.File(self.path, "a")

    @staticmethod
    def _text(group, name, value):
        if name in group:
            del group[name]
        group.create_dataset(name, data=str(value))

    @staticmethod
    def _append(group, name, value, shape=(), dtype="f8"):
        """Append one row to a resizable dataset (created with `count` rows of NaN before, for a column that
        appears later)."""
        if name not in group:
            extra = {"compression": "gzip", "compression_opts": 4} if shape else {}
            if dtype == "f8":
                extra["fillvalue"] = float("nan")
            group.create_dataset(name, shape=(0,) + tuple(shape), maxshape=(None,) + tuple(shape), dtype=dtype,
                                 chunks=(1,) + tuple(shape) if shape else True, **extra)
        data = group[name]
        n = data.shape[0]
        data.resize((n + 1,) + data.shape[1:])
        data[n] = value
        return n

    # ---- the steps of a scan -----------------------------------------------------------------------------
    def begin(self, scan, params, info):
        import h5py
        os.makedirs(self.folder, exist_ok=True)
        stem = "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), info.get("scan_id") or scan.id)
        self.path = os.path.join(self.folder, stem + ".nxs")
        k = 2
        while os.path.exists(self.path):                # two steps in the same second
            self.path = os.path.join(self.folder, "%s_%d.nxs" % (stem, k))
            k += 1
        with h5py.File(self.path, "w") as fh:
            fh.attrs["NX_class"] = "NXroot"
            fh.attrs["default"] = "entry"
            fh.attrs["creator"] = "ANTARES Python Control (acquisition/nexus_file.py)"
            fh.attrs["file_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            entry = fh.create_group("entry")
            entry.attrs["NX_class"] = "NXentry"
            entry.attrs["default"] = "data"
            for name, value in (("title", scan.title), ("scan", scan.id), ("program", "ANTARES Python Control"),
                                ("start_time", time.strftime("%Y-%m-%dT%H:%M:%S")), ("end_time", ""),
                                ("state", "running"), ("message", ""), ("setup", info.get("setup", "")),
                                ("acquisition_mode", info.get("mode", "")), ("backend", info.get("backend", "")),
                                ("parameters", json.dumps({k: _jsonable(v) for k, v in params.items()
                                                           if not k.startswith("_")}, indent=1))):
                self._text(entry, name, value)
            entry.create_dataset("points_done", data=0)
            instrument = entry.create_group("instrument")
            instrument.attrs["NX_class"] = "NXinstrument"
            instrument.create_group("analyser").attrs["NX_class"] = "NXcollection"
            entry.create_group("points").attrs["NX_class"] = "NXcollection"
        return self.path

    def region(self, number, region):
        with self._open() as fh:
            self._text(fh["entry/instrument/analyser"], "region_%s" % number,
                       json.dumps({k: _jsonable(v) for k, v in (region or {}).items()}))

    def point(self, index, record):
        import h5py
        from .storage import _raw_image
        np = livedata.np
        with self._open() as fh:
            entry = fh["entry"]
            points = entry["points"]
            n = points["index"].shape[0] if "index" in points else 0
            numbers = _numbers(record)
            for name in set(numbers) | {k for k in points if k not in ("index", "time", "record_json")}:
                if name in points and points[name].dtype.kind != "f":
                    continue
                if name not in points:                  # a column that appears now: NaN for the earlier points
                    points.create_dataset(name, shape=(n,), maxshape=(None,), dtype="f8", fillvalue=float("nan"),
                                          chunks=True)
                self._append(points, name, numbers.get(name, float("nan")))
            self._append(points, "index", int(index), dtype="i8")
            self._append(points, "time", time.strftime("%Y-%m-%dT%H:%M:%S"), dtype=h5py.string_dtype())
            self._append(points, "record_json", json.dumps({k: _jsonable(v) for k, v in record.items()
                                                            if k not in SKIP and not k.startswith("_")}),
                         dtype=h5py.string_dtype())
            arr = _raw_image(record.get("image"))
            if arr is not None and np is not None:
                group = self._data_group(entry, "data", arr.shape, arr.dtype)
                self._append(group, "data", arr, shape=arr.shape, dtype=arr.dtype)
                self._append(group, "point", int(index), dtype="i8")
                for key, axis in (("angles", "angle"), ("energies", "energy")):
                    if record.get(key) is not None and axis not in group:
                        group.create_dataset(axis, data=np.asarray(record[key], dtype=float))
            spectrum = record.get("spectrum")
            if spectrum and np is not None and arr is None:
                spec = np.asarray(spectrum, dtype=float).ravel()
                group = self._data_group(entry, "edc", spec.shape, spec.dtype)
                self._append(group, "data", spec, shape=spec.shape)
                self._append(group, "point", int(index), dtype="i8")
                if record.get("axis") is not None and "energy" not in group:
                    group.create_dataset("energy", data=np.asarray(record["axis"], dtype=float))
            self.count += 1
            entry["points_done"][()] = self.count
            self._text(entry, "end_time", time.strftime("%Y-%m-%dT%H:%M:%S"))

    def _data_group(self, entry, base, shape, dtype):
        """The NXdata group of cuts (or EDCs) of this shape: base, base_2, ..."""
        k = 1
        while True:
            name = base if k == 1 else "%s_%d" % (base, k)
            if name not in entry:
                group = entry.create_group(name)
                group.attrs["NX_class"] = "NXdata"
                group.attrs["signal"] = "data"
                group.attrs["axes"] = ["point", "angle", "energy"] if len(shape) == 2 else ["point", "energy"]
                return group
            group = entry[name]
            if "data" in group and tuple(group["data"].shape[1:]) == tuple(shape) and group["data"].dtype == dtype:
                return group
            k += 1

    def end(self, state, message):
        with self._open() as fh:
            entry = fh["entry"]
            self._text(entry, "state", state)
            self._text(entry, "message", message or "")
            self._text(entry, "end_time", time.strftime("%Y-%m-%dT%H:%M:%S"))
            entry["points_done"][()] = self.count
        return self.path


def summary(path):
    """A few lines about one .nxs file (server tests): state, points, the shapes of its data. Never raises."""
    try:
        import h5py
        with h5py.File(path, "r") as fh:
            entry = fh["entry"]

            def text(name):
                value = entry[name][()] if name in entry else b""
                return value.decode() if isinstance(value, bytes) else str(value)
            lines = ["%s: %s, state %s, %d point(s), %s .. %s, setup %s" % (
                os.path.basename(path), text("scan"), text("state"), int(entry["points_done"][()]),
                text("start_time"), text("end_time"), text("setup"))]
            if text("message"):
                lines.append("   message: %s" % text("message"))
            columns = [k for k in entry["points"] if k not in ("record_json", "time")]
            lines.append("   points: %s" % ", ".join("%s%s" % (k, list(entry["points"][k].shape)) for k in columns))
            for name in entry:
                if entry[name].attrs.get("NX_class") in ("NXdata", b"NXdata") and "data" in entry[name]:
                    data = entry[name]["data"]
                    lines.append("   %s/data: shape %s %s, sum %.6g" % (name, list(data.shape), data.dtype,
                                                                      float(data[()].sum()) if data.size else 0.0))
            return lines
    except Exception as exc:                            # noqa: BLE001 (a report line, never an error)
        return ["%s: NOT READABLE (%s: %s)" % (os.path.basename(path), type(exc).__name__, exc)]
