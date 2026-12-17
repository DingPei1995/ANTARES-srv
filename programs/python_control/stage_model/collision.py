"""Anti-collision check: the plate (with its samples) against the analyzer nose and the focusing optic.

Simple solid models, in the lab frame of stage.py (origin = analyzer focus,
+y along the beam):

* analyzer (MBS A1 lens): a truncated cone on the analyzer axis (-n, the
  normal of the analyzer focal plane through the focus); its front face is
  `distance` = 35 mm from the focus, the cone widens away from it;
* focusing optic, on the beam axis upstream of the optic focus. Zone plate:
  two thin square plates across the beam, the zone plate, which moves with the
  zone plate motor (upstream of the focus for the optic position in use), and
  the OSA, closer to the sample and the main limit, which is not moved when
  the zone plate refocuses: it stays upstream of the focus at the
  configuration's optics reference (≈ the analyzer focus). Capillary: a
  truncated cone, moving with the capillary motor.

The plate side is the plate, tab, riser, contact block, screws and samples as
boxes (`SampleLayout.boxes`), sampled on their faces. A point inside a body
(grown by `margin` and by the sampling allowance) is a collision. The sample holder below the plate and the
cryostat are not modelled.

`motor_limits` gives, for the current positions, the interval of each of ST,
SN, SZ (the others kept) that is free of collision and within the travel range.
SN moves along +n, away from the analyzer and downstream, so it is limited from
below only; for a flat plate ST and SZ slide the surface in its own plane and
only matter when SRz tilts the plate or something stands out of the surface.

The default dimensions are estimates (marked below) until checked on the
drawings; a configuration file can give its own under "collision".
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from .geometry import SampleLayout
from .stage import N_HAT, T_HAT, Y_HAT, Z_HAT, MotorPositions, StageModel

MOTOR_DIRECTIONS = {"st": T_HAT, "sn": N_HAT, "sz": Z_HAT}  # lab direction per mm of motor


@dataclass(frozen=True)
class SolidBody:
    """Truncated cone, or square pyramid / thin plate, on an axis pointing away from its focus point.

    The front face (towards the sample) is `distance` mm from the focus point,
    with outer radius `tip_radius` (`square`: half width of a square across the
    axis, sides horizontal and vertical); the outer wall opens by `half_angle`
    (0: cylinder, or plate) over `length` mm behind the front face. A thin plate
    across the beam (zone plate, OSA) is square, half_angle 0 and a short
    length (its thickness); `height` (square only, 0: as wide as it is) makes
    it a rectangle, `height` tall, e.g. a narrow upright shield; `offset` shifts the
    body across the axis horizontally (mm, + towards the analyzer side), e.g. a
    thin arm beside the beam (a square body with a small `tip_radius`, half its
    thickness, and a long `length`). Optic bodies with
    `moves` follow the optic motor (their focus point is the optic focus);
    the others (the OSA, not moved when the zone plate refocuses) stay where
    they are for the configuration's optics reference.
    """

    name: str
    distance: float
    tip_radius: float
    half_angle: float = 0.0
    length: float = 50.0
    moves: bool = True
    square: bool = False
    height: float = 0.0
    offset: float = 0.0
    group: str = ""  # the assembly it belongs to (one working distance, moved as one); "": itself

    @property
    def assembly(self) -> str:
        return self.group or self.name

    @property
    def extra_height(self) -> float:
        """How much farther the (square) body reaches vertically than horizontally, from the axis."""
        return self.height / 2 - self.tip_radius if self.square and self.height > 0 else 0.0

    def radius_at(self, s: float) -> float:
        """Outer radius at `s` mm from the focus point (s >= distance)."""
        return self.tip_radius + (s - self.distance) * math.tan(math.radians(self.half_angle))


@dataclass(frozen=True)
class SheetBody:
    """Thin bent sheet standing upright at the beam (the OSA shield).

    Its top view is the polyline `points` of (along, across) in mm: along =
    upstream from where the sheet crosses the beam, which is `distance` mm
    from its focus point; across = from the beam, + towards the analyzer side
    (as SolidBody.offset). `thickness` across the sheet, `height` vertical,
    centred on the beam. `moves` as for SolidBody.
    """

    name: str
    distance: float
    points: tuple[tuple[float, float], ...]
    thickness: float = 0.2
    height: float = 20.0
    moves: bool = True
    group: str = ""

    @property
    def assembly(self) -> str:
        return self.group or self.name

    @property
    def length(self) -> float:
        """How far the sheet reaches upstream behind `distance`."""
        return max(a for a, _ in self.points)

    @property
    def tip_radius(self) -> float:
        """Largest distance from the beam (top view)."""
        return max(abs(x) for _, x in self.points)

    def segments(self) -> list[tuple[tuple[float, float], tuple[float, float]]]:
        """((s, across), (s, across)) of each straight piece, s from the focus point."""
        pts = [(self.distance + a, x) for a, x in self.points]
        return list(zip(pts[:-1], pts[1:]))


# MBS A1 lens front, from its drawing (Detail A, beamline 2026-11-18): front face 35 mm from the sample centre (the
# analyzer focus), Ø52 nose 15 mm long, Ø150 body; all its metal is at least 9.1 mm ("free distance to metal") from
# the 45° line through the sample centre, i.e. within r <= s - 9.1 sqrt2. The front face edge, the nose corner and
# the shoulder lie on that line. The analyzer is taken as that 45° envelope: front face Ø44.3 at 35 mm, widening at
# 45° to the Ø150 body (87.9 mm); on the safe side by at most 11 mm across the axis at the end of the nose (the real
# nose is a Ø52 cylinder). The body behind is far from the sample and not modelled. (Before: r 10 mm, 35°, estimates.)
ANALYZER_FREE_DISTANCE = 9.1
_A1_FRONT = 35.0
_A1_TIP = _A1_FRONT - ANALYZER_FREE_DISTANCE * math.sqrt(2)
ANALYZER_A1 = SolidBody("analyzer (MBS A1)", distance=_A1_FRONT, tip_radius=round(_A1_TIP, 2), half_angle=45.0,
                        length=round(75.0 - _A1_TIP, 2))

# The working distances can be entered in the Stage & Optics tab.
# Zone plate and OSA: thin plates across the beam. Zone plate (10 × 10 mm, 0.5 mm: placeholder): the focal length
# f = D dr / lambda grows in proportion to the photon energy; the beamline's energy coefficient of ZPS, -0.256 mm/eV
# (ZPS taken 1:1 with the lens, beamline 2026-11-17), gives f = 0.256 * E: 24.32 mm at 95 eV (the earlier
# 26.613 mm at 100 eV, i.e. 25.28 at 95 eV, is replaced). OSA: the copper shield just in front of the plate, estimated on the
# design view at 100 eV (no scale: plate and zone plate distance as references, 1.3 ... 5.4 mm): 3.5 mm before the
# focus where its tab crosses the beam, at the OSA working position S 80 / X 0.5 / Z 26.63 (beamline); not moved
# when the zone plate refocuses (so the same at 95 eV); the main
# limit. Top view from a photo of the shield in use (four pieces, three bends; lengths estimated, no scale), from the
# sample side: (1) the shortest piece, parallel to the plate surface, about 1.7 mm in front of it; (2) parallel to
# the zone plate, across the beam (with the aperture), the beam through its middle, 2.3 mm long;
# (3) bent upstream on the analyzer side, 20° off the beam axis, so that it stays out of the analyzer acceptance
# cone (30° from the beam axis seen from the focus); (4) bent again, 15° off the beam axis. 0.2 mm thick, 20 mm tall
# (estimates).
# Capillary: Sigray achromatic ellipsoidal X-ray mirror lens (5 µm spot), 30 nm Pt coating; vendor data (2026-12-10):
# source-to-sample distance 1.5 m, semi-minor axis b 4.3 mm, mirror length 14 mm, working distance 7.4 mm, entrance
# aperture Ø2.01 mm, exit aperture Ø1.18 mm (CAPILLARY_SPEC). The working distance was 7.2 mm (beamline) before. Shape
# from the design top and side views of the capillary, sizes from the chamber top view (scale from the plate,
# 18 × 5 mm there: 4.4 px/mm, ±10 %). From the focus: a round nose 3.7 mm wide, 0.7 mm long, front at 7.4 mm; the
# head, chamfered on both sides from 5.4 mm wide at 8.1 mm to 10 mm wide at 11.6 mm; the body, 10 mm wide and 8 mm
# tall, to 18.5 mm; a ring 6.8 mm wide, 2.6 mm long (ends at 21.1 mm, about the mirror's entrance end at 7.4 + 14).
# The post and base plate below it (about 20 mm under the beam) are out of reach of the plate and not modelled.
# One assembly: a single working distance (its front), all parts move together.
# At 45° incidence a front face of (half) width r at distance d from the focus clears the surface only if
# r + margin < d - margin, and a cone only if its half angle is below the angle between beam and surface.
CAPILLARY_SPEC = {
    "product": "Sigray achromatic ellipsoidal X-ray mirror lens",
    "source_to_sample_mm": 1500.0,
    "semi_minor_axis_mm": 4.3,
    "mirror_length_mm": 14.0,
    "working_distance_mm": 7.4,
    "entrance_aperture_mm": 2.01,
    "exit_aperture_mm": 1.18,
    "coating": "30 nm Pt",
}
CAPILLARY_WORKING_DISTANCE = CAPILLARY_SPEC["working_distance_mm"]
_CWD = CAPILLARY_WORKING_DISTANCE
DEFAULT_OPTIC_BODIES = {
    "zone plate + OSA": (
        SheetBody("OSA", distance=3.5, points=((0.71, -1.86), (0.0, -1.15), (0.0, 1.15), (4.13, 2.65), (6.74, 3.35)),
                  thickness=0.2, height=20.0, moves=False),
        SolidBody("zone plate", distance=24.32, tip_radius=5.0, length=0.5, square=True),
    ),
    "capillary": (
        SolidBody("capillary nose", distance=_CWD, tip_radius=1.85, length=0.7, group="capillary"),
        SolidBody("capillary head", distance=round(_CWD + 0.7, 3), tip_radius=2.7, half_angle=33.0, length=3.5,
                  square=True, group="capillary"),
        SolidBody("capillary body", distance=round(_CWD + 4.2, 3), tip_radius=5.0, length=6.9, square=True, height=8.0,
                  group="capillary"),
        SolidBody("capillary ring", distance=round(_CWD + 11.1, 3), tip_radius=3.4, length=2.6, group="capillary"),
    ),
}
ACCEPTANCE_HALF_ANGLE = 15.0  # deg: MBS A1 lens acceptance about the analyzer axis (electrons from the focus)
DEFAULT_MARGIN = 0.1  # mm added around every body
SAMPLE_SPACING = 0.25  # mm (kept for surface_points() compatibility)
# Exact convex-box vs convex-solid collision has zero surface-sampling gap (kept in __all__ for compatibility).
SAMPLING_ALLOWANCE = 0.0


@dataclass(frozen=True)
class CollisionGeometry:
    analyzer: SolidBody = ANALYZER_A1
    optics: tuple[SolidBody | SheetBody, ...] = DEFAULT_OPTIC_BODIES["zone plate + OSA"]
    margin: float = DEFAULT_MARGIN

    def to_dict(self) -> dict:
        return {"analyzer": asdict(self.analyzer), "optics": [asdict(b) for b in self.optics], "margin": self.margin}

    @classmethod
    def from_dict(cls, data: dict, optic_type: str = "zone plate + OSA") -> CollisionGeometry:
        """From a configuration's "collision" entry; missing parts take the defaults for the optic."""
        if not isinstance(data, dict):
            raise ValueError("collision: expected a JSON object.")
        base = default_geometry(optic_type)

        def body(raw) -> SolidBody | SheetBody:
            if not isinstance(raw, dict):
                raise ValueError("collision: every body must be a JSON object.")
            values = {"name": str(raw.get("name", "body"))}
            if "group" in raw:
                values["group"] = str(raw["group"])
            if "points" in raw:  # a bent sheet
                try:
                    points = tuple((float(a), float(x)) for a, x in raw["points"])
                    numbers = [float(raw.get(k, d)) for k, d in (("distance", 0.0), ("thickness", 0.2),
                                                                 ("height", 20.0))]
                except (TypeError, ValueError):
                    raise ValueError(f"collision: {values['name']}: points must be [along, across] pairs.") from None
                if len(points) < 2 or not all(map(math.isfinite, [v for p in points for v in p] + numbers)) \
                        or min(numbers) < 0:
                    raise ValueError(f"collision: {values['name']}: not a valid sheet.")
                return SheetBody(values["name"], numbers[0], points, numbers[1], numbers[2],
                                 bool(raw.get("moves", True)), values.get("group", ""))
            for key in ("moves", "square"):
                if key in raw:
                    values[key] = bool(raw[key])
            for key in ("distance", "tip_radius", "half_angle", "length", "height", "offset"):
                if key in raw:
                    v = float(raw[key])
                    if not math.isfinite(v) or (v < 0 and key != "offset") or (key == "half_angle" and v >= 90):
                        raise ValueError(f"collision: {values['name']}.{key} = {raw[key]!r} is not valid.")
                    values[key] = v
            return SolidBody(**values)

        analyzer = body(data["analyzer"]) if "analyzer" in data else base.analyzer
        optics = tuple(body(b) for b in data["optics"]) if "optics" in data else base.optics
        margin = float(data.get("margin", base.margin))
        if not math.isfinite(margin) or margin < 0:
            raise ValueError("collision: margin must be >= 0.")
        return cls(analyzer, optics, margin)


