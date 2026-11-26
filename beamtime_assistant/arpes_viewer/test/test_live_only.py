"""The Data viewer of Python Control's Data acquisition: the live window alone (the ARPES viewer's main window
stays hidden until "ARPES viewer..." asks for it); the program ends with the live window."""
import pytest

tk = pytest.importorskip("tkinter")

from test.test_gui import app, root                                      # noqa: E402,F401


def test_the_live_window_alone(app, tmp_path):
    from tkviewer import live
    live_dir = tmp_path / "scan_results" / "_live"
    live_dir.mkdir(parents=True)
    app.root.withdraw()                                  # as ARPES_viewer.py --live does
    window = live.LiveWindow(app, str(live_dir))
    app.root.update()
    try:
        assert window.main_hidden() and window.winfo_viewable()
        texts = [w.cget("text") for w in window.winfo_children()[0].winfo_children() if "text" in w.keys()]
        assert "ARPES viewer..." in texts and "Open this scan in a viewer" in texts
        window.show_viewer()
        app.root.update()
        assert not window.main_hidden()
        app.root.withdraw()
        ended = []
        app.on_close = lambda: ended.append("asked")     # the main window's own close (asks about unsaved data)
        window.close_by_user()
        assert ended == ["asked"]
    finally:
        window.close()


def test_the_last_scan_window_closed_ends_a_hidden_viewer(app, tmp_path, monkeypatch):
    from tkviewer import live
    live_dir = tmp_path / "_live"
    live_dir.mkdir()
    app.root.withdraw()
    window = live.LiveWindow(app, str(live_dir))
    destroyed = []
    monkeypatch.setattr(app.root, "destroy", lambda: destroyed.append(True))
    window.message("bind:map_cut|Map / Cut")
    window.message("close:map_cut")
    window._closed_by_scan_window()
    assert destroyed == [True]
