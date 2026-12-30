"""Samples from a photo: the plate photographed from above (sample side).

0. "Load from photo" asks first whether the photo is a top view; the window
   opens for that case (top_view)
1. open the photo
2. click on it the four corners of the sample area in the order of the
   numbers shown in the right view (the next one in red); drag them to refine.
   Top view: after a photo is opened, the corners can be found from the riser edges (riser_finder.py: the user
   turns the photo upright and drags a box around the riser); they are then placed here, to be checked and dragged,
   or discarded ("Discard found corners": click them by hand). A riser not all on the photo is found the same way
   (the box goes past the photo border): a corner off the photo where its edges meet, or, with one side all off,
   the two corners and their side edges in the two-corner mode, set without asking.
   Top view that does not show the whole riser: "Riser not all on the
   photo?" picks two neighbouring corners; after clicking them the two side
   edges are drawn on the photo (points a, b) and can be dragged onto the real
   edges (rotation + scale + shift fitted to all of them).
   Photo at an angle: then at least two plate corners at other heights (back
   plate, tab, chamfer, contact block), each clicked on the photo and then on
   the plate model: a camera model corrects the perspective at every height
3. the photo is mapped onto the plate model (right view); the user draws a box
   on each sample there (on by default), deletes wrong ones, merges pieces
4. enter the sample height H (not visible on a photo from above)
5. optionally (step 2) locate devices on a second photo, matched to the plate
   photo by points the user marks on both (device_match.py)
6. add the samples (with their devices) to the plate

Finding the samples by their colour (alignment.photo.detect_samples) is left to
the assistant (align_detect_samples); this window only has the drawn boxes.
The boxes are a starting point: they can be moved / resized in the Samples
tab like drawn ones, and "Fine tunings by ZPS/CPS" corrects the positions later.
"""

from __future__ import annotations

import math

import numpy as np

from ._qt import QtCore, QtGui, QtWidgets
from .device_match import DeviceMatchPanel, container
from .photo_cache import PLATE, photo_cache
from .photo_widgets import STEP_COLORS, PhotoRegistration, TwoCornerChooser, color_tabs, step_style
from .plate_editor import COLOR_SAMPLE, cosmetic_pen
from .wafer_presets import WaferPresetCombo
from ..core.geometry import Device, PlateGeometry, Sample
from ..alignment.photo import PX_PER_MM, Detection, apply_homography, overlap, plate_view_bounds

Qt = QtCore.Qt

COLOR_FOUND = QtGui.QColor("#18c418")
RESULT_COLUMNS = ["Name", "x (mm)", "y (mm)", "L (mm)", "W (mm)", "H (mm)", "Devices"]
NAME, H_COL, DEV_COL = 0, 5, 6
SAME_BOX = 0.5  # boxes overlapping more than this (intersection over union) are the same sample
DRAW_STEP = 0.05  # mm, drawn boxes are rounded to this


