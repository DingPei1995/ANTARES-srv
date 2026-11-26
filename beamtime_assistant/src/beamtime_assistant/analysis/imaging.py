"""Small image tools on numpy only (no scipy on the beamline PC): interpolation, smoothing, correlation."""
pass  # (from __future__ import annotations: Python 3.7+)

import numpy as np


def bilinear(img: 'np.ndarray', rows, cols, fill: 'float' = np.nan) -> 'np.ndarray':
    """Values of a 2-D array at fractional (row, col) positions; `fill` outside."""
    img = np.asarray(img, float)
    r = np.asarray(rows, float)
    c = np.asarray(cols, float)
    out = np.full(r.shape, fill, float)
    ok = (r >= 0) & (c >= 0) & (r <= img.shape[0] - 1) & (c <= img.shape[1] - 1) & np.isfinite(r) & np.isfinite(c)
    if not np.any(ok):
        return out
    rr, cc = r[ok], c[ok]
    r0 = np.minimum(np.floor(rr).astype(int), img.shape[0] - 2) if img.shape[0] > 1 else np.zeros_like(rr, int)
    c0 = np.minimum(np.floor(cc).astype(int), img.shape[1] - 2) if img.shape[1] > 1 else np.zeros_like(cc, int)
    fr, fc = rr - r0, cc - c0
    r1 = np.minimum(r0 + 1, img.shape[0] - 1)
    c1 = np.minimum(c0 + 1, img.shape[1] - 1)
    out[ok] = (img[r0, c0] * (1 - fr) * (1 - fc) + img[r1, c0] * fr * (1 - fc)
               + img[r0, c1] * (1 - fr) * fc + img[r1, c1] * fr * fc)
    return out


def sample_grid(img: 'np.ndarray', x0: 'float', dx: 'float', y0: 'float', dy: 'float', xs, ys, fill=np.nan) -> 'np.ndarray':
    """Values of img (rows along x, cols along y, first at (x0, y0), steps dx, dy) at points (xs, ys)."""
    return bilinear(img, (np.asarray(xs) - x0) / dx, (np.asarray(ys) - y0) / dy, fill)


def gaussian_kernel(sigma: 'float') -> 'np.ndarray':
    if sigma <= 0:
        return np.array([1.0])
    half = max(1, int(round(3 * sigma)))
    x = np.arange(-half, half + 1, dtype=float)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    return k / k.sum()


def smooth(img: 'np.ndarray', sigma: 'float') -> 'np.ndarray':
    """Gaussian smoothing (pixels), NaN-aware (normalised convolution), separable."""
    a = np.asarray(img, float)
    if sigma <= 0:
        return a.copy()
    k = gaussian_kernel(sigma)
    valid = np.isfinite(a)
    data = np.where(valid, a, 0.0)
    w = valid.astype(float)
    for axis in range(a.ndim):
        data = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), axis, data)
        w = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), axis, w)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = data / w
    out[w < 1e-6] = np.nan
    return out


def smooth1d(v: 'np.ndarray', sigma: 'float') -> 'np.ndarray':
    v = np.asarray(v, float)
    if sigma <= 0 or v.size < 3:
        return v.copy()
    k = gaussian_kernel(sigma)
    pad = len(k) // 2
    padded = np.pad(v, pad, mode="edge")
    return np.convolve(padded, k, mode="valid")


def gradient_magnitude(img: 'np.ndarray', dx: 'float' = 1.0, dy: 'float' = 1.0) -> 'np.ndarray':
    a = np.asarray(img, float)
    if min(a.shape) < 2:
        return np.zeros_like(a)
    gx, gy = np.gradient(a, dx, dy)
    return np.hypot(gx, gy)


def ncc(a: 'np.ndarray', b: 'np.ndarray') -> 'float':
    """Normalised cross-correlation of two arrays over the points finite in both (-1 .. 1; 0 if flat)."""
    a = np.asarray(a, float).ravel()
    b = np.asarray(b, float).ravel()
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 8:
        return 0.0
    a, b = a[ok] - a[ok].mean(), b[ok] - b[ok].mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den > 0 else 0.0


def normalise(img: 'np.ndarray') -> 'np.ndarray':
    """To 0 .. 1 by the 1 / 99 % percentiles (NaN kept)."""
    a = np.asarray(img, float)
    ok = np.isfinite(a)
    if not ok.any():
        return a
    lo, hi = np.percentile(a[ok], [1, 99])
    if hi <= lo:
        hi = lo + 1.0
    return np.clip((a - lo) / (hi - lo), 0, 1)


def peak_ratio(scores: 'np.ndarray', best: 'tuple', exclude: 'int') -> 'float':
    """How much the best score stands out: best / best of the scores farther than `exclude` cells from it."""
    s = np.asarray(scores, float)
    mask = np.ones(s.shape, bool)
    i, j = best
    mask[max(0, i - exclude):i + exclude + 1, max(0, j - exclude):j + exclude + 1] = False
    others = s[mask & np.isfinite(s)]
    if others.size == 0:
        return float("inf")
    second = float(others.max())
    top = float(s[best])
    if second <= 0:
        return float("inf") if top > 0 else 1.0
    return top / second


def parabola_peak(x: 'np.ndarray', y: 'np.ndarray') -> 'float':
    """Position of the maximum of y(x): a parabola through the best point and its neighbours."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    i = int(np.nanargmax(y))
    if 0 < i < len(x) - 1:
        a, b, _ = np.polyfit(x[i - 1:i + 2], y[i - 1:i + 2], 2)
        if a < 0:
            xp = -b / (2 * a)
            if x[i - 1] <= xp <= x[i + 1]:
                return float(xp)
    return float(x[i])
