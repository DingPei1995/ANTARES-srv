"""Targets & positions (owner, 2026-12-02): QuickAlignment's own window, used as it is, on the plate of Samples &
devices (the same layout object as the Assistant's stage session), with its second and third tabs:

* "Stage && Optics": the targets of the plate, Bring target onto the beam, the stage and optic positions, the
  schematic, the anti-collision readouts, Fine tunings by ZPS/CPS;
* "Rotate sample": a rotation keeping the target on the beam.

(The QuickAlignment window was left out before only because the servers' Python was too old.) The strip at the
bottom sends the positions found here to the motors: Go to position… (safety checks, approved in the agent window;
ui/move_measure.py). Of the Assistant's former window only the exchange with ARPES viewer is kept: its buttons Go to the cursor (SPEM), Line -> SRn and
Cursor -> lens axis (map) are answered here (ui/chamber.py `PositionsWindow.handle`, now without a window of its
own): the next positions go into the motor fields of Stage && Optics (schematic and anti-collision updated) and
the answer is shown in the strip "From ARPES viewer" at the bottom.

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
    for bar in qa.findChildren(QtWidgets.QToolBar):
        for button in bar.findChildren(QtWidgets.QToolButton):
            if button.text() not in KEPT_TOOLS:
                button.hide()
    qa.stage.optic_type.setEnabled(False)
    qa.stage.optic_type.setToolTip("The optic in use: Current optics in the Beamtime Assistant's main panel")
    # the answers to ARPES viewer's buttons
    dock = QtWidgets.QDockWidget("From ARPES viewer · go to position", qa)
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
        from .move_measure import action_bar, add_read_buttons
        read_now = read_now or assistant.exp.positions
        add_read_buttons(qa, read_now)
        box.addWidget(action_bar(qa, actions, read_now))
        box.addWidget(qa.move_status)
    dock.setWidget(holder)
    qa.addDockWidget(QtCore.Qt.BottomDockWidgetArea, dock)
    qa.viewer_dock = dock
    qa.stage.refresh_targets()
    try:
        qa.stage.show_start_positions()
    except Exception:                                   # noqa: BLE001 (no sample yet)
        pass
    qa.tabs.setCurrentWidget(qa.stage)
    qa.statusBar().showMessage("Stage && Optics: the targets of the plate (Bring target onto the beam); Rotate "
                               "sample. ARPES viewer's buttons put the next positions here.")
    return qa


HINT = ("Ask from ARPES viewer's windows: Go to the cursor (SPEM) puts the positions into Stage && Optics; Line → SRn and "
        "Cursor → lens axis (map) are computed in Rotate sample (the file's positions as the current position).")
ROTATIONS = ("map direction", "map point")


def show_answer(qa, result: dict | None, html: str, status: str, base: dict | None = None):
    """ARPES viewer's request answered, the window to the front:
    * a SPEM's Go to the cursor (and First position, a move by hand): the positions into Stage && Optics;
    * a map's Line -> SRn or Cursor -> lens axis: an angle, computed in Rotate sample - its current position the
      positions of the file (`base`, where the map was measured), its wanted SRn / SRz the answer's (Cursor -> lens
      axis: the usual way, SRn kept and SRz only), then Compute new position.
    The Go to panel then shows that result; the answer itself in the strip."""
    import dataclasses
    from .._vendor.quickalignment.core.stage import MotorPositions
    names = {f.name for f in dataclasses.fields(MotorPositions)}
    result = result or {}
    what = result.get("from", "")
    where = f"{what} ({result.get('file')})" if result.get("file") else what
    if what in ROTATIONS:
        angles = result.get("srz_only") if what == "map point" and result.get("srz_only") else result
        rot = qa.rotation
        start = {k: float(v) for k, v in (base or {}).items() if k in names and v is not None}
        if start:
            rot.measured.set_value(dataclasses.replace(rot.measured.value(), **start))
        if (base or {}).get("optic") is not None:
            rot.measured_optic.setValue(float(base["optic"]))
        rot.new_srn.setValue(float(angles.get("srn", rot.measured.value().srn)))
        rot.new_srz.setValue(float(angles.get("srz", rot.measured.value().srz)))
        try:
            rot.compute()
        except Exception as exc:                        # noqa: BLE001 (shown, the fields stay)
            status = f"{status} — Rotate sample could not compute: {exc}"
        if getattr(qa, "goto", None) is not None:
            qa.goto.from_rotation(f"Rotate sample, from ARPES viewer: {where}")
        qa.tabs.setCurrentWidget(rot)
    else:
        positions = result.get("target_positions") or {}
        values = {k: float(v) for k, v in positions.items() if k in names and v is not None}
        if values:
            qa.stage.motors.set_value(dataclasses.replace(qa.stage.motors.value(), **values))
        if positions.get("optic") is not None:
            qa.stage.optic_pos.setValue(float(positions["optic"]))
        if values:
            try:
                qa.stage.update_view()
            except Exception:                           # noqa: BLE001 (a value out of the model: shown as is)
                pass
            if getattr(qa, "goto", None) is not None:
                qa.goto.set_source("stage", f"Stage && Optics, from ARPES viewer: {where}")
        qa.tabs.setCurrentWidget(qa.stage)
    qa.viewer_status.setText(status or HINT)
    if html:
        qa.viewer_answer.setHtml(html)
        qa.viewer_answer.show()
    qa.showNormal() if qa.isMinimized() else qa.show()
    qa.raise_()
    qa.activateWindow()
    return qa
