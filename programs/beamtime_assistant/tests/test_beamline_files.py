"""ARPES viewer's Quick add in the Beamtime Assistant (viewer_side.py, 2026-12-02; it replaces the "Beamline files"
button): connected to a proposal, the file list of the connected folder on Ruche is read again through the data
connection (Python Control's acquisition/ruche_link.py, "refresh" of one folder), the person browses it, the chosen
files are fetched and listed; connected to com-antares (or not connected), ARPES viewer's own file window, starting
in the connected folder. The fetched copies (only those) are deleted when ARPES viewer closes."""
import os
import types

import pytest


_APP = []


def _app():
    from beamtime_assistant.ui._qt import application
    if not _APP:
        _APP.append(application([]))                   # kept alive for the whole module
    return _APP[0]


@pytest.fixture
def link(tmp_path, monkeypatch):
    from beamtime_assistant import viewer_side
    module = viewer_side.ruche_link()
    monkeypatch.setattr(module, "STATE_FILE", str(tmp_path / "state.json"))
    for sub in ("users", os.path.join("soleil", "com-antares"), "spool"):
        os.makedirs(tmp_path / sub)
    made = module.RucheLink(str(tmp_path / "users"), str(tmp_path / "soleil"), str(tmp_path / "spool"),
                            state_file=str(tmp_path / "state.json"), poll_s=0.1)
    yield made
    made.disconnect()


def _viewer(viewer_side, QtWidgets, added):
    viewer_side.APP = types.SimpleNamespace(ui=types.SimpleNamespace(FilePathLE=QtWidgets.QLineEdit("/elsewhere")),
                                            add_files=lambda paths: added.extend(paths))


def test_quick_add_com_antares_or_not_connected_is_arpes_viewers_own(link, monkeypatch):
    from beamtime_assistant import viewer_side
    from PyQt5 import QtWidgets
    _app()
    own, added = [], []
    _viewer(viewer_side, QtWidgets, added)
    viewer_side.quick_add(lambda: own.append(1))
    assert own == [1]                                   # not connected: its own file window
    link.connect("com-antares", sample="S1")
    viewer_side.quick_add(lambda: own.append(viewer_side.APP.ui.FilePathLE.text()))
    assert own[-1] == os.path.join(link.root, "S1")     # ... starting in the connected folder on Ruche
    viewer_side.APP = None


def test_quick_add_of_a_proposal_lists_the_connected_folder_browses_fetches(link, tmp_path, monkeypatch):
    from beamtime_assistant import viewer_side
    from PyQt5 import QtWidgets
    _app()
    link.connect("com-antares", sample="Run5/S1")        # the dialog's work, as for a proposal (the same requests)
    run = os.path.join(link.root, "Run5")
    os.makedirs(os.path.join(run, "S2"))
    for rel in ("S1/a_2026-12-01.nxs", "S1/b_2026-12-02.nxs", "S2/c.nxs", "top.nxs"):
        with open(os.path.join(run, rel), "wb") as fh:
            fh.write(b"x" * 1000)
    state = dict(viewer_side.ruche_link().viewer_state(), direct=False)
    added = []
    _viewer(viewer_side, QtWidgets, added)
    viewer_side.LAST_FOLDER.clear()
    dialog = viewer_side.ProjectFiles(None, state, state["sample"])
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert sorted(names) == ["a_2026-12-01.nxs", "b_2026-12-02.nxs"]   # the list read again: the connected folder
    dialog.up()                                          # Run5: its subfolders and its file
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert names[:2] == ["S1/", "S2/"] and "top.nxs" in names and dialog.folder == "Run5"
    dialog.activate(names.index("S2/"))
    assert dialog.folder == "Run5/S2" and dialog.table.item(0, 0).text() == "c.nxs"
    dialog.filter.setText("nothing like this")
    assert dialog.table.rowCount() == 0
    dialog.filter.setText("c")
    dialog.table.selectRow(0)
    dialog.open_selected()
    assert added == [os.path.join(run, "S2", "c.nxs")]
    assert viewer_side.APP.ui.FilePathLE.text() == os.path.join(run, "S2")
    viewer_side.APP = None


def test_quick_add_of_a_proposal_opens_the_project_files(link, monkeypatch):
    from beamtime_assistant import viewer_side
    _app()
    link.connect("com-antares", sample="S1")
    viewer_side.LAST_FOLDER.clear()
    shown = []
    state = dict(viewer_side.ruche_link().viewer_state(link.state_file), direct=False)   # as for a proposal
    monkeypatch.setattr(viewer_side.ruche_link(), "viewer_state", lambda *a: state)
    monkeypatch.setattr(viewer_side.ProjectFiles, "exec_", lambda self: shown.append(self.folder) or 0)
    own = []
    viewer_side.quick_add(lambda: own.append(1))
    assert shown == ["S1"] and not own                  # a proposal: the project's files, not the local window


