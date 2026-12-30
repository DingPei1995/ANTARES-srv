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
    assert "detcorr" in tools
    assert not {"background", "figure", "smooth", "derivative", "curvature", "stack"} & set(tools)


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
    # a display of the sample configuration: nothing that adds, deletes, moves or changes heights; Set SN by eye stays
    shown = {b.text() for b in qa.editor.findChildren(qt.QtWidgets.QPushButton) if not b.isHidden()}
    assert not shown & set(workbench.EDITING_BUTTONS) and not qa.editor.height_box.isVisibleTo(qa)
    assert any(b.text().startswith("Set SN") for b in workbench.sn_box(qa).findChildren(qt.QtWidgets.QPushButton))
    shown_tools = [bar.widgetForAction(act).text() for bar in qa.findChildren(qt.QtWidgets.QToolBar)
                   for act in bar.actions() if act.isVisible()
                   and isinstance(bar.widgetForAction(act), qt.QtWidgets.QToolButton)]
    assert shown_tools == [], shown_tools                                     # no New, Open, Save, Change plate
    assert qa.editor.table.editTriggers() == qt.QtWidgets.QAbstractItemView.NoEditTriggers
    n = len(qa.editor.layout_model.samples)
    from PyQt5.QtTest import QTest
    viewport = qa.editor.view.viewport()
    QTest.mousePress(viewport, qt.QtCore.Qt.LeftButton, pos=qt.QtCore.QPoint(20, 20))
    QTest.mouseMove(viewport, qt.QtCore.QPoint(120, 120))
    QTest.mouseRelease(viewport, qt.QtCore.Qt.LeftButton, pos=qt.QtCore.QPoint(120, 120))
    QTest.keyClick(qa.editor.view, qt.QtCore.Qt.Key_Delete)
    assert len(qa.editor.layout_model.samples) == n                               # nothing drawn, nothing deleted
    qa.done_button.click()
    assert asked and done_called and a.heights_exact is False
    assert a.stage.target_names()[:2] == ["FlakeA", "FlakeB"]
    assert (tmp_path / "data" / "plate_session.json").exists()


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
    # "positions": Targets & positions, QuickAlignment's own window; no sample configuration chosen here: the Quick
    # sample rotation (without pre-setup) only
    r = dock.handle({"action": "show", "window": "positions"})
    assert panel.targets is not None and panel.targets.isVisible() and not dock.isVisible()
    assert panel.targets.tabs.currentWidget() is panel.targets.quick_rotation and "targets" in r["summary"]
    assert panel.targets.tabs.count() == 1
    dock.handle({"action": "show", "window": "chamber"})
    assert window.isVisible()
    window.force_close = True
    window.close()                                       # closed by the person: "show" opens it again
    q.processEvents()
    assert dock.handle({"action": "show", "window": "chamber"})["summary"].startswith("Motor positions")
    with pytest.raises(ValueError):
        dock.handle({"action": "twin"})                 # the twin is not part of the experiment's windows
    panel.close()


