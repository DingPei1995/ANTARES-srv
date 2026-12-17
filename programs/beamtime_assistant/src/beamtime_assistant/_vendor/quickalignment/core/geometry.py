"""Sample plate geometry and sample layout for the ANTARES sample stage.

Plate frame (u, v), in mm, fixed to the back plate (identical for all plate
types), front view (sample side) with the tab up:

* origin: centre of the 18 x 15.5 mm back plate
* +u: to the right (at SRn = 120, SRz = 0: the direction +ST and PIX 0 -> 300
  move the plate)
* +v: up (likewise for +SZ; PIY 0 -> 300 moves the plate DOWN, checked at the
  beamline 2026-11-14)

Heights w are measured along the plate normal, from the back face towards
the sample surface.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .fileio import read_json, write_json

Point = tuple[float, float]


Rect = tuple[float, float, float, float]  # (u_min, v_min, u_max, v_max)


@dataclass(frozen=True)
class PlateGeometry:
    """Sample plate geometry. Defaults: standard Ta plate, height 5.0 mm
    (SOLEIL drawing "Plaquette avec rehausse")."""

    key: str = "standard"
    name: str = "Standard Ta plate (height 5.0 mm)"
    width: float = 18.0
    height: float = 15.5
    riser_width: float = 11.0
    riser_length: float | None = None  # riser extent along v (None: full plate height)
    riser_center_v: float = 0.0  # riser centre along v, used with riser_length
    base_thickness: float = 1.1
    total_thickness: float = 5.0
    neck_width: float = 1.8
    neck_height: float = 2.0
    tab_width: float = 4.0
    tab_height: float = 4.0
    chamfer_height: float = 2.0
    chamfer_width: float = 0.5
    # lower edge of the sample area on the riser (None: plate bottom)
    sample_area_bottom: float | None = None
    # electrical contact block below the sample area: rect and top height w
    contact_block: Rect | None = None
    contact_block_top: float = 0.0
    contact_pads: tuple[Rect, ...] = ()
    screws: tuple[tuple[float, float], ...] = ()  # (u, v) centres
    screw_diameter: float = 2.0
    screw_top: float = 0.0

    @property
    def riser_thickness(self) -> float:
        return self.total_thickness - self.base_thickness

    def outline(self) -> list[Point]:
        """Plate body + tab outline in plate coordinates, counter-clockwise."""
        w, h = self.width / 2, self.height / 2
        nw, tw = self.neck_width / 2, self.tab_width / 2
        neck_top = h + self.neck_height
        tab_top = neck_top + self.tab_height
        return [
            (-w, h),
            (-w, -h + self.chamfer_height),
            (-w + self.chamfer_width, -h),
            (w - self.chamfer_width, -h),
            (w, -h + self.chamfer_height),
            (w, h),
            (nw, h),
            (nw, neck_top),
            (tw, neck_top),
            (tw, tab_top),
            (-tw, tab_top),
            (-tw, neck_top),
            (-nw, neck_top),
            (-nw, h),
        ]

    def riser_bounds(self) -> Rect:
        """(u_min, v_min, u_max, v_max) of the sample area on the riser top face."""
        if self.riser_length is not None:
            c, h = self.riser_center_v, self.riser_length / 2
            return (-self.riser_width / 2, c - h, self.riser_width / 2, c + h)
        bottom = -self.height / 2 if self.sample_area_bottom is None else self.sample_area_bottom
        return (-self.riser_width / 2, bottom, self.riser_width / 2, self.height / 2)

    def lowest_v(self) -> float:
        bottom = -self.height / 2
        return min(bottom, self.contact_block[1]) if self.contact_block else bottom


STANDARD_PLATE = PlateGeometry()

# Gating plate (drawing "Assemblage V7"): same Ta plate and riser, but only the
# upper 10.5 mm of the riser is free for samples; below it a 6 mm contact block
# with 3 gold pads and 4 clamping screws, reaching 1 mm below the plate.
GATING_PLATE = PlateGeometry(
    key="gating",
    name="Gating plate (contact block, 3 pads, 4 screws)",
    sample_area_bottom=-2.75,
    contact_block=(-5.5, -8.75, 5.5, -2.75),
    contact_block_top=5.2,
    contact_pads=((-3.55, -4.65, -2.45, -2.75), (-0.55, -4.65, 0.55, -2.75), (2.45, -4.65, 3.55, -2.75)),
    screws=((-4.5, -6.3), (-1.5, -6.3), (1.5, -6.3), (4.5, -6.3)),
    screw_diameter=2.0,
    screw_top=6.0,
)

PLATES = {p.key: p for p in (STANDARD_PLATE, GATING_PLATE)}

# How much higher (+v, mm) each plate sits in the sample holder than the standard plate, at the same motor positions.
# The gating plate's ceramic contact block reaches 1 mm below the plate bottom (v -8.75 against -7.75) and rests on
# the pin of the holder; 1.0 mm higher from the drawing (2026-11-18), but the pin springs back: measured 2026-11-19
# (device on the standard plate found with the zone plate against the gating-plate configurations of 2026-11-15 / -17)
# the gating plate sat only +0.014 / +0.077 mm higher, within the photo and seating scatter, so 0 (user, 2026-11-19).
# A configuration fitted with one plate needs this SZ shift for another (stage.config_for_plate).
# Custom plates sit like the standard one.
PLATE_SEAT_V = {"standard": 0.0, "gating": 0.0}


def plate_seat_v(key: str | None) -> float:
    return PLATE_SEAT_V.get(key or "standard", 0.0)

# SN_f always refers to the riser top of the standard plate (w = 5.0), whatever plate is mounted
SN_REFERENCE_W = STANDARD_PLATE.total_thickness


# Lowest block top of a custom plate (mm above the back face). The sample holder stands out below the plate; a lower
# block brings it closer to the OSA / capillary when the sample surface is in the analyzer focal plane. Checked on the
# anti-collision model of the stage and optics (2026-11-18; block 11 x 15.5 mm, bare block top in focus at its centre
# and corners, SRn 100-140, SRz 0 to -25, zone plate + OSA and capillary, margin 0.1 mm): 3.5 and 4.0 mm let the
# holder touch the OSA with the lower block corner on the beam at SRn 120, SRz 0; 4.5 mm is free, closest 0.19 mm
# (holder / OSA). Was 5.0 (beamline decision 2026-11-17).
CUSTOM_MIN_HEIGHT = 4.5


def custom_plate(length: float, width: float, height: float, center_y: float = 0.0) -> PlateGeometry:
    """User plate: the standard back plate without its raised part, carrying a
    block of `length` (along u, centred left-right) x `width` (along v, centred
    at v = `center_y`), whose top face is `height` mm above the back face of
    the plate (standard plate: 5.0; at least CUSTOM_MIN_HEIGHT)."""
    base = STANDARD_PLATE
    eps = 1e-9
    if not (0 < length <= base.width + eps and 0 < width and abs(center_y) + width / 2 <= base.height / 2 + eps):
        raise ValueError(f"The block must fit on the {base.width:g} × {base.height:g} mm back plate.")
    if height < CUSTOM_MIN_HEIGHT - eps:
        raise ValueError(f"The block top must be at least {CUSTOM_MIN_HEIGHT:g} mm above the back face of the plate "
                         "(standard riser: 5.0): the sample holder stands out below the plate.")
    return PlateGeometry(
        key="custom",
        name=f"Custom plate ({length:g} × {width:g} mm at y = {center_y:g}, height {height:g} mm)",
        riser_width=length,
        riser_length=width,
        riser_center_v=center_y,
        total_thickness=height,
    )


def custom_plate_params(plate: PlateGeometry) -> dict:
    u0, v0, u1, v1 = plate.riser_bounds()
    return {"length": u1 - u0, "width": v1 - v0, "height": plate.total_thickness, "center_y": (v0 + v1) / 2}


X_EDGES = ("left", "right")
Y_EDGES = ("bottom", "top")


@dataclass
class Device:
    """A small device on a substrate, located from two substrate edges.

    Edges are named in the plate front view with the tab up: dx is the
    distance from the chosen left/right edge, dy from the chosen bottom/top
    edge, both to the device centre. length/width are only for display.
    """

    name: str
    x_edge: str = "left"
    dx: float = 0.0
    y_edge: str = "bottom"
    dy: float = 0.0
    length: float = 0.2
    width: float = 0.2

    def position(self, substrate: Sample) -> Point:
        u0, v0, u1, v1 = substrate.bounds()
        u = u0 + self.dx if self.x_edge == "left" else u1 - self.dx
        v = v0 + self.dy if self.y_edge == "bottom" else v1 - self.dy
        return u, v

    def set_position(self, substrate: Sample, u: float, v: float) -> None:
        """Update dx, dy (keeping the chosen edges) so the centre is at (u, v)."""
        u0, v0, u1, v1 = substrate.bounds()
        self.dx = u - u0 if self.x_edge == "left" else u1 - u
        self.dy = v - v0 if self.y_edge == "bottom" else v1 - v


@dataclass
class Sample:
    """A rectangular sample on the riser face.

    (u, v) is the sample centre in the plate frame; length runs along u,
    width along v, height along the plate normal (out of the plate surface).
    """

    name: str
    u: float = 0.0
    v: float = 0.0
    length: float = 2.0
    width: float = 2.0
    height: float = 0.5
    devices: list[Device] = field(default_factory=list)
    # SN read when the sample top surface was on the camera reference line (analyzer focal plane) at SRn ref,
    # SRz 0 (height check, by eye); `height` follows from it. None: not checked.
    sn_checked: float | None = None

    @property
    def kind(self) -> str:
        return "substrate" if self.devices else "sample"

    def bounds(self) -> tuple[float, float, float, float]:
        return (
            self.u - self.length / 2,
            self.v - self.width / 2,
            self.u + self.length / 2,
            self.v + self.width / 2,
        )

    def surface_height(self, plate: PlateGeometry) -> float:
        """Distance from the plate back face to the sample surface (5.0 + H)."""
        return plate.total_thickness + self.height

    def overlaps(self, other: Sample) -> bool:
        a, b = self.bounds(), other.bounds()
        return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


Box = tuple[float, float, float, float, float, float, str]  # (u0, v0, u1, v1, w0, w1, kind)


@dataclass
class SampleLayout:
    plate: PlateGeometry = field(default_factory=PlateGeometry)
    samples: list[Sample] = field(default_factory=list)
    # How much higher (mm, along +v) this plate sits in the holder than the configuration expects for its type:
    # the plate does not always go in at the same height (0-2 mm in SZ). Set by "found here" (the SZ offset of a
    # found sample); shifts SZ0 / the SRn axis for all samples, the plate drawing and the samples stay.
    plate_offset_v: float = 0.0

    def warnings(self, sample: Sample) -> list[str]:
        """Problems with one sample's placement (empty list if it is fine)."""
        out = []
        u0, v0, u1, v1 = sample.bounds()
        r0, s0, r1, s1 = self.plate.riser_bounds()
        if not (u0 < r1 and r0 < u1 and v0 < s1 and s0 < v1):
            out.append("outside sample area")  # not on the riser at all
        if sample.length <= 0 or sample.width <= 0 or sample.height < 0:
            out.append("invalid size")
        for other in self.samples:
            if other is not sample and sample.overlaps(other):
                out.append(f"overlaps {other.name}")
        return out

    def notes(self, sample: Sample) -> list[str]:
        """Remarks that are no placement problem: a substrate larger than the sample area (riser) hangs past its
        edge, as a wafer often does. Only what lies on the riser can be measured there."""
        u0, v0, u1, v1 = sample.bounds()
        r0, s0, r1, s1 = self.plate.riser_bounds()
        eps = 1e-9
        past = u0 < r0 - eps or v0 < s0 - eps or u1 > r1 + eps or v1 > s1 + eps
        if past and not self.warnings(sample).count("outside sample area"):
            return ["extends past the sample area edge"]
        return []

    def device_warnings(self, sample: Sample, device: Device) -> list[str]:
        out = []
        if device.x_edge not in X_EDGES or device.y_edge not in Y_EDGES:
            out.append("invalid edge")
        u, v = device.position(sample)
        u0, v0, u1, v1 = sample.bounds()
        if not (u0 <= u <= u1 and v0 <= v <= v1):
            out.append("outside substrate")
        return out

    def boxes(self) -> list[Box]:
        """The solid parts as boxes (u0, v0, u1, v1, w0, w1, kind): plate, tab, riser, contact block,
        screws (as squares) and samples; kind is one of base, riser, block, screw, sample."""
        p = self.plate
        w, h = p.width / 2, p.height / 2
        r0, s0, r1, s1 = p.riser_bounds()
        out = [
            (-w, -h, w, h, 0.0, p.base_thickness, "base"),
            (-p.tab_width / 2, h, p.tab_width / 2, h + p.neck_height + p.tab_height, 0.0, p.base_thickness, "base"),
            (r0, s0, r1, s1, p.base_thickness, p.total_thickness, "riser"),
        ]
        if p.contact_block:
            b0, c0, b1, c1 = p.contact_block
            out.append((b0, c0, b1, c1, 0.0, p.contact_block_top, "block"))
            r = p.screw_diameter / 2
            out += [(u - r, v - r, u + r, v + r, p.contact_block_top, p.screw_top, "screw") for u, v in p.screws]
        for s in self.samples:
            u0, v0, u1, v1 = s.bounds()
            out.append((u0, v0, u1, v1, p.total_thickness, p.total_thickness + s.height, "sample"))
        return out

    def targets(self) -> list[tuple[str, float, float, float]]:
        """All selectable targets: (label, u, v, sample height H); a substrate is represented by its devices."""
        out = []
        for s in self.samples:
            if not s.devices:
                out.append((s.name, s.u, s.v, s.height))
            for d in s.devices:
                u, v = d.position(s)
                out.append((f"{s.name}/{d.name}", u, v, s.height))
        return out

    def sample_of(self, label: str) -> Sample | None:
        """The sample of a target label ("sample" or "sample/device")."""
        name = label.split("/")[0]
        return next((s for s in self.samples if s.name == name), None)

    def unique_device_name(self, prefix: str = "D") -> str:
        names = {d.name for s in self.samples for d in s.devices}
        i = 1
        while f"{prefix}{i}" in names:
            i += 1
        return f"{prefix}{i}"

    def unique_name(self, prefix: str = "S") -> str:
        names = {s.name for s in self.samples}
        i = 1
        while f"{prefix}{i}" in names:
            i += 1
        return f"{prefix}{i}"

    def to_dict(self) -> dict:
        return {
            "frame": "plate frame, front view with the tab up: origin = centre of the back plate, "
            "+u right, +v up, mm; at SRn=120, SRz=0 a point comes onto the beam at ST = ST0 - u, SZ = SZ0 - v, "
            "SN = SN_f + H",
            "plate_type": self.plate.key,
            **({"custom_plate": custom_plate_params(self.plate)} if self.plate.key == "custom" else {}),
            "plate_offset_v": self.plate_offset_v,
            "samples": [asdict(s) for s in self.samples],
        }

    @classmethod
    def from_dict(cls, data: dict) -> SampleLayout:
        """Layout from a file's dictionary; unknown keys are ignored, wrong values raise ValueError."""
        if not isinstance(data, dict):
            raise ValueError("Not a layout: expected a JSON object.")
        if data.get("plate_type") == "custom" and "custom_plate" in data:
            params = data["custom_plate"]
            if not isinstance(params, dict):
                raise ValueError("custom_plate: expected a JSON object.")
            plate = custom_plate(**_typed(params, {"length": float, "width": float, "height": float,
                                                    "center_y": float}, "custom_plate"))
        else:
            plate = PLATES.get(data.get("plate_type", "standard"), STANDARD_PLATE)
        samples = []
        for raw in data.get("samples", []):
            if not isinstance(raw, dict):
                raise ValueError("samples: every sample must be a JSON object.")
            devices = []
            for d in raw.get("devices", []) or []:
                if not isinstance(d, dict):
                    raise ValueError(f"{raw.get('name', '?')}: every device must be a JSON object.")
                dev = Device(**_typed(d, _FIELD_TYPES[Device], "device"))
                if dev.x_edge not in X_EDGES or dev.y_edge not in Y_EDGES:
                    raise ValueError(f"device {dev.name}: edges must be {X_EDGES} and {Y_EDGES}.")
                devices.append(dev)
            samples.append(Sample(**_typed(raw, _FIELD_TYPES[Sample], "sample"), devices=devices))
        offset = _typed(data, {"plate_offset_v": float}, "layout").get("plate_offset_v", 0.0)
        return cls(plate=plate, samples=samples, plate_offset_v=offset)

    def save(self, path: str | Path) -> None:
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> SampleLayout:
        return cls.from_dict(read_json(path))


_FIELD_TYPES = {
    Device: {"name": str, "x_edge": str, "dx": float, "y_edge": str, "dy": float, "length": float, "width": float},
    Sample: {"name": str, "u": float, "v": float, "length": float, "width": float, "height": float,
             "sn_checked": float},
}


def _typed(raw: dict, types: dict, what: str) -> dict:
    """The known keys of raw, converted to their types (numbers must be finite)."""
    out = {}
    for key, kind in types.items():
        if key not in raw or raw[key] is None:  # None: not set (optional values)
            continue
        value = raw[key]
        try:
            if kind is float:
                if isinstance(value, bool):
                    raise TypeError
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError
            else:
                value = str(value)
        except (TypeError, ValueError):
            raise ValueError(f"{what} {raw.get('name', '')}: {key} = {value!r} is not a valid value.") from None
        out[key] = value
    if "name" in types and "name" not in out:
        raise ValueError(f"A {what} has no name.")
    return out