def test_fetched_copies_are_removed_at_close(link, tmp_path):
    from beamtime_assistant import viewer_side
    link.connect("com-antares")
    cache = link.work_dir("viewer_cache")
    copy = os.path.join(cache, "S1", "a.nxs")
    os.makedirs(os.path.dirname(copy))
    with open(copy, "w") as fh:
        fh.write("copy")
    original = os.path.join(link.root, "keep.nxs")
    with open(original, "w") as fh:
        fh.write("original")
    viewer_side.FETCHED[:] = [copy]
    viewer_side.remove_fetched()
    assert not os.path.exists(copy) and not os.path.exists(os.path.dirname(copy)) and os.path.isdir(cache)
    assert os.path.exists(original) and viewer_side.FETCHED == []


def test_the_launcher_has_no_beamline_files_button():
    import inspect
    from beamtime_assistant import viewer_side
    source = inspect.getsource(viewer_side.adapt_launcher)
    assert "BeamlineFilesButton" not in source and not hasattr(viewer_side, "open_beamline_files")


def test_the_project_window_is_a_path_line_of_every_folder_and_the_readable_files(link, tmp_path, monkeypatch):
    """Owner, 2026-12-14: for a proposal, Folder... and Quick add show the folders of the project on Ruche (not this
    computer's): a path line with EVERY folder of the project, and the files of the folder chosen that ARPES viewer
    reads (one folder at a time); where it was left comes back."""
    from beamtime_assistant import viewer_side
    from PyQt5 import QtWidgets
    _app()
    link.connect("com-antares", sample="2026/Run5/S1")
    root = link.root
    for rel in ("2026/Run5/S1/a.nxs", "2026/Run5/S1/notes.txt", "2026/Run5/S1/deeper/b.nxs", "2025/old/c.h5"):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "wb") as fh:
            fh.write(b"x" * 10)
    os.makedirs(os.path.join(root, "2026", "Run6", "empty"))       # an empty folder is a folder of the project too
    state = dict(viewer_side.ruche_link().viewer_state(), direct=False)    # as for a proposal
    viewer_side.LAST_FOLDER.clear()
    monkeypatch.setattr(viewer_side, "readable_patterns", lambda: ("*.nxs", "*.h5"))
    added = []
    _viewer(viewer_side, QtWidgets, added)
    dialog = viewer_side.ProjectFiles(None, state, state["sample"])
    folders = [dialog.path_box.itemText(i) for i in range(dialog.path_box.count())]
    assert {"", "2025", "2025/old", "2026/Run5/S1", "2026/Run5/S1/deeper", "2026/Run6/empty"} <= set(folders)
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert names == ["deeper/", "a.nxs"]                # one folder: its subfolder and the readable file only
    assert "1 other files not shown" in dialog.where.text()
    dialog.show_all.setChecked(True)
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert "notes.txt" in names
    dialog.path_box.setEditText("2025/old")             # chosen in the path line
    dialog.path_box.lineEdit().returnPressed.emit()
    assert dialog.folder == "2025/old" and [dialog.table.item(r, 0).text()
                                            for r in range(dialog.table.rowCount())] == ["c.h5"]
    dialog.up()
    assert dialog.folder == "2025" and dialog.table.item(0, 0).text() == "old/"
    assert viewer_side.LAST_FOLDER[state["project"]] == "2025"
    # Folder... of a proposal: this window again, where it was left (not the local folder window)
    monkeypatch.setattr(viewer_side.ruche_link(), "viewer_state", lambda *a: state)
    shown, own = [], []
    monkeypatch.setattr(viewer_side.ProjectFiles, "exec_", lambda self: shown.append(self.folder) or 0)
    viewer_side.browse_folder(lambda: own.append(1))
    assert shown == ["2025"] and not own
    viewer_side.LAST_FOLDER.clear()
    viewer_side.APP = None


def test_folder_of_com_antares_or_not_connected_is_arpes_viewers_own(link):
    from beamtime_assistant import viewer_side
    own = []
    viewer_side.browse_folder(lambda: own.append(1))
    link.connect("com-antares", sample="S1")
    viewer_side.browse_folder(lambda: own.append(2))
    assert own == [1, 2]
