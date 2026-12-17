"""Main window: "Samples" tab (plate editor) and "Stage & Optics" tab."""

from __future__ import annotations

import sys

from ..core.calibration import CalibrationRecord, CalibrationStore
from ..core.geometry import SampleLayout
from ..core.session import Session
from ._qt import QtWidgets, exec_app, install_excepthook
from .calibration_dialog import CalibrationDialog
from .photo_cache import KEEP_DAYS, photo_cache, photo_folder
from ..core.stage import OPTIC_TYPES
from .plate_choice import ask_plate, ask_setup
from .plate_editor import PlateEditor
from .quick_rotation_panel import QuickRotationPanel
from .rotation_panel import RotationPanel
from .stage_panel import StagePanel, set_motor_limits


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, session: Session | None = None, store: CalibrationStore | None = None, optic: str | None = None):
        super().__init__()
        self.setWindowTitle("ANTARES QuickAlignment")
        self.resize(1450, 860)
        self._path: str | None = None

        self.store = store or CalibrationStore()
        set_motor_limits(self.store.motor_limits())  # before the input fields are made
        self.editor = PlateEditor()
        self.stage = StagePanel(lambda: self.editor.layout_model)
        self.editor.config_getter = self.stage.config  # SN_f of the configuration in use, for the height check
        self.stage.default_height_getter = self.editor.default_height  # to tell an H never entered
        self.editor.height_exact_getter = self.stage.is_exact  # the SN hint of Set SN by eye
        self.stage.heightConfirmed.connect(self.editor._refresh_sn_hint)
        self.editor.layoutChanged.connect(self.stage.refresh_targets)
        self.editor.samplesPlaced.connect(self.go_to_stage)
        self.stage.layoutCorrected.connect(self._on_layout_corrected)
        self.rotation = RotationPanel(self.stage, lambda: self.editor.layout_model, self.editor.default_height)
        # on its own: reads only the configuration in use and the plate mounted
        self.quick_rotation = QuickRotationPanel(self.stage, lambda: self.editor.layout_model.plate)
        self.quick_rotation.saveRequested.connect(self.save_found_sample)
        self.cal_dialog = CalibrationDialog(self.store, self.stage, self)
        self.cal_dialog.recordChanged.connect(self._on_record)
        self.cal_dialog.limitsChanged.connect(self._on_limits)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self.editor, "Samples")
        self.tabs.addTab(self.stage, "Stage && Optics")
        self.tabs.addTab(self.rotation, "Rotate sample")
        self.tabs.addTab(self.quick_rotation, "Quick sample rotation (without pre-setup)")
        self.setCentralWidget(self.tabs)

        bar = self.addToolBar("File")
        for text, slot in (
            ("New", self.new_session),
            ("Open…", self.open_session),
            ("Save", self.save_session),
            (None, None),
            ("Configuration…", self.open_calibration),
            ("Change plate…", self.change_plate),
        ):
            if text is None:
                bar.addSeparator()
                continue
            btn = QtWidgets.QToolButton()
            btn.setText(text)
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        bar.addSeparator()
        self.plate_label = QtWidgets.QLabel()
        self.plate_label.setStyleSheet("padding-left: 8px; font-weight: bold;")
        bar.addWidget(self.plate_label)
        self.cal_label = QtWidgets.QLabel()
        self.cal_label.setStyleSheet("padding-left: 12px;")
        bar.addWidget(self.cal_label)
        self.statusBar().showMessage("Draw samples on the plate, then go to “Stage & Optics”.")
        self.set_session(session or Session())
        # the newest calibration configuration (for the chosen optic) is used by default
        self._on_record(self.store.latest(optic))

    def open_calibration(self) -> None:
        self.cal_dialog.show()
        self.cal_dialog.raise_()
        self.cal_dialog.activateWindow()

    def _on_record(self, record: CalibrationRecord) -> None:
        self.stage.set_record(record)
        self.rotation.update_optic()
        self.quick_rotation.update_optic()
        self._show_cal_label()
        self.stage.update_view()

    def _show_cal_label(self) -> None:
        record = self.stage.record
        d = record.plate_shift(self.editor.layout_model.plate.key)
        self.cal_label.setText(f"Configuration: {record.label}"
                               + (f" (made with the {record.plate or 'standard'} plate: SZ0 {d:+g} mm)" if d else ""))
        self.cal_label.setToolTip(record.plate_note(self.editor.layout_model.plate.key))

    def _on_limits(self) -> None:
        self.stage.motors.apply_limits()
        self.rotation.apply_limits()
        self.quick_rotation.apply_limits()
        self.stage.update_view()  # out-of-range and anti-collision readouts with the new limits
        self.statusBar().showMessage("New motor limits in use.")

    def session(self) -> Session:
        return Session(self.editor.layout_model, self.stage.motors.value(), riser_photo=self.stage.session_riser)

    def set_session(self, session: Session) -> None:
        self.stage.session_riser = session.riser_photo  # the plate photo inside the file (shown if none registered)
        self.editor.set_layout(session.layout)
        self.plate_label.setText(f"Plate: {session.layout.plate.name}")
        self.stage.plate_changed()
        self._show_cal_label()
        self.stage.motors.set_value(session.motors)
        self.stage.refresh_targets()
        self.stage.update_view()

    def new_session(self) -> None:
        optic = self.stage.optic_type.currentText()
        setup = ask_setup(self.editor.layout_model.plate, optic if optic in OPTIC_TYPES else OPTIC_TYPES[0], self)
        if setup is None:
            return
        plate, new_optic = setup
        self._path = None
        self.set_session(Session(layout=SampleLayout(plate=plate)))
        if new_optic != optic:
            self._on_record(self.store.latest(new_optic))

    def _on_layout_corrected(self, name: str) -> None:
        self.editor.set_layout(self.editor.layout_model)
        self.statusBar().showMessage(f"Position of {name} corrected.")

    def go_to_stage(self) -> None:
        """Samples are placed: show where they are at the reference orientation in the Stage tab."""
        self.stage.show_start_positions()
        self.tabs.setCurrentWidget(self.stage)
        self.statusBar().showMessage(
            f"Positions of the samples at SRn = {self.stage.config().srn_ref:g}°, SRz = 0° are shown in “Stage & Optics”.")

    def change_plate(self) -> None:
        plate = ask_plate(self.editor.layout_model.plate, self)
        if plate is None:
            return
        session = self.session()
        session.layout.plate = plate  # samples are kept; misplaced ones are flagged
        session.layout.plate_offset_v = 0.0  # another plate goes in: the offset found for the old one is gone
        self.set_session(session)

    def open_session(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open session", "", "Session (*.json)")
        if not path:
            return
        try:
            session = Session.load(path)
            self.set_session(session)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QtWidgets.QMessageBox.critical(self, "Open failed", str(exc))
            return
        self._path = path
        self.statusBar().showMessage(f"Loaded {path}" + self.restore_photos(path, session))

    # -- photos kept with the session file ---------------------------------------------------------------------
    def write_session(self, session: Session, path: str) -> str:
        """Write the session file with its photos: this run's plate (sample) and device photos, with their points,
        copied next to it (`<name>_photos`, listed in the file by relative path), and the plate photo resampled on
        the riser inside the file, so they can be used again after the program is closed, or on another computer
        (Beamtime Assistant). Raises OSError if the session file cannot be written (a failure with the photos only
        gives a note). Returns a note for the status bar."""
        note = ""
        try:
            session.photos = photo_cache().save_photos(path, session.layout.plate.key)
        except OSError as exc:
            session.photos, note = [], f" (photos not kept: {exc})"
        if session.photos:
            note = f"; photos kept {KEEP_DAYS:g} days in {photo_folder(path).name}"
        riser = self.stage.riser_photo()
        session.riser_photo = riser if riser is not None and riser.plate == session.layout.plate.key else None
        session.save(path)
        return note

    def restore_photos(self, path: str, session: Session | None = None) -> str:
        """Photos saved with the session come back among the recent photos (and for the photo on the riser in
        Stage & Optics). Returns a note for the status bar."""
        n = photo_cache().restore_photos(path, session)
        self.stage.refresh_photo_choice()
        note = f"; {n} photo(s) from {photo_folder(path).name} among the recent photos" if n else ""
        if session is not None and session.warnings:
            note += " (" + "; ".join(session.warnings[:3]) + ")"
        return note

    def save_session(self) -> None:
        """Save to the session's file; the first save asks for the file name."""
        path = self._path
        if path is None:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save session", "session.json", "Session (*.json)")
            if not path:
                return
        try:
            note = self.write_session(self.session(), path)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Save failed", f"The session could not be saved to\n{path}:\n\n{exc}")
            return
        self._path = path
        self.statusBar().showMessage(f"Saved {self._path}" + note)


    # -- a sample found without pre-setup (Quick sample rotation) -----------------------------------------------
    def ask_found_sample(self, default: str) -> tuple[str, bool] | None:
        """Name of the sample found, and whether to add it to the samples already drawn (False: a configuration of
        this sample only); None: not saved. Tests replace it."""
        name, ok = QtWidgets.QInputDialog.getText(self, "Save as sample configuration", "Name of the sample:",
                                                  text=default)
        name = name.strip() if ok else ""
        if not name:
            return None
        add = False
        others = [s.name for s in self.editor.layout_model.samples]
        if others:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Save as sample configuration",
                                        f"The plate already has {len(others)} sample(s) ({', '.join(others[:5])}"
                                        f"{', …' if len(others) > 5 else ''}).\n\nAdd {name} to them, or make a "
                                        f"configuration of {name} only?", parent=self)
            add_btn = box.addButton("Add to the plate", QtWidgets.QMessageBox.YesRole)
            only = box.addButton(f"{name} only", QtWidgets.QMessageBox.NoRole)
            box.addButton(QtWidgets.QMessageBox.Cancel)
            box.exec() if hasattr(box, "exec") else box.exec_()
            if box.clickedButton() not in (add_btn, only):
                return None
            add = box.clickedButton() is add_btn
        return name, add

    def ask_save_path(self, default: str) -> str | None:
        """File of the new sample configuration; None: cancelled. Tests replace it."""
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save sample configuration", default, "Session (*.json)")
        return path or None

    def save_found_sample(self) -> str | None:
        """Quick sample rotation, "Save as sample configuration…": the sample found at 1. Current position (on the
        beam, in focus) as a sample of the plate, at the point the optic focus gives (QuickRotationPanel.locate), in a
        session saved to a file and then used, so that Stage & Optics and Rotate sample work on it (as ANTARES-srv's
        Beamtime Assistant does after Read the motors now). Returns the file, or None."""
        import re
        import time
        from ..core.geometry import SampleLayout
        quick = self.quick_rotation
        layout = self.editor.layout_model
        answer = self.ask_found_sample(layout.unique_name("Sample_"))
        if answer is None:
            return None
        name, add = answer
        try:
            sample = quick.found_sample(name)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Save as sample configuration", f"Not saved: {exc}")
            return None
        if add:
            if name in {s.name for s in layout.samples}:
                sample.name = layout.unique_name(name + "_")
            new = SampleLayout(plate=layout.plate, samples=list(layout.samples) + [sample],
                               plate_offset_v=layout.plate_offset_v)
        else:
            new = SampleLayout(plate=layout.plate, samples=[sample])
        session = Session(layout=new, motors=quick.measured.value())
        safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", sample.name)[:40] or "sample"
        path = self.ask_save_path(f"{safe}_{time.strftime('%Y-%m-%d_%H%M%S')}.json")
        if not path:
            return None
        try:
            photos_note = self.write_session(session, path)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Save failed", f"Not saved to\n{path}:\n\n{exc}")
            return None
        self.set_session(session)
        self.stage.optic_pos.setValue(quick.measured_optic.value())  # the optic as it is now (in focus)
        self._path = path
        index = self.stage.target_combo.findText(sample.name)
        if index >= 0:
            self.stage.target_combo.setCurrentIndex(index)
        self.tabs.setCurrentWidget(self.stage)
        h = sample.height
        self.statusBar().showMessage(f"Sample configuration saved: {sample.name} at x = {sample.u:.3f}, "
                                     f"y = {sample.v:.3f} mm, H = {h:.3f} mm ({path}). It is the session in use"
                                     + photos_note + ".")
        return path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(argv)
    install_excepthook("QuickAlignment")
    app.aboutToQuit.connect(photo_cache().clear)  # photos kept for this run (also deleted at exit)
    session, path = Session(), None
    if len(argv) > 1:
        try:
            session, path = Session.load(argv[1]), argv[1]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QtWidgets.QMessageBox.critical(None, "Open failed",
                                           f"The session {argv[1]} could not be read:\n\n{exc}\n\nStarting empty.")
    # plate and focusing optic are confirmed at every start
    setup = ask_setup(session.layout.plate)
    if setup is None:
        return 0
    session.layout.plate, optic = setup
    win = MainWindow(session, optic=optic)
    win._path = path
    if path:
        note = win.restore_photos(path, session)
        if note:
            win.statusBar().showMessage(f"Loaded {path}" + note)
    win.show()
    return exec_app(app)
