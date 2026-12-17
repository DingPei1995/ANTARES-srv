"""Map and Cut k-space conversion dialogs extracted from ui.viewers.windows."""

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



from arpes_viewer.ui.viewers.fermi_dialog import (
    fermi_fit_of, cut_deflector_angle, subtracted_fermi_level, EnergyReferenceRows,
)

OUTPUT_EF_KEY = "output_fermi_level_eV"



# --------------------------------------------------------------------------
# Deflector map: contour first, cuts on demand
# --------------------------------------------------------------------------
@fits_screen
class KConversionDialog(QDialog):
    """Settings for converting a Map from angle space to momentum space.

    Opens with the k-space origin already filled in from the readout cursor
    on the constant-energy contour -- picking the point that should become
    k = (0, 0) is the one thing the conversion genuinely needs from the user,
    and reading it off the contour is easier than typing two angles. The
    boxes and the cursor are one setting shown twice, like the cut
    conversion's Γ line and its box: dragging the cursor fills the boxes,
    typing a value moves the cursor to it. That holds however the dialog
    started -- also from the settings remembered for a map of this size,
    which once left the boxes deaf to the cursor.

    The output is in A^-1. A single Cut has its own
    dialog (:class:`CutKConversionDialog`), because it needs something a
    map does not: to be told where Gamma is.
    """

    def __init__(self, contour: "ContourWindow"):
        super().__init__(contour)
        self.contour = contour
        self.setWindowTitle("Convert map to momentum (k)")
        self._placing = False       # moving the cursor to the boxes ourselves

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Pick the point on the constant-energy contour that should become "
            "the k-space origin (drag the readout cursor); its angles appear "
            "below and can be edited. Press OK to convert.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.name_box = QLineEdit(self._default_name())
        self.name_box.setToolTip(
            "Name for the converted dataset in the file list. Converting the "
            "same map twice would otherwise give two identically-named rows, "
            "so this is pre-filled with a name that is not in use yet.")
        form.addRow("Name", self.name_box)

        self.theta_box = self._angle_box("Angle of the origin along the "
                                          "deflector axis (contour x).")
        self.phi_box = self._angle_box("Angle of the origin along the slit "
                                        "axis (contour y).")
        self.azimuth_box = self._angle_box(
            "Sample rotation about the surface normal. Leave at 0 unless the "
            "sample's axes are rotated against the analyser's.")
        # Called by what they are -- where Gamma sits on each angle axis --
        # and named as in the cut conversion, which asks for the same two
        # numbers.
        form.addRow("Γ deflector angle (deg)", self.theta_box)
        form.addRow("Γ slit angle (deg)", self.phi_box)
        form.addRow("Sample rotation (deg)", self.azimuth_box)

        self.rotation_button = QPushButton("Set rotation from contour...")
        self.rotation_button.setToolTip(
            "Pick a direction on the contour that should end up vertical: click "
            "two points along it (or one, and the line from the origin to it is "
            "used), and the rotation that stands it upright is filled in above.\n\n"
            "The two points mark a line, not an arrow, so the order you click "
            "them in and which side of the origin they sit on make no "
            "difference. What comes back is the smaller of the two turns that "
            "stand that line vertical, between -90 and +90 degrees.")
        self.rotation_button.setCheckable(True)
        self.rotation_button.toggled.connect(self._toggle_rotation_picking)
        form.addRow("", self.rotation_button)
        self.rotation_note = QLabel("")
        self.rotation_note.setWordWrap(True)
        self.rotation_note.setMinimumHeight(34)
        form.addRow("", self.rotation_note)
        self._rotation_points = []

        self.energy_rows = EnergyReferenceRows(form, contour.data, contour.E)
        self.energy_offset_box = self.energy_rows.energy_offset_box
        self.energy_offset_check = self.energy_rows.offset_check

        # The output grid, asked for either way round: how many points, or
        # how far apart. Counts are the default because they say exactly how
        # big the result will be; a resolution says what it is worth
        # resolving, which is the question when comparing scans. One of the
        # two is always disabled, so there is never a pair of numbers
        # disagreeing about the same axis.
        n_e = len(contour.E)
        self.by_count = QRadioButton("by number of points")
        self.by_resolution = QRadioButton("by step size")
        self.by_count.setChecked(True)
        mode_row = QWidget()
        mode_box = QHBoxLayout(mode_row)
        mode_box.setContentsMargins(0, 0, 0, 0)
        mode_box.addWidget(self.by_count)
        mode_box.addWidget(self.by_resolution)
        mode_box.addStretch(1)
        form.addRow("Output grid", mode_row)

        # As many points as were measured along the slit, as the cut
        # conversion does: a fixed 100 threw away most of a slit's channels.
        # Along the scanned angle, twice the scan (at most 100, never fewer
        # than measured): one point per scan step left streaks between cuts.
        from arpes_viewer.agent.workspace import default_kx_points
        n_defl = max(len(contour.angle_defl), 2)
        n_slit = max(len(contour.angle_slit), 2)
        self.nkx_box = self._count_box(
            default_kx_points(n_defl),
            f"Number of kx points. Defaults to twice the measured {n_defl} "
            f"deflector angles, at most 100 (never fewer than measured).")
        self.nky_box = self._count_box(
            n_slit, f"Number of ky points. Defaults to the measured {n_slit} "
                    f"slit angles.")
        self.ne_box = self._count_box(
            n_e, f"Number of energy points. Defaults to the measured {n_e}; "
                 f"lower it to shrink the result.")
        form.addRow("kx points", self.nkx_box)
        form.addRow("ky points", self.nky_box)
        form.addRow("E points", self.ne_box)

        # The two halves describe the same grid: whichever is chosen above is
        # typed, and the other (greyed) follows it -- see _sync_grid.
        self.dkx_box = self._resolution_box(0.01, 5, "\u00c5\u207b\u00b9",
                                            "Spacing between kx points.")
        self.dky_box = self._resolution_box(0.01, 5, "\u00c5\u207b\u00b9",
                                            "Spacing between ky points.")
        energy_step = abs(float(contour.E[1] - contour.E[0])) * 1000 if n_e > 1 else 10.0
        self.de_box = self._resolution_box(
            max(round(energy_step, 3), 0.001), 3, "meV",
            "Spacing between energy points. The measurement's own step is "
            f"{energy_step:.4g} meV.")
        form.addRow("kx step (\u00c5\u207b\u00b9)", self.dkx_box)
        form.addRow("ky step (\u00c5\u207b\u00b9)", self.dky_box)
        form.addRow("E step (meV)", self.de_box)

        # Only for a setting that defines no grid at all; the values
        # themselves are in the boxes.
        self.grid_note = QLabel("")
        self.grid_note.setWordWrap(True)
        form.addRow("", self.grid_note)

        # Half precision by default: the converted cube is the largest thing
        # this program makes, and float16 resolves far finer than the
        # counting noise of the measurement it came from.
        self.precision_combo = QComboBox()
        self.precision_combo.addItem("float16 (half the memory and file size)", "float16")
        self.precision_combo.addItem("float32", "float32")
        self.precision_combo.setToolTip(
            "Precision the converted cube is stored in. The interpolation "
            "itself is always done in double precision.")
        form.addRow("Output precision", self.precision_combo)

        # 3-way angle geometry mode: default "polar" matches existing code
        self.geom_polar = QRadioButton("Polar (default)")
        self.geom_da30 = QRadioButton("Scienta DA30")
        self.geom_mbs = QRadioButton("MBS deflector")
        self.geom_polar.setChecked(True)
        self.geom_polar.setToolTip(
            "Mechanical polar rotation about the slit axis: "
            "kx = k0 sin(θ) cos(φ), ky = k0 sin(φ) (existing default).")
        self.geom_da30.setToolTip(
            "Scienta DA30 radial electrostatic deflector (Ishida & Shin, RSI 89, 043903): "
            "symmetric total polar angle α = sqrt(θ² + φ²).")
        self.geom_mbs.setToolTip(
            "MBS A-1 electrostatic octupole deflector (radially symmetric "
            "mapping α = √(θ²+φ²), kx = k₀ sin(α)·θ/α, ky = k₀ sin(α)·φ/α; "
            "confirmed from A1Soft/CALIB#28 DEFL & LAC tables).")
        geom_row = QWidget()
        geom_box = QHBoxLayout(geom_row)
        geom_box.setContentsMargins(0, 0, 0, 0)
        for btn in (self.geom_polar, self.geom_da30, self.geom_mbs):
            geom_box.addWidget(btn)
        geom_box.addStretch(1)
        form.addRow("Deflector mode", geom_row)

        # Optional photon momentum correction (off by default)
        self.photon_mom_check = QCheckBox("Photon momentum")
        self.photon_mom_check.setChecked(False)
        self.photon_mom_check.setToolTip(
            "Off by default. Subtract the in-plane photon momentum "
            "k_hv * sin(incidence) = (hv / 1973.27) * sin(incidence) "
            "(matters at high photon energies / soft X-rays).")
        self.hv_box = QDoubleSpinBox()
        self.hv_box.setRange(0.0, 20000.0)
        self.hv_box.setDecimals(2)
        self.hv_box.setSuffix(" eV")
        self.hv_box.setValue(self._photon_energy_from_file())
        self.hv_box.setEnabled(False)
        self.incidence_box = QDoubleSpinBox()
        self.incidence_box.setRange(0.0, 89.9)
        self.incidence_box.setDecimals(1)
        self.incidence_box.setSuffix("°")
        self.incidence_box.setValue(45.0)
        self.incidence_box.setEnabled(False)
        self.incidence_box.setToolTip("Photon incidence angle from surface normal.")
        ph_row = QWidget()
        ph_box = QHBoxLayout(ph_row)
        ph_box.setContentsMargins(0, 0, 0, 0)
        ph_box.addWidget(self.photon_mom_check)
        ph_box.addWidget(QLabel("hν"))
        ph_box.addWidget(self.hv_box)
        ph_box.addWidget(QLabel("inc."))
        ph_box.addWidget(self.incidence_box)
        ph_box.addStretch(1)
        form.addRow("", ph_row)
        self.photon_mom_check.toggled.connect(self.hv_box.setEnabled)
        self.photon_mom_check.toggled.connect(self.incidence_box.setEnabled)

        precision_note = QLabel(
            "float16 keeps about 3 significant digits (0.05 % steps), far "
            "finer than the counting noise of any measured point, so "
            "contours, cuts and fits are unchanged at half the storage. "
            "Values outside float16's range stay float32 automatically.")
        precision_note.setWordWrap(True)
        layout.addLayout(form)
        # Below the form at full width, not in its value column: a form row
        # does not grow with a wrapped label, and clipped this note would be
        # worse than none.
        layout.addWidget(precision_note)

        for radio in (self.by_count, self.by_resolution):
            radio.toggled.connect(self._update_grid_mode)
        for radio in (self.geom_polar, self.geom_da30, self.geom_mbs):
            radio.toggled.connect(self._sync_grid)
        # The origin, rotation and energy offset move the k range, and with it
        # the spacing a given number of points works out to.
        for box in (self.dkx_box, self.dky_box, self.de_box,
                    self.nkx_box, self.nky_box, self.ne_box,
                    self.theta_box, self.phi_box, self.azimuth_box,
                    self.energy_offset_box, self.hv_box, self.incidence_box):
            box.valueChanged.connect(self._sync_grid)
        self.energy_offset_check.toggled.connect(self._sync_grid)
        self.photon_mom_check.toggled.connect(self._sync_grid)
        self._update_grid_mode()

        self.note = QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Convert")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for box in (self.theta_box, self.phi_box):
            box.valueChanged.connect(self._origin_typed)

        # A map of the same size as one converted before is, nearly always,
        # the same sample measured again (another photon energy, another
        # polarisation): start from that conversion's settings.
        from arpes_viewer.tools.runtime import remembered
        self.restored = remembered.recall(self.REMEMBERED, self._shape())
        if self.restored:
            self.restore(self.restored)

    #: the key the settings are remembered under (tools.runtime.remembered)
    REMEMBERED = "map_k_conversion"

    def _photon_energy_from_file(self) -> float:
        info = getattr(getattr(self.contour, "data", None), "scan", None)
        info = getattr(info, "info", None) or {}
        for key in ("photon_energy_eV", "photon_energy", "hv", "MBS.hv",
                    "antares.photon_energy_eV", "cassiopee.photon_energy_eV"):
            val = info.get(key)
            if isinstance(val, (int, float)) and np.isfinite(val) and val > 0:
                return float(val)
        return 0.0

    def selected_geometry(self) -> str:
        if self.geom_da30.isChecked():
            return "da30"
        if self.geom_mbs.isChecked():
            return "mbs"
        return "polar"

    def _shape(self):
        contour = self.contour
        return (len(contour.angle_defl), len(contour.angle_slit), len(contour.E))

    def remembered_settings(self) -> dict:
        """What carries over to the next map of this size: Γ, the rotation,
        the grid and the precision -- not the energy offset, which is this
        map's own E_F, nor the name."""
        return {"theta": self.theta_box.value(), "phi": self.phi_box.value(),
                "azimuth": self.azimuth_box.value(),
                "by_count": self.by_count.isChecked(),
                "nkx": self.nkx_box.value(), "nky": self.nky_box.value(),
                "ne": self.ne_box.value(), "dkx": self.dkx_box.value(),
                "dky": self.dky_box.value(), "de": self.de_box.value(),
                "precision": self.precision_combo.currentData(),
                "geometry": self.selected_geometry(),
                "photon_momentum": self.photon_mom_check.isChecked(),
                "incidence_deg": self.incidence_box.value()}

    def restore(self, settings: dict):
        """Fill the boxes from remembered settings (see
        :meth:`remembered_settings`); anything missing keeps its default."""
        boxes = {"theta": self.theta_box, "phi": self.phi_box,
                 "azimuth": self.azimuth_box, "nkx": self.nkx_box,
                 "nky": self.nky_box, "ne": self.ne_box, "dkx": self.dkx_box,
                 "dky": self.dky_box, "de": self.de_box,
                 "incidence_deg": self.incidence_box}
        for name, box in boxes.items():
            if name in settings:
                box.blockSignals(True)
                box.setValue(type(box.value())(settings[name]))
                box.blockSignals(False)
        if "by_count" in settings:
            (self.by_count if settings["by_count"] else self.by_resolution).setChecked(True)
        geom = settings.get("geometry", "polar")
        {"polar": self.geom_polar, "da30": self.geom_da30,
         "mbs": self.geom_mbs}.get(geom, self.geom_polar).setChecked(True)
        if "photon_momentum" in settings:
            self.photon_mom_check.setChecked(bool(settings["photon_momentum"]))
        index = self.precision_combo.findData(settings.get("precision"))
        if index >= 0:
            self.precision_combo.setCurrentIndex(index)
        # The origin is now the remembered one, not the cursor's: whoever
        # shows the dialog puts the cursor on it (place_cursor), and from
        # there the boxes follow the cursor as they always do.
        self._update_grid_mode()
        self.note.setText(
            "Settings from the last conversion of a map of this size "
            "(Γ, rotation, grid). The energy offset is this map's own.")

    def accept(self):
        from arpes_viewer.tools.runtime import remembered
        remembered.remember(self.REMEMBERED, self._shape(),
                            self.remembered_settings())
        super().accept()

    def _default_name(self) -> str:
        """A name for the result that is not already taken.

        The launcher owns the list, so it is asked what is in use; when the
        dialog is exercised without one (in tests), the plain name is fine.
        """
        base = f"{self.contour.filename} [k]"
        taken = set()
        naming = getattr(self.contour, "existing_names", None)
        if callable(naming):
            taken = set(naming())
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    def output_name(self) -> str:
        return self.name_box.text().strip() or self._default_name()

    # -- the output grid ---------------------------------------------------
    @staticmethod
    def _resolution_box(value, decimals, unit, tip):
        box = QDoubleSpinBox()
        box.setDecimals(decimals)
        box.setRange(10.0 ** -decimals, 1e6)
        box.setSingleStep(10.0 ** -(decimals - 1))
        box.setValue(value)
        box.setToolTip(f"{tip} In {unit}.")
        return box

    def _update_grid_mode(self, *_):
        by_count = self.by_count.isChecked()
        for box in (self.nkx_box, self.nky_box, self.ne_box):
            box.setEnabled(by_count)
        for box in (self.dkx_box, self.dky_box, self.de_box):
            box.setEnabled(not by_count)
        self._sync_grid()

    def k_extent(self):
        """The (kx, ky) box the current settings would produce, so a
        resolution can be turned into a point count. Returns None if the
        settings do not describe a conversion at all."""
        from arpes_viewer.tools.momentum.kspace import k_extent
        try:
            return k_extent(self.contour.angle_defl, self.contour.angle_slit,
                            self.contour.E,
                            theta_offset_deg=self.theta_box.value(),
                            phi_offset_deg=self.phi_box.value(),
                            azimuth_deg=self.azimuth_box.value(),
                            energy_offset_eV=self.energy_rows.offset(),
                            geometry=self.selected_geometry(),
                            photon_momentum=self.photon_mom_check.isChecked(),
                            hv_eV=self.hv_box.value(),
                            incidence_deg=self.incidence_box.value())
        except Exception:
            return None

    def grid_counts(self):
        """(n_kx, n_ky, n_E), whichever way the user asked for them."""
        if self.by_count.isChecked():
            return (int(self.nkx_box.value()), int(self.nky_box.value()),
                    int(self.ne_box.value()))
        extent = self.k_extent()
        if extent is None:
            raise ValueError("the conversion settings do not define a k range yet")
        kx_lo, kx_hi, ky_lo, ky_hi = extent
        n_kx = int(round((kx_hi - kx_lo) / self.dkx_box.value())) + 1
        n_ky = int(round((ky_hi - ky_lo) / self.dky_box.value())) + 1
        energy = np.asarray(self.contour.E, dtype=float)
        span_meV = abs(float(energy[-1] - energy[0])) * 1000.0
        n_e = int(round(span_meV / self.de_box.value())) + 1
        return max(n_kx, 2), max(n_ky, 2), max(n_e, 2)

    def _sync_grid(self, *_):
        """Show the other half of the grid setting in its (greyed) boxes.

        Points and spacings are one choice seen two ways. Whichever the
        user is typing decides; the other always shows what that works out
        to -- the spacing the typed counts give over the current k range,
        or the counts the typed spacings round to -- so a greyed box never
        holds a stale number that looks like a result.
        """
        try:
            n_kx, n_ky, n_e = self.grid_counts()
            extent = self.k_extent()
            if extent is None:
                raise ValueError("the conversion settings do not define a k range yet")
        except Exception as exc:
            self.grid_note.setText(str(exc))
            return
        self.grid_note.setText("")
        kx_lo, kx_hi, ky_lo, ky_hi = extent
        energy = np.asarray(self.contour.E, dtype=float)
        span_meV = abs(float(energy[-1] - energy[0])) * 1000.0
        if self.by_count.isChecked():
            shown = ((self.dkx_box, (kx_hi - kx_lo) / max(n_kx - 1, 1)),
                     (self.dky_box, (ky_hi - ky_lo) / max(n_ky - 1, 1)),
                     (self.de_box, span_meV / max(n_e - 1, 1)))
        else:
            shown = ((self.nkx_box, n_kx), (self.nky_box, n_ky), (self.ne_box, n_e))
        for box, value in shown:
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)

    # -- sample rotation from the contour ---------------------------------
    def _toggle_rotation_picking(self, on: bool):
        if on:
            self._rotation_points = []
            self.contour.view.clear_overlays()
            self.contour.view.start_point_picking(self._add_rotation_point)
            self.rotation_note.setText(
                "Click one or two points on the contour along the direction "
                "that should end up vertical.")
        else:
            self.contour.view.stop_point_picking()
            self.contour.view.clear_overlays()
            if not self._rotation_points:
                self.rotation_note.setText("")
            # The readout cursor's own picking is not restored: it never used
            # clicks, only dragging, so nothing was taken away.

    def origin_point(self):
        """Where k = (0, 0) currently sits on the contour, in its own angles.

        That is the theta/phi offsets -- the point picked with the readout
        cursor -- not the contour's (0, 0). A single rotation point is
        measured from here, so the direction it defines is the one that will
        actually run through the origin of the converted map.
        """
        return float(self.theta_box.value()), float(self.phi_box.value())

    def _add_rotation_point(self, x: float, y: float):
        from arpes_viewer.tools.momentum.kspace import points_to_azimuth
        self._rotation_points.append((x, y))
        if len(self._rotation_points) > 2:
            self._rotation_points = self._rotation_points[-1:]
        xs = [p[0] for p in self._rotation_points]
        ys = [p[1] for p in self._rotation_points]
        self.contour.view.show_picked_points(xs, ys)
        if len(self._rotation_points) == 1:
            ox, oy = self.origin_point()
            pair = [(ox, oy), (xs[0], ys[0])]
        else:
            pair = list(self._rotation_points)
        try:
            rotation = points_to_azimuth(pair)
        except ValueError as exc:
            self.rotation_note.setText(str(exc))
            return
        self.azimuth_box.setValue(rotation)
        if len(self._rotation_points) == 1:
            ox, oy = pair[0]
            self.contour.view.show_overlay_path([ox, xs[0]], [oy, ys[0]])
            self.rotation_note.setText(
                f"One point: the line from the k-space origin "
                f"({ox:.3g}, {oy:.3g}) to it is taken as the direction "
                f"\u2192 {rotation:.3f}\u00b0 (the smaller turn; the line has "
                f"no direction). Click a second point to use the line between "
                f"the two instead.")
        else:
            self.contour.view.show_overlay_path(xs, ys)
            self.rotation_note.setText(
                f"Two points \u2192 {rotation:.3f}\u00b0 stands that line "
                f"vertical (along ky). The line has no direction, so clicking "
                f"the pair the other way round gives the same number.")
        self._sync_grid()

    def _angle_box(self, tip):
        box = QDoubleSpinBox()
        box.setDecimals(4)
        box.setRange(-180.0, 180.0)
        box.setSingleStep(0.1)
        box.setToolTip(tip)
        return box

    @staticmethod
    def _count_box(value, tip):
        box = QSpinBox()
        box.setRange(2, 20000)
        box.setValue(int(value))
        box.setToolTip(tip)
        return box

    def _origin_typed(self, *_):
        self.place_cursor()

    def place_cursor(self):
        """Move the contour's readout cursor to the Γ in the boxes -- a typed
        value, or the remembered one the dialog opened with. Returns whether
        the cursor is there now.

        A coordinate outside the map cannot be shown: the cursor goes as far
        as the other coordinate allows, the boxes keep what they hold (a Γ
        off the map is a legitimate origin), and the note says so.
        """
        view = self.contour.view
        if getattr(view, "readout_cursor", None) is None:
            return False
        theta, phi = self.theta_box.value(), self.phi_box.value()
        self._placing = True
        try:
            problem = view.move_readout_to(theta, phi)
            if problem is not None:
                # One axis at a time: the one that fits still moves.
                view.move_readout_to(theta, None)
                view.move_readout_to(None, phi)
        finally:
            self._placing = False
        if problem is not None:
            self.note.setText(
                f"Γ at deflector {theta:.4g} deg, slit {phi:.4g} deg is "
                f"outside this map, so the cursor cannot sit on it. The "
                f"values in the boxes are used; dragging the cursor "
                f"replaces them.")
            return False
        return True

    def follow_cursor(self):
        """Track the contour's readout cursor: called for every move of it.
        Not while the cursor is being put where the boxes say -- that would
        write the cursor's other coordinate over a box it could not reach."""
        if not self._placing:
            self.read_cursor()

    def read_cursor(self):
        """Copy the readout cursor's position into the offset boxes. There
        is no button for this: the boxes follow the cursor by themselves."""
        position = self.contour.readout_position()
        if position is None:
            self.note.setText("No readout cursor on the contour yet -- "
                              "right-click it and choose \"Readout cursor\".")
            return
        theta, phi = position
        for box, value in ((self.theta_box, theta), (self.phi_box, phi)):
            box.blockSignals(True)
            box.setValue(float(value))
            box.blockSignals(False)
        self.note.setText(f"Origin taken from the cursor: "
                          f"deflector {theta:.4g} deg, slit {phi:.4g} deg.")
        # The boxes were set with their signals blocked; the origin moves the
        # k range, so the greyed half of the grid follows by hand.
        self._sync_grid()

    def settings(self) -> dict:
        n_kx, n_ky, n_energy = self.grid_counts()
        return {
            "theta_offset_deg": self.theta_box.value(),
            "phi_offset_deg": self.phi_box.value(),
            "azimuth_deg": self.azimuth_box.value(),
            "energy_offset_eV": self.energy_rows.offset(),
            OUTPUT_EF_KEY: self.energy_rows.fermi_level(),
            "n_kx": n_kx,
            "n_ky": n_ky,
            "n_energy": n_energy,
            "precision": self.precision_combo.currentData(),
            "geometry": self.selected_geometry(),
            "photon_momentum": self.photon_mom_check.isChecked(),
            "hv_eV": self.hv_box.value(),
            "incidence_deg": self.incidence_box.value(),
        }

    def closeEvent(self, event):
        # Picking must not outlive the dialog: a contour that still swallowed
        # clicks afterwards would be a puzzle with no visible cause.
        if self.rotation_button.isChecked():
            self.rotation_button.setChecked(False)
        else:
            self.contour.view.stop_point_picking()
            self.contour.view.clear_overlays()
        super().closeEvent(event)