def default_geometry(optic_type: str) -> CollisionGeometry:
    key = "capillary" if "capillary" in optic_type else "zone plate + OSA"
    return CollisionGeometry(optics=DEFAULT_OPTIC_BODIES[key])


# -- plate points -------------------------------------------------------------------------
def _grid(a0: float, a1: float, b0: float, b1: float, h: float) -> tuple[np.ndarray, np.ndarray]:
    a = np.linspace(a0, a1, max(int(math.ceil((a1 - a0) / h)) + 1, 2))
    b = np.linspace(b0, b1, max(int(math.ceil((b1 - b0) / h)) + 1, 2))
    aa, bb = np.meshgrid(a, b)
    return aa.ravel(), bb.ravel()


def surface_points(layout: SampleLayout, spacing: float = SAMPLE_SPACING) -> np.ndarray:
    """(N, 3) plate points (u, v, w) on the faces of every solid part of the plate."""
    out = []
    for u0, v0, u1, v1, w0, w1, _ in layout.boxes():
        for w in (w0, w1):  # bottom and top faces
            a, b = _grid(u0, u1, v0, v1, spacing)
            out.append(np.column_stack([a, b, np.full_like(a, w)]))
        for u in (u0, u1):
            a, b = _grid(v0, v1, w0, w1, spacing)
            out.append(np.column_stack([np.full_like(a, u), a, b]))
        for v in (v0, v1):
            a, b = _grid(u0, u1, w0, w1, spacing)
            out.append(np.column_stack([a, np.full_like(a, v), b]))
    return np.vstack(out)


