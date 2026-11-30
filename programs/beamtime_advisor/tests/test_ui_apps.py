"""The windows of the beamtime: QuickAlignment's Samples tab, Python Control's Main Chamber Positions on the
file backend, ARPES viewer's experiment tool panel."""
import os

import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")


_APP = []


def app():
    if not _APP:
        _APP.append(qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([]))
    return _APP[0]


def test_experiment_tool_panel_is_one_column():
    from beamtime_assistant.viewer_app import SECTION, merged
    sections = (("Basic", (("2D", ("fermi", "detcorr")), ("3D", ("kmap",)))),
                ("Advanced", (("2D", ("smooth", "edcfit")), ("3D", ("pocket",)))),
                ("Figure", (("f", ("figure",)),)))
    out = merged(sections, ["fermi", "kmap", "smooth", "edcfit"])
    assert out == ((SECTION, (("2D", ("fermi", "smooth", "edcfit")), ("3D", ("kmap",)))),)
    # the older form of the settings: {section: "all" | [ids]}
    old = merged(sections, {"Basic": "all", "Advanced": ["edcfit"]})
    assert old[0][1] == (("2D", ("fermi", "detcorr", "edcfit")), ("3D", ("kmap",)))


def test_bundled_arpes_viewer_tool_table_is_merged_without_editing_it():
    import sys
    from beamtime_assistant.viewer_app import APPS, DEFAULT_TOOLS, merged
    sys.path.insert(0, APPS)
    try:
        from arpes_viewer.ui.launcher import main_window
        out = merged(main_window.TOOL_SECTIONS, DEFAULT_TOOLS)
    finally:
        sys.path.remove(APPS)
    assert len(out) == 1
    tools = [t for _, groups in out for _, ts in groups for t in ts]
    assert sorted(tools) == sorted(DEFAULT_TOOLS)
    assert not {"detcorr", "background", "figure", "smooth", "derivative", "curvature", "stack"} & set(tools)


def test_setup_dialog_has_no_data_folder_any_more():
    """The data folder is set in the main panel, not in QuickAlignment's start dialog."""
    from beamtime_assistant.ui import workbench
    app()
    dlg = workbench.setup_dialog("standard", "capillary")
    assert not hasattr(dlg, "folder_edit")
    assert dlg.plate().key == "standard" and dlg.optic() == "capillary"


def test_samples_tab_only_and_done(make_assistant, tmp_path):
    from beamtime_assistant.ui import workbench
    from beamtime_assistant._vendor.quickalignment.core.geometry import STANDARD_PLATE
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    app()
    a = make_assistant()
    info = a.world.write_inputs()
    done_called, asked = [], []
    qa = workbench.samples_window(a, STANDARD_PLATE, "capillary", lambda: done_called.append(1),
                                  ask=lambda _qa: asked.append(1) or False)
    assert [qa.tabs.tabText(i) for i in range(qa.tabs.count())] == ["Samples"]
    assert qa.done_button.parent() is workbench.sn_box(qa)        # in the Set SN by eye box
    assert not qa.statusBar().findChildren(qt.QtWidgets.QPushButton)
    qa.set_session(Session.load(info["session"]))
    qa.done_button.click()
    assert asked and done_called and a.heights_exact is False
    assert a.stage.target_names()[:2] == ["FlakeA", "FlakeB"]
    assert (tmp_path / "data" / "plate_session.json").exists()


def test_drawn_line_of_a_map_window():
    import types
    from beamtime_assistant import viewer_side
    from beamtime_assistant.viewer_app import APPS
    import sys
    sys.path.insert(0, APPS)
    try:
        from arpes_viewer.ui.viewers.plot_tools import Guide
    finally:
        sys.path.remove(APPS)
    window = types.SimpleNamespace(view=types.SimpleNamespace(_plot_guides=[]))
    assert viewer_side.drawn_line(window) is None
    window.view._plot_guides = [Guide(kind="text"), Guide(kind="angled", x=1.0, y=2.0, angle=30.0)]
    p1, p2 = viewer_side.drawn_line(window)
    assert p1 == (1.0, 2.0) and abs(p2[0] - 1.0 - 3 ** 0.5 / 2) < 1e-12 and abs(p2[1] - 2.5) < 1e-12
    window.view._plot_guides.append(Guide(kind="vertical", x=-3.0))
    p1, p2 = viewer_side.drawn_line(window)
    assert abs(p2[0] - p1[0]) < 1e-12 and abs(p2[1] - p1[1] - 1.0) < 1e-12


