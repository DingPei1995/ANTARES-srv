# -*- coding: utf-8 -*-
"""
The best focus of a Focus scan, found from its image (owner, 2026-12-16: "the eye cannot always tell the best focus
from the colour map"). Used by the Data viewer: at the end of a Focus scan (or on its button "Find the focus") the
cursor goes to the recommended point and "Go to" moves the optic there.

A Focus scan steps the focusing optic along the beam (X, slow: ZP S / CAP S) and, at each step, scans the sample
across the beam (Y, fast: S-Z / PI X / PI Y) over an edge or a small feature. In focus the spot is smallest, so the
profile along Y is the sharpest. For each X:

    profile     the total intensity along Y, as measured
    width       an edge fitted with an error function (a small feature: a Gaussian) around its steepest point:
                the FWHM of the fitted spot, in the units of the Y axis; it changes between the steps (also when the
                spot is smaller than a step) and the brightness does not count. Without scipy: the second moment of
                the smoothed slope.
    usable      its range is more than min_contrast times its noise (from the median of the second differences): a row
                lost in the noise has no width.

The recommendation: a focused beam has width^2 = w0^2 + k (X - X0)^2, so width^2 is fitted by a parabola over the
rows up to 3 times the smallest width (all of them count: one noisy row does not decide) and X0 is the focus,
between the steps (fewer than 4 such rows: a parabola through the smallest width and its two neighbours). Its Y is where that row is steepest (the edge). Warnings: the best X at an end of the range
(the focus may be outside: extend the scan); the width hardly changes along X (the range does not cross the focus,
or the step is too coarse); fewer than 3 usable rows: no recommendation.
"""
import math

try:
    import numpy as np
except ImportError:                                     # the viewer runs without numpy: no recommendation then
    np = None

MIN_CONTRAST = 8.0                                      # a row's range against its noise
WEAK = 0.15                                             # the sharpness changes by less than this along X: a warning


def grid(points, value=None):
    """The points of a 2D scan -> (z[ix][iy], xs, ys, x_label, y_label); value(point) -> the number drawn (default:
    the total intensity)."""
    pts = [p for p in points if p.get("ix") is not None and p.get("iy") is not None]
    if not pts:
        return None
    nx = max(int(p["ix"]) for p in pts) + 1
    ny = max(int(p["iy"]) for p in pts) + 1
    z = np.full((nx, ny), np.nan)
    xs, ys = np.full(nx, np.nan), np.full(ny, np.nan)
    for p in pts:
        ix, iy = int(p["ix"]), int(p["iy"])
        v = value(p) if value is not None else p.get("total")
        z[ix, iy] = float(v) if isinstance(v, (int, float)) else np.nan
        xs[ix] = float(p.get("x") if p.get("x") is not None else ix)
        ys[iy] = float(p.get("y") if p.get("y") is not None else iy)
    return z, xs, ys, pts[-1].get("x_label", "X"), pts[-1].get("y_label", "Y")


def _smooth(p, n=2):
    """A light smoothing (1-2-1, n times): only to find where the edge is, never for the width."""
    for _ in range(n):
        if len(p) >= 5:
            p = np.concatenate([p[:1], (p[:-2] + 2 * p[1:-1] + p[2:]) / 4.0, p[-1:]])
    return p


def _fit(y, p, edge, centre, sigma, low, high):
    """Least-squares fit of an error-function edge (or a Gaussian peak / dip) to y, p: its sigma, centre, or None."""
    try:
        from scipy.optimize import curve_fit
        from scipy.special import erf
    except ImportError:                                 # without scipy: the moment of the slope (below)
        return None
    if edge:
        def model(v, a, b, c, s):
            return a + b * 0.5 * (1.0 + erf((v - c) / (math.sqrt(2.0) * abs(s) + 1e-30)))
        start = (low, high - low, centre, sigma)
    else:
        peak = float(p[int(np.argmax(np.abs(p - (low + high) / 2.0)))])

        def model(v, a, b, c, s):
            return a + b * np.exp(-0.5 * ((v - c) / (abs(s) + 1e-30)) ** 2)
        start = ((low + high) / 2.0, peak - (low + high) / 2.0, centre, sigma)
    try:
        values, _cov = curve_fit(model, y, p, p0=start, maxfev=4000)
    except Exception:                                   # noqa: BLE001 (no convergence: not usable)
        return None
    s, c = abs(float(values[3])), float(values[2])
    if not (y.min() <= c <= y.max()) or s <= 0 or s > (y.max() - y.min()):
        return None
    return s, c


