"""Judgment 1a': is the beam focused on the sample? From a focus scan (the optic along the beam, slow, x the
sample across the beam, fast): at every optic position, how sharp the edges of the line profile are.

Sharpness of a profile: its largest slope divided by its range (1 / length): the larger, the smaller the spot.
The best optic position is the parabola peak of the sharpness against the optic. The edge width (10-90 %) at the
best position, estimated as 0.8 x range / slope, says how small the spot is there.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import numpy as np

from ..data.dataset import Dataset
from .imaging import parabola_peak, smooth1d


def sharpness(profile: 'np.ndarray', step: 'float') -> 'tuple[float, float]':
    """(sharpness 1/unit, 10-90 edge width in units) of a line profile."""
    p = smooth1d(np.asarray(profile, float), 1.0)
    lo, hi = np.nanpercentile(p, [5, 95])
    span = hi - lo
    if span <= 0 or len(p) < 3:
        return 0.0, float("nan")
    slope = np.nanmax(np.abs(np.gradient(p, step)))
    if slope <= 0:
        return 0.0, float("nan")
    return float(slope / span), float(0.8 * span / slope)


def peak_position(x: 'np.ndarray', y: 'np.ndarray') -> 'float':
    """Where the sharpness peaks: a parabola fitted to every point above half of its height (at least three
    points); the sharpness changes slowly near the focus (depth of focus), so the whole top of the curve is used."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    lo, hi = np.nanmin(y), np.nanmax(y)
    sel = np.where(y >= lo + 0.5 * (hi - lo))[0]
    i = int(np.nanargmax(y))
    if len(sel) < 3:
        sel = np.arange(max(0, i - 1), min(len(x), i + 2))
    if len(sel) >= 3:
        a, b, _ = np.polyfit(x[sel], y[sel], 2)
        if a < 0:
            xp = -b / (2 * a)
            if x[sel].min() <= xp <= x[sel].max():
                return float(xp)
    return parabola_peak(x, y)


def judge_focus(d: 'Dataset', criteria: 'dict', current_optic: 'float | None' = None,
                predicted_optic: 'float | None' = None) -> 'dict':
    if d.kind != "focus" or d.image is None:
        raise ValueError(f"{d.name} is a {d.kind}: the focus is judged on a focus scan")
    optic = np.asarray(d.x, float)
    y = np.asarray(d.y, float)
    step = float(abs(y[1] - y[0])) if len(y) > 1 else 1.0
    rows = [sharpness(d.image[i], step) for i in range(len(optic))]
    sharp = np.array([r[0] for r in rows])
    widths = np.array([r[1] for r in rows])
    best = peak_position(optic, smooth1d(sharp, 0.5))
    i_best = int(np.nanargmax(sharp))
    width = float(widths[i_best])
    unit = "um" if "PI" in d.y_axis.upper() else "mm"
    width_um = width if unit == "um" else width * 1000.0
    contrast = float(np.nanmax(sharp) / max(np.nanmin(sharp), 1e-12))
    interior = 0 < i_best < len(optic) - 1
    current = current_optic if current_optic is not None else d.motors.get("optic")
    tol_mm = criteria["focus_um"] / 1000.0
    raw = np.asarray(d.image, float)
    rel = float((np.nanpercentile(raw, 95) - np.nanpercentile(raw, 5)) / max(np.nanmedian(raw), 1e-12))
    if rel < 0.08:
        verdict, why = "no_edge", ("The line crosses no edge (contrast {:.0%}): the focus cannot be judged here; "
                                   "scan across another edge.".format(rel))
    elif not interior:
        verdict, why = "extend", "The sharpest profile is at an end of the optic range: scan further that way."
    elif contrast < 1.2:
        verdict, why = "unclear", "The sharpness hardly changes with the optic: no edge in the line, or out of range."
    elif current is not None and abs(best - float(current)) <= tol_mm:
        verdict, why = "in_focus", f"The optic is within {tol_mm * 1000:.0f} µm of the best focus."
    else:
        verdict = "refocus"
        why = f"Best focus at optic {best:.4f}" + ("" if current is None else f" (now {float(current):.4f})") + "."
    out = {"judgment": "focus", "file": d.name, "verdict": verdict, "why": why, "optic_axis": d.x_axis,
           "best_optic": round(best, 4), "edge_width_um": None if not np.isfinite(width_um) else round(width_um, 2),
           "sharpness_contrast": round(contrast, 2), "current_optic": None if current is None else round(float(current), 4),
           "_figure": {"image": d.image, "optic": optic, "y": y, "y_axis": d.y_axis, "sharp": sharp, "best": best}}
    if predicted_optic is not None:
        out["model_optic"] = round(float(predicted_optic), 4)
        out["model_error_mm"] = round(best - float(predicted_optic), 4)
    return out