def test_previous_scans_are_offered_to_targets_and_positions_and_arpes_viewer_sends_nothing(twin_l2, monkeypatch):
    """ARPES viewer sends no positions any more (2026-12-04): its goto / direction / axis requests are unknown.
    Targets & positions offers the earlier scans of the data folder ("From a previous scan…"): the one chosen puts
    the stage positions of the file into the fields, nothing moves; then the twin's own window moves the twin."""
    import dataclasses
    import time
    from beamtime_assistant.ui.main_panel import MainPanel
    from beamtime_assistant.ui import move_measure
    q = app()
    a = twin_l2
    for step in ("setup_demo", "start", "go_to_target", "spem_rough", "correct_and_go", "spem_fine", "map"):
        a.exp.run(step)
    panel = MainPanel(a, confirm=False, guard=None)
    dock = panel.positions
    spem = a.data.latest("spem")
    for action in ("goto", "direction", "axis"):
        with pytest.raises(ValueError):
            dock.handle({"action": action, "path": spem.path, "x": 0, "y": 0})
    t = panel.targets_window()
    candidates = move_measure.previous_scans(a.data)
    assert candidates and all({"st", "sz", "sn", "srn", "srz"} <= set(c["positions"]) for c in candidates)
    assert any("spem" in c["title"] for c in candidates)
    picked = [c for c in candidates if "spem" in c["title"]][0]
    monkeypatch.setattr(move_measure, "choose_scan", lambda parent, cands: picked)   # the person's choice
    t.stage.motors.set_value(dataclasses.replace(t.stage.motors.value(), st=0.0, srn=0.0))
    t.previous_stage_button.click()
    m = t.stage.motors.value()
    assert abs(m.st - picked["positions"]["st"]) < 1e-3 and abs(m.srn - picked["positions"]["srn"]) < 1e-3
    t.previous_rotation_button.click()
    assert abs(t.rotation.measured.value().srz - picked["positions"]["srz"]) < 1e-3
    from beamtime_assistant.twin.app import TwinWindow  # it moves to the 'go to' row of Targets & positions
    twin = TwinWindow(panel)
    goto = move_measure.positions_of(t)
    assert all(b.isEnabled() for b in twin.buttons) and twin.values["srn"].text() == f"{goto['srn']:.3f}"
    card = twin.findChild(qt.QtWidgets.QFrame, "card")                # its card: "Go to position of Targets & positions"
    assert twin.source.text().startswith("from ") and "Targets & positions" in card.title.text()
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
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    a = make_assistant()
    info = a.world.write_inputs()
    panel = MainPanel(a, confirm=False, guard=None)
    panel.ask_config = lambda parent: info["session"]
    panel.show()
    assert list(panel.cards) == ["optics", "samples", "positions", "viewer", "acquisition", "motors", "assistant"]
    assert [panel.cards[k].button.text() for k in panel.cards] == ["Open"] * 7
    assert panel.cards["optics"].optic_box if hasattr(panel.cards["optics"], "optic_box") else panel.optic_box.count() == 3
    # no connection needed in the twin: a local data folder instead, the cards open
    assert not panel.connection_required() and panel.data_ready() and panel.folder_row.isVisibleTo(panel)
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
    assert motors.isVisible() and positions.isVisible() and positions is panel.targets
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
    assert panel.targets is None
    assert not panel.chamber.ctx.windows and not (panel.samples is not None and panel.samples.isVisible())
    assert a.journal.recent(1)[0]["type"] == "end"


def test_data_acquisition_opens_in_this_program_with_the_data_storage_of_the_main_panel(make_assistant):
    """Data acquisition (owner, 2026-12-02): Python Control's own launcher, in this process, on its own context; its
    data line sends the person to the main panel's Data storage (the same connection, ruche_link.current())."""
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    panel = MainPanel(make_assistant(), confirm=False, guard=None)
    assert panel.storage is not None and panel.storage.connect_button.isEnabled()     # Data storage at the top
    assert panel.storage.folder_button.isHidden() and panel.storage.refresh_button.isHidden()    # the main panel's
    assert not panel.folder_quick.isHidden()                                                     # button instead
    w = panel.open_acquisition()
    _pump(q, 0.3)
    assert w is not None and w.isVisible() and panel.open_acquisition() is w          # one window, raised again
    assert "@recording" not in w.cards and w.data_button.text() == "Show in the Beamtime Assistant"
    assert panel.acq.ctx.data_storage_host == panel.show_data_storage
    assert panel.acq.ctx.gateway.backend.name == "twin"                               # the twin: its own world
    from acquisition import ruche_link
    assert panel.acq.link() is ruche_link.current() is panel.storage.link
    w.data_button.click()
    panel.refresh()
    assert panel.cards["acquisition"].facts.text() == "open"
    panel.shutdown()
    _pump(q, 0.2)
    assert not panel.acq.is_open() and panel.acq.guard is None and not panel.acq.ctx.windows


