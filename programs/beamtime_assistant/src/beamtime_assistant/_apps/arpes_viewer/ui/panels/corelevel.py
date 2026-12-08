"""
ui/panels/corelevel.py
======================
The core-level check of a cut, from the main list's right-click menu and
the tool panel: what element and orbital each peak of the angle-integrated
EDC is.

On opening (:func:`start`) only the Fermi level is asked for:
:class:`EnergyReferenceDialog` comes with E_F fitted on the edge (hν − W
where the window does not hold it), to check or change; then
:class:`CoreLevelWindow` shows the raw EDC on the binding-energy scale. The person marks the peaks -- a click
adds one, refined by a local fit; its line can then be dragged -- and:

* :class:`ElementWindow`, beside it, guesses the elements from the marked
  peaks (:func:`tools.spectra.corelevel.guess_elements`), spin-orbit
  doublets included; the sample's elements are typed there, so the others
  read as contamination. Its *Peak table...* opens :class:`PeakTableDialog`
  -- every tabulated level, filtered by element and range.
* :class:`ZoomWindow` -- a range of the EDC with a cursor and the second
  derivative, where every peak of the range is fitted together
  (:func:`tools.spectra.corelevel.fit_multiplet`).
* :class:`EnergyReferenceDialog` -- the photon energy, the work function
  and the Fermi level, to check or change (*Energy reference...*).

The analysis itself is :mod:`tools.spectra.corelevel`, with no Qt in it.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QGuiApplication
from PyQt5.QtWidgets import (QDialog, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QFormLayout, QLabel, QLineEdit,
                             QPushButton, QCheckBox, QComboBox, QAbstractItemView,
                             QDialogButtonBox, QTableWidget, QTableWidgetItem,
                             QHeaderView, QSplitter, QPlainTextEdit,
                             QMessageBox, QInputDialog)

import arpes_viewer.tools.spectra.corelevel as CL
from arpes_viewer.ui.panels.process import spin
from arpes_viewer.ui.viewers.widgets import strip_stock_menu

#: Plot symbol of a found peak and of one added by hand.
FOUND_SYMBOL, MANUAL_SYMBOL = "o", "d"

#: The level picked in the peak table, drawn on the plots.
PREVIEW_COLOUR = "#b0228c"

#: Marker colour of each status, on the plot and in the table.
#: Colour of a guessed peak or element, by its role.
ROLE_COLOURS = {
    "sample": "#2f7a3f",
    "contamination": "#bd4921",
    "candidate": "#1f6f8b",
    "unexplained": "#8a8a8a",
}
#: The components of a multi-peak fit.
COMPONENT_COLOURS = ("#1f6f8b", "#2f7a3f", "#b0228c", "#c47f00", "#5a4fcf",
                     "#bd4921")

STATUS_COLOURS = {
    "sample": "#2f7a3f",
    "ambiguous": "#1f6f8b",
    "uncertain": "#c47f00",
    "unexplained": "#bd4921",
}

LAST_USED_NAME = "corelevel.json"


def plotted_counts(values, intensity, log: bool):
    """Intensities as plotted: log10 on a log axis, where what is not
    positive is put just below the smallest positive count of
    ``intensity``."""
    values = np.asarray(values, dtype=float)
    if not log:
        return values
    intensity = np.asarray(intensity, dtype=float)
    positive = intensity[np.isfinite(intensity) & (intensity > 0)]
    floor = 0.5 * float(positive.min()) if positive.size else 1e-3
    with np.errstate(invalid="ignore"):
        return np.log10(np.where(values > floor, values, floor))


def _last_used_path() -> str:
    folder = os.environ.get("ARPES_VIEWER_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".arpes_viewer")
    return os.path.join(folder, LAST_USED_NAME)


def load_last_used() -> dict:
    """The settings the check was last run with, or ``{}``."""
    try:
        with open(_last_used_path(), encoding="utf-8") as handle:
            settings = json.load(handle)
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def save_last_used(settings: dict) -> None:
    path = _last_used_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(settings, handle, indent=1)
    except OSError:
        pass


# --------------------------------------------------------------------------
# The energy reference
# --------------------------------------------------------------------------
class EnergyReferenceDialog(QDialog):
    """Show, and let the user change, what the binding energies hang on."""

    def __init__(self, energy, intensity, energy_label: str, info: dict,
                 parent=None, *, temperature: float = 30.0, reference=None):
        super().__init__(parent)
        self.setWindowTitle("Core-level check: energy reference")
        self.energy = np.asarray(energy, dtype=float)
        self.intensity = np.asarray(intensity, dtype=float)
        self.temperature = float(temperature)
        self.estimate = None
        hv = CL.photon_energy_of(info)
        work = CL.work_function_of(info)
        scale = CL.detect_scale(self.energy, energy_label, hv)
        if reference is not None:
            hv, work, scale = reference.photon_energy, reference.work_function, \
                reference.scale

        layout = QVBoxLayout(self)
        intro = QLabel(
            "The binding energies are measured from the Fermi level. E_F was "
            "looked for in the integrated EDC; where the window does not hold "
            "the edge it is put at hν − W. Check the numbers, change any that "
            "are wrong, then press Continue.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.scale_box = QComboBox()
        for name in CL.SCALES:
            self.scale_box.addItem(CL.SCALE_LABELS[name], name)
        self.scale_box.setCurrentIndex(CL.SCALES.index(scale))
        self.scale_box.setToolTip(f"The axis is labelled “{energy_label}”.")
        form.addRow("Energy axis is", self.scale_box)
        self.hv_box = spin(hv or 0.0, 0.0, 20000.0, 0.1, 3, " eV")
        self.hv_box.setSpecialValueText("unknown")
        self.hv_box.setToolTip(
            "From the file. Needed to place E_F when the window does not "
            "hold the edge, and to recognise higher-order light. 0 = unknown.")
        form.addRow("Photon energy hν", self.hv_box)
        self.work_box = spin(work, 0.0, 10.0, 0.05, 3, " eV")
        self.work_box.setToolTip("The analyser work function W: E_F (kinetic) "
                                 "= hν − W.")
        form.addRow("Work function W", self.work_box)
        self.ef_box = spin(0.0, -1e6, 1e6, 0.01, 4, " eV")
        self.ef_box.setToolTip("Where the Fermi level is on the data's own "
                               "energy axis.")
        form.addRow("E_F on the axis", self.ef_box)
        layout.addLayout(form)

        row = QHBoxLayout()
        self.find_button = QPushButton("Find E_F in the data")
        self.find_button.clicked.connect(self.find_edge)
        self.expected_button = QPushButton("E_F = hν − W")
        self.expected_button.setToolTip("Put E_F where the photon energy and "
                                        "the work function say it is.")
        self.expected_button.clicked.connect(self.use_expected)
        row.addWidget(self.find_button)
        row.addWidget(self.expected_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.message)

        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(200)
        self.plot.setLabel("bottom", energy_label)
        self.plot.setLabel("left", "counts (angle-integrated)")
        strip_stock_menu(self.plot.getPlotItem())
        self.curve = self.plot.plot(self.energy, self.intensity,
                                    pen=pg.mkPen("#1f6f8b", width=1.5))
        self.model = self.plot.plot(pen=pg.mkPen("#bd4921", width=2))
        self.ef_line = pg.InfiniteLine(angle=90, movable=True,
                                       pen=pg.mkPen("#2f7a3f", width=2,
                                                    style=Qt.DashLine))
        self.ef_line.setToolTip("E_F: drag it, or type the value above.")
        self.plot.addItem(self.ef_line, ignoreBounds=True)
        self.ef_line.sigPositionChanged.connect(
            lambda line: self.ef_box.setValue(float(line.value())))
        self.ef_box.valueChanged.connect(self._ef_changed)
        layout.addWidget(self.plot, stretch=1)

        self.check_label = QLabel("")
        self.check_label.setWordWrap(True)
        layout.addWidget(self.check_label)
        self.hv_box.valueChanged.connect(self._update_check)
        self.work_box.valueChanged.connect(self._update_check)
        self.scale_box.currentIndexChanged.connect(lambda *_: self.find_edge())

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Continue")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(560, 620)

        if reference is not None:
            self.ef_box.setValue(reference.fermi_level)
            self.message.setText("The reference the last analysis used.")
            self._zoom()
        else:
            self.find_edge()

    # -- values ------------------------------------------------------------
    def scale(self) -> str:
        return self.scale_box.currentData()

    def photon_energy(self):
        value = self.hv_box.value()
        return value if value > 0 else None

    def reference(self) -> CL.EnergyReference:
        return CL.EnergyReference(self.scale(), self.ef_box.value(),
                                  self.photon_energy(), self.work_box.value())

    # -- actions -----------------------------------------------------------
    def find_edge(self):
        self.estimate = CL.locate_fermi_edge(
            self.energy, self.intensity, self.scale(),
            photon_energy=self.photon_energy(),
            work_function=self.work_box.value(),
            temperature=self.temperature)
        level = self.estimate.level
        if level is None or not np.isfinite(level):
            level = float(self.energy[-1]) if self.scale() == "kinetic" else 0.0
        self.ef_box.setValue(level)
        fit = self.estimate.fit
        if fit is not None and self.scale() != "binding":
            lo, hi = fit.window
            e = self.energy[(self.energy >= lo) & (self.energy <= hi)]
            self.model.setData(e, fit.model(e))
        else:
            self.model.setData([], [])
        prefix = "" if self.estimate.found else "⚠ "
        self.message.setText(prefix + self.estimate.message)
        self._zoom()
        return self.estimate

    def use_expected(self):
        expected = CL.expected_fermi_level(self.scale(), self.photon_energy(),
                                           self.work_box.value())
        if expected is None:
            QMessageBox.information(self, "Energy reference",
                                    "Type the photon energy first.")
            return
        self.ef_box.setValue(expected)
        self.message.setText(f"E_F put at {expected:.3f} eV "
                             + ("(hν − W)." if self.scale() == "kinetic"
                                else "(the axis is already referred to E_F)."))
        self._zoom()

    def _ef_changed(self, value):
        if abs(self.ef_line.value() - value) > 1e-9:
            self.ef_line.blockSignals(True)
            self.ef_line.setValue(value)
            self.ef_line.blockSignals(False)
        self._update_check()

    def _zoom(self):
        """Show the edge when it is in the window, the whole EDC when not."""
        level = self.ef_box.value()
        lo, hi = float(self.energy.min()), float(self.energy.max())
        if lo - 1 <= level <= hi + 1 and (hi - lo) > 8:
            self.plot.setXRange(level - 3, level + 1.5, padding=0)
            near = (self.energy >= level - 3) & (self.energy <= level + 1.5)
            if near.any():
                values = self.intensity[near]
                self.plot.setYRange(float(np.nanmin(values)),
                                    float(np.nanmax(values)), padding=0.05)
        else:
            self.plot.autoRange()

    def _update_check(self, *_):
        reference = self.reference()
        texts = []
        implied = reference.implied_work_function()
        if implied is not None:
            texts.append(f"hν − E_F = {implied:.3f} eV (should be the work "
                         f"function, typically 4–5 eV).")
            if not 3.5 <= implied <= 5.5:
                texts.append("⚠ That is not a plausible work function: the "
                             "photon energy or E_F is off.")
        b = reference.binding(self.energy)
        texts.append(f"Binding-energy window: {np.nanmin(b):.2f} to "
                     f"{np.nanmax(b):.2f} eV.")
        if reference.max_binding is not None and np.nanmax(b) > reference.max_binding + 1:
            texts.append(f"The window goes deeper than hν − W = "
                         f"{reference.max_binding:.1f} eV, which only "
                         f"higher-order light reaches.")
        self.check_label.setText(" ".join(texts))

    def _accept(self):
        if not np.isfinite(self.ef_box.value()):
            return
        self.accept()


# --------------------------------------------------------------------------
# The core-level window and its element window
# --------------------------------------------------------------------------
class CoreLevelWindow(QMainWindow):
    """The angle-integrated EDC on the binding-energy scale, and the peaks
    the person marks on it.

    It opens on the raw EDC, its energy reference set by a fit of the Fermi
    edge (:func:`auto_reference`): nothing is searched for or assigned on
    its own. A peak is added by a click (*Click to add peak*, or a
    double-click at any time), refined by a local fit, and can then be
    dragged. What the marked peaks are is guessed in a window of its own,
    :class:`ElementWindow`, beside this one -- where the sample's elements
    are typed, so the other elements found read as contamination.
    """

    datasetsCreated = pyqtSignal(list)
    closed = pyqtSignal(object)
    #: the peaks changed (added, moved, removed) or the reference did
    analysed = pyqtSignal()
    #: (binding energy or None, label): the level picked in the peak table
    previewChanged = pyqtSignal(object, str)

    COLUMNS = ("#", "E_B (eV)", "Counts", "Guess")

    def __init__(self, energy, intensity, energy_label: str,
                 reference: CL.EnergyReference, label: str, parent=None, *,
                 settings=None, info=None, source_path="", temperature=30.0,
                 fermi_message: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Core-level check — {label}")
        self.energy = np.asarray(energy, dtype=float)
        self.intensity = np.asarray(intensity, dtype=float)
        self.energy_label = energy_label
        self.reference = reference
        self.label = label
        self.info = dict(info or {})
        self.source_path = source_path
        self.temperature = temperature
        settings = dict(settings or {})
        #: the marked peaks, as positions on the data's own energy axis, so
        #: they follow a change of the energy reference
        self.manual = []
        self.guess = None
        self._lines = []                 # one draggable line per peak
        self._items = []
        self.zooms = []
        self.peak_table = None
        self.preview_energy = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        row = QHBoxLayout()
        self.click_add = QPushButton("Click to add peak")
        self.click_add.setCheckable(True)
        self.click_add.setChecked(True)
        self.click_add.setToolTip(
            "While pressed, a click on the plot marks a peak there (a "
            "double-click always does). Its position is refined by a local "
            "fit; drag its line to move it.")
        self.click_add.toggled.connect(
            lambda on: on and self.range_button.setChecked(False))
        row.addWidget(self.click_add)
        self.remove_button = QPushButton("Remove selected")
        self.remove_button.setToolTip("Drop the peaks selected in the table.")
        self.remove_button.clicked.connect(self.remove_selected)
        row.addWidget(self.remove_button)
        self.reset_button = QPushButton("Clear")
        self.reset_button.setToolTip("Remove every marked peak.")
        self.reset_button.clicked.connect(self.reset_peaks)
        row.addWidget(self.reset_button)
        row.addStretch(1)
        self.log_scale = QCheckBox("Log counts")
        self.log_scale.setChecked(bool(settings.get("log_scale", False)))
        self.log_scale.setToolTip(
            "Logarithmic count axis: weak lines next to a strong one show.")
        self.log_scale.toggled.connect(lambda *_: self._draw())
        row.addWidget(self.log_scale)
        layout.addLayout(row)

        row = QHBoxLayout()
        self.range_button = QPushButton("Select range")
        self.range_button.setCheckable(True)
        self.range_button.setToolTip(
            "Show a band on the plot; drag it and its edges over the range "
            "to look at, then open it in a zoom window.")
        self.range_button.toggled.connect(self._range_toggled)
        row.addWidget(self.range_button)
        self.zoom_button = QPushButton("Zoom window...")
        self.zoom_button.setToolTip(
            "Open the selected range (or, with no range shown, what the "
            "plot shows now) in a window of its own, to fit several peaks.")
        self.zoom_button.clicked.connect(lambda: self.open_zoom())
        row.addWidget(self.zoom_button)
        self.elements_button = QPushButton("Elements...")
        self.elements_button.setToolTip(
            "The window guessing the elements from the marked peaks, where "
            "the sample's elements are typed.")
        self.elements_button.clicked.connect(lambda: self.show_elements())
        row.addWidget(self.elements_button)
        self.reference_button = QPushButton("Energy reference...")
        self.reference_button.setToolTip(
            "Photon energy, work function and Fermi level: what the binding "
            "energies hang on. Fitted on the Fermi edge when the window "
            "opened.")
        self.reference_button.clicked.connect(self.change_reference)
        row.addWidget(self.reference_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.hint = QLabel(fermi_message)
        self.hint.setWordWrap(True)
        self.hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.hint.setStyleSheet("color: #555555;")
        layout.addWidget(self.hint)

        splitter = QSplitter(Qt.Vertical)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Binding energy (eV)")
        self.plot.setLabel("left", "counts (angle-integrated)")
        self.plot.invertX(True)          # the XPS convention: deeper to the left
        strip_stock_menu(self.plot.getPlotItem())
        self.curve = self.plot.plot(pen=pg.mkPen("#33415c", width=1.3))
        self.highlight = pg.InfiniteLine(angle=90, pen=pg.mkPen(
            "#888888", style=Qt.DotLine))
        self.highlight.setVisible(False)
        self.plot.addItem(self.highlight, ignoreBounds=True)
        self.preview = pg.InfiniteLine(angle=90, pen=pg.mkPen(
            PREVIEW_COLOUR, width=1.5, style=Qt.DashLine))
        self.preview.setVisible(False)
        self.plot.addItem(self.preview, ignoreBounds=True)
        self.region = pg.LinearRegionItem(brush=pg.mkBrush(31, 111, 139, 40))
        self.region.setZValue(-5)
        self.region.setVisible(False)
        self.plot.addItem(self.region, ignoreBounds=True)
        self.plot.scene().sigMouseClicked.connect(self._mouse_clicked)
        # room above the tallest peak for its label
        self.plot.getPlotItem().vb.setDefaultPadding(0.12)
        # a peak's line reaches up to the spectrum only: refit on zoom
        self.plot.getPlotItem().vb.sigRangeChanged.connect(
            lambda *_: self._fit_spans())
        splitter.addWidget(self.plot)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        header = self.table.horizontalHeader()
        for column in range(len(self.COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(len(self.COLUMNS) - 1, QHeaderView.Stretch)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._row_selected)
        splitter.addWidget(self.table)
        splitter.setSizes([480, 170])
        layout.addWidget(splitter, stretch=1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.list_button = QPushButton("Add EDC to list")
        self.list_button.setToolTip("List the integrated EDC, on the binding-"
                                    "energy scale, as a dataset of its own.")
        self.list_button.clicked.connect(self.edc_to_list)
        row.addWidget(self.list_button)
        self.copy_button = QPushButton("Copy report")
        self.copy_button.clicked.connect(self.copy_report)
        row.addWidget(self.copy_button)
        layout.addLayout(row)

        self.statusBar()
        # Narrow enough for half a screen; every row can shrink with it.
        self.setMinimumWidth(360)
        self.resize(760, 760)
        self.elements = ElementWindow(self, settings)
        self.refresh()

    # -- the peaks -----------------------------------------------------------
    def binding(self):
        return self.reference.binding(self.energy)

    def peak_energies(self):
        """The marked peaks' binding energies, low to high."""
        return sorted(float(e) for e in self.reference.binding(np.asarray(self.manual, dtype=float))) \
            if self.manual else []

    def _sort(self):
        b = self.reference.binding(np.asarray(self.manual, dtype=float))
        self.manual = [self.manual[i] for i in np.argsort(b)]

    def refresh(self):
        """Guess the elements again and redraw everything."""
        self._sort()
        b = self.binding()
        finite = b[np.isfinite(b)]
        window = (float(finite.min()), float(finite.max())) if finite.size else None
        settings = self.elements.settings()
        self.guess = CL.guess_elements(self.peak_energies(), sample=settings["sample"],
                                       tolerance=settings["tolerance"],
                                       chemical_states=settings["chemical_states"],
                                       window=window)
        self._draw()
        self._fill_table()
        self.elements.show_guess(self.guess)
        n = len(self.manual)
        self.statusBar().showMessage(
            f"{n} peak(s) marked" if n else
            "Click on the plot to mark a peak; drag its line to move it.")
        self.analysed.emit()
        return self.guess

    # kept for the zoom window and scripts
    analyse = refresh

    def add_peak(self, binding: float, label: str = None, refine: bool = True):
        """Mark a peak at ``binding`` eV -- refined by a local fit unless
        ``refine`` is False -- and guess again. Returns the peak's index in
        :meth:`peak_energies`, or None (outside the window, or already
        marked: the second click of a double-click)."""
        binding = float(binding)
        b = self.binding()
        if not np.nanmin(b) <= binding <= np.nanmax(b):
            self.statusBar().showMessage(
                f"{binding:.2f} eV is outside the window "
                f"({np.nanmin(b):.2f} to {np.nanmax(b):.2f} eV)")
            return None
        if refine:
            peak = CL.peak_at(b, self.intensity, binding)
            binding = float(peak.binding)
        if any(abs(binding - e) < 0.05 for e in self.peak_energies()):
            return None
        self.manual.append(float(self.reference.axis(binding)))
        self.refresh()
        index = int(np.argmin(np.abs(np.array(self.peak_energies()) - binding)))
        self.table.selectRow(index)
        self.hint.setText(f"Peak {index + 1} at {binding:.2f} eV — "
                          + CL.describe_candidates(
                              binding, self.elements.settings()["sample"],
                              chemical_states=self.elements.settings()["chemical_states"]))
        return index

    def move_peak(self, index: int, binding: float):
        """Put peak ``index`` at ``binding`` eV (as dragging its line
        does) and guess again."""
        self._sort()
        self.manual[int(index)] = float(self.reference.axis(float(binding)))
        return self.refresh()

    def remove_peaks(self, indices):
        keep = set(range(len(self.manual))) - {int(i) for i in indices}
        self._sort()
        self.manual = [self.manual[i] for i in sorted(keep)]
        return self.refresh()

    def remove_selected(self):
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows:
            self.statusBar().showMessage("Select the peaks to remove first")
            return None
        return self.remove_peaks(rows)

    def reset_peaks(self):
        self.manual = []
        return self.refresh()

    # -- drawing ---------------------------------------------------------------
    def _y(self, values):
        return plotted_counts(values, self.intensity, self.log_scale.isChecked())

    def _peak_colour(self, index):
        if self.guess is None or index >= len(self.guess.peaks):
            return ROLE_COLOURS["unexplained"]
        return ROLE_COLOURS[self.guess.peaks[index].role]

    def _draw(self):
        for item in self._items + self._lines:
            self.plot.removeItem(item)
        self._items, self._lines = [], []
        log = self.log_scale.isChecked()
        self.plot.getAxis("left").setLogMode(log)
        self.plot.setLabel("left", "counts (log scale)" if log
                           else "counts (angle-integrated)")
        b = self.binding()
        order = np.argsort(b)
        self.curve.setData(b[order], self._y(self.intensity[order]))
        for n, energy in enumerate(self.peak_energies()):
            colour = self._peak_colour(n)
            best = self.guess.peaks[n].best if self.guess else None
            guess = best.line.name if best is not None else "?"
            line = pg.InfiniteLine(
                energy, angle=90, movable=True,
                pen=pg.mkPen(colour, width=2),
                hoverPen=pg.mkPen(colour, width=4),
                label=f"{n + 1}: {guess}",
                # at the top of the line, above the peak; neighbours lean
                # opposite ways so a doublet's labels do not overlap
                labelOpts={"position": 1.0, "color": colour,
                           "anchors": [(0.0, 1.0), (0.0, 1.0)] if n % 2 == 0
                           else [(1.0, 1.0), (1.0, 1.0)],
                           "fill": (255, 255, 255, 180)})
            line.setToolTip(f"Peak {n + 1}: drag to move it")
            line.sigPositionChangeFinished.connect(
                lambda item, n=n: self.move_peak(n, float(item.value())))
            line.sigPositionChanged.connect(lambda item: self._fit_span(item))
            self.plot.addItem(line, ignoreBounds=True)
            self._lines.append(line)
        if self.elements.show_levels.isChecked():
            lo, hi = float(np.nanmin(b)), float(np.nanmax(b))
            for line in CL.reference_lines(self.elements.settings()["sample"],
                                           chemical_states=False, window=(lo, hi)):
                item = pg.InfiniteLine(line.energy, angle=90, pen=pg.mkPen(
                    "#9aa5b8", width=1, style=Qt.DashLine))
                item.setToolTip(f"{line.name}: {line.energy:g} eV (Table 1-1)")
                item.setZValue(-10)
                self.plot.addItem(item, ignoreBounds=True)
                self._items.append(item)
        self._fit_spans()

    def _fit_span(self, line):
        """Let ``line`` (a peak's, vertical) run from the bottom of the plot
        up to the spectrum at its energy, not across the whole plot."""
        lo, hi = self.plot.getPlotItem().vb.viewRange()[1]
        if not hi > lo:
            return
        b = self.binding()
        order = np.argsort(b)
        counts = float(np.interp(line.value(), b[order], self.intensity[order]))
        top = float(self._y(np.array([counts]))[0])
        if not np.isfinite(top):
            top = lo
        line.setSpan(0.0, float(np.clip((top - lo) / (hi - lo), 0.03, 1.0)))
        # setSpan keeps the cached extent: recompute it (as a zoom does)
        line.viewTransformChanged()
        line.boundingRect()
        # the label sits at the line's top: tell it the end moved
        for child in line.childItems():
            if hasattr(child, "updatePosition"):
                child.updatePosition()

    def _fit_spans(self):
        for line in self._lines:
            self._fit_span(line)
        if self.highlight.isVisible():
            self._fit_span(self.highlight)

    def _fill_table(self):
        energies = self.peak_energies()
        b = self.binding()
        order = np.argsort(b)
        self.table.setRowCount(len(energies))
        for row, energy in enumerate(energies):
            g = self.guess.peaks[row] if self.guess else None
            guess = (f"{g.label} — {CL.GUESS_ROLE_LABELS[g.role]}" if g and g.best
                     else "?")
            counts = float(np.interp(energy, b[order], self.intensity[order]))
            for column, value in enumerate((str(row + 1), f"{energy:.2f}",
                                            f"{counts:.0f}", guess)):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setForeground(QColor(self._peak_colour(row)))
                    if g is not None and g.alternatives:
                        item.setToolTip("also: " + "; ".join(
                            m.describe() for m in g.alternatives))
                self.table.setItem(row, column, item)

    def _row_selected(self):
        rows = {index.row() for index in self.table.selectedIndexes()}
        energies = self.peak_energies()
        if len(rows) != 1 or not energies:
            self.highlight.setVisible(False)
            return
        row = rows.pop()
        if row < len(energies):
            self.highlight.setValue(energies[row])
            self.highlight.setVisible(True)
            self._fit_span(self.highlight)
            self.elements.select_peak(row)

    def _view_x(self, scene_pos):
        box = self.plot.getPlotItem().vb
        if not box.sceneBoundingRect().contains(scene_pos):
            return None
        return float(box.mapSceneToView(scene_pos).x())

    def _mouse_clicked(self, event):
        if event.button() != Qt.LeftButton:
            return
        if not (self.click_add.isChecked() or event.double()):
            return
        energy = self._view_x(event.scenePos())
        if energy is not None:
            event.accept()
            self.add_peak(energy)

    # -- ranges, the peak table, the zoom windows, the element window ----------
    def view_range(self):
        lo, hi = self.plot.getPlotItem().vb.viewRange()[0]
        return min(lo, hi), max(lo, hi)

    def selected_range(self):
        if self.region.isVisible():
            lo, hi = self.region.getRegion()
            return min(lo, hi), max(lo, hi)
        return self.view_range()

    def _range_toggled(self, on):
        if on:
            self.click_add.setChecked(False)
            lo, hi = self.view_range()
            middle, half = 0.5 * (lo + hi), 0.05 * (hi - lo)
            self.region.setRegion((middle - half, middle + half))
        self.region.setVisible(on)

    def window_range(self):
        b = self.binding()
        return float(np.nanmin(b)), float(np.nanmax(b))

    def open_peak_table(self, window=None):
        if self.peak_table is None:
            self.peak_table = PeakTableDialog(
                self.elements.settings()["sample"], self.elements,
                window=window or self.window_range(),
                chemical_states=self.elements.settings()["chemical_states"])
            self.peak_table.addRequested.connect(
                lambda energy, label: self.add_peak(energy, label, refine=False))
            self.peak_table.previewRequested.connect(self.show_preview)
        elif window is not None:
            self.peak_table.set_range(*window)
        self.peak_table.show()
        self.peak_table.raise_()
        return self.peak_table

    def show_preview(self, energy, label: str = ""):
        self.preview_energy = None if energy is None else float(energy)
        if energy is None:
            self.preview.setVisible(False)
        else:
            self.preview.setValue(float(energy))
            self.preview.setToolTip(f"{label}: {energy:g} eV")
            self.preview.setVisible(True)
        self.previewChanged.emit(self.preview_energy, label)

    def open_zoom(self, lo: float = None, hi: float = None):
        if lo is None or hi is None:
            lo, hi = self.selected_range()
        zoom = ZoomWindow(self, lo, hi)
        self.zooms.append(zoom)
        zoom.closed.connect(lambda z: z in self.zooms and self.zooms.remove(z))
        zoom.show()
        return zoom

    def show_elements(self):
        """Show the element window, beside this one the first time."""
        window = self.elements
        if not window.isVisible():
            if not window.placed:
                frame = self.frameGeometry()
                window.move(frame.right() + 8, frame.top())
                window.placed = True
            window.show()
        window.raise_()
        return window

    def showEvent(self, event):
        super().showEvent(event)
        if not self.elements.placed:
            self.show_elements()

    # -- the buttons -----------------------------------------------------------
    def change_reference(self):
        dialog = EnergyReferenceDialog(self.energy, self.intensity,
                                       self.energy_label, self.info, self,
                                       temperature=self.temperature,
                                       reference=self.reference)
        if dialog.exec_() != QDialog.Accepted:
            return None
        return self.set_reference(dialog.reference())

    def set_reference(self, reference):
        """A new energy reference; the peaks keep their places on the data."""
        self.reference = reference
        return self.refresh()

    def edc_to_list(self):
        from arpes_viewer.ui.viewers.curves import curve_dataset

        b = self.binding()
        order = np.argsort(b)
        ref = self.reference
        name = f"{self.label} [EDC core-level]"
        data = curve_dataset(
            "edc", b[order], self.intensity[order][:, None], ["EDC"],
            x_label="Binding energy (eV)",
            value_label="Intensity (angle-integrated)", name=name,
            step="core_level_edc",
            parameters={"elements": ", ".join(self.elements.settings()["sample"]),
                        "scale": ref.scale, "fermi_level": ref.fermi_level,
                        "photon_energy": ref.photon_energy or 0.0,
                        "work_function": ref.work_function,
                        "peaks": ", ".join(f"{e:.2f}" for e in self.peak_energies())},
            prefix="corelevel", source_info=self.info,
            source_path=self.source_path, source=self.label)
        self.datasetsCreated.emit([data])
        self.statusBar().showMessage(f"Added “{name}” to the list")
        return data

    def copy_report(self):
        text = self.report_text()
        QGuiApplication.clipboard().setText(text)
        self.statusBar().showMessage("Report copied to the clipboard")
        return text

    def report_text(self) -> str:
        ref = self.reference
        head = (f"Core-level check of {self.label}: E_F at {ref.fermi_level:.3f} eV "
                f"on the axis ({CL.SCALE_LABELS[ref.scale]})"
                + (f", hν = {ref.photon_energy:g} eV" if ref.photon_energy else "")
                + f", W = {ref.work_function:g} eV.")
        return head + "\n" + (self.guess.text() if self.guess else "")

    def _settings(self) -> dict:
        return {**self.elements.settings_to_save(),
                "log_scale": self.log_scale.isChecked()}

    def closeEvent(self, event):
        for zoom in list(self.zooms):
            zoom.close()
        if self.peak_table is not None:
            self.peak_table.close()
        self.elements.close()
        save_last_used({**load_last_used(), **self._settings()})
        self.closed.emit(self)
        super().closeEvent(event)


