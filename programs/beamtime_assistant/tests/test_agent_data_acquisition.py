"""The AI agent and Data acquisition (owner, 2026-12-17: "the AI must be able to use Data acquisition"), on the
digital twin: the agent reads the scans and the state of the Data acquisition of the main panel and proposes a scan;
the proposal always waits for the person (also at autonomy L2); approved, it runs in Data acquisition (its window);
rejected or refused, nothing starts; STOP stops it."""
import threading
import time

import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")

SPEM = {"mode": "fine", "x_from": 140, "x_to": 160, "x_step": 10, "y_from": 140, "y_to": 160, "y_step": 10}


def _app():
    return qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])


def _pump(q, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        q.processEvents()
        time.sleep(0.02)


def _panel(a):
    from beamtime_assistant.ui.main_panel import MainPanel
    panel = MainPanel(a, confirm=False, guard=None)
    panel.acq.context().bind_viewer = False             # no Data viewer program in a test
    return panel


def _tools(a):
    from beamtime_assistant.agent.tools import build
    return {t.name: t.function for t in build(a)}


def _call_in_thread(fn, **kwargs):
    box = {}
    thread = threading.Thread(target=lambda: box.update(out=fn(**kwargs)), daemon=True)
    thread.start()
    return thread, box


def _wait_pending(q, a, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        pending = a.proposals.pending()
        if pending:
            return pending[0]
        _pump(q, 0.05)
    return None


def test_agent_reads_the_scans_and_the_state_of_data_acquisition(make_assistant):
    q = _app()
    a = make_assistant()
    panel = _panel(a)
    tools = _tools(a)
    scans = {s["scan"]: s for s in tools["acquisition_scans"]()["scans"]}
    assert {"spem", "focus", "map_cut", "beamline_alignment"} <= set(scans)
    assert "motor_scan" not in scans and "beamline_scan" not in scans       # staff only: not for the agent
    assert any(f["key"] == "x_step" for f in scans["spem"]["fields"])
    state = tools["acquisition_state"]()
    assert state["state"] == "idle" and state["scan"] is None
    panel.shutdown()
    _pump(q, 0.2)


def test_agent_scan_waits_for_approval_and_runs_in_data_acquisition(make_assistant):
    q = _app()
    a = make_assistant()                                 # autonomy L1
    panel = _panel(a)
    tools = _tools(a)
    refused = tools["propose_acquisition_scan"](scan="spem", parameters=dict(SPEM, x_to=400))
    assert refused["status"] == "refused" and not a.proposals.items         # outside PI X: nothing proposed
    unknown = tools["propose_acquisition_scan"](scan="motor_scan", parameters={})
    assert unknown["status"] == "refused" and "No scan" in unknown["why"]

    thread, box = _call_in_thread(tools["propose_acquisition_scan"], scan="spem", parameters=SPEM,
                                  why="a fine SPEM around the target")
    p = _wait_pending(q, a)
    assert p is not None and p.kind == "scan" and p.details["scan"] == "spem" and p.details["points"] == 9
    assert not panel.acq.ctx.scans.is_busy()                                # nothing before the approval
    a.proposals.decide(p.id, True)
    end = time.time() + 30
    while thread.is_alive() and time.time() < end:
        _pump(q, 0.05)
    out = box.get("out") or {}
    assert out.get("status") == "done" and out["result"]["started"] == "spem", out
    _pump(q, 0.5)
    assert panel.acq.is_open()                                              # shown in Data acquisition
    state = tools["acquisition_state"]()
    assert state["scan"] == "spem"
    assert "Data acquisition is measuring" in (a.exp.busy_elsewhere() or "") or state["state"] != "running"
    stopped = tools["stop"]()
    assert "acquisition" in stopped
    end = time.time() + 30
    while panel.acq.ctx.scans.is_busy() and time.time() < end:
        _pump(q, 0.1)
    assert not panel.acq.ctx.scans.is_busy()

    thread, box = _call_in_thread(tools["propose_acquisition_scan"], scan="spem", parameters=SPEM)
    p = _wait_pending(q, a)
    a.proposals.decide(p.id, False, reason="not now")
    thread.join(10)
    assert box["out"]["status"] == "rejected" and not panel.acq.ctx.scans.is_busy()
    panel.shutdown()
    _pump(q, 0.2)


def test_agent_scan_waits_for_the_person_even_at_l2(make_assistant):
    from conftest import BIG_ENVELOPE
    q = _app()
    a = make_assistant(autonomy="L2", envelope=BIG_ENVELOPE)
    a.agent_approval_wait_s = a.approval_wait_s = 0.3
    panel = _panel(a)
    out = _tools(a)["propose_acquisition_scan"](scan="spem", parameters=SPEM)
    assert out["status"] == "pending" and not panel.acq.ctx.scans.is_busy()
    a.proposals.reject_all("test")
    panel.shutdown()
    _pump(q, 0.2)


def test_without_data_acquisition_the_agent_is_told(make_assistant):
    a = make_assistant()                                  # no main panel: no Data acquisition in this process
    tools = _tools(a)
    assert tools["acquisition_scans"]()["status"] == "refused"
    assert tools["propose_acquisition_scan"](scan="spem")["status"] == "refused"
