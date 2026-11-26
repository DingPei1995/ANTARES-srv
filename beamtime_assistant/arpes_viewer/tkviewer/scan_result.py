"""
loader/scan_result.py
=====================
The results of ANTARES Python Control's Data acquisition program (python_version/), as datasets
of this viewer.

A scan of that program leaves, in ``python_version/scan_results/``:

* ``<stamp>_<scan>.json`` -- ``{"scan", "title", "view", "started", "parameters", "cuts_file",
  "points": [...]}``; a point carries ``"cut"`` (the name of its analyser cut), ``"angles"`` and
  ``"energies"`` (each ``[first, step, n]``), ``"x"`` / ``"x_label"`` (the scanned value), for a
  raster ``"ix" "iy" "nx" "ny" "x" "y"``, for a curve ``"series"``;
* ``<stamp>_<scan>.npz`` -- the binned cuts, ``[angle][kinetic energy]``, one per point (key = the
  cut name without ``.npy``).

While a scan runs, the same records are in ``scan_results/_live/live.jsonl`` and the cuts are
``scan_results/_live/<name>.npy`` (:mod:`ui.live` follows them; :func:`datasets_from_points`
turns what it has into datasets too).

What becomes what (``view`` of the scan):

``map``     Map (DeflX) or photon-energy scan: one ``map`` per sample position / region,
            (scanned value, angle, kinetic energy). Cuts on different energy windows (an hv scan)
            are resampled onto their common window.
``raster``  SPEM / focus image: ``spem_4d`` (x, y, angle, energy) when the cuts were saved,
            otherwise the total-intensity image as a 2-D ``cut`` (x, y).
``cut``     analyser test run: one ``cut`` (angle, energy) per point.
``curve``   other scans (beamline alignment...): the curves against the scanned value, as a curve
            table (one channel per series).

Python 3.6 / numpy 1.15 (srv12, srv11).
"""
import json
import os

import numpy as np

ANGLE_LABEL = "Angle (deg)"
ENERGY_LABEL = "Kinetic energy (eV)"


def is_scan_result(path):
    """True for a result file of the Data acquisition program (checked on its first bytes)."""
    if not str(path).lower().endswith(".json"):
        return False
    try:
        with open(path, "r", encoding="utf-8") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    return '"points"' in head or ('"scan"' in head and '"view"' in head)


def axis_values(spec, count):
    """[first, step, n] -> ``count`` values (index when there is no spec)."""
    if not spec:
        return np.arange(count, dtype=float)
    return float(spec[0]) + float(spec[1]) * np.arange(count, dtype=float)


def read_result(path):
    """-> (content dict, function name -> cut array or None)."""
    with open(path, "r", encoding="utf-8") as fh:
        content = json.load(fh)
    if "points" not in content:
        raise ValueError("%s is not a scan result of the Data acquisition program" % os.path.basename(path))
    npz = None
    if content.get("cuts_file"):
        try:
            npz = np.load(os.path.join(os.path.dirname(path), content["cuts_file"]), allow_pickle=False)
        except (OSError, ValueError):
            npz = None

    def cut(name):
        if npz is None or not name:
            return None
        try:
            return np.asarray(npz[name[:-4] if name.endswith(".npy") else name], dtype=np.float32)
        except (KeyError, ValueError, OSError):
            return None
    return content, cut


def guess_view(points):
    """View of a result written before the "view" key existed."""
    if any("ix" in p for p in points):
        return "raster"
    if any(p.get("cut") for p in points) and len({p.get("x") for p in points}) > 1:
        return "map"
    if any(p.get("show_spectrum") for p in points):
        return "cut"
    return "curve"


def _info(content, path):
    info = {"source": "ANTARES Python Control, Data acquisition", "scan": content.get("scan"),
            "title": content.get("title"), "started": content.get("started"),
            "finished": content.get("finished"), "state": content.get("state"), "file": path}
    for key, value in (content.get("parameters") or {}).items():
        info["scan.%s" % key] = value if isinstance(value, (int, float, str, bool)) or value is None \
            else json.dumps(value)
    return {k: v for k, v in info.items() if v is not None}


def _as_2d(arr):
    if arr is None:
        return None
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    return arr if arr.ndim == 2 and arr.size else None


