import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")


def test_window_shows_state_and_takes_a_decision(make_assistant):
    from beamtime_assistant.ui.monitor import MonitorWindow
    app = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])
    a = make_assistant(autonomy="L1")
    a.approval_wait_s = 0.05
    w = MonitorWindow(a)
    try:
        a.exp.run("setup_demo")
        a.exp.run("start")
        out = a.exp.run("go_to_target")
        app.processEvents()
        assert w.pending.count() == 1
        w._decide(True)
        assert a.proposals.get(out["proposal"]).status == "approved"
        assert "GOTO" in w.state_text.text()
    finally:
        w.close()