def test_cards_locked_until_the_project_folder_is_connected(make_assistant, monkeypatch):
    """On the beamline servers (connection required): Samples & devices, ARPES viewer and Data acquisition greyed
    until Data storage is connected; then they open."""
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    state = {"connected": False}
    monkeypatch.setattr(panel.acq, "required", lambda: True)
    monkeypatch.setattr(panel.acq, "connected", lambda: state["connected"])
    asked = []
    panel.ask_config = lambda parent: asked.append(1)
    panel.refresh()
    locked = {k for k, c in panel.cards.items() if not c.button.isEnabled()}
    assert locked == {"samples", "viewer", "acquisition"}    # positions: the quick rotation without a configuration
    assert panel.open_samples() is None and panel.open_acquisition() is None and not asked
    assert "Data storage" in panel.info.text()
    state["connected"] = True
    panel.refresh()
    assert all(c.button.isEnabled() for k, c in panel.cards.items() if k not in ("optics", "positions"))
    assert any(e["type"] == "data_connection" for e in a.journal.entries)
    panel.shutdown()


def test_current_optics_is_one_global_setting(make_assistant, tmp_path):
    """Current optics: Zone plate + OSA, Capillary, Macro mirror; written for every program (Python Control's
    config/current_optics.py: Data acquisition's anti-collision reads it); QuickAlignment's model follows."""
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    assert [panel.optic_box.itemText(i) for i in range(panel.optic_box.count())] == [
        "Zone plate + OSA", "Capillary", "Macro mirror"]
    from config import current_optics
    from acquisition import preflight
    assert panel.set_optic("Zone plate") == current_optics.ZONE_PLATE
    assert current_optics.read() == current_optics.ZONE_PLATE and a.beamline.optic_axis == "ZP S"
    assert a.stage.optic == "zone plate + OSA" and preflight.settings({})["optic"] == "ZP"
    panel.set_optic("capillary")
    assert a.beamline.optic_axis == "CAP S" and a.stage.optic == "capillary"
    assert panel.cards["optics"].facts.text() == "global · Capillary"
    panel.acq.context()                                  # Data acquisition's scan manager (setup follows the optic)
    assert panel.acq.ctx.scans.setup == "normal"
    panel.set_optic("macro mirror")                      # = no optic: ZP, OSA and capillary parked
    assert preflight.settings({})["optic"] == "None" and "no optic" in panel.info.text().lower()
    assert panel.acq.ctx.scans.setup == "beam_no_optic" and a.stage.no_optic
    check = a.stage.collision_check(a.exp.positions(), None)
    assert check.get("no_optic") and check["collision"] == []           # the plate against the analyser only
    panel.set_optic("capillary")
    assert panel.acq.ctx.scans.setup == "normal" and not a.stage.no_optic
    panel.set_optic("macro mirror")
    assert any(e["type"] == "optic" for e in a.journal.entries)
    again = MainPanel(a, confirm=False, guard=None)                   # read back at the next start
    assert again.optic == current_optics.MACRO_MIRROR
    again.shutdown()
    panel.shutdown()


def test_sample_configurations_of_the_connected_folder(tmp_path):
    """Samples & devices offers the sample configurations: a proposal, every .json of the WHOLE project with its
    subfolder (looked for on Ruche now, fetched when chosen); com-antares, those of the folder of the new files;
    not connected, those of the local data folder."""
    import types
    from beamtime_assistant.ui import workbench
    asked = []
    proposal = types.SimpleNamespace(connected=True, direct=False, root="/ruche/2026", sample="Run5/data",
                                     files=[["Run5/data/scan_1.nxs", 5e6, 30.0]],
                                     find_files=lambda ends: asked.append(ends) or [
                                         ["Configs/plate_B.json", 800, 40.0], ["Run5/plate_A.json", 900, 20.0]],
                                     fetch=lambda rel: "/spool/cache/" + rel)
    configs = workbench.sample_configs(proposal)
    assert asked == [(".json",)] and [(c["name"], c["where"]) for c in configs] == [("plate_B.json", "Configs"),
                                                                                  ("plate_A.json", "Run5")]
    assert workbench.local_copy(configs[0], proposal) == "/spool/cache/Configs/plate_B.json"
    commissioning = types.SimpleNamespace(connected=True, direct=True, root="/soleil/com-antares", sample="S1",
                                          files=[["S1/a.json", 900, 20.0], ["S1/scan.nxs", 5e6, 30.0],
                                                 ["S1/.hidden.json", 10, 50.0]],
                                          find_files=lambda ends: asked.append("never") or [])
    assert [c["name"] for c in workbench.sample_configs(commissioning)] == ["a.json"] and "never" not in asked
    (tmp_path / "day1").mkdir()
    (tmp_path / "day1" / "s.json").write_text("{}")
    (tmp_path / "x.nxs").write_text("")
    local = workbench.sample_configs(None, str(tmp_path))
    assert [c["name"] for c in local] == ["s.json"] and local[0]["path"].endswith("s.json")