def conversion_arguments(settings: dict) -> dict:
    """The settings without what the conversion itself does not take."""
    return {k: v for k, v in settings.items() if k != OUTPUT_EF_KEY}


def output_energy(energy, settings: dict, shifted: float):
    """The result's energy axis from the converted (offset) one, and the
    kinetic E_F subtracted from it (0 if none).

    A dataset already on E - E_F goes back to it; an E - E_F output
    subtracts the typed E_F (on the dataset's own axis, so the offset is
    taken out as well)."""
    energy = np.asarray(energy, dtype=float)
    offset = float(settings.get("energy_offset_eV", 0.0))
    if shifted:
        return energy - offset, 0.0
    ef = settings.get(OUTPUT_EF_KEY)
    if ef is None:
        return energy, 0.0
    return energy - offset - float(ef), float(ef) + offset


# What a saved slice's axes are, when they are not a cut's (angle, energy):
# the panels whose slices must not be handed to k conversion or to the
# Fermi-edge tools, and why.
_SLICE_FLAGS = {
    "ConstE_contour": {"scan.no_energy_axis":
                       "a constant-energy slice: both of its axes are angles"},
    "SpatialMap": {"scan.no_angle_axis": "a spatial image: its axes are positions",
                   "scan.no_energy_axis": "a spatial image: its axes are positions"},
}