class PhotoImportDialog(QtWidgets.QDialog):
    def __init__(self, plate: PlateGeometry, default_height: float, existing: list[str] | None = None, parent=None,
                 top_view: bool = True):
        super().__init__(parent)
        self.top_view = bool(top_view)  # False: photo at an angle (3D correction)
        self.setWindowTitle("Samples from a photo — " + ("top view" if top_view else "photo at an angle"))
        self.resize(1400, 920)
        self.plate = plate
        self.existing = list(existing or [])
        self.source: str | None = None  # file of the plate photo (to remember it with its points)
        self.manual: list[Detection] = []  # drawn or merged by the user
        self.detections: list[Detection] = []  # shown (the drawn boxes, once the photo is registered)
        self._plate_overlay: list[QtWidgets.QGraphicsItem] = []
        self._filling = False

        self.reg = PhotoRegistration(plate, plate.riser_bounds(), "the sample area", plate_view_bounds(plate),
                                     PX_PER_MM)
        self.reg.photo_title.setText("<b>Photo</b> from above (sample side)" if top_view
                                     else "<b>Photo</b> at an angle (sample side)")
        self.reg.set_3d(not top_view)
        self.reg.changed.connect(self._on_registration)
        self.reg.plateClicked.connect(self._on_plate_click)
        self.reg.plateDragged.connect(self._on_plate_drag)
        self.reg.cursor_text = self._cursor_text

        open_btn = QtWidgets.QPushButton("Open photo…")
        open_btn.clicked.connect(self.open_photo)
        self.recent = QtWidgets.QComboBox()
        self.recent.setToolTip("Plate photos already used while the program runs (kept until it exits), with the "
                               "points clicked on them")
        self.recent.activated.connect(self._on_recent)
        self._fill_recent()
        undo_btn = QtWidgets.QPushButton("Undo last point")
        undo_btn.setToolTip("Remove the last point clicked on the photo (Ctrl+Z); the others stay")
        undo_btn.clicked.connect(lambda: self.reg.undo_corner())
        QtWidgets.QShortcut(QtGui.QKeySequence.Undo, self.reg, self.reg.undo_corner)
        reset_btn = QtWidgets.QPushButton("Clear all points")
        reset_btn.setToolTip("Remove all the points clicked on the photo and start again")
        reset_btn.clicked.connect(lambda: self.reg.clear_corners())
        if top_view:
            self.mode_label = QtWidgets.QLabel("<b>Top view</b> (from straight above): the 4 corners of the riser")
        else:
            self.mode_label = QtWidgets.QLabel(
                "<b>Photo at an angle</b>: the 4 corners of the riser, then at least 2 plate corners at other "
                "heights (each on the photo, then on the plate model)")
        self.mode_label.setToolTip("Chosen when the window was opened (Load from photo asks): open it again for the "
                                   "other kind of photo.")
        self.partial_btn = QtWidgets.QPushButton("Riser not all on the photo?…")
        self.partial_btn.setToolTip("Top view that shows only part of the riser: choose two neighbouring corners "
                                    "that are on the photo; the two side edges then complete the outline.")
        self.partial_btn.clicked.connect(self.choose_two_corners)
        self.four_btn = QtWidgets.QPushButton("Back to 4 corners")
        self.four_btn.setToolTip("The whole riser is on the photo: click its four corners")
        self.four_btn.clicked.connect(lambda: self.set_two_corners(None))
        self.four_btn.setVisible(False)
        self.find_btn = QtWidgets.QPushButton("Find corners from a box…")
        self.find_btn.setToolTip("Turn the photo upright and drag a box around the riser: the four corners are found "
                                 "from its edges")
        self.find_btn.clicked.connect(lambda: self.find_riser())
        self.find_btn.setVisible(top_view)
        self.discard_btn = QtWidgets.QPushButton("Discard found corners")
        self.discard_btn.setToolTip("Remove the corners found from the box and click the four corners by hand")
        self.discard_btn.clicked.connect(self.discard_found)
        self.discard_btn.setVisible(False)
        self.auto_corners = False  # the corners on the photo were found from a box (then maybe dragged)
        self.partial_btn.setVisible(top_view)
        self.clear_pairs_btn = QtWidgets.QPushButton("Clear corner pairs")
        self.clear_pairs_btn.setToolTip("Remove the plate corners marked on the photo and on the model (the 4 riser "
                                        "corners stay)")
        self.clear_pairs_btn.clicked.connect(lambda: self.reg.set_pairs([]))
        self.clear_pairs_btn.setVisible(not top_view)
        self.file_label = QtWidgets.QLabel("no photo")
        self.file_label.setStyleSheet("color: #555;")
        self.instruction = QtWidgets.QLabel()
        self.instruction.setWordWrap(True)

        # a drag in the right view draws a sample box (on by default); off: the plate model is only looked at
        self.draw_btn = QtWidgets.QPushButton("Draw box on plate model (right side)")
        self.draw_btn.setToolTip("Drag in the right view (plate model) to draw a box on a sample / substrate.\n"
                                 "A click selects a box (Ctrl + click: several).")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setChecked(True)
        self.draw_btn.toggled.connect(self._on_tool_toggled)

        self.height_box = QtWidgets.QDoubleSpinBox()
        self.height_box.setRange(0.0, 20.0)
        self.height_box.setDecimals(3)
        self.height_box.setSingleStep(0.1)
        self.height_box.setSuffix(" mm")
        self.height_box.setValue(default_height)
        self.height_box.setToolTip("Sample height H above the plate surface: it cannot be seen on a photo from "
                                   "above.\nIt can be changed per sample in the table.")
        self.wafer_combo = WaferPresetCombo(self.height_box)
        height_all = QtWidgets.QPushButton("Set H of all")
        height_all.clicked.connect(self.set_height_of_all)

        self.table = QtWidgets.QTableWidget(0, len(RESULT_COLUMNS))
        self.table.setHorizontalHeaderLabels(RESULT_COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeaderItem(DEV_COL).setToolTip("Devices located on it in step 2")
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(130)
        self.table.itemChanged.connect(self._on_table_changed)
        self.table.itemSelectionChanged.connect(self._on_selection)
        merge_btn = QtWidgets.QPushButton("Merge selected")
        merge_btn.setToolTip("One sample from the selected boxes (pieces of a sample broken up by paint or wires).\n"
                             "Select boxes by clicking them (Ctrl + click: several) or their rows.")
        merge_btn.clicked.connect(self.merge_selected)
        delete_btn = QtWidgets.QPushButton("Delete selected")
        delete_btn.setToolTip("Remove the selected boxes (also with the Delete key)")
        delete_btn.clicked.connect(self.delete_selected)
        undo_btn = QtWidgets.QPushButton("Remove all boxes")
        undo_btn.setToolTip("Remove all the boxes drawn on this photo and start again")
        undo_btn.clicked.connect(self.undo_edits)
        QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Delete), self.table, self.delete_selected)

        self.replace = QtWidgets.QCheckBox("Remove the samples already on the plate")
        self.replace.setVisible(bool(self.existing))
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.add_btn = QtWidgets.QPushButton("Add to plate")
        self.add_btn.setStyleSheet("font-weight: bold;")
        self.add_btn.setEnabled(False)
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.accept)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)

        self.devices_panel = DeviceMatchPanel()
        self.devices_panel.changed.connect(self._on_devices_changed)

        top = QtWidgets.QHBoxLayout()
        top.addWidget(open_btn)
        top.addWidget(self.recent)
        top.addWidget(undo_btn)
        top.addWidget(reset_btn)
        top.addWidget(self.file_label, 1)
        view_row = QtWidgets.QHBoxLayout()
        view_row.addWidget(self.mode_label)
        view_row.addWidget(self.partial_btn)
        view_row.addWidget(self.four_btn)
        view_row.addWidget(self.clear_pairs_btn)
        view_row.addWidget(self.find_btn)
        view_row.addWidget(self.discard_btn)
        view_row.addStretch(1)
        self.legend_3d = QtWidgets.QLabel(
            "<b>3D lines:</b> <span style='color:#0070c0;'>blue solid</span> = back-plate top (1.1 mm; pair points 5+ here), "
            "<span style='color:#0099dd;'>blue dashed</span> = bottom (0 mm) &nbsp;|&nbsp; "
            "<span style='color:#0a7a0a;'>green solid</span> = true sample / top at H, "
            "<span style='color:#666666;'>dashed</span> = drawn H=0 projection / prism base"
        )
        self.legend_3d.setStyleSheet("font-size: 11px; color: #333;")
        self.legend_3d.setWordWrap(True)
        self.legend_3d.setVisible(not top_view)

        params = QtWidgets.QHBoxLayout()
        params.addWidget(self.draw_btn)
        params.addWidget(self.legend_3d, 1)

        height_row = QtWidgets.QHBoxLayout()
        height_row.addWidget(QtWidgets.QLabel("<b>Samples</b> (all are added)   height H"))
        height_row.addWidget(self.height_box)
        height_row.addWidget(self.wafer_combo)
        height_row.addWidget(height_all)
        note = QtWidgets.QLabel("(not visible from above)")
        note.setStyleSheet("color: #555;")
        height_row.addWidget(note)
        height_row.addStretch(1)
        for b in (merge_btn, delete_btn, undo_btn):
            height_row.addWidget(b)
        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(self.replace)
        bottom.addStretch(1)
        bottom.addWidget(self.add_btn)
        bottom.addWidget(cancel)

        lower = QtWidgets.QVBoxLayout()
        lower.setContentsMargins(0, 0, 0, 0)
        lower.addLayout(height_row)
        lower.addWidget(self.table, 1)
        lower.addWidget(self.status)
        lower_w = QtWidgets.QWidget()
        lower_w.setLayout(lower)
        split = QtWidgets.QSplitter(Qt.Vertical)
        split.addWidget(self.reg)
        split.addWidget(lower_w)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)

        tab1 = QtWidgets.QWidget()
        t1 = QtWidgets.QVBoxLayout(tab1)
        t1.addLayout(top)
        t1.addLayout(view_row)
        t1.addLayout(params)
        t1.addWidget(split, 1)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(tab1, "Step 1  Plate photo → samples")
        self.tabs.addTab(self.devices_panel, "Step 2  Devices (second photo)")
        color_tabs(self.tabs)
        self.tabs.currentChanged.connect(lambda _: self._update_instruction())

        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(self.instruction)
        box.addWidget(self.tabs, 1)
        box.addLayout(bottom)
        self._on_tool_toggled(True)
        self._rebuild([], [])

    # -- photo ---------------------------------------------------------------------
    @property
    def rectified(self):
        return self.reg.rectified

    def open_photo(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open plate photo", "",
                                                        "Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff)")
        if path and self.load_photo(path) and self.top_view and self.reg.two_corners is None:
            self.find_riser()  # first try to find the corners from a box around the riser

    def load_photo(self, path: str, remember: bool = True) -> bool:
        if not self.reg.load_photo(path):
            return False
        self.file_label.setText(path)
        self.source = path
        if remember:
            photo_cache().add(PLATE, path)
            self._fill_recent()
        return True

    def _fill_recent(self) -> None:
        photos = photo_cache().of_kind(PLATE, self.plate.key)
        self.recent.blockSignals(True)
        self.recent.clear()
        self.recent.addItem("recent photos…" if photos else "no recent photo")
        for c in photos:
            self.recent.addItem(c.label, c)
        self.recent.setEnabled(bool(photos))
        self.recent.blockSignals(False)

    def load_recent(self, c) -> bool:
        """A photo used earlier in this run (or kept with the session opened), with the points clicked on it then
        (when they were kept)."""
        if not self.reg.load_photo(str(c.path)):
            return False
        self.source = c.source
        self.file_label.setText(f"{c.source} (kept copy)")
        if c.corners and c.plate == self.plate.key and c.use_3d == (not self.top_view):  # same kind of photo
            if self.top_view and self.reg.two_corners != c.two_corners:
                self.set_two_corners(c.two_corners)
            self.reg.set_corners(c.corners)
            if not self.top_view:
                self.reg.set_pairs([(xyz, px) for _, xyz, px in c.pairs])
        return True

    def _on_recent(self, index: int) -> None:
        c = self.recent.itemData(index)
        if c is not None:
            self.load_recent(c)
        self.recent.setCurrentIndex(0)

    def remember(self) -> None:
        """Keep the photo with its points for this run (Device from photo, From photo again)."""
        if self.source and self.reg.photo is not None:
            photo_cache().remember_registration(self.source, self.plate.key, self.reg.all_positions(),
                                                self.reg.use_3d, self.reg.h, self.reg.two_corners,
                                                self.reg.pair_list(), camera=self.reg.camera)

    def done(self, result: int) -> None:
        self.remember()  # also on Cancel: the points clicked are not lost
        super().done(result)

    def set_photo(self, rgb: np.ndarray) -> None:
        self.reg.set_photo(rgb)

    def set_corners(self, points) -> None:
        self.reg.set_corners(points)

    def choose_two_corners(self) -> bool:
        """Ask which two neighbouring corners of the riser are on the photo (top view that does not show it all);
        False if cancelled."""
        chooser = TwoCornerChooser(self.reg.ref_rect, self.reg.two_corners, self)
        ok = chooser.exec() if hasattr(chooser, "exec") else chooser.exec_()
        if ok and chooser.pair is not None:
            self.set_two_corners(chooser.pair)
            return True
        return False

    def set_two_corners(self, pair: tuple[int, int] | None) -> None:
        """Two neighbouring corners of the riser (indices: 0 top left, 1 top right, 2 bottom right, 3 bottom left)
        and its side edges instead of the four corners; None: the four corners. Clears the points. Top view only."""
        if not self.top_view:
            raise ValueError("Two corners only for a top view.")
        self.reg.set_two_corners(pair)
        self._update_view_buttons()
        self._update_instruction()

    def _update_view_buttons(self) -> None:
        two = self.reg.two_corners
        self.four_btn.setVisible(two is not None)
        if two is None:
            self.partial_btn.setText("Riser not all on the photo?…")
        else:
            names = [self.reg.ref_points[k][0].split(" (")[0] for k in range(2)]
            self.partial_btn.setText(f"Two corners: {names[0]} + {names[1]} (change…)")

    # -- corners found from a box around the riser (top view, four corners) -----------------------------------------
    def run_finder(self, finder) -> bool:
        """Show the finder window (tests replace this)."""
        return bool(finder.exec() if hasattr(finder, "exec") else finder.exec_())

    def find_riser(self) -> bool:
        """Turn the photo upright and draw a box around the riser: the four corners found from its edges are placed on
        the photo (the user checks and drags them). False if closed without corners (then clicked by hand)."""
        from .riser_finder import RiserFinderDialog
        if self.reg.photo is None or not self.top_view:
            return False
        finder = RiserFinderDialog(self.reg.photo, self)
        if not self.run_finder(finder) or finder.corners is None:
            return False
        self.place_found_corners(finder.corners, finder.pair, finder.edge_points)
        return True

    def place_found_corners(self, corners, pair=None, edge_points=None) -> None:
        """The corners found from a box: four (some may be off the photo, where their edges meet), or, when the riser
        is cut by the photo border, two (`pair`) with a point on each side edge: the two-corner mode, taken without
        asking."""
        if (pair is None) != (self.reg.two_corners is None) or (pair is not None and self.reg.two_corners != pair):
            self.set_two_corners(None if pair is None else tuple(pair))
        points = [tuple(map(float, c)) for c in corners]
        if pair is not None:
            points += [tuple(map(float, p)) for p in edge_points]
        self.reg.set_corners(points)
        self.auto_corners = self.reg.h is not None
        self._update_found_buttons()
        self._update_instruction()

    def discard_found(self) -> None:
        """Back to clicking the four corners by hand."""
        if self.reg.two_corners is not None:
            self.set_two_corners(None)
        self.reg.clear_corners()
        self.auto_corners = False
        self._update_found_buttons()
        self._update_instruction()

    def _update_found_buttons(self) -> None:
        self.discard_btn.setVisible(self.top_view and self.auto_corners)

    def _on_registration(self) -> None:
        if self.auto_corners and len(self.reg.corners) != len(self.reg.ref_points):  # cleared, undone, another photo
            self.auto_corners = False
            self._update_found_buttons()
        self.devices_panel.set_source(self.reg.photo, self.reg.h, camera=self.reg.camera,
                                      top_w=self.plate.total_thickness)
        self._rebuild(self.detections, self._row_states())
        self._update_instruction()

    def _update_instruction(self, error: str = "") -> None:
        if self.tabs.currentIndex() == 1:
            self.instruction.setStyleSheet(step_style(self.devices_panel.step()))
            self.instruction.setText(self.devices_panel.instruction())
            return
        error = error or self.reg.error
        text = self.reg.corner_instruction()
        if self.reg.photo is None:
            text = ("Open a photo of the plate taken from straight above (sample side): you will turn it upright and "
                    "draw a box around the riser, and its corners are found." if self.top_view else
                    "Open a photo of the plate taken at an angle (UHV chamber or phone, sample side): the 4 riser "
                    "corners and at least 2 other plate corners >= 1.5 mm below the riser top (back plate, riser "
                    "base, neck junction, chamfer, or tab) must be on it.")
        elif text is None and error:
            text = error
        elif (text is not None and self.reg.camera_note and self.reg.camera_note not in text
              and len(self.reg.corners) == len(self.reg.ref_points)):
            text += " " + self.reg.camera_note
        elif text is None:
            text = ("Check that the plate model (blue) lies on the plate; drag the points to refine. "
                    + ("Drag in the right view (plate model) to draw a box on each sample / substrate; "
                       if self.draw_btn.isChecked() else "Press “Draw box on plate model” to draw sample boxes; ")
                    + "click a box to select it, then Merge or Delete.")
            if self.reg.camera is not None:
                worst = max(self.reg.pair_residuals, default=0.0)
                diag = self.reg.camera_diag or {}
                tilt = diag.get("tilt_deg", float("nan"))
                shift = diag.get("height_shift_per_mm", float("nan"))
                extra = (f", tilt {tilt:.1f}°, parallax {shift:.2f} mm per 1 mm of H — enter H in the table to "
                         "correct sample positions" if math.isfinite(tilt) and math.isfinite(shift) else "")
                text += (f" 3D correction (7-DOF physical camera): {self.reg.camera_rms:.1f} px rms "
                         f"(worst pair {worst:.1f} px{extra}).")
            if self.reg.two_corners is not None:
                text = self._two_corner_text() + " " + text
            if self.auto_corners:
                what = ("The four corners were" if self.reg.two_corners is None else
                        "Only two corners of the riser are on the photo: they and the side edges (a, b) were")
                text = (f"{what} found from the riser edges: check them on the photo, drag a point to correct it, or "
                        "“Discard found corners” to click them by hand. " + text)
        if not (error and text == error):
            text = "Step 1: " + text
        color = "#c00000" if error and text == error else STEP_COLORS[0]
        self.instruction.setStyleSheet(f"font-weight: bold; color: {color};")
        self.instruction.setText(text)

    def _two_corner_text(self) -> str:
        """Instruction once the two corners are clicked: check the side edges, and how well the points agree."""
        edges = [p is not None for p in self.reg.edge_positions()]
        if not any(edges):
            return ("Only the two corners: rotation + scale + shift, nothing to check them against (no side edge on "
                    "the photo).")
        letters = " and ".join(label for label, on in zip("ab", edges) if on)
        text = (f"Check the orange side edge{'s' if sum(edges) > 1 else ''} ({letters}): if the blue outline does not "
                f"follow the riser edges on the photo, drag the point{'s' if sum(edges) > 1 else ''} {letters} onto "
                f"the real edge (anywhere along it) or the corners 1, 2. Corners and edges agree within "
                f"{1000 * self.reg.fit_rms:.0f} µm (rms).")
        if self.reg.fit_rms > 0.05:
            text += " Large: check the points."
        return text

    # -- tools (what a click does) --------------------------------------------------
    def _on_tool_toggled(self, _on: bool = True) -> None:
        draw = self.draw_btn.isChecked()
        self.reg.plate_view.drag_enabled = draw
        self.reg.plate_view.viewport().setCursor(Qt.CrossCursor if draw else Qt.ArrowCursor)
        self._update_instruction()

    def _on_plate_click(self, u: float, v: float) -> None:
        if self.rectified is not None:
            self.select_at(u, v)

    def _on_plate_drag(self, u0: float, v0: float, u1: float, v1: float) -> None:
        if self.draw_btn.isChecked():
            self.add_box(u0, v0, u1, v1)

    def _cursor_text(self, u: float, v: float) -> str:
        for row in range(len(self.detections)):
            u0, v0, u1, v1 = self._corrected_rect(row)
            if u0 <= u <= u1 and v0 <= v <= v1:
                return f"in {self._name(row)}"
        return ""

    # -- 3D height parallax correction ---------------------------------------------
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

    def _corrected_rect(self, row: int, height: float | None = None) -> tuple[float, float, float, float]:
        """True plate rectangle (u0, v0, u1, v1) of row `row`, removing viewing-angle parallax at height H when a
        3D camera model is active (returns the drawn riser-plane rectangle unchanged for a top view)."""
        d = self.detections[row]
        h_mm = self._row_height(row) if height is None else float(height)
        if self.reg.camera is None or self.reg.h is None or abs(h_mm) < 1e-6:
            return d.rect
        corners = [(d.u0, d.v0), (d.u1, d.v0), (d.u1, d.v1), (d.u0, d.v1)]
        px = apply_homography(self.reg.h, corners)
        h_top = self.reg.plane_homography_at(h_mm)
        uv = apply_homography(np.linalg.inv(h_top), px)
        return float(uv[:, 0].min()), float(uv[:, 1].min()), float(uv[:, 0].max()), float(uv[:, 1].max())

    def _refresh_table_coords(self) -> None:
        """Update (x, y, L, W) cells in the table from the height-corrected rectangles."""
        self._filling = True
        for row in range(len(self.detections)):
            u0, v0, u1, v1 = self._corrected_rect(row)
            values = ((1, f"{0.5 * (u0 + u1):.2f}"), (2, f"{0.5 * (v0 + v1):.2f}"),
                      (3, f"{u1 - u0:.2f}"), (4, f"{v1 - v0:.2f}"))
            for col, text in values:
                item = self.table.item(row, col)
                if item is not None:
                    item.setText(text)
        self._filling = False

    # -- boxes ---------------------------------------------------------------------
    def _rebuild(self, old_detections: list[Detection], old_states: list) -> None:
        """Shown boxes = the drawn / merged ones (once the photo is registered); rows keep their name / H by box
        overlap."""
        self.detections = [] if self.rectified is None else list(self.manual)
        states, taken = [], set()
        for d in self.detections:
            free = [i for i in range(len(old_detections)) if i not in taken]
            best = max(free, key=lambda i: overlap(d.rect, old_detections[i].rect), default=None)
            ok = best is not None and overlap(d.rect, old_detections[best].rect) > SAME_BOX
            states.append(old_states[best] if ok else None)
            if ok:
                taken.add(best)
        self._fill_table(states)
        self._update_substrates()
        self._draw_detections()

    def _draw_detections(self) -> None:
        for it in self._plate_overlay:
            self.reg.plate_scene.removeItem(it)
        self._plate_overlay = []
        selected = self._selected_rows()
        shapes = []
        for row, d in enumerate(self.detections):
            h_mm = self._row_height(row)
            u0, v0, u1, v1 = self._corrected_rect(row, h_mm)
            # In 3D mode, show a faint dashed outline where the sample top appeared before height parallax correction
            if self.reg.camera is not None and abs(h_mm) > 1e-4:
                raw_item = self.reg.plate_scene.addRect(
                    QtCore.QRectF(d.u0, -d.v1, d.u1 - d.u0, d.v1 - d.v0),
                    cosmetic_pen(QtGui.QColor("#777777"), 1.0, Qt.DashLine), QtGui.QBrush(Qt.NoBrush))
                raw_item.setZValue(8)
                raw_item.setAcceptedMouseButtons(Qt.NoButton)
                self._plate_overlay.append(raw_item)
            pen = cosmetic_pen(COLOR_FOUND, 3 if row in selected else 1.8)
            item = self.reg.plate_scene.addRect(QtCore.QRectF(u0, -v1, u1 - u0, v1 - v0), pen,
                                                QtGui.QBrush(COLOR_SAMPLE if row in selected else Qt.NoBrush))
            item.setZValue(9)
            item.setAcceptedMouseButtons(Qt.NoButton)
            label = self.reg.plate_scene.addSimpleText(self._name(row))
            label.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            label.setBrush(QtGui.QBrush(QtGui.QColor("#0a6a0a")))
            label.setPos(u0, -v1)
            label.setZValue(9)
            label.setAcceptedMouseButtons(Qt.NoButton)
            self._plate_overlay += [item, label]
            shapes.append(([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], COLOR_FOUND,
                           3 if row in selected else 2, h_mm))
        for dev in self.devices_panel.devices:
            dot = self.reg.plate_scene.addEllipse(-4, -4, 8, 8, cosmetic_pen("#e00000", 2))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            dot.setPos(dev.u, -dev.v)
            dot.setZValue(10)
            dot.setToolTip(dev.name)
            dot.setAcceptedMouseButtons(Qt.NoButton)
            self._plate_overlay.append(dot)
        self.reg.set_photo_overlay(shapes)
        n = len(self.detections)
        self.add_btn.setEnabled(n > 0)
        if self.rectified is None:
            self.status.setText("")
        else:
            extra = (" (3D parallax active: green solid = true x, y at H; dashed = apparent H=0 box)"
                     if self.reg.camera is not None else "")
            self.status.setText(f"{n} sample(s) to add, {len(self.devices_panel.devices)} device(s){extra}. Click a box to "
                                "select it (Ctrl + click: several), then Merge or Delete. Positions can be refined "
                                "afterwards in the Samples tab.")

    # -- hand edits ----------------------------------------------------------------
    def add_box(self, u0: float, v0: float, u1: float, v1: float) -> Detection | None:
        """A sample drawn by hand (plate rectangle)."""
        u0, v0, u1, v1 = (round(x / DRAW_STEP) * DRAW_STEP for x in (u0, v0, u1, v1))
        if u1 - u0 < DRAW_STEP or v1 - v0 < DRAW_STEP:
            return None
        d = Detection(u0, v0, u1, v1, (u1 - u0) * (v1 - v0), math.nan, manual=True)
        old = (self.detections, self._row_states())
        self.manual.append(d)
        self._rebuild(*old)
        self._select_row(self.detections.index(d))
        return d

    def _remove(self, parts: list[Detection]) -> None:
        for d in parts:
            self.manual.remove(d)

    def merge_selected(self) -> None:
        rows = self._selected_rows()
        if len(rows) < 2:
            QtWidgets.QMessageBox.information(self, "Merge", "Select the rows (or boxes) of the pieces to merge "
                                              "(Ctrl + click).")
            return
        old = (self.detections, self._row_states())
        parts = [self.detections[r] for r in rows]
        merged = Detection.merged(parts)
        self._remove(parts)
        self.manual.append(merged)
        # the merged box keeps the name of its first piece
        states = list(old[1])
        self._rebuild(old[0] + [merged], states + [states[rows[0]]])
        self._select_row(self.detections.index(merged))

    def delete_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        old = (self.detections, self._row_states())
        self._remove([self.detections[r] for r in rows])
        self._rebuild(*old)

    def undo_edits(self) -> None:
        """Remove all the boxes."""
        old = (self.detections, self._row_states())
        self.manual = []
        self._rebuild(*old)

    def select_at(self, u: float, v: float) -> None:
        """Select the (smallest) box under a click."""
        hits = []
        for r, d in enumerate(self.detections):
            cu0, cv0, cu1, cv1 = self._corrected_rect(r)
            if (cu0 <= u <= cu1 and cv0 <= v <= cv1) or (d.u0 <= u <= d.u1 and d.v0 <= v <= d.v1):
                hits.append(r)
        if not hits:
            self.table.clearSelection()
            return
        row = min(hits, key=lambda r: self.detections[r].size[0] * self.detections[r].size[1])
        if QtWidgets.QApplication.keyboardModifiers() & Qt.ControlModifier:
            self.table.selectionModel().select(self.table.model().index(row, 0),
                                               QtCore.QItemSelectionModel.Toggle | QtCore.QItemSelectionModel.Rows)
        else:
            self._select_row(row)

    def _select_row(self, row: int) -> None:
        self.table.clearSelection()
        self.table.selectRow(row)

    def _on_selection(self) -> None:
        rows = self._selected_rows()
        if len(rows) == 1:  # step 2 shows the selected substrate
            self.devices_panel.select_substrate(self._name(rows[0]))
        self._draw_detections()

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    # -- results table ------------------------------------------------------------
    def _default_names(self, n: int, taken: set) -> list[str]:
        taken = taken | set(self.existing)
        names, i = [], 1
        while len(names) < n:
            if f"S{i}" not in taken:
                names.append(f"S{i}")
            i += 1
        return names

    def _row_states(self) -> list[tuple]:
        """(name, H) of the table rows."""
        return [(self.table.item(row, NAME).text(), self.table.item(row, H_COL).text())
                for row in range(self.table.rowCount())]

    def _fill_table(self, states: list) -> None:
        """Rows for the detections; states[row] (name, H) are kept where given (not None)."""
        self._filling = True
        self.table.setRowCount(len(self.detections))
        names = iter(self._default_names(sum(s is None for s in states), {s[0] for s in states if s}))
        for row, d in enumerate(self.detections):
            name, height = states[row] or (next(names), f"{self.height_box.value():.3f}")
            try:
                h_mm = float(height)
            except ValueError:
                h_mm = self.height_box.value()
            u0, v0, u1, v1 = self._corrected_rect(row, h_mm)
            u, v, length, width = 0.5 * (u0 + u1), 0.5 * (v0 + v1), u1 - u0, v1 - v0
            values = [name, f"{u:.2f}", f"{v:.2f}", f"{length:.2f}", f"{width:.2f}", height, ""]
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
        if item.column() == NAME:
            self._update_substrates()
        if item.column() == H_COL:
            try:
                value = float(item.text())
                ok = 0 <= value <= 20
            except ValueError:
                ok = False
            self._filling = True
            item.setText(f"{value:.3f}" if ok else f"{self.height_box.value():.3f}")
            self._filling = False
            self._refresh_table_coords()
            self._update_substrates()
        self._draw_detections()

    def _name(self, row: int) -> str:
        item = self.table.item(row, NAME)
        return item.text().strip() if item is not None else ""

    def set_height_of_all(self) -> None:
        self._filling = True
        for row in range(self.table.rowCount()):
            self.table.item(row, H_COL).setText(f"{self.height_box.value():.3f}")
        self._filling = False
        self._refresh_table_coords()
        self._update_substrates()
        self._draw_detections()

    # -- devices (step 2) ---------------------------------------------------------
    def _substrates(self) -> list[tuple[str, tuple]]:
        return [(self._name(row), self._corrected_rect(row)) for row in range(len(self.detections))]

    def _update_substrates(self) -> None:
        heights = {self._name(row): self._row_height(row) for row in range(len(self.detections))}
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

    # -- result ------------------------------------------------------------------
    def samples(self) -> list[Sample]:
        """The samples with their devices (names may still clash with existing ones: the editor makes them
        unique). Devices not on a sample are left out."""
        out = []
        for row in range(len(self.detections)):
            h_mm = self._row_height(row)
            u0, v0, u1, v1 = self._corrected_rect(row, h_mm)
            u, v, length, width = 0.5 * (u0 + u1), 0.5 * (v0 + v1), u1 - u0, v1 - v0
            s = Sample(self._name(row), u=round(u, 3), v=round(v, 3), length=round(length, 3),
                       width=round(width, 3), height=h_mm)
            for p in self._devices_of(row):
                dev = Device(p.name)
                dev.set_position(s, round(p.u, 3), round(p.v, 3))
                s.devices.append(dev)
            out.append(s)
        return out

    def replace_existing(self) -> bool:
        return self.replace.isVisible() and self.replace.isChecked()
