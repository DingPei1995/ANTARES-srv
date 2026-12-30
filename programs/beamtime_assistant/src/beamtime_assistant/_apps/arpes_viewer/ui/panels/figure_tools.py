"""FigureToolsDialog, SliceSeriesDialog, ShapeEditor, and panel builders extracted from ui.panels.figure."""
from __future__ import annotations

import copy
import os
import time
import uuid

import numpy as np
from PyQt5.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal
from PyQt5.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QImage,
                         QKeySequence, QPainter, QPainterPath, QPen, QBrush,
                         QPolygonF, QPdfWriter, QPageSize)
from PyQt5.QtWidgets import (QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QComboBox, QCheckBox,
                             QDoubleSpinBox, QSpinBox, QLineEdit, QFormLayout,
                             QTabWidget, QDialog, QDialogButtonBox, QGroupBox,
                             QFileDialog, QMessageBox, QListWidget, QScrollArea,
                             QFrame, QApplication, QRadioButton, QInputDialog,
                             QSizePolicy, QColorDialog, QListWidgetItem,
                             QMenu, QShortcut, QSplitter, QGridLayout)

from arpes_viewer.tools.output import colormaps
from arpes_viewer.tools.output import export
from arpes_viewer.tools.output import figfile
import arpes_viewer.tools.output.figure as nf
from arpes_viewer.tools.output.figure import (Figure, FigureStyle, Panel, PanelData, Line,
                                 TextNote, Arrow, ScaleBar, Inset, Overlay,
                                 JOURNAL_PRESETS, parse_markup, pt_to_mm)

#: line styles, as the tools name them
from arpes_viewer.ui.panels.figure_painter import (
    PEN_STYLES, CORNERS, FigurePainter,
)



# --------------------------------------------------------------------------
# Small shared widgets
# --------------------------------------------------------------------------
class ColorButton(QPushButton):
    """A button that shows, and picks, a colour."""

    colorChanged = pyqtSignal(str)

    def __init__(self, color="#ffffff", parent=None):
        super().__init__(parent)
        self._color = color
        self.setFixedWidth(52)
        self.clicked.connect(self._choose)
        self._refresh()

    def _refresh(self):
        self.setStyleSheet(f"background-color: {self._color};")
        self.setText("")

    def color(self):
        return self._color

    def set_color(self, color):
        self._color = str(color)
        self._refresh()

    def _choose(self):
        chosen = QColorDialog.getColor(QColor(self._color), self, "Colour")
        if chosen.isValid():
            self.set_color(chosen.name())
            self.colorChanged.emit(self._color)


def spin(value, lo, hi, decimals=2, step=0.1, tip="", width=90):
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(lo, hi)
    box.setSingleStep(step)
    box.setValue(value)
    box.setKeyboardTracking(False)
    box.setMaximumWidth(width)
    if tip:
        box.setToolTip(tip)
    return box


def whole(value, lo, hi, tip="", width=90):
    box = QSpinBox()
    box.setRange(lo, hi)
    box.setValue(int(value))
    box.setMaximumWidth(width)
    if tip:
        box.setToolTip(tip)
    return box


