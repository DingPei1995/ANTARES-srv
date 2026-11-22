import json
import shutil

import pytest

from beamtime_assistant.settings import ROOT


def test_panels_read_in_the_twin(twin_l2):
    a = twin_l2
    titles = [p["title"] for p in a.panels.list()]
    assert titles == ["Undulator", "Beamline optics"]
    data = a.panels.read("optics")
    labels = [d["label"] for d in data["devices"]]
    assert "M1A" in labels and "V slits gap" in labels


def test_undulator_lock(twin_l2, tmp_path):
    a = twin_l2
    a.panels.interlock.state_file = str(tmp_path / "state.json")
    a.panels.interlock._selection, a.panels.interlock._mtime = {}, None
    with pytest.raises(ValueError):
        a.panels.check_setpoint("ans-c12/ei/m-hu60.1", "gap")          # nothing selected: refused
    a.panels.select_undulator("HU256")
    with pytest.raises(ValueError):
        a.panels.check_setpoint("ans-c12/ei/m-hu60.1", "gap")          # the other one: refused
    a.panels.select_undulator("HU60")
    a.panels.check_setpoint("ans-c12/ei/m-hu60.1", "gap")
    with pytest.raises(ValueError):
        a.panels.check_setpoint("i12-m-c02/op/mir1-mt_rz.2", "temperature")   # not a set-point


def test_panel_set_goes_through_approval(twin_l2):
    from beamtime_assistant.agent.tools import build
    tools = {t.name: t for t in build(twin_l2)}
    twin_l2.approval_wait_s = 0.05
    out = tools["panel_set"].function("i12-m-c04/op/fent_v.1-mt_ec", "position", 0.05)
    assert out["status"] == "pending"                                  # never automatic, even in L2


def test_photon_energy_refocuses_a_zone_plate(make_assistant, tmp_path):
    folder = tmp_path / "configs"
    shutil.copytree(ROOT / "configs" / "stage_alignment", folder)
    data = json.loads((folder / "optics_vs_hv.json").read_text())
    data["optics"]["zone plate"]["focal_length_mm"] = 1.9
    (folder / "optics_vs_hv.json").write_text(json.dumps(data))
    a = make_assistant(autonomy="L2", optic="zone plate", stage_configs=str(folder),
                       envelope={"max_step": {"optic": 5, "hv": 200}})
    a.exp.run("setup_demo")
    a.exp.run("start")
    pos = a.exp.positions()
    before = a.stage.beam_on(pos)["optic_position_for_focus"]
    out = a.exp.run("set_photon_energy", hv=190.0)
    assert out["status"] == "done"
    assert a.beamline.positions()["hv"] == 190.0
    assert a.beamline.positions()["optic"] == pytest.approx(before - 1.9 * (190.0 - 100.0) / 95.0, abs=1e-3)
