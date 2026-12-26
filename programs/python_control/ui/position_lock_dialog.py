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
from PyQt5.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                             QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout)

from acquisition import position_lock

from .imageview import ImageView

PROMPT = ("Choose a FINE SPEM (PI X x PI Y) with CLEAR CONTRAST (an edge, a flake, a gold pad): click 1 to 3 "
          "measurement points (P1..P3), optionally draw 2+ reference boundary lines across a reference feature "
          "(e.g. gold pad edges), choose how the sample reacts to the beam, and press 'Find / verify check'.")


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
        self.max_points = max(1, int(self.spec.get("max_points", position_lock.MAX_DRIFT_POINTS)))
        self.ref, self.area, self.result = None, None, None
        self.points = []                                # 1..max_points [(x, y), ...] in axis um
        self.active_point = 0
        self._adding_point = False
        body = QVBoxLayout(self)
        prompt = QLabel(PROMPT)
        prompt.setWordWrap(True)
        prompt.setObjectName("warn")
        body.addWidget(prompt)

        columns = QHBoxLayout()
        left = QVBoxLayout()
        right = QVBoxLayout()

        row = QHBoxLayout()
        self.choose = QPushButton("Choose a SPEM file ...")
        self.choose.clicked.connect(self._choose)
        self.last = QPushButton("Use the last SPEM of this program")
        self.last.clicked.connect(self._use_last)
        self.last.setEnabled(last_spem() is not None)
        row.addWidget(self.choose)
        row.addWidget(self.last)
        row.addStretch(1)
        left.addLayout(row)
        self.source = QLabel("No reference chosen")
        self.source.setWordWrap(True)
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left.addWidget(self.source)
        self.view = ImageView("Choose a SPEM")
        from PyQt5.QtWidgets import QSizePolicy
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.view.setMinimumSize(420, 340)
        self.view.set_equal_aspect(True)
        self.view.clicked.connect(self._clicked)
        self.view.dragged.connect(self._line_drawn)
        left.addWidget(self.view, 1)

        # Reference boundary line & multi-point tools (up to 3 measurement points)
        self.boundary_lines = []                        # list of (x0, y0, x1, y1) in axis units
        tool_row = QHBoxLayout()
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.pick_point_btn = QPushButton("Click measurement point")
        self.pick_point_btn.setCheckable(True)
        self.pick_point_btn.setChecked(True)
        self.pick_point_btn.setToolTip("Click on the SPEM image to mark the active measurement point (up to %d points)."
                                       % self.max_points)
        self.draw_line_btn = QPushButton("Draw boundary line")
        self.draw_line_btn.setCheckable(True)
        self.draw_line_btn.setToolTip("Drag across a reference feature edge (e.g. gold pad) at any angle. Strictly "
                                      "requires at least 2 nearly perpendicular boundaries (60..120 deg).")
        self.tool_group.addButton(self.pick_point_btn)
        self.tool_group.addButton(self.draw_line_btn)
        self.pick_point_btn.toggled.connect(lambda on: self._tool_changed(False) if on else None)
        self.draw_line_btn.toggled.connect(lambda on: self._tool_changed(True) if on else None)
        self.add_point_btn = QPushButton("+ Add point (max %d)" % self.max_points)
        self.add_point_btn.setToolTip("Add another measurement point on the reference SPEM (at most %d points share "
                                      "the same rigid sample drift)." % self.max_points)
        self.add_point_btn.clicked.connect(self._arm_add_point)
        self.remove_point_btn = QPushButton("Remove point")
        self.remove_point_btn.setToolTip("Remove the last extra measurement point (keeps at least P1).")
        self.remove_point_btn.clicked.connect(self._remove_last_point)
        self.undo_line_btn = QPushButton("Undo line")
        self.undo_line_btn.clicked.connect(self._undo_line)
        self.clear_lines_btn = QPushButton("Clear lines")
        self.clear_lines_btn.clicked.connect(self._clear_lines)
        tool_row.addWidget(self.pick_point_btn)
        tool_row.addWidget(self.add_point_btn)
        tool_row.addWidget(self.remove_point_btn)
        tool_row.addWidget(self.draw_line_btn)
        tool_row.addWidget(self.undo_line_btn)
        tool_row.addWidget(self.clear_lines_btn)
        tool_row.addStretch(1)
        left.addLayout(tool_row)
        self.points_label = QLabel("Measurement points: none (click on the SPEM; up to %d points)" % self.max_points)
        self.points_label.setWordWrap(True)
        left.addWidget(self.points_label)
        self.use_lines = QCheckBox("Use drawn reference boundary lines (fast 1D scans across e.g. a gold pad)")
        self.use_lines.setToolTip("Ticked: tracks 2D drift using 1D scans along your drawn reference lines (much "
                                  "faster and completely away from beam damage/clean at the measurement point).")
        self.use_lines.toggled.connect(self._use_lines_toggled)
        left.addWidget(self.use_lines)
        self.lines_label = QLabel("Reference lines: none (using 2D small SPEM around the measurement point)")
        self.lines_label.setWordWrap(True)
        left.addWidget(self.lines_label)

        # Beam effect mode tick boxes (mutually exclusive): Normal / Beam clean / Beam damage
        effect_box = QGroupBox("Sample reaction to the beam (choose one)")
        effect_layout = QVBoxLayout(effect_box)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_normal = QCheckBox(position_lock.BEAM_EFFECT_LABELS[position_lock.BEAM_EFFECT_NORMAL])
        self.mode_normal.setToolTip(
            "Standard mode: no beam-induced intensity change expected. Compensates sample drift and keeps the beam "
            "on the same sample point.")
        self.mode_clean = QCheckBox(position_lock.BEAM_EFFECT_LABELS[position_lock.BEAM_EFFECT_CLEAN])
        self.mode_clean.setToolTip(
            "Beam clean effect: irradiation raises intensity at the spot. Masks the irradiated spot and uses robust "
            "correlation so the bright spot does not bias drift detection, and keeps the beam on this cleaned point.")
        self.mode_damage = QCheckBox(position_lock.BEAM_EFFECT_LABELS[position_lock.BEAM_EFFECT_DAMAGE])
        self.mode_damage.setToolTip(
            "Beam damage effect: irradiation lowers intensity at the spot. Masks damaged spot(s) and uses robust "
            "correlation so dark craters do not bias drift detection; when local intensity drops past the threshold, "
            "moves to the nearest undamaged neighboring point on the same sample region.")
        self._mode_boxes = {
            position_lock.BEAM_EFFECT_NORMAL: self.mode_normal,
            position_lock.BEAM_EFFECT_CLEAN: self.mode_clean,
            position_lock.BEAM_EFFECT_DAMAGE: self.mode_damage,
        }
        for mode in position_lock.BEAM_EFFECT_MODES:
            box = self._mode_boxes[mode]
            self.mode_group.addButton(box)
            effect_layout.addWidget(box)
            box.toggled.connect(self._mode_toggled)
        self.mode_normal.setChecked(True)
        right.addWidget(effect_box)

        form = QFormLayout()
        self.max_drift = self._spin(0.5, 50.0, float(self.spec["max_drift_um"]), " um")
        self.max_drift.setToolTip("The largest drift between two checks that must still be found (the sample moves "
                                  "0..10 um in hours). Larger: a larger check area.")
        self.max_drift.valueChanged.connect(lambda _v: self._forget())
        form.addRow("Largest drift between two checks", self.max_drift)
        self.every = self._spin(1.0, 240.0, float(self.spec["check_every_s"]) / 60.0, " min")
        form.addRow("Check every", self.every)
        self.spot_radius = self._spin(0.5, 10.0, float(self.spec["spot_radius_um"]), " um")
        self.spot_radius.setToolTip("Radius around the irradiated spot excluded during correlation in Beam clean / "
                                    "Beam damage modes.")
        self.spot_radius.valueChanged.connect(lambda _v: self._forget())
        form.addRow("Beam spot mask radius", self.spot_radius)
        self.damage_drop = self._spin(5.0, 80.0, 100.0 * float(self.spec["damage_threshold"]), " %")
        self.damage_drop.setDecimals(1)
        self.damage_drop.setToolTip("Local intensity drop at the spot (relative to undamaged baseline, after "
                                    "compensating global flux) that triggers moving to a fresh neighbor.")
        self.damage_drop.valueChanged.connect(lambda _v: self._forget())
        form.addRow("Damage drop threshold", self.damage_drop)
        self.avoid_dist = self._spin(0.5, 20.0, float(self.spec["avoid_distance_um"]), " um")
        self.avoid_dist.setToolTip("Minimum distance from every damaged spot when choosing a fresh neighbor.")
        self.avoid_dist.valueChanged.connect(lambda _v: self._forget())
        form.addRow("Avoid damaged spot by", self.avoid_dist)
        self.max_hop = self._spin(1.0, 30.0, float(self.spec["max_hop_radius_um"]), " um")
        self.max_hop.setToolTip("Maximum distance from the original marked point when moving to a fresh neighbor.")
        self.max_hop.valueChanged.connect(lambda _v: self._forget())
        form.addRow("Max neighbor distance", self.max_hop)
        self.auto = QCheckBox("Automatic: smallest area / coarsest step")
        self.auto.setChecked(True)
        self.auto.toggled.connect(self._auto_toggled)
        form.addRow("Check area", self.auto)
        self.half = self._spin(1.0, 100.0, 10.0, " um")
        self.step = self._spin(0.05, 10.0, 1.0, " um")
        form.addRow("Half width (not automatic)", self.half)
        form.addRow("Step (not automatic)", self.step)
        right.addLayout(form)
        find = QPushButton("Find / verify check")
        find.clicked.connect(self._find)
        right.addWidget(find)
        self.answer = QLabel("")
        self.answer.setWordWrap(True)
        right.addWidget(self.answer)
        right.addStretch(1)

        columns.addLayout(left, 3)
        columns.addLayout(right, 2)
        body.addLayout(columns, 1)

        self._auto_toggled(True)
        self._update_mode_controls()
        self._update_lines_ui()
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Use this reference")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        body.addWidget(self.buttons)
        if settings:
            self.set_beam_effect_mode(settings.get("beam_effect") or self.spec.get("beam_effect"))
            if settings.get("spot_radius_um") is not None:
                self.spot_radius.setValue(float(settings["spot_radius_um"]))
            if settings.get("damage_threshold") is not None:
                self.damage_drop.setValue(100.0 * float(settings["damage_threshold"]))
            if settings.get("avoid_distance_um") is not None:
                self.avoid_dist.setValue(float(settings["avoid_distance_um"]))
            if settings.get("max_hop_radius_um") is not None:
                self.max_hop.setValue(float(settings["max_hop_radius_um"]))
            if settings.get("reference"):
                saved_pts = settings.get("sample_points") or (
                    [settings["point"]] if settings.get("point") else None)
                if saved_pts:
                    self.load(settings["reference"], saved_pts[0], extra_points=saved_pts[1:])
                else:
                    self.load(settings["reference"], None)
            if settings.get("method") == "lines" and settings.get("lines"):
                for ln in settings["lines"]:
                    p0, p1 = ln["p0"], ln["p1"]
                    self.add_boundary_line(p0[0], p0[1], p1[0], p1[1])
        self._update_points_ui()
        self.resize(1080, 740)

    @property
    def point(self):
        return self.points[0] if self.points else None

    @staticmethod
    def _spin(low, high, value, suffix):
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(2)
        box.setValue(value)
        box.setSuffix(suffix)
        return box

    def _tool_changed(self, draw_mode):
        self.view.set_draw("free_line" if draw_mode else None)
        if draw_mode:
            self._adding_point = False

    def _arm_add_point(self):
        if self.ref is None or len(self.points) >= self.max_points:
            return
        self.pick_point_btn.setChecked(True)
        self._adding_point = True
        self.answer.setText("Click on the SPEM image to place measurement point P%d (max %d)." % (
            len(self.points) + 1, self.max_points))
        self.answer.setStyleSheet("")

    def add_measurement_point(self, x, y):
        """Programmatically append a measurement point (up to max_points = 3); returns True if added."""
        if self.ref is None or len(self.points) >= self.max_points:
            return False
        self._forget()
        self.points.append((float(x), float(y)))
        self.active_point = len(self.points) - 1
        self._adding_point = False
        self._update_points_ui()
        return True

    def _remove_last_point(self):
        if len(self.points) <= 1:
            return
        self._forget()
        self.points.pop()
        self.active_point = min(self.active_point, len(self.points) - 1)
        self._adding_point = False
        self._update_points_ui()

    def _update_points_ui(self):
        has_ref = self.ref is not None
        if hasattr(self, "add_point_btn"):
            self.add_point_btn.setEnabled(has_ref and len(self.points) < self.max_points)
            self.remove_point_btn.setEnabled(has_ref and len(self.points) > 1)
        if not self.points:
            self.view.set_marker(y=None, x=None)
            self.view.set_overlay_points([])
            if hasattr(self, "points_label"):
                self.points_label.setText("Measurement points: none (click on the SPEM; up to %d points)" % self.max_points)
            return
        act = self.points[min(self.active_point, len(self.points) - 1)]
        self.view.set_marker(y=act[1], x=act[0])
        if len(self.points) > 1:
            self.view.set_overlay_points([(p[0], p[1], "P%d" % i) for i, p in enumerate(self.points, 1)])
            parts = ["P%d (%.4g, %.4g)" % (i, p[0], p[1]) for i, p in enumerate(self.points, 1)]
            self.points_label.setText("Measurement points (%d/%d): %s um" % (
                len(self.points), self.max_points, "; ".join(parts)))
        else:
            self.view.set_overlay_points([])
            self.points_label.setText("Measurement point (1/%d): P1 %s = %.4g, %s = %.4g um" % (
                self.max_points, self.spec["axes"][0], act[0], self.spec["axes"][1], act[1]))

    def _line_drawn(self, x0, y0, x1, y1):
        if self.ref is None:
            return
        self.view.clear_drawing()
        self.add_boundary_line(x0, y0, x1, y1)

    def add_boundary_line(self, x0, y0, x1, y1):
        """Append a user-drawn reference boundary line (x0, y0) -> (x1, y1) in axis um."""
        if abs(float(x1) - float(x0)) < 1e-6 and abs(float(y1) - float(y0)) < 1e-6:
            return
        self.boundary_lines.append((float(x0), float(y0), float(x1), float(y1)))
        if not self.use_lines.isChecked():
            self.use_lines.setChecked(True)
        self._update_lines_ui()
        self._forget()

    def _undo_line(self):
        if self.boundary_lines:
            self.boundary_lines.pop()
            if not self.boundary_lines and self.use_lines.isChecked():
                self.use_lines.setChecked(False)
            self._update_lines_ui()
            self._forget()

    def _clear_lines(self):
        self.boundary_lines = []
        if self.use_lines.isChecked():
            self.use_lines.setChecked(False)
        self._update_lines_ui()
        self._forget()

    def _use_lines_toggled(self, on):
        self._update_lines_ui()
        self._forget()

    def _update_lines_ui(self):
        overlays = [(x0, y0, x1, y1, "L%d" % k) for k, (x0, y0, x1, y1) in enumerate(self.boundary_lines, 1)]
        self.view.set_overlay_lines(overlays)
        has = bool(self.boundary_lines)
        self.undo_line_btn.setEnabled(has)
        self.clear_lines_btn.setEnabled(has)
        if has:
            parts = ["L%d (%.1f,%.1f)->(%.1f,%.1f)" % (k, x0, y0, x1, y1)
                     for k, (x0, y0, x1, y1) in enumerate(self.boundary_lines, 1)]
            prefix = "Reference lines (%d): " % len(self.boundary_lines)
            if not self.use_lines.isChecked():
                prefix += "[unticked, using 2D SPEM] "
            self.lines_label.setText(prefix + "; ".join(parts))
        else:
            self.lines_label.setText("Reference lines: none (using 2D small SPEM around the measurement point)")
        if hasattr(self, "half"):
            use_l = self.use_lines.isChecked()
            self.half.setEnabled((not self.auto.isChecked()) and (not use_l))
            self.step.setEnabled(not self.auto.isChecked())

    def beam_effect_mode(self):
        for mode, box in self._mode_boxes.items():
            if box.isChecked():
                return mode
        return position_lock.BEAM_EFFECT_NORMAL

    def set_beam_effect_mode(self, mode):
        target = mode if mode in self._mode_boxes else position_lock.BEAM_EFFECT_NORMAL
        self._mode_boxes[target].setChecked(True)
        self._update_mode_controls()

    def _mode_toggled(self, checked):
        if checked:
            self._update_mode_controls()
            self._forget()

    def _update_mode_controls(self):
        mode = self.beam_effect_mode()
        is_beam = mode in (position_lock.BEAM_EFFECT_CLEAN, position_lock.BEAM_EFFECT_DAMAGE)
        is_damage = mode == position_lock.BEAM_EFFECT_DAMAGE
        if hasattr(self, "spot_radius"):
            self.spot_radius.setEnabled(is_beam)
            self.damage_drop.setEnabled(is_damage)
            self.avoid_dist.setEnabled(is_damage)
            self.max_hop.setEnabled(is_damage)

    def _current_spec(self):
        return dict(
            self.spec,
            max_drift_um=float(self.max_drift.value()),
            beam_effect=self.beam_effect_mode(),
            spot_radius_um=float(self.spot_radius.value()),
            damage_threshold=float(self.damage_drop.value()) / 100.0,
            avoid_distance_um=float(self.avoid_dist.value()),
            max_hop_radius_um=float(self.max_hop.value()),
        )

    def _auto_toggled(self, on):
        use_l = hasattr(self, "use_lines") and self.use_lines.isChecked()
        self.half.setEnabled((not on) and (not use_l))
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

    def load(self, path, point=None, extra_points=None):
        """Read the SPEM; the point(s) at `point` (+ `extra_points`, max 3), else the piezo read now, else the centre."""
        self._forget()
        try:
            self.ref = position_lock.load_reference(path, tuple(self.spec["axes"]))
        except Exception as exc:                        # noqa: BLE001 (the reason is shown)
            self.ref = None
            self.points = []
            self.source.setText("NOT usable: %s" % exc)
            self.view.clear("Choose a fine SPEM (PI X x PI Y)")
            self._update_points_ui()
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
        pts = [(float(point[0]), float(point[1]))]
        for ep in (extra_points or []):
            if len(pts) >= self.max_points:
                break
            if ep is not None and (min(a) <= ep[0] <= max(a) and min(b) <= ep[1] <= max(b)):
                pts.append((float(ep[0]), float(ep[1])))
        self.points = pts
        self.active_point = 0
        self._adding_point = False
        self._set_point(pts[0])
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
        if self.ref is None:
            return
        pt = (float(x), float(y))
        if self._adding_point and len(self.points) < self.max_points:
            self.add_measurement_point(pt[0], pt[1])
            self.answer.setText("Added measurement point P%d (%.4g, %.4g um). Press 'Find / verify check'." % (
                len(self.points), pt[0], pt[1]))
            return
        self._set_point(pt)

    def _set_point(self, point):
        self._forget()
        pt = (float(point[0]), float(point[1]))
        if not self.points:
            self.points = [pt]
            self.active_point = 0
        else:
            self.active_point = min(self.active_point, len(self.points) - 1)
            self.points[self.active_point] = pt
        self._update_points_ui()
        if len(self.points) > 1:
            self.answer.setText("Measurement points (%d): %s um. Press 'Find / verify check'." % (
                len(self.points), ", ".join("P%d (%.4g, %.4g)" % (i, p[0], p[1]) for i, p in enumerate(self.points, 1))))
        else:
            self.answer.setText("Measurement point %s = %.4g, %s = %.4g um. Press 'Find / verify check'." % (
                self.spec["axes"][0], pt[0], self.spec["axes"][1], pt[1]))
        self.answer.setObjectName("")

    # ---- the check area --------------------------------------------------------------------------------------
    def _find(self):
        if self.ref is None or not self.points:
            self.answer.setText("Choose a SPEM first.")
            return
        spec = self._current_spec()
        mode = spec["beam_effect"]
        extras = self.points[1:] or None
        from PyQt5.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if self.use_lines.isChecked():
                line_step = None if self.auto.isChecked() else float(self.step.value())
                area = position_lock.plan_boundary_lines(self.ref, self.points[0], self.boundary_lines, spec,
                                                         step_um=line_step, beam_effect=mode, extra_points=extras)
            elif self.auto.isChecked():
                area = position_lock.plan_region(self.ref, self.points[0], spec, beam_effect=mode, extra_points=extras)
            else:
                area = position_lock.plan_region(self.ref, self.points[0], spec, float(self.half.value()),
                                                 float(self.step.value()), beam_effect=mode, extra_points=extras)
        finally:
            QApplication.restoreOverrideCursor()
        if not area["ok"]:
            self.area = None
            self.answer.setText("NOT POSSIBLE: %s (contrast %.2f)." % (area["why"], area["contrast"] or 0.0))
            self.answer.setStyleSheet("color: #d32f2f; font-weight: bold;")
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
            return
        self.area = area
        settings = position_lock.drift_settings(self.ref, self.points[0], area, spec, self.every.value() * 60.0,
                                                beam_effect=mode, sample_points=self.points)
        seconds = position_lock.check_seconds(area["points"], settings, spec)
        dur = "%.0f s" % seconds if seconds < 120 else "%.1f min" % (seconds / 60.0)
        extra = ""
        if len(self.points) > 1:
            extra += " Tracking %d points (P1..P%d)." % (len(self.points), len(self.points))
        if mode == position_lock.BEAM_EFFECT_DAMAGE:
            extra += (" Fresh neighbor available on similar intensity." if area.get("neighbor_available")
                      else " WARNING: no neighboring point within +-%.0f%% intensity nearby." % (
                          100.0 * float(spec["intensity_tolerance"])))
        elif mode == position_lock.BEAM_EFFECT_CLEAN:
            extra += " Beam stays on this cleaned point."
        if area.get("method") == "lines":
            self.view.set_overlay_lines([(ln["p0"][0], ln["p0"][1], ln["p1"][0], ln["p1"][1], ln["label"])
                                         for ln in area["lines"]])
            self.answer.setText("OK: [%s] %d reference boundary lines (%d points total, step %g um, angle %.0f deg, "
                                "cond %.2f, contrast %.2f), about %s, every %g min. A drift up to %g um between two "
                                "checks is found.%s"
                                % (mode.replace("_", " "), len(area["lines"]), area["points"], area["step_um"],
                                   area.get("best_angle_deg") or 90.0, area["cond"], area["contrast"], dur,
                                   self.every.value(), spec["max_drift_um"], extra))
        else:
            n = int(round(area["points"] ** 0.5))
            self.answer.setText("OK: [%s] each check is a small SPEM of %d x %d points, +-%g um around the anchor, "
                                "step %g um (contrast %.2f), about %s, every %g min. A drift up to %g um between two "
                                "checks is found.%s"
                                % (mode.replace("_", " "), n, n, area["half_width_um"], area["step_um"],
                                   area["contrast"], dur, self.every.value(), spec["max_drift_um"], extra))
        self.answer.setStyleSheet("color: #2e7d32; font-weight: bold;")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)

    def _accept(self):
        if self.area is None:
            return
        spec = self._current_spec()
        self.result = position_lock.drift_settings(self.ref, self.points[0], self.area, spec, self.every.value() * 60.0,
                                                   beam_effect=spec["beam_effect"], sample_points=self.points)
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
    offered = position_lock.drift_offered(manager.config)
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
    holder.setSpacing(6)
    holder.addWidget(m1a)
    if offered:
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #cbd5e1;")
        holder.addWidget(sep)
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
