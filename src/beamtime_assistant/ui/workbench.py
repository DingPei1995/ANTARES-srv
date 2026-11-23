"""The Beamtime Assistant's Samples & devices window and its helpers; the main panel (main_panel.py) opens it.

1. QuickAlignment's plate and optic dialog (`setup_dialog`; the data folder is set in the main panel).
2. QuickAlignment's window with its Samples tab only: the samples and devices of the plate (photo, boxes, heights,
   Set SN by eye). "Samples and devices done", in the Set SN by eye box, asks whether the heights H are accurate
   (else SN is estimated from the SN set by eye), saves the plate to the data folder and closes it.

ARPES viewer, Motor positions (Python Control, with the Undulator / Beamline optics buttons) and the Beamtime
Assistant's own window (target, first position, next positions; ui/chamber.py) are the other cards of the main
panel. The next positions are asked from ARPES viewer's own windows: Go to the cursor (SPEM), Line -> SRn and
Cursor -> lens axis (map); the agent from its AI assistant (viewer_side.py). The digital twin has its own program
(twin_app.py).

This version only shows (Motor positions read only, values from the file's experiment info); it becomes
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

DONE = "Samples and devices done ▶"


def setup_dialog(plate="standard", optic=OPTIC_TYPES[0], parent=None):
    """QuickAlignment's plate and optic dialog (unchanged code). The data folder is set in the main panel."""
    from .._vendor.quickalignment.ui.plate_choice import PlateChoiceDialog
    dlg = PlateChoiceDialog(plate, parent, optic)
    dlg.setWindowTitle("Sample plate and focusing optic")
    return dlg


def ask_setup(plate="standard", optic=OPTIC_TYPES[0], parent=None):
    """(plate, optic), or None if cancelled."""
    dlg = setup_dialog(plate, optic, parent)
    if not dlg.exec_():
        return None
    return dlg.plate(), dlg.optic()


def heights_question(qa) -> bool | None:
    """Are the heights H of the samples accurate? True: SN from H. False: SN from the SN set by eye. None: cancel."""
    layout = qa.editor.layout_model
    by_eye = [s for s in layout.samples if s.sn_checked is not None]
    lines = "\n".join(f"  {s.name}: H = {s.height:.3f} mm" + (f", SN set by eye {s.sn_checked:.3f} mm"
                                                              if s.sn_checked is not None else "")
                      for s in layout.samples)
    others = [s.name for s in layout.samples if s.sn_checked is None]
    answer = QtWidgets.QMessageBox.question(
        qa, "Sample heights",
        f"Are these sample heights accurate (e.g. wafers of known thickness)?\n\n{lines}\n\n"
        "Yes: the start positions take SN from H.\n"
        "No: SN is estimated from the values of Set SN by eye"
        + (f" (not set for {', '.join(others)}: asked at First position…)" if others and by_eye else
           " (none set yet: asked at First position…)" if not by_eye else "") + ".\n"
        "Cancel: stay here.",
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No | QtWidgets.QMessageBox.Cancel,
        QtWidgets.QMessageBox.No)
    if answer == QtWidgets.QMessageBox.Cancel:
        return None
    return answer == QtWidgets.QMessageBox.Yes


def sn_box(qa):
    """The Set SN by eye box of the Samples tab."""
    return next(b for b in qa.editor.findChildren(QtWidgets.QGroupBox) if b.title().startswith("Set SN by eye"))


def samples_window(assistant, plate, optic, on_done, ask=heights_question):
    """QuickAlignment's window (unchanged code) with only its Samples tab, and the Done button in its Set SN by
    eye box. `ask(qa)`: are the heights accurate (True / False, None: stay)."""
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    qa = MainWindow(Session(layout=SampleLayout(plate=plate)), store=store, optic=optic)
    qa.setWindowTitle("ANTARES Beamtime Assistant — samples and devices (QuickAlignment)")
    while qa.tabs.count() > 1:                     # Samples only: the stage is computed by the assistant
        qa.tabs.removeTab(1)
    for b in qa.editor.findChildren(QtWidgets.QPushButton):
        if "Stage" in b.text():                    # "Samples placed -> Stage": no Stage tab here
            b.hide()
    done = QtWidgets.QPushButton(DONE)
    done.setStyleSheet("font-weight: bold; padding: 4px 14px;")
    done.setToolTip("All samples and devices marked: asks whether the heights H are accurate (else SN is estimated "
                    "from Set SN by eye), saves the plate to the data folder and closes this window.")

    def finish():
        layout = qa.editor.layout_model
        if not layout.samples:
            QtWidgets.QMessageBox.information(qa, "Samples", "Mark at least one sample first.")
            return
        if getattr(qa.editor, "_check_sn_typed", False) and not qa.editor.confirm_sn_by_eye():
            return                                 # an SN typed but not set: QuickAlignment's own question
        exact = ask(qa)
        if exact is None:
            return
        path = os.path.join(assistant.data.path, "plate_session.json")
        try:
            qa.session().save(path)
        except OSError:
            path = None
        assistant.stage.adopt(layout, qa.stage.record, optic)
        assistant.exp.session_loaded = True
        assistant.heights_exact = bool(exact)
        assistant.journal.add("setup", plate=layout.plate.name, optic=optic, samples=[s.name for s in layout.samples],
                              heights_exact=bool(exact), sn_by_eye={s.name: s.sn_checked for s in layout.samples
                                                                   if s.sn_checked is not None}, session=path)
        qa.close()
        on_done()
    done.clicked.connect(finish)
    grid = sn_box(qa).layout()
    grid.addWidget(done, grid.rowCount(), 0, 1, grid.columnCount(), QtCore.Qt.AlignRight)
    qa.done_button = done
    qa.statusBar().showMessage("Mark the samples and devices (photo, boxes, heights; Set SN by eye if H is not "
                               "known exactly), then: Samples and devices done (in the Set SN by eye box).")
    return qa


def main_window_app(assistant, extra=(), guard="main") -> int:
    """The main panel, until it is closed (closing it closes everything opened from it)."""
    from .main_panel import MainPanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = MainPanel(assistant, extra=extra, guard=guard)
    panel.show()
    return app.exec_()
