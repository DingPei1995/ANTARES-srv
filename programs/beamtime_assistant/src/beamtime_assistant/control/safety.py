"""Checks before anything moves: the order of the axes, the limits, the anti-collision model, the envelope.

A move is planned axis by axis in a safe order:

1. axes that go AWAY from the analyser and the optic first: SN increasing (+SN is away from the analyser), the
   optic going upstream (away from the sample);
2. the rotations SRz, SRn;
3. the translations ST, SZ and the piezo PIX, PIY;
4. axes that go TOWARDS the analyser / optic last: SN decreasing, the optic going downstream.

After every step the plate is checked against the analyser and the optic with QuickAlignment's anti-collision
model (copied), and every value against the limits of Python Control's config/acquisition.json and of QuickAlignment. A plan with
a problem cannot be run (no approval can override it). The envelope (configs/assistant.json) decides, in
autonomy L2, which moves may run without a person's approval.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .._vendor.quickalignment.core.motors import MOTOR_SPECS
from ..stage.service import MOTOR_TO_AXIS

ORDER = ("srz", "srn", "st", "sz", "pix", "piy")


@dataclass
class MovePlan:
    steps: list = field(default_factory=list)            # [(axis name, value, motor key)]
    problems: list = field(default_factory=list)         # refusing: limits, collisions
    warnings: list = field(default_factory=list)
    outside_envelope: list = field(default_factory=list)
    start: dict = field(default_factory=dict)
    target: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems

    def describe(self) -> dict:
        def _fmt(val):
            return float("nan") if val is None else float(val)
        return {"steps": [f"{axis} {_fmt(self.start.get(key)):.4f} -> {value:.4f}"
                          for axis, value, key in self.steps],
                "problems": self.problems, "warnings": self.warnings, "outside_envelope": self.outside_envelope}


def plan_move(current: dict, target: dict, stage, beamline, settings: dict, tol: float = 1e-4) -> MovePlan:
    """The steps from `current` to `target` (dicts of st, sz, sn, srn, srz, pix, piy, optic; missing = unchanged)."""
    plan = MovePlan(start=dict(current), target=dict(target))
    want = {k: float(v) for k, v in target.items() if v is not None and (k in MOTOR_TO_AXIS or k == "optic")}
    def there(key, value):
        """Already at the target within the accuracy of its motor (the rotations are only so accurate: they stay
        a little off the value written, and moving them again for that is useless)."""
        if current.get(key) is None:
            return False
        axis = beamline.optic_axis if key == "optic" else MOTOR_TO_AXIS[key]
        accuracy = getattr(beamline, "tolerance", lambda *_: 0.0)(axis, 0.0)
        return abs(value - float(current[key])) <= max(tol, accuracy)

    changes = {k: v for k, v in want.items() if not there(k, v)}
    if not changes:
        return plan
    optic_sign = getattr(stage.optics, "optic_sign", 1) or 1
    first, last = [], []
    if "sn" in changes:
        if current.get("sn") is None:
            plan.problems.append("S-N current position could not be read: cannot order move safely")
            last.append("sn")
        else:
            (first if changes["sn"] > float(current["sn"]) else last).append("sn")
    if "optic" in changes:
        if current.get("optic") is None:
            plan.problems.append(f"{beamline.optic_axis or 'optic'} current position could not be read: cannot order move safely")
            last.append("optic")
        else:
            towards = (changes["optic"] - float(current["optic"])) * optic_sign > 0
            (last if towards else first).append("optic")
    ordered = first + [k for k in ORDER if k in changes] + last
    for key in ordered:
        axis = beamline.optic_axis if key == "optic" else MOTOR_TO_AXIS[key]
        plan.steps.append((axis, changes[key], key))
    # limits: the control's (Python Control's config/acquisition.json) and QuickAlignment's travel ranges
    for axis, value, key in plan.steps:
        lim = beamline.limits(axis)
        if lim and not lim[0] <= value <= lim[1]:
            plan.problems.append(f"{axis} = {value:.4f} outside the limits {lim[0]:g} .. {lim[1]:g}")
        if key in MOTOR_SPECS:
            label, lo, hi = MOTOR_SPECS[key][:3]
            if not lo <= value <= hi:
                plan.problems.append(f"{label} = {value:.4f} outside QuickAlignment's range {lo:g} .. {hi:g}")
    # anti-collision after every step (fail closed on errors)
    pos = {k: current.get(k) for k in ("st", "sz", "sn", "srn", "srz", "pix", "piy", "optic")}
    for axis, value, key in plan.steps:
        pos[key] = value
        try:
            check = stage.collision_check({k: v for k, v in pos.items() if k != "optic" and v is not None},
                                          pos.get("optic"))
        except Exception as exc:                             # noqa: BLE001
            plan.problems.append(f"anti-collision check failed after {axis}: {exc}")
            break
        if check.get("collision"):
            plan.problems.append(f"after {axis} -> {value:.4f}: collision with {', '.join(check['collision'])}")
            break
        if check.get("shadow"):
            plan.warnings.append(check["shadow"])
    # the envelope (autonomy L2)
    steps = settings["envelope"]["max_step"]
    for axis, value, key in plan.steps:
        limit = steps.get(key)
        start = current.get(key)
        if limit is not None:
            if start is None:
                plan.outside_envelope.append(f"{axis} start position unknown (max step {limit:g})")
            elif abs(value - float(start)) > float(limit):
                plan.outside_envelope.append(f"{axis} moves {abs(value - float(start)):.4g} (> {limit:g})")
    plan.warnings = sorted(set(plan.warnings))
    return plan


def needs_approval(autonomy: str, outside_envelope: list) -> bool:
    return autonomy == "L1" or (autonomy == "L2" and bool(outside_envelope))


def scan_outside_envelope(points: int, minutes: float, settings: dict) -> list:
    env = settings["envelope"]
    out = []
    if points > int(env["max_scan_points"]):
        out.append(f"{points} points (> {env['max_scan_points']})")
    if minutes > float(env["max_scan_minutes"]):
        out.append(f"about {minutes:.1f} min (> {env['max_scan_minutes']:g})")
    return out