class ElementWindow(QWidget):
    """Beside the core-level window: what the marked peaks are.

    The sample's elements are typed here (symbols or a formula); the
    elements the peaks point to are listed with their evidence -- which
    peaks, which doublets (a 3p, 3d or 4f is two peaks at a tabulated
    splitting; both marked counts for the element, one missing counts
    against it) -- as *sample* or, for the others, *contamination?*. Below,
    each peak with its best level and the alternatives.
    """

    ELEMENT_COLUMNS = ("Element", "Role", "Score", "Evidence")
    PEAK_COLUMNS = ("#", "E_B (eV)", "Guess", "Role", "Also possible")

    def __init__(self, owner: CoreLevelWindow, settings=None):
        super().__init__(owner, Qt.Window)
        self.owner = owner
        self.placed = False
        settings = dict(settings or {})
        self.setWindowTitle(f"Elements — {owner.label}")
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.sample_box = QLineEdit(str(settings.get("elements", "")))
        self.sample_box.setPlaceholderText("the sample's elements, e.g. NbSCl")
        self.sample_box.setToolTip(
            "Symbols in any order (Nb, S, Cl) or a formula (NbSCl, Bi2Se3). "
            "Peaks of these elements are the sample's; the others' read as "
            "contamination.")
        self.sample_box.textChanged.connect(lambda *_: self._changed())
        form.addRow("Sample", self.sample_box)
        self.parsed = QLabel("")
        self.parsed.setWordWrap(True)
        form.addRow("", self.parsed)
        row = QHBoxLayout()
        self.tolerance = spin(float(settings.get("guess_tolerance", CL.GUESS_EV)),
                              0.05, 5.0, 0.05, 2, " eV")
        self.tolerance.setToolTip("How far a marked peak may be from a level "
                                  "and still count for it.")
        self.tolerance.valueChanged.connect(lambda *_: self._changed())
        row.addWidget(self.tolerance)
        self.chemical = QCheckBox("Chemical states")
        self.chemical.setChecked(bool(settings.get("chemical_states", True)))
        self.chemical.setToolTip("Compare typical solid-state values (oxides, "
                                 "chlorides, carbon species...) too.")
        self.chemical.toggled.connect(lambda *_: self._changed())
        row.addWidget(self.chemical)
        row.addStretch(1)
        form.addRow("Match within", row)
        layout.addLayout(form)

        row = QHBoxLayout()
        self.show_levels = QCheckBox("Sample's levels on the plot")
        self.show_levels.setChecked(True)
        self.show_levels.toggled.connect(lambda *_: owner.refresh())
        row.addWidget(self.show_levels)
        row.addStretch(1)
        self.table_button = QPushButton("Peak table...")
        self.table_button.setToolTip(
            "Every tabulated level, filtered by element and binding-energy "
            "range: look a peak up, show a level on the plot, add it.")
        self.table_button.clicked.connect(lambda: owner.open_peak_table())
        row.addWidget(self.table_button)
        layout.addLayout(row)

        splitter = QSplitter(Qt.Vertical)
        self.element_table = self._table(self.ELEMENT_COLUMNS)
        splitter.addWidget(self.element_table)
        self.peak_table = self._table(self.PEAK_COLUMNS)
        self.peak_table.itemSelectionChanged.connect(self._peak_selected)
        splitter.addWidget(self.peak_table)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(120)
        splitter.addWidget(self.notes)
        layout.addWidget(splitter, stretch=1)
        self.setMinimumWidth(320)
        self.resize(520, 700)
        self._update_parsed()

    @staticmethod
    def _table(columns):
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        header = table.horizontalHeader()
        for column in range(len(columns) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(len(columns) - 1, QHeaderView.Stretch)
        table.setWordWrap(False)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        return table

    def settings(self) -> dict:
        return {"sample": CL.parse_elements(self.sample_box.text())[0],
                "tolerance": self.tolerance.value(),
                "chemical_states": self.chemical.isChecked()}

    def settings_to_save(self) -> dict:
        return {"elements": self.sample_box.text(),
                "guess_tolerance": self.tolerance.value(),
                "chemical_states": self.chemical.isChecked()}

    def set_sample(self, text: str):
        self.sample_box.setText(text)

    def _update_parsed(self):
        elements, unknown = CL.parse_elements(self.sample_box.text())
        text = ("Sample: " + ", ".join(elements)) if elements else \
            "No sample given: every element is a candidate."
        if unknown:
            text += "  ⚠ not an element: " + ", ".join(unknown)
        self.parsed.setText(text)

    def _changed(self):
        self._update_parsed()
        if self.owner.peak_table is not None:
            self.owner.peak_table.sample = self.settings()["sample"]
            self.owner.peak_table.refresh()
        self.owner.refresh()

    def show_guess(self, guess):
        self.guess = guess
        rows = guess.elements if guess else []
        self.element_table.setRowCount(len(rows))
        for row, g in enumerate(rows):
            colour = QColor(ROLE_COLOURS[g.role])
            for column, value in enumerate(
                    (g.element, CL.GUESS_ROLE_LABELS[g.role], f"{g.score:.1f}",
                     g.summary())):
                item = QTableWidgetItem(value)
                if column in (0, 1):
                    item.setForeground(colour)
                if column == 3:
                    item.setToolTip(g.summary().replace("; ", "\n")
                                    + (f"\n({g.note})" if g.note else ""))
                self.element_table.setItem(row, column, item)
        peaks = guess.peaks if guess else []
        self.peak_table.setRowCount(len(peaks))
        for row, p in enumerate(peaks):
            best = (f"{p.best.line.label} (Δ {p.best.delta:+.2f})" if p.best else "?")
            if p.partner is not None:
                best += f", pair of {p.partner + 1}"
            also = "; ".join(m.describe() for m in p.alternatives)
            for column, value in enumerate(
                    (str(row + 1), f"{p.binding:.2f}", best,
                     CL.GUESS_ROLE_LABELS[p.role], also)):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setForeground(QColor(ROLE_COLOURS[p.role]))
                if column == 4 and also:
                    item.setToolTip(also.replace("; ", "\n"))
                self.peak_table.setItem(row, column, item)
        self.notes.setPlainText(
            "Mark the peaks on the core-level window; each is compared with "
            "the tabulated levels of every element. A doublet (p, d, f) "
            "found whole counts for its element, a missing partner against "
            "it. Type the sample's elements above: the other elements' "
            "peaks then read as contamination." if not peaks else
            self._notes(guess))

    @staticmethod
    def _notes(guess) -> str:
        rows = []
        for g in guess.elements:
            if g.missing:
                rows.append(f"{g.element}: " + "; ".join(
                    f"{line.label} expected at {energy:.1f} eV (partner of "
                    f"peak {i + 1}) is not marked" for i, line, energy in g.missing))
        unexplained = [p for p in guess.peaks if p.role == "unexplained"]
        if unexplained:
            rows.append("No level within the tolerance: peak(s) "
                        + ", ".join(str(p.index + 1) for p in unexplained)
                        + " — higher-order light, an Auger line or a satellite?")
        return "\n".join(rows) or "Every marked peak has a level near it."

    def select_peak(self, index: int):
        if 0 <= index < self.peak_table.rowCount():
            self.peak_table.blockSignals(True)
            self.peak_table.selectRow(index)
            self.peak_table.blockSignals(False)

    def _peak_selected(self):
        rows = {i.row() for i in self.peak_table.selectedIndexes()}
        if len(rows) == 1:
            self.owner.table.selectRow(rows.pop())


# --------------------------------------------------------------------------
# The peak table
# --------------------------------------------------------------------------
class _NumberItem(QTableWidgetItem):
    """A cell that sorts by its number, not its text."""

    def __init__(self, value: float, text: str):
        super().__init__(text)
        self.value = float(value)

    def __lt__(self, other):
        if isinstance(other, _NumberItem):
            return self.value < other.value
        return super().__lt__(other)


class PeakTableDialog(QDialog):
    """Every tabulated level (Table 1-1 and the typical chemical states),
    filtered by element and binding-energy range, for the user to look a
    peak up by eye. Picking a row marks the level on the plots; *Add as
    peak* (or a double-click) adds a peak there, refined by a local fit and
    with the level written in as its assignment."""

    #: (binding energy, label)
    addRequested = pyqtSignal(float, str)
    #: (binding energy or None, label)
    previewRequested = pyqtSignal(object, str)

    COLUMNS = ("Element", "Level", "E_B (eV)", "Source", "In sample")

    def __init__(self, sample, parent=None, *, window=(0.0, 1500.0),
                 chemical_states: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Core-level table")
        self.setModal(False)
        self.sample = list(sample)
        self.lines = []
        layout = QVBoxLayout(self)

        form = QFormLayout()
        row = QHBoxLayout()
        self.elements_box = QLineEdit("")
        self.elements_box.setPlaceholderText(
            "all elements  —  or e.g. Nb S Cl, NbSCl")
        self.elements_box.textChanged.connect(lambda *_: self.refresh())
        row.addWidget(self.elements_box, stretch=1)
        sample_button = QPushButton("Sample")
        sample_button.setToolTip("Only the sample's elements.")
        sample_button.clicked.connect(
            lambda: self.elements_box.setText(" ".join(self.sample)))
        row.addWidget(sample_button)
        all_button = QPushButton("All")
        all_button.clicked.connect(lambda: self.elements_box.setText(""))
        row.addWidget(all_button)
        form.addRow("Elements", row)

        row = QHBoxLayout()
        self.lo_box = spin(0.0, -100.0, 20000.0, 0.5, 2, " eV")
        self.hi_box = spin(0.0, -100.0, 20000.0, 0.5, 2, " eV")
        self.lo_box.valueChanged.connect(lambda *_: self.refresh())
        self.hi_box.valueChanged.connect(lambda *_: self.refresh())
        row.addWidget(self.lo_box)
        row.addWidget(QLabel("to"))
        row.addWidget(self.hi_box)
        self._window = tuple(sorted(window))
        whole = QPushButton("Whole window")
        whole.setToolTip("The binding-energy range of the data.")
        whole.clicked.connect(lambda: self.set_range(*self._window))
        row.addWidget(whole)
        if parent is not None and hasattr(parent, "view_range"):
            shown = QPushButton("Plot view")
            shown.setToolTip("What the results plot shows now (or its "
                             "selected range).")
            shown.clicked.connect(lambda: self.set_range(*parent.selected_range()))
            row.addWidget(shown)
        row.addStretch(1)
        form.addRow("Binding energy", row)
        self.chemical = QCheckBox("Typical chemical states too")
        self.chemical.setChecked(chemical_states)
        self.chemical.toggled.connect(lambda *_: self.refresh())
        form.addRow("", self.chemical)
        layout.addLayout(form)

        self.count = QLabel("")
        layout.addWidget(self.count)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        header = self.table.horizontalHeader()
        for column in range(len(self.COLUMNS) - 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selected)
        self.table.cellDoubleClicked.connect(lambda *_: self.add_selected())
        layout.addWidget(self.table, stretch=1)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Add as peak")
        self.add_button.setToolTip(
            "Add a peak at the selected level (refined by a local fit) with "
            "the level as its assignment. A double-click does the same.")
        self.add_button.clicked.connect(self.add_selected)
        buttons.addWidget(self.add_button)
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.resize(560, 640)
        self.set_range(*self._window)

    def set_range(self, lo: float, hi: float):
        lo, hi = sorted((float(lo), float(hi)))
        for box, value in ((self.lo_box, lo), (self.hi_box, hi)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.refresh()

    def refresh(self):
        text = self.elements_box.text().strip()
        if text:
            elements, unknown = CL.parse_elements(text)
        else:
            elements = [s for z, s in sorted(CL.ELEMENTS.items())]
            unknown = []
        lo, hi = sorted((self.lo_box.value(), self.hi_box.value()))
        self.lines = CL.reference_lines(elements,
                                        chemical_states=self.chemical.isChecked(),
                                        window=(lo, hi))
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setRowCount(len(self.lines))
        bold = self.font()
        bold.setBold(True)
        for n, line in enumerate(self.lines):
            mine = line.element in self.sample
            cells = (QTableWidgetItem(line.element),
                     QTableWidgetItem(line.orbital),
                     _NumberItem(line.energy, f"{line.energy:g}"),
                     QTableWidgetItem("Table 1-1" if line.source == "table"
                                      else line.source),
                     QTableWidgetItem("yes" if mine else ""))
            cells[0].setData(Qt.UserRole, n)
            for column, cell in enumerate(cells):
                if mine:
                    cell.setForeground(QColor(STATUS_COLOURS["sample"]))
                    cell.setFont(bold)
                self.table.setItem(n, column, cell)
        self.table.setSortingEnabled(True)
        self.table.sortItems(2, Qt.AscendingOrder)
        message = f"{len(self.lines)} level(s) between {lo:g} and {hi:g} eV"
        if unknown:
            message += "  —  not an element: " + ", ".join(unknown)
        self.count.setText(message)
        self.add_button.setEnabled(False)
        self.previewRequested.emit(None, "")

    def selected_line(self):
        rows = {index.row() for index in self.table.selectedIndexes()}
        if len(rows) != 1:
            return None
        item = self.table.item(rows.pop(), 0)
        return self.lines[item.data(Qt.UserRole)]

    def select_line(self, line) -> bool:
        """Select the row of ``line``; True if it is in the table."""
        for row in range(self.table.rowCount()):
            if self.lines[self.table.item(row, 0).data(Qt.UserRole)] == line:
                self.table.selectRow(row)
                return True
        return False

    def _selected(self):
        line = self.selected_line()
        self.add_button.setEnabled(line is not None)
        if line is None:
            self.previewRequested.emit(None, "")
        else:
            self.previewRequested.emit(line.energy, line.label)

    def add_selected(self):
        line = self.selected_line()
        if line is None:
            return None
        self.addRequested.emit(line.energy, line.label)
        return line

    def closeEvent(self, event):
        self.previewRequested.emit(None, "")
        super().closeEvent(event)


# --------------------------------------------------------------------------
# A zoom window
# --------------------------------------------------------------------------
class ZoomWindow(QMainWindow):
    """A range of the core-level window's EDC on its own: a movable
    cursor, the smoothed curve and its negative second derivative (a
    shoulder with no maximum of its own is a maximum there), and a fit of
    **every peak in the range together** -- Gaussians on a sloping
    background, started from the peaks marked there (or, with none, from
    the maxima of the second derivative). The fitted positions can be
    taken back to the core-level window."""

    closed = pyqtSignal(object)

    def __init__(self, owner: CoreLevelWindow, lo: float, hi: float):
        super().__init__(owner)
        self.owner = owner
        self.fit = None
        self._items = []
        self._component_curves = []
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        row = QHBoxLayout()
        row.addWidget(QLabel("From"))
        self.lo_box = spin(0.0, -100.0, 20000.0, 0.1, 2, " eV")
        row.addWidget(self.lo_box)
        row.addWidget(QLabel("to"))
        self.hi_box = spin(0.0, -100.0, 20000.0, 0.1, 2, " eV")
        row.addWidget(self.hi_box)
        apply_button = QPushButton("Show")
        apply_button.clicked.connect(lambda: self.set_range(
            self.lo_box.value(), self.hi_box.value()))
        self.enter_redraws = lambda: self.set_range(self.lo_box.value(),
                                                    self.hi_box.value())
        row.addWidget(apply_button)
        row.addStretch(1)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.log_scale = QCheckBox("Log counts")
        self.log_scale.setChecked(owner.log_scale.isChecked())
        self.log_scale.toggled.connect(lambda *_: self.redraw())
        row.addWidget(self.log_scale)
        row.addWidget(QLabel("Smoothing"))
        self.smoothing = spin(0.1, 0.0, 5.0, 0.02, 2, " eV")
        self.smoothing.setToolTip("Gaussian smoothing of the dark curve and "
                                  "the second derivative; 0 = raw data.")
        self.smoothing.valueChanged.connect(lambda *_: self.redraw())
        row.addWidget(self.smoothing)
        self.derivative = QCheckBox("−d²I/dE²")
        self.derivative.setChecked(True)
        self.derivative.setToolTip(
            "The negative second derivative of the smoothed curve: every "
            "peak, shoulders included, is a maximum of it.")
        self.derivative.toggled.connect(lambda *_: self.redraw())
        row.addWidget(self.derivative)
        self.relative = QCheckBox("÷ I")
        self.relative.setChecked(True)
        self.relative.setToolTip(
            "Divide the second derivative by the smoothed intensity, so a "
            "weak peak shows as clearly as a strong one.")
        self.relative.toggled.connect(lambda *_: self.redraw())
        row.addWidget(self.relative)
        row.addStretch(1)
        layout.addLayout(row)

        self.plot = pg.PlotWidget()
        self.plot.invertX(True)
        self.plot.setLabel("left", "counts")
        strip_stock_menu(self.plot.getPlotItem())
        self.raw = self.plot.plot(pen=pg.mkPen("#9aa5b8", width=1))
        self.smooth = self.plot.plot(pen=pg.mkPen("#33415c", width=1.5))
        self.markers = pg.ScatterPlotItem(size=10)
        self.plot.addItem(self.markers)
        self.fit_curve = self.plot.plot(pen=pg.mkPen("#bd4921", width=1.8))
        self.preview = pg.InfiniteLine(angle=90, pen=pg.mkPen(
            PREVIEW_COLOUR, width=1.5, style=Qt.DashLine))
        self.preview.setVisible(False)
        self.plot.addItem(self.preview, ignoreBounds=True)
        self.cursor = pg.InfiniteLine(
            angle=90, movable=True, pen=pg.mkPen("#1f6f8b", width=2),
            label="{value:.2f} eV", labelOpts={"position": 0.95,
                                              "color": "#1f6f8b"})
        self.cursor.setToolTip("Drag it onto a peak; a click on the plot "
                               "puts it there, a double-click adds a peak.")
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self.cursor.sigPositionChanged.connect(self._cursor_moved)
        self.plot.scene().sigMouseClicked.connect(self._mouse_clicked)

        self.d2_plot = pg.PlotWidget()
        self.d2_plot.invertX(True)
        self.d2_plot.setLabel("left", "−d²I/dE²")
        self.d2_plot.setLabel("bottom", "Binding energy (eV)")
        self.d2_plot.setXLink(self.plot)
        self.d2_plot.setMaximumHeight(170)
        strip_stock_menu(self.d2_plot.getPlotItem())
        self.d2_curve = self.d2_plot.plot(pen=pg.mkPen("#2f7a3f", width=1.3))
        self.d2_plot.addItem(pg.InfiniteLine(0, angle=0, pen=pg.mkPen(
            "#bbbbbb")), ignoreBounds=True)
        self.d2_cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(
            "#1f6f8b", width=1, style=Qt.DotLine))
        self.d2_plot.addItem(self.d2_cursor, ignoreBounds=True)
        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.plot)
        splitter.addWidget(self.d2_plot)
        self.fit_table = QTableWidget(0, 5)
        self.fit_table.setHorizontalHeaderLabels(
            ("#", "E_B (eV)", "FWHM (eV)", "Area", "σ"))
        self.fit_table.verticalHeader().setVisible(False)
        self.fit_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.fit_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        splitter.addWidget(self.fit_table)
        splitter.setSizes([420, 140, 120])
        layout.addWidget(splitter, stretch=1)

        self.readout = QLabel("")
        self.readout.setWordWrap(True)
        self.readout.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.readout)
        row = QHBoxLayout()
        add_button = QPushButton("Add peak at cursor")
        add_button.setToolTip("Mark a peak at the cursor in the core-level "
                              "window; the fit starts from the marked peaks.")
        add_button.clicked.connect(self.add_at_cursor)
        row.addWidget(add_button)
        fit_button = QPushButton("Fit peaks")
        fit_button.setToolTip(
            "Fit every peak marked in this range together: one Gaussian "
            "each on a sloping background. With none marked, the maxima of "
            "the second derivative are the starts.")
        fit_button.clicked.connect(self.fit_peaks)
        row.addWidget(fit_button)
        self.take_button = QPushButton("Use fitted positions")
        self.take_button.setToolTip("Move the marked peaks of this range to "
                                    "the fitted centres (or mark them).")
        self.take_button.setEnabled(False)
        self.take_button.clicked.connect(self.use_fit)
        row.addWidget(self.take_button)
        row.addStretch(1)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.list_button = QPushButton("Add to list")
        self.list_button.setToolTip(
            "Add the range to the main list as an EDC row: the counts and, "
            "after a fit, the total, the background and each component as "
            "further channels (the fitted values in its parameters).")
        self.list_button.clicked.connect(lambda: self.to_list())
        row.addWidget(self.list_button)
        self.figure_button = QPushButton("To figure composer...")
        self.figure_button.setToolTip(
            "Put the range as it is drawn -- counts, fit and components -- "
            "as a panel of a figure composer (an open one, or a new one).")
        self.figure_button.clicked.connect(lambda: self.to_figure())
        row.addWidget(self.figure_button)
        row.addStretch(1)
        layout.addLayout(row)

        owner.analysed.connect(self.redraw)
        owner.previewChanged.connect(self._preview)
        self.setMinimumWidth(360)
        self.resize(760, 760)
        self.set_range(lo, hi)
        self._preview(owner.preview_energy, "")

    # -- data ----------------------------------------------------------------
    def range(self):
        return self._range

    def _data(self):
        """Binding energy and counts inside the range, ascending."""
        b = self.owner.binding()
        y = self.owner.intensity
        lo, hi = self._range
        inside = np.isfinite(b) & np.isfinite(y) & (b >= lo) & (b <= hi)
        order = np.argsort(b[inside])
        return b[inside][order], y[inside][order]

    def smoothed(self):
        """``(grid, smoothed, -d2)`` of the range on a uniform grid."""
        from scipy.ndimage import gaussian_filter1d

        b, y = self._data()
        if b.size < 5:
            return b, y, np.zeros_like(y)
        step = float(np.median(np.diff(b)))
        grid = np.arange(b[0], b[-1] + 0.5 * step, step)
        raw = np.interp(grid, b, y)
        sigma = max(self.smoothing.value() / step, 1.0)
        smooth = gaussian_filter1d(raw, sigma, mode="nearest") \
            if self.smoothing.value() > 0 else raw
        d2 = -gaussian_filter1d(raw, sigma, order=2, mode="nearest") / step ** 2
        if self.relative.isChecked():
            level = gaussian_filter1d(raw, sigma, mode="nearest")
            positive = level[level > 0]
            floor = 0.01 * float(np.median(positive)) if positive.size else 1.0
            d2 = d2 / np.maximum(level, floor)
        return grid, smooth, d2

    def marked(self):
        """The core-level window's peaks inside the range, with their
        indices there: ``[(index, eV), ...]``."""
        lo, hi = self._range
        return [(n, e) for n, e in enumerate(self.owner.peak_energies())
                if lo <= e <= hi]

    def starts(self):
        """Where the fit starts: the marked peaks of the range, else the
        clear maxima of the second derivative (at most six)."""
        marked = [e for _, e in self.marked()]
        if marked:
            return marked
        grid, _, d2 = self.smoothed()
        if grid.size < 5:
            return []
        inner = np.flatnonzero((d2[1:-1] > d2[:-2]) & (d2[1:-1] >= d2[2:])) + 1
        inner = [i for i in inner if d2[i] > 0.2 * np.nanmax(d2)]
        inner = sorted(inner, key=lambda i: -d2[i])[:6]
        return sorted(float(grid[i]) for i in inner)

    # -- drawing -------------------------------------------------------------
    def set_range(self, lo: float, hi: float):
        lo, hi = sorted((float(lo), float(hi)))
        if hi - lo < 1e-3:
            hi = lo + 1.0
        self._range = (lo, hi)
        for box, value in ((self.lo_box, lo), (self.hi_box, hi)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.setWindowTitle(f"Zoom {lo:.1f}–{hi:.1f} eV — {self.owner.label}")
        self._clear_fit()
        self.redraw()
        self.cursor.setValue(0.5 * (lo + hi))
        self._cursor_moved()

    def _clear_fit(self):
        self.fit = None
        self.fit_curve.setData([], [])
        for curve in self._component_curves:
            self.plot.removeItem(curve)
        self._component_curves = []
        self.fit_table.setRowCount(0)
        self.take_button.setEnabled(False)

    def _y(self, values):
        return plotted_counts(values, self.owner.intensity, self.log_scale.isChecked())

    def redraw(self):
        for item in self._items:
            self.plot.removeItem(item)
        self._items = []
        log = self.log_scale.isChecked()
        self.plot.getAxis("left").setLogMode(log)
        self.plot.setLabel("left", "counts (log scale)" if log else "counts")
        b, counts = self._data()
        self.raw.setData(b, self._y(counts))
        grid, smooth, d2 = self.smoothed()
        self.smooth.setData(grid, self._y(smooth))
        self.d2_plot.setVisible(self.derivative.isChecked())
        self.relative.setEnabled(self.derivative.isChecked())
        self.d2_plot.setLabel("left", "−d²I/dE² ÷ I" if self.relative.isChecked()
                              else "−d²I/dE²")
        self.d2_curve.setData(grid, d2)
        lo, hi = self._range
        spots = []
        guess = self.owner.guess
        for n, energy in self.marked():
            colour = self.owner._peak_colour(n)
            h = float(self._y(np.interp(energy, b, counts))) if b.size else 0.0
            spots.append({"pos": (energy, h), "brush": pg.mkBrush(colour),
                          "pen": pg.mkPen("w"), "size": 11, "symbol": MANUAL_SYMBOL})
            name = guess.peaks[n].label if guess and n < len(guess.peaks) else ""
            text = pg.TextItem(f"{n + 1}: {name}", color=colour, anchor=(0.5, 1.2))
            text.setPos(energy, h)
            self.plot.addItem(text, ignoreBounds=True)
            self._items.append(text)
        self.markers.setData(spots)
        for line in CL.reference_lines(self.owner.elements.settings()["sample"],
                                       chemical_states=False, window=(lo, hi)):
            item = pg.InfiniteLine(line.energy, angle=90, pen=pg.mkPen(
                "#9aa5b8", width=1, style=Qt.DashLine),
                label=line.name, labelOpts={"position": 0.85, "rotateAxis": (1, 0),
                                            "color": "#77809a"})
            item.setZValue(-10)
            self.plot.addItem(item, ignoreBounds=True)
            self._items.append(item)
        self.plot.setXRange(lo, hi, padding=0.01)
        finite = self._y(counts)
        if finite.size:
            bottom, top = float(np.nanmin(finite)), float(np.nanmax(finite))
            self.plot.setYRange(bottom, top + 0.15 * (top - bottom), padding=0.02)
        if d2.size:
            self.d2_plot.setYRange(float(np.nanmin(d2)), float(np.nanmax(d2)),
                                   padding=0.05)

    def _preview(self, energy, label):
        if energy is None:
            self.preview.setVisible(False)
        else:
            self.preview.setValue(float(energy))
            self.preview.setToolTip(f"{label}: {energy:g} eV")
            self.preview.setVisible(True)

    # -- the cursor ------------------------------------------------------------
    def cursor_energy(self) -> float:
        return float(self.cursor.value())

    def _cursor_moved(self, *_):
        energy = self.cursor_energy()
        self.d2_cursor.setValue(energy)
        b, counts = self._data()
        text = f"Cursor {energy:.2f} eV"
        if b.size:
            text += f", {np.interp(energy, b, counts):.0f} counts"
        if self.fit is None:
            self.readout.setText(text)

    def _mouse_clicked(self, event):
        if event.button() != Qt.LeftButton:
            return
        box = self.plot.getPlotItem().vb
        if not box.sceneBoundingRect().contains(event.scenePos()):
            return
        energy = float(box.mapSceneToView(event.scenePos()).x())
        event.accept()
        self.cursor.setValue(energy)
        if event.double():
            self.add_at_cursor()

    # -- the fit -----------------------------------------------------------
    def fit_peaks(self):
        """Fit every peak of the range together (:func:`CL.fit_multiplet`);
        the fit, or None when there is nothing to start from or it fails."""
        self._clear_fit()
        starts = self.starts()
        if not starts:
            self.readout.setText("No peak to fit: mark one (double-click, or "
                                 "Add peak at cursor).")
            return None
        b, counts = self._data()
        try:
            fit = CL.fit_multiplet(b, counts, starts, window=self._range)
            if not self.marked():
                # starts from the second derivative may be noise (it is
                # sharpest where the counts are lowest, with ÷ I): keep the
                # components that stand out, and fit again
                kept = [p.binding for p in fit.peaks
                        if p.significance >= CL.SENSITIVITY]
                if kept and len(kept) < len(fit.peaks):
                    fit = CL.fit_multiplet(b, counts, kept, window=self._range)
        except Exception as exc:                            # noqa: BLE001
            self.readout.setText(f"The fit failed: {exc}")
            return None
        self.fit = fit
        x = np.linspace(*self._range, 600)
        self.fit_curve.setData(x, self._y(fit.model(x)))
        background = fit.background(x)
        for n, component in enumerate(fit.components(x)):
            curve = self.plot.plot(x, self._y(background + component), pen=pg.mkPen(
                COMPONENT_COLOURS[n % len(COMPONENT_COLOURS)], width=1.2,
                style=Qt.DashLine))
            self._component_curves.append(curve)
        self.fit_table.setRowCount(len(fit.peaks))
        for row, (peak, area) in enumerate(zip(fit.peaks, fit.areas)):
            values = (str(row + 1), f"{peak.binding:.3f} ± {peak.error:.3f}",
                      f"{peak.fwhm:.2f}", f"{area:.4g}", f"{peak.significance:.0f}")
            for column, value in enumerate(values):
                self.fit_table.setItem(row, column, QTableWidgetItem(value))
        self.take_button.setEnabled(True)
        self.readout.setText(
            f"{len(fit.peaks)} peak(s) fitted together"
            + (f" (from the {len(starts)} marked)" if self.marked() else
               " (started from the second derivative)")
            + f"; misfit {fit.residual:.2f}.")
        return fit

    def use_fit(self):
        """Move the marked peaks of the range to the fitted centres; with
        none marked, mark them."""
        if self.fit is None:
            return None
        marked = self.marked()
        centres = [p.binding for p in self.fit.peaks]
        owner = self.owner
        if marked and len(marked) == len(centres):
            owner._sort()
            for (n, _), centre in zip(marked, centres):
                owner.manual[n] = float(owner.reference.axis(centre))
            owner.refresh()
        else:
            for centre in centres:
                owner.add_peak(centre, refine=False)
        return owner.peak_energies()

    def add_at_cursor(self):
        return self.owner.add_peak(self.cursor_energy())

    # -- out to the list and the figure composer ----------------------------
    def curves(self):
        """``(binding, [(name, counts, colour)])`` of the range: the data
        and, after a fit, the total, the background and each component
        (background included), on the data's own energies."""
        b, counts = self._data()
        columns = [("Data", counts, "#202020")]
        if self.fit is not None:
            background = self.fit.background(b)
            columns.append(("Fit", self.fit.model(b), "#c23b22"))
            columns.append(("Background", background, "#8a8a8a"))
            for n, (peak, component) in enumerate(zip(self.fit.peaks,
                                                      self.fit.components(b))):
                columns.append((f"Peak {n + 1} ({peak.binding:.2f} eV)",
                                background + component,
                                COMPONENT_COLOURS[n % len(COMPONENT_COLOURS)]))
        return b, columns

    def fit_parameters(self) -> dict:
        lo, hi = self._range
        parameters = {"range": f"{lo:.2f} to {hi:.2f}"}
        if self.fit is not None:
            parameters["peaks"] = "; ".join(
                f"{p.binding:.3f}±{p.error:.3f} eV, FWHM {p.fwhm:.3f}, area {a:.4g}"
                for p, a in zip(self.fit.peaks, self.fit.areas))
            parameters["misfit"] = float(self.fit.residual)
        return parameters

    def to_list(self):
        """The range (and its fit) as an EDC row of the main list."""
        from arpes_viewer.ui.viewers.curves import curve_dataset

        b, columns = self.curves()
        if b.size < 2:
            self.readout.setText("Nothing to add: the range holds no data.")
            return None
        owner = self.owner
        lo, hi = self._range
        name = (f"{owner.label} [core level {lo:.1f}-{hi:.1f} eV"
                + (" fit]" if self.fit is not None else "]"))
        data = curve_dataset(
            "edc", b, np.column_stack([y for _, y, _ in columns]),
            [n for n, _, _ in columns], x_label="Binding energy (eV)",
            value_label="Intensity (angle-integrated)", name=name,
            step="core_level_fit" if self.fit is not None else "core_level_edc",
            parameters=self.fit_parameters(), prefix="corelevel",
            source_info=owner.info, source_path=owner.source_path,
            source=owner.label)
        owner.datasetsCreated.emit([data])
        self.statusBar().showMessage(f"Added “{name}” to the list")
        return data

    def figure_panel(self):
        from arpes_viewer.ui.viewers.curves import curve_panel

        b, columns = self.curves()
        if b.size < 2:
            return None
        lo, hi = self._range
        return curve_panel(b, columns, x_label="Binding energy (eV)",
                           y_label="Intensity (counts)",
                           name=f"{self.owner.label} {lo:.1f}-{hi:.1f} eV")

    def to_figure(self, target=None, ask: bool = True):
        """The range as drawn, as a panel of a figure composer: an open one
        (asked for), or a new one. The composer, or None."""
        from arpes_viewer.ui.panels.figure import FigureWindow, open_figure_windows

        panel = self.figure_panel()
        if panel is None:
            return None
        if target is None and ask:
            windows = open_figure_windows()
            if windows:
                names = ["A new figure"] + [w.windowTitle() for w in windows]
                choice, ok = QInputDialog.getItem(
                    self, "To figure composer", "Add the range to:", names, 0,
                    False)
                if not ok:
                    return None
                index = names.index(choice)
                target = windows[index - 1] if index > 0 else None
        if target is None:
            # the core-level window's, so the figure outlives this zoom
            target = FigureWindow([panel], parent=self.owner)
            target.show()
        else:
            target.add_panels([panel])
            target.raise_()
        return target

    def closeEvent(self, event):
        try:
            self.owner.analysed.disconnect(self.redraw)
            self.owner.previewChanged.disconnect(self._preview)
        except TypeError:
            pass
        self.closed.emit(self)
        super().closeEvent(event)


# --------------------------------------------------------------------------
# From a dataset
# --------------------------------------------------------------------------
def cut_edc(data):
    """``(energy, intensity, energy label)`` of a cut, summed over angle."""
    if data.kind != "cut":
        raise ValueError("the core-level check works on a cut")
    scan = data.scan
    energy, intensity = CL.integrated_edc(scan.value, scan.y, energy_dim=1)
    return energy, intensity, scan.labels.get("y", "Energy (eV)")


def auto_reference(energy, intensity, energy_label: str, info: dict, *,
                   temperature: float = 30.0):
    """The energy reference with no question asked: the scale read from the
    axis, hν and W from the file, and E_F fitted on the Fermi edge where
    the window holds it (else hν − W). ``(reference, message)``."""
    energy = np.asarray(energy, dtype=float)
    hv = CL.photon_energy_of(info)
    work = CL.work_function_of(info)
    scale = CL.detect_scale(energy, energy_label, hv)
    estimate = CL.locate_fermi_edge(energy, intensity, scale, photon_energy=hv,
                                    work_function=work, temperature=temperature)
    level = estimate.level
    if level is None or not np.isfinite(level):
        level = float(energy[-1]) if scale == "kinetic" else 0.0
    message = ("" if estimate.found else "⚠ ") + estimate.message + \
        " Energy reference... changes it."
    return CL.EnergyReference(scale, float(level), hv, work), message


def start(data, label: str, parent=None, *, temperature: float = 30.0,
          ask: bool = True, reference_dialog=None):
    """The core-level window of a cut: its angle-integrated EDC on the
    binding-energy scale, with the element window beside it.

    First the Fermi level is asked for: :class:`EnergyReferenceDialog`
    opens with E_F fitted on the edge (hν − W where the window does not
    hold it) to check or change; Cancel opens nothing (None). A
    ``reference_dialog`` already set up is taken as it is, and ``ask``
    False takes the fitted reference with no question (scripts, tests)."""
    energy, intensity, energy_label = cut_edc(data)
    info = dict(getattr(data.scan, "info", {}) or {})
    if reference_dialog is None and ask:
        reference_dialog = EnergyReferenceDialog(
            energy, intensity, energy_label, info, parent,
            temperature=temperature)
        if reference_dialog.exec_() != QDialog.Accepted:
            return None
    if reference_dialog is not None:
        reference = reference_dialog.reference()
        message = (f"E_F at {reference.fermi_level:.3f} eV on the axis "
                   f"({CL.SCALE_LABELS[reference.scale]}), as checked on "
                   "opening. Energy reference... changes it.")
    else:
        reference, message = auto_reference(energy, intensity, energy_label,
                                            info, temperature=temperature)
    return CoreLevelWindow(energy, intensity, energy_label, reference, label,
                           parent, settings=load_last_used(), info=info,
                           source_path=getattr(data, "path", ""),
                           temperature=temperature, fermi_message=message)
