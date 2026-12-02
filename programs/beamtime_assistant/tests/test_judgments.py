"""The three judgments on the digital twin, against its hidden truth."""
import numpy as np
import pytest

from beamtime_assistant._vendor.quickalignment.core.stage import beam_on_layout


def setup_twin(a):
    a.exp.run("setup_demo")
    a.exp.run("start")
    a.exp.run("go_to_target")
    return a


def test_position_rough_finds_the_plate_offset(twin_l2):
    a = setup_twin(twin_l2)
    j = a.exp.run("spem_rough")["judgment"]
    assert j["verdict"] == "found_offset"
    assert j["shift_mm"]["dy"] == pytest.approx(a.world.truth.plate_offset_v, abs=0.03)
    assert j["match_score"] > 0.8 and j["figure"]


def test_located_target_is_within_20_um_of_its_mark(twin_l2):
    a = setup_twin(twin_l2)
    a.exp.run("spem_rough")
    a.exp.run("correct_and_go")
    j = a.exp.run("spem_fine")["judgment"]
    assert j["verdict"] == "in_place"
    hit, uv, w, name = beam_on_layout(a.world.true_model, a.world.motors(), a.world.truth)
    marked = np.array(a.stage.marked["FlakeA"])
    assert np.linalg.norm(np.array(uv) - marked) < 0.02


def test_focus_is_found_within_10_um(twin_l2):
    a = setup_twin(twin_l2)
    a.exp.run("spem_rough")
    a.exp.run("correct_and_go")
    a.exp.run("spem_fine")
    j = a.exp.run("focus_scan")["judgment"]
    m = a.stage.motors(j["focus_point"])
    hit = beam_on_layout(a.world.true_model, m, a.world.truth)[0]
    true_best = a.world.true_optics.position_for_focus(a.world.true_model, float(hit[1]))
    assert abs(j["best_optic"] - true_best) < 0.01
    assert a.beamline.positions()["optic"] == pytest.approx(j["current_optic"], abs=1e-6)   # optic put back


def test_orientation_finds_the_hidden_azimuth(twin_l2):
    a = setup_twin(twin_l2)
    j = a.exp.run("map")["judgment"]
    assert j["verdict"] == "ok" and j["symmetry"] == 6
    bright = next(f for f in j["families"] if f.get("brighter"))
    az = a.world.azimuth["FlakeA"] % 60.0
    assert min(abs(((x - az + 30) % 60) - 30) for x in bright["axes_deg"]) < 0.5