def test_closing_asks_whether_to_keep_the_project_and_the_next_start_goes_back_to_it(make_assistant, tmp_path,
                                                                                     monkeypatch):
    """Owner, 2026-12-07: closing with a project connected always asks: Cancel, "Close, keep the project" (the next
    start connects again to the same folder; a proposal asks only its password) or "Close and disconnect"."""
    from acquisition import ruche_link
    from beamtime_assistant.ui.main_panel import MainPanel
    q = app()
    roots = tmp_path / "ruche"
    for sub in ("users", "soleil/com-antares/2026/Run5", "spool"):
        (roots / sub).mkdir(parents=True)
    monkeypatch.setattr(ruche_link, "_LINK", ruche_link.RucheLink(
        str(roots / "users"), str(roots / "soleil"), str(roots / "spool"), state_file=str(tmp_path / "link.json")))
    monkeypatch.setattr(ruche_link, "required", lambda config, backend, users_root=None: True)
    link = ruche_link.current()
    link.connect("com-antares")
    link.set_sample("2026/Run5", "R5")
    panel = MainPanel(make_assistant(), guard=None)
    panel.show()
    asked = []
    panel.ask_close = lambda where: asked.append(where) or ""                 # Cancel
    panel.close()
    assert panel.isVisible() and link.connected and asked == [str(roots / "soleil/com-antares/2026/Run5")]
    panel.ask_close = lambda where: "keep"
    panel.close()
    _pump(q)
    assert not panel.isVisible() and not link.connected
    assert link.last()["sample"] == "2026/Run5" and link.last()["prefix"] == "R5"
    again = MainPanel(make_assistant(), guard=None)                         # the next start
    _pump(q)
    assert link.connected and link.sample == "2026/Run5" and link.prefix == "R5" and again.data_ready()
    again.show()
    again.ask_close = lambda where: "disconnect"
    again.close()
    _pump(q)
    assert not link.connected and link.last() == {}
    third = MainPanel(make_assistant(), confirm=False, guard=None)
    _pump(q)
    assert not link.connected                                              # forgotten: not connected again
    third.shutdown()


