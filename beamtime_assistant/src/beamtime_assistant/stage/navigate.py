"""From a point or a direction picked on the data to the next motor positions (no motion: numbers to show).

* `spem_goto`: a point picked on a SPEM image -> the stage that puts it on the beam with the piezo centred
  (PIX = PIY = 150 µm) and the optic (ZPS / CPS) in focus on it. From a piezo image (PIX / PIY): QuickAlignment's
  Centre the piezo (SN kept, ST / SZ take over the piezo offset, the optic refocuses; or ST / SN / SZ all move and
  the optic stays). From a coarse image (S-T / S-Z): that ST / SZ, and the optic for focus there.
* `map_direction`: a direction drawn on a map (two points, deflector x slit angle) -> the SRn that turns it along
  the analyser slit (or across it), SRz kept, and the positions after the turn keeping the measured point on the
  beam (QuickAlignment's rotate: SN kept or SN corrected).
* `map_point_to_centre`: a point of a map -> SRn and SRz that bring that emission direction to the lens axis
  (normal emission at the slit centre), and the positions after the turn; also "SRz only" (SRn kept, the point at
  the slit centre, the deflector angle that then shows it: the stage has no tilt about the horizontal axis, so a
  point away from the slit needs SRn).

Every result lists the positions as (value in the file -> new value), with what QuickAlignment says about range,
collisions and the distance from the analyser focus. The motors of the file are where the stage was when it was
measured (Python Control's result files: before the scan; NeXus: as recorded).
"""
pass  # (from __future__ import annotations: Python 3.7+)

import math

import numpy as np

from .._vendor.quickalignment.alignment.rotation import analyzer_angles, emission_in_plate, plate_to_lab_dir, to_center
from .._vendor.quickalignment.agent.common import motors_dict, rounded
from ..analysis.symmetry import WORK_FUNCTION, fermi_level, plate_k
from ..data.dataset import Dataset
from .service import MOTORS, motor_name

LABELS = {"st": "ST", "sz": "SZ", "sn": "SN", "srn": "SRn", "srz": "SRz", "pix": "PIX", "piy": "PIY",
          "optic": "optic"}


class NavigationError(ValueError):
    pass


def _file_motors(d: 'Dataset') -> 'dict':
    m = {k: float(v) for k, v in d.motors.items() if v is not None and (k in MOTORS or k in ("optic", "hv"))}
    missing = [k for k in MOTORS if k not in m]
    if missing:
        raise NavigationError(f"{d.name}: the file does not say where {', '.join(LABELS[k] for k in missing)} were; "
                              "the next positions cannot be computed.")
    return m


def _table(before: 'dict', after: 'dict') -> 'list[dict]':
    rows = []
    for k in list(MOTORS) + ["optic"]:
        if k in after and after[k] is not None:
            b = before.get(k)
            rows.append({"motor": LABELS[k], "file": None if b is None else round(float(b), 4),
                         "new": round(float(after[k]), 4),
                         "change": None if b is None else round(float(after[k]) - float(b), 4)})
    return rows


def spem_goto(stage, d: 'Dataset', x: 'float', y: 'float') -> 'dict':
    """The point at raster coordinates (x on d.x_axis, y on d.y_axis) of a SPEM image."""
    if d.kind not in ("spem",):
        raise NavigationError("Pick the point on a SPEM image.")
    base = _file_motors(d)
    seen = dict(base)
    for axis, value in ((d.x_axis, x), (d.y_axis, y)):
        key = motor_name(axis)
        if key in MOTORS:
            seen[key] = float(value)
    optic = base.get("optic")
    if optic is not None and base.get("hv"):
        stage.set_photon_energy(base["hv"])
    pi = stage.model.config.pi_center
    out = {"from": "SPEM", "file": d.name, "picked": {d.x_axis: round(float(x), 4), d.y_axis: round(float(y), 4)},
           "seen_at": {LABELS[k]: round(v, 4) for k, v in seen.items() if k in LABELS}}
    if abs(seen["pix"] - pi) > 1e-6 or abs(seen["piy"] - pi) > 1e-6:
        r = stage.centre_piezo(seen, optic)
        new = dict(r["stage"], optic=r["optic_position"])
        same = dict(r["same_point_optic_unchanged"], optic=optic)
        out.update(recommended="sn_kept", how="piezo centred, SN kept: ST / SZ take over the piezo offset, the "
                                              "point slides along the beam and the optic refocuses on it",
                   positions=_table(base, new), alternative={"how": "piezo centred, ST / SN / SZ move: the point "
                                                                    "stays where it was, the optic stays",
                                                             "positions": _table(base, same)},
                   moves_along_beam_um=r["moves_along_beam_um"], out_of_range=r["out_of_range"],
                   collisions=r["collisions"])
    else:
        r = stage.beam_on(seen)
        new = dict(seen, optic=r.get("optic_position_for_focus"))
        out.update(recommended="as_seen", how="the stage of that pixel (piezo already centred), the optic for focus "
                                              "on the surface the beam lands on",
                   positions=_table(base, new), beam_lands_on=r.get("beam_lands_on"),
                   out_of_range=stage.collision_check(seen, new["optic"]).get("out_of_range", []),
                   collisions=stage.collision_check(seen, new["optic"]).get("collision", []))
    out["target_positions"] = {k: v for k, v in new.items() if k in MOTORS or k == "optic"}
    return out


