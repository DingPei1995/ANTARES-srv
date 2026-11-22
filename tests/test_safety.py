import pytest

from beamtime_assistant.control import safety


def test_sn_retracts_first_and_approaches_last(twin_l2):
    a = twin_l2
    pos = a.exp.positions()
    away = safety.plan_move(pos, {"sn": pos["sn"] + 0.3, "st": pos["st"] + 0.1}, a.stage, a.beamline, a.settings)
    assert [k for _, _, k in away.steps] == ["sn", "st"]
    closer = safety.plan_move(pos, {"sn": pos["sn"] - 0.2, "srn": 130.0}, a.stage, a.beamline, a.settings)
    assert [k for _, _, k in closer.steps] == ["srn", "sn"]


def test_limits_refuse_before_anything_is_sent(twin_l2):
    a = twin_l2
    plan = safety.plan_move(a.exp.positions(), {"st": 20.0}, a.stage, a.beamline, a.settings)
    assert not plan.ok and any("S-T" in p for p in plan.problems)


def test_collision_is_refused(twin_l2):
    a = twin_l2
    plan = safety.plan_move(a.exp.positions(), {"sn": -11.0}, a.stage, a.beamline, a.settings)
    assert not plan.ok


def test_envelope(twin_l2):
    a = twin_l2
    a.settings["envelope"]["max_step"]["st"] = 0.05
    plan = safety.plan_move(a.exp.positions(), {"st": a.exp.positions()["st"] + 0.5}, a.stage, a.beamline, a.settings)
    assert plan.outside_envelope
    assert safety.needs_approval("L2", plan.outside_envelope) and safety.needs_approval("L1", [])
    assert not safety.needs_approval("L2", [])