def test_main_panel_changes_the_folder_of_the_new_files_without_reconnecting(make_assistant, monkeypatch):
    """Change folder / prefix… (main panel, under Data storage): Python Control's folder window, no reconnection;
    greyed while not connected or while a scan runs."""
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    panel = MainPanel(make_assistant(), confirm=False, guard=None)
    panel.refresh()
    assert not panel.folder_quick.isEnabled() and "connect the project" in panel.folder_line.text()
    assert panel.change_folder() is False
    link = panel.acq.link()
    monkeypatch.setattr(panel.acq, "connected", lambda: True)
    monkeypatch.setattr(type(link), "connected", property(lambda self: True))
    link.root, link.sample, link.prefix, link.project = "/ruche/20260700", "Run5/S1", "S1", "20260700"
    chosen = []
    monkeypatch.setattr(panel.storage, "_choose_folder", lambda: chosen.append(1) or True)
    panel.refresh()
    assert panel.folder_quick.isEnabled() and "/ruche/20260700/Run5/S1/S1_" in panel.folder_line.text()
    assert panel.change_folder() is True and chosen == [1]
    assert any(e["type"] == "data_folder_changed" for e in panel.a.journal.entries)
    monkeypatch.setattr(panel, "scan_running", lambda: True)
    panel.refresh()
    assert not panel.folder_quick.isEnabled()
    monkeypatch.setattr(type(link), "connected", property(lambda self: self.access is not None))
    panel.shutdown()
    link.root = link.sample = link.prefix = link.project = ""      # the link of this process, as it was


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
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    info = a.world.write_inputs()
    panel = MainPanel(a, heights=True, confirm=False, guard=None)
    panel.ask_config = lambda parent: info["session"]          # chosen from the connected folder
    assert panel.positions.target.count() == 0
    qa = panel.open_samples()
    assert len(qa.editor.layout_model.samples) == len(Session.load(info["session"]).layout.samples)
    qa.done_button.click()
    assert a.heights_exact is True and panel.placed
    assert panel.positions.target.count() >= 2 and panel.positions.target.itemText(0) == "FlakeA"
    panel.refresh()
    assert "samples" in panel.cards["samples"].facts.text()
    assert not qa.isVisible()                            # done closes the window; the card opens it again
    # ... and opens Targets & positions: QuickAlignment's Stage & Optics and Rotate sample, the targets page
    t = panel.targets
    assert t is not None and t.isVisible()
    assert [t.tabs.tabText(i) for i in range(t.tabs.count())] == ["Stage && Optics", "Rotate sample"]
    assert t.editor.layout_model is a.stage.session.layout          # the plate of Samples & devices
    assert not t.stage.optic_type.isEnabled()            # the optic is Current optics'
    tools = [bar.widgetForAction(act).text() for bar in t.findChildren(qt.QtWidgets.QToolBar) for act in bar.actions()
             if act.isVisible() and isinstance(bar.widgetForAction(act), qt.QtWidgets.QToolButton)]
    assert tools == ["Configuration…", "Print / PDF"], tools      # + Print / PDF (2026-12-16, attached from here)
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
    """Beamline servers: "python_control": {"launch": [...]} makes Motor positions start Python Control's own program
    (one window for both programs, no read-only copy); Data acquisition always opens in this program (2026-12-02: its
    scans use the main panel's Data storage); "ui": {"ai_assistant": false} hides the AI assistant card."""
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
    assert list(panel.cards) == ["optics", "samples", "positions", "viewer", "acquisition", "motors"]
    panel.open_motors()
    w = panel.open_acquisition()
    # Motor positions: Python Control's own program; Data acquisition: in this program (the Data storage above)
    assert started == [["run.sh", "control", "--tango", "--module", "chamber"]]
    assert not panel.chamber.ctx.windows and w is not None and w.isVisible()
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
    """ARPES viewer (started by the assistant) starts in the folder of the data connection of Data acquisition: the
    folder of the new files (com-antares) or the private folder of the fetched copies (a proposal); a folder it
    remembers inside it is kept; no connection: unchanged."""
    import types
    from beamtime_assistant import viewer_side
    folder = tmp_path / "com-antares" / "2026" / "Run5"
    (folder / "sub").mkdir(parents=True)
    cache = tmp_path / "cache"
    cache.mkdir()
    module = viewer_side.ruche_link()

    class Line(object):
        def __init__(self, text):
            self.text = text

        def displayText(self):
            return self.text

        def setText(self, text):
            self.text = text

    def start(remembered):
        app = types.SimpleNamespace(InitializeUIWidgets=lambda: {"FilePathLE": remembered},
                                    ui=types.SimpleNamespace(FilePathLE=Line(remembered)))
        viewer_side.start_in_beamline_data(app)
        app.InitializeUIWidgets()
        return app.ui.FilePathLE.displayText()

    monkeypatch.setattr(module, "viewer_state", lambda state_file=None: {})
    assert viewer_side.beamline_data_folder() == "" and start("/home/x") == "/home/x"
    monkeypatch.setattr(module, "viewer_state", lambda state_file=None: {
        "root": str(tmp_path / "com-antares"), "sample": "2026/Run5", "direct": True, "cache": str(cache)})
    assert start("/home/x") == str(folder)
    assert start(str(folder / "sub")) == str(folder / "sub")
    monkeypatch.setattr(module, "viewer_state", lambda state_file=None: {
        "root": "/nfs/ruche-antares/antares-users/20260700", "sample": "A", "direct": False, "cache": str(cache)})
    assert start("/home/x") == str(cache)


