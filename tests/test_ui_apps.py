"""The windows of the beamtime: QuickAlignment's Samples tab, Python Control's Main Chamber Positions on the
file backend, ARPES viewer's experiment tool panel."""
import pytest

qt = pytest.importorskip("beamtime_assistant.ui._qt")


_APP = []


def app():
    if not _APP:
        _APP.append(qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([]))
    return _APP[0]


def test_experiment_tool_panel():
    from beamtime_assistant.viewer_app import DEFAULT_TOOLS, trimmed
    sections = (("Basic", (("a", ("fermi", "kmap")),)), ("Advanced", (("b", ("smooth", "edcfit")), ("c", ("stack",)))),
                ("Figure", (("d", ("figure",)),)))
    out = trimmed(sections, DEFAULT_TOOLS)
    assert [s for s, _ in out] == ["Basic", "Advanced"]
    assert out[1][1] == (("b", ("edcfit",)),)


def test_bundled_arpes_viewer_tool_table_is_trimmed_without_editing_it():
    import sys
    from beamtime_assistant.viewer_app import APPS, DEFAULT_TOOLS, trimmed
    sys.path.insert(0, APPS)
    try:
        from arpes_viewer.ui.launcher import main_window
        out = trimmed(main_window.TOOL_SECTIONS, DEFAULT_TOOLS)
    finally:
        sys.path.remove(APPS)
    tools = [t for _, groups in out for _, ts in groups for t in ts]
    assert "figure" not in tools and "edcfit" in tools and "mdcfit" in tools and "fermi" in tools


def test_samples_tab_only_and_done(make_assistant, tmp_path):
    from beamtime_assistant.ui import workbench
    from beamtime_assistant._vendor.quickalignment.core.geometry import STANDARD_PLATE
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    app()
    a = make_assistant()
    info = a.world.write_inputs()
    done_called = []
    qa = workbench.samples_window(a, STANDARD_PLATE, "capillary", lambda: done_called.append(1))
    assert [qa.tabs.tabText(i) for i in range(qa.tabs.count())] == ["Samples"]
    qa.set_session(Session.load(info["session"]))
    [b for b in qa.statusBar().findChildren(qt.QtWidgets.QPushButton) if "done" in b.text()][0].click()
    assert done_called and a.stage.target_names()[:2] == ["FlakeA", "FlakeB"]
    assert (tmp_path / "data" / "plate_session.json").exists()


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
    window.hide()