def slice_source_info(info, panel: str) -> dict:
    """The information a slice saved from ``panel`` carries: its source's,
    plus what its own axes are not (``scan.no_angle_axis`` /
    ``scan.no_energy_axis``), so the slice is refused by the tools that need
    an angle or an energy axis."""
    info = dict(info or {})
    info.update(_SLICE_FLAGS.get(str(panel), {}))
    return info


def _energy_axis_problem(window):
    """Why the data of ``window`` has no energy axis for a Fermi edge, or
    None (``loader.registry.energy_axis_problem``)."""
    from arpes_viewer.loader import registry
    data = getattr(window, "data", None)
    return registry.energy_axis_problem(data.scan) if data is not None else None


def cut_k_conversion_blocked(data):
    """Why this cut cannot be converted from angle to momentum, or None.

    The conversion assumes what a measured Cut is: intensity against the
    angle along the slit, at one deflector position. Several things in this
    program are also "cuts" without being that -- one already in momentum,
    one taken along an arbitrary path through a map, one sliced out of a map
    along the deflector axis -- and converting those would produce a picture
    whose axis means nothing. Checked from the metadata the producers leave
    behind rather than guessed from the numbers.
    """
    from arpes_viewer.loader import registry
    problem = registry.k_conversion_problem(data.scan)
    if problem:
        return problem
    info = dict(getattr(data.scan, "info", {}) or {})
    if any(str(key).startswith("kcut.") for key in info):
        return "this cut is already in momentum"
    if any(str(key).startswith("arbcut.") for key in info):
        return ("this cut was taken along a path through a map, not at one "
                "deflector position — convert the map instead, then cut it")
    panel = str(info.get("slice.panel", ""))
    if panel and "slit" not in panel.lower() and "cut" not in panel.lower():
        return f"this is a slice through a map ({panel}), not a slit cut"
    label = str(getattr(data.scan, "labels", {}).get("x", ""))
    if "Å" in label:
        return "this cut's angle axis is already a momentum"
    return None