def _angles_to_k(stage, d: 'Dataset', theta: 'float', phi: 'float') -> 'np.ndarray':
    ek = _kinetic(d)
    return plate_k(stage, d.motors, np.array([theta]), np.array([phi]), ek)[0, 0]


def _kinetic(d: 'Dataset') -> 'float':
    if d.energies is not None and d.cube is not None:
        try:
            return fermi_level(np.asarray(d.energies), d.cube)
        except Exception:                                   # noqa: BLE001
            pass
    hv = d.motors.get("hv") or 100.0
    return float(hv) - WORK_FUNCTION


def _rotation(stage, base: 'dict', srn: 'float', srz: 'float | None') -> 'dict':
    optic = base.get("optic")
    r = stage.rotate(srn, srz, base, optic)
    rec = r["recommended"]
    out = {"recommended": rec, "why": r.get("why")}
    for key in ("sn_kept", "sn_corrected"):
        v = r[key]
        new = dict(v["stage"], optic=v.get("optic_position"))
        out[key] = {"positions": _table(base, new), "distance_from_analyzer_focus_um":
                    v.get("distance_from_analyzer_focus_um"), "out_of_range": v.get("out_of_range"),
                    "collisions": v.get("collisions")}
    best = r[rec]
    out["target_positions"] = dict(best["stage"], optic=best.get("optic_position"))
    return out


def map_direction(stage, d: 'Dataset', p1, p2, across: 'bool' = False) -> 'dict':
    """A direction drawn on a map from p1 to p2, each (deflector angle, slit angle) in degrees."""
    if d.kind not in ("map", "cut"):
        raise NavigationError("Draw the direction on a map.")
    base = _file_motors(d)
    if base.get("hv"):
        stage.set_photon_energy(base["hv"])
    k1, k2 = _angles_to_k(stage, d, *p1), _angles_to_k(stage, d, *p2)
    dk = k2 - k1
    if float(np.hypot(*dk)) < 1e-6:
        raise NavigationError("The two points are the same: draw a line.")
    angle = math.degrees(math.atan2(dk[1], dk[0])) % 180.0
    want = (angle + (90.0 if across else 0.0)) % 180.0
    options = stage.srn_for_azimuth(want, base, period=180.0)
    usable = [o for o in options if o["in_usable_range"]] or options
    srn = usable[0]["srn"]
    slit_now = stage.slit_azimuth(base["srn"], base["srz"])
    out = {"from": "map direction", "file": d.name, "direction_plate_deg": round(angle, 2),
           "slit_now_plate_deg": round(slit_now, 2), "goal": "across the slit" if across else "along the slit",
           "srn_options": options[:4], "srn": srn, "srz": base["srz"],
           "delta_srn": round(srn - base["srn"], 3)}
    out.update(_rotation(stage, base, srn, None))
    return out


def map_point_to_centre(stage, d: 'Dataset', theta: 'float', phi: 'float') -> 'dict':
    """A point of a map (deflector angle theta, slit angle phi, degrees) to the lens axis: SRn and SRz."""
    base = _file_motors(d)
    if base.get("hv"):
        stage.set_photon_energy(base["hv"])
    m = stage.motors(base)
    cands = to_center(stage.model, stage.geometry, m, float(theta), float(phi))
    if not cands:
        raise NavigationError("No SRn / SRz brings that direction to the lens axis.")
    c = cands[0]
    # the usual way: SRn kept, SRz brings the point to the slit centre (slit angle 0), the deflector takes the rest
    d_plate = emission_in_plate(stage.model, stage.geometry, m, float(theta), float(phi))

    def angles(srz):
        return analyzer_angles(stage.geometry, plate_to_lab_dir(stage.model, m.srn, srz) @ d_plate)
    srz = m.srz
    for _ in range(30):                                   # secant on the slit angle
        f0 = angles(srz)[1]
        f1 = angles(srz + 0.01)[1]
        if abs(f1 - f0) < 1e-12:
            break
        step = f0 * 0.01 / (f0 - f1)
        srz += step
        if abs(step) < 1e-7:
            break
    th_new, ph_new = angles(srz)
    srz_only = {"srn": round(m.srn, 3), "srz": round(srz, 3), "delta_srz": round(srz - m.srz, 3),
                "deflector_then_deg": round(th_new, 3), "slit_angle_then_deg": round(ph_new, 4),
                "how": "SRn kept; SRz puts the point at the slit centre; set the deflector (DeflX) to "
                       f"{th_new:.3f} deg to see it at the lens axis"}
    srz_only.update(_rotation(stage, base, m.srn, srz))
    out = {"from": "map point", "srz_only": srz_only, "file": d.name, "picked_deg": {"deflector": round(float(theta), 3),
                                                               "slit": round(float(phi), 3)},
           "srn": round(c.srn, 3), "srz": round(c.srz, 3), "delta_srn": round(c.srn - m.srn, 3),
           "delta_srz": round(c.srz - m.srz, 3),
           "other": [{"srn": round(o.srn, 3), "srz": round(o.srz, 3)} for o in cands[1:]]}
    out.update(_rotation(stage, base, c.srn, c.srz))
    return out


