"""The Beamtime Assistant as the person uses it.

1. QuickAlignment's own start: which plate and which focusing optic; then where the data are written.
2. QuickAlignment's window with its Samples tab only: the samples and devices of the plate (photo, boxes, heights,
   Set SN by eye). "Samples and devices done" saves the plate to the data folder and closes it.
3. ARPES viewer (bundled, experiment tool panel) and Python Control's Main Chamber Positions (bundled), with the
   Undulator / Beamline optics buttons and the ANTARES dock: the next positions from ARPES viewer's SPEM red target
   or a map's rotation / cursor (ui/chamber.py).

This version only shows (Main Chamber Positions read only, values from the file's experiment info); it becomes
the operating version once Python Control's writing is tested on the beamline.
"""
from __future__ import annotations

import os

from ._qt import QtCore, QtWidgets
from .._vendor.quickalignment.core.calibration import CalibrationStore
from .._vendor.quickalignment.core.geometry import SampleLayout
from .._vendor.quickalignment.core.session import Session
from .._vendor.quickalignment.core.stage import OPTIC_TYPES
from .. import settings as settings_module


def samples_window(assistant, plate, optic, on_done):
    """QuickAlignment's window (unchanged code) with only its Samples tab, and a Done button."""
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    qa = MainWindow(Session(layout=SampleLayout(plate=plate)), store=store, optic=optic)
    qa.setWindowTitle("ANTARES Beamtime Assistant — samples and devices (QuickAlignment)")
    while qa.tabs.count() > 1:                     # Samples only: the stage is computed by the assistant
        qa.tabs.removeTab(1)
    for b in qa.editor.findChildren(QtWidgets.QPushButton):
        if "Stage" in b.text():                    # "Samples placed -> Stage": no Stage tab here
            b.hide()
    done = QtWidgets.QPushButton("Samples and devices done ▶")
    done.setStyleSheet("font-weight: bold; padding: 4px 14px;")

    def finish():
        layout = qa.editor.layout_model
        if not layout.samples:
            QtWidgets.QMessageBox.information(qa, "Samples", "Mark at least one sample first.")
            return
        path = os.path.join(assistant.data.path, "plate_session.json")
        try:
            qa.session().save(path)
        except OSError:
            path = None
        assistant.stage.adopt(layout, qa.stage.record, optic)
        assistant.exp.session_loaded = True
        assistant.journal.add("setup", plate=layout.plate.name, optic=optic, samples=[s.name for s in layout.samples],
                              session=path)
        qa.close()
        on_done()
    done.clicked.connect(finish)
    qa.statusBar().addPermanentWidget(done)
    qa.statusBar().showMessage("Mark the samples and devices (photo, boxes, heights; Set SN by eye if H is not "
                               "known exactly), then: Samples and devices done.")
    return qa


def run_beamtime(assistant, plate=None, optic=None, folder=None, show=True):
    """The whole start: plate and optic, data folder, samples, then ARPES viewer + Main Chamber Positions."""
    from .._vendor.quickalignment.ui.plate_choice import ask_setup
    from .chamber import open_operation
    from .viewer_link import ViewerLink
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    if plate is None:
        start = assistant.stage.optic if assistant.stage.optic in OPTIC_TYPES else OPTIC_TYPES[0]
        out = ask_setup("standard", start)        # QuickAlignment's own start dialog
        if out is None:
            return None
        plate, optic = out
    if folder is None and show:
        folder = QtWidgets.QFileDialog.getExistingDirectory(None, "Data folder (SPEM, maps, focus scans)",
                                                            assistant.data.path) or assistant.data.path
    if folder:
        os.makedirs(folder, exist_ok=True)
        assistant.data.set(folder)
    assistant.stage.start(plate.key if plate.key != "custom" else "standard", optic)
    assistant.beamline.optic_axis = "CAP S" if "capillary" in optic else "ZP S"
    state = {}

    def operation():
        link = ViewerLink(assistant.settings)
        chamber, window, dock = open_operation(assistant, link)
        state.update(chamber=chamber, window=window, dock=dock, link=link)
        if show:
            QtCore.QTimer.singleShot(100, dock.open_viewer)      # ARPES viewer beside it
    qa = samples_window(assistant, plate, optic, operation)
    state["samples"] = qa
    if show:
        qa.show()
    return state


def main_window_app(assistant) -> int:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    state = run_beamtime(assistant)
    if state is None:
        return 0
    code = app.exec_()
    if state.get("link"):
        state["link"].close()
    return code
