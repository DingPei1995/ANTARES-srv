"""Fermi-edge fitting and Fermi-surface correction dialogs extracted from ui.viewers.windows."""

import os

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QPainterPath
from arpes_viewer.ui.common import jobs, placement
from arpes_viewer.ui.common.screen import fits_screen
from arpes_viewer.ui.viewers.functions_menu import FunctionsMenuMixin
from PyQt5.QtWidgets import (QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QFileDialog, QMessageBox,
                              QComboBox, QCheckBox, QDialog, QFormLayout,
                              QDoubleSpinBox, QSpinBox, QDialogButtonBox,
                              QApplication, QLineEdit, QInputDialog, QMenu,
                              QTableWidget, QTableWidgetItem, QHeaderView,
                              QScrollArea, QFrame, QGraphicsPathItem,
                              QTabWidget, QRadioButton, QGroupBox, QStackedWidget,
                              QProgressDialog)

from arpes_viewer.tools.processing.analysis import (arbitrary_cut, fit_feature, fs_correction,
                                                    offset_per_channel)
from arpes_viewer.tools.spectra.fermi import (PARAMETERS, PARAMETER_LABELS, K_B, levels_along,
                                 initial_guess, fermi_edge_model,
                                 fit_fermi_edge, fit_channels, divide_fermi,
                                 measured_channels, plan_channel_fit,
                                 channel_fit_error)
from arpes_viewer.tools.processing.dataops import (truncate, self_normalize, compress,
                                      swap_axes,
                                      ARRAY_AXES, CONSTRUCTOR_AXES,
                                      normalise_presets)
from arpes_viewer.loader.cubecache import CubeCache
from arpes_viewer.loader.scan import CUBE_KINDS, CURVE_KINDS, MOMENTUM_KINDS, energy_slot

from arpes_viewer.ui.viewers.cursorlink import CursorLink
from arpes_viewer.ui.viewers.widgets import (SpatialImageView, FrameImageView, ImagePanel,
                                FrameWindow, KMapData, MemoryData,
                                _SliceControl, ViewOptionsBar, apply_colormap,
                                separator, section_label, scroll_strip,
                                strip_stock_menu, add_button, ButtonRow,
                                DragBox, _menu_action,
                                AXIS_COLORS, COLORMAP_NAMES)

FERMI_FIT_KEY = "fermifit.json"





# --------------------------------------------------------------------------
# Picking points off a picture: the arbitrary cut and the FS correction
# --------------------------------------------------------------------------
def _unit_of(label: str) -> str:
    """The unit in an axis label, e.g. "Angle, deflector (deg)" -> "deg"."""
    if label and "(" in label and label.rstrip().endswith(")"):
        return label[label.rfind("(") + 1:-1]
    return ""


class _PickerDialog(QDialog):
    """Shared plumbing for the two dialogs that collect points off an image.

    Both are **modeless** for the same reason the k-conversion dialog is:
    their whole premise is that the user works on the picture behind them.
    While one is open, left-clicking the image adds a point, the picked
    points are drawn on it, and closing the dialog (however it closes)
    takes the overlays away again.
    """

    def __init__(self, window, view, title: str):
        super().__init__(window)
        self.window_ = window
        self.view = view
        self.setModal(False)
        self.setWindowTitle(title)
        self.finished.connect(lambda *_: self._release())

    def _begin_picking(self):
        self.view.start_point_picking(self.add_point)

    def _release(self):
        try:
            self.view.stop_point_picking()
            self.view.clear_overlays()
        except RuntimeError:        # the window went first
            pass

    def add_point(self, x: float, y: float):
        raise NotImplementedError



def fermi_fit_of(info) -> dict:
    """The Fermi edge fits recorded in ``info`` (a dataset's ``scan.info``,
    or a row's properties), ``{}`` when there are none."""
    import json
    text = (info or {}).get(FERMI_FIT_KEY)
    if not text:
        return {}
    try:
        state = json.loads(str(text))
    except ValueError:
        return {}
    return state if isinstance(state, dict) else {}


