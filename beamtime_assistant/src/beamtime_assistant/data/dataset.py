"""One measurement as the judgments see it, whatever file it came from.

Kinds:
    "spem"   real-space image: `image[ix, iy]` total counts, x = slow axis, y = fast axis (S-T / S-Z or PI X / PI Y)
    "focus"  focus scan: `image[ix, iy]`, x = the optic along the beam (CAP S / ZP S), y = a sample axis
    "map"    Fermi-surface map: `cube[i_deflx, i_angle, i_energy]`, x = DeflX (deg), angles along the slit (deg),
             kinetic energies (eV)
    "cut"    one cut: `cube[0, i_angle, i_energy]`

`motors` are the stage and beam during the scan, as far as the file tells: st, sn, sz, srn, srz, pix, piy (the
scanned axes as before the scan), "optic" (the optic position, CAP S or ZP S), "hv" (eV).

Readers: the result files of the assistant's own scans (the Python Control format: <stamp>_<scan>.json with the
points, <stamp>_<scan>.npz with the binned cuts), and ANTARES NeXus files through ARPES viewer's reader (copied).
"""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import os
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Dataset:
    path: 'str'
    kind: 'str'
    title: 'str' = ""
    x_axis: 'str' = ""
    x: 'np.ndarray | None' = None
    y_axis: 'str' = ""
    y: 'np.ndarray | None' = None
    image: 'np.ndarray | None' = None
    cube: 'np.ndarray | None' = None
    angles: 'np.ndarray | None' = None
    energies: 'np.ndarray | None' = None
    motors: 'dict' = field(default_factory=dict)
    started: 'str' = ""
    complete: 'bool' = True
    notes: 'list' = field(default_factory=list)
    info: 'dict' = field(default_factory=dict)       # the experiment info of the file (shown, never used to act)

    @property
    def name(self) -> 'str':
        return os.path.basename(self.path)

    def describe(self) -> 'dict':
        out = {"file": self.name, "kind": self.kind, "title": self.title, "started": self.started,
               "complete": self.complete, "motors": {k: round(float(v), 4) for k, v in self.motors.items()
                                                    if isinstance(v, (int, float))}}
        if self.x is not None:
            out["x"] = {"axis": self.x_axis, "from": float(self.x[0]), "to": float(self.x[-1]), "points": len(self.x)}
        if self.y is not None:
            out["y"] = {"axis": self.y_axis, "from": float(self.y[0]), "to": float(self.y[-1]), "points": len(self.y)}
        if self.angles is not None:
            out["angles_deg"] = [round(float(self.angles[0]), 3), round(float(self.angles[-1]), 3), len(self.angles)]
        if self.energies is not None:
            out["energies_eV"] = [round(float(self.energies[0]), 4), round(float(self.energies[-1]), 4),
                                  len(self.energies)]
        if self.notes:
            out["notes"] = list(self.notes)
        return out


def _axis(spec, n):
    if not spec:
        return np.arange(n, dtype=float)
    first, step = float(spec[0]), float(spec[1])
    return first + step * np.arange(n)


