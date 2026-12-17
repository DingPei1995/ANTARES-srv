"""Riser corners found from its edges on a plate photo taken from above (no AI; numpy only).

The user turns the photo so that the plate is upright (tab up, its edges about along x and y) and drags a box on the
riser (the sample area): each box side is the user's guess of a riser edge, a little outside or inside it. On each
side of the box:

1. profiles across the box line, every `SPACING` px along it (its ends left out: corners, other edges), each give the
   grey-level step NEAREST the box line within ±`HALF` px, among those at least `NEAR` times the strongest there
   (either side of the line: users draw on the edge, not always outside it);
2. the points of the step sense (light -> dark or dark -> light) most of them share are kept and a straight line is
   fitted to them, robust against paint, wires and samples over the edge (RANSAC, then least squares); a second
   pass takes the step nearest that line (±4 px) and fits again;
3. neighbouring lines are intersected, each line is refined between its two corners (the step nearest it, ±3 px) and
   intersected again: the four corners, in the plate's click order (top left on the tab side, top right, bottom
   right, bottom left);
4. the four lines must form a rectangle seen from above: opposite sides parallel and corners square within
   `SQUARE_DEG`, else the box is refused (a wrong edge was taken).

Taking the step nearest the user's line, rather than the strongest one near it, keeps the edge the user means: the
strongest step is often another edge alongside (the outer side of the dark gap round the riser, the back plate
outline, a substrate edge). Tested on ten phone photos with the 17 boxes the user drew in the window
(docs/reports/2026-12-14_riser_box_snap_memo_en.md): 12 of 17 within 0.15 mm of the corners judged right (the
strongest-edge rule used before: 7 of 17); most of the rest differ by which side of the dark band round the riser
edge is taken (0.05–0.2 mm).

Photos larger than `MAX_SIDE` px are reduced first, so the band keeps the size it was tested with.

A riser not all on the photo (find_riser): the user draws the box past the photo border where the riser goes off it,
and each side is searched on its part on the photo only.
- All four sides partly on the photo (e.g. one corner cut off): the four lines, and the corners where they meet, even
  a corner off the photo (where the two edges would meet).
- One side all off the photo: only two corners are on it. The other three sides give the two corners (where the side
  between them meets the two others) and the two side edges, returned as a point on each, as the two-corner mode of
  the photo window takes them.
- Two sides or more all off the photo: fewer than two corners, refused.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

HALF = 8.0  # px (of the photo as analysed): the edge is looked for this far either side of the box line
NEAR = 0.3  # the step nearest the box line among those at least NEAR x the strongest on the profile
SPACING = 2.0  # px between profiles along a box side
MIN_STEP = 0.2  # grey levels per px: a profile with no step stronger than this has no edge
SQUARE_DEG = 5.0  # opposite sides parallel and corners square within this (perspective of a hand-held top view)
MAX_SIDE = 2400  # px, longer photos are reduced by an integer factor first


# -- image -----------------------------------------------------------------------------------------------------------
def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Separable 2-D Gaussian blur (vectorised numpy, edge-padded)."""
    r = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(a, ((r, r), (0, 0)), mode="edge")
    h = a.shape[0]
    out = np.zeros_like(a, dtype=np.float64)
    for i, w in enumerate(k):
        out += w * p[i:i + h]
    p = np.pad(out, ((0, 0), (r, r)), mode="edge")
    w_len = a.shape[1]
    res = np.zeros_like(a, dtype=np.float64)
    for i, w in enumerate(k):
        res += w * p[:, i:i + w_len]
    return res