class FSCorrectionDialog(_PickerDialog):
    """The Fermi-surface correction, step by step.

    1. **How** the Fermi edge is found: picked by hand on the data viewer,
       or taken from a reference -- a row of the main list whose Fermi edge
       has been fitted with the Fermi edge fit (:data:`FERMI_FIT_KEY`).
    2. *By hand*: the points, clicked on the data viewer where the Fermi
       edge is; then
    3. the polynomial through them, drawn dashed over the data, its order
       and the result's name; *Correct* straightens the data.

    *From a reference* (step 2 of 2): the reference is chosen, and how its
    fit is applied -- **one offset** (the reference's E_F, the whole edge)
    or **channel by channel** (its E_F per channel; the blank borders, and
    the channels it did not fit, cut off). Its fit parameters are read from
    it; nothing is fitted here.
    """

    STEP_METHOD, STEP_POINTS, STEP_REFERENCE, STEP_REVIEW = range(4)
    OFFSET, CHANNELS = "offset", "channels"

    def __init__(self, window, view, angle_label: str, energy_label: str):
        super().__init__(window, view, "Fermi-surface correction")
        self.angle_label = angle_label
        self.energy_label = energy_label
        self.resize(540, 560)

        layout = QVBoxLayout(self)
        self.step_title = QLabel("")
        font = self.step_title.font()
        font.setBold(True)
        self.step_title.setFont(font)
        layout.addWidget(self.step_title)

        self.steps = QStackedWidget()
        self.steps.addWidget(self._method_page())
        self.steps.addWidget(self._points_page())
        self.steps.addWidget(self._reference_page())
        self.steps.addWidget(self._review_page())
        layout.addWidget(self.steps)

        # The points, shared by the steps that show them: clicked by hand on
        # step 2, checked on step 3.
        self.points_box = QGroupBox("Points along the Fermi edge")
        points_layout = QVBoxLayout(self.points_box)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([angle_label, energy_label])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMaximumHeight(190)
        self.table.itemChanged.connect(lambda *_: self._refresh_overlay())
        points_layout.addWidget(self.table)
        row = QHBoxLayout()
        self.remove_button = QPushButton("Remove selected")
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_points)
        row.addWidget(self.remove_button)
        row.addWidget(self.clear_button)
        row.addStretch(1)
        points_layout.addLayout(row)
        layout.addWidget(self.points_box, stretch=1)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QHBoxLayout()
        self.back_button = QPushButton("‹ Back")
        self.back_button.clicked.connect(self.go_back)
        self.next_button = QPushButton("Next ›")
        self.next_button.setDefault(True)
        self.next_button.clicked.connect(self.go_next)
        self.correct_button = QPushButton("Correct")
        self.correct_button.clicked.connect(self._on_accept)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.back_button)
        buttons.addStretch(1)
        buttons.addWidget(self.next_button)
        buttons.addWidget(self.correct_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

        # Clicks on the picture land here, and count only while the points
        # are being picked by hand (see _on_pick).
        self.view.start_point_picking(self._on_pick)
        self.show_step(self.STEP_METHOD)

    # -- the pages -------------------------------------------------------
    def _method_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        intro = QLabel(
            "The correction straightens a Fermi edge that the analyser bends, "
            "or puts it at zero.\n\nHow should the Fermi edge be found?")
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.manual_radio = QRadioButton(
            "By hand: click the Fermi edge on the data viewer")
        self.manual_radio.setToolTip(
            "Click, on this data's own picture, where its Fermi edge is, at "
            "several angles across it; a polynomial through the points is "
            "flattened.")
        self.reference_radio = QRadioButton(
            "From a reference: a cut or map of the main list whose Fermi edge "
            "has been fitted")
        self.reference_radio.setToolTip(
            "Apply the Fermi edge fit of another measurement (gold, or "
            "anything with a clean edge) -- one offset, or channel by "
            "channel. Fit the reference first with the tool panel's Fermi "
            "edge fit.")
        self.manual_radio.setChecked(True)
        box.addWidget(self.manual_radio)
        box.addWidget(self.reference_radio)
        if not self.references():
            self.reference_radio.setEnabled(False)
            self.reference_radio.setToolTip(
                "No other row of the main list has had its Fermi edge fitted: "
                "fit the reference first (tool panel → Fermi edge fit; Fit, "
                "or Fit channel by channel).")
        box.addStretch(1)
        return page

    def _points_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        self.manual_hint = QLabel(
            "Click on the picture in the data viewer where the Fermi edge "
            "is -- at several angles, spread across the whole edge, ends "
            "included. Each click adds a point to the table below; a point "
            "placed badly can be retyped there, or removed.")
        self.manual_hint.setWordWrap(True)
        box.addWidget(self.manual_hint)
        return page

    def _reference_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        hint = QLabel(
            "Choose the reference: a cut or map of the main list whose Fermi "
            "edge has been fitted (tool panel → Fermi edge fit). Its fit is "
            "read from it and applied to this data; the result is on "
            "E - E_F.")
        hint.setWordWrap(True)
        box.addWidget(hint)

        form = QFormLayout()
        self.reference_combo = QComboBox()
        for label, _key, _fits in self.references():
            self.reference_combo.addItem(label)
        form.addRow("Reference", self.reference_combo)
        box.addLayout(form)

        self.offset_radio = QRadioButton(
            "One offset: the whole data shifted by the reference's E_F")
        self.offset_radio.setToolTip(
            "For a reference fitted with Fit (one E_F for the whole edge): "
            "the energy axis is shifted by it, every channel alike.")
        self.channels_radio = QRadioButton(
            "Channel by channel: each channel shifted by the reference's E_F "
            "in that channel")
        self.channels_radio.setToolTip(
            "For a reference fitted with Fit channel by channel: every "
            "channel is put on its own E - E_F. The blank borders, and the "
            "channels the reference did not fit, are cut off.")
        box.addWidget(self.offset_radio)
        box.addWidget(self.channels_radio)
        self.offset_radio.toggled.connect(lambda *_: self._show_reference())
        self.channels_radio.toggled.connect(lambda *_: self._show_reference())

        self.reference_note = QLabel("")
        self.reference_note.setWordWrap(True)
        self.reference_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.reference_note)
        box.addStretch(1)
        self.reference_combo.currentIndexChanged.connect(self._reference_changed)
        return page

    def _review_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        hint = QLabel(
            "The fitted curve is drawn dashed over the data. Check that it "
            "follows the Fermi edge; remove a stray point from the table if "
            "it does not. Then press Correct: every angle column is shifted "
            "to flatten the curve, and the result is added to the main list.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        form = QFormLayout()
        self.order_box = QSpinBox()
        self.order_box.setRange(1, 4)
        self.order_box.setValue(2)
        self.order_box.setToolTip(
            "Polynomial order. 2 (a parabola) is what analyser curvature "
            "normally looks like; an order-n fit needs "
            "at least n+1 points.")
        self.order_box.valueChanged.connect(lambda *_: self._refresh_overlay())
        form.addRow("Fit order", self.order_box)
        self.name_box = QLineEdit(self._default_name())
        form.addRow("Name", self.name_box)
        box.addLayout(form)
        box.addStretch(1)
        return page

    # -- moving between the steps -----------------------------------------
    def method(self) -> str:
        return "reference" if self.reference_radio.isChecked() else "manual"

    def step(self) -> int:
        return self.steps.currentIndex()

    def show_step(self, index: int):
        index = int(index)
        self.steps.setCurrentIndex(index)
        titles = {
            self.STEP_METHOD: "Step 1 — how to find the Fermi edge",
            self.STEP_POINTS: "Step 2 of 3 — click the Fermi edge on the data viewer",
            self.STEP_REFERENCE: "Step 2 of 2 — the reference, and how to apply it",
            self.STEP_REVIEW: "Step 3 of 3 — check the fit and correct",
        }
        self.step_title.setText(titles[index])
        self.points_box.setVisible(index in (self.STEP_POINTS, self.STEP_REVIEW))
        # the count of points and the fit's span: about the points only
        self.note.setVisible(index in (self.STEP_POINTS, self.STEP_REVIEW))
        bar = getattr(self.window_, "statusBar", None)
        message = {
            self.STEP_METHOD: "Fermi-surface correction: choose how the Fermi "
                              "edge is found.",
            self.STEP_POINTS: "Click on the picture where the Fermi edge is, "
                              "at several angles across it.",
            self.STEP_REFERENCE: "Choose the reference, and one offset or "
                                 "channel by channel.",
            self.STEP_REVIEW: "Check the fitted curve, then press Correct.",
        }[index]
        if callable(bar):
            bar().showMessage(message)
        if index == self.STEP_REFERENCE:
            self._reference_changed()
        else:
            self._refresh_overlay()
        self._update_buttons()
        if index == self.STEP_POINTS:
            # the picture is where the work is now
            self.window_.raise_()
            self.raise_()

    def go_next(self):
        index = self.step()
        if index == self.STEP_METHOD:
            self.show_step(self.STEP_POINTS if self.method() == "manual"
                           else self.STEP_REFERENCE)
        elif index == self.STEP_POINTS:
            if len(self.points()) >= 2:
                self.show_step(self.STEP_REVIEW)
        return self.step()

    def go_back(self):
        index = self.step()
        if index in (self.STEP_POINTS, self.STEP_REFERENCE):
            # Back to the choice: whatever was picked or drawn for this way
            # goes, so the other way starts on a clean picture.
            self.clear_points()
            self.view.show_overlay_path(None, None)
            self.show_step(self.STEP_METHOD)
        elif index == self.STEP_REVIEW:
            self.show_step(self.STEP_POINTS)
        return self.step()

    def _update_buttons(self):
        index = self.step()
        final = index in (self.STEP_REVIEW, self.STEP_REFERENCE)
        self.back_button.setEnabled(index != self.STEP_METHOD)
        self.next_button.setVisible(not final)
        self.correct_button.setVisible(final)
        self.correct_button.setDefault(final)
        self.next_button.setDefault(not final)
        if index == self.STEP_POINTS:
            self.next_button.setEnabled(len(self.points()) >= 2)
        else:
            self.next_button.setEnabled(True)
        if index == self.STEP_REFERENCE:
            self.correct_button.setEnabled(self.reference_choice() is not None)
        else:
            self.correct_button.setEnabled(True)

    def _on_pick(self, x: float, y: float):
        """A click on the picture: a point, while picking by hand."""
        if self.method() == "manual" and self.step() in (self.STEP_POINTS,
                                                          self.STEP_REVIEW):
            self.add_point(x, y)

    def _default_name(self) -> str:
        base = f"{self.window_.filename} [FS corr]"
        taken = set(self.window_.existing_names()) if hasattr(self.window_, "existing_names") else set()
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    # -- points ----------------------------------------------------------
    def add_point(self, x: float, y: float):
        row = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(row)
        for column, value in enumerate((x, y)):
            self.table.setItem(row, column, QTableWidgetItem(f"{value:.5g}"))
        self.table.blockSignals(False)
        self._refresh_overlay()

    def points(self):
        out = []
        for row in range(self.table.rowCount()):
            try:
                x = float(self.table.item(row, 0).text())
                y = float(self.table.item(row, 1).text())
            except (AttributeError, ValueError):
                continue
            out.append((x, y))
        return out

    def remove_selected(self):
        rows = sorted({item.row() for item in self.table.selectedItems()}, reverse=True)
        self.table.blockSignals(True)
        for row in rows:
            self.table.removeRow(row)
        self.table.blockSignals(False)
        self._refresh_overlay()

    def clear_points(self):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        self._refresh_overlay()

    # -- the reference ---------------------------------------------------
    def _own_key(self):
        return getattr(self.window_, "_row_key", None)

    def references(self):
        """``(label, row key, fits)`` of the rows of the main list whose
        Fermi edge has been fitted -- this data's own row left out."""
        if getattr(self, "_references", None) is None:
            source = getattr(self.window_, "_fermi_references", None)
            listed = source() if callable(source) else []
            own = self._own_key()
            self._references = [(label, key, fits) for label, key, fits in listed
                                if own is None or key != own]
        return self._references

    def _reference_changed(self, *_):
        """Another reference: offer the ways it was fitted, then show it."""
        entries = self.references()
        index = self.reference_combo.currentIndex()
        fits = entries[index][2] if 0 <= index < len(entries) else {}
        has_edge, has_channels = bool(fits.get("edge")), bool(fits.get("channels"))
        self.offset_radio.setEnabled(has_edge)
        self.channels_radio.setEnabled(has_channels)
        for radio, available in ((self.offset_radio, has_edge),
                                 (self.channels_radio, has_channels)):
            if radio.isChecked() and not available:
                radio.setAutoExclusive(False)
                radio.setChecked(False)
                radio.setAutoExclusive(True)
        if not (self.offset_radio.isChecked() or self.channels_radio.isChecked()):
            if has_channels:
                self.channels_radio.setChecked(True)
            elif has_edge:
                self.offset_radio.setChecked(True)
        self._show_reference()

    def reference_choice(self):
        """``{"key", "label", "mode", "fits"}`` -- the reference chosen and
        how to apply it -- or None when there is none to apply."""
        entries = self.references()
        index = self.reference_combo.currentIndex()
        if not (0 <= index < len(entries)):
            return None
        label, key, fits = entries[index]
        if self.channels_radio.isChecked() and fits.get("channels"):
            mode = self.CHANNELS
        elif self.offset_radio.isChecked() and fits.get("edge"):
            mode = self.OFFSET
        else:
            return None
        return {"key": key, "label": label.split("   [")[0], "mode": mode,
                "fits": fits}

    def _show_reference(self):
        """The reference's fit parameters, and its Fermi edge drawn on this
        data so it can be checked against the edge seen here."""
        choice = self.reference_choice()
        self.view.show_picked_points([], [])
        if choice is None:
            self.view.show_overlay_path(None, None)
            self.reference_note.setText(
                "Choose a reference, and how its fit is applied.")
            self._update_buttons()
            return
        fits = choice["fits"]
        lines = []
        edge = fits.get("edge")
        if edge:
            lines.append(
                f"Whole edge: E_F = {edge['ef']:.6g} eV"
                + (f" ± {edge['ef_err']:.2g}" if np.isfinite(edge.get("ef_err", np.nan))
                   else "")
                + f", resolution {edge.get('resolution', float('nan')) * 1000:.3g} meV, "
                  f"T = {edge.get('temperature', float('nan')):.4g} K.")
        channels = fits.get("channels")
        if channels:
            angles = np.asarray(channels["angle"], dtype=float)
            levels = np.asarray(channels["ef"], dtype=float)
            lines.append(
                f"Channel by channel: {angles.size} channels, "
                f"{angles.min():.4g} to {angles.max():.4g} "
                f"({channels.get('angle_label') or 'angle'}); E_F "
                f"{levels.min():.6g} to {levels.max():.6g} eV.")
        axis = np.asarray(self.window_.fs_angle_axis(), dtype=float)
        if choice["mode"] == self.CHANNELS:
            angles = np.asarray(channels["angle"], dtype=float)
            levels = np.asarray(channels["ef"], dtype=float)
            order = np.argsort(angles)
            self.view.show_overlay_path(angles[order], levels[order], dashed=True)
            inside = (axis >= angles.min()) & (axis <= angles.max())
            lines.append(
                f"Applied: every channel on its own E - E_F; {int(inside.sum())} "
                f"of this data's {axis.size} channels lie inside the reference's "
                f"fitted ones and are kept -- the rest (blank borders "
                f"included) are cut off.")
        else:
            ef = float(edge["ef"])
            self.view.show_overlay_path([float(axis.min()), float(axis.max())],
                                        [ef, ef], dashed=True)
            lines.append(f"Applied: the energy axis shifted by {ef:.6g} eV.")
        self.reference_note.setText("\n".join(lines))
        self._update_buttons()

    def coefficients(self):
        order = self.order_box.value()
        pts = self.points()
        if len(pts) < order + 1:
            return None
        return fit_feature(pts, order=order)

    def _refresh_overlay(self, *_):
        if self.step() == self.STEP_REFERENCE:
            return
        pts = self.points()
        self.view.show_picked_points([p[0] for p in pts], [p[1] for p in pts])
        coeffs = self.coefficients()
        if hasattr(self, "next_button"):
            self._update_buttons()
        if coeffs is None:
            self.view.show_overlay_path(None, None)
            need = self.order_box.value() + 1
            self.note.setText(f"{len(pts)} point(s); an order-{self.order_box.value()} "
                              f"fit needs {need}.")
            return
        axis = np.asarray(self.window_.fs_angle_axis(), dtype=float)
        xs = np.linspace(float(axis.min()), float(axis.max()), 200)
        self.view.show_overlay_path(xs, np.polyval(coeffs, xs), dashed=True)
        fitted = np.polyval(coeffs, axis)
        span = float(np.max(fitted) - np.min(fitted))
        self.note.setText(
            f"{len(pts)} points fitted; the Fermi edge spans {span:.4g} "
            f"{_unit_of(self.energy_label) or 'eV'} and will be flattened.")

    def _on_accept(self):
        if self.method() == "reference":
            if self.reference_choice() is None:
                QMessageBox.warning(self, "Fermi-surface correction",
                                    "Choose a reference, and how its fit is "
                                    "applied.")
                return
            self.accept()
            return
        if self.coefficients() is None:
            QMessageBox.warning(self, "Fermi-surface correction",
                                f"An order-{self.order_box.value()} fit needs at least "
                                f"{self.order_box.value() + 1} points.")
            return
        self.accept()


# --------------------------------------------------------------------------
# Fermi-edge fitting
# --------------------------------------------------------------------------
def reference_frame(data):
    """An (angle, energy) frame and its axes from a dataset, for fitting the
    edge channel by channel.

    A cut is already that; a map is summed over the deflector, because the
    curvature being measured is the analyser's along its slit and every
    deflector position sees the same one.
    """
    scan = data.scan
    if data.kind == "cut":
        return (np.asarray(scan.x, dtype=float), np.asarray(scan.y, dtype=float),
                np.asarray(scan.value, dtype=float),
                scan.labels.get("x", "angle"), scan.labels.get("y", "E"))
    if data.kind in CUBE_KINDS:
        cube = np.asarray(scan.value, dtype=float)
        return (np.asarray(scan.k, dtype=float), np.asarray(scan.z, dtype=float),
                np.nansum(cube, axis=0),
                scan.labels.get("k", "angle"), scan.labels.get("z", "E"))
    raise ValueError(f"{data.kind} has no angle-vs-energy frame to fit")


def metadata_temperature(data, default: float = 30.0) -> float:
    """The sample temperature the file recorded, for holding T at.

    The fields are named differently from one beamline version to the next,
    so anything that looks like a sample temperature in kelvin is accepted;
    a reading far outside a cryostat's range is ignored rather than fitted
    from, since a wrong temperature quietly becomes a wrong resolution.
    """
    info = dict(getattr(data.scan, "info", {}) or {})
    info.update(getattr(data.scan, "fourd_info", {}) or {})
    for key, value in info.items():
        name = str(key).lower()
        if "temp" not in name or "setpoint" in name:
            continue
        try:
            number = float(np.asarray(value).reshape(-1)[0])
        except (TypeError, ValueError, IndexError):
            continue
        if 1.0 <= number <= 1000.0:
            return number
    return float(default)


# --------------------------------------------------------------------------
# k conversion for a single Cut
# --------------------------------------------------------------------------
def cut_deflector_angle(data, default: float = 0.0) -> float:
    """The deflector position a cut was taken at, as the file recorded it.

    Half the geometry a cut's k conversion needs comes for free: the file
    knows which deflector position this was, even though the axis was
    dropped when the single-position scan became a plain 2-D cut. The other
    half -- where Gamma is -- cannot come from the file, because where
    normal emission sits is a beamline convention, not a measurement.
    """
    info = dict(getattr(data.scan, "info", {}) or {})
    for key in ("DeflectorAngle_deg", "kcut.deflector_deg"):
        if key in info:
            try:
                return float(np.asarray(info[key]).reshape(-1)[0])
            except (TypeError, ValueError, IndexError):
                pass
    return float(default)


def subtracted_fermi_level(data) -> float:
    """The kinetic energy that "Offset energy axis" moved to zero, or 0.

    A dataset shifted to E - E_F no longer has kinetic energies on its
    axis, which is what a k conversion needs; the shift is recorded, so the
    conversion can add it back by default instead of failing on negative
    energies.
    """
    info = getattr(getattr(data, "scan", None), "info", {}) or {}
    try:
        value = float(np.asarray(info.get("fitEF.ef_subtracted", 0.0)).reshape(-1)[0])
    except (TypeError, ValueError, IndexError):
        return 0.0
    return value if np.isfinite(value) else 0.0


class EnergyReferenceRows:
    """The energy rows of the two k-conversion dialogs: an optional output
    on E - E_F, then an optional energy offset.

    The offset used to be a bare box under the angles, and was often read
    as "type E_F here" -- which, added to a kinetic axis, shifts every k.
    It is now behind a tick box, off by default (the axis is used as it
    is); only a dataset already shifted to E - E_F has it ticked, with its
    E_F filled in, because without kinetic energies there is no momentum.
    Putting the result on E - E_F is the separate row above it, with its
    own E_F: that changes only the output's energy axis, never k.
    """

    def __init__(self, form, data, energy_axis, on_change=None):
        self.shifted = subtracted_fermi_level(data)
        energy = np.asarray(energy_axis, dtype=float)
        guess = float(np.nanmax(energy)) if energy.size else 0.0

        self.ef_check = QCheckBox("Energy axis as E − E_F")
        self.ef_check.setChecked(False)
        self.ef_box = QDoubleSpinBox()
        self.ef_box.setDecimals(4)
        self.ef_box.setRange(-10000.0, 10000.0)
        self.ef_box.setSingleStep(0.01)
        self.ef_box.setValue(guess)
        self.ef_box.setToolTip(
            "Where E_F is on this dataset's energy axis (as the viewer shows "
            "it, before any offset below). The result's energy axis becomes "
            "E − E_F; the momenta do not change.")
        self.ef_check.setToolTip(
            "Ticked: the converted dataset's energy axis is E − E_F, with "
            "E_F the value typed beside it. Off: it keeps this dataset's own "
            "energy axis.")
        ef_row = QWidget()
        ef_layout = QHBoxLayout(ef_row)
        ef_layout.setContentsMargins(0, 0, 0, 0)
        ef_layout.addWidget(self.ef_check)
        ef_layout.addWidget(QLabel("E_F (eV)"))
        ef_layout.addWidget(self.ef_box, stretch=1)
        form.addRow("Output energy", ef_row)

        self.offset_check = QCheckBox("Energy offset (eV)")
        self.offset_check.setToolTip(
            "Off (the default): the energy axis is used as it is, as kinetic "
            "energy. Tick only when the axis is NOT a true kinetic energy; "
            "the value is added to it before converting. This is not the "
            "Fermi level -- for an output on E − E_F use the row above.")
        self.energy_offset_box = QDoubleSpinBox()
        self.energy_offset_box.setDecimals(4)
        self.energy_offset_box.setRange(-10000.0, 10000.0)
        self.energy_offset_box.setSingleStep(0.1)
        self.energy_offset_box.setToolTip(
            "Added to the kinetic energy before converting, for when the axis "
            "is not already a true kinetic energy.")
        form.addRow(self.offset_check, self.energy_offset_box)

        if self.shifted:
            # A dataset shifted to E - E_F: add E_F back, or every energy at
            # or below the Fermi level would have no momentum at all. Its
            # output is already on E - E_F.
            self.offset_check.setChecked(True)
            self.energy_offset_box.setValue(self.shifted)
            self.energy_offset_box.setToolTip(
                self.energy_offset_box.toolTip() +
                f"\n\nThis energy axis is E − E_F; E_F = {self.shifted:.4f} eV "
                f"is filled in so the conversion uses kinetic energies.")
            self.ef_check.setEnabled(False)
            self.ef_box.setEnabled(False)
            self.ef_check.setToolTip("The energy axis is already E − E_F, "
                                     "and the result keeps it.")
        self._update()
        self.offset_check.toggled.connect(self._update)
        self.ef_check.toggled.connect(self._update)
        if on_change is not None:
            self.offset_check.toggled.connect(on_change)
            self.energy_offset_box.valueChanged.connect(on_change)

    def _update(self, *_):
        self.energy_offset_box.setEnabled(self.offset_check.isChecked())
        self.ef_box.setEnabled(self.ef_check.isChecked() and not self.shifted)

    def offset(self) -> float:
        """The offset the conversion adds to the energy axis."""
        return (float(self.energy_offset_box.value())
                if self.offset_check.isChecked() else 0.0)

    def fermi_level(self):
        """E_F on the dataset's own energy axis for an E - E_F output, or
        None to keep the axis."""
        if self.shifted or not self.ef_check.isChecked():
            return None
        return float(self.ef_box.value())


#: settings key of the E - E_F output; not a conversion argument
OUTPUT_EF_KEY = "output_fermi_level_eV"



@fits_screen
class FermiFitDialog(_PickerDialog):
    """Fit the Fermi edge of the cut on screen.

    The EDC is the cut summed over an angle range, and the fit runs over an
    energy range: both are the selection box on the image, so the region can
    be dragged there or typed here, whichever is quicker.

    The temperature is **held** by default at what the file recorded. On a
    single edge the temperature and the resolution are not separable -- the
    measured width is sqrt((3.53kT)^2 + FWHM^2) -- so fitting both gives two
    numbers that mean nothing apart. Unticking "hold" is allowed, and the
    summary then prints their correlation, which is how you can tell.

    The two rarely-needed operations live in "Advanced" at the bottom:
    dividing the Fermi cut-off out (superconducting gaps, mostly) and
    fitting the edge channel by channel.
    """

    def __init__(self, window):
        super().__init__(window, window.view, "Fermi level fitting")
        self.window_ = window
        self.fit_result = None
        self.channel_fit = None     # (angles, ef, ok) of the last channel fit
        #: On a map's slit-cut window the fit is of the cut on screen, which
        #: the window's slider moves along the map's first axis; the energy
        #: axis can then be offset by one E_F or by one fitted per cut.
        self.slices = (getattr(window, "which", None) == "slit"
                       and hasattr(window, "cut_position"))
        self.per_cut = False
        self.cut_fits = []          # [{"position", "indices", "ef", "error"}]
        self._load_frame()

        # Left: everything that is set; right: what the fit gives.
        outer = QHBoxLayout(self)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        # wide enough for every number of the table in full
        left.setMinimumWidth(560)
        outer.addWidget(left, stretch=3)
        right = QWidget()
        result_column = QVBoxLayout(right)
        result_column.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(right, stretch=2)
        if self.slices:
            intro = QLabel(
                "The EDC is the slit cut on screen summed over an angle range; "
                "the fit runs over an energy range. Drag the selection box on "
                "the image or type the numbers here -- they follow each other. "
                f"Move the cut with its slider ({window.contour.defl_label}) "
                f"to fit another one.")
        else:
            intro = QLabel(
                "The EDC is this cut summed over an angle range; the fit runs over "
                "an energy range. Drag the selection box on the image or type the "
                "numbers here -- they follow each other.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # -- the region -----------------------------------------------------
        region = QFormLayout()
        self.angle_from, self.angle_to = self._range_boxes(self._angle_axis)
        self.energy_from, self.energy_to = self._range_boxes(self._energy_axis)
        region.addRow(f"Integrate {self._angle_label}", self._pair(self.angle_from,
                                                                   self.angle_to))
        region.addRow(f"Fit window {self._energy_label}",
                      self._pair(self.energy_from, self.energy_to))
        self.box_button = QPushButton("Show the selection box")
        self.box_button.setCheckable(True)
        self.box_button.setToolTip(
            "Put the box on the image; its horizontal extent is the angle range "
            "and its vertical extent the energy window.")
        self.box_button.toggled.connect(self._toggle_box)
        region.addRow("", self.box_button)
        layout.addLayout(region)

        # -- parameters -----------------------------------------------------
        self.table = QTableWidget(len(PARAMETERS), 3)
        self.table.setHorizontalHeaderLabels(["Value", "Hold", "Uncertainty"])
        self.table.setVerticalHeaderLabels([PARAMETER_LABELS[p] for p in PARAMETERS])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 46)
        self.table.verticalHeader().setDefaultSectionSize(26)
        # Tall enough for all seven rows: a table showing two of them and a
        # scrollbar hides half the model from the person judging the fit.
        self.table.setMinimumHeight(7 * 26 + 30)
        self.table.setMaximumHeight(7 * 26 + 34)
        self.value_boxes, self.hold_boxes, self.error_labels = {}, {}, {}
        for row, name in enumerate(PARAMETERS):
            box = QDoubleSpinBox()
            box.setDecimals(6)
            box.setRange(-1e9, 1e9)
            box.setButtonSymbols(QDoubleSpinBox.NoButtons)
            self.table.setCellWidget(row, 0, box)
            self.value_boxes[name] = box

            hold = QCheckBox()
            hold.setChecked(name == "temperature")
            holder = QWidget()
            hbox = QHBoxLayout(holder)
            hbox.setContentsMargins(0, 0, 0, 0)
            hbox.addStretch(1)
            hbox.addWidget(hold)
            hbox.addStretch(1)
            self.table.setCellWidget(row, 1, holder)
            self.hold_boxes[name] = hold

            label = QLabel("")
            label.setAlignment(Qt.AlignCenter)
            self.table.setCellWidget(row, 2, label)
            self.error_labels[name] = label
        self.hold_boxes["temperature"].setToolTip(
            "Held by default: on one edge the temperature cannot be told apart "
            "from the resolution. Untick it only if the resolution is known "
            "independently -- the summary will print their correlation.")
        layout.addWidget(self.table)

        # -- one E_F: fit it, and offset by it -------------------------------
        row = QHBoxLayout()
        self.estimate_button = QPushButton("Estimate")
        self.estimate_button.setToolTip("Read starting values off the data.")
        self.estimate_button.clicked.connect(self.estimate)
        self.fit_button = QPushButton("Fit")
        self.fit_button.clicked.connect(self.run_fit)
        # Next to Fit, because it is what you press straight afterwards: the
        # fit and the thing the fit is for belong on one row.
        self.offset_button = QPushButton("Offset energy axis")
        self.offset_button.setToolTip(
            "List a copy of this dataset with the energy axis shifted so the "
            "fitted E_F sits at zero.")
        # Through a lambda: clicked() would pass its `checked` flag as
        # whole_map.
        self.offset_button.clicked.connect(lambda: self.offset_energy_axis())
        self.offset_button.setEnabled(False)
        row.addWidget(self.estimate_button)
        row.addWidget(self.fit_button)
        row.addWidget(self.offset_button)
        row.addStretch(1)
        layout.addLayout(row)

        # -- E_F channel by channel: fit it, and offset by it -----------------
        row = QHBoxLayout()
        self.channels_button = QPushButton("Fit channel by channel")
        self.channels_button.setToolTip(
            "Fit the edge across the detector, channel by channel, over the "
            "fit window, and draw E_F against angle on the cut. First the "
            "EDC summed over the selection box is fitted (the seed), and "
            "how many channels each fit has to sum is measured on the data "
            "and proposed, to accept or change. Blank channels at the two "
            "ends of the cut are cut off, not fitted.")
        self.channels_button.clicked.connect(lambda: self.fit_by_channel())
        self.offset_channels_button = QPushButton("Offset channel by channel")
        self.offset_channels_button.setToolTip(
            "List a copy with every channel on its own E - E_F, from the "
            "channel-by-channel fit (a map: the whole map, along the slit). "
            "The blank borders are cut off.")
        self.offset_channels_button.clicked.connect(lambda: self.offset_channels())
        self.offset_channels_button.setEnabled(False)
        row.addWidget(self.channels_button)
        row.addWidget(self.offset_channels_button)
        row.addStretch(1)
        layout.addLayout(row)

        # -- the fit's picture and summary, on the right ----------------------
        self.plot = pg.PlotWidget()
        self.plot.setMinimumSize(300, 260)
        self.plot.setLabel("bottom", self._energy_label)
        self.plot.setLabel("left", "counts")
        strip_stock_menu(self.plot.getPlotItem())
        # Always the whole fit: no wheel zoom, no drag, no "A" button.
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.getPlotItem().setMenuEnabled(False)
        self.plot.getPlotItem().getViewBox().enableAutoRange()
        self.data_curve = self.plot.plot(pen=pg.mkPen("#1f6f8b", width=2), name="EDC")
        self.model_curve = self.plot.plot(pen=pg.mkPen("#bd4921", width=2))
        self.ef_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#2f7a3f", width=2,
                                                              style=Qt.DashLine))
        self.ef_line.setVisible(False)
        self.plot.addItem(self.ef_line, ignoreBounds=True)
        result_column.addWidget(self.plot, stretch=1)

        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        result_column.addWidget(self.summary)

        # -- rarely needed --------------------------------------------------
        advanced = QGroupBox("Advanced -- superconducting gaps and reference samples")
        advanced.setCheckable(True)
        advanced.setChecked(False)
        adv = QFormLayout(advanced)
        self.cutoff_box = QDoubleSpinBox()
        self.cutoff_box.setRange(0.5, 20.0)
        self.cutoff_box.setValue(4.0)
        self.cutoff_box.setSingleStep(0.5)
        self.cutoff_box.setToolTip(
            "Everything above E_F + this many kT becomes missing: the divisor "
            "there is a small number known only to the noise.")
        self.divide_button = QPushButton("Divide the Fermi cut-off out")
        self.divide_button.setToolTip(
            "Divide by the resolution-broadened Fermi function only -- not by "
            "the fitted density of states, and with the background taken out "
            "first so it is not inflated near E_F.")
        self.divide_button.clicked.connect(self.divide_out)
        adv.addRow("Cut off above (kT)", self.cutoff_box)
        adv.addRow("", self.divide_button)
        layout.addWidget(advanced)
        layout.addStretch(1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        layout.addLayout(actions)

        self.cuts_panel = self._cuts_panel()
        self.cuts_panel.setVisible(False)
        outer.addWidget(self.cuts_panel)
        self.resize(1040, 620)

        for box in (self.angle_from, self.angle_to, self.energy_from, self.energy_to):
            box.valueChanged.connect(self._on_range_typed)
        window.view.selectionChanged.connect(self._on_box_moved)
        if self.slices:
            window.control.changed.connect(self._cut_moved)
        self.value_boxes["temperature"].setValue(metadata_temperature(window.data))
        self.estimate()

    def _load_frame(self):
        self._angle_axis, self._energy_axis, self._frame, \
            self._angle_label, self._energy_label = self.window_.fermi_frame()

    # -- a map: one cut after another ----------------------------------------
    def _cuts_panel(self):
        """The fitted cuts, beside the fit once the user has chosen to fit
        the map cut by cut: where each was, its E_F (editable), and the line
        the slices in between will be shifted by."""
        panel = QGroupBox("Fitted cuts")
        panel.setMinimumWidth(330)
        box = QVBoxLayout(panel)
        self.cuts_note = QLabel(
            "Move the cut with the slit cut's slider and press Fit: each fit is "
            "added here (a second fit at the same place replaces the first). "
            "E_F can be edited. Slices between fitted cuts are shifted by a "
            "straight line between their neighbours; beyond the first and "
            "the last, by the nearest fit.")
        self.cuts_note.setWordWrap(True)
        box.addWidget(self.cuts_note)
        self.cuts_table = QTableWidget(0, 3)
        self.cuts_table.setHorizontalHeaderLabels(
            [self.window_.contour.defl_label.split(" (")[0] if self.slices
             else "position", "E_F (eV)", "±"])
        self.cuts_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cuts_table.verticalHeader().setVisible(False)
        self.cuts_table.itemChanged.connect(self._cut_fit_edited)
        box.addWidget(self.cuts_table, stretch=1)
        self.cuts_plot = pg.PlotWidget()
        self.cuts_plot.setMinimumHeight(170)
        self.cuts_plot.setLabel("left", "E_F (eV)")
        if self.slices:
            self.cuts_plot.setLabel("bottom", self.window_.contour.defl_label)
        strip_stock_menu(self.cuts_plot.getPlotItem())
        self.cuts_line = self.cuts_plot.plot(pen=pg.mkPen("#0d7377", width=2))
        self.cuts_points = self.cuts_plot.plot(
            pen=None, symbol="o", symbolSize=7, symbolBrush="#bd4921",
            symbolPen=None)
        box.addWidget(self.cuts_plot)
        row = QHBoxLayout()
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self._remove_cut_fits)
        self.apply_cuts_button = QPushButton("Offset energy axis by these fits")
        self.apply_cuts_button.setToolTip(
            "List a copy of the map with every slice shifted by its own E_F, "
            "from these fits, so all of them have E_F at zero.")
        self.apply_cuts_button.clicked.connect(lambda: self.apply_cut_fits())
        row.addWidget(remove)
        row.addStretch(1)
        row.addWidget(self.apply_cuts_button)
        box.addLayout(row)
        return panel

    def _cut_moved(self):
        """The slit cut's slider moved: a different cut to fit."""
        self._load_frame()
        self.fit_result = None
        self.offset_button.setEnabled(False)
        self.ef_line.setVisible(False)
        self.refresh_edc()
        position, _ = self.window_.cut_position()
        self.summary.setText(f"The cut is now at {position:.5g}. Press Fit.")

    def start_per_cut(self):
        """Fit the map cut by cut from here on, starting with this fit."""
        self.per_cut = True
        self.offset_button.setVisible(False)
        self.cuts_panel.setVisible(True)
        self.resize(max(self.width(), 900), self.height())
        if self.fit_result is not None:
            self._record_fit()
        self.summary.setText(
            "Fitting cut by cut. Move the slit cut's slider, press Fit, and "
            "repeat; then “Offset energy axis by these fits”.")

    def _record_fit(self):
        position, indices = self.window_.cut_position()
        result = self.fit_result
        entry = {"position": position, "indices": np.asarray(indices),
                 "ef": float(result.values["ef"]),
                 "error": float(result.errors.get("ef", float("nan")))}
        self.cut_fits = [e for e in self.cut_fits
                         if abs(e["position"] - position) > 1e-12]
        self.cut_fits.append(entry)
        self.cut_fits.sort(key=lambda e: e["position"])
        self._show_cut_fits()

    def _show_cut_fits(self):
        table = self.cuts_table
        table.blockSignals(True)
        table.setRowCount(len(self.cut_fits))
        for row, entry in enumerate(self.cut_fits):
            cells = (f"{entry['position']:.5g}", f"{entry['ef']:.6g}",
                     "" if not np.isfinite(entry["error"]) else f"{entry['error']:.2g}")
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if column != 1:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(row, column, item)
        table.blockSignals(False)
        positions = [e["position"] for e in self.cut_fits]
        levels = [e["ef"] for e in self.cut_fits]
        self.cuts_points.setData(positions, levels)
        if self.cut_fits and self.slices:
            axis = np.asarray(self.window_.sum_axis, dtype=float)
            self.cuts_line.setData(axis, levels_along(axis, positions, levels))
        else:
            self.cuts_line.setData([], [])
        self.apply_cuts_button.setEnabled(bool(self.cut_fits))

    def _cut_fit_edited(self, item):
        if item.column() != 1 or not 0 <= item.row() < len(self.cut_fits):
            return
        try:
            self.cut_fits[item.row()]["ef"] = float(item.text())
            self.cut_fits[item.row()]["error"] = float("nan")   # typed, not fitted
        except ValueError:
            pass
        self._show_cut_fits()

    def _remove_cut_fits(self):
        rows = sorted({index.row() for index in self.cuts_table.selectedIndexes()},
                      reverse=True)
        for row in rows:
            if 0 <= row < len(self.cut_fits):
                del self.cut_fits[row]
        self._show_cut_fits()

    def apply_cut_fits(self):
        """Shift every slice of the map by its own E_F: the fitted cuts',
        and between them a straight line."""
        if not self.cut_fits:
            return None
        axis = np.asarray(self.window_.sum_axis, dtype=float)
        positions = [e["position"] for e in self.cut_fits]
        levels = levels_along(axis, positions, [e["ef"] for e in self.cut_fits])
        info = {"cuts_fitted": len(self.cut_fits),
                "fitted_at": ", ".join(f"{p:.6g}" for p in positions),
                "fitted_ef": ", ".join(f"{e['ef']:.6g}" for e in self.cut_fits),
                "between_fits": "linear interpolation; held beyond the ends"}
        try:
            return self.window_.offset_energy_per_slice(levels, info)
        except ValueError as exc:
            QMessageBox.warning(self, "Offset energy axis", str(exc))
            return None

    # -- small builders ---------------------------------------------------
    @staticmethod
    def _pair(first, second):
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(first)
        box.addWidget(QLabel("to"))
        box.addWidget(second)
        box.addStretch(1)
        return holder

    @staticmethod
    def _range_boxes(axis):
        lo, hi = float(np.min(axis)), float(np.max(axis))
        boxes = []
        for value in (lo, hi):
            box = QDoubleSpinBox()
            box.setDecimals(4)
            box.setRange(lo, hi)
            box.setValue(value)
            box.setKeyboardTracking(False)
            box.setButtonSymbols(QDoubleSpinBox.NoButtons)
            box.setMaximumWidth(96)
            boxes.append(box)
        return boxes

    # -- the region and the EDC -------------------------------------------
    def _toggle_box(self, on: bool):
        view = self.window_.view
        view.set_selection_visible(bool(on))
        if on:
            view.set_selection_corners(self.angle_from.value(), self.energy_from.value(),
                                       self.angle_to.value(), self.energy_to.value())
        self.box_button.setText("Hide the selection box" if on
                                else "Show the selection box")

    def _on_box_moved(self):
        corners = self.window_.view.selection_corners()
        if corners is None:
            return
        x0, y0, x1, y1 = corners
        for box, value in ((self.angle_from, x0), (self.angle_to, x1),
                           (self.energy_from, y0), (self.energy_to, y1)):
            box.blockSignals(True)
            box.setValue(float(np.clip(value, box.minimum(), box.maximum())))
            box.blockSignals(False)
        self.refresh_edc()

    def _on_range_typed(self, *_):
        if self.box_button.isChecked():
            self.window_.view.set_selection_corners(
                self.angle_from.value(), self.energy_from.value(),
                self.angle_to.value(), self.energy_to.value())
        self.refresh_edc()

    def edc(self):
        """(energy, intensity) for the angle range on screen."""
        lo, hi = sorted((self.angle_from.value(), self.angle_to.value()))
        inside = (self._angle_axis >= lo) & (self._angle_axis <= hi)
        if not inside.any():
            inside = np.zeros_like(self._angle_axis, dtype=bool)
            inside[int(np.argmin(np.abs(self._angle_axis - lo)))] = True
        return self._energy_axis, np.nansum(self._frame[inside], axis=0)

    def window_range(self):
        lo, hi = sorted((self.energy_from.value(), self.energy_to.value()))
        return (lo, hi)

    def windowed_edc(self):
        """The part of the EDC the fit actually sees -- what the plot shows.

        Drawing the whole energy axis would put the edge in a corner and let
        the intensity scale be set by data nobody is fitting; restricted to
        the window, the edge fills the panel and the residual is visible.
        """
        energy, intensity = self.edc()
        lo, hi = self.window_range()
        inside = (energy >= lo) & (energy <= hi)
        if inside.sum() < 2:
            return energy, intensity
        return energy[inside], intensity[inside]

    def refresh_edc(self):
        energy, intensity = self.windowed_edc()
        self.data_curve.setData(energy, intensity)
        if self.fit_result is not None:
            self.model_curve.setData(energy, self.fit_result.model(energy))
        else:
            self.model_curve.setData([], [])
        self._view_all()

    def _view_all(self):
        """The fit's plot always shows all of it (it has no zoom)."""
        self.plot.getPlotItem().getViewBox().autoRange(padding=0.02)

    # -- fitting ----------------------------------------------------------
    def parameters(self) -> dict:
        return {name: box.value() for name, box in self.value_boxes.items()}

    def held(self) -> tuple:
        return tuple(name for name, box in self.hold_boxes.items() if box.isChecked())

    def _show_values(self, values: dict, errors: dict = None):
        for name, box in self.value_boxes.items():
            box.blockSignals(True)
            box.setValue(float(values[name]))
            box.blockSignals(False)
            error = (errors or {}).get(name)
            self.error_labels[name].setText(
                "" if error is None or not np.isfinite(error)
                else ("held" if name in self.held() and error == 0 else f"± {error:.4g}"))

    def estimate(self):
        """Starting values read off the data."""
        energy, intensity = self.edc()
        lo, hi = self.window_range()
        inside = (energy >= lo) & (energy <= hi)
        try:
            guess = initial_guess(energy[inside], intensity[inside],
                                  temperature=self.value_boxes["temperature"].value())
        except ValueError as exc:
            self.summary.setText(str(exc))
            return None
        guess["temperature"] = self.value_boxes["temperature"].value()
        self._show_values(guess)
        self.refresh_edc()
        shown = self.windowed_edc()[0]
        self.model_curve.setData(shown, fermi_edge_model(shown, **guess))
        self._view_all()
        self.summary.setText("Starting values estimated from the data. Press Fit.")
        return guess

    def run_fit(self):
        energy, intensity = self.edc()
        try:
            result = fit_fermi_edge(
                energy, intensity, start=self.parameters(), fixed=self.held(),
                temperature=self.value_boxes["temperature"].value(),
                window=self.window_range())
        except Exception as exc:
            QMessageBox.warning(self, "Fermi level fitting", f"The fit failed:\n{exc}")
            return None
        problems = result.problems()
        if problems:
            # Refused rather than shown: the number looks like an answer,
            # and an energy axis shifted by it is wrong everywhere.
            self.fit_result = None
            self.offset_button.setEnabled(False)
            self.summary.setText("No Fermi edge found:\n- " + "\n- ".join(problems))
            QMessageBox.warning(
                self, "Fermi level fitting",
                "The fit converged but did not find a Fermi edge:\n\n- "
                + "\n- ".join(problems))
            return None
        self.fit_result = result
        self._show_values(result.values, result.errors)
        self.refresh_edc()
        self.ef_line.setPos(result.values["ef"])
        self.ef_line.setVisible(True)
        self.summary.setText(result.summary())
        self.offset_button.setEnabled(True)
        # kept with the dataset: it is now a reference for the
        # Fermi-surface correction
        self.window_.record_fermi_fit(edge={
            "ef": float(result.values["ef"]),
            "ef_err": float(result.errors.get("ef", float("nan"))),
            "resolution": float(result.values["resolution"]),
            "temperature": float(result.values["temperature"]),
            "window": [float(result.window[0]), float(result.window[1])]})
        if self.per_cut:
            self._record_fit()
        self.window_.statusBar().showMessage(
            f"E_F = {result.values['ef']:.5g} eV, resolution "
            f"{result.values['resolution'] * 1000:.3g} meV FWHM")
        return result

    def fit_info(self) -> dict:
        """The fit as metadata, to travel with anything it produces."""
        if self.fit_result is None:
            return {}
        result = self.fit_result
        info = {f"{name}": float(result.values[name]) for name in PARAMETERS}
        info.update({f"{name}_err": float(result.errors.get(name, float("nan")))
                     for name in PARAMETERS})
        info["held"] = ", ".join(result.fixed) or "(nothing)"
        info["reduced_chi2"] = float(result.reduced_chi2)
        info["combined_width_eV"] = float(result.combined_width)
        info["window_eV"] = f"{result.window[0]:.6g}..{result.window[1]:.6g}"
        info["angle_range"] = (f"{min(self.angle_from.value(), self.angle_to.value()):.6g}"
                               f"..{max(self.angle_from.value(), self.angle_to.value()):.6g}")
        pair = result.correlation.get(("temperature", "resolution"))
        if pair is not None:
            info["corr_T_resolution"] = float(pair)
        return info

    # -- what comes out of it ---------------------------------------------
    def offset_energy_axis(self, whole_map=None):
        """Shift the energy axis by the fitted E_F.

        For a map, first asked (``whole_map`` None): the same offset for the
        whole map, or one per cut -- in which case this fit starts the list
        of fitted cuts, and the offsetting waits until the list is done."""
        if self.fit_result is None:
            return None
        ef = float(self.fit_result.values["ef"])
        if self.slices and whole_map is None:
            answer = QMessageBox.question(
                self, "Offset energy axis",
                f"Shift the whole map by this cut's E_F ({ef:.5g} eV)?\n\n"
                f"Yes: one offset for every slice.\n"
                f"No: fit more cuts first -- the E_F of slices between fitted "
                f"cuts is interpolated linearly.",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes)
            if answer == QMessageBox.Cancel:
                return None
            whole_map = answer == QMessageBox.Yes
        if self.slices and not whole_map:
            self.start_per_cut()
            return None
        return self.window_.offset_energy_axis(ef, self.fit_info())

    def divide_out(self):
        if self.fit_result is None:
            QMessageBox.information(self, "Fermi level fitting",
                                     "Fit the edge first.")
            return None
        return self.window_.divide_fermi_cutoff(self.fit_result,
                                                 self.cutoff_box.value(),
                                                 self.fit_info())

    def plan_channels(self):
        """The first half of a channel-by-channel fit: the seed -- the fit
        of the EDC summed over the selection box, exactly as Fit does it --
        then the settings measured on the data
        (:func:`tools.spectra.fermi.plan_channel_fit`, on the worker
        thread). Returns ``(seed fit, plan, measured channels)`` or None."""
        seed = self.run_fit()
        if seed is None:
            return None
        try:
            angles, energy, frame, _, _ = self.window_.fermi_frame()
        except ValueError as exc:
            QMessageBox.warning(self, "Fermi level fitting", str(exc))
            return None
        measured = measured_channels(frame)
        angles = np.asarray(angles, dtype=float)[measured]
        frame = np.asarray(frame, dtype=float)[measured]
        if angles.size < 3:
            QMessageBox.warning(self, "Fit channel by channel",
                                "Too few channels hold a measurement.")
            return None
        # Every channel fit keeps the seed's line shape: a seed whose
        # resolution is not determined (its error over half its value) is
        # noise, not a line shape, and nothing measured from it would mean
        # anything.
        resolution = float(seed.values["resolution"])
        spread = float(seed.errors.get("resolution", float("nan")))
        if "resolution" not in seed.fixed and not (np.isfinite(spread)
                                                   and spread <= 0.5 * resolution):
            text = (f"The selection box's summed EDC does not determine the "
                    f"resolution ({resolution * 1000:.3g} ± "
                    f"{spread * 1000:.3g} meV): the box holds too few counts "
                    f"for a reliable line shape, which every channel fit "
                    f"starts from. Enlarge the box (more channels), or the "
                    f"fit window, and press Fit channel by channel again.")
            self.summary.setText(text)
            QMessageBox.information(self, "Fit channel by channel", text)
            return None
        temperature = self.value_boxes["temperature"].value()

        def work(report):
            def progress(done, total):
                try:
                    report(done / max(total, 1),
                           f"Measuring the noise: width {done} of {total}")
                except jobs.JobCancelled:
                    return False
                return True
            return plan_channel_fit(angles, energy, frame, dict(seed.values),
                                    window=self.window_range(),
                                    temperature=temperature, progress=progress)

        try:
            plan = jobs.run_blocking(self, "Measuring how noisy the channels are", work)
        except jobs.JobCancelled:
            return None
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "Fit channel by channel", str(exc))
            return None
        plan["channels"] = int(angles.size)
        plan["blank"] = int(np.asarray(self.window_.fermi_frame()[0]).size - angles.size)
        return seed, plan, (angles, energy, frame)

    def fit_by_channel(self, confirm: bool = True, settings: dict = None):
        """E_F across the detector, channel by channel, over the fit window.

        Not with fixed defaults: the seed (the box's summed EDC, fitted)
        comes first, then how many channels each fit has to sum is measured
        on the data (:meth:`plan_channels`). If no width gets E_F precise
        enough, the data are not suited to a channel-by-channel fit and that
        is said, with what to do instead -- decided by comparing the
        channels each fit needs with the channels measured. Otherwise the proposal is shown
        (:class:`ChannelFitPlanDialog`) to accept or change (``confirm``
        False takes it as it is, ``settings`` overrides it). The fits run on
        a worker thread whose Cancel stops them. The blank borders are cut
        off; the result is drawn on the cut, kept with the dataset, and can
        offset it channel by channel."""
        planned = self.plan_channels()
        if planned is None:
            return None
        seed, plan, _data = planned
        if not plan["suitable"]:
            self.channel_fit = None
            self.offset_channels_button.setEnabled(False)
            text = unsuitable_for_channels(plan, seed)
            self.summary.setText(text)
            if confirm:
                QMessageBox.information(self, "Fit channel by channel", text)
            return None
        chosen = dict(plan)
        if confirm and settings is None:
            dialog = ChannelFitPlanDialog(self, seed, plan)
            if dialog.exec_() != QDialog.Accepted:
                return None
            chosen.update(dialog.settings())
        if settings:
            chosen.update(settings)
        curve = self.window_.fit_channels_here(
            temperature=self.value_boxes["temperature"].value(),
            fixed=self.held(), window=self.window_range(),
            half_width=int(chosen["half_width"]), step=int(chosen["step"]),
            start=dict(seed.values), hold_shape=bool(chosen["hold_shape"]))
        if curve is None:
            return None
        angles, ef, ok = curve
        if not ok.any():
            self.channel_fit = None
            self.offset_channels_button.setEnabled(False)
            self.summary.setText("No channel could be fitted.")
            return None
        self.channel_fit = curve
        self.offset_channels_button.setEnabled(True)
        spread = float(np.nanmax(ef[ok]) - np.nanmin(ef[ok]))
        self.summary.setText(
            f"{int(ok.sum())} fits of {2 * int(chosen['half_width']) + 1} "
            f"channels each, {angles.min():.4g} to {angles.max():.4g} (blank "
            f"borders left out); E_F varies by {spread * 1000:.3g} meV across "
            f"the detector, each to about "
            f"{channel_fit_error(plan['per_channel'], 2 * int(chosen['half_width']) + 1) * 1000:.2g}"
            f" meV. The "
            f"curve is drawn over the cut. “Offset channel by channel” puts "
            f"every channel on its own E - E_F; the Fermi surface correction "
            f"can use this fit as its reference.")
        return curve

    def offset_channels(self):
        """List a copy with every channel on its own E - E_F, from the
        channel-by-channel fit (a map's slit cut: the whole map)."""
        if self.channel_fit is None:
            QMessageBox.information(self, "Offset channel by channel",
                                     "Fit channel by channel first.")
            return None
        angles, ef, ok = self.channel_fit
        info = {"from": "this dataset's channel-by-channel fit",
                "fit_window_eV": "{:.6g}..{:.6g}".format(*self.window_range())}
        return self.window_.offset_energy_per_channel(angles[ok], ef[ok], info)


