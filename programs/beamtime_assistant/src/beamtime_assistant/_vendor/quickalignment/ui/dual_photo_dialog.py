"""Samples & unknown heights from two in-chamber photos (dual-view triangulation).

Designed for UHV chamber photography where the sample height H is unknown (e.g. after cleaving) and the wobble stick
occludes the plate's top tab:

1. Step 1 — Photo 1 (near-front / near-top view):
   Register the plate (4 riser corners, or auto riser finder; optionally add >= 2 non-tab 3D corner pairs if Photo 1
   is also noticeably tilted) and draw a box on each sample / substrate.
2. Step 2 — Photo 2 (twisted oblique chamber view, arbitrary zoom):
   Register Photo 2 in 3D using the 4 riser corners plus >= 2 non-tab plate corners >= 1.5 mm below the riser top
   (back plate corners, riser base inner corners, neck-plate junctions, chamfer). The 7-DOF zoom-invariant physical
   camera fits arbitrary viewport zoom without EXIF.
   For each sample from Step 1, a graduated epipolar height ruler (0, 0.5, 1.0, 1.5, 2.0, 3.0 mm) is drawn directly
   onto Photo 2. Clicking the sample's cleaved top surface along/near the ruler triangulates the exact height H and
   updates the parallax-corrected (x, y, L, W) and 3D prism overlay on both photos.
3. Step 3 — Devices (optional close-up microscope photo):
   Match devices onto any substrate using Photo 1 rectified at the measured height w = top + H.
"""

from __future__ import annotations

import math

import numpy as np

from ._qt import QtCore, QtGui, QtWidgets
from .device_match import DeviceMatchPanel, container
from .photo_cache import PLATE, photo_cache
from .photo_widgets import PhotoRegistration, STEP_COLORS, color_tabs, step_style
from .plate_editor import COLOR_SAMPLE, cosmetic_pen
from .wafer_presets import WaferPresetCombo
from ..alignment.photo import (
    PX_PER_MM, Detection, apply_homography, epipolar_height_line, overlap, plate_view_bounds,
    solve_sample_from_two_views,
)
from ..core.geometry import Device, PlateGeometry, Rect, Sample

Qt = QtCore.Qt

COLOR_FOUND = QtGui.QColor("#18c418")
COLOR_RULER = QtGui.QColor("#ff00aa")
COLOR_RULER_DIM = QtGui.QColor(255, 0, 170, 110)
COLOR_TOP_MARK = QtGui.QColor("#ffd000")
RESULT_COLUMNS = ["Name", "x (mm)", "y (mm)", "L (mm)", "W (mm)", "H (mm)", "H source", "Devices"]
NAME, H_COL, HSRC_COL, DEV_COL = 0, 5, 6, 7
SAME_BOX = 0.5
DRAW_STEP = 0.05
RULER_HEIGHTS = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0)
RULER_LABELS = (0.0, 1.0, 2.0, 3.0, 4.0)


