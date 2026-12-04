"""Targets & positions: QuickAlignment's own window, used as it is, on the plate of Samples &
devices (the same layout object as the Assistant's stage session), with its second and third tabs:

* "Stage && Optics": the targets of the plate, Bring target onto the beam, the stage and optic positions, the
  schematic, the anti-collision readouts, Fine tunings by ZPS/CPS;
* "Rotate sample": a rotation keeping the target on the beam.

The strip at the bottom sends the positions found here to the motors: Go to position… (safety checks, approved in
the agent window; ui/move_measure.py). Both tabs have "Read the motors now" and "From a previous scan…" (a list of the
earlier scans of the data folder with their stage positions; the one chosen goes into the fields, nothing moves).
Nothing is sent here from ARPES viewer any more (2026-12-04). The answers of First position… and of a move to make by
hand go into the motor fields of Stage && Optics (schematic and anti-collision updated) and are shown in the strip at
the bottom (`show_answer`).

Left out: the Samples tab (the plate is shown in Samples & devices), the quick rotation without pre-setup, New /
Open / Save / Change plate (the plate is the sample configuration's). The optic is the global one (Current optics
in the main panel): its choice in Stage & Optics is locked. The window is made when Samples and devices are done
(and again for another sample configuration); closing it only hides it.
"""
from __future__ import annotations

from ._qt import QtCore, QtWidgets
from .._vendor.quickalignment.core.calibration import CalibrationStore
from .._vendor.quickalignment.core.session import Session
from .. import settings as settings_module

TITLE = "ANTARES Beamtime Assistant — targets & positions (QuickAlignment)"
KEPT_TOOLS = ("Configuration…",)


def targets_window(assistant, optic: str, motors=None, actions=None, read_now=None):
    """QuickAlignment's window with its Stage & Optics and Rotate sample tabs on the Assistant's plate, and the strip
    at the bottom: ARPES viewer's answers and (`actions`, ui/move_measure.py) Go to position…."""
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    session = Session(layout=assistant.stage.session.layout)
    if motors is not None:
        session.motors = motors
    qa = MainWindow(session, store=store, optic=optic)
    record = getattr(assistant.stage.session, "record", None)
    if record is not None:
        qa._on_record(record)                           # the configuration of Samples & devices
    qa.setWindowTitle(TITLE)
    qa.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
    for index in reversed(range(qa.tabs.count())):      # Stage & Optics and Rotate sample only
        if qa.tabs.widget(index) not in (qa.stage, qa.rotation):
            qa.tabs.removeTab(index)
    from .workbench import hide_tools
    hide_tools(qa, KEPT_TOOLS)                          # Configuration… only
    qa.stage.optic_type.setEnabled(False)
    qa.stage.optic_type.setToolTip("The optic in use: Current optics in the Beamtime Assistant's main panel")
    # the answers of First position… and of a move to make by hand
    dock = QtWidgets.QDockWidget("Answers · go to position", qa)
    dock.setObjectName("arpes_viewer_answers")
    dock.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
    holder = QtWidgets.QWidget()
    box = QtWidgets.QVBoxLayout(holder)
    box.setContentsMargins(6, 2, 6, 4)
    qa.viewer_status = QtWidgets.QLabel(HINT)
    qa.viewer_status.setWordWrap(True)
    qa.viewer_status.setStyleSheet("color: #555;")
    qa.viewer_answer = QtWidgets.QTextBrowser()
    qa.viewer_answer.setMaximumHeight(130)
    qa.viewer_answer.hide()
    box.addWidget(qa.viewer_status)
    box.addWidget(qa.viewer_answer)
    if actions is not None:
        from .move_measure import action_bar, add_read_buttons, previous_scans
        read_now = read_now or assistant.exp.positions
        add_read_buttons(qa, read_now, lambda: previous_scans(assistant.data))
        box.addWidget(action_bar(qa, actions, read_now))
        box.addWidget(qa.move_status)
    dock.setWidget(holder)
    qa.addDockWidget(QtCore.Qt.BottomDockWidgetArea, dock)
    qa.viewer_dock = dock
    # the read-out of Bring target onto the beam / Correct SN holds for the target it was computed for
    qa.stage.target_combo.currentTextChanged.connect(lambda _t: qa.stage.goto_label.hide())
    qa.stage.refresh_targets()
    try:
        qa.stage.show_start_positions()
    except Exception:                                   # noqa: BLE001 (no sample yet)
        pass
    qa.tabs.setCurrentWidget(qa.stage)
    qa.statusBar().showMessage("Stage & Optics: the targets of the plate (Bring target onto the beam); Rotate "
                               "sample; From a previous scan… reads the positions of an earlier scan.")
    return qa


HINT = "First position… (Targets and next positions) and a move to be made by hand put their positions into Stage & Optics."


def show_answer(qa, result: dict | None, html: str, status: str, base: dict | None = None):
    """A computed answer (First position…, or a move to make by hand), the window to the front: its positions into
    Stage && Optics; the Go to panel then shows them; the answer itself in the strip."""
    import dataclasses
    from .._vendor.quickalignment.core.stage import MotorPositions
    names = {f.name for f in dataclasses.fields(MotorPositions)}
    result = result or {}
    what = result.get("from", "")
    positions = result.get("target_positions") or {}
    values = {k: float(v) for k, v in positions.items() if k in names and v is not None}
    if values:
        qa.stage.motors.set_value(dataclasses.replace(qa.stage.motors.value(), **values))
    if positions.get("optic") is not None:
        qa.stage.optic_pos.setValue(float(positions["optic"]))
    if values:
        try:
            qa.stage.update_view()
        except Exception:                               # noqa: BLE001 (a value out of the model: shown as is)
            pass
        if getattr(qa, "goto", None) is not None:
            qa.goto.set_source("stage", f"Stage & Optics: {what}")
    qa.tabs.setCurrentWidget(qa.stage)
    qa.viewer_status.setText(status or HINT)
    if html:
        qa.viewer_answer.setHtml(html)
        qa.viewer_answer.show()
    qa.showNormal() if qa.isMinimized() else qa.show()
    qa.raise_()
    qa.activateWindow()
    return qa