# --------------------------------------------------------------------------
# The tools
# --------------------------------------------------------------------------
class FigureToolsDialog(QDialog):
    """Everything that dresses a figure up, in six tabs.

    Each control writes into the model and asks the canvas to redraw, so
    there is no "apply" step and nothing can be set in the dialog but
    missing from the file. "Apply to all panels" makes a control act on
    every panel at once, the same code for one panel and for all.
    """

    def __init__(self, window: "FigureWindow", embedded: bool = False):
        super().__init__(window)
        self.window_ = window
        self.embedded = embedded
        self.setWindowTitle("Figure tools")
        self.setModal(False)
        if embedded:
            # Part of the composer's window, beside the page.
            self.setWindowFlags(Qt.Widget)
        self._syncing = False

        outer = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Panel"))
        self.panel_combo = QComboBox()
        self.panel_combo.currentIndexChanged.connect(self._panel_chosen)
        top.addWidget(self.panel_combo, 1)
        self.all_box = QCheckBox("Apply to all panels")
        self.all_box.setToolTip(
            "Every control below then acts on every panel, which is how a "
            "figure's panels stay consistent with one another.")
        top.addWidget(self.all_box)
        outer.addLayout(top)

        self.tabs = QTabWidget()
        for title, builder in (("Panels", self._build_panels),
                               ("Axes", self._build_axes),
                               ("Text", self._build_text),
                               ("Colour", self._build_colour),
                               ("Overlays", self._build_overlays),
                               ("Export", self._build_export)):
            page = QWidget()
            scroller = QScrollArea()
            scroller.setWidgetResizable(True)
            scroller.setFrameShape(QFrame.NoFrame)
            scroller.setWidget(page)
            builder(page)
            self.tabs.addTab(scroller, title)
        outer.addWidget(self.tabs, 1)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        if not embedded:
            close = QDialogButtonBox(QDialogButtonBox.Close)
            close.rejected.connect(self.reject)
            outer.addWidget(close)
            self.resize(560, 700)
        else:
            outer.setContentsMargins(0, 0, 0, 0)
        self.setMinimumWidth(400)
        self.sync()

    @property
    def figure(self):
        # The window's, always: undo puts a new style object on it.
        return self.window_.figure

    # -- plumbing ----------------------------------------------------------
    def panel(self):
        index = self.panel_combo.currentIndex()
        if 0 <= index < len(self.figure.panels):
            return self.figure.panels[index]
        return None

    def targets(self):
        if self.all_box.isChecked():
            return list(self.figure.panels)
        panel = self.panel()
        return [panel] if panel is not None else []

    def apply(self, setter):
        """Run ``setter(panel)`` on whatever the dialog is pointed at."""
        if self._syncing:
            return
        self._remember()
        for panel in self.targets():
            setter(panel)
        self.redraw()

    def _remember(self):
        remember = getattr(self.window_, "remember", None)
        if remember is not None:
            remember("tools")

    def redraw(self):
        self.window_.refresh()
        width, height = self.window_.painter.size_mm()
        pixels = self.window_.painter.pixel_size()
        self.status.setText(
            f"{width:.1f} × {height:.1f} mm — "
            f"{pixels[0]} × {pixels[1]} px at {self.figure.style.dpi} dpi")

    def sync(self):
        """Put the model's values into the widgets."""
        self._syncing = True
        try:
            current = self.panel_combo.currentIndex()
            self.panel_combo.clear()
            for i, panel in enumerate(self.figure.panels):
                name = panel.data.name or ("empty" if panel.data.kind == "empty"
                                           else f"panel {i + 1}")
                if panel.role == "inset":
                    letter = "inset"
                else:
                    letter = panel.label or f"{i + 1}."
                self.panel_combo.addItem(f"{letter}  {name}")
            if 0 <= current < self.panel_combo.count():
                self.panel_combo.setCurrentIndex(current)
            elif self.panel_combo.count():
                self.panel_combo.setCurrentIndex(self.window_.canvas.selected)
            self._sync_figure()
            self._sync_panel()
        finally:
            self._syncing = False
        self.redraw()

    def _panel_chosen(self, index):
        if self._syncing:
            return
        self.window_.canvas.selected = max(0, index)
        self.window_.refresh()
        self._syncing = True
        try:
            self._sync_panel()
        finally:
            self._syncing = False

    # ------------------------------------------------------------------
    # Panels tab: the figure itself
    # ------------------------------------------------------------------
    def _build_panels(self, page):
        style = self.figure.style
        outer = QVBoxLayout(page)

        group = QGroupBox("Page")
        form = QFormLayout(group)
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("(custom)")
        for label, width, font in JOURNAL_PRESETS:
            self.preset_combo.addItem(f"{label} — {width:.0f} mm")
        self.preset_combo.setToolTip(
            "A journal's column width and a font size that suits it. The "
            "figure is built at that size, so nothing is scaled afterwards "
            "and the type comes out the size it says.")
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        form.addRow("Journal", self.preset_combo)

        self.width_box = spin(style.width_mm, 20, 500, 1, 1.0, "Page width.")
        self.height_box = spin(style.height_mm, 0, 800, 1, 1.0,
                               "Page height; 0 lets the panels choose it.")
        self.dpi_box = whole(style.dpi, 72, 2400,
                             "Resolution of the data raster inside the figure.")
        for box, name in ((self.width_box, "width_mm"), (self.height_box, "height_mm")):
            box.valueChanged.connect(lambda v, n=name: self._set_style(n, v))
        self.dpi_box.valueChanged.connect(lambda v: self._set_style("dpi", int(v)))
        form.addRow("Width (mm)", self.width_box)
        form.addRow("Height (mm)", self.height_box)
        form.addRow("Resolution (dpi)", self.dpi_box)
        outer.addWidget(group)

        group = QGroupBox("Arrange as a grid")
        form = QFormLayout(group)
        grid_row = QWidget()
        grid_box = QHBoxLayout(grid_row)
        grid_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box = whole(self.figure.rows, 1, 12, "Rows of panels.", 60)
        self.cols_box = whole(self.figure.cols, 1, 12, "Columns of panels.", 60)
        self.rows_box.valueChanged.connect(self._set_grid)
        self.cols_box.valueChanged.connect(self._set_grid)
        grid_box.addWidget(QLabel("rows"))
        grid_box.addWidget(self.rows_box)
        grid_box.addWidget(QLabel("cols"))
        grid_box.addWidget(self.cols_box)
        grid_box.addStretch(1)
        form.addRow("Grid", grid_row)
        self.gap_x = spin(style.gap_x_mm, 0, 40, 1, 0.5, "Horizontal gap between panels.")
        self.gap_y = spin(style.gap_y_mm, 0, 40, 1, 0.5, "Vertical gap between panels.")
        self.gap_x.valueChanged.connect(lambda v: self._set_style("gap_x_mm", v))
        self.gap_y.valueChanged.connect(lambda v: self._set_style("gap_y_mm", v))
        form.addRow("Column gap (mm)", self.gap_x)
        form.addRow("Row gap (mm)", self.gap_y)
        self.aspect_box = spin(style.panel_aspect, 0, 8, 2, 0.05,
                               "Panel height / width; 0 chooses it.")
        self.aspect_box.valueChanged.connect(lambda v: self._set_style("panel_aspect", v))
        form.addRow("Panel aspect", self.aspect_box)
        self.fill_slots = QCheckBox("Fill the grid with empty panels")
        self.fill_slots.setChecked(True)
        self.fill_slots.setToolTip(
            "Rows × columns slots in all: the ones without a dataset stay "
            "empty, to be filled from the list or with a picture.")
        form.addRow("", self.fill_slots)
        arrange = QPushButton("Arrange as grid")
        arrange.setToolTip(
            "Put the panels on a regular grid of this many rows and "
            "columns, in reading order. Insets move with their panel.")
        arrange.clicked.connect(self._arrange)
        auto = QPushButton("Auto rows / cols")
        auto.clicked.connect(self._auto_grid)
        form.addRow("", self._pair(arrange, auto))
        outer.addWidget(group)

        group = QGroupBox("All panels")
        form = QFormLayout(group)
        self.shared_levels = QCheckBox("Same colour scale everywhere")
        self.shared_levels.setToolTip(
            "One colour window over all the panels, so their intensities can "
            "be compared by eye instead of each being stretched to its own "
            "maximum.")
        self.shared_ranges = QCheckBox("Same axis ranges everywhere")
        self.edge_labels = QCheckBox("Tick labels on outer edges only")
        self.edge_labels.setToolTip(
            "The usual look for a grid of panels: the y axis is labelled on "
            "the left column and the x axis on the bottom row.")
        self.inner_numbers = QCheckBox("…but tick numbers on every panel")
        self.inner_numbers.setToolTip(
            "With the labels on the outer edges only: inner panels keep "
            "their tick numbers, only the axis names stay on the edges.")
        self.equal_aspect = QCheckBox("Keep the data's aspect (1:1)")
        for box, name in ((self.shared_levels, "shared_levels"),
                          (self.shared_ranges, "shared_ranges"),
                          (self.edge_labels, "edge_labels_only"),
                          (self.inner_numbers, "inner_tick_numbers"),
                          (self.equal_aspect, "equal_aspect")):
            box.toggled.connect(lambda v, n=name: self._set_style(n, bool(v)))
            form.addRow("", box)
        outer.addWidget(group)

        group = QGroupBox("Selected panel")
        form = QFormLayout(group)
        self.content_label = QLabel("")
        self.content_label.setWordWrap(True)
        form.addRow("Content", self.content_label)
        loads = QWidget()
        row = QHBoxLayout(loads)
        row.setContentsMargins(0, 0, 0, 0)
        for text, slot in (("From list...", lambda: self.window_.load_from_list()),
                           ("Picture...", lambda: self.window_.load_picture()),
                           ("Empty", lambda: self.window_.empty_panel())):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        form.addRow("Load", loads)
        self.pos_x = spin(0, -500, 1000, 2, 0.5, "Left edge of the data box (mm).", 80)
        self.pos_y = spin(0, -500, 1000, 2, 0.5, "Top edge of the data box (mm).", 80)
        self.pos_w = spin(10, 2, 1000, 2, 0.5, "Width of the data box (mm).", 80)
        self.pos_h = spin(10, 2, 1000, 2, 0.5, "Height of the data box (mm).", 80)
        for box in (self.pos_x, self.pos_y, self.pos_w, self.pos_h):
            box.valueChanged.connect(self._set_frame)
        form.addRow("x / y (mm)", self._pair(self.pos_x, self.pos_y))
        form.addRow("w / h (mm)", self._pair(self.pos_w, self.pos_h))
        self.role_combo = QComboBox()
        self.role_combo.addItems(["panel (lettered)", "inset (no letter)"])
        self.role_combo.currentIndexChanged.connect(self._set_role)
        form.addRow("Kind", self.role_combo)
        self.span_rows = whole(1, 1, 12, "Grid rows this panel takes when "
                               "the page is arranged as a grid.")
        self.span_cols = whole(1, 1, 12, "Grid columns this panel takes when "
                               "the page is arranged as a grid (a schematic "
                               "beside a row of data panels).")
        for box in (self.span_rows, self.span_cols):
            box.valueChanged.connect(self._set_span)
        form.addRow("Grid cells (rows / cols)",
                    self._pair(self.span_rows, self.span_cols))
        self.xlab_box = QCheckBox("x numbers and label")
        self.ylab_box = QCheckBox("y numbers and label")
        self.xlab_box.toggled.connect(lambda v: self._set_shown("x_labels", v))
        self.ylab_box.toggled.connect(lambda v: self._set_shown("y_labels", v))
        form.addRow("Show", self._pair(self.xlab_box, self.ylab_box))
        self.panel_font = spin(0.0, 0, 40, 1, 0.5,
                               "This panel's font size; 0 follows the figure "
                               "(an inset usually wants a smaller one).", 80)
        self.panel_font.valueChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "font_pt", float(v))))
        form.addRow("Font size (pt)", self.panel_font)

        buttons = QWidget()
        row = QHBoxLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        add = QPushButton("Add panel...")
        add.setToolTip("A new panel holding a dataset from the main list.")
        add.clicked.connect(self.window_.add_panel_from_list)
        remove = QPushButton("Remove")
        remove.clicked.connect(self._remove_panel)
        letter = QPushButton("Re-letter")
        letter.setToolTip("(a), (b), (c)... in reading order.")
        letter.clicked.connect(self._letter)
        row.addWidget(add)
        row.addWidget(remove)
        row.addWidget(letter)
        row.addStretch(1)
        form.addRow("", buttons)
        outer.addWidget(group)
        outer.addStretch(1)

    def _arrange(self):
        """Arrange the panels as the grid the boxes say, adding empty
        panels to fill it when asked."""
        figure = self.figure
        self._remember()
        rows, cols = int(self.rows_box.value()), int(self.cols_box.value())
        figure.freeze()
        if self.fill_slots.isChecked():
            while len(figure.main_panels()) < rows * cols:
                slot = Panel(data=nf.empty_data())
                slot.frame = (0.0, 1e6 + len(figure.panels), 1.0, 1.0)  # last in reading order
                figure.panels.append(slot)
        figure.arrange_grid(rows, cols)
        figure.letter_panels()
        self.sync()

    def _set_shown(self, name, value):
        """Tick numbers on or off for a panel: a page laid out by hand from
        then on, since a grid decides them by itself."""
        if self._syncing:
            return
        self.figure.freeze()
        self.apply(lambda p: setattr(p, name, bool(value)))

    def _set_span(self, *_):
        """How many grid cells the panel takes; the next *Arrange as grid*
        uses it."""
        if self._syncing:
            return
        span = (int(self.span_rows.value()), int(self.span_cols.value()))
        self.apply(lambda p: setattr(p, "span", span))

    def _set_frame(self, *_):
        if self._syncing:
            return
        panel = self.panel()
        if panel is None:
            return
        self._remember()
        self.figure.freeze()
        self.figure.move_panel(panel, (self.pos_x.value(), self.pos_y.value(),
                                       self.pos_w.value(), self.pos_h.value()))
        self.redraw()

    def _set_role(self, index):
        if self._syncing:
            return
        panel = self.panel()
        if panel is None:
            return
        self._remember()
        self.figure.freeze()
        panel.role = "inset" if index == 1 else "panel"
        if panel.role == "panel":
            panel.zoom_of = ""
        self.figure.letter_panels()
        self.sync()

    def _set_style(self, name, value):
        if self._syncing:
            return
        self._remember()
        setattr(self.figure.style, name, value)
        if name == "edge_labels_only" and self.figure.free:
            self.figure.auto_edge_labels()
            self._resync()
        self.redraw()

    def _set_grid(self, *_):
        if self._syncing or self.figure.free:
            return          # a page laid out by hand changes on "Arrange"
        self._remember()
        self.figure.rows = int(self.rows_box.value())
        self.figure.cols = int(self.cols_box.value())
        self.redraw()

    def _auto_grid(self):
        count = len(self.figure.main_panels())
        cols = min(count, max(1, int(round(np.sqrt(count * 1.4))))) if count else 1
        if self.figure.free:
            self._syncing = True
            self.cols_box.setValue(cols)
            self.rows_box.setValue(int(np.ceil(max(count, 1) / cols)))
            self._syncing = False
            return
        self.figure.fit_grid()
        self._syncing = True
        self.rows_box.setValue(self.figure.rows)
        self.cols_box.setValue(self.figure.cols)
        self._syncing = False
        self.redraw()

    def _apply_preset(self, index):
        if self._syncing or index <= 0:
            return
        _label, width, font = JOURNAL_PRESETS[index - 1]
        self.figure.style.width_mm = width
        self.figure.style.font_pt = font
        self._syncing = True
        self.width_box.setValue(width)
        self.font_size.setValue(font)
        self._syncing = False
        self.redraw()

    def _letter(self):
        self._remember()
        self.figure.letter_panels()
        self.sync()

    def _remove_panel(self):
        index = self.panel_combo.currentIndex()
        if len(self.figure.panels) <= 1 or index < 0:
            return
        if self.figure.free:
            self.window_.canvas.selection = ("panel", index)
            self.window_.canvas.delete_selection()
            return
        self._remember()
        self.figure.panels.pop(index)
        self.figure.fit_grid(self.figure.cols)
        self.window_.canvas.selected = min(index, len(self.figure.panels) - 1)
        self.sync()

    def _sync_figure(self):
        style = self.figure.style
        self.width_box.setValue(style.width_mm)
        self.height_box.setValue(style.height_mm)
        self.dpi_box.setValue(int(style.dpi))
        self.rows_box.setValue(self.figure.rows)
        self.cols_box.setValue(self.figure.cols)
        self.gap_x.setValue(style.gap_x_mm)
        self.gap_y.setValue(style.gap_y_mm)
        self.shared_levels.setChecked(style.shared_levels)
        self.shared_ranges.setChecked(style.shared_ranges)
        self.edge_labels.setChecked(style.edge_labels_only)
        self.inner_numbers.setChecked(getattr(style, "inner_tick_numbers", False))
        self.equal_aspect.setChecked(style.equal_aspect)
        self.aspect_box.setValue(style.panel_aspect)
        self.font_size.setValue(style.font_pt)
        self.font_combo.setCurrentText(style.font)
        self.tick_dir.setCurrentText(style.tick_direction)
        self.tick_len.setValue(style.tick_len_mm)
        self.minor_box.setValue(int(style.minor_ticks))
        self.tick_sides.setCurrentText(style.tick_sides)
        self.axis_width.setValue(style.axis_width_pt)
        self.axis_color.set_color(style.axis_color)
        self.background.set_color(style.background)
        self.figure_title.setText(self.figure.title)
        self.label_position.setCurrentText(style.panel_label_position)
        self.label_inside.setChecked(style.panel_label_inside)
        self.label_aligned.setChecked(getattr(style, "panel_label_aligned", True))
        self.label_bold.setChecked(style.panel_label_bold)
        self.label_color.set_color(style.panel_label_color)

    # ------------------------------------------------------------------
    # Axes tab
    # ------------------------------------------------------------------
    def _build_axes(self, page):
        style = self.figure.style
        form = QFormLayout(page)

        self.x_from = spin(0, -1e9, 1e9, 4, 0.1, "Left edge of this panel.")
        self.x_to = spin(1, -1e9, 1e9, 4, 0.1, "Right edge.")
        self.y_from = spin(0, -1e9, 1e9, 4, 0.1, "Bottom edge.")
        self.y_to = spin(1, -1e9, 1e9, 4, 0.1, "Top edge.")
        for box in (self.x_from, self.x_to, self.y_from, self.y_to):
            box.valueChanged.connect(self._set_ranges)
        form.addRow("x from / to", self._pair(self.x_from, self.x_to))
        form.addRow("y from / to", self._pair(self.y_from, self.y_to))
        reset = QPushButton("Whole data")
        reset.clicked.connect(self._reset_ranges)
        form.addRow("", reset)

        self.invert_x = QCheckBox("Reverse x")
        self.invert_y = QCheckBox("Reverse y")
        self.invert_x.toggled.connect(
            lambda v: self.apply(lambda p: setattr(p, "invert_x", bool(v))))
        self.invert_y.toggled.connect(
            lambda v: self.apply(lambda p: setattr(p, "invert_y", bool(v))))
        form.addRow("", self.invert_x)
        form.addRow("", self.invert_y)

        self.tick_dir = QComboBox()
        self.tick_dir.addItems(["in", "out"])
        self.tick_dir.currentTextChanged.connect(
            lambda v: self._set_style("tick_direction", v))
        form.addRow("Tick direction", self.tick_dir)
        self.tick_len = spin(style.tick_len_mm, 0.1, 6, 2, 0.1, "Tick length.")
        self.tick_len.valueChanged.connect(lambda v: self._set_style("tick_len_mm", v))
        form.addRow("Tick length (mm)", self.tick_len)
        self.minor_box = whole(style.minor_ticks, 0, 9,
                               "Minor ticks between each labelled one.")
        self.minor_box.valueChanged.connect(
            lambda v: self._set_style("minor_ticks", int(v)))
        form.addRow("Minor ticks", self.minor_box)
        self.tick_sides = QComboBox()
        self.tick_sides.addItems(["all", "left-bottom"])
        self.tick_sides.setToolTip("Ticks on all four sides, or only where "
                                   "the numbers are.")
        self.tick_sides.currentTextChanged.connect(
            lambda v: self._set_style("tick_sides", v))
        form.addRow("Tick sides", self.tick_sides)

        self.x_step = spin(style.x_tick_step, 0, 1e6, 4, 0.1,
                           "Spacing of labelled x ticks; 0 chooses round ones.")
        self.y_step = spin(style.y_tick_step, 0, 1e6, 4, 0.1,
                           "Spacing of labelled y ticks; 0 chooses round ones.")
        self.x_step.valueChanged.connect(lambda v: self._set_style("x_tick_step", v))
        self.y_step.valueChanged.connect(lambda v: self._set_style("y_tick_step", v))
        form.addRow("x tick step", self.x_step)
        form.addRow("y tick step", self.y_step)

        self.axis_width = spin(style.axis_width_pt, 0.1, 4, 2, 0.1, "Frame line width.")
        self.axis_width.valueChanged.connect(
            lambda v: self._set_style("axis_width_pt", v))
        form.addRow("Axis width (pt)", self.axis_width)
        self.axis_color = ColorButton(style.axis_color)
        self.axis_color.colorChanged.connect(lambda c: self._set_style("axis_color", c))
        form.addRow("Axis colour", self.axis_color)
        self.background = ColorButton(style.background)
        self.background.colorChanged.connect(lambda c: self._set_style("background", c))
        form.addRow("Background", self.background)

        for side, attribute in (("Top", "top_axis"), ("Right", "right_axis")):
            group = QGroupBox(f"{side} axis (a second scale)")
            group.setToolTip(
                "A second scale on the far edge: binding against kinetic "
                "energy, Å⁻¹ against degrees, k in units of "
                "π/a. The second value is scale × first + offset.")
            inner = QFormLayout(group)
            enabled = QCheckBox("Show")
            scale_box = spin(1.0, -1e6, 1e6, 6, 0.1, "Second = scale × first + offset.")
            offset_box = spin(0.0, -1e9, 1e9, 6, 0.1, "")
            label_box = QLineEdit()
            inner.addRow("", enabled)
            inner.addRow("Scale", scale_box)
            inner.addRow("Offset", offset_box)
            inner.addRow("Label", label_box)
            form.addRow(group)

            def make(attr, en, sc, off, lab):
                def update(*_):
                    self.apply(lambda p: setattr(
                        p, attr, nf.SecondaryAxis(en.isChecked(), sc.value(),
                                                  off.value(), lab.text())))
                return update
            update = make(attribute, enabled, scale_box, offset_box, label_box)
            enabled.toggled.connect(update)
            scale_box.valueChanged.connect(update)
            offset_box.valueChanged.connect(update)
            label_box.editingFinished.connect(update)
            setattr(self, f"{attribute}_widgets",
                    (enabled, scale_box, offset_box, label_box))

    @staticmethod
    def _pair(first, second):
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(first)
        box.addWidget(second)
        box.addStretch(1)
        return holder

    def _set_ranges(self, *_):
        if self._syncing:
            return
        x = (self.x_from.value(), self.x_to.value())
        y = (self.y_from.value(), self.y_to.value())
        if x[1] <= x[0] or y[1] <= y[0]:
            return
        self.apply(lambda p: (setattr(p, "x_range", x), setattr(p, "y_range", y)))

    def _reset_ranges(self):
        self.apply(lambda p: (setattr(p, "x_range", None), setattr(p, "y_range", None)))
        self._syncing = True
        self._sync_panel()
        self._syncing = False

    # ------------------------------------------------------------------
    # Text tab
    # ------------------------------------------------------------------
    def _build_text(self, page):
        style = self.figure.style
        form = QFormLayout(page)
        hint = QLabel("Sub- and superscripts with _ and ^ : "
                      "<tt>k_{||} (Å^-1)</tt>, <tt>E - E_F</tt>.")
        hint.setWordWrap(True)
        form.addRow(hint)

        self.title_edit = QLineEdit()
        self.xlabel_edit = QLineEdit()
        self.ylabel_edit = QLineEdit()
        self.title_edit.editingFinished.connect(
            lambda: self.apply(lambda p: setattr(p, "title", self.title_edit.text())))
        self.xlabel_edit.editingFinished.connect(
            lambda: self.apply(lambda p: setattr(p, "x_label", self.xlabel_edit.text())))
        self.ylabel_edit.editingFinished.connect(
            lambda: self.apply(lambda p: setattr(p, "y_label", self.ylabel_edit.text())))
        form.addRow("Panel title", self.title_edit)
        form.addRow("x label", self.xlabel_edit)
        form.addRow("y label", self.ylabel_edit)

        self.figure_title = QLineEdit()
        self.figure_title.editingFinished.connect(self._set_figure_title)
        form.addRow("Figure title", self.figure_title)

        self.font_combo = QComboBox()
        self.font_combo.setEditable(True)
        self.font_combo.addItems(["Helvetica", "Arial", "DejaVu Sans",
                                  "Times New Roman", "Nimbus Sans"])
        self.font_combo.currentTextChanged.connect(lambda v: self._set_style("font", v))
        form.addRow("Font", self.font_combo)
        self.font_size = spin(style.font_pt, 3, 40, 1, 0.5, "Base font size.")
        self.font_size.valueChanged.connect(lambda v: self._set_style("font_pt", v))
        form.addRow("Font size (pt)", self.font_size)
        self.label_size = spin(style.label_pt, 0, 40, 1, 0.5,
                               "Axis labels; 0 follows the base size.")
        self.tick_size = spin(style.tick_pt, 0, 40, 1, 0.5,
                              "Tick numbers; 0 follows the base size.")
        self.annot_size = spin(style.annotation_pt, 0, 40, 1, 0.5,
                               "Annotations; 0 follows the base size.")
        self.label_size.valueChanged.connect(lambda v: self._set_style("label_pt", v))
        self.tick_size.valueChanged.connect(lambda v: self._set_style("tick_pt", v))
        self.annot_size.valueChanged.connect(lambda v: self._set_style("annotation_pt", v))
        form.addRow("Label size (pt)", self.label_size)
        form.addRow("Tick size (pt)", self.tick_size)
        form.addRow("Annotation size", self.annot_size)

        group = QGroupBox("Panel letter")
        inner = QFormLayout(group)
        self.label_edit = QLineEdit()
        self.label_edit.editingFinished.connect(
            lambda: self.apply(lambda p: setattr(p, "label", self.label_edit.text())))
        inner.addRow("Text", self.label_edit)
        nudge = QHBoxLayout()
        self.label_dx = spin(0.0, -50, 50, 1, 0.5, "Move this panel's letter right (mm).")
        self.label_dy = spin(0.0, -50, 50, 1, 0.5, "Move it down (mm).")
        for box in (self.label_dx, self.label_dy):
            box.valueChanged.connect(lambda _v: self.apply(lambda p: setattr(
                p, "label_offset", (self.label_dx.value(), self.label_dy.value()))))
        nudge.addWidget(QLabel("x"))
        nudge.addWidget(self.label_dx)
        nudge.addWidget(QLabel("y"))
        nudge.addWidget(self.label_dy)
        inner.addRow("Nudge (mm)", nudge)
        self.label_position = QComboBox()
        self.label_position.addItems(list(CORNERS))
        self.label_position.currentTextChanged.connect(
            lambda v: self._set_style("panel_label_position", v))
        inner.addRow("Position", self.label_position)
        self.label_inside = QCheckBox("Inside the panel")
        self.label_inside.toggled.connect(
            lambda v: self._set_style("panel_label_inside", bool(v)))
        inner.addRow("", self.label_inside)
        self.label_aligned = QCheckBox("In line: one height per row, one edge per column")
        self.label_aligned.setToolTip(
            "Letters of panels side by side sit at the same height, of panels "
            "one above another at the same left edge, whatever titles or axes "
            "each panel has.")
        self.label_aligned.toggled.connect(
            lambda v: self._set_style("panel_label_aligned", bool(v)))
        inner.addRow("", self.label_aligned)
        self.label_bold = QCheckBox("Bold")
        self.label_bold.toggled.connect(
            lambda v: self._set_style("panel_label_bold", bool(v)))
        inner.addRow("", self.label_bold)
        self.label_pt = spin(style.panel_label_pt, 0, 40, 1, 0.5,
                             "0 follows the base size + 1.")
        self.label_pt.valueChanged.connect(
            lambda v: self._set_style("panel_label_pt", v))
        inner.addRow("Size (pt)", self.label_pt)
        self.label_color = ColorButton(style.panel_label_color)
        self.label_color.colorChanged.connect(
            lambda c: self._set_style("panel_label_color", c))
        inner.addRow("Colour (inside)", self.label_color)
        form.addRow(group)

    def _set_figure_title(self):
        self.figure.title = self.figure_title.text()
        self.redraw()

    # ------------------------------------------------------------------
    # Colour tab
    # ------------------------------------------------------------------
    def _build_colour(self, page):
        form = QFormLayout(page)
        self.cmap_combo = QComboBox()
        self.cmap_combo.addItems(colormaps.COLORMAP_NAMES)
        self.cmap_combo.currentTextChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "colormap", v)))
        form.addRow("Colormap", self.cmap_combo)
        self.flip_box = QCheckBox("Reverse")
        self.flip_box.toggled.connect(
            lambda v: self.apply(lambda p: setattr(p, "flip", bool(v))))
        form.addRow("", self.flip_box)

        self.level_lo = spin(0, -1e12, 1e12, 4, 1.0, "Bottom of the colour window.")
        self.level_hi = spin(1, -1e12, 1e12, 4, 1.0, "Top of the colour window.")
        for box in (self.level_lo, self.level_hi):
            box.valueChanged.connect(self._set_levels)
        form.addRow("Levels", self._pair(self.level_lo, self.level_hi))
        auto = QPushButton("From the data")
        auto.clicked.connect(lambda: (self.apply(lambda p: setattr(p, "levels", None)),
                                      self._resync()))
        form.addRow("", auto)

        self.gamma_box = spin(1.0, 0.05, 20, 2, 0.05,
                              "Below 1 lifts weak features out of the background.")
        self.gamma_box.valueChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "gamma", v)))
        form.addRow("Gamma", self.gamma_box)
        self.smooth_box = QCheckBox("Interpolate between data points")
        self.smooth_box.toggled.connect(
            lambda v: self.apply(lambda p: setattr(p, "smooth", bool(v))))
        form.addRow("", self.smooth_box)

        group = QGroupBox("Colour bar")
        inner = QFormLayout(group)
        self.cbar_box = QCheckBox("Show")
        self.cbar_box.toggled.connect(
            lambda v: self.apply(lambda p: setattr(p, "colorbar", bool(v))))
        inner.addRow("", self.cbar_box)
        self.cbar_label = QLineEdit()
        self.cbar_label.editingFinished.connect(
            lambda: self.apply(lambda p: setattr(p, "colorbar_label",
                                                 self.cbar_label.text())))
        inner.addRow("Label", self.cbar_label)
        self.cbar_ends = QComboBox()
        self.cbar_ends.addItems(["values", "high-low", "none"])
        self.cbar_ends.setToolTip("What the bar's two ends say: the levels, "
                                  "the words High and Low, or nothing.")
        self.cbar_ends.currentTextChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "colorbar_ends", v)))
        inner.addRow("Ends", self.cbar_ends)
        self.cbar_length = spin(100.0, 10.0, 100.0, 0, 5.0,
                                "The bar's length, % of the panel's height.")
        self.cbar_length.valueChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "colorbar_length", v / 100.0)))
        inner.addRow("Length (%)", self.cbar_length)
        self.cbar_position = QComboBox()
        self.cbar_position.addItems(["right", "below"])
        self.cbar_position.setToolTip("Upright beside the panel, or lying "
                                      "under it (centred).")
        self.cbar_position.currentTextChanged.connect(
            lambda v: self.apply(lambda p: setattr(p, "colorbar_position", v)))
        inner.addRow("Position", self.cbar_position)
        self.cbar_width = spin(self.figure.style.colorbar_mm, 0.5, 20, 1, 0.2, "")
        self.cbar_width.valueChanged.connect(
            lambda v: self._set_style("colorbar_mm", v))
        inner.addRow("Width (mm)", self.cbar_width)
        form.addRow(group)

        group = QGroupBox("Scale bar")
        group.setToolTip("For a real-space map, where the axes are usually "
                         "taken off and a bar of known length replaces them.")
        inner = QFormLayout(group)
        self.bar_box = QCheckBox("Show")
        self.bar_box.toggled.connect(self._set_scale_bar)
        inner.addRow("", self.bar_box)
        self.bar_length = spin(0, 0, 1e9, 4, 1.0,
                               "Length in data units; 0 picks a round one.")
        self.bar_position = QComboBox()
        self.bar_position.addItems(list(CORNERS))
        self.bar_color = ColorButton("#ffffff")
        self.bar_thickness = spin(2.5, 0.2, 20, 1, 0.2, "")
        self.bar_unit = QLineEdit()
        self.bar_unit.setPlaceholderText("from the x label")
        self.bar_label_box = QCheckBox("Write the length beside it")
        self.bar_label_box.setChecked(True)
        for widget, signal in ((self.bar_length, "valueChanged"),
                               (self.bar_thickness, "valueChanged"),
                               (self.bar_position, "currentTextChanged"),
                               (self.bar_color, "colorChanged"),
                               (self.bar_label_box, "toggled")):
            getattr(widget, signal).connect(self._set_scale_bar)
        self.bar_unit.editingFinished.connect(self._set_scale_bar)
        inner.addRow("Length", self.bar_length)
        inner.addRow("Position", self.bar_position)
        inner.addRow("Colour", self.bar_color)
        inner.addRow("Thickness (pt)", self.bar_thickness)
        inner.addRow("Unit", self.bar_unit)
        inner.addRow("", self.bar_label_box)
        form.addRow(group)

    def _set_levels(self, *_):
        if self._syncing:
            return
        lo, hi = self.level_lo.value(), self.level_hi.value()
        if hi <= lo:
            return
        self.apply(lambda p: setattr(p, "levels", (lo, hi)))

    def _resync(self):
        self._syncing = True
        try:
            self._sync_panel()
        finally:
            self._syncing = False
        self.redraw()

    def _set_scale_bar(self, *_):
        if self._syncing:
            return
        if not self.bar_box.isChecked():
            self.apply(lambda p: setattr(p, "scale_bar", None))
            return
        bar = ScaleBar(length=self.bar_length.value(),
                       position=self.bar_position.currentText(),
                       color=self.bar_color.color(),
                       unit=self.bar_unit.text(),
                       thickness_pt=self.bar_thickness.value(),
                       show_label=self.bar_label_box.isChecked())
        self.apply(lambda p: setattr(p, "scale_bar", ScaleBar(**vars(bar))))

    # ------------------------------------------------------------------
    # Overlays tab
    # ------------------------------------------------------------------
    def _build_overlays(self, page):
        layout = QVBoxLayout(page)

        group = QGroupBox("Reference lines")
        inner = QFormLayout(group)
        self.line_axis = QComboBox()
        self.line_axis.addItems(["horizontal (a y value)", "vertical (an x value)"])
        self.line_value = spin(0, -1e9, 1e9, 5, 0.05, "Where the line goes.")
        self.line_color = ColorButton("#ffffff")
        self.line_style = QComboBox()
        self.line_style.addItems(list(PEN_STYLES))
        self.line_style.setCurrentText("dashed")
        self.line_width = spin(0.8, 0.1, 6, 2, 0.1, "")
        self.line_label = QLineEdit()
        self.line_label.setPlaceholderText("optional, e.g. E_F")
        inner.addRow("Direction", self.line_axis)
        inner.addRow("Value", self.line_value)
        inner.addRow("Colour", self.line_color)
        inner.addRow("Style", self.line_style)
        inner.addRow("Width (pt)", self.line_width)
        inner.addRow("Label", self.line_label)
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        add = QPushButton("Add")
        add.clicked.connect(self._add_line)
        ef = QPushButton("From the fit")
        ef.setToolTip("Uses the fitted E_F this dataset carries, if it was "
                      "produced by the Fermi-level fit.")
        ef.clicked.connect(self._add_ef_line)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self.apply(lambda p: p.lines.clear()))
        box.addWidget(add)
        box.addWidget(ef)
        box.addWidget(clear)
        inner.addRow("", row)
        layout.addWidget(group)

        note = QLabel(
            "Arrows, lines, boxes and text are drawn straight on the page "
            "with the tools on the left of the window; a magnified region "
            "is the <b>Zoom-in inset</b> tool. The lines here sit at a "
            "value of the data (E_F, k = 0) and follow the panel's axes.")
        note.setWordWrap(True)
        layout.addWidget(note)

        group = QGroupBox("Curves drawn on the panel")
        inner = QVBoxLayout(group)
        note = QLabel(
            "Polylines in data coordinates — a Brillouin-zone boundary, "
            "a calculated band, a fitted dispersion. A Brillouin-zone panel "
            "will hand them over through this list; anything can, by "
            "appending nf.Overlay objects to the panel.")
        note.setWordWrap(True)
        inner.addWidget(note)
        self.overlay_list = QListWidget()
        self.overlay_list.setMaximumHeight(110)
        self.overlay_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.overlay_list.setToolTip("Select curves to restyle them below "
                                     "(none selected: all of them).")
        inner.addWidget(self.overlay_list)
        style_row = QWidget()
        form = QFormLayout(style_row)
        form.setContentsMargins(0, 0, 0, 0)
        self.curve_colour = ColorButton("#000000")
        self.curve_width = spin(0.8, 0.1, 8, 2, 0.1, "Line width (pt).")
        self.curve_style = QComboBox()
        self.curve_style.addItems(list(PEN_STYLES))
        self.curve_marker = QComboBox()
        for text, code in (("none", ""), ("● circle", "o"), ("■ square", "s"),
                           ("▲ triangle", "^"), ("▼ triangle", "v"),
                           ("◆ diamond", "d")):
            self.curve_marker.addItem(text, code)
        self.curve_marker_size = spin(1.0, 0.2, 6, 2, 0.1, "Symbol size (mm).")
        self.curve_joined = QCheckBox("joined by a line")
        self.curve_joined.setChecked(True)
        self.curve_bars = QCheckBox("± σ as error bars")
        self.curve_bars.setToolTip(
            "A curve whose uncertainty came in as two dotted ± σ curves gets "
            "them as error bars at its points instead (and the dotted "
            "curves go).")
        marker_row = QHBoxLayout()
        marker_row.addWidget(self.curve_marker)
        marker_row.addWidget(self.curve_marker_size)
        form.addRow("Colour", self.curve_colour)
        form.addRow("Width (pt)", self.curve_width)
        form.addRow("Style", self.curve_style)
        form.addRow("Symbols", marker_row)
        form.addRow("", self.curve_joined)
        form.addRow("", self.curve_bars)
        restyle = QPushButton("Apply to the curves")
        restyle.clicked.connect(lambda: self.restyle_curves())
        form.addRow("", restyle)
        inner.addWidget(style_row)
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        copy_all = QPushButton("Copy to all panels")
        copy_all.setToolTip("Copy this panel's lines and marks to every panel.")
        copy_all.clicked.connect(self._copy_overlays)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: (self.apply(lambda p: p.overlays.clear()),
                                       self._resync()))
        box.addWidget(copy_all)
        box.addWidget(clear)
        box.addStretch(1)
        inner.addWidget(row)
        layout.addWidget(group)
        layout.addStretch(1)

    def _add_line(self):
        axis = "y" if self.line_axis.currentIndex() == 0 else "x"
        line = Line(value=self.line_value.value(), axis=axis,
                    color=self.line_color.color(),
                    width_pt=self.line_width.value(),
                    style=self.line_style.currentText(),
                    label=self.line_label.text())
        self.apply(lambda p: p.lines.append(Line(**vars(line))))

    def _add_ef_line(self):
        panel = self.panel()
        if panel is None:
            return
        info = dict(panel.data.info or {})
        for key in ("fitEF.ef", "kcut.ef", "ef"):
            if key in info:
                try:
                    value = float(info[key])
                except (TypeError, ValueError):
                    continue
                self.line_value.setValue(value)
                self.line_label.setText("E_F")
                self._add_line()
                return
        QMessageBox.information(
            self, "Reference line",
            "This dataset does not carry a fitted E_F. Fit the Fermi level "
            "first, or type the value above.")

    def restyle_curves(self, rows=None):
        """Colour, width, dash, symbols and error bars for the selected
        curves of the panel (all of them when none is selected)."""
        panel = self.panel()
        if panel is None or not panel.overlays:
            return
        if rows is None:
            rows = sorted(i.row() for i in self.overlay_list.selectedIndexes())
        rows = rows or list(range(len(panel.overlays)))
        chosen = [panel.overlays[i] for i in rows if i < len(panel.overlays)]
        self._remember()
        removed = []
        for overlay in chosen:
            overlay.color = self.curve_colour.color()
            overlay.width_pt = self.curve_width.value()
            overlay.style = self.curve_style.currentText()
            overlay.marker = self.curve_marker.currentData() or ""
            overlay.marker_mm = self.curve_marker_size.value()
            overlay.line = self.curve_joined.isChecked()
            if self.curve_bars.isChecked() and not overlay.y_errors:
                plus = next((o for o in panel.overlays
                             if o.name == f"{overlay.name} +σ"), None)
                minus = next((o for o in panel.overlays
                              if o.name == f"{overlay.name} −σ"), None)
                if plus is not None and len(plus.ys) == len(overlay.ys):
                    overlay.y_errors = [float(p) - float(y)
                                        for p, y in zip(plus.ys, overlay.ys)]
                    removed += [plus] + ([minus] if minus is not None else [])
            elif not self.curve_bars.isChecked():
                overlay.y_errors = []
        panel.overlays = [o for o in panel.overlays if o not in removed]
        self._resync()
        self.redraw()

    def _copy_overlays(self):
        panel = self.panel()
        if panel is None:
            return
        source = [Overlay(**vars(o)) for o in panel.overlays]
        for other in self.figure.panels:
            if other is panel:
                continue
            other.overlays = [Overlay(**vars(o)) for o in source]
        self.redraw()

    # ------------------------------------------------------------------
    # Export tab
    # ------------------------------------------------------------------
    def _build_export(self, page):
        form = QFormLayout(page)
        note = QLabel(
            "The preview and the file come from the same painter, so what "
            "is on screen is what is written.")
        note.setWordWrap(True)
        form.addRow(note)

        self.format_combo = QComboBox()
        self.format_combo.addItems([
            "PDF (vector, data embedded at the dpi above)",
            "SVG (vector)",
            "PNG (raster, transparent background allowed)",
            "TIFF (raster)",
            "Two files: EPS axes + PNG data (for Illustrator)"])
        form.addRow("Format", self.format_combo)
        save = QPushButton("Save figure...")
        save.clicked.connect(self._save)
        form.addRow("", save)

        clipboard = QPushButton("Copy figure to the clipboard")
        clipboard.setToolTip("At the dpi above, for pasting into a draft.")
        clipboard.clicked.connect(self.window_.copy_to_clipboard)
        form.addRow("", clipboard)

        group = QGroupBox("Style")
        inner = QFormLayout(group)
        hint = QLabel("Save how this figure looks and apply it to the next "
                      "one, so every figure in a paper matches. The data is "
                      "not part of it.")
        hint.setWordWrap(True)
        inner.addRow(hint)
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        save_style = QPushButton("Save style...")
        save_style.clicked.connect(self._save_style)
        load_style = QPushButton("Load style...")
        load_style.clicked.connect(self._load_style)
        box.addWidget(save_style)
        box.addWidget(load_style)
        inner.addRow("", row)
        form.addRow(group)

    def _save(self):
        index = self.format_combo.currentIndex()
        self.window_.export_figure(("pdf", "svg", "png", "tif", "layers")[index])

    def _save_style(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the figure style", "figure_style.json", "JSON (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        self.figure.save_style(path)
        self.status.setText(f"Style written to {os.path.basename(path)}")

    def _load_style(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load a figure style", "", "JSON (*.json)")
        if not path:
            return
        try:
            self.figure.load_style(path)
        except Exception as exc:
            QMessageBox.warning(self, "Style", f"Could not read that style:\n{exc}")
            return
        self.sync()

    # ------------------------------------------------------------------
    def _sync_panel(self):
        panel = self.panel()
        if panel is None:
            return
        (x0, x1), (y0, y1) = self.figure.panel_ranges(panel)
        self.x_from.setValue(x0)
        self.x_to.setValue(x1)
        self.y_from.setValue(y0)
        self.y_to.setValue(y1)
        self.invert_x.setChecked(panel.invert_x)
        self.invert_y.setChecked(panel.invert_y)
        self.title_edit.setText(panel.title)
        self.xlabel_edit.setText(panel.label_x())
        self.ylabel_edit.setText(panel.label_y())
        self.label_edit.setText(panel.label)
        dx, dy = getattr(panel, "label_offset", (0.0, 0.0)) or (0.0, 0.0)
        self.label_dx.setValue(float(dx))
        self.label_dy.setValue(float(dy))
        self.cmap_combo.setCurrentText(panel.colormap)
        self.flip_box.setChecked(panel.flip)
        lo, hi = self.figure.panel_levels(panel)
        self.level_lo.setValue(lo)
        self.level_hi.setValue(hi)
        self.gamma_box.setValue(panel.gamma)
        self.smooth_box.setChecked(panel.smooth)
        self.cbar_box.setChecked(panel.colorbar)
        self.cbar_label.setText(panel.colorbar_label)
        self.cbar_ends.setCurrentText(getattr(panel, "colorbar_ends", "values"))
        self.cbar_length.setValue(100.0 * float(getattr(panel, "colorbar_length", 1.0)))
        self.cbar_position.setCurrentText(getattr(panel, "colorbar_position", "right"))
        bar = panel.scale_bar
        self.bar_box.setChecked(bar is not None)
        if bar is not None:
            self.bar_length.setValue(bar.length)
            self.bar_position.setCurrentText(bar.position)
            self.bar_color.set_color(bar.color)
            self.bar_thickness.setValue(bar.thickness_pt)
            self.bar_unit.setText(bar.unit)
            self.bar_label_box.setChecked(bar.show_label)
        kind = panel.data.kind
        self.content_label.setText(
            "empty -- load a dataset or a picture" if kind == "empty"
            else f"picture: {panel.data.name}" if kind == "picture"
            else f"{panel.data.name or kind}"
            + (" (magnified region)" if panel.zoom_of else ""))
        frame = self.window_.canvas._frame_of(panel) \
            if hasattr(self.window_, "canvas") else panel.frame
        if frame is not None:
            for box, value in zip((self.pos_x, self.pos_y, self.pos_w, self.pos_h), frame):
                box.setValue(float(value))
        self.role_combo.setCurrentIndex(1 if panel.role == "inset" else 0)
        span = tuple(getattr(panel, "span", None) or (1, 1))
        self.span_rows.setValue(int(span[0]))
        self.span_cols.setValue(int(span[1]))
        index = self.figure.panels.index(panel)
        self.xlab_box.setChecked(self.figure.shows_x_labels(index))
        self.ylab_box.setChecked(self.figure.shows_y_labels(index))
        self.panel_font.setValue(panel.font_pt)
        for attribute in ("top_axis", "right_axis"):
            axis = getattr(panel, attribute) or nf.SecondaryAxis()
            enabled, scale_box, offset_box, label_box = getattr(
                self, f"{attribute}_widgets")
            enabled.setChecked(axis.enabled)
            scale_box.setValue(axis.scale)
            offset_box.setValue(axis.offset)
            label_box.setText(axis.label)
        self.overlay_list.clear()
        for overlay in panel.overlays:
            self.overlay_list.addItem(
                overlay.name or f"{len(overlay.xs)} points")

    def closeEvent(self, event):
        if not self.embedded:
            self.window_._tools = None
        super().closeEvent(event)


# --------------------------------------------------------------------------
# Turning this program's datasets into panels
# --------------------------------------------------------------------------
def panel_from_arrays(array, x, y, x_label="", y_label="", name="", info=None,
                      colormap="gray", flip=False, smooth=True,
                      sources=None) -> Panel:
    """A panel of an image. ``sources`` names what it was made from
    (:func:`tools.output.figfile.source_record`); by default the origin
    ``info`` records."""
    from arpes_viewer.tools.output.figfile import sources_from_info

    data = PanelData(array=np.asarray(array, dtype=float),
                     x=np.asarray(x, dtype=float), y=np.asarray(y, dtype=float),
                     x_label=x_label, y_label=y_label, name=name,
                     info=dict(info or {}))
    data.sources = list(sources) if sources is not None else sources_from_info(info)
    return Panel(data=data, colormap=colormap, flip=flip, smooth=smooth)


def panel_from_dataset(data, name="") -> Panel:
    """A Cut (or anything with a 2-D ``scan.value``) as a panel; a curve
    dataset as its curves, with ±σ where it carries uncertainties."""
    scan = data.scan
    from arpes_viewer.loader.scan import CURVE_KINDS
    if getattr(data, "kind", None) in CURVE_KINDS:
        from arpes_viewer.tools.spectra import curves as C
        from arpes_viewer.ui.viewers.curves import curve_panel, _colour

        values = np.asarray(scan.value, dtype=float)
        values = values[:, None] if values.ndim == 1 else values
        names = C.channel_names(scan.info, values.shape[1], data.kind)
        columns, errors = [], {}
        for index in C.data_channels(names):
            columns.append((names[index], values[:, index], _colour(index)))
            sigma = C.sigma_of(names, index)
            if sigma is not None:
                errors[names[index]] = values[:, sigma]
        labels = getattr(scan, "labels", {}) or {}
        panel = curve_panel(scan.x, columns, x_label=labels.get("x", ""),
                            y_label=C.value_label(scan.info),
                            name=name or getattr(data, "source_label", "") or "curve",
                            errors=errors)
        panel.data.sources = _dataset_sources(data)
        return panel
    if getattr(scan, "value", None) is None or np.asarray(scan.value).ndim != 2:
        raise ValueError("only a two-dimensional dataset can be a panel on "
                         "its own; take a slice of a map first")
    labels = getattr(scan, "labels", {}) or {}
    panel = panel_from_arrays(scan.value, scan.x, scan.y,
                              labels.get("x", ""), labels.get("y", ""),
                              name or getattr(data, "source_label", "") or "panel",
                              info=getattr(scan, "info", {}),
                              sources=_dataset_sources(data))
    # a calculation saved along a path: its points' names on the k axis
    from arpes_viewer.ui.viewers.windows import path_points

    panel.x_tick_labels = path_points(getattr(scan, "info", {}))
    return panel


def _dataset_sources(data) -> list:
    """The original file a dataset began as (its info's origin, else the
    file it was read from), for a panel made of it."""
    from arpes_viewer.tools.output.figfile import sources_from_info

    info = getattr(getattr(data, "scan", None), "info", None) or {}
    return sources_from_info(info, getattr(data, "path", "") or "")


class SliceSeriesDialog(QDialog):
    """A page of slices through a cube, which is what a Fermi-surface figure
    or an energy-dependence figure is made of.

    Three choices -- which axis to slice, where, and how far to integrate:
    the positions can be typed, or taken as *n* evenly spaced
    values, and the titles are written from the axis's own label and unit
    rather than a hard-coded list of four units.
    """

    def __init__(self, parent, axes, labels, kind="map", colormap="gray",
                 flip=False, zone=None):
        super().__init__(parent)
        self.setWindowTitle("Slice series figure")
        self.axes = axes            # (x, y, z) arrays
        self.labels = labels        # (x, y, z) labels
        layout = QVBoxLayout(self)
        intro = QLabel(
            "One panel per slice through the cube. The other two axes become "
            "each panel's picture.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.direction = QComboBox()
        for index, label in enumerate(labels):
            self.direction.addItem(f"along {label}")
        self.direction.setCurrentIndex(2)
        self.direction.currentIndexChanged.connect(self._direction_changed)
        form.addRow("Slice", self.direction)

        self.mode_even = QRadioButton("evenly spaced")
        self.mode_typed = QRadioButton("at these values")
        self.mode_even.setChecked(True)
        mode_row = QWidget()
        mode_box = QHBoxLayout(mode_row)
        mode_box.setContentsMargins(0, 0, 0, 0)
        mode_box.addWidget(self.mode_even)
        mode_box.addWidget(self.mode_typed)
        mode_box.addStretch(1)
        form.addRow("Positions", mode_row)

        self.count_box = whole(6, 1, 64, "How many slices.")
        self.count_box.valueChanged.connect(self._refresh)
        form.addRow("Number", self.count_box)
        self.from_box = spin(0, -1e9, 1e9, 4, 0.05, "First slice.")
        self.to_box = spin(1, -1e9, 1e9, 4, 0.05, "Last slice.")
        self.from_box.valueChanged.connect(self._refresh)
        self.to_box.valueChanged.connect(self._refresh)
        form.addRow("From / to", FigureToolsDialog._pair(self.from_box, self.to_box))
        self.values_edit = QLineEdit()
        self.values_edit.setPlaceholderText("e.g. 0, -0.1, -0.25")
        self.values_edit.editingFinished.connect(self._refresh)
        form.addRow("Values", self.values_edit)

        self.width_box = spin(0, 0, 1e9, 4, 0.01,
                              "Integrate this far either side of each slice; "
                              "0 takes the single nearest plane.")
        self.width_box.valueChanged.connect(self._refresh)
        form.addRow("Integrate ±", self.width_box)

        self.cols_box = whole(3, 1, 12, "Columns in the figure.")
        form.addRow("Columns", self.cols_box)
        self.title_box = QCheckBox("Title each panel with its position")
        self.title_box.setChecked(True)
        form.addRow("", self.title_box)
        self.nominal_box = QCheckBox("Title with the value asked for "
                                     "(e.g. −0.2 eV), not the plane's own")
        self.nominal_box.setChecked(True)
        self.nominal_box.setToolTip(
            "The panel is still made from the nearest recorded plane (and "
            "the window around it); that plane's own value is kept in the "
            "panel's information.")
        form.addRow("", self.nominal_box)
        self.shared_box = QCheckBox("Same colour scale everywhere")
        self.shared_box.setChecked(True)
        form.addRow("", self.shared_box)

        # the colour scale at creation, rather than panel by panel afterwards
        self.colormap_box = QComboBox()
        from arpes_viewer.tools.output.colormaps import COLORMAP_NAMES
        self.colormap_box.addItems(list(COLORMAP_NAMES))
        self.colormap_box.setCurrentText(str(colormap))
        form.addRow("Colour map", self.colormap_box)
        self.flip_box = QCheckBox("Inverted")
        self.flip_box.setChecked(bool(flip))
        form.addRow("", self.flip_box)
        self.low_box = spin(0.0, 0.0, 100.0, 2, 0.5,
                            "Lower end of the colour scale, as a percentile "
                            "of each panel's values (0 = its minimum).")
        self.high_box = spin(100.0, 0.0, 100.0, 2, 0.5,
                             "Upper end, as a percentile (100 = maximum).")
        form.addRow("Levels (percentile)",
                    FigureToolsDialog._pair(self.low_box, self.high_box))
        self.gamma_box = spin(1.0, 0.05, 10.0, 2, 0.05,
                              "Gamma of the colour scale (1 = linear).")
        form.addRow("Gamma", self.gamma_box)
        self.zone_box = QCheckBox("Draw the Brillouin zone, as on the map")
        self.zone_box.setChecked(zone is not None)
        self.zone_box.setEnabled(zone is not None)
        self.zone_box.setToolTip(
            "The zone drawn on the map (BZ overlap) on every constant-energy "
            "panel, each edge once." if zone is not None else
            "No zone is drawn on this map: draw one with BZ overlap first.")
        form.addRow("", self.zone_box)
        layout.addLayout(form)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Make the figure")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for radio in (self.mode_even, self.mode_typed):
            radio.toggled.connect(self._refresh)
        self._direction_changed()

    def _direction_changed(self, *_):
        axis = np.asarray(self.axes[self.direction.currentIndex()], dtype=float)
        self.from_box.setValue(float(axis.min()))
        self.to_box.setValue(float(axis.max()))
        self._refresh()

    def _refresh(self, *_):
        even = self.mode_even.isChecked()
        self.count_box.setEnabled(even)
        self.from_box.setEnabled(even)
        self.to_box.setEnabled(even)
        self.values_edit.setEnabled(not even)
        values = self.values()
        # The greyed half shows what the other one gives -- the positions
        # the even spacing works out to, or the number and range of the
        # typed ones -- never what was left there from before.
        if even:
            self.values_edit.setText(", ".join(f"{v:.6g}" for v in values))
        else:
            for box, value in ((self.count_box, len(values)),
                               (self.from_box, min(values)), (self.to_box, max(values))):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
        axis = np.asarray(self.axes[self.direction.currentIndex()], dtype=float)
        step = abs(float(axis[1] - axis[0])) if axis.size > 1 else 0.0
        planes = max(int(round(2 * self.width_box.value() / step)) + 1, 1) if step else 1
        self.note.setText(
            f"{len(values)} panel(s); each sums {planes} plane(s) of the "
            f"{axis.size} along {self.labels[self.direction.currentIndex()]}.")

    def values(self):
        if self.mode_even.isChecked():
            return list(np.linspace(self.from_box.value(), self.to_box.value(),
                                    max(int(self.count_box.value()), 1)))
        out = []
        for chunk in self.values_edit.text().replace(";", ",").split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                out.append(float(chunk))
            except ValueError:
                continue
        return out or [float(np.mean(self.axes[self.direction.currentIndex()]))]

    def settings(self):
        return {"axis": self.direction.currentIndex(),
                "values": self.values(),
                "half_width": self.width_box.value(),
                "cols": int(self.cols_box.value()),
                "titles": self.title_box.isChecked(),
                "nominal_titles": self.nominal_box.isChecked(),
                "shared": self.shared_box.isChecked(),
                "colormap": self.colormap_box.currentText(),
                "flip": self.flip_box.isChecked(),
                "percentiles": (self.low_box.value(), self.high_box.value()),
                "gamma": self.gamma_box.value(),
                "zone": self.zone_box.isChecked()}


def slice_panels(cube, axes, labels, *, axis: int, values, half_width: float = 0.0,
                 titles: bool = True, colormap="gray", flip=False,
                 nominal_titles: bool = True, percentiles=(0.0, 100.0),
                 gamma: float = 1.0, zone=None, zone_style="solid",
                 high_factor: float = 1.0, zone_color: str = None,
                 zone_width: float = 0.6, zone_labels: bool = True):
    """Cut a cube into panels along one axis.

    ``cube`` is ``(x, y, z)``; slicing along one axis leaves the other two
    as the panel's picture, in the order they appear -- so a constant-energy
    slice of a map comes out as the two angles, and a slice along an angle
    comes out as the other angle against energy.

    Each panel is made from the plane nearest the value asked for (and the
    planes within ``half_width`` of it). Its title is the value asked for
    (``nominal_titles``: "−0.2 eV", not "−0.002192 eV" for the plane at
    E_F); the plane's own value and the window are kept in the panel's
    ``data.info`` (``slice.*``). ``percentiles`` and ``gamma`` set each
    panel's colour scale, the span from the lower to the upper level
    stretched by ``high_factor`` (above 1: the strongest intensity is not
    saturated); ``zone``, a
    Brillouin-zone overlay as the map keeps it (``bz_overlay_state``), is
    drawn on constant-energy panels (slicing the third axis), each edge
    once, in ``zone_color`` ("#RRGGBB", or "#AARRGGBB" with transparency:
    "#B8D62020" is a see-through red) at ``zone_width`` pt if given.
    """
    import warnings as _warnings
    from arpes_viewer.tools.crystal.bz2d import unique_edges

    cube = np.asarray(cube, dtype=float)
    axes = [np.asarray(a, dtype=float) for a in axes]
    slicing = axes[axis]
    others = [i for i in range(3) if i != axis]
    unit = nf.unit_of(labels[axis])
    low, high = (float(v) for v in (percentiles or (0.0, 100.0)))
    panels = []
    for value in values:
        centre = int(np.argmin(np.abs(slicing - value)))
        if half_width > 0:
            inside = np.abs(slicing - float(value)) <= half_width
            indices = np.flatnonzero(inside)
            if indices.size == 0:
                indices = np.array([centre])
        else:
            indices = np.array([centre])
        block = np.take(cube, indices, axis=axis)
        with _warnings.catch_warnings():
            # a pixel with no data in any plane of the window (beyond the
            # cone's edge) is a hole, not something to warn about
            _warnings.simplefilter("ignore", RuntimeWarning)
            frame = np.nanmean(block, axis=axis)
        shown = float(value) if nominal_titles else float(slicing[centre])
        name = labels[axis].split('(')[0].strip()
        panel = panel_from_arrays(
            frame, axes[others[0]], axes[others[1]],
            labels[others[0]], labels[others[1]],
            name=f"{name} = {_tidy(shown)}", colormap=colormap, flip=flip)
        panel.data.info.update({
            "slice.axis": labels[axis],
            "slice.nominal": float(value),
            "slice.position": float(slicing[centre]),
            "slice.window": (f"{float(slicing[indices].min()):.6g}.."
                             f"{float(slicing[indices].max()):.6g}"),
            "slice.planes": int(indices.size)})
        if titles:
            panel.title = f"{_tidy(shown)} {unit}".strip()
        finite = frame[np.isfinite(frame)]
        if finite.size and (low > 0.0 or high < 100.0 or high_factor != 1.0):
            lo, hi = np.percentile(finite, (low, high))
            hi = lo + (hi - lo) * float(high_factor) if high_factor != 1.0 else hi
            if hi > lo:
                panel.levels = (float(lo), float(hi))
        panel.gamma = float(gamma)
        if zone and axis == 2:
            for layer in (zone.get("layers") or {}).values():
                for (x0, y0), (x1, y1) in unique_edges(layer.get("polygons", [])):
                    panel.overlays.append(nf.Overlay(
                        xs=[float(x0), float(x1)], ys=[float(y0), float(y1)],
                        color=zone_color or layer.get("color", "#39c2ff"),
                        width_pt=float(zone_width), style=zone_style,
                        name="Brillouin zone"))
            if zone_labels:
                label_color = zone_color or zone.get("label_color") or "#ffd166"
                for text, x, y in zone.get("labels") or []:
                    panel.texts.append(nf.TextNote(
                        x=float(x), y=float(y), text=str(text),
                        color=label_color))
        panels.append(panel)
    return panels


def _tidy(value: float) -> str:
    """A position as a title writes it: "−0.2", "0", "0.15" -- never
    "-0.30000000000000004" from an even spacing, nor "-0" for zero."""
    value = float(value)
    if abs(value) < 1e-9:
        value = 0.0           # -0.0, or -1e-17 from a sum of steps
    text = f"{value:.4g}"
    if text in ("-0", "-0.0"):
        text = "0"
    return text.replace("-", "−")


# --------------------------------------------------------------------------
# The window
# --------------------------------------------------------------------------
class ShapeEditor(QGroupBox):
    """The selected drawing's colour, line, fill and text -- above the
    figure tools while a drawing is selected."""

    def __init__(self, window: "FigureWindow"):
        super().__init__("Selected drawing")
        self.window_ = window
        self.shape = None
        self._syncing = False
        form = QFormLayout(self)
        self.kind = QLabel("")
        form.addRow("Kind", self.kind)
        self.color = ColorButton("#000000")
        self.color.colorChanged.connect(lambda c: self._set("color", c))
        form.addRow("Colour", self.color)
        self.width = spin(0.8, 0.1, 12, 2, 0.1, "Line width (pt).")
        self.width.valueChanged.connect(lambda v: self._set("width_pt", v))
        form.addRow("Width (pt)", self.width)
        self.style = QComboBox()
        self.style.addItems(list(PEN_STYLES))
        self.style.currentTextChanged.connect(lambda v: self._set("style", v))
        form.addRow("Line", self.style)
        self.head = spin(1.6, 0.3, 10, 1, 0.1, "Size of the arrow head (mm).")
        self.head.valueChanged.connect(lambda v: self._set("head_mm", v))
        form.addRow("Head (mm)", self.head)
        self.double = QCheckBox("Heads at both ends")
        self.double.toggled.connect(lambda v: self._set("double", bool(v)))
        form.addRow("", self.double)
        fill_row = QWidget()
        box = QHBoxLayout(fill_row)
        box.setContentsMargins(0, 0, 0, 0)
        self.filled = QCheckBox("Fill")
        self.fill = ColorButton("#ffffff")
        self.filled.toggled.connect(self._set_fill)
        self.fill.colorChanged.connect(self._set_fill)
        box.addWidget(self.filled)
        box.addWidget(self.fill)
        box.addStretch(1)
        form.addRow("", fill_row)
        self.text = QLineEdit()
        self.text.setPlaceholderText("k_x, E_F, Å^-1 ...")
        self.text.editingFinished.connect(lambda: self._set("text", self.text.text()))
        form.addRow("Text", self.text)
        self.size = spin(0.0, 0, 60, 1, 0.5, "Text size (pt); 0 follows the figure.")
        self.size.valueChanged.connect(lambda v: self._set("size_pt", v))
        form.addRow("Size (pt)", self.size)
        self.bold = QCheckBox("Bold")
        self.bold.toggled.connect(lambda v: self._set("bold", bool(v)))
        form.addRow("", self.bold)
        delete = QPushButton("Delete")
        delete.clicked.connect(self.window_.canvas.delete_selection)
        form.addRow("", delete)
        self._rows = {"line": (self.width, self.style), "arrow": (self.head, self.double),
                      "fill": (fill_row,), "text": (self.text, self.size, self.bold)}
        self._form = form

    def show_shape(self, shape):
        self.shape = shape
        self.setVisible(shape is not None)
        if shape is None:
            return
        self._syncing = True
        try:
            self.kind.setText({"arrow": "Arrow", "line": "Line", "rect": "Box",
                               "ellipse": "Ellipse", "text": "Text"}[shape.kind])
            self.color.set_color(shape.color)
            self.width.setValue(shape.width_pt)
            self.style.setCurrentText(shape.style)
            self.head.setValue(shape.head_mm)
            self.double.setChecked(shape.double)
            self.filled.setChecked(bool(shape.fill))
            if shape.fill:
                self.fill.set_color(shape.fill)
            self.text.setText(shape.text)
            self.size.setValue(shape.size_pt)
            self.bold.setChecked(shape.bold)
        finally:
            self._syncing = False
        text = shape.kind == "text"
        visible = {"line": not text, "arrow": shape.kind == "arrow",
                   "fill": shape.kind in ("rect", "ellipse"), "text": text}
        for group, widgets in self._rows.items():
            for widget in widgets:
                widget.setVisible(visible[group])
                label = self._form.labelForField(widget)
                if label is not None:
                    label.setVisible(visible[group])

    def _set(self, name, value):
        if self._syncing or self.shape is None:
            return
        self.window_.remember("shape")
        setattr(self.shape, name, value)
        self.window_.refresh()

    def _set_fill(self, *_):
        self._set("fill", self.fill.color() if self.filled.isChecked() else "")