def row_width(ys, profile):
    """(width, y of the edge / feature, range, noise) of one profile along Y; width None when it is not usable.
    An edge (the two ends differ by more than half the range) is fitted with an error function, a feature (peak or
    dip: the ends alike) with a Gaussian, in a window around the steepest point of the smoothed profile; the width
    is the FWHM (2.355 sigma) of the fitted spot: it changes between the steps, also when the spot is smaller than a
    step, and the brightness does not count. Without scipy: the second moment of the smoothed slope."""
    ok = ~np.isnan(profile) & ~np.isnan(ys)
    y, p = ys[ok], profile[ok]
    if len(p) < 5:
        return None, None, 0.0, 0.0
    order = np.argsort(y)
    y, p = y[order], p[order]
    noise = float(np.median(np.abs(np.diff(p, 2)))) / (0.6745 * math.sqrt(6.0))
    span = float(p.max() - p.min())
    if span <= MIN_CONTRAST * max(noise, 1e-12 * max(1.0, abs(float(p.max())))):
        return None, None, span, noise
    ends = max(2, len(p) // 10)
    low, high = float(np.median(p[:ends])), float(np.median(p[-ends:]))
    edge = abs(high - low) > 0.5 * span
    smooth = _smooth(p)
    step = float(np.median(np.diff(y)))
    if edge:
        slope = np.abs(np.diff(smooth) / np.diff(y))
        k = int(np.argmax(slope))
        centre = float((y[k] + y[k + 1]) / 2.0)
        sigma = max(abs(high - low) / max(float(slope[k]), 1e-30) / 2.5, step / 2.0)
    else:
        k = int(np.argmax(np.abs(smooth - (low + high) / 2.0)))
        centre = float(y[k])
        sigma = max(step, float(np.sum(np.abs(smooth - (low + high) / 2.0)) * step /
                                (abs(float(smooth[k]) - (low + high) / 2.0) * 2.5 + 1e-30)))
    half = max(6.0 * sigma, 8 * step)                   # the window of the fit around the edge / feature
    window = (y >= centre - half) & (y <= centre + half)
    fitted = _fit(y[window], p[window], edge, centre, sigma, low, high) if window.sum() >= 6 else None
    if fitted is not None:
        return 2.3548 * fitted[0], fitted[1], span, noise
    weight = np.abs(np.diff(smooth) / np.diff(y)) if edge else np.abs(smooth - (low + high) / 2.0)
    where = (y[:-1] + y[1:]) / 2.0 if edge else y
    inside = (where >= centre - half) & (where <= centre + half)
    w, x = weight[inside], where[inside]
    if w.sum() <= 0:
        return None, centre, span, noise
    mean = float((w * x).sum() / w.sum())
    var = float((w * (x - mean) ** 2).sum() / w.sum())
    return 2.3548 * math.sqrt(max(var - step * step / 12.0, (step / 10.0) ** 2)), mean, span, noise


PRECISION = 0.01                                        # ZP S / CAP S: the recommendation to 0.01 (owner)


def _round(value, precision):
    return round(round(float(value) / precision) * precision, 10)


def find_focus(points, value=None, precision=PRECISION):
    """The recommended focus of a Focus scan, rounded to `precision` (the optic's 0.01). Returns a dict:
    ok, why (when not ok), x (the fitted optic position), x_label, ix (the nearest measured step), y (the edge at that
    step), y_label, iy (the nearest measured point there), width (at the best step, Y units), widths [(x, width or
    None)], warnings [text]."""
    out = {"ok": False, "why": "", "warnings": [], "widths": []}
    if np is None:
        out["why"] = "numpy is not installed"
        return out
    made = grid(points, value)
    if made is None:
        out["why"] = "no 2D points"
        return out
    z, xs, ys, x_label, y_label = made
    out.update(x_label=x_label, y_label=y_label)
    rows = []
    for ix in range(z.shape[0]):
        width, edge, span, noise = row_width(ys, z[ix])
        rows.append((width, edge))
        out["widths"].append((float(xs[ix]), width))
    usable = [i for i, (w, _e) in enumerate(rows) if w is not None and not np.isnan(xs[i])]
    if len(usable) < 3:
        out["why"] = ("fewer than 3 optic positions show an edge or a feature above the noise (%d): no recommendation. "
                      "Scan across an edge (or a small feature) with enough counts" % len(usable))
        return out
    best = min(usable, key=lambda i: rows[i][0])
    sharp = {i: 1.0 / rows[i][0] for i in usable}
    x = float(xs[best])
    # a focused beam: width^2 = w0^2 + k (x - x0)^2. Least squares over the rows up to 3 times the smallest width
    # (the caustic near the focus), weighted alike; else a parabola through the best row and its two neighbours
    near = [i for i in usable if rows[i][0] <= 3.0 * rows[best][0]]
    fitted = None
    if len(near) >= 4:
        coef = np.polyfit(np.array([xs[i] for i in near]), np.array([rows[i][0] ** 2 for i in near]), 2)
        if coef[0] > 0:
            x0 = -coef[1] / (2.0 * coef[0])
            if min(xs[i] for i in near) <= x0 <= max(xs[i] for i in near):
                fitted = float(x0)
    if fitted is not None:
        x = fitted
    elif best - 1 in sharp and best + 1 in sharp:
        a, b, c = sharp[best - 1], sharp[best], sharp[best + 1]
        den = a - 2 * b + c
        if den < 0:
            step = (xs[best + 1] - xs[best - 1]) / 2.0
            x = float(xs[best] + step * max(-0.5, min(0.5, 0.5 * (a - c) / den)))
    best = int(np.nanargmin(np.abs(xs - x)))            # the measured step nearest to the focus found
    if best not in usable:
        best = min(usable, key=lambda i: abs(xs[i] - x))
    if best in (min(usable), max(usable)):
        out["warnings"].append("the sharpest step is at the END of the %s range: the focus may be beyond it; "
                               "extend the range on that side" % x_label)
    values = sorted(sharp.values())
    if (values[-1] - values[len(values) // 2]) / values[-1] < WEAK:
        out["warnings"].append("the sharpness hardly changes along %s: the range may not cross the focus, or the "
                               "step is too coarse" % x_label)
    edge = rows[best][1]
    iy = int(np.nanargmin(np.abs(ys - edge))) if edge is not None else int(z.shape[1] // 2)
    x = _round(x, precision)
    out.update(ok=True, x=x, ix=best, y=edge, iy=iy, width=rows[best][0],
               widest=max(rows[i][0] for i in usable), precision=precision, refine=None)
    measured = sorted(float(v) for v in xs if not np.isnan(v))
    step = float(np.median(np.diff(measured))) if len(measured) > 1 else 0.0
    end = any("END" in w for w in out["warnings"])
    if step > precision * 1.001 and not end:            # coarser than the optic's 0.01: a finer scan around it
        new = max(precision, _round(step / 5.0, precision))
        out["refine"] = {"x_from": _round(x - 2 * step, precision), "x_to": _round(x + 2 * step, precision),
                         "x_step": new}
    return out


def describe(result):
    """One line for the viewer."""
    if not result.get("ok"):
        return "Focus: no recommendation (%s)." % result.get("why", "")
    decimals = max(0, int(round(-math.log10(result.get("precision") or PRECISION))))
    text = ("Recommended focus: %s = %.*f (edge width %.3g there, %.3g at the widest; %s). The cursor is on it: "
            "press 'Go to'." % (result["x_label"], decimals, result["x"], result["width"], result["widest"],
                                result["y_label"]))
    if result.get("refine"):
        r = result["refine"]
        text += ("  The steps were coarser than %g: 'Refine around the focus' sets the Focus scan to %.*f .. %.*f, "
                 "step %.*f." % (result.get("precision") or PRECISION, decimals, r["x_from"], decimals, r["x_to"],
                                 decimals, r["x_step"]))
    if result["warnings"]:
        text += "  WARNING: " + "; ".join(result["warnings"]) + "."
    return text