def test_workbench_link_answers_with_its_token():
    import json
    import os
    import socket
    import threading
    import time
    from beamtime_assistant.ui.workbench_link import ENV, WorkbenchServer
    q = app()
    server = WorkbenchServer(lambda r: {"echo": r["action"]})
    host, port, token = os.environ[ENV].split(":", 2)
    replies = []

    def send(tok):
        with socket.create_connection((host, int(port)), timeout=10) as s:
            s.sendall(json.dumps({"action": "status", "token": tok}).encode() + b"\n")
            data = b""
            while b"\n" not in data:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        replies.append(json.loads(data))
    for tok in (token, "wrong"):
        t = threading.Thread(target=send, args=(tok,))
        t.start()
        end = time.time() + 10
        while t.is_alive() and time.time() < end:
            q.processEvents()
            time.sleep(0.01)
    server.close()
    assert replies[0] == {"echo": "status", "ok": True}
    assert replies[1]["ok"] is False and "token" in replies[1]["error"]


def test_main_chamber_on_the_file_backend(make_assistant):
    import time
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    chamber, dock = panel.chamber, panel.positions
    window = chamber.show()
    from widgets import style
    assert window.styleSheet() == style.SHEET                 # Python Control's look, as in its own program
    chamber.show_file({"st": 1.25, "sz": 39.5, "sn": -0.4, "srn": 120.0, "srz": 0.0, "pix": 150.0, "piy": 150.0,
                       "optic": 61.5, "hv": 100.0}, "/data/x.nxs")
    assert chamber.backend.read_attribute("i12-m-cx1/ex/sample-mt_st", "position")["value"] == 1.25
    assert chamber.backend.read_attribute("i12-m-cx1/op/cap-mt-ts", "position")["value"] == 61.5
    assert chamber.ctx.gateway.read_only
    with pytest.raises(Exception):
        chamber.ctx.gateway.write_attribute("i12-m-cx1/ex/sample-mt_st", "position", 1.0)
    filled = chamber.fill_setpoints({"st": 1.3, "sz": 39.4, "optic": 61.6})
    assert len(filled) == 3
    titles = [b.text() for b in window.header.findChildren(qt.QtWidgets.QPushButton)]
    assert "Undulator" in titles and "Beamline optics" in titles
    end = time.time() + 2.5
    while time.time() < end:
        q.processEvents()
        time.sleep(0.05)
    status = dock.handle({"action": "status"})
    assert "twin" not in status and status["mcp_file"].endswith("mcp_settings.txt") and "status()" in status["prompt"]
    assert {o["key"] for o in status["options"]} == {"log", "update", "ask"}
    bare = dock.handle({"action": "prompt", "options": []})["prompt"]
    assert "Experiment log" not in bare and "Experiment update" in dock.handle(
        {"action": "prompt", "options": ["update"]})["prompt"]
    assert dock.isWindow() and dock.parent() is None     # its own window, not docked into the hardware panel
    dock.handle({"action": "show", "window": "positions"})
    assert dock.isVisible()
    dock.handle({"action": "show", "window": "chamber"})
    assert window.isVisible()
    window.force_close = True
    window.close()                                       # closed by the person: "show" opens it again
    q.processEvents()
    assert dock.handle({"action": "show", "window": "chamber"})["summary"].startswith("Motor positions")
    with pytest.raises(ValueError):
        dock.handle({"action": "twin"})                 # the twin is not part of the experiment's windows
    panel.close()


