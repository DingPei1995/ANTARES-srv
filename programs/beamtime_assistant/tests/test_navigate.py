"""From a point / direction on the data to the next positions, against the twin's truth."""
import numpy as np
import pytest

from beamtime_assistant._vendor.quickalignment.core.stage import beam_on_layout
from beamtime_assistant.data import dataset
from beamtime_assistant.stage import navigate as nav


def located(a):
    e = a.exp
    e.run("setup_demo")
    e.run("start")
    e.run("go_to_target")
    e.run("spem_rough")
    e.run("correct_and_go")
    e.run("spem_fine")
    return a


def test_spem_goto_puts_the_picked_point_on_the_beam_at_the_piezo_centre(twin_l2):
    a = located(twin_l2)
    d = a.data.latest("spem")
    w = a.world
    seen = a.stage.motors(dict(d.motors, pix=210.0, piy=60.0))
    picked = beam_on_layout(w.true_model, seen, w.truth)[1]
    r = nav.spem_goto(a.stage, d, 210.0, 60.0)
    t = r["target_positions"]
    assert t["pix"] == 150.0 and t["piy"] == 150.0
    a.beamline.move([("S-T", t["st"]), ("S-Z", t["sz"]), ("S-N", t["sn"]), ("PI X", 150.0), ("PI Y", 150.0),
                     ("CAP S", t["optic"])])
    now = beam_on_layout(w.true_model, w.motors(), w.truth)
    assert np.linalg.norm(np.array(now[1]) - np.array(picked)) < 0.002
    true_focus = w.true_optics.position_for_focus(w.true_model, float(now[0][1]))
    assert abs(t["optic"] - true_focus) < 0.01


def test_spem_goto_from_the_native_file_equals_the_result_file(twin_l2):
    a = located(twin_l2)
    import os
    stem = os.path.splitext(a.data.latest("spem").path)[0]
    js, nx = dataset.read(stem + ".json"), dataset.read(stem + ".nxs")
    assert nx.kind == "spem" and nx.x_axis == "PI X" and nx.image.shape == js.image.shape
    r1, r2 = nav.spem_goto(a.stage, js, 100.0, 200.0), nav.spem_goto(a.stage, nx, 100.0, 200.0)
    assert r1["target_positions"] == pytest.approx(r2["target_positions"])


def test_map_direction_and_rotation_and_axis(twin_l2):
    a = located(twin_l2)
    a.exp.run("map")
    d = a.data.latest("map")
    along = nav.map_direction(a.stage, d, (0.0, 0.0), (0.0, 5.0))
    assert abs(along["delta_srn"]) < 1e-3                        # the slit direction is already along the slit
    across = nav.map_direction(a.stage, d, (0.0, 0.0), (5.0, 0.0))
    assert abs(abs(across["delta_srn"]) - 90.0) < 1e-3
    rot = nav.map_rotation(a.stage, d, -17.0)
    assert abs(rot["delta_srn"]) == pytest.approx(17.0, abs=1e-6)
    ax = nav.map_point_to_centre(a.stage, d, 3.0, -2.0)
    assert abs(ax["srz_only"]["slit_angle_then_deg"]) < 1e-3
    assert abs(ax["srz_only"]["deflector_then_deg"] - 3.0) < 0.05


def test_first_position_known_height_and_by_eye(twin_l2):
    a = twin_l2
    a.exp.run("setup_demo")
    pos = a.beamline.positions()
    known = nav.start_plan(a.stage, "FlakeA", pos, True)
    assert [s["step"] for s in known["steps"]] == [1, 2, 3]
    eye = nav.start_plan(a.stage, "FlakeA", pos, False, known["target_positions"]["sn"] + 0.05)
    assert eye["target_positions"]["sn"] == pytest.approx(known["target_positions"]["sn"] + 0.05, abs=1e-6)
    with pytest.raises(nav.NavigationError):
        nav.start_plan(a.stage, "FlakeA", pos, False, None)
