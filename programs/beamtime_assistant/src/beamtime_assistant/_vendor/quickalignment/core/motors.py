"""Motor travel ranges and the tolerances used when positions are proposed (no Qt: shared by the windows and
the agent API).

The limits can be changed for a session (Configuration window, ``configs/motor_limits.json``):
`set_motor_limits` updates MOTOR_SPECS and TRAVEL in place, so every user sees the new values.
"""

from __future__ import annotations

from .stage import MotorPositions

MOTOR_SPECS = {  # name: (label, min, max, decimals, step, suffix); min / max: default limits (Configuration window)
    "st": ("ST", -9, 9, 4, 0.1, " mm"),
    # SN: travel -12 ... 65 (beamline 2026-11-17; the homing reference is -11.67). Below the focal plane (SN_f ≈ 0)
    # a collision (OSA / capillary) can come first, computed for the current positions by the anti-collision check;
    # the analyzer front, 35 mm away, is beyond the travel
    "sn": ("SN", -12, 65, 4, 0.1, " mm"),
    "sz": ("SZ", 35, 45, 4, 0.1, " mm"),
    "srn": ("SRn", -720, 720, 3, 1.0, " °"),
    "srz": ("SRz", -720, 720, 3, 1.0, " °"),
    "pix": ("PIX", 0, 300, 2, 1.0, " µm"),
    "piy": ("PIY", 0, 300, 2, 1.0, " µm"),
}
CONFIG_SPECS = {
    "st0": ("ST0 (plate centre)", " mm"),
    "sz0": ("SZ0 (plate centre)", " mm"),
    "sn_f": ("SN_f (plate surface in focus)", " mm"),
    "srn_ref": ("SRn ref (vertical, tab up)", " °"),
    "pi_center": ("Piezo centre", " µm"),
    "srn_axis_u": ("SRn axis u on plate", " mm"),
    "srn_axis_v": ("SRn axis v on plate", " mm"),
    "srz_offset_t": ("SRz axis offset along +ST", " mm"),
    "srz_offset_n": ("SRz axis offset along +SN", " mm"),
    "plate_tilt_u": ("Plate tilt along u (surface rises to +u)", " °"),
    "plate_tilt_v": ("Plate tilt along v (surface rises to +v)", " °"),
}
TOLERANCE = 1e-3  # mm; below this a move is reported as not needed
LARGE_FOUND_OFFSET = 0.3  # mm; a larger "Found here" correction (x, H) hints at an outdated configuration
PLATE_OFFSET_WARNING = 2.5  # mm; the plate goes into the holder 0-2 mm off in SZ: more hints at a wrong sample
FOCUS_WARNING = 0.05  # mm from the analyzer focus; farther, the spectra would be distorted
# |SRz| (deg) beyond which the copper braid can pull the sample stage: seen 2026-11-29 (gating plate, zone plate) as a
# one-off displacement of ~0.1 mm, mostly along the beam (stage offset dSN ~ -0.10, dST ~ +0.04 mm), from SRz -15 /
# -25 on, kept at large |SRz| and mostly released back at SRz 0 (report 2026-11-29_srz_sn_drift_report_en)
BRAID_SRZ = 15.0
BRAID_FOCUS_HINT = 0.03  # mm along the beam: optic and motor readings disagreeing by more hint at a displaced stage
TRAVEL = {name: MOTOR_SPECS[name][1:3] for name in ("st", "sn", "sz")}  # kept up to date by set_motor_limits
LIMIT_MOTORS = ("st", "sz", "sn", "srn", "srz")  # limits that can be changed by hand in the Configuration window
DEFAULT_LIMITS = {name: MOTOR_SPECS[name][1:3] for name in LIMIT_MOTORS}


def current_limits() -> dict[str, tuple[float, float]]:
    """Limits in use, {name: (min, max)} for LIMIT_MOTORS."""
    return {name: tuple(MOTOR_SPECS[name][1:3]) for name in LIMIT_MOTORS}


def set_motor_limits(limits: dict[str, tuple[float, float]]) -> None:
    """Use these limits (missing motors: the defaults) everywhere: input ranges, out-of-range and anti-collision
    checks. Input fields already made take them with MotorForm.apply_limits."""
    new = {name: limits.get(name, DEFAULT_LIMITS[name]) for name in LIMIT_MOTORS}
    for name, (lo, hi) in new.items():  # all checked before any is changed
        if not lo < hi:
            raise ValueError(f"{MOTOR_SPECS[name][0]}: min {lo:g} must be below max {hi:g}")
    for name, (lo, hi) in new.items():
        label, _, _, *rest = MOTOR_SPECS[name]
        MOTOR_SPECS[name] = (label, float(lo), float(hi), *rest)
    for name in TRAVEL:
        TRAVEL[name] = MOTOR_SPECS[name][1:3]


def out_of_range(m: MotorPositions) -> list[str]:
    """Motors of m outside their range, e.g. ["ST = 9.2000 (range −9 … 9)"]."""
    out = []
    for name, (label, lo, hi, dec, *_) in MOTOR_SPECS.items():
        value = getattr(m, name)
        if not lo <= value <= hi:
            out.append(f"{label} = {value:.{dec}f} (range {lo:g} … {hi:g})")
    return out