def test_targets_and_positions_go_to_position(make_assistant, monkeypatch):
    """Targets & positions -> the motors: Go to position… is planned by the safety checks and confirmed in a box
    there (2026-12-03: no approval queue, no agent window); Cancel moves nothing; a plan with a problem is refused
    before anything is asked. The three rows: now (green, read live from the motors), go to (white), change.
    Nothing of Data acquisition is started from there."""
    import dataclasses
    from beamtime_assistant.ui.main_panel import MainPanel
    from beamtime_assistant.ui import move_measure
    q = app()
    a = make_assistant(autonomy="L1")
    info = a.world.write_inputs()
    panel = MainPanel(a, heights=True, confirm=False, guard=None)
    panel.ask_config = lambda parent: info["session"]
    panel.open_samples().done_button.click()
    t = panel.targets
    assert t.move_button.text() == "Go to position…" and t.move_button.isEnabled()
    assert not hasattr(t, "spem_button") and not hasattr(t, "map_button")
    now = a.exp.positions()
    m = t.stage.motors.value()
    goal = {k: float(now[k]) for k in ("st", "sz", "sn", "srn", "srz", "pix", "piy")}
    goal["pix"], goal["st"] = 120.0, goal["st"] + 0.2
    t.stage.motors.set_value(dataclasses.replace(m, **goal))
    t.stage.optic_pos.setValue(float(now["optic"]))
    assert abs(move_measure.positions_of(t)["pix"] - 120.0) < 1e-9 and "optic" in move_measure.positions_of(t)
    # the Go to panel says where: now / go to / change, from the last operation of the tabs above
    t.goto.refresh()
    col = [k for k, _ in move_measure.AXES].index("pix")
    assert t.goto.cell(1, col).text() == "120.0000" and float(t.goto.cell(2, col).text()) < 0
    assert "#c8e6c9" in t.goto.cell(0, col).styleSheet()            # now: green
    assert "#ffffff" in t.goto.cell(1, col).styleSheet() and "bold" in t.goto.cell(1, col).styleSheet()
    assert "border: none" in t.goto.cell(2, col).styleSheet() and "bold" in t.goto.cell(2, col).styleSheet()
    a.beamline.move([("PI Y", float(now["piy"]) + 1.0)])            # moved elsewhere: the now row follows by itself
    t.show()
    end = __import__("time").time() + 5
    piy = [k for k, _ in move_measure.AXES].index("piy")
    while abs(float(t.goto.cell(0, piy).text() or 0) - (now["piy"] + 1.0)) > 1e-3 and __import__("time").time() < end:
        _pump(q, 0.1)
    assert abs(float(t.goto.cell(0, piy).text()) - (now["piy"] + 1.0)) < 1e-3
    a.beamline.move([("PI Y", float(now["piy"]))])
    assert t.goto.kind == "stage" and "Stage" in t.goto.title.text()
    t.no_optic = True                                    # macro mirror: no optic axis is moved
    assert "optic" not in move_measure.positions_of(t)
    t.no_optic = False
    asked = []
    n = len(a.proposals.items)
    panel.move_measure.confirm = lambda qa, html: asked.append(html) or False        # Cancel
    assert panel.move_measure.move(t) is None and "Cancelled" in t.move_status.text()
    assert asked and "Steps, in this order" in asked[0] and "120.0000" in asked[0]
    _pump(q, 0.2)
    assert abs(a.exp.positions()["pix"] - now["pix"]) < 1e-6                         # nothing moved
    panel.move_measure.confirm = lambda qa, html: True                               # Move
    assert panel.move_measure.move(t) is True
    end = __import__("time").time() + 20
    while panel.move_measure.running.is_alive() and __import__("time").time() < end:
        _pump(q, 0.05)
    _pump(q, 0.3)
    assert abs(a.exp.positions()["pix"] - 120.0) < 1e-3 and "Moved" in t.move_status.text()
    assert len(a.proposals.items) == n and not a.proposals.pending()                # never the approval queue
    assert t.goto.button.isEnabled() and not t.goto.stop_button.isVisible()
    # Read the motors now: Stage && Optics and Rotate sample take the positions read from the motors
    t.read_stage_button.click()
    assert abs(t.stage.motors.value().pix - 120.0) < 1e-3 and "read now" in t.goto.text
    t.read_rotation_button.click()
    assert abs(t.rotation.measured.value().pix - 120.0) < 1e-3
    # Rotate sample computed last: Go to takes its new position
    t.rotation.new_srz.setValue(t.rotation.measured.value().srz + 10.0)
    next(b for b in t.rotation.findChildren(qt.QtWidgets.QPushButton) if b.text() == "Compute new position").click()
    assert t.goto.kind == "rotation" and abs(move_measure.positions_of(t)["srz"]
                                             - (t.rotation.measured.value().srz + 10.0)) < 1e-3
    # a refused plan (here: outside the beamline's limits of PI X): nothing proposed, nothing sent
    limits = a.beamline.limits
    monkeypatch.setattr(a.beamline, "limits", lambda axis: (0.0, 100.0) if axis == "PI X" else limits(axis))
    t.stage.motors.set_value(dataclasses.replace(t.stage.motors.value(), pix=110.0))
    asked.clear()
    panel.move_measure.confirm = lambda qa, html: asked.append(html) or True
    assert panel.move_measure.move(t) is None and not asked and "Refused" in t.move_status.text()
    monkeypatch.setattr(a.beamline, "limits", limits)
    panel.shutdown()