def _sample(a: np.ndarray, x, y) -> np.ndarray:
    """Bilinear interpolation (pixel centres at integer coordinates)."""
    x = np.clip(np.asarray(x, float), 0, a.shape[1] - 1.001)
    y = np.clip(np.asarray(y, float), 0, a.shape[0] - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    return (a[y0, x0] * (1 - fx) * (1 - fy) + a[y0, x0 + 1] * fx * (1 - fy)
            + a[y0 + 1, x0] * (1 - fx) * fy + a[y0 + 1, x0 + 1] * fx * fy)


class GreyImage:
    """Grey levels (lightly blurred) and their gradient."""

    def __init__(self, rgb: np.ndarray, sigma: float = 1.5, offset: tuple[int, int] = (0, 0),
                 full_shape: tuple[int, int] | None = None):
        g = rgb[..., :3].astype(np.float64) @ np.array([0.299, 0.587, 0.114]) if rgb.ndim == 3 else rgb.astype(np.float64)
        self.g = _blur(g, sigma)
        self.gy, self.gx = np.gradient(self.g)
        self.ox, self.oy = int(offset[0]), int(offset[1])
        self.full_shape = full_shape if full_shape is not None else self.g.shape

    def step_across(self, p, n, half: float, step: float = 0.5):
        """Offset along n of the step nearest p among those at least NEAR of the strongest within ±half; None if
        flat or at the end of the profile."""
        s = np.arange(-half, half + step, step)
        d = np.gradient(_sample(self.g, p[0] - self.ox + s * n[0], p[1] - self.oy + s * n[1]), step)
        a = np.abs(d)
        i = int(np.argmax(a))
        if a[i] < MIN_STEP:
            return None
        peaks = [j for j in range(1, len(d) - 1) if a[j] >= a[j - 1] and a[j] >= a[j + 1] and a[j] >= NEAR * a[i]]
        if not peaks:
            return None
        i = min(peaks, key=lambda j: abs(s[j]))
        y0, y1, y2 = a[i - 1:i + 2]
        den = y0 - 2 * y1 + y2
        return s[i] + (0.5 * (y0 - y2) / den if den else 0.0) * step

    def steps_across_batch(self, pts: np.ndarray, n: np.ndarray, half: float, step: float = 0.5):
        """Vectorised step_across for an (M, 2) array of profile centres along unit normal n.
        Returns (valid_indices, offsets, signed_gradients) for profiles that have an edge."""
        if len(pts) == 0:
            return np.empty(0, int), np.empty(0, float), np.empty(0, float)
        s = np.arange(-half, half + step, step)
        xs = pts[:, 0:1] - self.ox + s[None, :] * n[0]
        ys = pts[:, 1:2] - self.oy + s[None, :] * n[1]
        vals = _sample(self.g, xs, ys)
        d = np.gradient(vals, step, axis=1)
        a = np.abs(d)
        amax = a.max(axis=1)
        # local maxima strictly inside the profile that reach at least NEAR * amax and MIN_STEP
        inner = a[:, 1:-1]
        is_peak = (inner >= a[:, :-2]) & (inner >= a[:, 2:]) & (inner >= NEAR * amax[:, None]) & (amax[:, None] >= MIN_STEP)
        if not is_peak.any():
            return np.empty(0, int), np.empty(0, float), np.empty(0, float)
        abs_s = np.abs(s[1:-1])[None, :]
        dist = np.where(is_peak, abs_s, np.inf)
        best_inner = np.argmin(dist, axis=1)
        has_peak = np.isfinite(dist[np.arange(len(pts)), best_inner])
        idx = np.nonzero(has_peak)[0]
        j = best_inner[idx] + 1  # index in full profile
        y0, y1, y2 = a[idx, j - 1], a[idx, j], a[idx, j + 1]
        den = y0 - 2.0 * y1 + y2
        sub = np.where(np.abs(den) > 1e-12, 0.5 * (y0 - y2) / np.where(np.abs(den) > 1e-12, den, 1.0), 0.0)
        off = s[j] + sub * step
        return idx, off, d[idx, j]


# -- lines -----------------------------------------------------------------------------------------------------------
def _fit_line(pts: np.ndarray, weights: np.ndarray | None = None):
    if weights is None:
        c = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        return c, vt[0]
    w = np.asarray(weights, float)
    w_sum = float(w.sum())
    if w_sum <= 1e-12:
        return _fit_line(pts)
    c = (pts * w[:, None]).sum(axis=0) / w_sum
    diff = (pts - c) * np.sqrt(w)[:, None]
    _, _, vt = np.linalg.svd(diff, full_matrices=False)
    return c, vt[0]


def _robust_line(pts: np.ndarray, tol: float = 1.0, iters: int = 200, weights: np.ndarray | None = None):
    """MSAC line fit followed by Huber-IRLS refinement on inliers."""
    n_pts = len(pts)
    if n_pts <= 2:
        return _fit_line(pts, weights)
    rng = np.random.default_rng(0)
    idx_i = rng.integers(0, n_pts, size=iters)
    idx_j = (idx_i + rng.integers(1, n_pts, size=iters)) % n_pts
    d = pts[idx_j] - pts[idx_i]
    lens = np.hypot(d[:, 0], d[:, 1])
    valid = lens >= 1e-9
    if not valid.any():
        return _fit_line(pts, weights)
    idx_i, d, lens = idx_i[valid], d[valid], lens[valid]
    normals = np.column_stack([-d[:, 1] / lens, d[:, 0] / lens])  # (K, 2)
    # signed distances from every point to every candidate line: (K, N)
    dist = np.abs(normals @ pts.T - np.einsum("ki,ki->k", normals, pts[idx_i])[:, None])
    # MSAC loss: truncated quadratic error (smoother and sharper than binary inlier count)
    loss = np.minimum(dist, tol) ** 2
    best_k = int(np.argmin(loss.sum(axis=1)))
    inl = dist[best_k] < tol
    if inl.sum() < 2:
        return _fit_line(pts, weights)
    p_in = pts[inl]
    base_w = np.ones(len(p_in), float) if weights is None else np.asarray(weights, float)[inl]
    c, u = _fit_line(p_in, base_w)
    # 3 Huber-IRLS steps to damp mild outliers inside the inlier band
    huber_c = max(0.5 * tol, 0.35)
    for _ in range(3):
        n = np.array([-u[1], u[0]])
        r = np.abs((p_in - c) @ n)
        hw = np.where(r <= huber_c, 1.0, huber_c / np.maximum(r, 1e-9))
        c, u = _fit_line(p_in, base_w * hw)
    return c, u


def _intersect(l1, l2) -> np.ndarray:
    (c1, u1), (c2, u2) = l1, l2
    t = np.linalg.solve(np.array([u1, -u2]).T, c2 - c1)
    return c1 + t[0] * u1


# -- the box -----------------------------------------------------------------------------------------------------------
@dataclass
class Box:
    """The box the user drew on the photo turned upright, given on the original photo: centre (px), width and height
    (px, along the turned photo's x and y) and the angle (radians) of its x axis on the original photo."""

    cx: float
    cy: float
    w: float
    h: float
    angle: float = 0.0

    @property
    def c(self) -> np.ndarray:
        return np.array([self.cx, self.cy])

    @property
    def e1(self) -> np.ndarray:
        return np.array([np.cos(self.angle), np.sin(self.angle)])

    @property
    def e2(self) -> np.ndarray:
        return np.array([-np.sin(self.angle), np.cos(self.angle)])

    def corners(self) -> np.ndarray:
        """Top left, top right, bottom right, bottom left (of the turned photo), on the original photo."""
        return np.array([self.c + sx * self.w / 2 * self.e1 + sy * self.h / 2 * self.e2
                         for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])

    def scaled(self, f: float) -> "Box":
        return Box(self.cx * f, self.cy * f, self.w * f, self.h * f, self.angle)


def _on_photo(img: GreyImage, x, y, margin: float = 2.0) -> np.ndarray:
    rows, cols = img.full_shape
    return (x >= margin) & (x <= cols - 1 - margin) & (y >= margin) & (y <= rows - 1 - margin)


def _near_points(img: GreyImage, a, b, half: float, margin: float):
    """On profiles across a -> b (every SPACING px, ends left out), the step nearest the line within ±half
    (GreyImage.steps_across_batch); profiles off the photo left out (a box may go past its border). Only the points of
    the step sense most of them share (light -> dark or dark -> light: the edge's, not paint or samples over it)."""
    L = np.hypot(*(b - a))
    if L < 1e-6:
        return np.empty((0, 2), float), np.empty(0, float)
    u = (b - a) / L
    n = np.array([-u[1], u[0]])
    ts = np.arange(margin * L, (1 - margin) * L, SPACING)
    if len(ts) == 0:
        return np.empty((0, 2), float), np.empty(0, float)
    ps = a[None, :] + ts[:, None] * u[None, :]
    p_plus = ps + half * n[None, :]
    p_minus = ps - half * n[None, :]
    keep = _on_photo(img, p_plus[:, 0], p_plus[:, 1], margin=3.0) & _on_photo(img, p_minus[:, 0], p_minus[:, 1], margin=3.0)
    ps = ps[keep]
    idx, off, grad = img.steps_across_batch(ps, n, half)
    if len(idx) == 0:
        return np.empty((0, 2), float), np.empty(0, float)
    pts = ps[idx] + off[:, None] * n[None, :]
    sense = np.sign(grad)
    same = sense == (1.0 if sense.sum() >= 0 else -1.0)
    if same.sum() >= 8:
        return pts[same], np.abs(grad[same])
    return pts, np.abs(grad)


def _edge_near(img: GreyImage, a, b, half: float = HALF, margin: float = 0.08):
    """The straight edge nearest the guide a -> b (a box side): the step nearest the guide on profiles across it
    (±half), robust line fit; again with ±4 px across that line. (point, direction), or None if too few points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    for h in (half, 4.0):
        pts, _ = _near_points(img, a, b, h, margin)
        if len(pts) < 8:
            return None
        c, u = _robust_line(pts, tol=1.5)
        a, b = c + ((a - c) @ u) * u, c + ((b - c) @ u) * u  # the guide for the next pass: the line found
    return c, u


def _side_line(img: GreyImage, box: Box, side: int):
    """The edge nearest one side of the box (0 top, 1 right, 2 bottom, 3 left): (point, direction)."""
    q = box.corners()
    line = _edge_near(img, q[side], q[(side + 1) % 4])
    if line is None:
        raise ValueError("no straight edge found along a side of the box")
    return line


def _between(u1, u2) -> float:
    """Angle (degrees, 0..90) between two line directions."""
    d = (np.degrees(np.arctan2(u1[1], u1[0])) - np.degrees(np.arctan2(u2[1], u2[0]))) % 180.0
    return min(d, 180.0 - d)


def _check_rectangle(lines: dict) -> None:
    """The lines found ({side: (point, direction)}, sides 0 top .. 3 left) must be those of a rectangle seen from
    above: opposite sides parallel, neighbouring sides square, within SQUARE_DEG."""
    off = [_between(lines[s][1], lines[s + 2][1]) for s in (0, 1) if s in lines and s + 2 in lines]
    off += [abs(90.0 - _between(lines[s][1], lines[(s + 1) % 4][1])) for s in range(4)
            if s in lines and (s + 1) % 4 in lines]
    worst = max(off, default=0.0)
    if worst > SQUARE_DEG:
        raise ValueError(f"the edges found do not form a rectangle ({worst:.1f}° off): one is not a riser edge")


def _refine(img: GreyImage, a, b, inside, half: float = 3.0, spacing: float = 2.0):
    """The line through the steps found on profiles across a -> b (ends left out, dominant step sense kept),
    robust fit; None if too few."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    L = np.hypot(*(b - a))
    if L < 1e-6:
        return None
    u = (b - a) / L
    n = np.array([-u[1], u[0]])
    if (np.asarray(inside) - a) @ n < 0:
        n = -n
    ts = np.arange(0.1 * L, 0.9 * L, spacing)
    if len(ts) == 0:
        return None
    ps = a[None, :] + ts[:, None] * u[None, :]
    p_plus = ps + half * n[None, :]
    p_minus = ps - half * n[None, :]
    keep = _on_photo(img, p_plus[:, 0], p_plus[:, 1], margin=3.0) & _on_photo(img, p_minus[:, 0], p_minus[:, 1], margin=3.0)
    ps = ps[keep]
    idx, off, grad = img.steps_across_batch(ps, n, half)
    if len(idx) < 8:
        return None
    pts = ps[idx] + off[:, None] * n[None, :]
    sense = np.sign(grad)
    same = sense == (1.0 if sense.sum() >= 0 else -1.0)
    if same.sum() >= 8:
        pts = pts[same]
    return _robust_line(pts)


def _downsample(rgb: np.ndarray, f: int) -> np.ndarray:
    """Anti-aliased f x f block-averaged downsampling (avoids aliasing and phase bias of raw striding)."""
    if f <= 1:
        return rgb
    h = (rgb.shape[0] // f) * f
    w = (rgb.shape[1] // f) * f
    if rgb.ndim == 3:
        return rgb[:h, :w, :3].reshape(h // f, f, w // f, f, 3).mean(axis=(1, 3))
    return rgb[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _to_original(pts: np.ndarray, f: int) -> np.ndarray:
    """Map block-averaged reduced pixel centres back to full-photo pixel centres."""
    return pts * f + 0.5 * (f - 1) if f > 1 else pts


def riser_corners(rgb: np.ndarray, box: Box) -> np.ndarray:
    """The four riser corners (px of the photo) from a box drawn around it on the photo turned upright, in the
    plate's click order: top left (tab side), top right, bottom right, bottom left. ValueError if no edges are
    found."""
    img, b, f = _analysed(rgb, box)
    return _to_original(_four_corners(img, b), f)


def _analysed(rgb: np.ndarray, box: Box):
    """The photo as analysed (anti-aliased block reduction by f if larger than MAX_SIDE, cropped to the box ROI for
    speed), the box on it, and f."""
    rows, cols = rgb.shape[:2]
    f = max(1, int(np.ceil(max(rows, cols) / MAX_SIDE)))
    reduced = _downsample(rgb, f)
    r_rows, r_cols = reduced.shape[:2]
    if f > 1:
        shift = 0.5 * (f - 1)
        b = Box((box.cx - shift) / f, (box.cy - shift) / f, box.w / f, box.h / f, box.angle)
    else:
        b = box
    # Only blur and differentiate the ROI around the box (+ search band and Gaussian kernel margin)
    pad = int(np.ceil(2 * HALF + 24))
    q = b.corners()
    x0 = max(0, int(np.floor(q[:, 0].min())) - pad)
    y0 = max(0, int(np.floor(q[:, 1].min())) - pad)
    x1 = min(r_cols, int(np.ceil(q[:, 0].max())) + pad + 1)
    y1 = min(r_rows, int(np.ceil(q[:, 1].max())) + pad + 1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return GreyImage(reduced), b, f
    return GreyImage(reduced[y0:y1, x0:x1], offset=(x0, y0), full_shape=(r_rows, r_cols)), b, f


def _four_corners(img: GreyImage, b: Box) -> np.ndarray:
    lines = [_side_line(img, b, side) for side in range(4)]
    q = np.array([_intersect(lines[i - 1], lines[i]) for i in range(4)])
    inside = q.mean(axis=0)
    refined = []
    for i in range(4):
        line = _refine(img, q[i], q[(i + 1) % 4], inside)
        refined.append(line if line is not None else lines[i])
    _check_rectangle(dict(enumerate(refined)))
    q = np.array([_intersect(refined[i - 1], refined[i]) for i in range(4)])
    _check_near_box(q, b)
    return q


def _check_near_box(q, b: Box) -> None:
    """The corners must lie near the box (a wrong edge would put them far away)."""
    local = np.c_[(q - b.c) @ b.e1, (q - b.c) @ b.e2]
    slack = 2 * HALF + 5
    if np.any(np.abs(local[:, 0]) > b.w / 2 + slack) or np.any(np.abs(local[:, 1]) > b.h / 2 + slack):
        raise ValueError("the edges found do not form the riser inside the box")


def cut_sides(box: Box, shape) -> list[int]:
    """Sides of the box (0 top, 1 right, 2 bottom, 3 left of the turned photo) lying (nearly) all off the photo: the
    riser is cut there. A side only partly off is searched on its part on the photo."""
    rows, cols = shape[:2]
    q = box.corners()
    out = []
    for side in range(4):
        a, b = q[side], q[(side + 1) % 4]
        pts = a + np.linspace(0.0, 1.0, 41)[:, None] * (b - a)
        off = (pts[:, 0] < 0) | (pts[:, 0] > cols - 1) | (pts[:, 1] < 0) | (pts[:, 1] > rows - 1)
        if off.mean() > 0.9:
            out.append(side)
    return out


@dataclass
class RiserFound:
    """What find_riser found: the corners in the plate's click order (4), or, when the riser is cut by the photo
    border, the two corners on it (`pair`: their indices 0 top left, 1 top right, 2 bottom right, 3 bottom left) and
    a point on each of the two side edges that start there (the two-corner mode's points a, b)."""

    corners: np.ndarray
    pair: tuple[int, int] | None = None
    edge_points: np.ndarray | None = field(default=None)


def _visible_length(img: GreyImage, start, direction, length: float) -> float:
    """How far from `start` along `direction` the photo goes, up to `length`."""
    t = np.linspace(0.0, length, 200)
    pts = np.asarray(start) + t[:, None] * np.asarray(direction)
    on = _on_photo(img, pts[:, 0], pts[:, 1], margin=3.0)
    if on.all():
        return float(length)
    return float(t[max(int(np.argmin(on)) - 1, 0)])


def find_riser(rgb: np.ndarray, box: Box) -> RiserFound:
    """The riser corners from a box drawn around it on the photo turned upright; the box may go past the photo border
    where the riser does. No side of the box all off the photo: the four corners (riser_corners; a corner cut off by
    the border is where its two edges meet). One side all off: the two corners on the photo and their side edges.
    More: ValueError."""
    cut = cut_sides(box, rgb.shape)
    if not cut:
        return RiserFound(riser_corners(rgb, box))
    if len(cut) > 1:
        raise ValueError("the box goes past the photo on more than one side: at least two corners of the riser must "
                         "be on the photo")
    img, b, f = _analysed(rgb, box)
    corners, pair, points = _two_corners(img, b, cut[0])
    return RiserFound(_to_original(corners, f), pair, _to_original(points, f))


def _two_corners(img: GreyImage, b: Box, missing: int):
    """Side `missing` of the box all off the photo: the two corners on it and a point on each side edge from them."""
    near = (missing + 2) % 4  # the side between the two corners on the photo
    sa, sb = (near - 1) % 4, (near + 1) % 4  # the side edges from its two ends
    lines = {s: _side_line(img, b, s) for s in (sa, near, sb)}
    c1, c2 = _intersect(lines[sa], lines[near]), _intersect(lines[near], lines[sb])
    depth = b.h if near in (0, 2) else b.w

    def inward(line, corner):  # the side line's direction from its corner into the box
        u = line[1]
        return u if u @ (b.c - corner) > 0 else -u

    ln = _refine(img, c1, c2, b.c) or lines[near]
    refined = {}
    for s, c in ((sa, c1), (sb, c2)):
        d = inward(lines[s], c)
        reach = _visible_length(img, c, d, depth)
        if reach < 15:
            raise ValueError("a side edge of the riser is hardly on the photo")
        refined[s] = (_refine(img, c, c + reach * d, b.c) or lines[s], reach)
    _check_rectangle({sa: refined[sa][0], near: ln, sb: refined[sb][0]})
    c1, c2 = _intersect(refined[sa][0], ln), _intersect(ln, refined[sb][0])
    points = []
    for s, c in ((sa, c1), (sb, c2)):
        line, reach = refined[s]
        d = inward(line, c)
        points.append(c + 0.75 * reach * d)
    _check_near_box(np.array([c1, c2]), b)
    first = (missing + 2) % 4  # c1 is corner `near` of the click order: corner k joins sides k - 1 and k
    return np.array([c1, c2]), (first, (first + 1) % 4), np.array(points)
