"""ARPES viewer's "Beamline files" (viewer_side.py): the file list of the project on Ruche kept by Data acquisition
(Python Control's acquisition/ruche_link.py); a chosen file is fetched and listed; the fetched copies (only those)
are deleted when ARPES viewer closes; com-antares files are opened where they are."""
import os
import types

import pytest


def _app():
    from beamtime_assistant.ui._qt import application
    return application([])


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


def test_beamline_files_lists_fetches_and_opens(link, tmp_path, monkeypatch):
    from beamtime_assistant import viewer_side
    from PyQt5 import QtWidgets
    q = _app()  # noqa: F841 (kept alive)
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    viewer_side.open_beamline_files(None)
    assert shown and "No data connection" in shown[0]
    link.connect("com-antares", sample="S1")
    data = os.path.join(link.staging_dir(), "S1_2026-12-01_12-00-00.nxs")
    with open(data, "wb") as fh:
        fh.write(b"x" * 1000)
    link.refresh()
    state = viewer_side.ruche_link().viewer_state()
    added = []
    viewer_side.APP = types.SimpleNamespace(ui=types.SimpleNamespace(FilePathLE=QtWidgets.QLineEdit()),
                                            add_files=lambda paths: added.extend(paths))
    dialog = viewer_side.BeamlineFiles(None, state)
    assert dialog.table.rowCount() == 1 and dialog.table.item(0, 0).text() == "S1/S1_2026-12-01_12-00-00.nxs"
    dialog.filter.setText("nothing like this")
    assert dialog.table.rowCount() == 0
    dialog.filter.setText("S1")
    dialog.table.selectRow(0)
    dialog.open_selected()
    assert added == [data] and viewer_side.FETCHED == []            # com-antares: the file itself, no copy
    assert viewer_side.APP.ui.FilePathLE.text() == os.path.dirname(data)
    assert viewer_side.beamline_data_folder() == os.path.dirname(data)
    viewer_side.APP = None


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
