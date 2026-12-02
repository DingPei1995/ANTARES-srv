"""Backend "manual" (test version for a PC without Tango and without data acquisition): positions from the files,
moves and scans made by the person on the beamline PC, the new files read from the data folder.

The beamline PC is played by a second assistant on the digital twin, writing its measurements into the same data
folder; a 'person' makes every move and measurement there, then presses Done."""
import os
import threading
import time

from conftest import BIG_ENVELOPE
from test_routine import follow

from beamtime_assistant.assistant import Assistant
from beamtime_assistant.control.beamline import STAGE_AXES


def _person(twin, manual, stop, log, done_first=False):
    """Do by hand (on the twin) what the manual assistant asks, then Done. done_first: press Done for a scan BEFORE
    measuring it (its file comes later). An error rejects the step (the test never waits on a dead thread)."""
    def axis(k):
        return twin.beamline.optic_axis if k == "optic" else STAGE_AXES[k]

    def measure(d):
        before = twin.beamline.positions()
        if d.get("pre_move_positions"):
            twin.beamline.move([(axis(k), v) for k, v in d["pre_move_positions"].items()])
        twin.beamline.start_scan(d["scan"], d["parameters"])
        twin.beamline.wait_scan()
        twin.beamline.move([(axis(k), before[k]) for k in ("pix", "piy", "st", "sz", "optic")
                            if before.get(k) is not None])
    while not stop.is_set():
        for p in manual.proposals.pending():
            d = p.details
            try:
                if p.kind == "move" and d.get("target_positions"):
                    twin.beamline.move([(axis(k), v) for k, v in d["target_positions"].items()])
                elif p.kind == "scan" and done_first:
                    manual.proposals.decide(p.id, True, "person")
                    time.sleep(0.3)
                    measure(d)
                    log.append((p.kind, p.title, "by_hand" in d))
                    continue
                elif p.kind == "scan":
                    measure(d)
            except Exception as exc:                     # noqa: BLE001
                log.append(("error", str(exc), False))
                manual.proposals.decide(p.id, False, "person", str(exc))
                continue
            log.append((p.kind, p.title, "by_hand" in d))
            manual.proposals.decide(p.id, True, "person")
        time.sleep(0.01)


def _pair(tmp_path):
    data = str(tmp_path / "share")                       # the network data folder
    twin = Assistant(overrides={"data_folder": data, "backend": "twin", "autonomy": "L2", "envelope": BIG_ENVELOPE})
    info = twin.world.write_inputs()
    manual = Assistant(overrides={"data_folder": data, "work_folder": str(tmp_path / "work"), "backend": "manual",
                                  "autonomy": "L1", "envelope": BIG_ENVELOPE, "manual": {"approval_wait_s": 30}})
    from beamtime_assistant import python_control
    python_control.ensure()
    from acquisition import engine
    engine.RESULTS = os.path.join(data, "assistant_scans")   # one engine module for both: the twin writes to the share
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    engine.LIVE_FILE = os.path.join(engine.LIVE_DIR, "live.jsonl")
    e = manual.exp
    e.run("load_session", path=info["session"])
    e.run("register_photo", path=info["photo"], corners_px=info["corners_px"])
    e.run("set_targets", names=[manual.stage.target_names()[0]])
    e.run("set_measure_plan", steps=[{"kind": "map"}])
    e.run("start")
    return twin, manual


def test_manual_mode_runs_the_routine_from_the_files(tmp_path):
    twin, manual = _pair(tmp_path)
    assert manual.beamline.manual and manual.beamline.can_act()[0]
    assert manual.journal.folder.startswith(str(tmp_path / "work"))       # nothing written to the share
    stop, log = threading.Event(), []
    threading.Thread(target=_person, args=(twin, manual, stop, log), daemon=True).start()
    try:
        calls, routines, last = follow(manual)
    finally:
        stop.set()
    assert last["arguments"]["action"] == "finish"
    t = manual.stage.targets[0]
    assert manual.exp.done[t] == ["GOTO", "LOCATE_ROUGH", "LOCATE_FINE", "FOCUS", "ORIENT", "MEASURE"]
    assert manual.exp.judgments["orientation"]["verdict"] == "aligned"
    assert log and all(by_hand for _, _, by_hand in log), log            # every step was an instruction
    assert {k for k, _, _ in log} == {"move", "scan"}
    # the positions are those of the files and of the moves done by hand: the same as the 'beamline'
    m, tw = manual.beamline.positions(), twin.beamline.positions()
    assert all(abs(m[k] - tw[k]) < 1e-3 for k in ("st", "sz", "sn", "srn", "srz"))