def unsuitable_for_channels(plan: dict, seed=None) -> str:
    """Why these data are not suited to a channel-by-channel fit, and what
    to do instead -- from :func:`tools.spectra.fermi.plan_channel_fit`."""
    needed, total = plan["needed"], plan["total"]
    target = plan["target"] * 1000
    per = plan["per_channel"] * 1000
    possible = plan["possible"]
    if np.isfinite(per):
        why = (f"One channel gives E_F only to about {per:.0f} meV. To reach "
               f"{target:.0f} meV, each fit would have to sum about {needed} "
               f"channels -- and the detector has {total} measured channels, "
               f"so only {possible} independent fits would fit across it, too "
               f"few (fewer than {plan['min_fits']}) to follow the Fermi "
               f"edge's curvature.")
    else:
        why = (f"Even summing {total // plan['min_fits']} of its {total} "
               f"measured channels, the fits do not find the edge: too few "
               f"counts per channel.")
    text = (f"These data are not suited to a channel-by-channel fit.\n\n"
            f"{why}\n\n"
            f"Instead: one E_F for the whole cut (Fit, then Offset energy "
            f"axis); or the Fermi surface correction by hand, or from a "
            f"reference with more counts (a gold spectrum).")
    if seed is not None:
        text += (f"\n\nThe box's summed EDC: E_F = {seed.values['ef']:.5g} eV, "
                 f"resolution {seed.values['resolution'] * 1000:.3g} meV.")
    return text


