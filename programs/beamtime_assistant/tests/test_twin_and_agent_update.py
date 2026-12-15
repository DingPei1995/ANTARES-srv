"""The digital twin and the AI assistant brought up to the Assistant of 2026-12-07 and again of 2026-12-15 (both still
hidden on the servers): Data acquisition on the twin's world, the twin following Current optics, the agent's loop with
the macro mirror, the agent waiting while the person measures or moves (2026-12-15: also while another Data
acquisition program scans), the AI assistant window's lines, and the look of the three windows (2026-12-15)."""
import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")


_APP = []


def app():
    if not _APP:                                        # kept: a QApplication garbage-collected aborts the next window
        _APP.append(qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([]))
    return _APP[0]


@pytest.fixture(autouse=True)
def _qt_application():
    """A QApplication before anything of Python Control's context (its objects would make a bare core application)."""
    app()


def test_data_acquisition_measures_the_twin_world(make_assistant):
    """Data acquisition opened from the main panel moves the twin's stage (not Python Control's simulation), and
    every scan is stepped by the engine (the twin has no ScanServer)."""
    from beamtime_assistant.ui.acquisition_host import AcquisitionHost
    a = make_assistant()
    host = AcquisitionHost(a)
    ctx = host.context()
    assert ctx.gateway.backend.name == "twin" and ctx.gateway.backend.world is a.world
    assert ctx.scans.config["scanserver"]["points_by"] == "python"
    spec = ctx.scans.config["motors"]["axes"]["S-T"]
    ctx.gateway.backend.write_attribute(spec["device"], spec["attribute"], 1.25)
    assert a.world.state["st"] == 1.25 and abs(a.beamline.positions()["st"] - 1.25) < 1e-9
    host.shutdown()


def test_twin_follows_current_optics(make_assistant):
    """Macro mirror: a large spot of the same size at every height; back to an optic: focus again; the capillary and
    the zone plate each with their own calibration."""
    a = make_assistant()
    w = a.world
    first = w.optic
    _name, uv, sigma = w.spot(w.motors())
    w.set_optic("macro mirror")
    assert w.no_optic and w.optic == first
    _name, uv2, big = w.spot(w.motors())
    if uv is not None:
        assert abs(big - w.p["macro_spot_um"] / 1000.0) < 1e-12 and big > sigma
    other = "zone plate + OSA" if first == "capillary" else "capillary"
    w.set_optic(other)
    assert not w.no_optic and w.optic != first and w.record.optics.optic_type == w.optic


def test_agent_loop_leaves_out_the_focus_with_the_macro_mirror(twin_l2):
    from beamtime_assistant.loop.experiment import StepError
    a = twin_l2
    a.stage.no_optic = True
    a.world.set_optic("macro mirror")
    for step in ("setup_demo", "start"):
        a.exp.run(step)
    optic_before = a.beamline.positions()["optic"]
    a.exp.run("go_to_target")
    assert a.beamline.positions()["optic"] == optic_before          # the parked optic did not move
    with pytest.raises(StepError):
        a.exp.run("focus_scan")
    a.exp.state = "LOCATE_FINE"
    assert a.exp._after_located() == "ORIENT"
    a.exp.do_skip_step("test")
    assert a.exp.state == "ORIENT"
    a.exp.state = "FOCUS"
    assert a.exp.next_actions()[0]["action"] == "skip_step"
    with pytest.raises(StepError):
        a.exp.run("move", optic=1.0)
    assert "macro mirror" in a.status()["optic"]


def test_agent_waits_while_the_person_measures_or_moves(twin_l2):
    from beamtime_assistant.loop.experiment import StepError
    a = twin_l2
    for step in ("setup_demo", "start"):
        a.exp.run(step)
    a.busy_elsewhere = lambda: "Data acquisition is measuring"
    before = a.beamline.positions()
    with pytest.raises(StepError, match="Data acquisition is measuring"):
        a.exp.run("go_to_target")
    assert a.beamline.positions() == before and a.status()["busy_elsewhere"] == "Data acquisition is measuring"
    a.busy_elsewhere = None
    assert a.exp.run("go_to_target")["status"] in ("done", "auto")


