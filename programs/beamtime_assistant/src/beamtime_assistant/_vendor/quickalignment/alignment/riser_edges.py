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
    r = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    a = np.pad(a, r, mode="edge")
    a = np.apply_along_axis(lambda m: np.convolve(m, k, "valid"), 0, a)
    return np.apply_along_axis(lambda m: np.convolve(m, k, "valid"), 1, a)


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

    def __init__(self, rgb: np.ndarray, sigma: float = 1.5):
        g = rgb[..., :3].astype(float) @ np.array([0.299, 0.587, 0.114]) if rgb.ndim == 3 else rgb.astype(float)
        self.g = _blur(g, sigma)
        self.gy, self.gx = np.gradient(self.g)

    def step_across(self, p, n, half: float, step: float = 0.5):
        """Offset along n of the step nearest p among those at least NEAR of the strongest within ±half; None if
        flat or at the end of the profile."""
        s = np.arange(-half, half + step, step)
        d = np.gradient(_sample(self.g, p[0] + s * n[0], p[1] + s * n[1]), step)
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


# -- lines -----------------------------------------------------------------------------------------------------------
def _fit_line(pts: np.ndarray):
    c = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - c)
    return c, vt[0]


def _robust_line(pts: np.ndarray, tol: float = 1.0, iters: int = 200):
    rng = np.random.default_rng(0)
    best = None
    for _ in range(iters):
        i, j = rng.choice(len(pts), 2, replace=False)
        d = pts[j] - pts[i]
        if np.hypot(*d) < 1e-9:
            continue
        n = np.array([-d[1], d[0]]) / np.hypot(*d)
        inl = np.abs((pts - pts[i]) @ n) < tol
        if best is None or inl.sum() > best.sum():
            best = inl
    return _fit_line(pts[best])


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
    rows, cols = img.g.shape
    return (x >= margin) & (x <= cols - 1 - margin) & (y >= margin) & (y <= rows - 1 - margin)


def _near_points(img: GreyImage, a, b, half: float, margin: float):
    """On profiles across a -> b (every SPACING px, ends left out), the step nearest the line within ±half
    (GreyImage.step_across); profiles off the photo left out (a box may go past its border). Only the points of the
    step sense most of them share (light -> dark or dark -> light: the edge's, not paint or samples over it)."""
    L = np.hypot(*(b - a))
    u = (b - a) / L
    n = np.array([-u[1], u[0]])
    pts, sense = [], []
    for t in np.arange(margin * L, (1 - margin) * L, SPACING):
        p = a + t * u
        if not _on_photo(img, *(p + half * n), margin=3.0) or not _on_photo(img, *(p - half * n), margin=3.0):
            continue
        off = img.step_across(p, n, half)
        if off is None:
            continue
        q = p + off * n
        pts.append(q)
        sense.append(np.sign(_sample(img.gx, q[0], q[1]) * n[0] + _sample(img.gy, q[0], q[1]) * n[1]))
    pts, sense = np.array(pts).reshape(-1, 2), np.array(sense)
    same = sense == (1.0 if sense.sum() >= 0 else -1.0)
    return pts[same] if same.sum() >= 8 else pts


def _edge_near(img: GreyImage, a, b, half: float = HALF, margin: float = 0.08):
    """The straight edge nearest the guide a -> b (a box side): the step nearest the guide on profiles across it
    (±half), robust line fit; again with ±4 px across that line. (point, direction), or None if too few points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    for h in (half, 4.0):
        pts = _near_points(img, a, b, h, margin)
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
    """The line through the steps found on profiles across a -> b (ends left out), robust fit; None if too few."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    L = np.hypot(*(b - a))
    u = (b - a) / L
    n = np.array([-u[1], u[0]])
    if (np.asarray(inside) - a) @ n < 0:
        n = -n
    pts = []
    for t in np.arange(0.1 * L, 0.9 * L, spacing):
        p = a + t * u
        if not _on_photo(img, *(p + half * n), margin=3.0) or not _on_photo(img, *(p - half * n), margin=3.0):
            continue  # this part of the edge is off the photo (riser cut by its border)
        off = img.step_across(p, n, half)
        if off is not None:
            pts.append(p + off * n)
    if len(pts) < 8:
        return None
    return _robust_line(np.array(pts))


def riser_corners(rgb: np.ndarray, box: Box) -> np.ndarray:
    """The four riser corners (px of the photo) from a box drawn around it on the photo turned upright, in the
    plate's click order: top left (tab side), top right, bottom right, bottom left. ValueError if no edges are
    found."""
    img, b, f = _analysed(rgb, box)
    return _four_corners(img, b) * f  # pixel i of the reduced photo is pixel f * i of the photo


def _analysed(rgb: np.ndarray, box: Box):
    """The photo as analysed (reduced by an integer factor f if larger than MAX_SIDE), the box on it, and f."""
    rows, cols = rgb.shape[:2]
    f = max(1, int(np.ceil(max(rows, cols) / MAX_SIDE)))
    return GreyImage(rgb[::f, ::f] if f > 1 else rgb), box.scaled(1.0 / f), f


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
    return RiserFound(corners * f, pair, points * f)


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