class ChannelFitPlanDialog(QDialog):
    """What a channel-by-channel fit will do, measured on the data, to
    accept or change before it runs: the seed (the box's summed EDC,
    fitted), how noisy one channel is, and from that how many channels each
    fit sums and how many fits there are, with the E_F error to expect."""

    def __init__(self, parent, seed, plan: dict):
        super().__init__(parent)
        self.setWindowTitle("Fit channel by channel: proposed settings")
        self.plan = plan
        layout = QVBoxLayout(self)
        values = seed.values
        facts = QLabel(
            f"<b>Seed</b> (the selection box's summed EDC): E_F = "
            f"{values['ef']:.6g} eV ± {seed.errors.get('ef', float('nan')) * 1000:.2g} meV, "
            f"resolution {values['resolution'] * 1000:.3g} meV, T = "
            f"{values['temperature']:.4g} K.<br>"
            f"<b>Data</b>: {plan['total']} channels measured"
            + (f" ({plan.get('blank', 0)} blank at the borders, cut off)"
               if plan.get("blank") else "")
            + f"; one channel gives E_F to about {plan['per_channel'] * 1000:.0f} meV "
              f"(measured on trial fits).<br>"
              f"<b>Proposal</b>: sum {plan['needed']} "
              f"channel{'s' if plan['needed'] != 1 else ''} per fit to reach "
              f"{plan['target'] * 1000:.0f} meV.")
        facts.setWordWrap(True)
        layout.addWidget(facts)

        form = QFormLayout()
        self.width_box = QSpinBox()
        self.width_box.setRange(1, max(1, plan["total"]))
        self.width_box.setSingleStep(2)
        self.width_box.setValue(2 * plan["half_width"] + 1)
        self.width_box.setToolTip("Channels summed into each fit (odd: centred "
                                  "on its channel).")
        form.addRow("Channels per fit", self.width_box)
        self.step_box = QSpinBox()
        self.step_box.setRange(1, max(1, plan["total"]))
        self.step_box.setValue(plan["step"])
        self.step_box.setToolTip("A fit every this many channels. As many as "
                                 "the channels per fit: no channel is shared, "
                                 "so the fits' errors are independent.")
        form.addRow("A fit every N channels", self.step_box)
        self.hold_box = QCheckBox("Keep the seed's line shape (fit E_F, height and "
                                  "background per channel)")
        self.hold_box.setChecked(True)
        self.hold_box.setToolTip(
            "Temperature, resolution and slopes as in the seed, scaled to "
            "each channel's counts: a noisy channel cannot pin down six "
            "parameters, three it can.")
        form.addRow("", self.hold_box)
        layout.addLayout(form)
        self.estimate = QLabel("")
        self.estimate.setWordWrap(True)
        layout.addWidget(self.estimate)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Fit with these settings")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.width_box.valueChanged.connect(self._width_changed)
        self.step_box.valueChanged.connect(lambda *_: self._describe())
        self._describe()

    def _width_changed(self, width):
        if width % 2 == 0:
            self.width_box.setValue(width + 1)
            return
        if self.step_box.value() < width:
            self.step_box.setValue(width)
        self._describe()

    def settings(self) -> dict:
        width = self.width_box.value() | 1
        return {"half_width": (width - 1) // 2, "step": self.step_box.value(),
                "hold_shape": self.hold_box.isChecked()}

    def fits(self) -> int:
        width, step, total = (self.width_box.value() | 1, self.step_box.value(),
                              self.plan["total"])
        return max(1, int(np.ceil((total - width) / step)) + 1)

    def _describe(self):
        width = self.width_box.value() | 1
        error = channel_fit_error(self.plan["per_channel"], width)
        self.estimate.setText(
            f"{self.fits()} fits; E_F to about {error * 1000:.2g} meV each.")


