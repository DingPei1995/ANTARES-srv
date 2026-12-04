"""Switching target / sample configuration must not leave the old target's positions on show."""
import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")


def test_positions_window_drops_other_targets_answer():
    from beamtime_assistant.ui.chamber import PositionsWindow
    app = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])

    class Fake:
        def __init__(self):
            self.last, self.fresh = {"target": "S1", "target_positions": {"st": 1.0}}, True
            self.result, self.status = qt.QtWidgets.QTextBrowser(), qt.QtWidgets.QLabel()
            self.result.setHtml("<b>S1 positions</b>")
            self.name, self.shown = "S2", 0
            self.target = type("T", (), {"currentText": lambda s: self.name})()

        def show_target(self):
            self.shown += 1
        clear_answer = PositionsWindow.clear_answer

    f = Fake()
    PositionsWindow.target_changed(f)                       # S1's answer, target now S2
    assert f.last is None and not f.fresh and f.result.toPlainText() == "" and f.shown == 1
    f.last = {"target": "S2"}
    PositionsWindow.target_changed(f)                       # the same target: kept
    assert f.last == {"target": "S2"}
    f.clear_answer("new configuration")                     # what a new sample configuration does
    assert f.last is None


def test_targets_window_hides_goto_readout_on_target_change(make_assistant):
    from beamtime_assistant.ui.targets import targets_window
    app = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])
    a = make_assistant()
    a.exp.run("setup_demo")
    qa = targets_window(a, "ZP")
    try:
        combo = qa.stage.target_combo
        assert combo.count() >= 2
        qa.stage.goto_label.show()
        combo.setCurrentIndex((combo.currentIndex() + 1) % combo.count())
        assert qa.stage.goto_label.isHidden()
    finally:
        qa.close()