def datasets_from_result(path):
    """The datasets of one result file: [(name, MemoryData)]."""
    content, cut = read_result(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    return datasets_from_points(content.get("points") or [], cut, content.get("view"), stem,
                                _info(content, path), path)


def datasets_from_points(points, cut, view=None, stem="scan", info=None, path=""):
    """Datasets from point records and a cut reader (name -> array or None)."""
    from tkviewer.data import MemoryData, curve_dataset
    view = view or guess_view(points)
    info = dict(info or {})
    out = []

    def memory(kind, axes, value, labels, name):
        return MemoryData(kind, axes, value, labels, source_label=name, prefix="scan", source_path=path,
                          source_info=info)

    if view == "map":
        groups = {}
        for p in points:
            if p.get("cut"):
                groups.setdefault((p.get("position"), p.get("region")), []).append(p)
        for (position, region), members in sorted(groups.items(), key=lambda kv: str(kv[0])):
            cube = _map_cube(members, cut)
            if cube is None:
                continue
            xs, angles, energies, values = cube
            label = members[-1].get("x_label") or "Scanned value"
            name = stem + "".join(t % v for t, v in (("_pos%s", position), ("_reg%s", region)) if v is not None)
            out.append((name, memory("map", (xs, angles, energies), values,
                                     {"x": label, "k": ANGLE_LABEL, "z": ENERGY_LABEL}, name)))
    elif view == "raster":
        pts = [p for p in points if "ix" in p]
        if pts:
            out += _raster(pts, cut, stem, memory)
    elif view == "cut":
        for index, p in enumerate(points, 1):
            arr = _as_2d(cut(p.get("cut")))
            if arr is None:
                continue
            name = "%s_point%d" % (stem, index)
            out.append((name, memory("cut", (axis_values(p.get("angles"), arr.shape[0]),
                                             axis_values(p.get("energies"), arr.shape[1])), arr,
                                     {"x": ANGLE_LABEL, "y": ENERGY_LABEL}, name)))
    if view == "curve" or not out:
        series = []
        for p in points:
            for key in (p.get("series") or {"total counts": p.get("total")}):
                if key not in series:
                    series.append(key)
        rows = [(float(p.get("x") or 0.0), [(p.get("series") or {"total counts": p.get("total")}).get(k)
                                           for k in series]) for p in points if "x" in p or "total" in p]
        if rows and series:
            rows.sort(key=lambda r: r[0])
            values = np.array([[np.nan if v is None else float(v) for v in r[1]] for r in rows], dtype=float)
            label = next((p.get("x_label") for p in points if p.get("x_label")), "point")
            out.append((stem + "_curves", curve_dataset(
                "mdc", [r[0] for r in rows], values, series, x_label=label, value_label="counts",
                name=stem + "_curves", step="Data acquisition scan", source_info=info, source_path=path,
                prefix="scan")))
    return out


def _map_cube(members, cut):
    """(scanned values, angles, energies, cube[scanned][angle][energy]) of one group, or None."""
    rows = []
    for p in sorted(members, key=lambda r: float(r.get("x") or 0.0)):
        arr = _as_2d(cut(p.get("cut")))
        if arr is None:
            continue
        rows.append((float(p.get("x") or 0.0), arr, axis_values(p.get("angles"), arr.shape[0]),
                     axis_values(p.get("energies"), arr.shape[1])))
    if not rows:
        return None
    n_angles = rows[0][1].shape[0]
    rows = [r for r in rows if r[1].shape[0] == n_angles]      # another detector window: not in this map
    angles = rows[0][2]
    same = all(r[3].size == rows[0][3].size and np.allclose(r[3], rows[0][3]) for r in rows)
    if same:
        energies = rows[0][3]
        cube = np.stack([r[1] for r in rows]).astype(np.float32)
    else:                                                       # hv scan: the common window, finest step
        low = max(min(r[3][0], r[3][-1]) for r in rows)
        high = min(max(r[3][0], r[3][-1]) for r in rows)
        step = min(abs(r[3][1] - r[3][0]) for r in rows if r[3].size > 1) if rows[0][3].size > 1 else 1.0
        if not high > low:
            return None
        energies = np.arange(low, high + step * 0.5, step)
        cube = np.empty((len(rows), n_angles, energies.size), dtype=np.float32)
        for i, (_x, arr, _a, e) in enumerate(rows):
            order = np.argsort(e)
            for j in range(n_angles):
                cube[i, j] = np.interp(energies, e[order], arr[j][order])
    return np.array([r[0] for r in rows]), angles, energies, cube


def _raster(pts, cut, stem, memory):
    nx, ny = int(pts[-1].get("nx") or 1), int(pts[-1].get("ny") or 1)
    xs, ys = {}, {}
    for p in pts:
        xs[int(p["ix"])] = float(p.get("x") if p.get("x") is not None else p["ix"])
        ys[int(p["iy"])] = float(p.get("y") if p.get("y") is not None else p["iy"])

    def axis(values, n):
        if len(values) > 1:
            a, b = min(values), max(values)
            step = (values[b] - values[a]) / float(b - a) or 1.0
            return values[a] - a * step + step * np.arange(n)
        only = list(values)[0]
        return values[only] + np.arange(n, dtype=float)
    x_axis, y_axis = axis(xs, nx), axis(ys, ny)
    x_label, y_label = pts[-1].get("x_label", "X"), pts[-1].get("y_label", "Y")
    first = next((_as_2d(cut(p.get("cut"))) for p in pts if p.get("cut")), None)
    if first is not None:
        cube = np.full((ny, nx) + first.shape, np.nan, dtype=np.float32)
        angles = energies = None
        for p in pts:
            arr = _as_2d(cut(p.get("cut")))
            ix, iy = int(p["ix"]), int(p["iy"])
            if arr is not None and arr.shape == first.shape and 0 <= ix < nx and 0 <= iy < ny:
                cube[iy, ix] = arr
                if angles is None:
                    angles = axis_values(p.get("angles"), arr.shape[0])
                    energies = axis_values(p.get("energies"), arr.shape[1])
        name = stem + "_image"
        return [(name, memory("spem_4d", (x_axis, y_axis, angles, energies), cube,
                              {"x": x_label, "y": y_label, "k": ANGLE_LABEL, "z": ENERGY_LABEL}, name))]
    image = np.full((nx, ny), np.nan, dtype=np.float32)
    for p in pts:
        ix, iy = int(p["ix"]), int(p["iy"])
        if 0 <= ix < nx and 0 <= iy < ny:
            image[ix, iy] = float(p.get("total") or 0.0)
    name = stem + "_total"
    return [(name, memory("cut", (x_axis, y_axis), image, {"x": x_label, "y": y_label}, name))]
