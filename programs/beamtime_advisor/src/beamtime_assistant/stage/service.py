"""The sample stage seen by the assistant: QuickAlignment's AlignmentSession plus what the loop needs on top.

AlignmentSession (copied from ANTARES-stage-alignment) holds the plate, its samples, the registered photo and the
calibration configuration, and computes positions (bring_to_beam, rotate, centre_piezo, found_here). This module
adds, without changing it:

* names: the scan axes of the control ("S-T", "PI X", "CAP S" ...) <-> the stage motors (st, pix ...);
* `pixel_plate`: where on the plate the beam was at every pixel of a spatial scan (SPEM, focus scan);
* `reference_image`: what the plate photo (or, without one, the sample drawing) shows at given plate points,
  the reference the SPEM is compared with;
* `found_in_focus`: a target found on the beam and in focus with the optic at a measured position (the
  optic's working distance fixes where the point is along the beam: "Fine tunings by ZPS/CPS");
* `slit_azimuth` / `srn_for_azimuth`: the in-plane direction of the analyser slit on the plate, and the SRn that
  turns a crystal direction along it.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .._vendor.quickalignment.agent import AlignmentSession, APIError
from .._vendor.quickalignment.agent.common import motors_dict, motors_from, rounded
from .._vendor.quickalignment.agent.photos import read_image
from .._vendor.quickalignment.alignment.rotation import AnalyzerGeometry, plate_to_lab_dir, wrap180
from .._vendor.quickalignment.core.stage import (
    MotorPositions, StageModel, apply_found_offset, found_offset,
)

# scan axes of the control (Python Control's config/acquisition.json) -> stage motors
AXIS_TO_MOTOR = {"S-T": "st", "S-Z": "sz", "S-N": "sn", "S-Rn": "srn", "S-Rz": "srz", "PI X": "pix", "PI Y": "piy"}
MOTOR_TO_AXIS = {v: k for k, v in AXIS_TO_MOTOR.items()}
OPTIC_AXIS = {"capillary": "CAP S", "zone plate + OSA": "ZP S"}
OPTIC_AXES = ("CAP S", "ZP S")
MOTORS = ("st", "sn", "sz", "srn", "srz", "pix", "piy")


def motor_name(axis: str) -> str | None:
    """'S-T' / 'st' / 'ST' -> 'st'; an optic axis -> 'optic'; None if unknown."""
    a = str(axis).strip()
    if a in AXIS_TO_MOTOR:
        return AXIS_TO_MOTOR[a]
    if a in OPTIC_AXES or a.lower() in ("optic", "zps", "cps", "cap s", "zp s"):
        return "optic"
    low = a.lower().replace("-", "").replace(" ", "")
    return low if low in MOTORS else None


class StageService:
    """One plate on the stage (AlignmentSession) and the computations of the loop."""

    def __init__(self, configs: str, plate: str = "standard", optic: str = "capillary"):
        self.session = AlignmentSession(configs)
        self.session.start(plate, optic)
        self.geometry = AnalyzerGeometry()           # ANTARES: horizontal slit along ST
        self.targets: list[str] = []
        self.marked: dict[str, tuple[float, float]] = {}   # sample centres as marked on the photo (session load)

    # ------------------------------------------------------------------ setup
    @property
    def model(self) -> StageModel:
        return self.session.model

    @property
    def optics(self):
        """The optic reference at the photon energy in use (QuickAlignment's photon_energy.py)."""
        return self.session.optics

    def set_photon_energy(self, hv: float | None) -> dict:
        """Follow the beamline's photon energy: optic positions are then for this hv."""
        if hv is None:
            return self.session.set_photon_energy(None)
        if self.session.photon_energy is not None and abs(self.session.photon_energy - float(hv)) < 1e-6:
            return self.session._energy_info()
        return self.session.set_photon_energy(float(hv))

    @property
    def optic(self) -> str:
        return self.session.optic

    @property
    def optic_axis(self) -> str:
        return OPTIC_AXIS[self.session.optic]

    def start(self, plate: str, optic: str, configuration: str | None = None) -> dict:
        self.targets = []
        self.marked = {}
        return self.session.start(plate, optic, configuration=configuration)

    def adopt(self, layout, record, optic: str) -> None:
        """Use the plate, samples and configuration of a QuickAlignment window (the same objects: what the
        person changes there is seen here)."""
        from .._vendor.quickalignment.agent.common import optic_type
        s = self.session
        s.layout, s.record, s.optic, s.started = layout, record, optic_type(optic), True
        s.photos = {}
        self.marked = {x.name: (x.u, x.v) for x in layout.samples}

    def load_session(self, path: str) -> dict:
        """A plate prepared in QuickAlignment (File > Save): samples, devices, heights."""
        out = self.session.load_session(path, optic=self.session.optic)
        self.marked = {s.name: (s.u, s.v) for s in self.session.layout.samples}
        return out

    def sample_correction(self, name: str | None) -> tuple[float, float]:
        """How far the model has moved a sample from where it was marked (found_here corrections), plate mm."""
        s = self.session.layout.sample_of(name) if name else None
        if s is None or s.name not in self.marked:
            return 0.0, 0.0
        u0, v0 = self.marked[s.name]
        return s.u - u0, s.v - v0

    def register_photo(self, path: str, corners_px) -> dict:
        return self.session.register_photo(corners_px, path=path)

    def target_names(self) -> list[str]:
        return [t[0] for t in self.session.layout.targets()]

    def set_targets(self, names: list[str]) -> list[str]:
        known = self.target_names()
        bad = [n for n in names if n not in known]
        if bad:
            raise APIError(f"Unknown target(s) {bad}; the plate has: {known}.")
        self.targets = list(names)
        return self.targets

    def target_point(self, name: str) -> tuple[float, float, float]:
        return self.session._target(name)[1]

    def sample_of(self, name: str):
        return self.session.layout.sample_of(name)

    # ------------------------------------------------------------------ positions
    def motors(self, values: dict | None = None) -> MotorPositions:
        """MotorPositions from {"st": .., "S-T": .., ...} (unknown keys such as the optic are ignored)."""
        clean = {}
        for k, v in (values or {}).items():
            name = motor_name(k)
            if name in MOTORS and v is not None:
                clean[name] = float(v)
        return motors_from(clean, self.session._base_motors())

    def set_position(self, positions: dict) -> None:
        """The stage as it is now (read from the beamline), the optic position and the photon energy."""
        m = {k: v for k, v in positions.items() if motor_name(k) in MOTORS and v is not None}
        optic = positions.get("optic")
        if positions.get("hv"):
            self.set_photon_energy(positions["hv"])
        self.session.set_position({motor_name(k): v for k, v in m.items()}, optic)

    def bring_to_beam(self, target: str, positions: dict, correct_sn: bool = False) -> dict:
        m = motors_dict(self.motors(positions))
        if "sn" not in positions:              # no SN given: QuickAlignment uses the SN of a height check, if any
            m.pop("sn")
        return self.session.bring_to_beam(target, m, correct_sn=correct_sn)

    def beam_on(self, positions: dict) -> dict:
        return self.session.beam_on(motors_dict(self.motors(positions)), positions.get("optic"))

    # ------------------------------------------------------------------ spatial scans -> plate
    def pixel_motors(self, base: dict, x_axis: str, xs, y_axis: str, ys) -> list[list[MotorPositions]]:
        """Stage positions at every pixel of a raster (other motors as in `base`)."""
        m0 = self.motors(base)
        xn, yn = motor_name(x_axis), motor_name(y_axis)
        out = []
        for x in xs:
            row = []
            for y in ys:
                m = replace(m0)
                if xn in MOTORS:
                    setattr(m, xn, float(x))
                if yn in MOTORS:
                    setattr(m, yn, float(y))
                row.append(m)
            out.append(row)
        return out

    def pixel_plate(self, base: dict, x_axis: str, xs, y_axis: str, ys, w: float) -> np.ndarray:
        """(nx, ny, 2) plate (u, v) mm where the beam crosses the plane at plate height w at every pixel."""
        model = self.model
        grid = self.pixel_motors(base, x_axis, xs, y_axis, ys)
        out = np.full((len(xs), len(ys), 2), np.nan)
        for i, row in enumerate(grid):
            for j, m in enumerate(row):
                hit = model.beam_hit(m, w)
                if hit is not None:
                    u, v, _ = model.lab_to_plate(m, hit)
                    out[i, j] = (u, v)
        return out

    def scan_position_of(self, base: dict, x_axis: str, xs, y_axis: str, ys, w: float, uv) -> dict:
        """The raster coordinates (x, y) at which plate point uv (height w) is on the beam: the plate map of a
        raster is affine in its two axes, so a least-squares affine fit is exact (up to rounding)."""
        uvs = self.pixel_plate(base, x_axis, xs, y_axis, ys, w)
        X, Y = np.meshgrid(np.asarray(xs, float), np.asarray(ys, float), indexing="ij")
        A = np.column_stack([X.ravel(), Y.ravel(), np.ones(X.size)])
        ok = np.isfinite(uvs[..., 0].ravel())
        cu = np.linalg.lstsq(A[ok], uvs[..., 0].ravel()[ok], rcond=None)[0]
        cv = np.linalg.lstsq(A[ok], uvs[..., 1].ravel()[ok], rcond=None)[0]
        M = np.array([[cu[0], cu[1]], [cv[0], cv[1]]])
        if abs(np.linalg.det(M)) < 1e-15:
            raise APIError("The scan axes do not move the beam across the plate (degenerate raster).")
        xy = np.linalg.solve(M, np.asarray(uv, float) - np.array([cu[2], cv[2]]))
        return {x_axis: float(xy[0]), y_axis: float(xy[1])}

    # ------------------------------------------------------------------ the reference image
    def has_photo(self) -> bool:
        return any(p.kind == "plate" for p in self.session.photos.values())

    def reference_image(self, uv: np.ndarray, w: float, source: str = "auto",
                        sample: str | None = None) -> tuple[np.ndarray, str]:
        """Reference brightness at plate points uv (..., 2): the registered plate photo (grey, 0..1) when there is
        one ("photo"), else the drawing of the samples ("layout": 1 on a sample, 0.4 on the plate surface, 0 off
        it). Returns (values with the shape of uv[..., 0], source used).

        The photo is where the samples were marked; the model may have moved `sample` since (found_here: its
        x, and the beam crossing a surface whose height is not exact). The photo is moved with it, so that the
        photo and the model's sample agree and repeated corrections converge instead of adding up."""
        if source in ("auto", "photo") and self.has_photo():
            cu, cv = self.sample_correction(sample)
            uv = uv - np.array([cu, cv])
            photo = self.session._photo(None, "plate")
            if photo.rgb is None and photo.path:
                photo.rgb = read_image(photo.path)
            if photo.rgb is not None:
                grey = photo.rgb.astype(float).mean(axis=2) / 255.0
                px = photo.pixels(uv.reshape(-1, 2), w)
                from ..analysis.imaging import bilinear
                vals = bilinear(grey, px[:, 1], px[:, 0])      # rows = y, cols = x
                return vals.reshape(uv.shape[:-1]), "photo"
            if source == "photo":
                raise APIError("The registered photo has no image file: register it again with its path.")
        layout = self.session.layout
        u, v = uv[..., 0], uv[..., 1]
        out = np.zeros(u.shape)
        r0, s0, r1, s1 = layout.plate.riser_bounds()
        out[(u >= r0) & (u <= r1) & (v >= s0) & (v <= s1)] = 0.4
        for s in layout.samples:
            a0, b0, a1, b1 = s.bounds()
            inside = (u >= a0) & (u <= a1) & (v >= b0) & (v <= b1)
            out[inside] = 1.0
            for d in s.devices:
                du, dv = d.position(s)
                out[(np.abs(u - du) <= d.length / 2) & (np.abs(v - dv) <= d.width / 2)] = 0.7
        return out, "layout"

    # ------------------------------------------------------------------ corrections
    def found_on_beam(self, target: str, positions: dict, apply: bool = True) -> dict:
        """The target is on the beam at these positions, SN not checked (H kept): x, y (plate offset) corrected."""
        m = motors_dict(self.motors(positions))
        return self.session.found_here(target, m, apply=apply, at_focus=False)

    def found_in_focus(self, target: str, positions: dict, optic_position: float, apply: bool = True) -> dict:
        """The target is on the beam AND in focus with the optic at `optic_position`: the optic's working distance
        says where the point is along the beam, so x, y and the height H all follow (Fine tunings by ZPS/CPS)."""
        s = self.session
        label, (u, v, w) = s._target(target)
        sample = s.layout.sample_of(label)
        m = self.motors(positions)
        y = self.optics.focus_for_position(self.model, float(optic_position))
        du, dv, dw = found_offset(self.model, m, u, v, w, y)
        out = {"target": label, "stage": motors_dict(m), "optic_position": rounded(float(optic_position)),
               "focus_along_beam_mm": rounded(y), "shift_mm": rounded({"dx": du, "dy": dv, "dH": dw})}
        if apply:
            apply_found_offset(self.model.config, s.layout, sample, du, dv, dw)
            s.motors, s.optic_position = m, float(optic_position)
            out["applied"] = f"plate offset {s.layout.plate_offset_v:+.4f} mm; {sample.name} x / H corrected"
        return out

    def focus_at_point(self, sample: str, positions: dict, optic_position: float, apply: bool = True) -> dict:
        """A point of `sample` (whatever it is) was on the beam AND in focus at these positions with the optic at
        `optic_position` (a focus scan across an edge of the sample). The optic's working distance says where the
        surface is along the beam: its height H follows, and its x, y move with it so that the point the model puts
        on the beam there stays the one that was seen (the SPEM match is kept)."""
        from .._vendor.quickalignment.core.stage import Y_HAT
        s = self.session
        smp = s.layout.sample_of(sample)
        if smp is None:
            raise APIError(f"No sample {sample!r}")
        m = self.motors(positions)
        w = s.layout.plate.total_thickness + smp.height
        hit = self.model.beam_hit(m, w)
        if hit is None:
            raise APIError("The beam runs along the sample surface at these angles.")
        u, v, _ = self.model.lab_to_plate(m, hit)
        y = self.optics.focus_for_position(self.model, float(optic_position))
        pu, pv, pw = self.model.lab_to_plate(m, y * Y_HAT)
        du, dv, dw = float(pu - u), float(pv - v), float(pw - w)
        out = {"sample": smp.name, "optic_position": rounded(float(optic_position)),
               "shift_mm": rounded({"dx": du, "dy": dv, "dH": dw}), "height_mm": rounded(smp.height + dw)}
        if apply:
            apply_found_offset(self.model.config, s.layout, smp, du, dv, dw)
            out["applied"] = f"{smp.name}: H {smp.height:.4f} mm, x / y moved with it"
        return out

    # ------------------------------------------------------------------ in-plane orientation
    def slit_azimuth(self, srn: float, srz: float) -> float:
        """In-plane angle (deg, from plate +u towards +v, 0..180) of the analyser slit projected on the plate."""
        a, s, p = self.geometry.axes()
        d = plate_to_lab_dir(self.model, srn, srz).T @ s
        return float(math.degrees(math.atan2(d[1], d[0])) % 180.0)

    def srn_for_azimuth(self, direction_deg: float, positions: dict, period: float = 180.0) -> list[dict]:
        """SRn values (nearest first) that put the plate-frame in-plane direction `direction_deg` along the slit,
        SRz kept. The crystal repeats every `period` degrees (60 for a hexagonal axis family, 90 for a square one),
        so every equivalent turn is offered. Each value is refined on the model (the projected slit is not exactly
        linear in SRn when SRz is not 0)."""
        m = self.motors(positions)

        def line(x):                                   # a line angle difference, -90 .. 90
            return (x + 90.0) % 180.0 - 90.0

        now = self.slit_azimuth(m.srn, m.srz)
        sense = 1.0 if line(self.slit_azimuth(m.srn + 1.0, m.srz) - now) > 0 else -1.0
        out = []
        for k in range(-6, 7):
            d = wrap180(sense * line(direction_deg + k * period - now) + 0.0) if k == 0 else \
                wrap180(sense * (line(direction_deg - now) + k * period))
            srn = m.srn + d
            for _ in range(4):                         # Newton on the model
                err = line(direction_deg - self.slit_azimuth(srn, m.srz))
                srn += sense * err
                if abs(err) < 1e-6:
                    break
            d = srn - m.srn
            if not any(abs(o["srn"] - srn) < 1e-3 for o in out):
                out.append({"srn": round(srn, 3), "delta_srn": round(d, 3)})
        out.sort(key=lambda o: abs(o["delta_srn"]))
        lo, hi = 60.0, 180.0                          # QuickAlignment's usable SRn range (120 +- 60)
        return [dict(o, in_usable_range=lo <= o["srn"] <= hi) for o in out[:6]]

    def rotate(self, srn: float, srz: float | None, positions: dict, optic_position: float | None) -> dict:
        m = motors_dict(self.motors(positions))
        return self.session.rotate(srn, srz, motors=m, measured_optic=optic_position)

    def centre_piezo(self, positions: dict, optic_position: float | None) -> dict:
        return self.session.centre_piezo(motors_dict(self.motors(positions)), optic_position)

    #: True with the macro mirror (Current optics): ZP, OSA and capillary parked, no optic body near the sample
    no_optic = False

    def collision_check(self, positions: dict, optic_position: float | None) -> dict:
        if not self.no_optic:
            return self.session.collision_check(motors_dict(self.motors(positions)), optic_position)
        # no optic (macro mirror): the plate against the analyser only, as Data acquisition's check
        # (Python Control's acquisition/preflight.py, optic "None"); QuickAlignment's own code, without optic bodies
        import dataclasses
        from .._vendor.quickalignment.core.collision import collisions
        s = self.session
        m = self.motors(positions)
        geo = dataclasses.replace(s.record.collision_geometry(), optics=())
        y = s.optics.reference_y(s.model)
        return {"stage": motors_dict(m), "optic_position": None, "no_optic": True,
                "collision": collisions(s.model, m, s.layout, geo, [y], y)}

    def summary(self) -> dict:
        s = self.session
        return {"plate": s.layout.plate.name, "optic": s.optic, "configuration": s.record.label,
                "plate_offset_mm": rounded(s.layout.plate_offset_v, 4),
                "samples": [t for t in self.target_names()], "targets": list(self.targets),
                "photo": self.has_photo()}
