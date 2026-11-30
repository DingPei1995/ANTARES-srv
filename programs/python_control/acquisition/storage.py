# -*- coding: utf-8 -*-
"""
Where the data of a scan go. One storage per scan step, chosen by the acquisition mode
(acquisition/modes.py):

ServerStorage   "tango" mode (step 1, as COOX). The SOLEIL RecordingManager
                (storage/management/recordingmanager.1) writes the NeXus file on the server; the
                scans only send it commands. Order of the COOX sequences (.moml):
                    expName, acqName, rootNode -> StartRecording
                    each region: NewFile -> analyser settings -> mbsRegion -> RecordDefaultList -> wait
                    the points
                    RecordPostAcqList -> EndRecording
                With recording.per_point.enabled (COOX photon energy scan as watched on 2026-11-12: one
                NeXus entry Phd_000N per cut) each finished cut is recorded on its own:
                    <per_point.command> -> wait until the RecordingManager is idle -> NewFile
                The RecordingManager reads the analyser itself (I12-M-CX1/EX/MBS is in its
                recordingDevices): nothing of the image passes through this program.
                Off unless recording.enabled (switch on the page Data storage).

LocalStorage    "direct" mode (step 2). Everything is written on this PC, folder local_storage.folder:
                    <folder>/<YYYY-MM-DD>/<scan id>_<YYYYmmdd_HHMMSS>/
                        scan.json       parameters, mode, analyser, start / end, regions, state
                        points.jsonl    one line per point (positions, region, total, axes, file)
                        cut_00001.npy   the full analyser cut of point 1 ([angle][energy], int32)
                format "hdf5" (needs h5py): the same in one file scan.h5 (group /entry/cuts, attribute
                /entry@scan_json and dataset /entry/points_json), flushed after every point.
                Written point by point: a crash loses at most the point being measured.

Both are always paired with the summary result of scan_results/ (JSON + binned cuts, engine.py).
"""
import json
import logging
import os
import time

from . import livedata, modes

log = logging.getLogger("antares.storage")


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _raw_image(image):
    """The cut as the analyser gave it, 2D, counts kept exact (int32 when they fit; livedata.as_image
    would make float32 of it, fine for the viewer but not for the data). None if there is none."""
    np = livedata.np
    if np is None or image is None:
        return None
    try:
        arr = np.asarray(image)
    except (TypeError, ValueError):
        return None
    if arr.size == 0 or arr.dtype.kind not in "iuf":
        return None
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2:
        return None
    if arr.dtype.kind in "iu" and int(arr.min()) >= -2 ** 31 and int(arr.max()) < 2 ** 31:
        return arr.astype(np.int32)
    if arr.dtype.kind == "f":
        return arr.astype(np.float32)
    return arr


class NoStorage(object):
    """Test runs and dry runs of the local storage: nothing is written."""
    kind = "none"
    where = None

    def begin(self, scan, params):
        pass

    def region(self, number, region):
        pass

    def point(self, index, record):
        pass

    def end(self, state, message):
        pass


class ServerStorage(NoStorage):
    """The RecordingManager commands, sent through the scan context (dry run, read-only, log)."""
    kind = "server"

    def __init__(self, ctx):
        self.ctx = ctx
        self.spec = ctx.config.get("recording", {})
        self.per_point = bool((self.spec.get("per_point") or {}).get("enabled"))
        self.where = self.spec.get("device")

    @property
    def enabled(self):
        return bool(self.spec.get("enabled"))

    # ---- one command / one write ----------------------------------------
    def command(self, command):
        if not self.enabled:
            return
        if self.ctx._act("recording: %s   (%s)" % (command, self.spec["device"])):
            self.ctx.gateway.command(self.spec["device"], command)

    def write(self, attribute, value):
        if not self.enabled or value is None:
            return
        if self.ctx._act("recording: %s = %r   (%s)" % (attribute, value, self.spec["device"])):
            self.ctx.gateway.write_attribute(self.spec["device"], attribute, value)

    def wait_idle(self, timeout):
        """Until the RecordingManager is STANDBY again (or `timeout` s). Never raises."""
        if not self.enabled or self.ctx.dry:
            return
        deadline = time.time() + float(timeout)
        time.sleep(0.2)
        while time.time() < deadline:
            self.ctx.checkpoint()
            try:
                if self.ctx.gateway.read_state(self.spec["device"])[0] == "STANDBY":
                    return
            except Exception:
                return
            time.sleep(0.2)
        self.ctx.say("recording: the RecordingManager was not STANDBY after %g s, going on" % timeout)

    # ---- the steps of a scan (called by the scans through the context) ----
    def start(self, scan_id):
        names = (self.spec.get("names") or {}).get(scan_id) or {}
        for attribute in ("expName", "acqName", "rootNode"):
            self.write(attribute, names.get(attribute))
        self.command("StartRecording")

    def new_entry(self):
        """Before the settings of a region (NewFile). With per-point recording the new entry is made
        after each recorded point instead."""
        if not self.per_point or self.ctx.points_by_scanserver:
            self.command("NewFile")

    def start_region(self, region_number):
        self.write("mbsRegion", int(region_number))
        if not self.per_point or self.ctx.points_by_scanserver:
            self.command("RecordDefaultList")
            self.wait_idle(10.0)

    def point(self, index, record):
        if not self.per_point or self.ctx.points_by_scanserver or not record.get("_analyser"):
            return
        spec = self.spec.get("per_point") or {}
        self.command(spec.get("command", "RecordDefaultList"))
        self.wait_idle(float(spec.get("wait_s", 30.0)))
        self.command("NewFile")

    def finish(self):
        self.command("RecordPostAcqList")
        self.command("EndRecording")


