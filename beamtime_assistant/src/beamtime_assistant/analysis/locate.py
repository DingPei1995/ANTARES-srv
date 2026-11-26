"""Judgment 1a: where is the sample? A SPEM image compared with the plate photo (or the drawing of the samples).

Every SPEM pixel is a stage position; the stage model (QuickAlignment) says which plate point the beam hit there,
if the plate model were right. The reference (photo, or drawing) sampled at those plate points is what the SPEM
should look like. The real sample sits shifted by some (dx, dy) on the plate: the shift whose reference best
matches the SPEM is the answer.

Match: normalised cross-correlation, of the intensities (either sign: the photo and the photoemission can have
opposite contrast) and of the edges (gradient magnitudes); the score is their mean. Confidence: the score, and how
much the best shift stands out from the next best one away from it (peak ratio). A reference without structure
in the searched area (a SPEM entirely inside one flat sample) cannot be matched: said so.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import numpy as np

from ..data.dataset import Dataset
from ..stage.service import motor_name
from .imaging import gradient_magnitude, ncc, normalise, peak_ratio, smooth

ROUGH_SEARCH_MM = 1.0
FINE_SEARCH_MM = 0.12


def _plate_pitch(uv: 'np.ndarray') -> 'float':
    du = np.nanmedian(np.hypot(*np.diff(uv, axis=0).reshape(-1, 2).T)) if uv.shape[0] > 1 else np.nan
    dv = np.nanmedian(np.hypot(*np.diff(uv, axis=1).reshape(-1, 2).T)) if uv.shape[1] > 1 else np.nan
    return float(np.nanmin([du, dv]))


def _refine(offsets: 'np.ndarray', grid: 'np.ndarray', best: 'tuple') -> 'tuple[float, float]':
    """Sub-step position of the best shift: a parabola through the best cell and its neighbours, per direction."""
    out = []
    for axis in (0, 1):
        i = best[axis]
        if 0 < i < len(offsets) - 1:
            idx = [list(best), list(best), list(best)]
            idx[0][axis], idx[2][axis] = i - 1, i + 1
            a, b, c = (float(grid[tuple(k)]) for k in idx)
            den = a - 2 * b + c
            frac = 0.5 * (a - c) / den if den < 0 else 0.0
            out.append(float(offsets[i] + np.clip(frac, -0.5, 0.5) * (offsets[1] - offsets[0])))
        else:
            out.append(float(offsets[i]))
    return out[0], out[1]


def judge_position(d: 'Dataset', stage, target: 'str', criteria: 'dict', search_mm: 'float | None' = None,
                   source: 'str' = "auto") -> 'dict':
    if d.kind != "spem" or d.image is None:
        raise ValueError(f"{d.name} is a {d.kind}: the position is judged on a SPEM image")
    label, (u0, v0, w) = stage.session._target(target)
    xs, ys = np.asarray(d.x, float), np.asarray(d.y, float)
    base = dict(d.motors)
    for axis in (d.x_axis, d.y_axis):                    # the scanned axes come from the raster, not the file
        base.pop(motor_name(axis) or axis, None)
    uv = stage.pixel_plate(base, d.x_axis, xs, d.y_axis, ys, w)
    pitch = _plate_pitch(uv)
    fine = motor_name(d.x_axis) in ("pix", "piy")
    rng = float(search_mm if search_mm is not None else (FINE_SEARCH_MM if fine else ROUGH_SEARCH_MM))
    step = max(pitch / 2.0, 0.002)
    n = int(min(60, max(4, round(rng / step))))
    offsets = np.linspace(-rng, rng, 2 * n + 1)
    measured = normalise(d.image)
    measured_grad = normalise(gradient_magnitude(smooth(measured, 0.7)))
    S = offsets.size
    shifts = np.stack(np.meshgrid(offsets, offsets, indexing="ij"), axis=-1).reshape(-1, 2)     # (S*S, 2)
    pts = uv[None, :, :, :] - shifts[:, None, None, :]                                           # where the beam
    ref, used = stage.reference_image(pts, w, source, label.split("/")[0])                                            # would see that
    ref = ref.reshape(len(shifts), *measured.shape)
    raw_scores = np.array([ncc(measured, r) for r in ref])
    grads = np.array([ncc(measured_grad, gradient_magnitude(smooth(r, 0.7))) for r in ref])
    score = 0.5 * (np.abs(raw_scores) + np.clip(grads, 0, None))
    grid = score.reshape(S, S)
    best = np.unravel_index(int(np.nanargmax(grid)), grid.shape)
    du, dv = _refine(offsets, grid, best)
    ratio = peak_ratio(grid, best, max(2, S // 10))
    # nothing to compare: the reference (or the SPEM) shows no structure over this area (inside one flat sample)
    r0 = ref[S * S // 2]
    ref_range = float(np.nanpercentile(r0, 99) - np.nanpercentile(r0, 1)) if np.isfinite(r0).any() else 0.0
    raw = np.asarray(d.image, float)
    med = float(np.nanmedian(raw)) if np.isfinite(raw).any() else 0.0
    spem_range = float(np.nanpercentile(raw, 99) - np.nanpercentile(raw, 1)) / med if med > 0 else 0.0
    flat = ref_range < 0.06 or spem_range < 0.08
    on_edge = best[0] in (0, S - 1) or best[1] in (0, S - 1)
    top = float(grid[best])
    ok_score = top >= criteria["min_match_score"] and ratio >= criteria["min_peak_ratio"]
    # where the target really is: its model point shifted by (du, dv); the raster coordinates that put it on the beam
    try:
        found_xy = stage.scan_position_of(base, d.x_axis, xs, d.y_axis, ys, w, (u0 + du, v0 + dv))
    except Exception:                                       # noqa: BLE001
        found_xy = {}
    inside = bool(found_xy) and all(
        min(a[0], a[-1]) - 1e-9 <= found_xy[ax] <= max(a[0], a[-1]) + 1e-9
        for ax, a in ((d.x_axis, xs), (d.y_axis, ys)))
    found_motors = dict(base)
    for ax, val in found_xy.items():
        key = motor_name(ax)
        if key:
            found_motors[key] = val
    tol = criteria["locate_fine_um"] / 1000.0 if fine else criteria["locate_rough_mm"]
    shift = float(np.hypot(du, dv))
    if flat:
        verdict, why = "no_structure", ("No structure over this area (photo or SPEM uniform, e.g. inside one flat "
                                        "sample): nothing to compare with.")
    elif not ok_score:
        verdict = "not_found"
        why = (f"Best match {top:.2f} (needs {criteria['min_match_score']:g}), peak ratio {ratio:.2f} "
               f"(needs {criteria['min_peak_ratio']:g}): no reliable match.")
    elif on_edge:
        verdict, why = "not_found", "The best match is at the edge of the searched range: search wider or scan larger."
    elif shift <= tol:
        verdict, why = "in_place", f"The sample is where the model puts it (off by {shift * 1000:.0f} µm ≤ {tol * 1000:.0f})."
    else:
        verdict = "found_offset"
        why = (f"The sample is {shift * 1000:.0f} µm from where the model puts it (dx {du * 1000:+.0f} µm, "
               f"dy {dv * 1000:+.0f} µm on the plate).")
    return {"judgment": "position", "file": d.name, "target": label, "scan": "fine" if fine else "rough",
            "reference": used, "verdict": verdict, "why": why,
            "shift_mm": {"dx": round(du, 4), "dy": round(dv, 4)}, "shift_um": round(shift * 1000, 1),
            "match_score": round(top, 3), "peak_ratio": round(float(min(ratio, 99.0)), 2),
            "contrast": "inverted" if raw_scores[int(np.argmax(score))] < 0 else "same",
            "target_seen_at": {k: round(float(v), 4) for k, v in found_xy.items()},
            "target_inside_scan": inside, "found_motors": {k: round(float(v), 4) for k, v in found_motors.items()},
            "_figure": {"measured": measured, "ref_best": ref[int(np.argmax(score))],
                        "ref_model": ref[S * S // 2], "x": xs, "y": ys, "x_axis": d.x_axis, "y_axis": d.y_axis,
                        "found_xy": found_xy, "score": grid, "offsets": offsets}}
