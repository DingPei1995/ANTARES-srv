"""
ui/panels/detector.py
=====================
The detector corrections, separated into three independent modes:

* **Angular scale calibration** (``[angle]``) -- correct analyzer angular
  scale compression (SOLEIL ANTARES MBS A-1 ``L4Ang0d8`` ``Ek / Ep`` model
  or manual ``S_slit`` / ``S_defl`` factors) directly on the angle axes,
  with no intensity resampling.
* **Keystone correction** (``[keystone]``) -- stretch a trapezoidal
  detector image back to a rectangle.
* **Bad regions** (``[badpx]``) -- patch dead or hot detector pixels or
  stripes from their surroundings.

Reached from the tool panel (Basic -> Detector corrections..., under Remove
detector grid) with one cut, map or kz map selected. De-gridding must always
be done first on the raw data; the user then chooses whichever detector
correction is needed here, before Fermi-surface correction or k conversion.

The corrections are :mod:`tools.processing.detector`, which imports no Qt.
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QDoubleSpinBox, QFormLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QPushButton, QRadioButton, QVBoxLayout, QWidget)

from arpes_viewer.loader.scan import axis_slots
from arpes_viewer.tools.processing import detector as DT
from arpes_viewer.tools.processing import process as P
from arpes_viewer.ui.common.screen import fits_screen
from arpes_viewer.ui.common.stepper import Step, Stepper, guard_window
from arpes_viewer.ui.panels.process import PreviewPair
from arpes_viewer.ui.viewers.widgets import MemoryData

__all__ = ["DetectorDialog", "CORRECTION_MODES"]

#: Supported single-purpose detector correction modes -> dataset name tag.
CORRECTION_MODES = {
    "angle_scale": "angle",
    "keystone": "keystone",
    "regions": "badpx",
}

_STEP_CHOOSE = 0
_STEP_KEYSTONE = 1
_STEP_REGIONS = 2
_STEP_ANGLE = 3
_STEP_APPLY = 4

_MANUAL_PRESET = "Manual scale factors"


@fits_screen
class DetectorDialog(QDialog):
    """Separate detector corrections (angular scale, keystone, bad regions).

    ``dataset`` is ``(name, data)``: a cut, map or kz map as measured (or
    already de-gridded). Opening the window asks which of the three
    corrections to apply and shows only that correction before Apply.
    """

    datasetsCreated = pyqtSignal(list)

    # Per-dataset controls must never be silently overwritten from a prior scan.
    _not_remembered = (
        "name_edit",
        "mode_angle_radio",
        "mode_keystone_radio",
        "mode_regions_radio",
        "angle_preset_combo",
        "s_slit_spin",
        "s_defl_spin",
    )

    def __init__(self, dataset, parent=None, colormap="Greys",
                 existing_names=None, mode: str = None):
        super().__init__(parent)
        self.name, self.data = dataset
        self._info = dict(self.data.scan.info or {})
        reason = DT.not_on_detector(self._info)
        if self.data.kind not in ("cut", "map", "kz_map"):
            reason = reason or "it is in momentum, resampled off the detector's pixels"
        if reason:
            raise ValueError(
                f"{self.name} cannot be corrected: {reason}. These corrections "
                f"belong on the detector image (after de-gridding if needed, "
                f"and before Fermi-surface correction or k conversion).")
        self.setWindowTitle(f"Detector corrections -- {self.name}")
        self.resize(1080, 720)
        self.colormap = colormap
        self._existing = existing_names or (lambda: [])
        self.result = None
        self._cache = {}
        self._frame = None
        self._name_edited = False

        slots = axis_slots(self.data.kind, "constructor")
        labels = dict(self.data.scan.labels or {})
        self.axes = [np.asarray(getattr(self.data.scan, s), dtype=float)
                     for s in slots]
        self._axis_labels = [labels.get(s, s) for s in slots]
        fx, fy = DT.detector_frames(self.data.kind)
        self.fx, self.fy = self.axes[fx], self.axes[fy]
        self.labels = (labels.get(slots[fx], slots[fx]),
                       labels.get(slots[fy], slots[fy]))
        self._energy_axis = self.axes[-1]
        self._energy_label = self._axis_labels[-1]
        self._axis0_role = str(self._info.get("axis0.role", "angle") or "angle").strip().lower()
        self._defl_active = (self.data.kind == "map" and self._axis0_role == "angle")
        self._angle_diag = DT.inspect_antares_metadata(
            self._info, self._energy_axis, energy_label=self._energy_label
        )
        self._angle_available = self._angle_diag["status"] not in (
            "spatial", "already_applied"
        )

        layout = QVBoxLayout(self)
        self.stepper = Stepper(
            [
                self._step_choose(),
                self._step_keystone(),
                self._step_regions(),
                self._step_angle_scale(),
                self._step_apply(),
            ],
            self,
            finish_text="Apply to list",
        )
        self.stepper.finished.connect(lambda: self.apply_to_list())
        layout.addWidget(self.stepper)
        guard_window(self, self.stepper, "detector", "Detector corrections")

        # Select initial mode after guard_window so it always fits this dataset.
        initial_mode = mode
        if initial_mode not in CORRECTION_MODES:
            if self._angle_diag["status"] == "calibrated":
                initial_mode = "angle_scale"
            else:
                initial_mode = "keystone"
        if initial_mode == "angle_scale" and not self._angle_available:
            initial_mode = "keystone"
        self.set_mode(initial_mode)
        self._init_angle_scale_controls()

    def _values(self):
        return (self.data.cut_frame if self.data.kind == "cut"
                else self.data.scan.value)

    @property
    def frame(self):
        """Mean detector frame, computed lazily on first pixel-tool view."""
        if self._frame is None:
            self._frame = self._mean_frame()
        return self._frame

    def _mean_frame(self):
        """The detector image: the cut itself, or a map's slices averaged
        (one slice at a time, so a map read lazily stays on disk)."""
        values = self._values()
        if self.data.kind == "cut":
            return np.asarray(values, dtype=float)
        total = None
        for i in range(values.shape[0]):
            plane = np.asarray(values[i], dtype=float)
            total = plane if total is None else total + plane
        return total / max(1, values.shape[0])

    # ==================================================================
    # Step 0: choose which correction to perform
    # ==================================================================
    def _step_choose(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setSpacing(12)

        self._mode_group = QButtonGroup(page)

        def _card(title: str, description: str, note: str = "", enabled: bool = True):
            box = QGroupBox()
            box_layout = QVBoxLayout(box)
            radio = QRadioButton(title)
            radio.setStyleSheet("font-weight: bold;")
            radio.setEnabled(enabled)
            box_layout.addWidget(radio)
            desc = QLabel(description)
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #444; margin-left: 20px;")
            box_layout.addWidget(desc)
            if note:
                note_lbl = QLabel(note)
                note_lbl.setWordWrap(True)
                color = "#8a5200" if not enabled or self._angle_diag.get("warning") else "#1f6f8b"
                note_lbl.setStyleSheet(f"color: {color}; margin-left: 20px;")
                box_layout.addWidget(note_lbl)
            self._mode_group.addButton(radio)
            column.addWidget(box)
            return radio

        self.mode_angle_radio = _card(
            "Angular scale calibration — ANTARES MBS A-1  [angle]",
            "Optimization based on the SOLEIL ANTARES MBS A-1 analyzer: "
            "corrects Ek/Ep angular scale compression directly on the angle "
            "axes (no intensity resampling). Automatically recognizes MBS "
            "analyzer data (MBS.* metadata) only.",
            note=self._angle_diag["message"],
            enabled=self._angle_available,
        )
        self.mode_keystone_radio = _card(
            "Keystone correction  [keystone]",
            "Straighten a trapezoidal lit area on the detector back into a "
            "rectangle while keeping each line's total counts.",
        )
        self.mode_regions_radio = _card(
            "Bad regions  [badpx]",
            "Patch dead or hot detector pixels, burnt-in spots, or damaged "
            "stripes from their surrounding pixels.",
        )
        column.addStretch(1)

        self.mode_angle_radio.toggled.connect(
            lambda checked: checked and self._apply_mode("angle_scale")
        )
        self.mode_keystone_radio.toggled.connect(
            lambda checked: checked and self._apply_mode("keystone")
        )
        self.mode_regions_radio.toggled.connect(
            lambda checked: checked and self._apply_mode("regions")
        )

        text = (
            "Choose which detector correction to apply to this dataset. "
            "Each correction runs independently and saves with its own tag "
            "(<b>[angle]</b>, <b>[keystone]</b>, or <b>[badpx]</b>). "
            "Always run <b>Remove detector grid</b> (de-grid) on the raw "
            "data first; run these corrections afterwards, before "
            "Fermi-surface correction or k conversion."
        )
        return Step("Choose correction", text, page)

    def mode(self) -> str:
        """Currently selected correction mode."""
        if self.mode_angle_radio.isChecked():
            return "angle_scale"
        if self.mode_regions_radio.isChecked():
            return "regions"
        return "keystone"

    def set_mode(self, mode: str) -> None:
        """Select one of ``'angle_scale'``, ``'keystone'``, ``'regions'``."""
        if mode not in CORRECTION_MODES:
            raise ValueError(f"Unknown detector correction mode: {mode!r}")
        if mode == "angle_scale" and not self._angle_available:
            raise ValueError(self._angle_diag["message"])
        radio = {
            "angle_scale": self.mode_angle_radio,
            "keystone": self.mode_keystone_radio,
            "regions": self.mode_regions_radio,
        }[mode]
        radio.setChecked(True)
        self._apply_mode(mode)

    def _apply_mode(self, mode: str) -> None:
        if not hasattr(self, "stepper"):
            return
        self.stepper.set_skipped(_STEP_KEYSTONE, mode != "keystone")
        self.stepper.set_skipped(_STEP_REGIONS, mode != "regions")
        self.stepper.set_skipped(_STEP_ANGLE, mode != "angle_scale")
        if hasattr(self, "name_edit") and not self._name_edited:
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._default_name(mode))
            self.name_edit.blockSignals(False)
        self.stepper.refresh()

    # ==================================================================
    # Step 1: keystone
    # ==================================================================
    def _step_keystone(self):
        page = QWidget()
        column = QVBoxLayout(page)
        row = QHBoxLayout()
        self.keystone_box = QCheckBox("Correct a trapezoidal image")
        self.keystone_box.setChecked(True)
        self.keystone_box.toggled.connect(self.update_keystone)
        row.addWidget(self.keystone_box)
        row.addWidget(QLabel("Stretch along"))
        self.along_combo = QComboBox()
        self.along_combo.addItems([f"{self.labels[0]} (edges change with "
                                   f"{self.labels[1]})",
                                   f"{self.labels[1]} (edges change with "
                                   f"{self.labels[0]})"])
        self.along_combo.currentIndexChanged.connect(self._reset_trapezoid)
        row.addWidget(self.along_combo)
        self.conserve_box = QCheckBox("Keep each line's total counts")
        self.conserve_box.setChecked(True)
        self.conserve_box.toggled.connect(self.update_keystone)
        row.addWidget(self.conserve_box)
        reset = QPushButton("Reset corners")
        reset.clicked.connect(self._reset_trapezoid)
        row.addWidget(reset)
        row.addStretch(1)
        column.addLayout(row)
        self.keystone_preview = PreviewPair(page)
        self.keystone_preview.set_labels(*self.labels)
        column.addWidget(self.keystone_preview, 1)
        self.keystone_label = QLabel("")
        column.addWidget(self.keystone_label)
        self.trapezoid = pg.PolyLineROI([[0, 0], [1, 0], [1, 1], [0, 1]],
                                        closed=True, pen=pg.mkPen("#ffcc00", width=2))
        self.keystone_preview.before["view"].view.addItem(self.trapezoid)
        self.trapezoid.sigRegionChangeFinished.connect(self.update_keystone)
        self._reset_trapezoid(refresh=False)
        text = ("Some lens modes light a <b>trapezoid</b> of the detector "
                "rather than a rectangle: the angular range shrinks or grows "
                "with the kinetic energy. Drag the four yellow corners onto "
                "the lit area's corners in the picture on the left. The right "
                "shows it stretched so every line spans the extent of the "
                "trapezoid's first edge.")
        return Step("Keystone", text, page, enter=self.update_keystone,
                    ready=self._keystone_problem)

    def _settings_applied(self):
        """Settings were put back (last time's, or the defaults) with the
        controls' signals blocked: lay the trapezoid out for the "Stretch
        along" now chosen, and keep angle scale tied to this dataset."""
        self._reset_trapezoid(refresh=(self._frame is not None))
        if hasattr(self, "angle_status_label"):
            self._init_angle_scale_controls()

    def _reset_trapezoid(self, *_args, refresh: bool = True):
        x0, x1 = float(self.fx.min()), float(self.fx.max())
        y0, y1 = float(self.fy.min()), float(self.fy.max())
        mx, my = 0.15 * (x1 - x0), 0.15 * (y1 - y0)
        if self.along_combo.currentIndex() == 0:
            corners = [[x0 + mx, y1 - my], [x1 - mx, y1 - my],
                       [x1 - 2 * mx, y0 + my], [x0 + 2 * mx, y0 + my]]
        else:
            corners = [[x1 - mx, y0 + my], [x1 - mx, y1 - my],
                       [x0 + mx, y1 - 2 * my], [x0 + mx, y0 + my]]
        self.set_corners(corners, refresh=refresh)

    def set_corners(self, corners, *, refresh: bool = True):
        self.trapezoid.blockSignals(True)
        self.trapezoid.setPos(0, 0)
        self.trapezoid.setPoints([list(map(float, c)) for c in corners],
                                 closed=True)
        self.trapezoid.blockSignals(False)
        if refresh:
            self.update_keystone()

    def corners(self):
        return [(p.x(), p.y()) for p in
                (self.trapezoid.mapToParent(pos) for _name, pos in
                 self.trapezoid.getLocalHandlePositions())]

    def keystone(self):
        if not self.keystone_box.isChecked():
            return None
        return DT.Keystone.from_corners(self.corners(),
                                        along=self.along_combo.currentIndex())

    def _keystone_problem(self):
        if not self.keystone_box.isChecked():
            return "Tick 'Correct a trapezoidal image' to apply a keystone correction."
        try:
            self.keystone()
        except ValueError as exc:
            return str(exc)
        return ""

    def update_keystone(self, *_):
        preview = self.keystone_preview
        frame = self.frame
        preview.show_source(frame, (self.fx, self.fy), self.colormap, False)
        problem = self._keystone_problem()
        keystone = None if problem else self.keystone()
        if keystone is None:
            preview.show_result(frame, (self.fx, self.fy), self.colormap, False)
            self.keystone_label.setText(problem or "No keystone correction.")
        else:
            out = DT.keystone_correct(frame, self.fx, self.fy, keystone,
                                      conserve=self.conserve_box.isChecked())
            preview.show_result(out, (self.fx, self.fy), self.colormap, False)
            s0, e0 = keystone.start_a, keystone.end_a
            s1, e1 = keystone.start_b, keystone.end_b
            self.keystone_label.setText(
                f"Edge at {keystone.level_a:.4g}: {s0:.4g} .. {e0:.4g}; at "
                f"{keystone.level_b:.4g}: {s1:.4g} .. {e1:.4g} -> stretched to "
                f"{s0:.4g} .. {e0:.4g} everywhere.")
        self.trapezoid.setVisible(self.keystone_box.isChecked())
        if hasattr(self, "stepper"):
            self.stepper.refresh()

    # ==================================================================
    # Step 2: bad regions
    # ==================================================================
    def _step_regions(self):
        page = QWidget()
        column = QVBoxLayout(page)
        row = QHBoxLayout()
        add = QPushButton("Add a region")
        add.setToolTip("A rectangle in the middle of the view: drag it over "
                       "the bad spot, and its corner to size it.")
        add.clicked.connect(lambda: self.add_region())
        row.addWidget(add)
        find = QPushButton("Find bad pixels")
        find.setToolTip("Pixels that differ from their 5 x 5 neighbourhood's "
                        "median by more than the threshold (on a map: in the "
                        "image averaged over the scan, where the "
                        "photoemission is smeared out and a faulty pixel is "
                        "not).")
        find.clicked.connect(self.find_regions)
        row.addWidget(find)
        self.find_threshold = QDoubleSpinBox()
        self.find_threshold.setRange(5.0, 500.0)
        self.find_threshold.setValue(30.0)
        self.find_threshold.setSuffix(" % off")
        row.addWidget(self.find_threshold)
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self.remove_selected_region)
        row.addWidget(remove)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.clear_regions)
        row.addWidget(clear)
        row.addWidget(QLabel("Fill"))
        self.method_combo = QComboBox()
        self.method_combo.addItems(DT.METHODS)
        self.method_combo.setCurrentIndex(2)
        self.method_combo.setToolTip(
            "linear along x / y: blend the pixels just outside the region on "
            "either side.\nsmooth: the smoothest "
            "surface meeting the data all round the region.")
        self.method_combo.currentIndexChanged.connect(self.update_regions)
        row.addWidget(self.method_combo)
        row.addStretch(1)
        column.addLayout(row)
        body = QHBoxLayout()
        self.region_preview = PreviewPair(page)
        self.region_preview.set_labels(*self.labels)
        body.addWidget(self.region_preview, 4)
        self.region_list = QListWidget()
        self.region_list.setMaximumWidth(230)
        body.addWidget(self.region_list, 1)
        column.addLayout(body, 1)
        self.region_rois = []
        text = ("Dead or hot spots of the detector -- a dead channel, a "
                "burnt-in spot, a damaged MCP region -- are in every image "
                "it takes. <b>Add a region</b> and drag it over one, or press "
                "<b>Find bad pixels</b> to have them found. They are filled "
                "from their surroundings: <b>smooth</b> is the best guess "
                "for a spot, <b>linear along</b> an axis for a stripe that "
                "runs across the other.")
        return Step("Bad regions", text, page, enter=self.update_regions,
                    ready=self._regions_problem)

    def _regions_problem(self):
        if not self.region_rois:
            return "Add a region or press Find bad pixels."
        return ""

    def add_region(self, region: DT.Region = None):
        if region is None:
            x0, x1 = float(self.fx.min()), float(self.fx.max())
            y0, y1 = float(self.fy.min()), float(self.fy.max())
            w, h = 0.08 * (x1 - x0), 0.08 * (y1 - y0)
            region = DT.Region((x0 + x1) / 2 - w / 2, (x0 + x1) / 2 + w / 2,
                               (y0 + y1) / 2 - h / 2, (y0 + y1) / 2 + h / 2)
        roi = pg.RectROI([region.x0, region.y0],
                         [region.x1 - region.x0, region.y1 - region.y0],
                         pen=pg.mkPen("#ff5050", width=2))
        roi.sigRegionChangeFinished.connect(self.update_regions)
        self.region_preview.before["view"].view.addItem(roi)
        self.region_rois.append(roi)
        self.update_regions()
        return roi

    def regions(self):
        out = []
        for roi in self.region_rois:
            pos, size = roi.pos(), roi.size()
            out.append(DT.Region(pos.x(), pos.x() + size.x(),
                                 pos.y(), pos.y() + size.y()))
        return out

    def find_regions(self):
        found = DT.find_bad_regions(self.frame, self.fx, self.fy,
                                    threshold=self.find_threshold.value() / 100.0)
        for region in found:
            self.add_region(region)
        self.stepper.missing.setText(f"Found {len(found)} bad region(s)." if found
                                     else "No pixel stands out at this threshold.")
        return found

    def remove_selected_region(self):
        row = self.region_list.currentRow()
        if 0 <= row < len(self.region_rois):
            roi = self.region_rois.pop(row)
            self.region_preview.before["view"].view.removeItem(roi)
            self.update_regions()

    def clear_regions(self):
        for roi in self.region_rois:
            self.region_preview.before["view"].view.removeItem(roi)
        self.region_rois = []
        self.update_regions()

    def update_regions(self, *_):
        preview = self.region_preview
        frame = self.frame
        preview.show_source(frame, (self.fx, self.fy), self.colormap, False)
        regions = self.regions()
        self.region_list.clear()
        for r in regions:
            self.region_list.addItem(f"{r.x0:.4g}..{r.x1:.4g}, {r.y0:.4g}..{r.y1:.4g}")
        try:
            out = DT.patch_regions(frame, self.fx, self.fy, regions,
                                   self.method_combo.currentText(), self._cache)
        except ValueError as exc:
            out = frame
            self.stepper.missing.setText(str(exc)) if hasattr(self, "stepper") else None
        preview.show_result(out, (self.fx, self.fy), self.colormap, False)
        if hasattr(self, "stepper"):
            self.stepper.refresh()

    # ==================================================================
    # Step 3: angular scale calibration
    # ==================================================================
    def _step_angle_scale(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setSpacing(10)

        self.angle_status_label = QLabel("")
        self.angle_status_label.setWordWrap(True)
        self.angle_status_label.setStyleSheet(
            "background: #f4f7fa; border: 1px solid #c9dbe6; "
            "border-radius: 4px; padding: 8px; font-weight: bold;"
        )
        column.addWidget(self.angle_status_label)

        self.angle_warning_label = QLabel("")
        self.angle_warning_label.setWordWrap(True)
        self.angle_warning_label.setStyleSheet(
            "background: #fff6e0; border: 1px solid #e0a800; color: #7a4f00; "
            "border-radius: 4px; padding: 8px;"
        )
        self.angle_warning_label.setVisible(False)
        column.addWidget(self.angle_warning_label)

        form = QFormLayout()
        preset_row = QHBoxLayout()
        self.angle_preset_combo = QComboBox()
        for cfg in DT.CALIBRATED_MODES.values():
            self.angle_preset_combo.addItem(cfg["preset"])
        self.angle_preset_combo.addItem(_MANUAL_PRESET)
        self.angle_preset_combo.currentTextChanged.connect(self._on_preset_changed)
        preset_row.addWidget(self.angle_preset_combo, 1)

        self.angle_autofill_btn = QPushButton("Auto-fill from MBS metadata")
        self.angle_autofill_btn.clicked.connect(self.autofill_angle_scale)
        preset_row.addWidget(self.angle_autofill_btn)
        form.addRow("Calibration preset", preset_row)

        self.s_slit_spin = QDoubleSpinBox()
        self.s_slit_spin.setRange(0.20, 2.00)
        self.s_slit_spin.setDecimals(4)
        self.s_slit_spin.setSingleStep(0.005)
        self.s_slit_spin.setValue(1.0)
        self.s_slit_spin.setToolTip(
            "Slit-axis compression factor S_slit = phi_meas / phi_true "
            "(restored by dividing the slit angle axis by S_slit)."
        )
        self.s_slit_spin.valueChanged.connect(self._on_scale_edited)
        form.addRow("S_slit (slit axis)", self.s_slit_spin)

        self.s_defl_spin = QDoubleSpinBox()
        self.s_defl_spin.setRange(0.20, 2.00)
        self.s_defl_spin.setDecimals(4)
        self.s_defl_spin.setSingleStep(0.005)
        self.s_defl_spin.setValue(1.0)
        self.s_defl_spin.setToolTip(
            "Deflector-axis compression factor S_defl = theta_meas / theta_true "
            "(applied only to angle-scanned maps)."
        )
        self.s_defl_spin.valueChanged.connect(self._on_scale_edited)
        form.addRow("S_defl (deflector axis)", self.s_defl_spin)
        column.addLayout(form)

        preview_box = QGroupBox("Angular span preview (before → after)")
        preview_layout = QVBoxLayout(preview_box)
        self.angle_preview_label = QLabel("")
        self.angle_preview_label.setWordWrap(True)
        self.angle_preview_label.setStyleSheet("font-family: monospace;")
        preview_layout.addWidget(self.angle_preview_label)
        column.addWidget(preview_box)

        modes_note = QLabel(
            "<b>Note:</b> This angular scale calibration is an optimization "
            "specifically based on the <b>SOLEIL ANTARES MBS A-1</b> analyzer "
            "and automatically recognizes <code>MBS.*</code> data only. "
            "Calibrated mode: <b>L4Ang0d8</b> (v1, anchored for R = Ek/Ep ∈ [0.40, 1.50]). "
            "Other MBS angle modes ("
            + ", ".join(DT.KNOWN_UNBENCHMARKED_ANGLE_MODES)
            + ") are not yet benchmarked — switch to <i>Manual scale factors</i> "
            "to test. Spatial modes (e.g. L4MSpat5) are automatically blocked."
        )
        modes_note.setWordWrap(True)
        modes_note.setStyleSheet("color: #555;")
        column.addWidget(modes_note)
        column.addStretch(1)

        text = (
            "<b>SOLEIL ANTARES MBS A-1 optimization</b> (recognizes "
            "<code>MBS.*</code> data only): in wide-angle <b>L4Ang0d8</b> mode, "
            "acceleration (R = E<sub>k</sub>/E<sub>p</sub> &lt; 1) compresses "
            "the recorded slit and deflector angle axes "
            "(φ<sub>true</sub> = φ<sub>meas</sub> / S<sub>slit</sub>, "
            "θ<sub>true</sub> = θ<sub>meas</sub> / S<sub>defl</sub>). "
            "Rescaling updates the angle coordinates directly without "
            "resampling pixel intensities."
        )
        return Step("Angle scale (ANTARES MBS)", text, page,
                    enter=self.update_angle_preview,
                    ready=self._angle_problem)

    def _init_angle_scale_controls(self):
        diag = self._angle_diag
        self._auto_scale = diag["scale"]
        self._using_preset = False
        self.angle_status_label.setText(diag["message"])
        self.angle_autofill_btn.setEnabled(self._auto_scale is not None)
        self.s_defl_spin.setEnabled(self._defl_active and self._angle_available)
        self.s_slit_spin.setEnabled(self._angle_available)
        self.angle_preset_combo.setEnabled(self._angle_available)

        if diag["warning"]:
            self.angle_warning_label.setText(diag["warning"])
            self.angle_warning_label.setVisible(True)
        else:
            self.angle_warning_label.setVisible(False)

        if self._auto_scale is not None:
            self.autofill_angle_scale()
        else:
            self.angle_preset_combo.blockSignals(True)
            idx = self.angle_preset_combo.findText(_MANUAL_PRESET)
            if idx >= 0:
                self.angle_preset_combo.setCurrentIndex(idx)
            self.angle_preset_combo.blockSignals(False)
            self.s_slit_spin.blockSignals(True)
            self.s_defl_spin.blockSignals(True)
            self.s_slit_spin.setValue(1.0)
            self.s_defl_spin.setValue(1.0)
            self.s_slit_spin.blockSignals(False)
            self.s_defl_spin.blockSignals(False)
            self.update_angle_preview()

    def autofill_angle_scale(self):
        """Fill S_slit and S_defl from the auto-detected ANTARES MBS preset."""
        if self._auto_scale is None:
            return
        sc = self._auto_scale
        self._using_preset = True
        self.angle_preset_combo.blockSignals(True)
        idx = self.angle_preset_combo.findText(sc.preset)
        if idx >= 0:
            self.angle_preset_combo.setCurrentIndex(idx)
        self.angle_preset_combo.blockSignals(False)
        self.s_slit_spin.blockSignals(True)
        self.s_defl_spin.blockSignals(True)
        self.s_slit_spin.setValue(sc.s_slit)
        self.s_defl_spin.setValue(sc.s_defl if self._defl_active else 1.0)
        self.s_slit_spin.blockSignals(False)
        self.s_defl_spin.blockSignals(False)
        if sc.warning:
            self.angle_warning_label.setText(sc.warning)
            self.angle_warning_label.setVisible(True)
        else:
            self.angle_warning_label.setVisible(False)
        self.update_angle_preview()

    def _on_preset_changed(self, text: str):
        if text == _MANUAL_PRESET:
            self._using_preset = False
            self.angle_warning_label.setVisible(False)
            self.update_angle_preview()
            return
        if self._auto_scale is not None and text == self._auto_scale.preset:
            self.autofill_angle_scale()
            return
        # User picked a calibrated preset on a dataset without matching MBS metadata:
        # keep current factors editable and warn if metadata is missing.
        self._using_preset = False
        self.update_angle_preview()

    def _on_scale_edited(self, *_):
        if self._auto_scale is not None:
            sc = self._auto_scale
            matches_slit = abs(self.s_slit_spin.value() - sc.s_slit) < 1e-4
            matches_defl = (not self._defl_active) or (
                abs(self.s_defl_spin.value() - sc.s_defl) < 1e-4
            )
            if not (matches_slit and matches_defl):
                self._using_preset = False
                self.angle_preset_combo.blockSignals(True)
                idx = self.angle_preset_combo.findText(_MANUAL_PRESET)
                if idx >= 0:
                    self.angle_preset_combo.setCurrentIndex(idx)
                self.angle_preset_combo.blockSignals(False)
                self.angle_warning_label.setVisible(False)
        self.update_angle_preview()

    def angle_scale(self) -> DT.AngleScale:
        """Build the current ``AngleScale`` from the UI controls."""
        s_slit = float(self.s_slit_spin.value())
        s_defl = float(self.s_defl_spin.value()) if self._defl_active else 1.0
        if self._using_preset and self._auto_scale is not None:
            return self._auto_scale
        return DT.AngleScale(
            s_slit=s_slit,
            s_defl=s_defl,
            preset=_MANUAL_PRESET,
            version="manual",
            lens_mode=self._angle_diag.get("lens_mode", ""),
            pass_energy_eV=self._angle_diag.get("pass_energy_eV"),
            ek_ref_eV=self._angle_diag.get("ek_ref_eV"),
        )

    def _angle_problem(self):
        if not self._angle_available:
            return self._angle_diag["message"]
        s_slit = float(self.s_slit_spin.value())
        s_defl = float(self.s_defl_spin.value()) if self._defl_active else 1.0
        if abs(s_slit - 1.0) < 1e-6 and abs(s_defl - 1.0) < 1e-6:
            return "Scale factors are both 1.0000 — nothing to rescale."
        return ""

    def update_angle_preview(self, *_):
        slit_idx = 0 if self.data.kind == "cut" else 1
        slit_raw = self.axes[slit_idx]
        s_slit = float(self.s_slit_spin.value())
        slit_lo, slit_hi = float(np.nanmin(slit_raw)), float(np.nanmax(slit_raw))
        lines = [
            f"Slit ({self._axis_labels[slit_idx]}): "
            f"[{slit_lo:+.2f}°, {slit_hi:+.2f}°]  →  "
            f"[{slit_lo / s_slit:+.2f}°, {slit_hi / s_slit:+.2f}°]   "
            f"(÷ {s_slit:.4f})"
        ]
        if self.data.kind == "map":
            ax0 = self.axes[0]
            a0_lo, a0_hi = float(np.nanmin(ax0)), float(np.nanmax(ax0))
            if self._defl_active:
                s_defl = float(self.s_defl_spin.value())
                lines.append(
                    f"DeflX ({self._axis_labels[0]}): "
                    f"[{a0_lo:+.2f}°, {a0_hi:+.2f}°]  →  "
                    f"[{a0_lo / s_defl:+.2f}°, {a0_hi / s_defl:+.2f}°]   "
                    f"(÷ {s_defl:.4f})"
                )
            else:
                lines.append(
                    f"Axis 0 ({self._axis_labels[0]}): unchanged "
                    f"(axis0.role = {self._axis0_role!r})"
                )
        elif self.data.kind == "kz_map":
            lines.append("Photon energy axis: unchanged (kz_map)")
        self.angle_preview_label.setText("\n".join(lines))
        if hasattr(self, "stepper"):
            self.stepper.refresh()

    # ==================================================================
    # Step 4: apply
    # ==================================================================
    def _step_apply(self):
        page = QWidget()
        form = QFormLayout(page)
        self.name_edit = QLineEdit(self._default_name())
        self.name_edit.textEdited.connect(self._mark_name_edited)
        form.addRow("Name", self.name_edit)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        text = ("<b>Apply to list</b> adds the corrected dataset to the "
                "workspace. De-gridding must be done before these "
                "corrections; do Fermi-level alignment, Fermi-surface "
                "correction and k conversion on the result afterwards.")
        return Step("Apply", text, page, enter=self._summary,
                    ready=self._apply_problem)

    def _mark_name_edited(self, *_):
        self._name_edited = True

    def _default_name(self, mode: str = None):
        tag = CORRECTION_MODES[mode or self.mode()]
        taken = set(self._existing())
        name, n = f"{self.name} [{tag}]", 2
        while name in taken:
            name, n = f"{self.name} [{tag}] ({n})", n + 1
        return name

    def _apply_problem(self):
        mode = self.mode()
        if mode == "angle_scale":
            return self._angle_problem()
        if mode == "keystone":
            return self._keystone_problem()
        return self._regions_problem()

    def _summary(self):
        mode = self.mode()
        if not self._name_edited:
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._default_name(mode))
            self.name_edit.blockSignals(False)
        if mode == "angle_scale":
            sc = self.angle_scale()
            defl_txt = f", S_defl={sc.s_defl:.4f}" if self._defl_active else ""
            extra = f" ({sc.preset})" if sc.preset else ""
            self.summary.setText(
                f"Angular scale calibrated: S_slit={sc.s_slit:.4f}{defl_txt}"
                f"{extra}. Pixel intensities are unchanged (zero-copy)."
            )
        elif mode == "keystone":
            self.summary.setText("Keystone corrected (trapezoid stretched to rectangle).")
        else:
            self.summary.setText(
                f"{len(self.region_rois)} bad region(s) patched "
                f"({self.method_combo.currentText()})."
            )

    def build(self, progress=None):
        mode = self.mode()
        info = dict(self._info)
        axes = tuple(self.axes)
        parameters = {}

        if mode == "angle_scale":
            sc = self.angle_scale()
            axes = DT.rescale_angle_axes(
                self.axes, self.data.kind, sc,
                axis0_role=self._axis0_role, info=info
            )
            values = np.asarray(self._values())
            info.update(
                DT.angle_scale_provenance(
                    sc, self.axes, self.data.kind, axis0_role=self._axis0_role
                )
            )
            info = P.record_step(info, P.Step(
                "detector",
                {
                    "mode": "angle_scale",
                    "s_slit": sc.s_slit,
                    "s_defl": sc.s_defl if self._defl_active else 1.0,
                    "version": sc.version or "manual",
                },
                source=self.name,
            ))
            return MemoryData(
                self.data.kind, axes, values,
                dict(self.data.scan.labels or {}),
                source_label=self.name_edit.text().strip() or self._default_name(mode),
                parameters=None, prefix="detcorr",
                source_path=getattr(self.data, "path", ""),
                source_info=info,
                source_motors=dict(getattr(self.data.scan, "fourd_info", {}) or {}),
            )

        if mode == "keystone":
            keystone = self.keystone()
            values = DT.apply_to(
                self._values(), self.axes, self.data.kind,
                keystone=keystone, regions=(),
                conserve=self.conserve_box.isChecked(),
                progress=progress,
            )
            if keystone is not None:
                parameters.update({f"keystone_{k}": v
                                   for k, v in keystone.as_dict().items()})
                parameters["keystone_conserve"] = bool(self.conserve_box.isChecked())
            info = P.record_step(info, P.Step(
                "detector", {"mode": "keystone", "keystone": keystone is not None},
                source=self.name,
            ))
        else:
            regions = self.regions()
            method = self.method_combo.currentText()
            values = DT.apply_to(
                self._values(), self.axes, self.data.kind,
                keystone=None, regions=regions, method=method,
                progress=progress,
            )
            parameters = {
                "regions": np.asarray([r.as_tuple() for r in regions],
                                      dtype=float).reshape(-1, 4),
                "fill": method,
            }
            info = P.record_step(info, P.Step(
                "detector", {"mode": "regions", "regions": len(regions), "fill": method},
                source=self.name,
            ))

        return MemoryData(
            self.data.kind, axes, np.nan_to_num(values),
            dict(self.data.scan.labels or {}),
            source_label=self.name_edit.text().strip() or self._default_name(mode),
            parameters=parameters, prefix="detcorr",
            source_path=getattr(self.data, "path", ""),
            source_info=info,
            source_motors=dict(getattr(self.data.scan, "fourd_info", {}) or {}),
        )

    def apply_to_list(self, background: bool = True):
        # Angular scale calibration is instant (zero-copy on axes), so skip
        # the blocking progress modal.
        if self.data.kind != "cut" and background and self.mode() != "angle_scale":
            from arpes_viewer.ui.common import jobs
            try:
                self.result = jobs.run_blocking(self, "Correcting the map",
                                                lambda report: self.build(report))
            except jobs.JobCancelled:
                return None
        else:
            self.result = self.build()
        self.datasetsCreated.emit([self.result])
        self.stepper.missing.setText(f"Added {self.result.source_label} to the list.")
        return self.result