class LocalStorage(NoStorage):
    kind = "local"

    def __init__(self, config, mode_text=""):
        spec = config.get("local_storage", {})
        self.config = config
        self.format = str(spec.get("format", "npy")).lower()
        self.root = modes.local_folder(config)
        self.mode_text = mode_text
        self.where = None
        self._h5 = None
        self._meta = {}
        self._count = 0

    def begin(self, scan, params):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.where = os.path.join(self.root, time.strftime("%Y-%m-%d"), "%s_%s" % (scan.id, stamp))
        os.makedirs(self.where, exist_ok=True)
        self._meta = {"scan": scan.id, "title": scan.title, "mode": self.mode_text, "started":
                      time.strftime("%Y-%m-%d %H:%M:%S"), "state": "running",
                      "parameters": {k: _jsonable(v) for k, v in params.items() if not k.startswith("_")},
                      "regions": {}, "points": 0, "format": self.format, "files": "cut_<n>.npy [angle][energy]"}
        if self.format == "hdf5":
            try:
                import h5py
                self._h5 = h5py.File(os.path.join(self.where, "scan.h5"), "w")
                entry = self._h5.create_group("entry")
                entry.attrs["NX_class"] = "NXentry"
                entry.create_group("cuts")
                self._meta["files"] = "scan.h5: /entry/cuts/cut_<n> [angle][energy]"
            except Exception as exc:                    # no h5py: fall back to .npy files
                log.warning("hdf5 not possible (%s): .npy files are written", exc)
                self.format, self._h5 = "npy", None
                self._meta["format"] = "npy (hdf5 not possible: %s)" % exc
        self._write_meta()

    def region(self, number, region):
        self._meta["regions"][str(number)] = {k: _jsonable(v) for k, v in (region or {}).items()}
        self._write_meta()

    def point(self, index, record):
        image = record.get("image")
        self._count += 1
        line = {k: _jsonable(v) for k, v in record.items()
                if k not in ("image", "spectrum", "axis", "_analyser") and not k.startswith("_")}
        line["index"] = index
        line["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        arr = _raw_image(image)
        if arr is not None:
            name = "cut_%05d" % index
            if self._h5 is not None:
                data = self._h5["entry/cuts"].create_dataset(name, data=arr, compression="gzip", compression_opts=4)
                for key in ("energies", "angles"):
                    if record.get(key):
                        data.attrs[key] = list(record[key])
                data.attrs["point_json"] = json.dumps(line)
                self._h5.flush()
                line["file"] = "scan.h5:/entry/cuts/" + name
            else:
                livedata.np.save(os.path.join(self.where, name + ".npy"), arr)
                line["file"] = name + ".npy"
            line["shape"] = list(arr.shape)
        elif record.get("spectrum"):
            line["spectrum"] = record["spectrum"]
            line["axis"] = record.get("axis")
        with open(os.path.join(self.where, "points.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
        self._meta["points"] = self._count
        if self._count % 20 == 1:
            self._write_meta()

    def end(self, state, message):
        self._meta.update(state=state, message=message, finished=time.strftime("%Y-%m-%d %H:%M:%S"),
                          points=self._count)
        self._write_meta()
        if self._h5 is not None:
            try:
                points = open(os.path.join(self.where, "points.jsonl"), "r", encoding="utf-8").read() \
                    if os.path.isfile(os.path.join(self.where, "points.jsonl")) else ""
                self._h5["entry"].attrs["scan_json"] = json.dumps(self._meta)
                self._h5["entry"].create_dataset("points_json", data=points)
                self._h5.close()
            except Exception as exc:
                log.warning("closing scan.h5: %s", exc)
            self._h5 = None

    def _write_meta(self):
        path = os.path.join(self.where, "scan.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._meta, fh, indent=1)
        os.replace(tmp, path)
        if self._h5 is not None:
            self._h5["entry"].attrs["scan_json"] = json.dumps(self._meta)