def test_targets_card_waits_for_a_sample_configuration_and_names_it(make_assistant, tmp_path):
    """Targets & positions: without a sample configuration, only QuickAlignment's Quick sample rotation (without
    pre-setup) tab; once one is chosen in Samples & devices its card shows, in blue at the bottom left,
    '<sub folder>/<file>' of that configuration, and the window has its samples (Stage & Optics, Rotate sample)."""
    import shutil
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    info = a.world.write_inputs()
    sub = os.path.join(a.data.path, "Configs", "Run5")
    os.makedirs(sub)
    config = os.path.join(sub, "plate_A.json")
    shutil.copy(info["session"], config)
    panel = MainPanel(a, confirm=False, guard=None)
    panel.refresh()
    card = panel.cards["positions"]
    assert card.button.isEnabled() and card.facts.text().startswith("no sample configuration yet")
    plates = []
    panel.ask_quick_plate = lambda parent, current: plates.append(current.name) or current     # the plate is asked
    quick = panel.open_positions()
    assert len(plates) == 1                                      # QuickAlignment's plate question, once
    assert panel.open_positions() is quick and len(plates) == 1
    assert quick is not None and quick.isVisible() and "quick" in panel.info.text().lower()
    assert quick.tabs.count() == 1 and quick.tabs.widget(0) is quick.quick_rotation
    assert "without pre-setup" in quick.tabs.tabText(0)
    # the same Read the motors now / From a previous scan… and Go to position… as with a sample configuration
    assert quick.read_quick_button.text() == "Read the motors now" and quick.move_button.text() == "Go to position…"
    now = a.exp.positions()
    asked = []
    panel.ask_found_sample = lambda parent, default: asked.append(default)      # "not saved"
    quick.read_quick_button.click()
    assert asked == ["Sample_1"] and panel.targets is quick and not panel.config_path
    m = quick.quick_rotation.measured.value()
    assert abs(m.st - now["st"]) < 1e-3 and abs(m.srn - now["srn"]) < 1e-3
    from beamtime_assistant.ui.move_measure import positions_of
    assert positions_of(quick) == {}
    quick.move_button.click()
    assert "Nothing to go to yet" in quick.move_status.text()
    panel.ask_config = lambda parent: config
    qa = panel.open_samples()
    panel.refresh()
    assert card.button.isEnabled() and card.facts.text() == "Configs/Run5/plate_A.json"
    assert "1565c0" in card.facts.styleSheet()
    assert panel.positions.target.count() >= 2                   # its samples, before Samples and devices done
    t = panel.open_positions()
    assert t is not None and t.isVisible() and t.editor.layout_model is a.stage.session.layout
    assert t is not quick and [t.tabs.widget(i) for i in range(t.tabs.count())] == [t.stage, t.rotation]
    qa.close()
    panel.shutdown()


def test_the_choice_of_a_sample_configuration_gives_its_sub_folder():
    from beamtime_assistant.ui import workbench
    assert workbench.config_label({"name": "a.json", "where": "Configs/2026"}) == "Configs/2026/a.json"
    assert workbench.config_label({"name": "a.json", "where": "."}) == "a.json"


