"""The windows of the beamtime: QuickAlignment's Samples tab, Python Control's Main Chamber Positions on the
file backend, ARPES viewer's experiment tool panel."""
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


def test_setup_dialog_has_the_data_folder(tmp_path):
    from beamtime_assistant.ui import workbench
    app()
    dlg = workbench.setup_dialog("standard", "capillary", str(tmp_path))
    assert dlg.folder_edit.text() == str(tmp_path)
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
    from beamtime_assistant.ui.chamber import Chamber
    from beamtime_assistant.ui.viewer_link import ViewerLink
    from beamtime_assistant.ui.chamber import open_operation
    q = app()
    a = make_assistant()
    chamber, window, dock = open_operation(a, ViewerLink(a.settings))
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
    dock.hide()
    with pytest.raises(ValueError):
        dock.handle({"action": "twin"})                 # the twin is not part of the experiment's windows
    window.hide()


def test_dock_answers_arpes_viewer_buttons(twin_l2):
    """ARPES viewer's buttons (viewer_side.py) -> the Beamtime Assistant's window: the next positions, written into
    Main Chamber Positions; then the twin's own window moves the twin there."""
    import time
    from beamtime_assistant.ui.chamber import open_operation
    from beamtime_assistant.ui.viewer_link import ViewerLink
    q = app()
    a = twin_l2
    for step in ("setup_demo", "start", "go_to_target", "spem_rough", "correct_and_go", "spem_fine", "map"):
        a.exp.run(step)
    chamber, window, dock = open_operation(a, ViewerLink(a.settings))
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
    window.hide()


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
    assert "stops this experiment's assistance" in asked[0] and sent == ["quit"]


def test_workbench_ends_when_arpes_viewer_closes(make_assistant, monkeypatch):
    import time
    from beamtime_assistant.ui.chamber import open_operation
    from beamtime_assistant.ui.viewer_link import ViewerLink
    q = app()
    quits = []
    monkeypatch.setattr(qt.QtWidgets.QApplication, "quit", staticmethod(lambda: quits.append(1)))
    a = make_assistant()
    chamber, window, positions = open_operation(a, ViewerLink(a.settings))
    positions.handle({"action": "quit"})
    end = time.time() + 2
    while not quits and time.time() < end:
        q.processEvents()
        time.sleep(0.02)
    assert quits
    window.hide()