def sample_rotations(data) -> dict:
    """The manipulator angles the file recorded, for comparing a cut with
    the map whose alignment it is about to borrow."""
    motors = dict(getattr(data.scan, "fourd_info", {}) or {})
    return {name: float(motors[name]) for name in ("SRn", "SRz")
            if name in motors and isinstance(motors[name], (int, float, np.floating))}


class CutKConversionDialog(QDialog):
    """Convert one Cut from angle to momentum.

    The conversion needs two things the cut itself cannot supply: which
    deflector position it was taken at (the file knows) and at which angles
    Gamma sits (the file cannot know -- normal emission is a beamline
    convention).

    **By default Γ is taken to lie on the cut**, at the slit angle of a
    vertical line dragged on the cut itself: its deflector angle is then the
    cut's own, and the cut runs through Γ. That is not exact when the cut
    misses Γ, but it is often all there is -- an experiment sometimes
    measures one slit cut and nothing else. Γ's angles still enter the
    geometry as angles (normal emission inside the sine), not as a shift of
    the converted axis, so the k scale stays right on both sides of it.

    **Advanced** is for a cut that does not run through Γ: Γ's deflector
    angle and the sample rotation typed, or inherited from a Map converted
    earlier -- exact if both were measured in the same alignment.
    """

    def __init__(self, window: "CutWindow"):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("Convert cut to momentum (k)")
        self.setModal(False)
        scan = window.data.scan
        self.slit = np.asarray(scan.x, dtype=float)
        self.energy = np.asarray(scan.y, dtype=float)

        # Three groups of settings plus a readout is a tall dialog, and a
        # laptop screen is not. In a scroll area it opens at whatever height
        # there is instead of squashing its own rows until the spin boxes
        # are unreadable.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        scroller.setWidget(content)
        outer.addWidget(scroller, 1)

        layout = QVBoxLayout(content)
        intro = QLabel(
            "Drag the vertical line on the cut to the slit angle of Γ. The "
            "cut is then taken to run through Γ -- not exact if it misses Γ, "
            "but the only choice when only this cut was measured. For a cut "
            "that does not run through Γ, see Advanced.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # -- where Gamma is: on the cut -----------------------------------------
        gamma_group = QGroupBox("Γ on this cut")
        gamma = QFormLayout(gamma_group)
        self.gamma_slit = self._angle_box(
            "The slit angle at which Γ is: the vertical line on the cut.")
        gamma.addRow("Γ slit angle (deg)", self.gamma_slit)
        layout.addWidget(gamma_group)

        # -- what this cut is ------------------------------------------------
        cut_group = QGroupBox("This cut")
        cut = QFormLayout(cut_group)
        self.deflector_box = self._angle_box(
            "The deflector position this cut was taken at. Read from the "
            "file; edit it only if the file recorded it wrongly.")
        recorded = cut_deflector_angle(window.data, default=float("nan"))
        self.deflector_box.setValue(0.0 if not np.isfinite(recorded) else recorded)
        cut.addRow("Deflector angle (deg)", self.deflector_box)

        self.energy_rows = EnergyReferenceRows(cut, window.data, window.data.scan.y)
        self.energy_offset_box = self.energy_rows.energy_offset_box
        self.energy_offset_check = self.energy_rows.offset_check
        note = ("Deflector angle read from the file." if np.isfinite(recorded)
                else "This file records no deflector angle — type it, or "
                     "leave it at 0 if the cut was taken at the deflector's zero.")
        shifted = self.energy_rows.shifted
        if shifted:
            note += (f" The energy axis is E − E_F; E_F = {shifted:.4f} eV "
                     f"is added back so the conversion uses kinetic energies.")
        self.file_note = QLabel(note)
        self.file_note.setWordWrap(True)
        cut.addRow("", self.file_note)
        layout.addWidget(cut_group)

        # -- Advanced: Γ elsewhere --------------------------------------------
        self.advanced = QGroupBox("Advanced: Γ off this cut")
        self.advanced.setCheckable(True)
        self.advanced.setChecked(False)
        self.advanced.setToolTip(
            "Ticked: Γ's deflector angle and the sample rotation below are "
            "used, so the cut may run past Γ at any distance. Unticked: Γ is "
            "on the cut, at the line's slit angle.")
        adv_outer = QVBoxLayout(self.advanced)
        adv_widget = QWidget()
        adv_outer.addWidget(adv_widget)
        advanced = QFormLayout(adv_widget)
        advanced.setContentsMargins(0, 0, 0, 0)
        self.map_button = QPushButton("From a converted map...")
        self.map_button.setToolTip(
            "Take Γ's angles from a Map already converted in this session. "
            "Exact if the cut was measured in the same alignment -- the "
            "manipulator angles of both are compared and any difference is "
            "reported.")
        self.map_button.clicked.connect(self.from_converted_map)
        advanced.addRow("", self.map_button)
        self.gamma_defl = self._angle_box(
            "Deflector angle at which Γ was observed -- the same number "
            "as the Map conversion's.")
        self.gamma_defl.setValue(self.deflector_box.value())
        self.azimuth_box = self._angle_box(
            "Sample rotation about the surface normal, as in the Map "
            "conversion.")
        advanced.addRow("Γ deflector angle (deg)", self.gamma_defl)
        advanced.addRow("Sample rotation (deg)", self.azimuth_box)
        self.source_note = QLabel("Typed by hand — nothing inherited yet.")
        self.source_note.setWordWrap(True)
        self.source_note.setMinimumHeight(34)
        advanced.addRow("", self.source_note)
        self.advanced.toggled.connect(adv_widget.setVisible)
        adv_widget.setVisible(False)
        layout.addWidget(self.advanced)

        # -- the output -------------------------------------------------------
        out_group = QGroupBox("Output")
        out = QFormLayout(out_group)
        self.name_box = QLineEdit(self._default_name())
        out.addRow("Name", self.name_box)

        self.by_count = QRadioButton("by number of points")
        self.by_resolution = QRadioButton("by step size")
        self.by_count.setChecked(True)
        mode_row = QWidget()
        mode_box = QHBoxLayout(mode_row)
        mode_box.setContentsMargins(0, 0, 0, 0)
        mode_box.addWidget(self.by_count)
        mode_box.addWidget(self.by_resolution)
        mode_box.addStretch(1)
        out.addRow("Output grid", mode_row)

        n_e = self.energy.size
        self.nk_box = self._count_box(
            max(self.slit.size, 2),
            f"Number of k points. Defaults to the measured {self.slit.size} "
            f"angles.")
        self.ne_box = self._count_box(
            n_e, f"Number of energy points. Defaults to the measured {n_e}.")
        out.addRow("k points", self.nk_box)
        out.addRow("E points", self.ne_box)

        # Points and spacings are one choice seen two ways: whichever is
        # chosen above is typed, and the other (greyed) follows it.
        self.dk_box = self._resolution_box(0.01, 5, "Å⁻¹",
                                           "Spacing between k points.")
        step_meV = abs(float(self.energy[1] - self.energy[0])) * 1000 if n_e > 1 else 10.0
        self.de_box = self._resolution_box(
            max(round(step_meV, 3), 0.001), 3, "meV",
            f"Spacing between energy points. The measurement's own step is "
            f"{step_meV:.4g} meV.")
        out.addRow("k step (Å⁻¹)", self.dk_box)
        out.addRow("E step (meV)", self.de_box)

        self.radial_box = QCheckBox("Measure from Γ itself")
        self.radial_box.setToolTip(
            "Off: the axis is the momentum along the cut, zeroed where the "
            "cut passes closest to Γ -- the coordinate a band disperses "
            "in.\nOn: the axis is the distance from Γ, which leaves a "
            "real gap of ±k⊥ around zero because the cut never "
            "reaches Γ. Honest, but half the picture is then empty.")
        out.addRow("", self.radial_box)

        self.trim_box = QCheckBox("Trim to the range every energy covers")
        self.trim_box.setToolTip(
            "k scales with sqrt(E), so the lowest-energy rows do not reach as "
            "far as the highest. Off, the ends are missing for those rows; "
            "on, the output is cut back to the range all of them share.")
        out.addRow("", self.trim_box)

        # 3-way angle geometry mode: default "polar" matches existing code
        self.geom_polar = QRadioButton("Polar (default)")
        self.geom_da30 = QRadioButton("Scienta DA30")
        self.geom_mbs = QRadioButton("MBS deflector")
        self.geom_polar.setChecked(True)
        self.geom_polar.setToolTip(
            "Mechanical polar rotation about the slit axis (existing default).")
        self.geom_da30.setToolTip(
            "Scienta DA30 radial electrostatic deflector (Ishida & Shin, RSI 89, 043903).")
        self.geom_mbs.setToolTip(
            "MBS A-1 electrostatic octupole deflector (radially symmetric "
            "mapping α = √(θ²+φ²), kx = k₀ sin(α)·θ/α, ky = k₀ sin(α)·φ/α; "
            "confirmed from A1Soft/CALIB#28 DEFL & LAC tables).")
        geom_row = QWidget()
        geom_box = QHBoxLayout(geom_row)
        geom_box.setContentsMargins(0, 0, 0, 0)
        for btn in (self.geom_polar, self.geom_da30, self.geom_mbs):
            geom_box.addWidget(btn)
        geom_box.addStretch(1)
        out.addRow("Deflector mode", geom_row)

        # Optional photon momentum correction (off by default)
        self.photon_mom_check = QCheckBox("Photon momentum")
        self.photon_mom_check.setChecked(False)
        self.photon_mom_check.setToolTip(
            "Off by default. Subtract the in-plane photon momentum "
            "k_hv * sin(incidence) = (hv / 1973.27) * sin(incidence).")
        self.hv_box = QDoubleSpinBox()
        self.hv_box.setRange(0.0, 20000.0)
        self.hv_box.setDecimals(2)
        self.hv_box.setSuffix(" eV")
        self.hv_box.setValue(self._photon_energy_from_file())
        self.hv_box.setEnabled(False)
        self.incidence_box = QDoubleSpinBox()
        self.incidence_box.setRange(0.0, 89.9)
        self.incidence_box.setDecimals(1)
        self.incidence_box.setSuffix("°")
        self.incidence_box.setValue(45.0)
        self.incidence_box.setEnabled(False)
        ph_row = QWidget()
        ph_box = QHBoxLayout(ph_row)
        ph_box.setContentsMargins(0, 0, 0, 0)
        ph_box.addWidget(self.photon_mom_check)
        ph_box.addWidget(QLabel("hν"))
        ph_box.addWidget(self.hv_box)
        ph_box.addWidget(QLabel("inc."))
        ph_box.addWidget(self.incidence_box)
        ph_box.addStretch(1)
        out.addRow("", ph_row)
        self.photon_mom_check.toggled.connect(self.hv_box.setEnabled)
        self.photon_mom_check.toggled.connect(self.incidence_box.setEnabled)

        # Only for a setting that defines no grid at all; the values
        # themselves are in the boxes.
        self.grid_note = QLabel("")
        self.grid_note.setWordWrap(True)
        out.addRow("", self.grid_note)
        layout.addWidget(out_group)

        self.geometry_note = QLabel("")
        self.geometry_note.setWordWrap(True)
        self.geometry_note.setMinimumHeight(52)
        self.geometry_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.geometry_note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Convert")
        buttons.button(QDialogButtonBox.Cancel).setText("Close")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        # Outside the scroll area: Convert must not be something to scroll
        # down for.
        buttons.setContentsMargins(8, 4, 8, 8)
        outer.addWidget(buttons)
        self.resize(self.sizeHint().width() + 40, 740)

        for radio in (self.by_count, self.by_resolution):
            radio.toggled.connect(self._update_grid_mode)
        for radio in (self.geom_polar, self.geom_da30, self.geom_mbs):
            radio.toggled.connect(self._refresh)
        for box in (self.gamma_defl, self.gamma_slit, self.azimuth_box,
                    self.deflector_box, self.energy_offset_box,
                    self.nk_box, self.ne_box, self.dk_box, self.de_box,
                    self.hv_box, self.incidence_box):
            box.valueChanged.connect(self._refresh)
        for box in (self.radial_box, self.trim_box, self.advanced,
                    self.energy_offset_check, self.photon_mom_check):
            box.toggled.connect(self._refresh)

        # Γ's slit angle as a line on the cut, both ways: drag it, or type.
        start = 0.0 if self.slit.min() <= 0.0 <= self.slit.max() \
            else float(np.median(self.slit))
        self.gamma_slit.setValue(start)
        self.gamma_line = pg.InfiniteLine(
            pos=start, angle=90, movable=True,
            pen=pg.mkPen("#e8413c", width=2),
            label="Γ", labelOpts={"position": 0.95, "color": "#e8413c"})
        self.gamma_line.setZValue(30)
        window.view.view_box.addItem(self.gamma_line, ignoreBounds=True)
        self.gamma_line.sigPositionChanged.connect(self._line_moved)
        self.gamma_slit.valueChanged.connect(self._slit_typed)
        self.finished.connect(lambda *_: self._remove_line())

        from arpes_viewer.tools.runtime import remembered
        self.restored = remembered.recall(self.REMEMBERED, self._shape())
        if self.restored:
            self.restore(self.restored)
        self._update_grid_mode()

    def _photon_energy_from_file(self) -> float:
        info = getattr(getattr(self.window_, "data", None), "scan", None)
        info = getattr(info, "info", None) or {}
        for key in ("photon_energy_eV", "photon_energy", "hv", "MBS.hv",
                    "antares.photon_energy_eV", "cassiopee.photon_energy_eV"):
            val = info.get(key)
            if isinstance(val, (int, float)) and np.isfinite(val) and val > 0:
                return float(val)
        return 0.0

    def selected_geometry(self) -> str:
        if self.geom_da30.isChecked():
            return "da30"
        if self.geom_mbs.isChecked():
            return "mbs"
        return "polar"

    # -- the line on the cut ---------------------------------------------------
    def _line_moved(self, *_):
        value = float(self.gamma_line.value())
        if abs(value - self.gamma_slit.value()) > 1e-9:
            self.gamma_slit.setValue(value)

    def _slit_typed(self, value):
        if abs(float(self.gamma_line.value()) - value) > 1e-9:
            self.gamma_line.blockSignals(True)
            self.gamma_line.setValue(float(value))
            self.gamma_line.blockSignals(False)

    def _remove_line(self):
        try:
            self.window_.view.view_box.removeItem(self.gamma_line)
        except (RuntimeError, AttributeError):
            pass                     # the window went first

    # -- remembered between cuts of one size ------------------------------
    #: the key the settings are remembered under (tools.runtime.remembered)
    REMEMBERED = "cut_k_conversion"

    def _shape(self):
        return (self.slit.size, self.energy.size)

    def remembered_settings(self) -> dict:
        """What carries over to the next cut of this size: where Γ is, the
        Advanced choice and angles, and the output -- not the deflector
        angle or the energy offset, which belong to each file."""
        return {"gamma_slit": self.gamma_slit.value(),
                "advanced": self.advanced.isChecked(),
                "gamma_defl": self.gamma_defl.value(),
                "azimuth": self.azimuth_box.value(),
                "radial": self.radial_box.isChecked(),
                "trim": self.trim_box.isChecked(),
                "by_count": self.by_count.isChecked(),
                "nk": self.nk_box.value(), "ne": self.ne_box.value(),
                "dk": self.dk_box.value(), "de": self.de_box.value(),
                "geometry": self.selected_geometry(),
                "photon_momentum": self.photon_mom_check.isChecked(),
                "incidence_deg": self.incidence_box.value()}

    def restore(self, settings: dict):
        boxes = {"gamma_slit": self.gamma_slit, "gamma_defl": self.gamma_defl,
                 "azimuth": self.azimuth_box, "nk": self.nk_box,
                 "ne": self.ne_box, "dk": self.dk_box, "de": self.de_box,
                 "incidence_deg": self.incidence_box}
        for name, box in boxes.items():
            if name in settings:
                box.blockSignals(True)
                box.setValue(type(box.value())(settings[name]))
                box.blockSignals(False)
        self._slit_typed(self.gamma_slit.value())
        for name, box in (("advanced", self.advanced), ("radial", self.radial_box),
                          ("trim", self.trim_box),
                          ("photon_momentum", self.photon_mom_check)):
            if name in settings:
                box.setChecked(bool(settings[name]))
        geom = settings.get("geometry", "polar")
        {"polar": self.geom_polar, "da30": self.geom_da30,
         "mbs": self.geom_mbs}.get(geom, self.geom_polar).setChecked(True)
        if "by_count" in settings:
            (self.by_count if settings["by_count"] else self.by_resolution).setChecked(True)
        self.source_note.setText("Settings from the last conversion of a cut "
                                 "of this size.")

    def accept(self):
        from arpes_viewer.tools.runtime import remembered
        remembered.remember(self.REMEMBERED, self._shape(),
                            self.remembered_settings())
        super().accept()

    # -- small builders ----------------------------------------------------
    @staticmethod
    def _angle_box(tip: str):
        box = QDoubleSpinBox()
        box.setDecimals(3)
        box.setRange(-180.0, 180.0)
        box.setSingleStep(0.5)
        box.setToolTip(tip)
        return box

    @staticmethod
    def _count_box(value: int, tip: str):
        box = QSpinBox()
        box.setRange(2, 20000)
        box.setValue(int(value))
        box.setToolTip(tip)
        return box

    @staticmethod
    def _resolution_box(value, decimals, unit, tip):
        box = QDoubleSpinBox()
        box.setDecimals(decimals)
        box.setRange(10.0 ** -decimals, 1e6)
        box.setSingleStep(10.0 ** -(decimals - 1))
        box.setValue(value)
        box.setToolTip(f"{tip} In {unit}.")
        return box

    def _default_name(self) -> str:
        base = f"{self.window_.filename} [k]"
        taken = set(self.window_.existing_names())
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    def output_name(self) -> str:
        return self.name_box.text().strip() or self._default_name()

    # -- inheriting an alignment -------------------------------------------
    def from_converted_map(self):
        """Take Γ's angles from a Map converted earlier in this session.

        The Map conversion's theta/phi offsets *are* Γ's angles -- the
        user picked the point that became k = (0, 0) -- so they transfer to
        any cut taken in the same alignment without being measured again.
        """
        entries = getattr(self.window_, "_dataset_entries", None)
        loader = getattr(self.window_, "_dataset_loader", None)
        if not callable(entries) or not callable(loader):
            QMessageBox.information(self, "Cut k conversion",
                                     "No dataset list is available here.")
            return None
        candidates = [(label, key) for label, key in entries()
                      if label.rstrip().endswith("[k_map]")]
        if not candidates:
            QMessageBox.information(
                self, "Cut k conversion",
                "No converted map is in the list yet. Convert a map of this "
                "sample first ('Convert to momentum (k)' in the map viewer), then come back — or "
                "type Γ's angles below.")
            return None
        labels = [label for label, _ in candidates]
        choice, ok = QInputDialog.getItem(self, "Inherit Γ from a map",
                                           "Converted map:", labels, 0, False)
        if not ok:
            return None
        key = candidates[labels.index(choice)][1]
        try:
            data = loader(key)
        except Exception as exc:
            QMessageBox.warning(self, "Cut k conversion",
                                 f"That map could not be read:\n{exc}")
            return None
        return self.adopt_alignment(data, choice)

    def adopt_alignment(self, data, label: str = ""):
        """Copy a converted map's k-space origin into the boxes, and say how
        far the two measurements' manipulator angles agree."""
        info = dict(getattr(data.scan, "info", {}) or {})
        try:
            theta = float(info["kconv.theta_offset_deg"])
            phi = float(info["kconv.phi_offset_deg"])
        except (KeyError, TypeError, ValueError):
            QMessageBox.warning(
                self, "Cut k conversion",
                "That dataset does not record a k conversion, so there is no "
                "Γ to inherit from it.")
            return None
        azimuth = float(info.get("kconv.azimuth_deg", 0.0))
        for box, value in ((self.gamma_defl, theta), (self.gamma_slit, phi),
                           (self.azimuth_box, azimuth)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self._slit_typed(phi)
        self.advanced.setChecked(True)

        mine = sample_rotations(self.window_.data)
        theirs = sample_rotations(data)
        shared = sorted(set(mine) & set(theirs))
        drift = {name: mine[name] - theirs[name] for name in shared
                 if abs(mine[name] - theirs[name]) > 0.01}
        note = f"Γ taken from {label or 'a converted map'}."
        if drift:
            note += (" ⚠ The manipulator moved between the two: "
                     + ", ".join(f"{name} by {value:+.3f}°"
                                 for name, value in drift.items())
                     + ". The inherited angles are only right if that motion "
                       "does not change where Γ sits — check, or "
                       "correct the angles by hand.")
        elif shared:
            note += (" The manipulator was in the same position for both ("
                     + ", ".join(f"{name} {mine[name]:.3f}°"
                                 for name in shared) + ").")
        self.source_note.setText(note)
        self._refresh()
        return theta, phi, azimuth

    # -- the output grid ----------------------------------------------------
    def _update_grid_mode(self, *_):
        by_count = self.by_count.isChecked()
        for box in (self.nk_box, self.ne_box):
            box.setEnabled(by_count)
        for box in (self.dk_box, self.de_box):
            box.setEnabled(not by_count)
        self._refresh()

    def geometry(self) -> dict:
        """The conversion's geometry. Without Advanced, Γ is on the cut:
        its deflector angle is the cut's own, and no rotation is applied."""
        advanced = self.advanced.isChecked()
        return {
            "deflector_deg": self.deflector_box.value(),
            "gamma_deflector_deg": (self.gamma_defl.value() if advanced
                                    else self.deflector_box.value()),
            "gamma_slit_deg": self.gamma_slit.value(),
            "azimuth_deg": self.azimuth_box.value() if advanced else 0.0,
            "energy_offset_eV": self.energy_rows.offset(),
            "geometry": self.selected_geometry(),
            "photon_momentum": self.photon_mom_check.isChecked(),
            "hv_eV": self.hv_box.value(),
            "incidence_deg": self.incidence_box.value(),
        }

    def k_extent(self):
        from arpes_viewer.tools.momentum.cutk import cut_extent
        try:
            return cut_extent(self.slit, self.energy,
                              radial=self.radial_box.isChecked(),
                              trim=self.trim_box.isChecked(), **self.geometry())
        except Exception:
            return None

    def grid_counts(self):
        """(n_k, n_E), whichever way the user asked for them."""
        if self.by_count.isChecked():
            return int(self.nk_box.value()), int(self.ne_box.value())
        extent = self.k_extent()
        if extent is None:
            raise ValueError("the settings do not define a k range yet")
        lo, hi = extent
        n_k = int(round((hi - lo) / self.dk_box.value())) + 1
        span_meV = abs(float(self.energy[-1] - self.energy[0])) * 1000.0
        n_e = int(round(span_meV / self.de_box.value())) + 1
        return max(n_k, 2), max(n_e, 2)

    def settings(self) -> dict:
        n_k, n_energy = self.grid_counts()
        settings = dict(self.geometry())
        settings.update({"n_k": n_k, "n_energy": n_energy,
                         "radial": self.radial_box.isChecked(),
                         "trim": self.trim_box.isChecked(),
                         OUTPUT_EF_KEY: self.energy_rows.fermi_level()})
        return settings

    # -- what the settings would give --------------------------------------
    def _refresh(self, *_):
        try:
            n_k, n_e = self.grid_counts()
            extent = self.k_extent()
        except Exception as exc:
            self.grid_note.setText(str(exc))
            self.geometry_note.setText("")
            return
        if extent is None:
            self.grid_note.setText("These settings do not define a k range.")
            self.geometry_note.setText("")
            return
        lo, hi = extent
        self.grid_note.setText("")
        # The greyed half of the grid shows what the typed half works out
        # to, so it never holds a stale number that looks like a result.
        span_meV = abs(float(self.energy[-1] - self.energy[0])) * 1000.0
        if self.by_count.isChecked():
            shown = ((self.dk_box, (hi - lo) / max(n_k - 1, 1)),
                     (self.de_box, span_meV / max(n_e - 1, 1)))
        else:
            shown = ((self.nk_box, n_k), (self.ne_box, n_e))
        for box, value in shown:
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.geometry_note.setText(self.describe_geometry(lo, hi))

    def describe_geometry(self, lo: float, hi: float) -> str:
        """Everything the axes cannot say: how far off Γ this cut runs,
        and how much of an idealisation "a line at constant k⊥" is for it.

        The conversion itself follows the exact arc, so the variation below
        is not an error in the result -- it is how much the *description* of
        the cut as one number is rounded. Said that way round, because the
        obvious reading of a number like that is "my conversion is wrong by
        this much", and it is not.
        """
        from arpes_viewer.tools.momentum.cutk import cut_momenta
        try:
            _k_par, k_perp = cut_momenta(self.slit, self.energy, **self.geometry())
        except Exception as exc:
            return str(exc)
        perp = np.abs(k_perp)
        try:
            n_k = self.grid_counts()[0]
        except Exception:
            n_k = max(self.slit.size, 2)
        pixel = abs(hi - lo) / max(n_k - 1, 1)

        if perp.max() < 1e-6:
            return (f"k from {lo:+.4g} to {hi:+.4g} Å⁻¹. This cut "
                    f"runs through Γ, so k∥ is the distance from it.")
        spread = float(perp.max() - perp.min())
        text = (f"k from {lo:+.4g} to {hi:+.4g} Å⁻¹. The cut runs "
                f"{perp.mean():.4g} Å⁻¹ from Γ, varying by "
                f"{spread:.4g} Å⁻¹ along it and across the energy "
                f"window — the conversion follows the exact arc, so that is "
                f"how much \"a line at constant k⊥\" is an idealisation, not "
                f"an error. One output point is {pixel:.4g} Å⁻¹.")
        if spread > 0.05:
            text += (" ⚠ At that size the cut is a visibly curved path "
                     "through the zone; compare it with a calculation along "
                     "the same arc, not a straight line.")
        return text

    def closeEvent(self, event):
        self.window_._cut_k_dialog = None
        super().closeEvent(event)
