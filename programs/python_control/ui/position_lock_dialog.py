# -*- coding: utf-8 -*-
"""
The reference SPEM of the drift correction (acquisition/position_lock.py), asked when the box "Keep the beam on the
same sample point (drift correction with a reference SPEM)" is ticked (Data acquisition window) or when the Start of a
long scan asks about the corrections:

1. choose a FINE SPEM (PI X x PI Y) WITH CONTRAST: a file (the NeXus file of a SPEM of this program, a COOX NeXus
   file, or a result scan_results/*_spem.json), or the last SPEM measured by this program;
2. click the measurement point on the image (at first: the piezo position read now, when inside the image);
3. "Find the check area": the program decides from the image how small the area and how coarse the step of the
   checks may be (plan_region: the fewest points that still find a drift up to the maximum drift). A SPEM without
   enough contrast around the point is refused, with the reason: choose another SPEM or another point.
   Automatic off: the half width and the step typed are tested instead.
OK is possible only after a successful "Find the check area".
"""
import glob
import os

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QPushButton, QVBoxLayout)

from acquisition import position_lock

from .imageview import ImageView

PROMPT = ("Choose a FINE SPEM (PI X x PI Y) with CLEAR CONTRAST around the measurement point (an edge, a flake, a "
          "particle): the drift is found by comparing small SPEM images with it. A flat area cannot be followed. "
          "Then click the measurement point on the image and press 'Find the check area'.")


def last_spem(results_dir=None):
    """The newest SPEM result of this program (scan_results/*_spem.json), or None."""
    from acquisition import engine
    folder = results_dir or engine.RESULTS
    files = sorted(glob.glob(os.path.join(folder, "*_spem.json")), key=os.path.getmtime)
    return files[-1] if files else None