def test_manual_mode_reads_positions_from_the_newest_file(tmp_path):
    data = str(tmp_path / "share")
    twin = Assistant(overrides={"data_folder": data, "backend": "twin", "autonomy": "L2", "envelope": BIG_ENVELOPE})
    twin.beamline.start_scan("spem", {"mode": "fine", "x_from": 0, "x_to": 20, "x_step": 10, "y_from": 0,
                                      "y_to": 20, "y_step": 10, "dwell_s": 0.0})
    twin.beamline.wait_scan()
    manual = Assistant(overrides={"data_folder": data, "work_folder": str(tmp_path / "work"), "backend": "manual"})
    pos, tw = manual.exp.positions(), twin.beamline.positions()
    assert all(abs(pos[k] - tw[k]) < 1e-3 for k in ("st", "sz", "sn", "srn"))
    out = manual.exp.run("read_positions")
    assert out["from"].endswith(".json") or out["from"].endswith(".nxs")
    assert manual.beamline.stop()["note"].startswith("Manual mode")


def test_done_before_the_file_is_there_asks_the_person(tmp_path):
    """Done pressed before the file reached the folder: nothing waits; the agent asks whether the new data are there
    and looks again only after "yes"."""
    twin, manual = _pair(tmp_path)
    asked = []

    stop, log = threading.Event(), []

    def answer(question, choices=None, timeout_s=0):
        """'not yet' the first time, then 'yes' once the person has measured every scan they pressed Done for."""
        asked.append(question)
        if "data folder" not in question:
            return "A"
        if sum("data folder" in q for q in asked) == 1:
            return "not yet"
        scans = sum(1 for p in manual.proposals.items.values() if p.kind == "scan")
        end = time.time() + 30
        while sum(1 for k, _, _ in log if k == "scan") < scans and time.time() < end:
            time.sleep(0.02)
        return "yes"
    threading.Thread(target=_person, args=(twin, manual, stop, log, True), daemon=True).start()
    try:
        calls, routines, last = follow(manual, answer=answer)
    finally:
        stop.set()
    assert last["arguments"]["action"] == "finish", calls[-4:]
    data_questions = [q for q in asked if "data folder" in q]
    assert data_questions and all("Answer yes when the file is there" in q for q in data_questions)
    checks = [c for c in calls if c["arguments"].get("action") == "check_new_data"]
    assert checks and len(checks) <= len(data_questions)                    # looked only after a "yes"
    assert any("waiting: is the new data in the folder?" in (r or "") for r in routines)


def test_manual_windows_show_what_to_do_by_hand(tmp_path):
    import pytest
    qt = pytest.importorskip("beamtime_assistant.ui._qt")
    from beamtime_assistant.ui.main_panel import MainPanel
    from beamtime_assistant.ui.monitor import MonitorWindow
    q = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])
    twin, manual = _pair(tmp_path)
    panel = MainPanel(manual, confirm=False, guard=None)
    assert not panel.cards["acquisition"].button.isEnabled() and panel.open_acquisition() is None
    panel.refresh()
    assert "not on this PC" in panel.cards["acquisition"].facts.text()
    threading.Thread(target=lambda: manual.exp.run("go_to_target"), daemon=True).start()
    end = time.time() + 10
    while not manual.proposals.pending() and time.time() < end:
        q.processEvents()
        time.sleep(0.01)
    p = manual.proposals.pending()[0]
    for _ in range(20):
        q.processEvents()
    pos = panel.positions
    assert "Set by hand" in pos.result.toHtml() and p.id in pos.result.toHtml()
    filled = [e for w in panel.chamber.ctx.windows.values() for e in w.findChildren(qt.QtWidgets.QLineEdit)
              if "fff3b0" in e.styleSheet()]
    assert filled                                                       # Motor positions' set-point fields
    m = MonitorWindow(manual)
    texts = [b.text() for b in m.findChildren(qt.QtWidgets.QPushButton)]
    assert "Done (I did it by hand)" in texts
    m._refresh_pending()
    m._show_proposal(0)
    assert m.detail.toPlainText().split("\n\n")[1].startswith("Set every position")
    manual.proposals.decide(p.id, False, "person", "test")
    panel.close()
