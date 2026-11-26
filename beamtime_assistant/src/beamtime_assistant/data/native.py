"""Every scan of the assistant also as an ARPES viewer file (its own .nxs format, written with ARPES viewer's
`save_dataset`, copied), so that ARPES viewer opens it with its own windows: a SPEM as a spatial scan (x, y, slit
angle, energy), a map as a deflector map (deflector, slit angle, energy). The stage when it was measured goes to
the file's "motors" (ST, SZ, SN, SRn, SRz, PIX, PIY, the optic, hv), the scanned axes to its "info"."""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import os

import numpy as np

from .._vendor.arpes_viewer.loader.beamlines.antares import antares_spatial_orientation
from .._vendor.arpes_viewer.loader.native import save_dataset

UNITS = {"S-T": "mm", "S-Z": "mm", "S-N": "mm", "PI X": "um", "PI Y": "um", "CAP S": "mm", "ZP S": "mm"}
TANGO = {"S-T": "i12-m-cx1/ex/sample-mt_st/position", "S-Z": "i12-m-cx1/ex/sample-mt_sz/position",
         "PI X": "i12-m-cx1/ex/pi/x", "PI Y": "i12-m-cx1/ex/pi/y"}


def _axis(spec, n):
    if not spec:
        return np.arange(n, dtype=float)
    return float(spec[0]) + float(spec[1]) * np.arange(n)


def write_native(result_path: 'str') -> 'str | None':
    """The ARPES viewer file of a result (<result>.nxs beside it); None when the scan is not drawn there."""
    with open(result_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    scan, points = data.get("scan"), data.get("points") or []
    meta = data.get("assistant") or {}
    cuts = {}
    if data.get("cuts_file"):
        npz = os.path.join(os.path.dirname(result_path), data["cuts_file"])
        if os.path.exists(npz):
            with np.load(npz) as z:
                cuts = {k: z[k] for k in z.files}
    motors = {k: v for k, v in (meta.get("motors") or {}).items() if v is not None}
    info = {"source": "ANTARES Beamtime Assistant", "scan": scan, "started": data.get("started", ""),
            "finished": data.get("finished", ""), "optic axis": meta.get("optic_axis", ""),
            "backend": meta.get("backend", "")}
    for k, v in (data.get("parameters") or {}).items():
        if isinstance(v, (int, float, str)):
            info[f"parameter.{k}"] = v
    name = os.path.splitext(os.path.basename(result_path))[0]
    out = os.path.splitext(result_path)[0] + ".nxs"
    if scan == "spem" and points and cuts:
        nx, ny = int(points[0]["nx"]), int(points[0]["ny"])
        xs, ys = np.zeros(nx), np.zeros(ny)
        first = next(p for p in points if p.get("cut") and p["cut"][:-4] in cuts)
        shape = cuts[first["cut"][:-4]].shape
        cube = np.zeros((ny, nx) + shape, dtype=np.float32)
        for p in points:
            xs[p["ix"]], ys[p["iy"]] = p["x"], p["y"]
            c = cuts.get((p.get("cut") or "")[:-4])
            if c is not None and c.shape == shape:
                cube[p["iy"], p["ix"]] = c
        xa, ya = points[0].get("x_label", "x"), points[0].get("y_label", "y")
        info.update({"assistant.x_axis": xa, "assistant.y_axis": ya,
                     "scan.actuators": f"{TANGO.get(xa, xa)} (x), {TANGO.get(ya, ya)} (y)"})
        info.update(antares_spatial_orientation(TANGO.get(xa, xa), TANGO.get(ya, ya)))
        angles, energies = _axis(first.get("angles"), shape[0]), _axis(first.get("energies"), shape[1])
        save_dataset(out, [{"name": name, "kind": "spem_4d", "axes": (xs, ys, angles, energies),
                            "labels": {"x": f"{xa} ({UNITS.get(xa, '')})", "y": f"{ya} ({UNITS.get(ya, '')})",
                                       "k": "Angle along slit (deg)", "z": "Kinetic energy (eV)"},
                            "value": cube, "info": info, "motors": motors}])
        return out
    if scan == "map_cut" and points and cuts:
        sel = [p for p in points if p.get("cut") and p["cut"][:-4] in cuts]
        first = sel[0]
        sel = sorted([p for p in sel if p.get("position") == first.get("position")
                      and p.get("region") == first.get("region")], key=lambda p: p["x"])
        cube = np.stack([cuts[p["cut"][:-4]] for p in sel]).astype(np.float32)
        defl = np.array([p["x"] for p in sel], float)
        angles, energies = _axis(first.get("angles"), cube.shape[1]), _axis(first.get("energies"), cube.shape[2])
        if len(defl) > 1:
            save_dataset(out, [{"name": name, "kind": "map", "axes": (defl, angles, energies),
                                "labels": {"x": "Angle, deflector (deg)", "k": "Angle along slit (deg)",
                                           "z": "Kinetic energy (eV)"},
                                "value": cube, "info": info, "motors": motors}])
        else:
            info["DeflectorAngle_deg"] = float(defl[0])
            save_dataset(out, [{"name": name, "kind": "cut", "axes": (angles, energies),
                                "labels": {"x": "Angle along slit (deg)", "y": "Kinetic energy (eV)"},
                                "value": cube[0], "info": info, "motors": motors}])
        return out
    return None