class DriftReferenceDialog(QDialog):
    def __init__(self, parent, manager, settings=None):
        super(DriftReferenceDialog, self).__init__(parent)
        self.setWindowTitle("Drift correction: the reference SPEM")
        self.manager = manager
        self.spec = position_lock.config_of(manager.config)["drift"]
        self.ref, self.point, self.area, self.result = None, None, None, None
        body = QVBoxLayout(self)
        prompt = QLabel(PROMPT)
        prompt.setWordWrap(True)
        prompt.setObjectName("warn")
        body.addWidget(prompt)
        row = QHBoxLayout()
        self.choose = QPushButton("Choose a SPEM file ...")
        self.choose.clicked.connect(self._choose)
        self.last = QPushButton("Use the last SPEM of this program")
        self.last.clicked.connect(self._use_last)
        self.last.setEnabled(last_spem() is not None)
        row.addWidget(self.choose)
        row.addWidget(self.last)
        row.addStretch(1)
        body.addLayout(row)
        self.source = QLabel("No reference chosen")
        self.source.setWordWrap(True)
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.source)
        self.view = ImageView("Choose a SPEM")
        self.view.setMinimumSize(420, 360)
        self.view.clicked.connect(self._clicked)
        body.addWidget(self.view, 1)
        form = QFormLayout()
        self.max_drift = self._spin(0.5, 50.0, float(self.spec["max_drift_um"]), " um")
        self.max_drift.setToolTip("The largest drift between two checks that must still be found (the sample moves "
                                  "0..10 um in hours). Larger: a larger check area.")
        form.addRow("Largest drift between two checks", self.max_drift)
        self.every = self._spin(1.0, 240.0, float(self.spec["check_every_s"]) / 60.0, " min")
        form.addRow("Check every", self.every)
        self.auto = QCheckBox("Automatic: the smallest area and coarsest step that still find the drift")
        self.auto.setChecked(True)
        self.auto.toggled.connect(self._auto_toggled)
        form.addRow("Check area", self.auto)
        self.half = self._spin(1.0, 100.0, 10.0, " um")
        self.step = self._spin(0.05, 10.0, 1.0, " um")
        form.addRow("Half width (not automatic)", self.half)
        form.addRow("Step (not automatic)", self.step)
        body.addLayout(form)
        self._auto_toggled(True)
        find = QPushButton("Find the check area")
        find.clicked.connect(self._find)
        body.addWidget(find)
        self.answer = QLabel("")
        self.answer.setWordWrap(True)
        body.addWidget(self.answer)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Use this reference")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        body.addWidget(self.buttons)
        if settings and settings.get("reference"):
            self.load(settings["reference"], settings.get("point"))
        self.resize(640, 820)

    @staticmethod
    def _spin(low, high, value, suffix):
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(2)
        box.setValue(value)
        box.setSuffix(suffix)
        return box

    def _auto_toggled(self, on):
        self.half.setEnabled(not on)
        self.step.setEnabled(not on)
        self._forget()

    def _forget(self):
        self.area = None
        if hasattr(self, "buttons"):
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)

    # ---- the reference ---------------------------------------------------------------------------------------
    def _choose(self):
        from acquisition import engine
        start = os.environ.get("ANTARES_NEXUS_DIR") or engine.RESULTS
        path, _ = QFileDialog.getOpenFileName(self, "A fine SPEM with contrast", start,
                                              "SPEM (*.nxs *.h5 *.hdf5 *.json);;All files (*)")
        if path:
            self.load(path)

    def _use_last(self):
        path = last_spem()
        if path:
            self.load(path)

    def load(self, path, point=None):
        """Read the SPEM; the point at `point`, else the piezo read now (inside the image), else the centre."""
        self._forget()
        try:
            self.ref = position_lock.load_reference(path, tuple(self.spec["axes"]))
        except Exception as exc:                        # noqa: BLE001 (the reason is shown)
            self.ref = None
            self.source.setText("NOT usable: %s" % exc)
            self.view.clear("Choose a fine SPEM (PI X x PI Y)")
            return False
        ref = self.ref
        settings = ref.params or {}
        self.source.setText("%s\n%d x %d points, step %.3g um; analyser %s eV, %s, %s, %s ms%s" % (
            path, ref.z.shape[0], ref.z.shape[1], ref.step, settings.get("fix_energy", "?"),
            settings.get("lens_mode", "?"), settings.get("pass_energy", "?"), settings.get("step_time_ms", "?"),
            "" if ref.params else "  (NO analyser settings in this file: the checks use the analyser as it is set "
            "for the scan)"))
        a, b = ref.a, ref.b
        self.view.set_data(ref.z.T, [float(a[0]), float((a[-1] - a[0]) / max(1, len(a) - 1)), len(a)],
                           [float(b[0]), float((b[-1] - b[0]) / max(1, len(b) - 1)), len(b)],
                           self.spec["axes"][0] + " (um)", self.spec["axes"][1] + " (um)", "click the measurement point")
        if point is None:
            point = self._piezo_now()
        if point is None or not (min(a) <= point[0] <= max(a) and min(b) <= point[1] <= max(b)):
            point = (float((a[0] + a[-1]) / 2.0), float((b[0] + b[-1]) / 2.0))
        self._set_point(point)
        return True

    def _piezo_now(self):
        out = []
        for axis in self.spec["axes"]:
            spec = self.manager.config["motors"]["axes"].get(axis) or {}
            try:
                out.append(float(self.manager.gateway.read_attribute(
                    spec["device"], spec.get("read_attribute") or spec["attribute"])["value"]))
            except Exception:                           # noqa: BLE001
                return None
        return tuple(out)

    def _clicked(self, x, y):
        if self.ref is not None:
            self._set_point((float(x), float(y)))

    def _set_point(self, point):
        self._forget()
        self.point = point
        self.view.set_marker(y=point[1], x=point[0])
        self.answer.setText("Measurement point %s = %.4g, %s = %.4g um. Press 'Find the check area'." % (
            self.spec["axes"][0], point[0], self.spec["axes"][1], point[1]))
        self.answer.setObjectName("")

    # ---- the check area --------------------------------------------------------------------------------------
    def _find(self):
        if self.ref is None or self.point is None:
            self.answer.setText("Choose a SPEM first.")
            return
        spec = dict(self.spec, max_drift_um=float(self.max_drift.value()))
        from PyQt5.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if self.auto.isChecked():
                area = position_lock.plan_region(self.ref, self.point, spec)
            else:
                area = position_lock.plan_region(self.ref, self.point, spec, float(self.half.value()),
                                                 float(self.step.value()))
        finally:
            QApplication.restoreOverrideCursor()
        if not area["ok"]:
            self.area = None
            self.answer.setText("NOT POSSIBLE: %s (contrast here %.2f)." % (area["why"], area["contrast"] or 0.0))
            self.answer.setStyleSheet("color: #d32f2f; font-weight: bold;")
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
            return
        self.area = area
        settings = position_lock.drift_settings(self.ref, self.point, area, spec, self.every.value() * 60.0)
        seconds = position_lock.check_seconds(area["points"], settings, spec)
        n = int(round(area["points"] ** 0.5))
        self.answer.setText("OK: each check is a small SPEM of %d x %d points, +-%g um around the point, step %g um "
                            "(contrast %.2f), about %s, every %g min. A drift up to %g um between two checks is found."
                            % (n, n, area["half_width_um"], area["step_um"], area["contrast"],
                               "%.0f s" % seconds if seconds < 120 else "%.1f min" % (seconds / 60.0),
                               self.every.value(), spec["max_drift_um"]))
        self.answer.setStyleSheet("color: #2e7d32; font-weight: bold;")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)

    def _accept(self):
        if self.area is None:
            return
        spec = dict(self.spec, max_drift_um=float(self.max_drift.value()))
        self.result = position_lock.drift_settings(self.ref, self.point, self.area, spec, self.every.value() * 60.0)
        self.result["max_drift_um"] = float(self.max_drift.value())
        self.accept()