# -- bodies in the lab ----------------------------------------------------------------------
@dataclass
class _Placed:
    body: SolidBody
    origin: np.ndarray  # focus point of the body
    axis: np.ndarray  # unit, from the focus point into the body
    distance: float = field(init=False)  # grown by the margin
    end: float = field(init=False)
    r0: float = field(init=False)
    k: float = field(init=False)
    sides: np.ndarray = field(init=False)  # (2, 3): across the axis, horizontal and vertical (square bodies)

    def grow(self, margin: float) -> _Placed:
        self.distance = max(self.body.distance - margin, 0.0)
        self.end = self.body.distance + self.body.length + margin
        self.r0 = self.body.tip_radius + margin
        self.k = math.tan(math.radians(self.body.half_angle))
        side = np.cross(self.axis, Z_HAT)
        side = side / np.linalg.norm(side) if np.linalg.norm(side) > 1e-9 else np.array([1.0, 0.0, 0.0])
        self.sides = np.array([side, np.cross(side, self.axis)])
        self.origin = self.origin + self.body.offset * side  # sides[0] points to the analyzer side of the beam
        r1 = self.r0 + (self.end - self.distance) * self.k
        eh = self.body.extra_height
        mid_s = 0.5 * (self.distance + self.end)
        c = self.origin + mid_s * self.axis
        half_l = 0.5 * (self.end - self.distance)
        max_r = max(self.r0, r1)
        rad = math.sqrt(half_l * half_l + max_r * max_r + (max_r + eh) ** 2) if self.body.square else math.hypot(half_l, max_r)
        # Pre-unpacked plain floats for fast allocation-free 3-D GJK
        self._cx, self._cy, self._cz = float(c[0]), float(c[1]), float(c[2])
        self._radius = rad
        self._ox, self._oy, self._oz = float(self.origin[0]), float(self.origin[1]), float(self.origin[2])
        self._ax, self._ay, self._az = float(self.axis[0]), float(self.axis[1]), float(self.axis[2])
        self._s0x, self._s0y, self._s0z = float(self.sides[0, 0]), float(self.sides[0, 1]), float(self.sides[0, 2])
        self._s1x, self._s1y, self._s1z = float(self.sides[1, 0]), float(self.sides[1, 1]), float(self.sides[1, 2])
        self._r1, self._eh, self._sq = r1, eh, self.body.square
        return self

    def convex_parts(self) -> list["_Placed"]:
        return [self]

    def support_xyz(self, vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        """Exact support point argmax_{p in body} (v . p) of the grown truncated cone / square frustum."""
        ax, ay, az = self._ax, self._ay, self._az
        va = vx * ax + vy * ay + vz * az
        if self._sq:
            s0x, s0y, s0z = self._s0x, self._s0y, self._s0z
            s1x, s1y, s1z = self._s1x, self._s1y, self._s1z
            v0 = vx * s0x + vy * s0y + vz * s0z
            v1 = vx * s1x + vy * s1y + vz * s1z
            d0, d1 = self.distance, self.end
            r0, r1, eh = self.r0, self._r1, self._eh
            a0, a1 = abs(v0), abs(v1)
            if va * d1 + a0 * r1 + a1 * (r1 + eh) > va * d0 + a0 * r0 + a1 * (r0 + eh):
                s, r = d1, r1
            else:
                s, r = d0, r0
            c0 = r if v0 >= 0.0 else -r
            c1 = (r + eh) if v1 >= 0.0 else -(r + eh)
            return (
                self._ox + s * ax + c0 * s0x + c1 * s1x,
                self._oy + s * ay + c0 * s0y + c1 * s1y,
                self._oz + s * az + c0 * s0z + c1 * s1z,
            )
        px = vx - va * ax
        py = vy - va * ay
        pz = vz - va * az
        vp_sq = px * px + py * py + pz * pz
        v_sq = vx * vx + vy * vy + vz * vz
        if vp_sq > 1e-20 * v_sq:
            dot = px * ax + py * ay + pz * az
            px -= dot * ax
            py -= dot * ay
            pz -= dot * az
            vp = math.sqrt(px * px + py * py + pz * pz)
            inv = 1.0 / vp
            ux, uy, uz = px * inv, py * inv, pz * inv
        else:
            vp = 0.0
            ux, uy, uz = self._s0x, self._s0y, self._s0z
        if va * self.end + vp * self._r1 > va * self.distance + vp * self.r0:
            s, r = self.end, self._r1
        else:
            s, r = self.distance, self.r0
        return (
            self._ox + s * ax + r * ux,
            self._oy + s * ay + r * uy,
            self._oz + s * az + r * uz,
        )

    def _across(self, rel: np.ndarray, s: np.ndarray) -> np.ndarray:
        """Distance from the axis: Euclidean (round) or the larger side component (square; the vertical one less
        the extra height of a rectangle)."""
        if self.body.square:
            c = np.abs(rel @ self.sides.T)
            return np.maximum(c[..., 0], c[..., 1] - self.body.extra_height)
        return np.sqrt(np.maximum(np.einsum("...i,...i->...", rel, rel) - s * s, 0.0))

    def inside(self, p: np.ndarray) -> np.ndarray:
        """Boolean mask of the points p (..., 3) inside the grown body."""
        rel = p - self.origin
        s = rel @ self.axis
        r = self.r0 + (s - self.distance) * self.k
        return (s >= self.distance) & (s <= self.end) & (self._across(rel, s) <= r)

    def clearance(self, p: np.ndarray) -> np.ndarray:
        """Lower bound of the distance of each point p (N, 3) to the grown body (<= 0: maybe inside).

        The body is convex and lies within the slab between its two faces and on the inner side of
        the plane touching its wall along the generator (or the side) facing the point; the largest
        distance to these is never more than the distance to the body."""
        rel = p - self.origin
        s = rel @ self.axis
        wall = (self._across(rel, s) - self.r0 - (s - self.distance) * self.k) / math.sqrt(1 + self.k * self.k)
        return np.maximum.reduce([self.distance - s, s - self.end, wall])


class _OBB:
    """Oriented bounding box in the lab frame with pre-unpacked scalar floats for fast 3-D GJK."""

    __slots__ = ("_cx", "_cy", "_cz", "_u0x", "_u0y", "_u0z", "_u1x", "_u1y", "_u1z",
                 "_u2x", "_u2y", "_u2z", "_hx", "_hy", "_hz", "_radius")

    def __init__(self, center: np.ndarray, units: np.ndarray, half: np.ndarray):
        self._cx, self._cy, self._cz = float(center[0]), float(center[1]), float(center[2])
        self._u0x, self._u0y, self._u0z = float(units[0, 0]), float(units[0, 1]), float(units[0, 2])
        self._u1x, self._u1y, self._u1z = float(units[1, 0]), float(units[1, 1]), float(units[1, 2])
        self._u2x, self._u2y, self._u2z = float(units[2, 0]), float(units[2, 1]), float(units[2, 2])
        self._hx, self._hy, self._hz = float(half[0]), float(half[1]), float(half[2])
        self._radius = math.sqrt(self._hx * self._hx + self._hy * self._hy + self._hz * self._hz)

    def support_xyz(self, vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        s0 = self._hx if (self._u0x * vx + self._u0y * vy + self._u0z * vz) >= 0.0 else -self._hx
        s1 = self._hy if (self._u1x * vx + self._u1y * vy + self._u1z * vz) >= 0.0 else -self._hy
        s2 = self._hz if (self._u2x * vx + self._u2y * vy + self._u2z * vz) >= 0.0 else -self._hz
        return (
            self._cx + s0 * self._u0x + s1 * self._u1x + s2 * self._u2x,
            self._cy + s0 * self._u0y + s1 * self._u1y + s2 * self._u2y,
            self._cz + s0 * self._u0z + s1 * self._u1z + s2 * self._u2z,
        )


@dataclass
class _PlacedSheet:
    """A SheetBody in the lab: one box per straight piece."""

    body: SheetBody
    origin: np.ndarray
    axis: np.ndarray
    boxes: list = field(init=False)  # (centre, unit vectors (3, 3), half sizes (3,))
    margin: float = field(init=False)

    def grow(self, margin: float) -> _PlacedSheet:
        self.margin = margin
        side = np.cross(self.axis, Z_HAT)
        side = side / np.linalg.norm(side)  # towards the analyzer side of the beam
        self.boxes = []
        self._parts: list[_OBB] = []
        for (s0, x0), (s1, x1) in self.body.segments():
            p0 = self.origin + s0 * self.axis + x0 * side
            p1 = self.origin + s1 * self.axis + x1 * side
            u = p1 - p0
            n = np.linalg.norm(u)
            if n < 1e-9:
                continue
            u = u / n
            units = np.array([u, np.cross(Z_HAT, u), Z_HAT])
            half = np.array([n / 2 + margin, self.body.thickness / 2 + margin, self.body.height / 2 + margin])
            c = (p0 + p1) / 2
            self.boxes.append((c, units, half))
            self._parts.append(_OBB(c, units, half))
        return self

    def convex_parts(self) -> list[_OBB]:
        return self._parts

    def _excess(self, p: np.ndarray) -> np.ndarray:
        """(boxes, ...) of the largest excess over the half sizes: <= 0 inside, else a lower bound of the distance."""
        return np.array([(np.abs((p - c) @ units.T) - half).max(axis=-1) for c, units, half in self.boxes])

    def inside(self, p: np.ndarray) -> np.ndarray:
        return (self._excess(p) <= 0).any(axis=0)

    def clearance(self, p: np.ndarray) -> np.ndarray:
        return self._excess(p).min(axis=0)

    def surface(self) -> np.ndarray:
        """Points on the (not grown) sheet, for the acceptance check."""
        out = []
        for c, units, half in self.boxes:
            h = half - self.margin
            for a in np.linspace(-1, 1, 15):
                for t in (-1, 1):
                    for z in np.linspace(-1, 1, 9):
                        out.append(c + units.T @ (np.array([a, t, z]) * h))
        return np.array(out)


def placed_bodies(geo: CollisionGeometry, focus_ys, fixed_y: float = 0.0) -> list:
    """The analyzer, the fixed optic bodies (at the reference focus `fixed_y` along the beam) and the moving
    ones for every optic focus position in focus_ys."""
    grow = geo.margin + SAMPLING_ALLOWANCE

    def place(b, y):
        return (_PlacedSheet if isinstance(b, SheetBody) else _Placed)(b, y * Y_HAT, -Y_HAT).grow(grow)

    out = [_Placed(geo.analyzer, np.zeros(3), -N_HAT).grow(grow)]
    out += [place(b, fixed_y) for b in geo.optics if not b.moves]
    for y in focus_ys:
        out += [place(b, float(y)) for b in geo.optics if b.moves]
    return out


# -- exact convex-box vs convex-solid collision (3-D GJK + Conservative Advancement) --------------------------------
def _plate_obbs(model: StageModel, m: MotorPositions, layout: SampleLayout) -> list[_OBB]:
    """Exact oriented bounding boxes in the lab frame for every solid box of `layout`."""
    p0 = model.plate_to_lab(m, 0.0, 0.0, 0.0)
    r = np.column_stack([
        model.plate_to_lab(m, 1.0, 0.0, 0.0) - p0,
        model.plate_to_lab(m, 0.0, 1.0, 0.0) - p0,
        model.plate_to_lab(m, 0.0, 0.0, 1.0) - p0,
    ])
    units = r.T  # rows are the orthonormal plate axes in lab coordinates
    out = []
    for u0, v0, u1, v1, w0, w1, _ in layout.boxes():
        center = p0 + r @ np.array([(u0 + u1) * 0.5, (v0 + v1) * 0.5, (w0 + w1) * 0.5])
        half = np.array([(u1 - u0) * 0.5, (v1 - v0) * 0.5, (w1 - w0) * 0.5])
        out.append(_OBB(center, units, half))
    return out


_Vec3 = tuple[float, float, float]


def _closest_segment(a: _Vec3, b: _Vec3) -> tuple[_Vec3, list[_Vec3]]:
    ax, ay, az = a
    abx, aby, abz = b[0] - ax, b[1] - ay, b[2] - az
    denom = abx * abx + aby * aby + abz * abz
    if denom <= 1e-24:
        return a, [a]
    t = -(ax * abx + ay * aby + az * abz) / denom
    if t <= 0.0:
        return a, [a]
    if t >= 1.0:
        return b, [b]
    return (ax + t * abx, ay + t * aby, az + t * abz), [a, b]


def _closest_triangle(a: _Vec3, b: _Vec3, c: _Vec3) -> tuple[_Vec3, list[_Vec3]]:
    """Exact closest point on triangle (a, b, c) to the origin (Ericson §5.1.5)."""
    ax, ay, az = a
    bx, by, bz = b
    cx, cy, cz = c
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    d1 = -(abx * ax + aby * ay + abz * az)
    d2 = -(acx * ax + acy * ay + acz * az)
    if d1 <= 0.0 and d2 <= 0.0:
        return a, [a]
    d3 = -(abx * bx + aby * by + abz * bz)
    d4 = -(acx * bx + acy * by + acz * bz)
    if d3 >= 0.0 and d4 <= d3:
        return b, [b]
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / (d1 - d3)
        return (ax + v * abx, ay + v * aby, az + v * abz), [a, b]
    d5 = -(abx * cx + aby * cy + abz * cz)
    d6 = -(acx * cx + acy * cy + acz * cz)
    if d6 >= 0.0 and d5 <= d6:
        return c, [c]
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / (d2 - d6)
        return (ax + w * acx, ay + w * acy, az + w * acz), [a, c]
    va = d3 * d6 - d5 * d4
    d43 = d4 - d3
    d56 = d5 - d6
    if va <= 0.0 and d43 >= 0.0 and d56 >= 0.0:
        w = d43 / (d43 + d56)
        return (bx + w * (cx - bx), by + w * (cy - by), bz + w * (cz - bz)), [b, c]
    denom = 1.0 / (va + vb + vc)
    v = vb * denom
    w = vc * denom
    return (ax + v * abx + w * acx, ay + v * aby + w * acy, az + v * abz + w * acz), [a, b, c]


def _closest_simplex(simplex: list[_Vec3]) -> tuple[_Vec3, list[_Vec3]]:
    n = len(simplex)
    if n == 1:
        return simplex[0], simplex
    if n == 2:
        return _closest_segment(simplex[0], simplex[1])
    if n == 3:
        return _closest_triangle(simplex[0], simplex[1], simplex[2])
    a, b, c, d = simplex
    dx, dy, dz = d
    adx, ady, adz = a[0] - dx, a[1] - dy, a[2] - dz
    bdx, bdy, bdz = b[0] - dx, b[1] - dy, b[2] - dz
    cdx, cdy, cdz = c[0] - dx, c[1] - dy, c[2] - dz
    # det([a-d, b-d, c-d])
    bcx, bcy, bcz = bdy * cdz - bdz * cdy, bdz * cdx - bdx * cdz, bdx * cdy - bdy * cdx
    det = adx * bcx + ady * bcy + adz * bcz
    scale = math.sqrt((adx * adx + ady * ady + adz * adz)
                      * (bdx * bdx + bdy * bdy + bdz * bdz)
                      * (cdx * cdx + cdy * cdy + cdz * cdz))
    if abs(det) > 1e-9 * scale and scale > 1e-24:
        inv_det = 1.0 / det
        # Barycentric coordinates of origin: lam_a * (a-d) + lam_b * (b-d) + lam_c * (c-d) = -d
        lam_a = -(dx * bcx + dy * bcy + dz * bcz) * inv_det
        cax, cay, caz = cdy * adz - cdz * ady, cdz * adx - cdx * adz, cdx * ady - cdy * adx
        lam_b = -(dx * cax + dy * cay + dz * caz) * inv_det
        abx, aby, abz = ady * bdz - adz * bdy, adz * bdx - adx * bdz, adx * bdy - ady * bdx
        lam_c = -(dx * abx + dy * aby + dz * abz) * inv_det
        lam_d = 1.0 - lam_a - lam_b - lam_c
        if lam_a >= 0.0 and lam_b >= 0.0 and lam_c >= 0.0 and lam_d >= 0.0:
            return (0.0, 0.0, 0.0), simplex  # origin inside non-degenerate tetrahedron -> collision
        # Only test faces opposite vertices with negative barycentric weight
        candidates = []
        if lam_d < 0.0:
            candidates.append((a, b, c))
        if lam_c < 0.0:
            candidates.append((a, b, d))
        if lam_b < 0.0:
            candidates.append((a, c, d))
        if lam_a < 0.0:
            candidates.append((b, c, d))
    else:
        # Degenerate / near-coplanar tetrahedron: test all 4 triangular faces
        candidates = ((a, b, c), (a, b, d), (a, c, d), (b, c, d))
    best_v: _Vec3 = (0.0, 0.0, 0.0)
    best_s = simplex
    best_d2 = float("inf")
    for p0, p1, p2 in candidates:
        v, s = _closest_triangle(p0, p1, p2)
        d2 = v[0] * v[0] + v[1] * v[1] + v[2] * v[2]
        if d2 < best_d2:
            best_v, best_s, best_d2 = v, s, d2
    return best_v, best_s


def _gjk_distance(box: _OBB, part, sx: float = 0.0, sy: float = 0.0, sz: float = 0.0) -> tuple[float, float, _Vec3 | None]:
    """Exact Euclidean distance between `box` (shifted by (sx, sy, sz)) and convex `part` via 3-D GJK.

    Returns (distance, lower_bound_gap, unit_normal) where `unit_normal` points from `box` towards `part`
    (so moving `box` along +e closes the gap at rate `unit_normal . e`). Returns (0.0, 0.0, None) on overlap."""
    dx = part._cx - (box._cx + sx)
    dy = part._cy - (box._cy + sy)
    dz = part._cz - (box._cz + sz)
    if dx * dx + dy * dy + dz * dz < 1e-24:
        dx, dy, dz = 1.0, 0.0, 0.0
    part_sup = part.support_xyz
    box_sup = box.support_xyz

    pb = part_sup(-dx, -dy, -dz)
    pa = box_sup(dx, dy, dz)
    w = (pb[0] - pa[0] - sx, pb[1] - pa[1] - sy, pb[2] - pa[2] - sz)
    simplex = [w]
    vx, vy, vz = w
    for _ in range(48):
        v_sq = vx * vx + vy * vy + vz * vz
        if v_sq <= 1e-18:
            return 0.0, 0.0, None
        pb = part_sup(-vx, -vy, -vz)
        pa = box_sup(vx, vy, vz)
        wx = pb[0] - pa[0] - sx
        wy = pb[1] - pa[1] - sy
        wz = pb[2] - pa[2] - sz
        vw = vx * wx + vy * wy + vz * wz
        if v_sq - vw <= 1e-10 * (1.0 if v_sq < 1.0 else v_sq):
            dist = math.sqrt(v_sq)
            inv = 1.0 / dist
            return dist, (vw * inv if vw > 0.0 else 0.0), (vx * inv, vy * inv, vz * inv)
        dup = False
        for px, py, pz in simplex:
            ddx, ddy, ddz = wx - px, wy - py, wz - pz
            if ddx * ddx + ddy * ddy + ddz * ddz <= 1e-20:
                dup = True
                break
        if dup:
            dist = math.sqrt(v_sq)
            inv = 1.0 / dist
            return dist, (vw * inv if vw > 0.0 else 0.0), (vx * inv, vy * inv, vz * inv)
        simplex.append((wx, wy, wz))
        new_v, new_simplex = _closest_simplex(simplex)
        new_v_sq = new_v[0] * new_v[0] + new_v[1] * new_v[1] + new_v[2] * new_v[2]
        if new_v_sq >= v_sq - 1e-15 * max(1.0, v_sq):
            # Numerical stagnation (no strict improvement): keep valid separating plane from current v
            dist = math.sqrt(v_sq)
            inv = 1.0 / dist
            return dist, (vw * inv if vw > 0.0 else 0.0), (vx * inv, vy * inv, vz * inv)
        (vx, vy, vz), simplex = new_v, new_simplex
    v_sq = vx * vx + vy * vy + vz * vz
    if v_sq <= 1e-18:
        return 0.0, 0.0, None
    dist = math.sqrt(v_sq)
    inv = 1.0 / dist
    pb = part_sup(-vx, -vy, -vz)
    pa = box_sup(vx, vy, vz)
    vw = vx * (pb[0] - pa[0] - sx) + vy * (pb[1] - pa[1] - sy) + vz * (pb[2] - pa[2] - sz)
    return dist, (vw * inv if vw > 0.0 else 0.0), (vx * inv, vy * inv, vz * inv)


def _boxes_collide(boxes: list[_OBB], body) -> bool:
    for part in body.convex_parts():
        pcx, pcy, pcz, pr = part._cx, part._cy, part._cz, part._radius
        for box in boxes:
            r = pr + box._radius
            dx, dy, dz = pcx - box._cx, pcy - box._cy, pcz - box._cz
            if dx * dx + dy * dy + dz * dz > r * r + 1e-9:
                continue
            if _gjk_distance(box, part)[0] <= 1e-7:
                return True
    return False


def _first_hit_pair(box: _OBB, part, ex: float, ey: float, ez: float, best: float, tol: float) -> float | None:
    """Exact first-hit translation distance t in [0, best) of `box` along unit (ex, ey, ez) against convex `part`
    (Conservative Advancement with exact GJK separating planes); None if no collision within `best`."""
    # fast bounding-sphere ray reject
    rx, ry, rz = part._cx - box._cx, part._cy - box._cy, part._cz - box._cz
    sum_r = part._radius + box._radius
    t_proj = rx * ex + ry * ey + rz * ez
    if t_proj < 0.0:
        t_proj = 0.0
    elif t_proj > best:
        t_proj = best
    px, py, pz = rx - t_proj * ex, ry - t_proj * ey, rz - t_proj * ez
    if px * px + py * py + pz * pz > sum_r * sum_r + 1e-9:
        return None
    t = 0.0
    for _ in range(80):
        dist, gap, normal = _gjk_distance(box, part, t * ex, t * ey, t * ez)
        if dist <= 1e-6:
            return t
        rate = normal[0] * ex + normal[1] * ey + normal[2] * ez
        if rate <= 1e-12:
            return None  # moving away from or parallel to the separating plane: can never hit
        dt = gap / rate
        if t + dt >= best:
            return None
        if dt < 1e-7:
            if dist <= tol:
                return t
            dt = max(0.25 * tol, 1e-6)
            if t + dt >= best:
                return None
        t += dt
    return t if _gjk_distance(box, part, t * ex, t * ey, t * ez)[0] <= tol else None


def _body_surface(b: _Placed, n_s: int = 12, n_around: int = 48) -> np.ndarray:
    """Points on the outer surface of a placed (not grown) body."""
    s = np.linspace(b.body.distance, b.body.distance + b.body.length, n_s)
    r = np.array([b.body.radius_at(x) for x in s])
    t = np.linspace(0, 2 * np.pi, n_around, endpoint=False)
    across = np.column_stack([np.cos(t), np.sin(t)])
    if b.body.square:  # the square outline: scale the circle onto it
        across = across / np.abs(across).max(axis=1, keepdims=True)
    pts = (s[:, None, None] * b.axis + r[:, None, None] * across[None, :, :1] * b.sides[0]
           + (r[:, None, None] + b.body.extra_height) * across[None, :, 1:] * b.sides[1])
    return b.origin + pts.reshape(-1, 3)


def in_acceptance(geo: CollisionGeometry, focus_ys, fixed_y: float = 0.0,
                  half_angle: float = ACCEPTANCE_HALF_ANGLE) -> list[str]:
    """Optic solids reaching into the analyzer acceptance cone (from the analyzer focus, `half_angle` about the
    analyzer axis, up to the analyzer front): they would shadow the electrons. Empty: none."""
    cos_max = math.cos(math.radians(half_angle))
    names = []
    for b in placed_bodies(geo, focus_ys, fixed_y)[1:]:
        p = b.surface() if isinstance(b, _PlacedSheet) else _body_surface(b)
        d = np.linalg.norm(p, axis=1)
        along = p @ -N_HAT
        inside = (along > 0) & (along <= geo.analyzer.distance) & (along >= cos_max * d)
        if inside.any() and b.body.assembly not in names:
            names.append(b.body.assembly)
    return names


def collisions(model: StageModel, m: MotorPositions, layout: SampleLayout, geo: CollisionGeometry,
               focus_ys, fixed_y: float = 0.0) -> list[str]:
    """Names of the bodies the plate is in (with the margin) at m; empty: no collision.

    focus_ys: optic focus positions along the beam (moving bodies); fixed_y: focus at the
    configuration's optics reference (fixed bodies, the OSA)."""
    boxes = _plate_obbs(model, m, layout)
    names = []
    for b in placed_bodies(geo, focus_ys, fixed_y):
        if b.body.assembly not in names and _boxes_collide(boxes, b):
            names.append(b.body.assembly)
    return names


@dataclass
class Limit:
    lo: float
    hi: float
    lo_by: str  # what sets the limit: a body (its assembly) or "travel"
    hi_by: str


def _first_hit(boxes: list[_OBB], e: np.ndarray, bodies: list, limit: float, tol: float) -> tuple[float, str]:
    """Largest free move (mm, >= 0) of the plate boxes along unit `e`, up to `limit`, and what stops it."""
    best, by = max(limit, 0.0), "travel"
    ex, ey, ez = float(e[0]), float(e[1]), float(e[2])
    for b in bodies:
        for part in b.convex_parts():
            for box in boxes:
                hit = _first_hit_pair(box, part, ex, ey, ez, best, tol)
                if hit is not None and hit < best:
                    best, by = hit, b.body.assembly
    return best, by


def motor_limits(model: StageModel, m: MotorPositions, layout: SampleLayout, geo: CollisionGeometry, focus_ys,
                 travel: dict[str, tuple[float, float]], fixed_y: float = 0.0, step: float = 0.02,
                 tol: float = 0.002) -> dict[str, Limit] | None:
    """Collision-free range of ST, SN, SZ around m (one motor moved, the others kept), within `travel`.

    None if the plate already collides at m. The optic stays at the given focus
    position(s) while the motor moves (see `collisions` for focus_ys, fixed_y).
    (`step` is accepted for backwards compatibility; exact convex Conservative Advancement does not step-sample.)
    """
    del step  # exact continuous convex sweep
    boxes = _plate_obbs(model, m, layout)
    bodies = placed_bodies(geo, focus_ys, fixed_y)
    if any(_boxes_collide(boxes, b) for b in bodies):
        return None
    out = {}
    for name, (t_lo, t_hi) in travel.items():
        x0, e = getattr(m, name), MOTOR_DIRECTIONS[name]
        up, up_by = _first_hit(boxes, e, bodies, t_hi - x0, tol)
        down, down_by = _first_hit(boxes, -e, bodies, x0 - t_lo, tol)
        out[name] = Limit(x0 - down, x0 + up, down_by, up_by)
    return out


__all__ = [
    "ACCEPTANCE_HALF_ANGLE", "ANALYZER_A1", "SAMPLING_ALLOWANCE", "SheetBody", "in_acceptance", "CollisionGeometry", "SolidBody", "DEFAULT_OPTIC_BODIES", "Limit", "MOTOR_DIRECTIONS",
    "collisions", "default_geometry", "motor_limits", "placed_bodies", "surface_points",
]