def test_dock_answers_arpes_viewer_buttons(twin_l2):
    """ARPES viewer's buttons (viewer_side.py) -> the Beamtime Assistant's window: the next positions, written into
    Main Chamber Positions; then the twin's own window moves the twin there."""
    import time
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    a = twin_l2
    for step in ("setup_demo", "start", "go_to_target", "spem_rough", "correct_and_go", "spem_fine", "map"):
        a.exp.run(step)
    panel = MainPanel(a, confirm=False, guard=None)
    chamber, dock = panel.chamber, panel.positions
    spem, cube = a.data.latest("spem"), a.data.latest("map")
    r = dock.handle({"action": "goto", "path": spem.path, "x": 210.0, "y": 60.0})
    assert r["html"] and "set-point" in r["summary"] and dock.last["from"] == "SPEM"
    assert dock.last["target_positions"]["pix"] == 150.0
    r = dock.handle({"action": "direction", "path": cube.path, "p1": [0.0, 0.0], "p2": [5.0, 0.0], "across": False})
    assert abs(abs(dock.last["delta_srn"]) - 90.0) < 1e-3
    r = dock.handle({"action": "axis", "path": cube.path, "cursor": [3.0, -2.0]})
    assert dock.last["from"] == "map point"
    with pytest.raises(ValueError):
        dock.handle({"action": "goto", "path": "", "x": 0, "y": 0})
    from beamtime_assistant.twin_app import TwinWindow
    twin = TwinWindow(a, dock)
    assert all(b.isEnabled() for b in twin.buttons) and twin.values["srn"].text() != "–"
    twin.press(None)
    end = time.time() + 30
    while "Moving" in twin.status.text() and time.time() < end:
        q.processEvents()
        time.sleep(0.05)
    assert "moved" in twin.status.text()
    twin.close()
    panel.close()


def test_experimental_viewer_keeps_no_autosaves_and_asks_before_closing(monkeypatch):
    import types
    from beamtime_assistant import viewer_side
    app()
    asked, sent = [], []
    module = types.SimpleNamespace(autosave=lambda d, n: "file", offer_recovery=lambda: "offer",
                                   confirm_close=lambda: True, win=None)
    viewer_side.experiment_session(module, None)
    assert module.autosave(object(), "x") is None and module.offer_recovery() is None
    monkeypatch.setattr(viewer_side, "ask", lambda action, **kw: sent.append(action) or {"ok": True})
    for answer in (qt.QtWidgets.QMessageBox.No, qt.QtWidgets.QMessageBox.Yes):
        monkeypatch.setattr(qt.QtWidgets.QMessageBox, "question",
                            staticmethod(lambda *a, answer=answer, **k: asked.append(a[2]) or answer))
        closed = module.confirm_close()
        assert closed is (answer == qt.QtWidgets.QMessageBox.Yes)
    assert "main panel" in asked[0] and "stay open" in asked[0] and sent == ["viewer_closed"]


def _pump(q, seconds=0.3):
    import time
    end = time.time() + seconds
    while time.time() < end:
        q.processEvents()
        time.sleep(0.02)


def test_main_panel_cards_open_their_windows_and_closing_it_closes_them_all(make_assistant, tmp_path):
    from beamtime_assistant._vendor.quickalignment.core.geometry import STANDARD_PLATE
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    panel.ask_setup = lambda *args, **kw: (STANDARD_PLATE, "capillary")
    panel.show()
    assert list(panel.cards) == ["samples", "viewer", "assistant", "motors", "positions", "acquisition"]
    assert [panel.cards[k].button.text() for k in panel.cards] == ["Open"] * 6
    # the data folder is set in the panel (not in the plate dialog): made if missing, journal entry, no ARPES viewer yet
    folder = tmp_path / "beamtime" / "day1"
    assert panel.set_data_folder(str(folder)) and a.data.path == str(folder) and folder.is_dir()
    assert panel.folder_edit.text() == str(folder)
    assert not panel.set_data_folder("") and panel.folder_edit.text() == str(folder)
    assert any(e["type"] == "data_folder" for e in a.journal.entries)
    # the children
    qa = panel.open_samples()
    assert qa.isVisible() and panel.samples is qa and panel.open_samples() is qa     # one window, raised again
    motors, positions = panel.open_motors(), panel.open_positions()
    assert motors.isVisible() and positions.isVisible()
    assert panel.chamber.ctx.windows and panel.open_count() >= 4
    qa.close()                                           # a child closed alone: the card opens it again
    _pump(q)
    assert not qa.isVisible()
    assert panel.open_samples() is not qa
    # closing the main panel closes every child and ends the program's windows
    panel.close()
    _pump(q)
    from PyQt5 import sip
    assert sip.isdeleted(motors) or not motors.isVisible()          # Motor positions deletes itself when closed
    assert sip.isdeleted(positions) or not positions.isVisible()
    assert not panel.chamber.ctx.windows and not (panel.samples is not None and panel.samples.isVisible())
    assert a.journal.recent(1)[0]["type"] == "end"