def choose_reference(parent, manager):
    """The dialog; the settings for ScanManager.drift_lock, or None (cancelled)."""
    dialog = DriftReferenceDialog(parent, manager, manager.drift_lock)
    return dialog.result if dialog.exec_() == QDialog.Accepted else None


def ask_corrections(parent, manager, seconds):
    """A scan longer than position_lock.ask_above_h: use the two corrections? True: start (with the boxes as
    chosen here), False: go back."""
    from PyQt5.QtWidgets import QMessageBox
    spec = position_lock.config_of(manager.config)
    offered = position_lock.drift_offered(manager.config)     # the drift correction: hidden since 2026-12-17
    box = QMessageBox(QMessageBox.Question, "Long scan: automatic correction%s?" % ("s" if offered else ""),
                      "This scan measures for about %.1f h (more than %g h; the moves add to it).\n\nDuring a long "
                      "scan the beam intensity changes (M1A heats)%s. Use the automatic correction%s? %s between two "
                      "points, after the point is saved, and %s noted in the data." % (
                          seconds / 3600.0, float(spec["ask_above_h"]), " and the sample drifts" if offered else "",
                          "s" if offered else "", "They act" if offered else "It acts",
                          "are" if offered else "is"), QMessageBox.NoButton, parent)
    m1a = QCheckBox(position_lock.M1A_LABEL)
    m1a.setToolTip(position_lock.M1A_TITLE)
    m1a.setChecked(bool(manager.m1a_lock))
    drift = QCheckBox(position_lock.DRIFT_LABEL)
    drift.setToolTip(position_lock.DRIFT_TITLE)
    drift.setChecked(bool(manager.drift_lock))
    holder = QVBoxLayout()
    holder.addWidget(m1a)
    if offered:
        holder.addWidget(drift)
    else:
        drift.setChecked(False)
    layout = box.layout()
    from PyQt5.QtWidgets import QWidget
    extra = QWidget()
    extra.setLayout(holder)
    layout.addWidget(extra, layout.rowCount(), 0, 1, layout.columnCount())
    go = box.addButton("Start", QMessageBox.YesRole)
    box.addButton("Go back", QMessageBox.RejectRole)
    box.setDefaultButton(go)
    box.exec_()
    if box.clickedButton() is not go:
        return False
    manager.m1a_lock = m1a.isChecked()
    if not offered:
        pass                                            # hidden: left as it is (the scans do not use it)
    elif drift.isChecked() and not manager.drift_lock:
        settings = choose_reference(parent, manager)
        if settings is None:
            return False
        manager.drift_lock = settings
    elif not drift.isChecked():
        manager.drift_lock = None
    return True