def test_main_panel_tells_the_agent_what_the_person_runs_and_the_window_shows_it(make_assistant):
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    assert a.busy_elsewhere == panel.busy_elsewhere and panel.busy_elsewhere() == ""

    class Alive:
        @staticmethod
        def is_alive():
            return True
    panel.move_measure.running = Alive()
    assert "Go to position" in a.exp.busy_elsewhere()
    w = panel.open_assistant()
    w.monitor_cards()
    assert "waits: Go to position" in w.monitor["agent"].text()
    assert w.monitor["positions"].text().endswith("not opened yet")
    assert w.monitor["optics"].text() == panel.optic and w.monitor["acquisition"].text()
    panel.move_measure.running = None
    panel.close()
    assert a.busy_elsewhere is None


# ---- 2026-12-15 (owner): the AI assistant and the twin updated again, still hidden, with the look of the other pages

def test_the_agent_waits_while_another_data_acquisition_program_scans(make_assistant, tmp_path, monkeypatch):
    """A scan started from Data acquisition on the other server (srv11 / srv12: Python Control's scan lock in the
    shared home folder) holds the agent's moves and scans, as a scan of this program does; the AI assistant's line of
    Data acquisition names it. Only on the beamline (backend tango): the twin takes no lock."""
    from beamtime_assistant.ui.main_panel import MainPanel
    monkeypatch.setenv("ANTARES_SCAN_LOCK_DIR", str(tmp_path / "lock"))
    (tmp_path / "lock").mkdir()
    from acquisition import scan_lock
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    token = scan_lock.acquire("SPEM", program="Data acquisition (srv12)")
    try:
        assert panel.other_scan() == "" and panel.busy_elsewhere() == ""        # the twin: no lock taken into account
        a.settings["backend"] = "tango"                                       # as on the beamline
        assert "SPEM" in panel.other_scan()
        assert panel.busy_elsewhere().startswith("a scan runs in another Data acquisition program")
        assert "another Data acquisition program" in a.exp.busy_elsewhere()
        w = panel.open_assistant()
        w.monitor_cards()
        assert "another program scans" in w.monitor["acquisition"].text()
        assert "waits: a scan runs in another" in w.monitor["agent"].text()
    finally:
        scan_lock.release(token)
        a.settings["backend"] = "twin"
    assert panel.busy_elsewhere() == ""
    panel.close()


def test_ai_assistant_agent_and_twin_windows_have_the_look_of_the_other_pages(make_assistant):
    """Python Control's style sheet and the names of its parts (page title, cards, the blue main button, the red STOP),
    as the main panel; no long explanatory texts on the windows (they are tooltips)."""
    from beamtime_assistant.twin.app import TwinWindow
    from beamtime_assistant.ui.main_panel import MainPanel
    from beamtime_assistant.ui.monitor import MonitorWindow
    qtw = qt.QtWidgets
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    windows = [panel.open_assistant(), MonitorWindow(a), TwinWindow(panel)]
    for w in windows:
        assert "#card" in w.styleSheet() and w.styleSheet() == panel.styleSheet(), type(w).__name__
        names = {x.objectName() for x in w.findChildren(qtw.QWidget)}
        assert {"pageTitle", "card", "sectionTitle"} <= names, (type(w).__name__, names)
        buttons = {b.objectName() for b in w.findChildren(qtw.QPushButton)}
        assert "go" in buttons, (type(w).__name__, buttons)
        longest = max(len(x.text()) for x in w.findChildren(qtw.QLabel) if x.objectName() in ("muted", "sectionTitle"))
        assert longest < 200, type(w).__name__
    assert {"stop"} <= {b.objectName() for b in windows[0].findChildren(qtw.QPushButton)}
    assert {"stop"} <= {b.objectName() for b in windows[1].findChildren(qtw.QPushButton)}
    for w in windows[1:]:
        w.close()
    panel.close()