# ---------------------------------------------------------------- the assistant's own result files
def read_result(path: 'str') -> 'Dataset':
    """A result of the scan engine (Python Control format) written by the assistant's scans."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    scan = data.get("scan")
    points = data.get("points") or []
    params = data.get("parameters") or {}
    meta = data.get("assistant") or {}
    motors = dict(meta.get("motors") or {})
    title = data.get("title", scan or "")
    complete = data.get("state") == "finished"
    info = {"scan": scan, "title": title, "state": data.get("state"), "started": data.get("started"),
            "finished": data.get("finished"), "backend": data.get("backend"), "optic axis": meta.get("optic_axis")}
    info.update({f"motor {k}": v for k, v in motors.items()})
    for k, v in params.items():
        if not isinstance(v, (list, dict)):
            info[f"parameter {k}"] = v
    for r_i, region in enumerate(params.get("regions") or [], 1):
        for k, v in region.items():
            info[f"region {r_i} {k}"] = v
    if scan in ("spem", "focus"):
        if not points:
            raise ValueError(f"{os.path.basename(path)}: no point recorded")
        nx, ny = int(points[0]["nx"]), int(points[0]["ny"])
        img = np.full((nx, ny), np.nan)
        xs, ys = np.full(nx, np.nan), np.full(ny, np.nan)
        for p in points:
            img[p["ix"], p["iy"]] = p["total"]
            xs[p["ix"]], ys[p["iy"]] = p["x"], p["y"]
        xs = _fill_axis(xs, params.get("x_from"), params.get("x_to"))
        ys = _fill_axis(ys, params.get("y_from"), params.get("y_to"))
        return Dataset(path, scan, title, points[0].get("x_label", ""), xs, points[0].get("y_label", ""), ys,
                       image=img, motors=motors, started=data.get("started", ""),
                       complete=complete and bool(np.all(np.isfinite(img))), info=info)
    if scan == "map_cut":
        cuts = {}
        cuts_file = data.get("cuts_file")
        if cuts_file:
            npz = os.path.join(os.path.dirname(path), cuts_file)
            if os.path.exists(npz):
                with np.load(npz) as z:
                    cuts = {k: z[k] for k in z.files}
        # one region at one position: the first one with cuts
        sel = [p for p in points if p.get("cut") and p["cut"][:-4] in cuts]
        if not sel:
            raise ValueError(f"{os.path.basename(path)}: no analyser cut saved with this map")
        first = sel[0]
        sel = [p for p in sel if p.get("position") == first.get("position") and p.get("region") == first.get("region")]
        sel.sort(key=lambda p: p["x"])
        cube = np.stack([cuts[p["cut"][:-4]] for p in sel]).astype(float)
        angles = _axis(first.get("angles"), cube.shape[1])
        energies = _axis(first.get("energies"), cube.shape[2])
        deflx = np.array([p["x"] for p in sel], float)
        kind = "map" if len(deflx) > 1 else "cut"
        return Dataset(path, kind, title, "DeflX", deflx, cube=cube, angles=angles, energies=energies,
                       motors=motors, started=data.get("started", ""), complete=complete, info=info)
    raise ValueError(f"{os.path.basename(path)}: a '{scan}' result is not used by the judgments")


def _fill_axis(values, first, last):
    v = np.asarray(values, float)
    if np.all(np.isfinite(v)):
        return v
    if first is not None and last is not None and len(v) > 1:
        return np.linspace(float(first), float(last), len(v))
    idx = np.arange(len(v))
    ok = np.isfinite(v)
    if ok.sum() >= 2:
        return np.interp(idx, idx[ok], v[ok])
    return idx.astype(float)


# ---------------------------------------------------------------- ANTARES NeXus files (COOX / DataRecorder)
_STAGE_AXIS = {"st": "S-T", "sz": "S-Z", "sn": "S-N", "pix": "PI X", "piy": "PI Y"}


def read_nexus(path: 'str') -> 'Dataset':
    """An ANTARES NeXus file, through ARPES viewer's reader. NOT YET CHECKED on files of the beamline in this
    program: the axis names come from the recorded trajectory, the motors from the file (QuickAlignment's
    spem_nxs)."""
    from .._vendor.arpes_viewer.loader.beamlines.antares import load_soleil_nxs
    from .._vendor.quickalignment.realsample.spem_nxs import read_positions
    scan = load_soleil_nxs(path)
    try:
        pos = read_positions(path)
    except Exception:                                    # noqa: BLE001  (a file without the stage groups)
        pos = {}
    motors = {k: pos[k] for k in ("st", "sn", "sz", "srn", "srz", "pix", "piy", "hv") if k in pos}
    native = dict(getattr(scan, "fourd_info", {}) or {})      # an ARPES viewer file written by the assistant
    if "assistant.x_axis" in (scan.info or {}) or not motors:
        for k in ("st", "sn", "sz", "srn", "srz", "pix", "piy", "hv", "optic"):
            if k in native:
                try:
                    motors[k] = float(native[k])
                except (TypeError, ValueError):
                    pass
    if "cps" in pos:
        motors["optic"] = pos["cps"]
    elif "zps" in pos:
        motors["optic"] = pos["zps"]
    scanned = [a.get("motor") for a in pos.get("scanned", [])]
    notes = ["read from NeXus with ARPES viewer's reader (not yet checked on beamline files here)"]
    info = {k: v for k, v in pos.items() if k != "scanned"}
    for a in pos.get("scanned", []):
        info[f"scanned {a.get('motor')}"] = f"{a.get('from')} .. {a.get('to')} step {a.get('step')}"
    for k, v in (scan.info or {}).items():
        v = v.item() if hasattr(v, "item") and getattr(v, "size", 2) == 1 else v
        if isinstance(v, (int, float, str, bool)):
            info[k] = v
    try:
        if scan.kind == "spem_4d":
            pre = scan.previews.get("data_11")
            if pre is not None:
                dset, perm = pre
                arr = np.transpose(np.asarray(dset[()], float), perm).sum(axis=2)     # (y, x)
            else:
                arr = np.asarray(scan.value4d[:, :, :, :], float).sum(axis=(2, 3))
            img = arr.T                                                                # (x, y)
            x_axis = _STAGE_AXIS.get(scanned[0], scanned[0] or "x") if scanned else "x"
            y_axis = _STAGE_AXIS.get(scanned[1], scanned[1] or "y") if len(scanned) > 1 else "y"
            if "assistant.x_axis" in scan.info:
                x_axis, y_axis = str(scan.info["assistant.x_axis"]), str(scan.info["assistant.y_axis"])
            for i, m in enumerate(scanned[:2]):                 # the file's value is where the scan ended
                if m in motors:
                    motors.pop(m)
            return Dataset(path, "spem", "SPEM (NeXus)", x_axis, np.asarray(scan.x, float), y_axis,
                           np.asarray(scan.y, float), image=img, motors=motors, started=pos.get("start_time", ""),
                           notes=notes, info=info)
        if scan.kind == "map":
            return Dataset(path, "map", "Map (NeXus)", "DeflX", np.asarray(scan.x, float),
                           cube=np.asarray(scan.value, float), angles=np.asarray(scan.k, float),
                           energies=np.asarray(scan.z, float), motors=motors, started=pos.get("start_time", ""),
                           notes=notes, info=info)
        if scan.kind == "cut" and "scan.sensor" in scan.info:     # a scan of sensors: focus scans are these
            img = np.asarray(scan.value, float)                    # (outer=y-label up, inner across)
            return Dataset(path, "focus", "Focus scan (NeXus)", scan.labels.get("y", "outer"),
                           np.asarray(scan.y, float), scan.labels.get("x", "inner"), np.asarray(scan.x, float),
                           image=img.T if img.shape == (len(scan.x), len(scan.y)) else img,
                           motors=motors, notes=notes, info=info)
        if scan.kind == "cut":
            cube = np.asarray(scan.value, float)[None, :, :]
            return Dataset(path, "cut", "Cut (NeXus)", "DeflX",
                           np.array([float(scan.info.get("DeflectorAngle_deg", 0.0))]), cube=cube,
                           angles=np.asarray(scan.x, float), energies=np.asarray(scan.y, float), motors=motors,
                           notes=notes, info=info)
    finally:
        scan.close()
    raise ValueError(f"{os.path.basename(path)}: a NeXus '{scan.kind}' is not used by the judgments")


def read(path: 'str') -> 'Dataset':
    low = path.lower()
    if low.endswith(".json"):
        return read_result(path)
    if low.endswith((".nxs", ".h5", ".hdf5", ".nx5")):
        return read_nexus(path)
    raise ValueError(f"{os.path.basename(path)}: not a result (.json) or a NeXus file (.nxs)")