def run_channel_fit(parent, angles, energy, frame, *, temperature, fixed=("temperature",),
                    window=(None, None), half_width=0, step=1, start=None,
                    hold_shape=False, draw_on=None,
                    title="Fitting the edge channel by channel"):
    """Fit every (Nth) channel of an angle-vs-energy frame, and optionally
    draw the result. Returns ``(angles, ef, ok)`` -- for the channels that
    hold a measurement: the blank borders some detectors leave on either
    side of a cut are cut off first, never fitted.

    The fits run on a worker thread (:func:`ui.common.jobs.run_blocking`):
    the program keeps painting, the progress bar moves, and **Cancel** stops
    the work after the fit in hand -- each takes milliseconds -- keeping
    the channels already fitted.
    """
    measured = measured_channels(frame)
    angles = np.asarray(angles, dtype=float)[measured]
    frame = np.asarray(frame, dtype=float)[measured]
    if angles.size == 0:
        QMessageBox.warning(parent, "Fermi level fitting",
                             "No channel of this picture holds a measurement.")
        return None

    def work(report):
        def progress(done, total):
            try:
                report(done / max(total, 1), f"{title}: {done} of {total} fits")
            except jobs.JobCancelled:
                return False            # stop, keeping what is fitted
            return True
        return fit_channels(angles, energy, frame, half_width=half_width,
                            step=step, temperature=temperature, fixed=fixed,
                            window=window, start=start, progress=progress,
                            hold_shape=hold_shape)

    try:
        ef, err, ok = jobs.run_blocking(parent, title, work)
    except jobs.JobCancelled:
        return None
    except Exception as exc:                                # noqa: BLE001
        QMessageBox.warning(parent, "Fermi level fitting",
                             f"Channel fitting failed:\n{exc}")
        return None

    if draw_on is not None and ok.any():
        draw_on.show_picked_points(angles[ok], ef[ok])
        order = np.argsort(angles[ok])
        draw_on.show_overlay_path(angles[ok][order], ef[ok][order])
    return angles, ef, ok
