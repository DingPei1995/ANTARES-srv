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
Open / Save / Change plate (the plate is the sample configuration's).

Without a sample configuration (none chosen in Samples & devices, owner 2026-12-11) the window has only
QuickAlignment's "Quick sample rotation (without pre-setup)" tab, as in ANTARES-stage-alignment: a sample found on
the beam and in focus, nothing else known (`quick=True`). Its Read the motors now means the sample was found: the
main panel asks whether to save that position as a sample configuration (one sample at the point the optic focus
gives, MainPanel.save_found_sample); saved, it is the configuration in use and the window is made again with the two
tabs, as it is once a sample configuration is chosen. The optic is the global one (Current optics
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


def targets_window(assistant, optic: str, motors=None, actions=None, read_now=None, quick=False, found=None):
    """QuickAlignment's window with its Stage & Optics and Rotate sample tabs on the Assistant's plate, and the strip
    at the bottom: ARPES viewer's answers and (`actions`, ui/move_measure.py) Go to position….
    `quick`: no sample configuration yet, only the Quick sample rotation (without pre-setup) tab; `found(qa)` after its
    Read the motors now (the sample was found: save its position?)."""
    if quick:
        qa = quick_rotation_window(assistant, optic, motors, actions, read_now)
        qa.on_found = found
        return qa
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    session = Session(layout=assistant.stage.session.layout)
    if motors is not None:
        session.motors = motors
    qa = MainWindow(session, store=store, optic=optic)
    record = record_for(assistant, store, optic)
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
    adjust_piezo_buttons(qa, assistant)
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


def record_for(assistant, store, optic: str):
    """The configuration of the stage session when it was made for `optic` (the global optic); else the newest one
    of that optic (owner, 2026-12-14: never the capillary's configuration with the zone plate in use, or the reverse)."""
    record = getattr(assistant.stage.session, "record", None)
    wanted = "capillary" if "capillary" in str(optic).lower() else "zone plate"
    if record is None or record.optic_name != wanted:
        try:
            return store.latest(optic)
        except Exception:                               # noqa: BLE001 (no configuration of that optic)
            return record
    return record


QUICK_TAB = "Quick sample rotation (without pre-setup)"


def quick_rotation_window(assistant, optic: str, motors=None, actions=None, read_now=None):
    """No sample configuration: QuickAlignment's window with its Quick sample rotation (without pre-setup) tab only
    (it reads only the configuration of the optic in use and the plate mounted); "Read the motors now" and "From a
    previous scan…" in its 1. Current position, and (`actions`) the Go to strip at the bottom, as with a sample
    configuration."""
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    session = Session(layout=assistant.stage.session.layout)
    if motors is not None:
        session.motors = motors
    qa = MainWindow(session, store=store, optic=optic)
    record = record_for(assistant, store, optic)
    if record is not None:
        qa._on_record(record)
    qa.quick = True
    qa.setWindowTitle(TITLE + " — without pre-setup")
    qa.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
    for index in reversed(range(qa.tabs.count())):
        if qa.tabs.widget(index) is not qa.quick_rotation:
            qa.tabs.removeTab(index)
    from .workbench import hide_tools
    hide_tools(qa, KEPT_TOOLS)                          # Configuration… only
    qa.stage.optic_type.setEnabled(False)               # the optic is the global one (Current optics)
    if actions is not None:
        from .move_measure import action_bar, add_read_buttons, previous_scans
        read_now = read_now or assistant.exp.positions
        add_read_buttons(qa, read_now, lambda: previous_scans(assistant.data))
        dock = QtWidgets.QDockWidget("Go to position", qa)
        dock.setObjectName("go_to_position")
        dock.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        holder = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(holder)
        box.setContentsMargins(6, 2, 6, 4)
        box.addWidget(action_bar(qa, actions, read_now))
        box.addWidget(qa.move_status)
        dock.setWidget(holder)
        qa.addDockWidget(QtCore.Qt.BottomDockWidgetArea, dock)
        qa.viewer_dock = dock
    qa.tabs.setCurrentWidget(qa.quick_rotation)
    qa.statusBar().showMessage("No sample configuration chosen (Samples & devices): only the quick sample rotation "
                               "without pre-setup. Choose a sample configuration for Stage & Optics and Rotate sample.")
    return qa


def _button(qa, text):
    return next((b for b in qa.stage.findChildren(QtWidgets.QPushButton) if b.text() == text), None)


def adjust_piezo_buttons(qa, assistant):
    """Two buttons of Stage & Optics that left something undone (owner, 2026-12-04):

    * *Centre the piezo*: the sample was seen on the beam with PIX / PIY off the centre, so the plate drawing's position
      of it is not exact. After the move, asks whether to correct it in memory (the sample's x and the plate offset, as
      "found on the beam"; the sample configuration file is not touched);
    * *Fine tunings by ZPS/CPS*: ST / SN / SZ were computed with the piezo where it was seen; the result now has the
      piezo at its centre (PIX = PIY = 150 µm), the same point on the analyzer focus."""
    from .._vendor.quickalignment.alignment.rotation import recentre_piezo
    stage = qa.stage
    centre, fine = _button(qa, "Centre the piezo"), _button(qa, "Fine tunings by ZPS/CPS")

    def pi():
        return stage.config().pi_center

    def centred():
        seen = stage.motors.value()
        label = stage.target_combo.currentText()
        sample = stage._target_sample()
        p = stage.centre_piezo()
        if p is None or sample is None:
            return p
        answer = QtWidgets.QMessageBox.question(
            qa, "Correct the sample position?",
            f"{label} was seen on the beam with PIX = {seen.pix:.2f}, PIY = {seen.piy:.2f} µm: its position in the "
            "drawing is not exact.\n\nCorrect it in memory (the sample's x with its devices, and the plate offset, as "
            "\"found on the beam\"; H kept)? The sample configuration file is not changed.",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes)
        if answer != QtWidgets.QMessageBox.Yes:
            return p
        try:
            r = assistant.stage.found_on_beam(label, {k: getattr(seen, k) for k in ("st", "sz", "sn", "srn", "srz",
                                                                                    "pix", "piy")}, apply=True)
        except Exception as exc:                         # noqa: BLE001 (shown, nothing corrected)
            QtWidgets.QMessageBox.warning(qa, "Correct the sample position", f"Nothing corrected: {exc}")
            return p
        stage.layoutCorrected.emit(label)
        stage.refresh_targets()
        stage.goto_label.setText(stage.goto_label.text() + f"<br><span style='color:#207020'>Corrected in memory: "
                                 f"{r.get('applied', label + ' corrected')}</span>")
        return p

    def fine_tuned():
        out = stage.bring_found_to_focal_plane()
        if out is None:
            return out
        new, optic = out
        c = pi()
        if abs(new.pix - c) < 1e-6 and abs(new.piy - c) < 1e-6:
            return out
        p = recentre_piezo(stage.model(), new, optic, stage.calibration())
        if stage._go_to(p.same_point, "The piezo-centred position cannot be reached", optic=optic):
            stage.goto_label.setText(stage.goto_label.text() + f"<br>Piezo centred ({c:g} / {c:g} µm), the same point "
                                     f"on the focus: ST = {p.same_point.st:.4f}, SZ = {p.same_point.sz:.4f}, SN = {p.same_point.sn:.4f}.")
            return p.same_point, optic
        return out

    for button, action in ((centre, centred), (fine, fine_tuned)):
        if button is not None:
            button.clicked.disconnect()
            button.clicked.connect(lambda *_, a=action: a())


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