class DualPhotoImportDialog(QtWidgets.QDialog):
    """Two-view UHV chamber photo dialog: Photo 1 (near-front) + Photo 2 (twisted oblique) -> (x, y, L, W, H)."""

    def __init__(self, plate: PlateGeometry, default_height: float, existing: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Samples from two chamber photos — measure unknown height H")
        self.resize(1440, 940)
        self.plate = plate
        self.existing = list(existing or [])
        self.source1: str | None = None
        self.source2: str | None = None
        self.manual: list[Detection] = []
        self.detections: list[Detection] = []
        # Per-detection 2-view measurement keyed by id(Detection): {"px2": (x, y), "height": float, "rms_px": float}
        self._measured: dict[int, dict] = {}
        self._plate_overlay1: list[QtWidgets.QGraphicsItem] = []
        self._ruler_overlay2: list[QtWidgets.QGraphicsItem] = []
        self._filling = False
        self._auto_corners1 = False

        # -- Step 1: Photo 1 (near-front / near-top view) ------------------------------
        self.reg1 = PhotoRegistration(plate, plate.riser_bounds(), "the sample area", plate_view_bounds(plate),
                                      PX_PER_MM)
        self.reg1.photo_title.setText("<b>Photo 1</b> (near-front / near-top view in chamber)")
        self.reg1.set_3d(False)
        self.reg1.changed.connect(self._on_reg1_changed)
        self.reg1.plateClicked.connect(self._on_plate1_click)
        self.reg1.plateDragged.connect(self._on_plate1_drag)
        self.reg1.cursor_text = self._cursor_text

        open1_btn = QtWidgets.QPushButton("Open Photo 1…")
        open1_btn.clicked.connect(self.open_photo1)
        self.recent1 = QtWidgets.QComboBox()
        self.recent1.activated.connect(self._on_recent1)
        undo1_btn = QtWidgets.QPushButton("Undo point")
        undo1_btn.clicked.connect(lambda: self.reg1.undo_corner())
        clear1_btn = QtWidgets.QPushButton("Clear points")
        clear1_btn.clicked.connect(lambda: self.reg1.clear_corners())
        self.find1_btn = QtWidgets.QPushButton("Find corners from a box…")
        self.find1_btn.clicked.connect(lambda: self.find_riser1())
        self.tilt1_check = QtWidgets.QCheckBox("Photo 1 is also tilted (enable 3D pairs)")
        self.tilt1_check.setToolTip(
            "Tick if Photo 1 is tilted by more than ~10°: after the 4 riser corners, pair >= 2 non-tab plate corners\n"
            "(back plate, riser base, neck junction) so Step 2 performs full 3D two-view triangulation.")
        self.tilt1_check.toggled.connect(self._on_tilt1_toggled)
        self.file1_label = QtWidgets.QLabel("no Photo 1")
        self.file1_label.setStyleSheet("color: #555;")
        self.draw_btn = QtWidgets.QPushButton("Draw box on plate model (right side)")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setChecked(True)
        self.draw_btn.toggled.connect(self._on_tool_toggled)

        # -- Step 2: Photo 2 (twisted oblique view) + epipolar height ruler ------------
        self.reg2 = PhotoRegistration(plate, plate.riser_bounds(), "the sample area", plate_view_bounds(plate),
                                      PX_PER_MM)
        self.reg2.photo_title.setText("<b>Photo 2</b> (twisted oblique view, any zoom — epipolar height ruler)")
        self.reg2.set_3d(True)
        self.reg2.changed.connect(self._on_reg2_changed)
        # Intercept Photo 2 clicks when measuring sample height
        self.reg2.photo_view.clicked.disconnect(self.reg2._on_photo_click)
        self.reg2.photo_view.clicked.connect(self._on_photo2_click)

        open2_btn = QtWidgets.QPushButton("Open Photo 2…")
        open2_btn.clicked.connect(self.open_photo2)
        self.recent2 = QtWidgets.QComboBox()
        self.recent2.activated.connect(self._on_recent2)
        undo2_btn = QtWidgets.QPushButton("Undo point")
        undo2_btn.clicked.connect(lambda: self.reg2.undo_corner())
        clear2_btn = QtWidgets.QPushButton("Clear points")
        clear2_btn.clicked.connect(lambda: self.reg2.clear_corners())
        clear_pairs2_btn = QtWidgets.QPushButton("Clear 3D pairs")
        clear_pairs2_btn.clicked.connect(lambda: self.reg2.set_pairs([]))
        self.file2_label = QtWidgets.QLabel("no Photo 2")
        self.file2_label.setStyleSheet("color: #555;")

        self.measure_btn = QtWidgets.QPushButton("Measure H: click sample top on Photo 2")
        self.measure_btn.setCheckable(True)
        self.measure_btn.setChecked(False)
        self.measure_btn.setEnabled(False)
        self.measure_btn.setToolTip(
            "When checked, clicking on Photo 2 measures the selected sample's height H along its epipolar ruler\n"
            "(uncheck to add more 3D registration pairs on Photo 2).")
        self.measure_btn.toggled.connect(lambda _: self._update_instruction())
        self.sample_combo = QtWidgets.QComboBox()
        self.sample_combo.setMinimumContentsLength(10)
        self.sample_combo.currentIndexChanged.connect(self._on_sample_combo_changed)
        clear_h_btn = QtWidgets.QPushButton("Clear measured H")
        clear_h_btn.setToolTip("Clear the 2-view measured height of the selected sample and use manual H")
        clear_h_btn.clicked.connect(self.clear_selected_height)
        self.measure_status = QtWidgets.QLabel()
        self.measure_status.setWordWrap(True)
        self.measure_status.setStyleSheet("color: #555;")

        # -- Shared sample table & controls --------------------------------------------
        self.height_box = QtWidgets.QDoubleSpinBox()
        self.height_box.setRange(0.0, 20.0)
        self.height_box.setDecimals(3)
        self.height_box.setSingleStep(0.1)
        self.height_box.setSuffix(" mm")
        self.height_box.setValue(default_height)
        self.wafer_combo = WaferPresetCombo(self.height_box)
        height_all_btn = QtWidgets.QPushButton("Set manual H of all")
        height_all_btn.clicked.connect(self.set_height_of_all)

        self.table = QtWidgets.QTableWidget(0, len(RESULT_COLUMNS))
        self.table.setHorizontalHeaderLabels(RESULT_COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(125)
        self.table.itemChanged.connect(self._on_table_changed)
        self.table.itemSelectionChanged.connect(self._on_selection)

        merge_btn = QtWidgets.QPushButton("Merge selected")
        merge_btn.clicked.connect(self.merge_selected)
        delete_btn = QtWidgets.QPushButton("Delete selected")
        delete_btn.clicked.connect(self.delete_selected)
        remove_all_btn = QtWidgets.QPushButton("Remove all boxes")
        remove_all_btn.clicked.connect(self.undo_edits)
        QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Delete), self.table, self.delete_selected)

        # -- Step 3: Devices panel -----------------------------------------------------
        self.devices_panel = DeviceMatchPanel()
        self.devices_panel.changed.connect(self._on_devices_changed)

        # -- Top instruction & bottom buttons ------------------------------------------
        self.instruction = QtWidgets.QLabel()
        self.instruction.setWordWrap(True)
        self.replace = QtWidgets.QCheckBox("Remove the samples already on the plate")
        self.replace.setVisible(bool(self.existing))
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.add_btn = QtWidgets.QPushButton("Add to plate")
        self.add_btn.setStyleSheet("font-weight: bold;")
        self.add_btn.setEnabled(False)
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.accept)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)

        # -- Layout assembly -----------------------------------------------------------
        top1 = QtWidgets.QHBoxLayout()
        for w in (open1_btn, self.recent1, undo1_btn, clear1_btn, self.find1_btn, self.tilt1_check):
            top1.addWidget(w)
        top1.addWidget(self.file1_label, 1)
        bar1 = QtWidgets.QHBoxLayout()
        bar1.addWidget(self.draw_btn)
        bar1.addStretch(1)
        tab1 = QtWidgets.QWidget()
        t1 = QtWidgets.QVBoxLayout(tab1)
        t1.addLayout(top1)
        t1.addLayout(bar1)
        t1.addWidget(self.reg1, 1)

        top2 = QtWidgets.QHBoxLayout()
        for w in (open2_btn, self.recent2, undo2_btn, clear2_btn, clear_pairs2_btn):
            top2.addWidget(w)
        top2.addWidget(self.file2_label, 1)
        bar2 = QtWidgets.QHBoxLayout()
        bar2.addWidget(QtWidgets.QLabel("Sample:"))
        bar2.addWidget(self.sample_combo)
        bar2.addWidget(self.measure_btn)
        bar2.addWidget(clear_h_btn)
        bar2.addWidget(self.measure_status, 1)
        legend_3d = QtWidgets.QLabel(
            "<b>3D lines:</b> <span style='color:#0070c0;'>blue solid</span> = back-plate top (1.1 mm; pair points 5+ here), "
            "<span style='color:#0099dd;'>blue dashed</span> = bottom (0 mm) &nbsp;|&nbsp; "
            "<span style='color:#0a7a0a;'>green solid</span> = sample top at H, "
            "<span style='color:#666666;'>dashed</span> = riser base (H=0) &nbsp;|&nbsp; "
            "<span style='color:#c00080;'>pink</span> = epipolar height ruler"
        )
        legend_3d.setStyleSheet("font-size: 11px; color: #333;")
        legend_3d.setWordWrap(True)
        tab2 = QtWidgets.QWidget()
        t2 = QtWidgets.QVBoxLayout(tab2)
        t2.addLayout(top2)
        t2.addLayout(bar2)
        t2.addWidget(legend_3d)
        t2.addWidget(self.reg2, 1)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(tab1, "Step 1  Photo 1 (near-front) → samples")
        self.tabs.addTab(tab2, "Step 2  Photo 2 (oblique) → measure H")
        self.tabs.addTab(self.devices_panel, "Step 3  Devices (microscope photo)")
        color_tabs(self.tabs)
        self.tabs.currentChanged.connect(lambda _: self._on_tab_changed())

        height_row = QtWidgets.QHBoxLayout()
        height_row.addWidget(QtWidgets.QLabel("<b>Samples</b>   default H"))
        height_row.addWidget(self.height_box)
        height_row.addWidget(self.wafer_combo)
        height_row.addWidget(height_all_btn)
        height_row.addStretch(1)
        for b in (merge_btn, delete_btn, remove_all_btn):
            height_row.addWidget(b)

        lower = QtWidgets.QVBoxLayout()
        lower.setContentsMargins(0, 0, 0, 0)
        lower.addLayout(height_row)
        lower.addWidget(self.table, 1)
        lower.addWidget(self.status)
        lower_w = QtWidgets.QWidget()
        lower_w.setLayout(lower)

        split = QtWidgets.QSplitter(Qt.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(lower_w)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(self.replace)
        bottom.addStretch(1)
        bottom.addWidget(self.add_btn)
        bottom.addWidget(cancel_btn)

        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(self.instruction)
        box.addWidget(split, 1)
        box.addLayout(bottom)

        self._fill_recent()
        self._on_tool_toggled(True)
        self._rebuild([], [])

    # -- Photo loading & cache -----------------------------------------------------
    def _fill_recent(self) -> None:
        photos = photo_cache().of_kind(PLATE, self.plate.key)
        for combo in (self.recent1, self.recent2):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("recent photos…" if photos else "no recent photo")
            for c in photos:
                combo.addItem(c.label, c)
            combo.setEnabled(bool(photos))
            combo.blockSignals(False)

    def open_photo1(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open Photo 1 (near-front view)", "", "Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff)")
        if path and self.load_photo1(path) and not self.reg1.use_3d:
            self.find_riser1()

    def load_photo1(self, path: str, remember: bool = True) -> bool:
        if not self.reg1.load_photo(path):
            return False
        self.source1 = path
        self.file1_label.setText(path)
        if remember:
            photo_cache().add(PLATE, path)
            self._fill_recent()
        return True

    def open_photo2(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open Photo 2 (twisted oblique view)", "", "Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff)")
        if path:
            self.load_photo2(path)

    def load_photo2(self, path: str, remember: bool = True) -> bool:
        if not self.reg2.load_photo(path):
            return False
        self.source2 = path
        self.file2_label.setText(path)
        if remember:
            photo_cache().add(PLATE, path)
            self._fill_recent()
        return True

    def _on_recent1(self, index: int) -> None:
        c = self.recent1.itemData(index)
        if c is not None and self.reg1.load_photo(str(c.path)):
            self.source1 = c.source
            self.file1_label.setText(f"{c.source} (kept copy)")
            if c.corners and c.plate == self.plate.key:
                self.tilt1_check.setChecked(bool(c.use_3d))
                self.reg1.set_corners(c.corners)
                if c.use_3d and c.pairs:
                    self.reg1.set_pairs([(xyz, px) for _, xyz, px in c.pairs])
        self.recent1.setCurrentIndex(0)

    def _on_recent2(self, index: int) -> None:
        c = self.recent2.itemData(index)
        if c is not None and self.reg2.load_photo(str(c.path)):
            self.source2 = c.source
            self.file2_label.setText(f"{c.source} (kept copy)")
            if c.corners and c.plate == self.plate.key and c.use_3d:
                self.reg2.set_corners(c.corners)
                if c.pairs:
                    self.reg2.set_pairs([(xyz, px) for _, xyz, px in c.pairs])
        self.recent2.setCurrentIndex(0)

    def set_photo1(self, rgb: np.ndarray) -> None:
        self.reg1.set_photo(rgb)

    def set_corners1(self, points) -> None:
        self.reg1.set_corners(points)

    def set_pairs1(self, pairs) -> None:
        if not self.reg1.use_3d:
            self.tilt1_check.setChecked(True)
        self.reg1.set_pairs(pairs)

    def set_photo2(self, rgb: np.ndarray) -> None:
        self.reg2.set_photo(rgb)

    def set_corners2(self, points) -> None:
        self.reg2.set_corners(points)

    def set_pairs2(self, pairs) -> None:
        self.reg2.set_pairs(pairs)

    def run_finder(self, finder) -> bool:
        return bool(finder.exec() if hasattr(finder, "exec") else finder.exec_())

    def find_riser1(self) -> bool:
        from .riser_finder import RiserFinderDialog
        if self.reg1.photo is None or self.reg1.use_3d:
            return False
        finder = RiserFinderDialog(self.reg1.photo, self)
        if not self.run_finder(finder) or finder.corners is None:
            return False
        if finder.pair is None:
            self.reg1.set_corners([tuple(map(float, c)) for c in finder.corners])
            self._auto_corners1 = self.reg1.h is not None
        return self._auto_corners1

    def remember(self) -> None:
        """Remember Photo 2 (oblique) first, then Photo 1 (near-front) newest so top-view riser photo comes from Photo 1."""
        if self.source2 and self.reg2.photo is not None:
            photo_cache().remember_registration(
                self.source2, self.plate.key, self.reg2.all_positions(), True, self.reg2.h,
                None, self.reg2.pair_list(), camera=self.reg2.camera)
        if self.source1 and self.reg1.photo is not None:
            photo_cache().remember_registration(
                self.source1, self.plate.key, self.reg1.all_positions(), self.reg1.use_3d, self.reg1.h,
                self.reg1.two_corners, self.reg1.pair_list(), camera=self.reg1.camera)

    def done(self, result: int) -> None:
        self.remember()
        super().done(result)

    # -- Registration callbacks ----------------------------------------------------
    def _on_tilt1_toggled(self, on: bool) -> None:
        self.find1_btn.setVisible(not on)
        self.reg1.set_3d(on)

    def _on_reg1_changed(self) -> None:
        self.devices_panel.set_source(self.reg1.photo, self.reg1.h, camera=self.reg1.camera,
                                      top_w=self.plate.total_thickness)
        self._recompute_all_measurements()
        self._rebuild(self.detections, self._row_states())
        self._update_measure_state()
        self._redraw_photo2_overlays()
        self._update_instruction()

    def _on_reg2_changed(self) -> None:
        self._recompute_all_measurements()
        self._refresh_table_coords()
        self._update_substrates()
        self._update_measure_state()
        self._draw_detections()
        self._redraw_photo2_overlays()
        self._update_instruction()

    def _on_tab_changed(self) -> None:
        if self.tabs.currentIndex() == 1:
            self._update_measure_state()
            self._redraw_photo2_overlays()
        self._update_instruction()

    def _update_measure_state(self) -> None:
        ready = self.reg1.h is not None and self.reg2.camera is not None and len(self.detections) > 0
        was_enabled = self.measure_btn.isEnabled()
        self.measure_btn.setEnabled(ready)
        if ready and not was_enabled:
            self.measure_btn.setChecked(True)  # auto-enter height measurement once Photo 2 3D camera is ready
        elif not ready:
            self.measure_btn.setChecked(False)

    # -- 2-view height measurement & epipolar ruler --------------------------------
    def _on_photo2_click(self, x: float, y: float) -> None:
        if self.measure_btn.isEnabled() and self.measure_btn.isChecked():
            row = self.sample_combo.currentIndex()
            if 0 <= row < len(self.detections):
                self.measure_height_at(row, x, y)
            return
        self.reg2._on_photo_click(x, y)

    def measure_height_at(self, row: int, x2: float, y2: float) -> dict | None:
        """Triangulate sample `row` from its Step 1 box and a top-surface click `(x2, y2)` on Photo 2."""
        if self.reg1.h is None or self.reg2.camera is None or not (0 <= row < len(self.detections)):
            return None
        d = self.detections[row]
        try:
            sol = solve_sample_from_two_views(
                self.reg1.h, d.rect, self.reg2.camera, (x2, y2),
                self.plate.total_thickness, p1=self.reg1.camera,
            )
        except ValueError as exc:
            self.measure_status.setText(f"<span style='color:#c00000'>{exc}</span>")
            return None
        h_clamped = max(0.0, min(20.0, float(sol["height"])))
        self._measured[id(d)] = {
            "px2": (float(x2), float(y2)),
            "height": h_clamped,
            "raw_height": float(sol["height"]),
            "rms_px": float(sol["rms_px"]),
            "rect": tuple(sol["rect"]),
        }
        self._filling = True
        self.table.item(row, H_COL).setText(f"{h_clamped:.3f}")
        self.table.item(row, HSRC_COL).setText(f"2-view ({sol['rms_px']:.1f} px)")
        self._filling = False
        self._refresh_table_coords()
        self._update_substrates()
        self._draw_detections()
        self._redraw_photo2_overlays()
        name = self._name(row)
        self.measure_status.setText(
            f"<b>{name}</b>: measured H = <b>{h_clamped:.3f} mm</b>, x = {sol['u']:.2f}, y = {sol['v']:.2f} mm "
            f"(epipolar mismatch {sol['rms_px']:.1f} px)")
        self._update_instruction()
        return sol

    def _recompute_all_measurements(self) -> None:
        """Re-solve every previously clicked Photo 2 point if Photo 1 or Photo 2 registration was refined."""
        if self.reg1.h is None or self.reg2.camera is None:
            return
        for row, d in enumerate(self.detections):
            m = self._measured.get(id(d))
            if m is None:
                continue
            try:
                sol = solve_sample_from_two_views(
                    self.reg1.h, d.rect, self.reg2.camera, m["px2"],
                    self.plate.total_thickness, p1=self.reg1.camera,
                )
            except ValueError:
                continue
            h_clamped = max(0.0, min(20.0, float(sol["height"])))
            m["height"] = h_clamped
            m["raw_height"] = float(sol["height"])
            m["rms_px"] = float(sol["rms_px"])
            m["rect"] = tuple(sol["rect"])
            if row < self.table.rowCount():
                self._filling = True
                self.table.item(row, H_COL).setText(f"{h_clamped:.3f}")
                self.table.item(row, HSRC_COL).setText(f"2-view ({sol['rms_px']:.1f} px)")
                self._filling = False

    def clear_selected_height(self) -> None:
        row = self.sample_combo.currentIndex()
        if 0 <= row < len(self.detections):
            d = self.detections[row]
            self._measured.pop(id(d), None)
            self._filling = True
            self.table.item(row, HSRC_COL).setText("manual")
            self._filling = False
            self._refresh_table_coords()
            self._update_substrates()
            self._draw_detections()
            self._redraw_photo2_overlays()

    def _redraw_photo2_overlays(self) -> None:
        for it in self._ruler_overlay2:
            self.reg2.photo_scene.removeItem(it)
        self._ruler_overlay2 = []
        if self.reg2.camera is None or self.reg1.h is None:
            self.reg2.set_photo_overlay([])
            return
        active_row = self.sample_combo.currentIndex()
        shapes2 = []
        top_w = self.plate.total_thickness
        for row, d in enumerate(self.detections):
            is_active = (row == active_row)
            h_mm = self._row_height(row)
            u0, v0, u1, v1 = self._corrected_rect(row, h_mm)
            shapes2.append(([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], COLOR_FOUND, 3 if is_active else 1.5, h_mm))
            # Graduated epipolar height ruler from Photo 1 box centre
            uc, vc = d.center
            if self.reg1.camera is not None:
                ref = apply_homography(self.reg1.h, [(uc, vc)])[0]
                pts = epipolar_height_line(self.reg2.camera, ref, top_w, RULER_HEIGHTS, p1=self.reg1.camera)
            else:
                pts = epipolar_height_line(self.reg2.camera, (uc, vc), top_w, RULER_HEIGHTS, p1=None)
            color = COLOR_RULER if is_active else COLOR_RULER_DIM
            path = QtGui.QPainterPath(QtCore.QPointF(pts[0, 0], pts[0, 1]))
            for x, y in pts[1:]:
                path.lineTo(QtCore.QPointF(x, y))
            line_item = self.reg2.photo_scene.addPath(path, cosmetic_pen(color, 2.0 if is_active else 1.2, Qt.DashLine))
            line_item.setZValue(14)
            line_item.setAcceptedMouseButtons(Qt.NoButton)
            self._ruler_overlay2.append(line_item)
            if is_active:
                # Unit normal perpendicular to the epipolar ruler so labels stay clear of the line and each other
                dv = pts[-1] - pts[0]
                dn = float(np.hypot(dv[0], dv[1]))
                nx, ny = (-dv[1] / dn, dv[0] / dn) if dn > 1e-6 else (0.0, -1.0)
                if ny > 0:  # prefer placing labels above the line first
                    nx, ny = -nx, -ny
                label_idx = 0
                for h_tick, (tx, ty) in zip(RULER_HEIGHTS, pts):
                    is_major = h_tick in RULER_LABELS
                    r = 3.2 if is_major else 1.8
                    dot = self.reg2.photo_scene.addEllipse(-r, -r, 2 * r, 2 * r, cosmetic_pen(color, 1.4),
                                                           QtGui.QBrush(color))
                    dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                    dot.setPos(tx, ty)
                    dot.setZValue(16)
                    dot.setAcceptedMouseButtons(Qt.NoButton)
                    self._ruler_overlay2.append(dot)
                    if is_major:
                        side = 1.0 if label_idx % 2 == 0 else -1.0
                        label_idx += 1
                        txt = self.reg2.photo_scene.addSimpleText(f"{h_tick:g} mm" if h_tick == RULER_LABELS[-1] else f"{h_tick:g}")
                        font = txt.font()
                        font.setPointSize(max(7, font.pointSize() - 1))
                        font.setBold(True)
                        txt.setFont(font)
                        txt.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                        txt.setBrush(QtGui.QBrush(color))
                        # Offset in screen pixels via a child/parent or transform-independent offset
                        br = txt.boundingRect()
                        txt.setPos(tx, ty)
                        txt.setTransform(QtGui.QTransform.fromTranslate(
                            side * 12.0 * nx - 0.5 * br.width(),
                            side * 14.0 * ny - 0.5 * br.height(),
                        ))
                        txt.setZValue(16)
                        txt.setAcceptedMouseButtons(Qt.NoButton)
                        self._ruler_overlay2.append(txt)
            # Mark measured top point if available
            m = self._measured.get(id(d))
            if m is not None:
                mx, my = m["px2"]
                mark = self.reg2.photo_scene.addEllipse(-5, -5, 10, 10, cosmetic_pen(COLOR_TOP_MARK, 2.2))
                mark.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                mark.setPos(mx, my)
                mark.setZValue(17)
                mark.setAcceptedMouseButtons(Qt.NoButton)
                self._ruler_overlay2.append(mark)
        self.reg2.set_photo_overlay(shapes2)

    # -- Instructions --------------------------------------------------------------
    def _update_instruction(self) -> None:
        tab = self.tabs.currentIndex()
        if tab == 2:
            self.instruction.setStyleSheet(step_style(self.devices_panel.step()))
            self.instruction.setText(self.devices_panel.instruction())
            return
        if tab == 0:
            c = self.reg1.corner_instruction()
            if self.reg1.photo is None:
                text = ("Step 1: Open Photo 1 (near-front / near-top chamber view). Register the 4 riser corners "
                        "(or tick tilted mode if Photo 1 is angled > 10°), then draw a box around each sample.")
            elif c is not None:
                text = "Step 1: " + c
            elif self.reg1.error:
                text = self.reg1.error
            else:
                text = ("Step 1: Draw a box on each sample in the right view, then switch to “Step 2  Photo 2 "
                        "(oblique) → measure H” to triangulate unknown sample heights.")
            self.instruction.setStyleSheet(step_style(1) if not self.reg1.error else "font-weight: bold; color: #c00000;")
            self.instruction.setText(text)
            return
        # Tab 2 (Photo 2)
        c2 = self.reg2.corner_instruction()
        if self.reg2.photo is None:
            text = ("Step 2: Open Photo 2 (wobble stick twisted to an oblique angle, any zoom). Click the 4 riser "
                    "corners, then pair >= 2 visible non-tab plate corners >= 1.5 mm below the riser top (back plate, "
                    "riser base, or neck junction).")
        elif c2 is not None:
            text = "Step 2: " + c2
        elif self.reg2.error:
            text = self.reg2.error
        elif not self.detections:
            text = "Step 2: Photo 2 camera is calibrated — draw sample boxes in Step 1 first to measure their heights."
        elif self.measure_btn.isChecked():
            name = self.sample_combo.currentText() or "sample"
            diag = self.reg2.camera_diag or {}
            tilt = diag.get("tilt_deg", float("nan"))
            tilt_s = f" (Photo 2 tilt {tilt:.1f}°, rms {self.reg2.camera_rms:.1f} px)" if math.isfinite(tilt) else ""
            text = (f"Step 2{tilt_s}: Click the top surface centre of <b>{name}</b> along its pink epipolar height "
                    "ruler on Photo 2 to triangulate H and remove parallax.")
        else:
            text = ("Step 2: You can add more 3D corner pairs on Photo 2, or press “Measure H: click sample top on "
                    "Photo 2” to triangulate sample heights.")
        self.instruction.setStyleSheet(step_style(2) if not self.reg2.error else "font-weight: bold; color: #c00000;")
        self.instruction.setText(text)

    # -- Sample drawing & table management -----------------------------------------
    def _on_tool_toggled(self, _on: bool = True) -> None:
        draw = self.draw_btn.isChecked()
        self.reg1.plate_view.drag_enabled = draw
        self.reg1.plate_view.viewport().setCursor(Qt.CrossCursor if draw else Qt.ArrowCursor)

    def _on_plate1_click(self, u: float, v: float) -> None:
        if self.reg1.rectified is not None:
            self.select_at(u, v)

    def _on_plate1_drag(self, u0: float, v0: float, u1: float, v1: float) -> None:
        if self.draw_btn.isChecked():
            self.add_box(u0, v0, u1, v1)

    def _cursor_text(self, u: float, v: float) -> str:
        for row in range(len(self.detections)):
            u0, v0, u1, v1 = self._corrected_rect(row)
            if u0 <= u <= u1 and v0 <= v <= v1:
                return f"in {self._name(row)}"
        return ""

    def _row_height(self, row: int) -> float:
        item = self.table.item(row, H_COL)
        if item is not None:
            try:
                val = float(item.text())
                if math.isfinite(val) and 0.0 <= val <= 20.0:
                    return val
            except ValueError:
                pass
        return float(self.height_box.value())

    def _corrected_rect(self, row: int, height: float | None = None) -> Rect:
        d = self.detections[row]
        m = self._measured.get(id(d))
        if m is not None and height is None:
            return m["rect"]
        h_mm = self._row_height(row) if height is None else float(height)
        if self.reg1.camera is None or self.reg1.h is None or abs(h_mm) < 1e-6:
            return d.rect
        corners = [(d.u0, d.v0), (d.u1, d.v0), (d.u1, d.v1), (d.u0, d.v1)]
        px = apply_homography(self.reg1.h, corners)
        uv = apply_homography(np.linalg.inv(self.reg1.plane_homography_at(h_mm)), px)
        return float(uv[:, 0].min()), float(uv[:, 1].min()), float(uv[:, 0].max()), float(uv[:, 1].max())

    def _refresh_table_coords(self) -> None:
        self._filling = True
        for row in range(len(self.detections)):
            u0, v0, u1, v1 = self._corrected_rect(row)
            for col, text in ((1, f"{0.5 * (u0 + u1):.2f}"), (2, f"{0.5 * (v0 + v1):.2f}"),
                              (3, f"{u1 - u0:.2f}"), (4, f"{v1 - v0:.2f}")):
                item = self.table.item(row, col)
                if item is not None:
                    item.setText(text)
        self._filling = False

    def _rebuild(self, old_detections: list[Detection], old_states: list) -> None:
        self.detections = [] if self.reg1.rectified is None else list(self.manual)
        states, taken = [], set()
        for d in self.detections:
            free = [i for i in range(len(old_detections)) if i not in taken]
            best = max(free, key=lambda i: overlap(d.rect, old_detections[i].rect), default=None)
            ok = best is not None and overlap(d.rect, old_detections[best].rect) > SAME_BOX
            states.append(old_states[best] if ok else None)
            if ok:
                taken.add(best)
        self._fill_table(states)
        self._sync_sample_combo()
        self._update_substrates()
        self._update_measure_state()
        self._draw_detections()
        self._redraw_photo2_overlays()

    def _sync_sample_combo(self) -> None:
        cur = self.sample_combo.currentText()
        names = [self._name(r) for r in range(len(self.detections))]
        self.sample_combo.blockSignals(True)
        self.sample_combo.clear()
        self.sample_combo.addItems(names)
        if cur in names:
            self.sample_combo.setCurrentIndex(names.index(cur))
        self.sample_combo.blockSignals(False)

    def _on_sample_combo_changed(self, idx: int) -> None:
        if 0 <= idx < self.table.rowCount():
            self._select_row(idx)
        self._redraw_photo2_overlays()
        self._update_instruction()

    def _draw_detections(self) -> None:
        for it in self._plate_overlay1:
            self.reg1.plate_scene.removeItem(it)
        self._plate_overlay1 = []
        selected = self._selected_rows()
        shapes1 = []
        for row, d in enumerate(self.detections):
            h_mm = self._row_height(row)
            u0, v0, u1, v1 = self._corrected_rect(row)
            pen = cosmetic_pen(COLOR_FOUND, 3 if row in selected else 1.8)
            item = self.reg1.plate_scene.addRect(
                QtCore.QRectF(u0, -v1, u1 - u0, v1 - v0), pen,
                QtGui.QBrush(COLOR_SAMPLE if row in selected else Qt.NoBrush))
            item.setZValue(9)
            item.setAcceptedMouseButtons(Qt.NoButton)
            label = self.reg1.plate_scene.addSimpleText(self._name(row))
            label.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            label.setBrush(QtGui.QBrush(QtGui.QColor("#0a6a0a")))
            label.setPos(u0, -v1)
            label.setZValue(9)
            label.setAcceptedMouseButtons(Qt.NoButton)
            self._plate_overlay1 += [item, label]
            shapes1.append(([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], COLOR_FOUND, 3 if row in selected else 2, h_mm))
        for dev in self.devices_panel.devices:
            dot = self.reg1.plate_scene.addEllipse(-4, -4, 8, 8, cosmetic_pen("#e00000", 2))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            dot.setPos(dev.u, -dev.v)
            dot.setZValue(10)
            dot.setAcceptedMouseButtons(Qt.NoButton)
            self._plate_overlay1.append(dot)
        self.reg1.set_photo_overlay(shapes1)
        n = len(self.detections)
        n_meas = sum(1 for d in self.detections if id(d) in self._measured)
        self.add_btn.setEnabled(n > 0)
        self.status.setText(
            f"{n} sample(s) ({n_meas} with 2-view measured H), {len(self.devices_panel.devices)} device(s)."
            if self.reg1.rectified is not None else "")

    def add_box(self, u0: float, v0: float, u1: float, v1: float) -> Detection | None:
        u0, v0, u1, v1 = (round(x / DRAW_STEP) * DRAW_STEP for x in (u0, v0, u1, v1))
        if u1 - u0 < DRAW_STEP or v1 - v0 < DRAW_STEP:
            return None
        d = Detection(u0, v0, u1, v1, (u1 - u0) * (v1 - v0), math.nan, manual=True)
        old = (self.detections, self._row_states())
        self.manual.append(d)
        self._rebuild(*old)
        idx = self.detections.index(d)
        self._select_row(idx)
        self.sample_combo.setCurrentIndex(idx)
        return d

    def merge_selected(self) -> None:
        rows = self._selected_rows()
        if len(rows) < 2:
            QtWidgets.QMessageBox.information(self, "Merge", "Select at least two samples to merge.")
            return
        old = (self.detections, self._row_states())
        parts = [self.detections[r] for r in rows]
        merged = Detection.merged(parts)
        for d in parts:
            self.manual.remove(d)
            self._measured.pop(id(d), None)
        self.manual.append(merged)
        states = list(old[1])
        self._rebuild(old[0] + [merged], states + [states[rows[0]]])
        self._select_row(self.detections.index(merged))

    def delete_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        old = (self.detections, self._row_states())
        for r in rows:
            d = self.detections[r]
            self.manual.remove(d)
            self._measured.pop(id(d), None)
        self._rebuild(*old)

    def undo_edits(self) -> None:
        old = (self.detections, self._row_states())
        self.manual = []
        self._measured.clear()
        self._rebuild(*old)

    def select_at(self, u: float, v: float) -> None:
        hits = []
        for r, d in enumerate(self.detections):
            cu0, cv0, cu1, cv1 = self._corrected_rect(r)
            if (cu0 <= u <= cu1 and cv0 <= v <= cv1) or (d.u0 <= u <= d.u1 and d.v0 <= v <= d.v1):
                hits.append(r)
        if not hits:
            self.table.clearSelection()
            return
        row = min(hits, key=lambda r: self.detections[r].size[0] * self.detections[r].size[1])
        self._select_row(row)

    def _select_row(self, row: int) -> None:
        self.table.clearSelection()
        self.table.selectRow(row)

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    def _on_selection(self) -> None:
        rows = self._selected_rows()
        if len(rows) == 1:
            self.devices_panel.select_substrate(self._name(rows[0]))
            self.sample_combo.blockSignals(True)
            self.sample_combo.setCurrentIndex(rows[0])
            self.sample_combo.blockSignals(False)
        self._draw_detections()
        self._redraw_photo2_overlays()

    def _default_names(self, n: int, taken: set) -> list[str]:
        taken = taken | set(self.existing)
        names, i = [], 1
        while len(names) < n:
            if f"S{i}" not in taken:
                names.append(f"S{i}")
            i += 1
        return names

    def _row_states(self) -> list[tuple]:
        return [(self.table.item(r, NAME).text(), self.table.item(r, H_COL).text(), self.table.item(r, HSRC_COL).text())
                for r in range(self.table.rowCount())]

    def _fill_table(self, states: list) -> None:
        self._filling = True
        self.table.setRowCount(len(self.detections))
        names = iter(self._default_names(sum(s is None for s in states), {s[0] for s in states if s}))
        for row, d in enumerate(self.detections):
            name, height, src = states[row] or (next(names), f"{self.height_box.value():.3f}", "manual")
            m = self._measured.get(id(d))
            if m is not None:
                height = f"{m['height']:.3f}"
                src = f"2-view ({m['rms_px']:.1f} px)"
            u0, v0, u1, v1 = self._corrected_rect(row)
            values = [name, f"{0.5 * (u0 + u1):.2f}", f"{0.5 * (v0 + v1):.2f}",
                      f"{u1 - u0:.2f}", f"{v1 - v0:.2f}", height, src, ""]
            for col, text in enumerate(values):
                item = QtWidgets.QTableWidgetItem(text)
                if col not in (NAME, H_COL):
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(row, col, item)
        self._filling = False
        self._update_device_counts()

    def _on_table_changed(self, item) -> None:
        if self._filling:
            return
        row = item.row()
        if item.column() == NAME:
            self._sync_sample_combo()
            self._update_substrates()
        if item.column() == H_COL:
            try:
                value = float(item.text())
                ok = 0.0 <= value <= 20.0
            except ValueError:
                ok = False
            self._filling = True
            item.setText(f"{value:.3f}" if ok else f"{self.height_box.value():.3f}")
            if 0 <= row < len(self.detections):
                self._measured.pop(id(self.detections[row]), None)
                self.table.item(row, HSRC_COL).setText("manual")
            self._filling = False
            self._refresh_table_coords()
            self._update_substrates()
        self._draw_detections()
        self._redraw_photo2_overlays()

    def _name(self, row: int) -> str:
        item = self.table.item(row, NAME)
        return item.text().strip() if item is not None else ""

    def set_height_of_all(self) -> None:
        self._filling = True
        for row in range(self.table.rowCount()):
            self.table.item(row, H_COL).setText(f"{self.height_box.value():.3f}")
            self.table.item(row, HSRC_COL).setText("manual")
            if row < len(self.detections):
                self._measured.pop(id(self.detections[row]), None)
        self._filling = False
        self._refresh_table_coords()
        self._update_substrates()
        self._draw_detections()
        self._redraw_photo2_overlays()

    # -- Devices (Step 3) ----------------------------------------------------------
    def _substrates(self) -> list[tuple[str, Rect]]:
        return [(self._name(r), self._corrected_rect(r)) for r in range(len(self.detections))]

    def _update_substrates(self) -> None:
        heights = {self._name(r): self._row_height(r) for r in range(len(self.detections))}
        self.devices_panel.set_substrates(self._substrates(), heights=heights)

    def _devices_of(self, row: int) -> list:
        subs = self._substrates()
        return [d for d in self.devices_panel.devices if (c := container(subs, d.u, d.v)) and c[0] == subs[row][0]]

    def _update_device_counts(self) -> None:
        self._filling = True
        for row in range(self.table.rowCount()):
            n = len(self._devices_of(row))
            self.table.item(row, DEV_COL).setText(str(n) if n else "")
        self._filling = False

    def _on_devices_changed(self) -> None:
        self._update_device_counts()
        self._draw_detections()
        self._update_instruction()

    # -- Result export -------------------------------------------------------------
    def samples(self) -> list[Sample]:
        out = []
        for row in range(len(self.detections)):
            h_mm = self._row_height(row)
            u0, v0, u1, v1 = self._corrected_rect(row)
            u, v, length, width = 0.5 * (u0 + u1), 0.5 * (v0 + v1), u1 - u0, v1 - v0
            s = Sample(self._name(row), u=round(u, 3), v=round(v, 3), length=round(length, 3),
                       width=round(width, 3), height=round(h_mm, 3))
            for p in self._devices_of(row):
                dev = Device(p.name)
                dev.set_position(s, round(p.u, 3), round(p.v, 3))
                s.devices.append(dev)
            out.append(s)
        return out

    def replace_existing(self) -> bool:
        return self.replace.isVisible() and self.replace.isChecked()