def test_a_sample_found_in_the_quick_rotation_is_saved_as_the_sample_configuration(make_assistant, monkeypatch):
    """Targets & positions without a sample configuration: Read the motors now (the sample is found) asks whether
    to save its position; saved, a sample configuration of one sample at the point the optic focus gives is written
    and used: the card names it, the window has Stage & Optics and Rotate sample with that target."""
    import dataclasses
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    from beamtime_assistant.ui.main_panel import MainPanel
    app()
    a = make_assistant()
    panel = MainPanel(a, confirm=False, guard=None)
    panel.ask_quick_plate = lambda parent, current: current
    quick = panel.open_positions()
    rot = quick.quick_rotation
    # a point on the plate in focus: the optics reference of the configuration in use, as it was measured
    ref = quick.stage.record.optics
    found = dataclasses.replace(ref.motors, pix=150.0, piy=150.0)
    reads = {k: getattr(found, k) for k in ("st", "sz", "sn", "srn", "srz", "pix", "piy")}
    reads["optic"] = ref.optic_position
    monkeypatch.setattr(a.exp, "positions", lambda: dict(reads))
    panel.ask_found_sample = lambda parent, default: "FlakeQ"
    quick.read_quick_button.click()
    assert panel.config_path and os.path.exists(panel.config_path) and panel.placed
    saved = Session.load(panel.config_path)
    assert [s.name for s in saved.layout.samples] == ["FlakeQ"]
    t = panel.targets
    assert t is not quick and [t.tabs.widget(i) for i in range(t.tabs.count())] == [t.stage, t.rotation]
    assert "FlakeQ" in [t.stage.target_combo.itemText(i) for i in range(t.stage.target_combo.count())]
    panel.refresh()
    assert panel.cards["positions"].facts.text().endswith(os.path.basename(panel.config_path))
    assert any(e["type"] == "sample_found_saved" for e in a.journal.entries)
    panel.shutdown()


def test_targets_and_positions_follow_the_global_optic_and_ask_the_plate(make_assistant):
    """Owner, 2026-12-14: Zone plate + OSA chosen in Current optics, Targets & positions opened at once (no sample
    configuration) showed the capillary's configuration (the Assistant had started its stage session with the
    capillary of its settings) and did not ask which plate is mounted."""
    from beamtime_assistant.ui.main_panel import MainPanel, optics_module
    app()
    a = make_assistant()
    co = optics_module()
    co.write(co.ZONE_PLATE, by="test")
    a.stage.start(a.settings["plate"], "capillary")              # as the Assistant does with its settings' optic
    panel = MainPanel(a, confirm=False, guard=None)
    assert a.stage.session.record.optic_name == "zone plate"
    asked = []
    panel.ask_quick_plate = lambda parent, current: asked.append(current) is None and None   # cancelled
    assert panel.open_positions() is None and len(asked) == 1 and panel.targets is None
    from beamtime_assistant._vendor.quickalignment.core.geometry import PLATES
    gating = PLATES["gating"]
    panel.ask_quick_plate = lambda parent, current: gating
    quick = panel.open_positions()
    assert quick is not None and quick.stage.record.optic_name == "zone plate"
    assert quick.editor.layout_model.plate.name == gating.name and a.stage.session.layout.plate is gating
    panel.shutdown()


def test_print_or_pdf_on_the_main_panel_and_targets_and_positions(make_assistant, tmp_path, monkeypatch):
    """Print / PDF... (owner 2026-12-16, Python Control's widgets/printing.py): the main panel prints its picture and
    what its cards show; Targets & positions (QuickAlignment's window, not edited) gets the button from here."""
    from beamtime_assistant.ui.main_panel import MainPanel
    from widgets import printing
    q = app()
    asked = []
    monkeypatch.setattr(printing, "ask", lambda window, job, ctx=None, program="": asked.append((job, program)) or "ok")
    panel = MainPanel(make_assistant(), confirm=False, guard=None)
    panel.show()
    q.processEvents()
    assert panel.print_page() == "ok"
    job, program = asked[-1]
    assert job["title"] == "Beamtime Assistant - main panel" and not job["picture"].isNull()
    assert program.startswith("Beamtime Assistant (backend ")
    pdf = printing.save_pdf(job, str(tmp_path / "main.pdf"), printing.header_line(None, program))
    assert os.path.getsize(pdf) > 10000
    window = panel._positions_window()
    assert callable(getattr(window, "_antares_print", None))
    window._antares_print()
    assert asked[-1][0]["title"] == "Targets & positions"
    panel.close()