def _acquisition_in(tmp_path, monkeypatch):
    """Python Control's scan engine writing into tmp_path (never into the copy's scan_results/)."""
    import sys
    from beamtime_assistant.ui.chamber import APPS
    if APPS not in sys.path:
        sys.path.append(APPS)
    from acquisition import engine
    results = str(tmp_path / "scan_results")
    monkeypatch.setattr(engine, "RESULTS", results)
    monkeypatch.setattr(engine, "LIVE_DIR", str(tmp_path / "scan_results" / "_live"))
    return engine


def test_data_acquisition_card_opens_python_controls_windows_and_runs_nothing(make_assistant, tmp_path, monkeypatch):
    from beamtime_assistant.ui.main_panel import MainPanel
    engine = _acquisition_in(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(engine.ScanManager, "start_queue", lambda self, *a, **k: started.append((a, k)))
    q = app()
    panel = MainPanel(make_assistant(), confirm=False, guard=None)
    panel.acquisition.bind_viewer = False
    panel.show()
    acq = panel.acquisition
    assert acq.backend == "simulation" and acq.ctx is None                  # built when the card is first opened
    launcher = panel.open_acquisition()
    assert launcher.isVisible() and "simulation" in launcher.windowTitle() and not acq.read_only
    from widgets import style
    assert launcher.styleSheet() == style.SHEET                             # Python Control's cards, as there
    assert panel.open_acquisition() is launcher                             # one launcher, raised again
    # Python Control's own cards, unchanged; opening each sends nothing and starts no scan nor dry run
    assert launcher.keys[:5] == ["@analyser", "spem", "focus", "map_cut", "photon_energy"] and "@recording" in launcher.keys
    for key in ("map_cut", "spem", "beamline_alignment", "@custom", "@recording"):
        assert launcher.open_key(key) is not None
        _pump(q, 0.2)
    assert not started and acq.ctx.scans.status()["state"] == "idle"
    assert all(w.styleSheet() == style.SHEET for w in acq.ctx.windows.values())
    assert not os.path.exists(os.path.join(engine.RESULTS, "_dry_run"))
    assert panel.open_count() >= 3
    panel.refresh()
    assert panel.cards["acquisition"].facts.text() == "simulation"
    panel.close()
    _pump(q)
    assert acq.window is None and not acq.ctx.windows


def test_data_acquisition_on_tango_is_read_only(make_assistant, tmp_path, monkeypatch):
    from beamtime_assistant.ui.acquisition import Acquisition, acquisition_backend
    _acquisition_in(tmp_path, monkeypatch)
    assert acquisition_backend({"backend": "twin"}) == "simulation"
    assert acquisition_backend({"backend": "tango"}) == "tango"
    from tango_access import gateway as gw_module
    from tango_access.backend_sim import SimBackend
    real = gw_module.make_gateway

    def fake(settings, data):                       # no Tango here: the simulated devices, with the tango settings
        assert settings["read_only"] is True and settings["allow_unlock_in_ui"] is False
        return real(dict(settings, backend="simulation"), data)
    monkeypatch.setattr(gw_module, "make_gateway", fake)
    app()
    acq = Acquisition(make_assistant())
    acq.backend = "tango"                                    # as with "backend": "tango" in configs/assistant.json
    acq.bind_viewer = False
    w = acq.open()
    assert acq.read_only and acq.ctx.gateway.read_only and "read only" in w.windowTitle()
    with pytest.raises(Exception):
        acq.ctx.scans.start("map_cut", {})                   # a real scan is refused while read only
    acq.close_all()
    assert isinstance(acq.ctx.gateway.backend, SimBackend)


def test_main_panel_asks_before_closing_what_is_open(make_assistant, monkeypatch):
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    panel = MainPanel(make_assistant(), guard=None)
    panel.show()
    panel.open_motors()
    answers = [qt.QtWidgets.QMessageBox.No, qt.QtWidgets.QMessageBox.Yes]
    monkeypatch.setattr(qt.QtWidgets.QMessageBox, "question", lambda *args, **kw: answers.pop(0))
    panel.close()
    assert panel.isVisible() and not panel._closing and panel.chamber.ctx.windows       # No: everything stays
    panel.close()
    _pump(q)
    assert not panel.isVisible() and not panel.chamber.ctx.windows and not answers


def test_samples_done_fills_the_targets_of_the_positions_window(make_assistant):
    from beamtime_assistant._vendor.quickalignment.core.geometry import STANDARD_PLATE
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    info = a.world.write_inputs()
    panel = MainPanel(a, heights=True, confirm=False, guard=None)
    panel.ask_setup = lambda *args, **kw: (STANDARD_PLATE, "capillary")
    assert panel.positions.target.count() == 0
    qa = panel.open_samples()
    qa.set_session(Session.load(info["session"]))
    qa.done_button.click()
    assert a.heights_exact is True and panel.placed
    assert panel.positions.target.count() >= 2 and panel.positions.target.itemText(0) == "FlakeA"
    panel.refresh()
    assert "samples" in panel.cards["samples"].facts.text()
    assert not qa.isVisible()                            # done closes the window; the card opens it again
    panel.close()


def test_a_second_start_brings_the_open_main_panel_to_the_front(make_assistant):
    from beamtime_assistant.ui import single_instance
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    key = "test-" + str(id(make_assistant))
    assert not single_instance.show_running(key)         # nothing open yet
    panel = MainPanel(make_assistant(), confirm=False, guard=key)
    asked = []
    panel.guard.show_requested.connect(lambda: asked.append(1))
    panel.show()
    panel.showMinimized()
    import threading
    out = []
    t = threading.Thread(target=lambda: out.append(single_instance.show_running(key)))
    t.start()
    end = __import__("time").time() + 10
    while t.is_alive() and __import__("time").time() < end:
        q.processEvents()
    t.join()
    _pump(q)
    assert out == [True] and asked == [1]
    assert not panel.isMinimized()
    panel.close()
    _pump(q)
    assert not single_instance.show_running(key)         # closed: the next start opens a new panel


def test_closing_arpes_viewer_leaves_the_main_panel_open(make_assistant):
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    panel = MainPanel(make_assistant(), confirm=False, guard=None)
    panel.viewer_up = True
    r = panel.positions.handle({"action": "viewer_closed"})
    assert r["ok"] if "ok" in r else True
    assert panel.viewer_up is False and not panel._closing
    panel.close()


def test_ai_assistant_is_a_window_of_the_main_panel_and_monitors_the_cards(make_assistant):
    from PyQt5 import sip
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    w = panel.open_assistant()
    assert w.isVisible() and panel.open_assistant() is w and not panel.viewer_up     # no ARPES viewer needed
    assert not panel._viewer_busy and panel.link.proc is None
    assert w.checks and "status()" in w.prompt.toPlainText()                         # options and prompt
    a.journal.add("note", text="hello")
    _pump(q)
    assert "hello" in w.journal.toPlainText()
    assert a.data.path in w.monitor["data"].text() and "not started" in w.monitor["viewer"].text()
    assert "not done yet" in w.monitor["samples"].text()
    w.toggle_pause()
    assert panel.positions.agent.paused
    panel.refresh()
    assert "paused" in panel.cards["assistant"].facts.text()
    panel.close()
    _pump(q)
    assert sip.isdeleted(w) or not w.isVisible()


def test_arpes_viewer_has_no_buttons_of_the_main_panel_any_more():
    from beamtime_assistant import viewer_side
    assert not hasattr(viewer_side, "AssistantPanel") and not hasattr(viewer_side, "add_window_buttons")


def test_motor_positions_read_tango_when_asked_and_never_write(make_assistant, monkeypatch):
    import json
    from beamtime_assistant.ui import chamber as chamber_module
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    assert chamber_module.positions_source({}) == "file"
    with pytest.raises(ValueError):
        chamber_module.positions_source({"python_control": {"positions_from": "usb"}})
    # without PyTango (or TANGO_HOST) it falls back to the file, and says so
    a = make_assistant(python_control={"positions_from": "tango"}, tango={"tango_host": ""})
    monkeypatch.delenv("TANGO_HOST", raising=False)
    panel = MainPanel(a, confirm=False, guard=None)
    assert panel.chamber.source == "file" and "Tango not available" in panel.chamber.note
    panel.close()
    # with a Tango backend: read through it, nothing written
    path = chamber_module.control_path(a.settings)
    with open(path + "/config/acquisition.json", encoding="utf-8") as fh:
        acquisition = json.load(fh)

    class FakeTango(chamber_module.FileInfoBackend):
        name = "tango"

        def __init__(self, host, timeout):
            super().__init__(acquisition, "CAP S")
            self.host = "fake:10000"
            self.values = {"st": 1.5, "sz": 39.0, "optic": 61.5, "cps": 61.5, "hv": 100.0}

    import sys
    sys.path.append(path)
    import tango_access.backend_tango as bt
    monkeypatch.setattr(bt, "TangoBackend", FakeTango)
    a = make_assistant(python_control={"positions_from": "tango"})
    panel = MainPanel(a, confirm=False, guard=None)
    ch = panel.chamber
    assert ch.source == "tango" and not ch.note and ch.ctx.gateway.read_only
    assert ch.current() == {"st": 1.5, "sz": 39.0, "hv": 100.0, "optic": 61.5}
    ch.show_file({"st": 9.0}, "/data/x.nxs")             # a file does not change what the beamline says
    assert ch.current()["st"] == 1.5
    with pytest.raises(Exception):
        ch.ctx.gateway.write_attribute("i12-m-cx1/ex/sample-mt_st", "position", 1.0)
    assert "Tango" in panel.cards["motors"].facts.text() or panel.refresh() is None
    panel.refresh()
    assert "Tango" in panel.cards["motors"].facts.text()
    panel.close()


def test_python_control_launch_and_hidden_ai_assistant(make_assistant, monkeypatch):
    """Beamline servers: "python_control": {"launch": [...]} makes Motor positions and Data acquisition start Python
    Control's own program (one window for both programs, no read-only copy); "ui": {"ai_assistant": false} hides the
    AI assistant card."""
    import subprocess
    from beamtime_assistant.ui.main_panel import MainPanel
    started = []

    class FakePopen:
        def __init__(self, command, **kwargs):
            started.append(command)
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    app()
    a = make_assistant(python_control={"path": "", "positions_from": "file", "launch": ["run.sh", "control", "--tango"]},
                       ui={"ai_assistant": False})
    panel = MainPanel(a, confirm=False, guard=None)
    panel.refresh()
    assert "assistant" not in panel.cards
    assert list(panel.cards) == ["samples", "viewer", "motors", "positions", "acquisition"]
    panel.open_motors()
    panel.open_acquisition()
    assert started == [["run.sh", "control", "--tango", "--module", "chamber"],
                       ["run.sh", "control", "--tango", "--module", "acquisition"]]
    assert not panel.chamber.ctx.windows and panel.acquisition.ctx is None       # no copy opened in this program
    assert panel.cards["motors"].facts.text() == "Python Control's program"
    panel.shutdown()


def test_arpes_viewer_dialogs_put_yes_left(monkeypatch):
    """The ARPES viewer started by the assistant (viewer_app): its widget style is ARPES viewer's own
    (platform_style.apply_style), then its dialogs get Yes / OK on the left, No / Cancel on the right
    (QDialogButtonBox.WinLayout), as Python Control's windows; the copy in _apps is not edited."""
    import types
    from beamtime_assistant import viewer_app, viewer_side
    q = app()
    monkeypatch.syspath_prepend(viewer_app.APPS)
    from arpes_viewer.ui.common import platform_style
    monkeypatch.setattr(platform_style, "apply_style", lambda a: a.setStyle("Fusion"))
    fake = types.SimpleNamespace(Ui_MainWindow=type("U", (), {"setupUi": lambda self, w: None}))
    windows = types.SimpleNamespace(ViewerWindow=type("V", (), {"build_toolbar": lambda self, extra=(): None}))
    monkeypatch.setattr(viewer_side, "experiment_session", lambda *a: None)
    viewer_side.install(fake, types.SimpleNamespace(InitializeUIWidgets=lambda: {}), windows)
    q.setStyle("Windows")
    platform_style.apply_style(q)                       # what ARPES viewer's main() calls
    layout = q.style().styleHint(qt.QtWidgets.QStyle.SH_DialogButtonLayout)
    assert layout == qt.QtWidgets.QDialogButtonBox.WinLayout
    assert q.style().baseStyle().objectName().lower() == "fusion"      # its own widget style kept
    box = qt.QtWidgets.QMessageBox(qt.QtWidgets.QMessageBox.Question, "Close", "Close?",
                                   qt.QtWidgets.QMessageBox.Yes | qt.QtWidgets.QMessageBox.No)
    box.show()
    q.processEvents()
    yes, no = box.button(qt.QtWidgets.QMessageBox.Yes), box.button(qt.QtWidgets.QMessageBox.No)
    assert yes.mapToGlobal(yes.rect().topLeft()).x() < no.mapToGlobal(no.rect().topLeft()).x()
    box.close()
    qt.yes_first(q)


def test_arpes_viewer_starts_in_the_beamline_data_folder(tmp_path, monkeypatch):
    """ARPES viewer (started by the assistant) starts in the data storage's spool folder of this beamtime: the one
    Python Control read from the RecordingManager (~/.antares_data_paths.json), else the newest project folder of
    the spool root; a folder it remembers inside it is kept; nothing reachable: unchanged."""
    import json
    import types
    from beamtime_assistant import viewer_side
    spool = tmp_path / "spool" / "20262169"
    (spool / "python_control").mkdir(parents=True)
    paths = tmp_path / "paths.json"
    monkeypatch.setenv("ANTARES_DATA_PATHS_FILE", str(paths))

    class Line(object):
        def __init__(self, text):
            self.text = text

        def displayText(self):
            return self.text

        def setText(self, text):
            self.text = text

    def start(remembered):
        module = types.SimpleNamespace(InitializeUIWidgets=lambda: {"FilePathLE": remembered},
                                       ui=types.SimpleNamespace(FilePathLE=Line(remembered)))
        viewer_side.start_in_beamline_data(module)
        module.InitializeUIWidgets()
        return module.ui.FilePathLE.displayText()

    monkeypatch.setattr(viewer_side, "beamline_data_folder", lambda: "")
    assert start("/home/x") == "/home/x"
    monkeypatch.undo()
    monkeypatch.setenv("ANTARES_DATA_PATHS_FILE", str(paths))
    paths.write_text(json.dumps({"project": "20262169", "spool": str(spool), "ruche": "/nowhere"}))
    assert start("/home/x") == str(spool)
    assert start(str(spool / "python_control")) == str(spool / "python_control")
    paths.write_text(json.dumps({"project": "20262169", "spool": str(spool), "sub_directory": "python_control"}))
    assert start("/home/x") == str(spool / "python_control")
    paths.write_text(json.dumps({"spool": "/not/mounted"}))
    from beamtime_assistant import settings
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "acquisition.json").write_text(json.dumps({"data_sync": {"spool_root": str(tmp_path / "spool")}}))
    monkeypatch.setattr(settings, "CONFIGS", configs)
    assert viewer_side.beamline_data_folder() == str(spool)