def start_plan(stage, target: 'str', positions: 'dict', height_known: 'bool', sn_by_eye: 'float | None' = None) -> 'dict':
    """The first positions for a target: SN and the optic first, then ST and SZ, then a PIX x PIY SPEM.
    Height known: SN from H (analyser focus). Not known: the SN set by eye (Set SN by eye of QuickAlignment)."""
    s = stage.session
    label, _ = s._target(target)
    sample = s.layout.sample_of(label)
    if not height_known:
        if sn_by_eye is None:
            raise NavigationError("Move SN by eye until the sample surface is on the camera reference line (SRn "
                                  "ref, SRz 0), then give that SN.")
        s.check_height(sample.name, float(sn_by_eye))
    # by eye: QuickAlignment keeps the SN of the height check when no SN is given
    given = positions if height_known else {k: v for k, v in positions.items() if k != "sn"}
    r = stage.bring_to_beam(label, given, correct_sn=height_known)
    new = dict(r["stage"], optic=r.get("optic_position_for_focus"))
    steps = [{"step": 1, "what": "SN and the optic (ZPS / CPS)",
              "set": {"SN": round(new["sn"], 4), "optic": rounded(new["optic"])}},
             {"step": 2, "what": "ST and SZ (piezo at 150 / 150)",
              "set": {"ST": round(new["st"], 4), "SZ": round(new["sz"], 4), "PIX": 150.0, "PIY": 150.0}},
             {"step": 3, "what": "SPEM: X (slow) = PI X, Y (fast) = PI Y, 0 .. 300 µm",
              "set": {"from": 0.0, "to": 300.0, "step_um": 10.0}}]
    return {"target": label, "height_known": height_known, "H_mm": round(sample.height, 4),
            "sn_source": "from H (exact)" if height_known else f"set by eye ({float(sn_by_eye):.3f})",
            "steps": steps, "positions": _table(positions, new), "target_positions": new,
            "distance_from_analyzer_focus_um": r.get("distance_from_analyzer_focus_um"),
            "out_of_range": r.get("out_of_range"), "collisions": r.get("collisions"),
            "beam_lands_on": r.get("beam_lands_on"), "motors_now": motors_dict(stage.motors(positions))}


def map_axis(stage, d: 'Dataset', axis_deg: 'float', period: 'float' = 180.0, across: 'bool' = False) -> 'dict':
    """A crystal axis given in the plate frame (e.g. a family of the symmetry judgment) along (or across) the slit:
    SRn (SRz kept) and the positions after the turn."""
    base = _file_motors(d)
    if base.get("hv"):
        stage.set_photon_energy(base["hv"])
    want = (float(axis_deg) + (90.0 if across else 0.0)) % 180.0
    options = stage.srn_for_azimuth(want, base, period=period)
    usable = [o for o in options if o["in_usable_range"]] or options
    srn = usable[0]["srn"]
    out = {"from": "symmetry axis", "file": d.name, "axis_plate_deg": round(float(axis_deg), 2),
           "goal": "across the slit" if across else "along the slit", "srn_options": options[:4], "srn": srn,
           "srz": base["srz"], "delta_srn": round(srn - base["srn"], 3)}
    out.update(_rotation(stage, base, srn, None))
    return out


def map_rotation(stage, d: 'Dataset', rotation_deg: 'float', along: 'str' = "slit") -> 'dict':
    """ARPES viewer's "Sample rotation" of a map (k conversion, "Set rotation from contour..."): the angle that
    turns the picked direction of the contour along the slit. QuickAlignment's align_direction turns it into ΔSRn
    (two answers, 180° apart: the nearer usable one is taken); the positions after the turn keep the measured point
    on the beam."""
    from .._vendor.quickalignment.alignment.rotation import align_direction
    base = _file_motors(d)
    if base.get("hv"):
        stage.set_photon_energy(base["hv"])
    m = stage.motors(base)
    cands = align_direction(stage.model, stage.geometry, m, float(rotation_deg), along)
    usable = [c for c in cands if 60.0 <= c.srn <= 180.0] or cands
    c = usable[0]
    out = {"from": "map direction", "file": d.name, "direction_plate_deg": float("nan"),
           "slit_now_plate_deg": stage.slit_azimuth(m.srn, m.srz), "goal": f"along the {along}",
           "viewer_rotation_deg": float(rotation_deg), "srn_options": [{"srn": round(x.srn, 3)} for x in cands],
           "srn": round(c.srn, 3), "srz": m.srz, "delta_srn": round(c.srn - m.srn, 3)}
    out.update(_rotation(stage, base, c.srn, None))
    return out
