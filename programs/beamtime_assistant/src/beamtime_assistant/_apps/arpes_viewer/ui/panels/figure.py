"""
ui/panels/figure.py
===================
The figure composer: the window a frozen slice's "Figure composer..."
button leads to, the figure tools that dress a figure up, and the painter
that draws it. (Not to be confused with a viewer's "Plot tools", which draw
guide lines on the live plot -- see ``ui.viewers.plot_tools``.)

One painter, every output
-------------------------
:class:`FigurePainter` draws a :class:`nf.Figure` onto any Qt paint
device. The preview on screen, the PNG, the TIFF, the vector PDF and the
SVG are the same call with a different device, so a figure cannot look
right in the window and wrong in the file. Text stays text in the PDF and
the SVG; the data itself is a raster embedded at the figure's own dpi,
which is what a journal wants -- an ARPES panel is an image, and pretending
otherwise makes a 40 MB vector file of a million little rectangles.

Everything is laid out in millimetres by ``tools.output.figure`` and multiplied by a
single scale factor here, so "89 mm wide" means 89 mm wide in the PDF and
the same figure at 600 dpi is 2102 px.

What the tools act on
---------------------
:class:`FigureToolsDialog` edits the *selected panel* of the figure, or every
panel at once when "Apply to all panels" is ticked. Its tabs follow what a figure is made of rather than
what Qt calls things: Panels, Axes, Text, Colour, Overlays, Export.
"""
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
    PEN_STYLES, CORNERS, FigurePainter, QSizeF_mm, QMarginsF_zero,
)
from arpes_viewer.ui.panels.figure_canvas import (
    FigureCanvas, _segment_distance,
)
from arpes_viewer.ui.panels.figure_tools import (
    ColorButton, spin, whole, FigureToolsDialog,
    panel_from_arrays, panel_from_dataset, _dataset_sources,
    SliceSeriesDialog, slice_panels, _tidy, ShapeEditor,
)



class FigureWindow(QMainWindow):
    """Where a figure for a paper is put together, like the page it will
    be printed on.

    It starts as a page of empty panels -- (a), (b), (c), (d) -- or with
    the panels it was opened with. Every panel can be dragged and resized
    on the page, a small inset put on top of one (a magnified region of it,
    or another dataset), and each slot filled from the main list or with a
    picture from a file. Arrows, lines, boxes and notes are drawn straight
    on the page with the tools on the left. The figure tools on the right
    set the axes, fonts, colours and the export of the selected panel.
    """

    closed = pyqtSignal(object)

    #: the drawing tools on the left: (tool, label, what it does)
    TOOL_BUTTONS = (
        ("select", "↖  Select / move",
         "Click a panel or a drawing to select it; drag it to move it, drag "
         "a handle to resize it. Del removes it, the arrow keys nudge it "
         "(Shift: 5 mm)."),
        ("slot", "▭  Panel",
         "Drag out a new empty panel. Drawn inside another panel, it becomes "
         "an inset (no letter)."),
        ("zoom", "⊕  Zoom-in inset",
         "Drag out a region of a panel: an inset magnifying it appears in "
         "the panel's corner, and the region is outlined."),
        ("arrow", "→  Arrow", "Drag from the tail to the head. Shift: "
         "horizontal, vertical or 45°."),
        ("line", "╱  Line", "Drag from one end to the other. Shift: "
         "horizontal, vertical or 45°."),
        ("rect", "□  Box", "Drag out a box round a feature."),
        ("ellipse", "○  Ellipse", "Drag out an ellipse."),
        ("text", "T  Text", "Click where the text goes. _ and ^ make sub- "
         "and superscripts: k_x, Å^-1."),
    )

    def __init__(self, panels, title="Figure", parent=None, dataset_source=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        panels = list(panels)
        blank = not panels
        self.figure = Figure(panels, style=FigureStyle())
        if blank:
            self.figure.panels = [Panel(data=nf.empty_data()) for _ in range(4)]
            self.figure.fit_grid(2)
            self.figure.arrange_grid(2, 2)
        else:
            self.figure.fit_grid()
        self.figure.letter_panels()
        #: ``() -> [(label, key)]`` and ``key -> data``, so a panel can be
        #: taken from the launcher's list
        self.dataset_source = dataset_source
        self._undo, self._redo = [], []
        self._last_memory = (None, 0.0)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(4, 4, 4, 4)

        bar = QHBoxLayout()
        self.add_button = QPushButton("Add panel...")
        self.add_button.setToolTip("A new panel holding a dataset from the main list.")
        self.add_button.clicked.connect(self.add_panel_from_list)
        bar.addWidget(self.add_button)
        self.undo_button = QPushButton("↶ Undo")
        self.undo_button.clicked.connect(self.undo)
        self.redo_button = QPushButton("↷ Redo")
        self.redo_button.clicked.connect(self.redo)
        bar.addWidget(self._separator())
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        bar.addWidget(self._separator())
        #: the .afig file this figure was opened from or last saved to
        self.file_path = ""
        for text, slot, tip in (
                ("Open...", lambda: self.open_file(),
                 "Open a figure saved by this program (.afig) in a new window."),
                ("Save", lambda: self.save_file(self.file_path or None),
                 "Save the figure to edit later (.afig), with the data it was "
                 "made from in a “data for …” folder beside it."),
                ("Save as...", lambda: self.save_file(),
                 "Save the figure under a new name (.afig), with its data "
                 "folder.")):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            bar.addWidget(button)
        bar.addWidget(self._separator())
        for text, fmt in (("PDF", "pdf"), ("PNG", "png"), ("SVG", "svg")):
            button = QPushButton(text)
            button.setMaximumWidth(56)
            button.clicked.connect(lambda _c, f=fmt: self.export_figure(f))
            bar.addWidget(button)
        copy_button = QPushButton("Copy")
        copy_button.setMaximumWidth(56)
        copy_button.setToolTip("Put the figure on the clipboard.")
        copy_button.clicked.connect(self.copy_to_clipboard)
        bar.addWidget(copy_button)
        bar.addWidget(self._separator())
        bar.addWidget(QLabel("Zoom"))
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItems(["Fit", "100 %", "150 %", "200 %", "300 %"])
        self.zoom_combo.setToolTip("100 % is the printed size on a 96-dpi screen.")
        self.zoom_combo.currentIndexChanged.connect(self._zoom_changed)
        bar.addWidget(self.zoom_combo)
        self.snap_box = QCheckBox("Snap")
        self.snap_box.setChecked(True)
        self.snap_box.setToolTip("Panels snap to each other's edges and to a "
                                 "0.5 mm grid while they are dragged.")
        bar.addWidget(self.snap_box)
        bar.addStretch(1)
        self.tools_button = QPushButton("Figure tools")
        self.tools_button.setCheckable(True)
        self.tools_button.setChecked(True)
        self.tools_button.setToolTip("Show or hide the figure tools on the right.")
        bar.addWidget(self.tools_button)
        root.addLayout(bar)

        body = QSplitter(Qt.Horizontal)
        body.addWidget(self._tool_palette())
        self.canvas = FigureCanvas(self.figure, self)
        self.painter = self.canvas.painter
        self.snap_box.toggled.connect(lambda on: setattr(self.canvas, "snap", bool(on)))
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setWidget(self.canvas)
        self.scroller = scroller
        body.addWidget(scroller)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        self.shape_editor = ShapeEditor(self)
        self.shape_editor.hide()
        side_layout.addWidget(self.shape_editor)
        self._tools = FigureToolsDialog(self, embedded=True)
        side_layout.addWidget(self._tools, 1)
        self.side = side
        body.addWidget(side)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setStretchFactor(2, 0)
        body.setSizes([170, 700, 440])
        self.tools_button.toggled.connect(side.setVisible)
        root.addWidget(body, 1)

        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        self.canvas.panelPicked.connect(self._panel_picked)
        self.canvas.selectionChanged.connect(self._selection_changed)
        self.canvas.aboutToChange.connect(lambda: self.remember("canvas", force=True))
        self.canvas.changed.connect(self._canvas_changed)
        self.canvas.toolFinished.connect(self._tool_finished)
        self.canvas.panelActivated.connect(self._panel_activated)
        self.canvas.menuRequested.connect(self._context_menu)
        for keys, slot in ((QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo),
                           ("Ctrl+Shift+Z", self.redo)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(slot)

        self.statusBar()
        self.resize(1320, 820)
        self._update_undo()
        self.set_tool("select")
        self.refresh()

    @staticmethod
    def _separator():
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setFrameShadow(QFrame.Sunken)
        return line

    def _tool_palette(self) -> QWidget:
        palette = QWidget()
        column = QVBoxLayout(palette)
        column.setContentsMargins(2, 2, 2, 2)
        heading = QLabel("<b>Draw</b>")
        column.addWidget(heading)
        self.tool_buttons = {}
        for tool, text, tip in self.TOOL_BUTTONS:
            button = QPushButton(text)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.setStyleSheet("text-align: left; padding: 4px 8px;")
            button.clicked.connect(lambda _c, t=tool: self.set_tool(t))
            column.addWidget(button)
            self.tool_buttons[tool] = button
        column.addSpacing(8)
        column.addWidget(QLabel("<b>Selected panel</b>"))
        for text, slot, tip in (
                ("Load from list...", lambda: self.load_from_list(),
                 "Put a dataset from the main list into the selected panel."),
                ("Load picture...", lambda: self.load_picture(),
                 "Put a picture from a file (PNG, JPEG, TIFF...) into the "
                 "selected panel."),
                ("Empty it", lambda: self.empty_panel(),
                 "Take the content out; the panel stays as a slot."),
                ("Delete", lambda: self.canvas.delete_selection(),
                 "Remove the selected panel or drawing (Del).")):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setStyleSheet("text-align: left; padding: 4px 8px;")
            button.clicked.connect(slot)
            column.addWidget(button)
        column.addSpacing(8)
        column.addWidget(QLabel("<b>Page</b>"))
        letter = QPushButton("Re-letter (a), (b)...")
        letter.setToolTip("Letter the panels again in reading order: top to "
                          "bottom, left to right. Insets take no letter.")
        letter.setStyleSheet("text-align: left; padding: 4px 8px;")
        letter.clicked.connect(self.reletter)
        column.addWidget(letter)
        column.addSpacing(8)
        arrange = QLabel("<b>Arrange</b>")
        arrange.setToolTip("Select several panels: click one, then Ctrl+click "
                           "(or Shift+click) the others.")
        column.addWidget(arrange)
        grid = QGridLayout()
        grid.setSpacing(2)
        for n, (text, operation, tip) in enumerate((
                ("⇤ Left", "left", "Line up the selected panels' left edges."),
                ("Right ⇥", "right", "Line up their right edges."),
                ("⤒ Top", "top", "Line up their top edges."),
                ("Bottom ⤓", "bottom", "Line up their bottom edges."),
                ("↔ Centres", "hcenter", "Their centres on one vertical line "
                                          "(the first-selected panel's)."),
                ("↕ Centres", "vcenter", "Their centres on one horizontal line."),
                ("Space ↔", "space-x", "Equal gaps between them, left to right "
                                       "(three or more)."),
                ("Space ↕", "space-y", "Equal gaps between them, top to bottom."),
                ("= Width", "width", "The first-selected panel's width for all."),
                ("= Height", "height", "Its height for all."))):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setStyleSheet("padding: 3px 4px;")
            button.clicked.connect(lambda _c, o=operation: self.arrange(o))
            grid.addWidget(button, n // 2, n % 2)
        column.addLayout(grid)
        column.addStretch(1)
        palette.setMinimumWidth(150)
        palette.setMaximumWidth(220)
        return palette

    # -- tools ---------------------------------------------------------------
    def set_tool(self, tool: str):
        self.canvas.set_tool(tool)
        for name, button in self.tool_buttons.items():
            button.setChecked(name == tool)
        tip = next(t for name, _x, t in self.TOOL_BUTTONS if name == tool)
        self.hint.setText(tip if tool != "select" else
                          "Click a panel or a drawing to select it, drag to move, "
                          "drag a handle to resize. Double-click an empty panel to "
                          "fill it. Right-click for more.")

    def _tool_finished(self):
        self.set_tool(self.canvas.tool)

    def _zoom_changed(self, index):
        self.canvas.zoom = None if index == 0 else (
            (100, 150, 200, 300)[index - 1] / 100.0 * 96.0 / nf.MM_PER_INCH)
        self.canvas.refresh()

    # -- state -------------------------------------------------------------
    def refresh(self):
        self.canvas.refresh()
        width, height = self.painter.size_mm()
        mains = len(self.figure.main_panels())
        insets = len(self.figure.panels) - mains
        self.statusBar().showMessage(
            f"{mains} panel(s)" + (f", {insets} inset(s)" if insets else "")
            + (f", {len(self.figure.shapes)} drawing(s)" if self.figure.shapes else "")
            + f" — {width:.1f} x {height:.1f} mm at {self.figure.style.dpi} dpi")

    def _canvas_changed(self):
        self.refresh()
        if self._tools is not None:
            self._tools.sync()

    def _panel_picked(self, index):
        if self._tools is not None:
            self._tools.panel_combo.setCurrentIndex(index)

    def _selection_changed(self):
        self.shape_editor.show_shape(self.canvas.selected_shape())

    def open_tools(self):
        """Show the figure tools (they live on the right of the window)."""
        self.tools_button.setChecked(True)
        self.side.setVisible(True)
        return self._tools

    # -- undo ----------------------------------------------------------------
    def _snapshot(self):
        figure = self.figure
        return {"panels": [(p, {k: copy.deepcopy(v) for k, v in vars(p).items()
                                if k != "data"}, p.data) for p in figure.panels],
                "shapes": copy.deepcopy(figure.shapes),
                "style": copy.deepcopy(figure.style),
                "grid": (figure.rows, figure.cols), "title": figure.title}

    def _restore(self, state):
        figure = self.figure
        figure.panels = []
        for panel, fields, data in state["panels"]:
            for name, value in fields.items():
                setattr(panel, name, copy.deepcopy(value))
            panel.data = data
            figure.panels.append(panel)
        figure.shapes = copy.deepcopy(state["shapes"])
        figure.style = copy.deepcopy(state["style"])
        figure.rows, figure.cols = state["grid"]
        figure.title = state["title"]
        self.canvas.selection = None
        self._selection_changed()
        if self._tools is not None:
            self._tools.sync()
        self.refresh()

    def remember(self, source="property", force=False):
        """Keep an undo step before a change. A burst of changes from one
        control (a spin box held down) is one step."""
        last_source, when = self._last_memory
        now = time.monotonic()
        if not force and source == last_source and now - when < 1.0:
            self._last_memory = (source, now)
            return
        self._last_memory = (source, now)
        self._undo.append(self._snapshot())
        del self._undo[:-60]
        self._redo.clear()
        self._update_undo()

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self._last_memory = (None, 0.0)
        self._update_undo()
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self._last_memory = (None, 0.0)
        self._update_undo()
        return True

    def _update_undo(self):
        self.undo_button.setEnabled(bool(self._undo))
        self.redo_button.setEnabled(bool(self._redo))

    # -- panels ------------------------------------------------------------
    def add_panels(self, panels, cols=None):
        if self.figure.free:
            self.remember("add", force=True)
            for panel in panels:
                self.figure.place_new(panel)
                self.figure.panels.append(panel)
            self.figure.auto_edge_labels()
        else:
            self.figure.panels.extend(panels)
            self.figure.fit_grid(cols or self.figure.cols)
        self.figure.letter_panels()
        if self._tools is not None:
            self._tools.sync()
        self.refresh()

    def _choose_dataset(self, title):
        """``(data, name)`` picked from the launcher's list, or None."""
        source = self.dataset_source
        if not source or not callable(source.get("entries")):
            QMessageBox.information(self, title, "No dataset list is available here.")
            return None
        listed = source["entries"]()
        if not listed:
            QMessageBox.information(self, title, "The list is empty.")
            return None
        labels = [label for label, _key in listed]
        choice, ok = QInputDialog.getItem(self, title, "Dataset:", labels, 0, False)
        if not ok:
            return None
        key = listed[labels.index(choice)][1]
        try:
            return source["loader"](key), choice.split("   [")[0]
        except Exception as exc:
            QMessageBox.warning(self, title, f"Could not read it:\n{exc}")
            return None

    def add_panel_from_list(self):
        """Take another dataset from the launcher's list, as a new panel."""
        chosen = self._choose_dataset("Add panel")
        if chosen is None:
            return None
        try:
            panel = panel_from_dataset(*chosen)
        except Exception as exc:
            QMessageBox.warning(self, "Add panel",
                                f"That dataset cannot be a panel:\n{exc}")
            return None
        self.add_panels([panel])
        return panel

    def _target_panel(self, what):
        panel = self.canvas.selected_panel()
        if panel is None:
            QMessageBox.information(self, what, "Click a panel on the page first.")
        return panel

    def fill_panel(self, panel, source: Panel):
        """Put ``source``'s content (its data and how it is drawn) into
        ``panel``, which keeps its place, size, letter and role."""
        self.remember("fill", force=True)
        keep = {name: getattr(panel, name) for name in
                ("frame", "role", "label", "uid", "x_labels", "y_labels", "font_pt")}
        for name, value in vars(source).items():
            setattr(panel, name, value)
        for name, value in keep.items():
            setattr(panel, name, value)
        panel.zoom_of = ""
        # Insets that magnified the old content no longer show it.
        self.figure.panels = [p for p in self.figure.panels if p.zoom_of != panel.uid]
        if self._tools is not None:
            self._tools.sync()
        self.refresh()
        return panel

    def load_from_list(self, panel=None):
        """Fill the selected panel with a dataset from the main list."""
        panel = panel or self._target_panel("Load from list")
        if panel is None:
            return None
        chosen = self._choose_dataset("Load from list")
        if chosen is None:
            return None
        try:
            source = panel_from_dataset(*chosen)
        except Exception as exc:
            QMessageBox.warning(self, "Load from list",
                                f"That dataset cannot be a panel:\n{exc}")
            return None
        return self.fill_panel(panel, source)

    PICTURE_FILTER = "Pictures (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.svg)"

    def load_picture(self, panel=None, path=None):
        """Fill the selected panel with a picture from a file; the panel
        takes the picture's shape."""
        panel = panel or self._target_panel("Load picture")
        if panel is None:
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Load a picture", "",
                                                  self.PICTURE_FILTER)
            if not path:
                return None
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(self, "Load picture", f"Could not read {path}.")
            return None
        rgba = _qimage_array(image)
        source = Panel(data=nf.picture_data(rgba, os.path.basename(path)))
        source.data.sources = [figfile.source_record(path, kind="picture")]
        self.figure.freeze()
        self.fill_panel(panel, source)
        x, y, w, h = panel.frame
        height, width = rgba.shape[:2]
        panel.frame = (x, y, w, w * height / max(width, 1))
        panel.x_labels = panel.y_labels = False
        self.refresh()
        return panel

    def empty_panel(self, panel=None):
        panel = panel or self._target_panel("Empty it")
        if panel is None:
            return None
        return self.fill_panel(panel, Panel(data=nf.empty_data()))

    def reletter(self):
        self.remember("letter", force=True)
        self.figure.freeze()
        self.figure.letter_panels()
        if self._tools is not None:
            self._tools.sync()
        self.refresh()

    def _panel_activated(self, index):
        panel = self.figure.panels[index]
        if panel.data.kind != "empty":
            self.open_tools()
            return
        menu = QMenu(self)
        menu.addAction("Load from the list...", lambda: self.load_from_list(panel))
        menu.addAction("Load a picture...", lambda: self.load_picture(panel))
        menu.exec_(QCursor.pos())

    def _context_menu(self, what, index, position):
        menu = QMenu(self)
        if what == "panel":
            panel = self.figure.panels[index]
            menu.addAction("Load from the list...", lambda: self.load_from_list(panel))
            menu.addAction("Load a picture...", lambda: self.load_picture(panel))
            if panel.data.kind != "empty":
                menu.addAction("Empty it", lambda: self.empty_panel(panel))
            if panel.data.is_plot() and panel.role != "inset":
                menu.addAction("Zoom-in inset of a region...",
                               lambda: self.set_tool("zoom"))
            menu.addSeparator()
            role = "Make it a panel (lettered)" if panel.role == "inset" \
                else "Make it an inset (no letter)"
            menu.addAction(role, lambda: self._toggle_role(panel))
            menu.addAction("Bring to front", lambda: self._restack(panel, +1))
            menu.addAction("Send to back", lambda: self._restack(panel, -1))
            menu.addSeparator()
            menu.addAction("Delete", self.canvas.delete_selection)
        elif what == "shape":
            menu.addAction("Bring to front", lambda: self._restack_shape(index, +1))
            menu.addAction("Send to back", lambda: self._restack_shape(index, -1))
            menu.addAction("Delete", self.canvas.delete_selection)
        else:
            menu.addAction("Add an empty panel here",
                           lambda: self.set_tool("slot"))
            menu.addAction("Arrange as grid...", self.open_tools)
        menu.exec_(position)

    def _toggle_role(self, panel):
        self.remember("role", force=True)
        self.figure.freeze()
        panel.role = "panel" if panel.role == "inset" else "inset"
        if panel.role == "panel":
            panel.zoom_of = ""
        self.figure.letter_panels()
        self._canvas_changed()

    def _restack(self, panel, direction):
        self.remember("order", force=True)
        panels = self.figure.panels
        panels.remove(panel)
        if direction > 0:
            panels.append(panel)
        else:
            panels.insert(0, panel)
        self.canvas.selection = ("panel", panels.index(panel))
        self._canvas_changed()

    def _restack_shape(self, index, direction):
        self.remember("order", force=True)
        shapes = self.figure.shapes
        shape = shapes.pop(index)
        if direction > 0:
            shapes.append(shape)
        else:
            shapes.insert(0, shape)
        self.canvas.selection = ("shape", shapes.index(shape))
        self._canvas_changed()

    # -- output ------------------------------------------------------------
    def _default_name(self, suffix):
        stem = "".join(ch for ch in (self.windowTitle() or "figure")
                       if ch.isalnum() or ch in "._- ") or "figure"
        return stem.strip() + suffix

    def export_figure(self, fmt: str):
        filters = {"pdf": "PDF (*.pdf)", "svg": "SVG (*.svg)",
                   "png": "PNG (*.png)", "tif": "TIFF (*.tif)",
                   "layers": "PNG (*.png)"}
        suffix = {"pdf": ".pdf", "svg": ".svg", "png": ".png",
                  "tif": ".tif", "layers": ".png"}[fmt]
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the figure", self._default_name(suffix), filters[fmt])
        if not path:
            return None
        if not path.lower().endswith(suffix):
            path += suffix
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            written = self.write(path, fmt)
        except Exception as exc:
            QMessageBox.warning(self, "Save the figure",
                                 f"Could not write it:\n{exc}")
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage("Wrote " + ", ".join(
            os.path.basename(p) for p in written))
        return written

    def arrange(self, operation: str, indices=None):
        """Align, space or size the selected panels (or ``indices``)."""
        indices = list(indices if indices is not None else self.canvas.selected_indices())
        if len(indices) < 2:
            self.statusBar().showMessage("Select two or more panels: click one, "
                                         "then Ctrl+click the others")
            return False
        self.remember("arrange", force=True)
        if operation in ("left", "right", "top", "bottom", "hcenter", "vcenter"):
            self.figure.align_panels(indices, operation)
        elif operation in ("space-x", "space-y"):
            self.figure.distribute_panels(indices, operation[-1])
        elif operation in ("width", "height"):
            self.figure.match_size(indices, operation)
        else:
            raise ValueError(f"unknown arrangement {operation!r}")
        self.refresh()
        return True

    # -- the program's own figure file ---------------------------------------
    def save_file(self, path=None, *, with_data: bool = True):
        """Save the figure as an .afig file to open and edit again, and
        (``with_data``) the data each panel was made from in "data for
        <name>" beside it. Returns the path, or None."""
        if path is None:
            start = self.file_path or self._default_name(figfile.EXTENSION)
            path, _ = QFileDialog.getSaveFileName(
                self, "Save the figure", start,
                f"ARPES viewer figure (*{figfile.EXTENSION})")
            if not path:
                return None
        if not path.lower().endswith(figfile.EXTENSION):
            path += figfile.EXTENSION
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            from arpes_viewer.version import VERSION
            path = figfile.save(path, self.figure, flatten=self._flatten_panel,
                                app_version=VERSION)
            copied = (figfile.write_data_folder(path, self.figure,
                                                picture_writer=_write_png)
                      if with_data else {})
        except Exception as exc:
            QMessageBox.warning(self, "Save the figure", f"Could not save it:\n{exc}")
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.file_path = path
        # the next save finds the originals in this one's data folder
        self.figure.loaded_from = path
        self.setWindowTitle(os.path.splitext(os.path.basename(path))[0])
        files = sum(len(v) for v in copied.values())
        self.statusBar().showMessage(
            f"Saved {os.path.basename(path)}"
            + (f"; {files} file(s) in \u201c{os.path.basename(figfile.data_folder_of(path))}\u201d"
               if with_data else ""))
        return path

    def open_file(self, path=None):
        """Open an .afig figure in a new window (this one stays)."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open a figure", os.path.dirname(self.file_path or ""),
                f"ARPES viewer figure (*{figfile.EXTENSION})")
            if not path:
                return None
        try:
            window = open_figure_file(path, dataset_source=self.dataset_source)
        except Exception as exc:
            QMessageBox.warning(self, "Open a figure", f"Could not open it:\n{exc}")
            return None
        keep_figure_window(window)
        return window

    def set_figure(self, figure):
        """Show ``figure`` (a loaded one) in this window: its panels, page,
        drawings and style replace what is here."""
        self.figure.panels = list(figure.panels)
        self.figure.shapes = list(figure.shapes)
        self.figure.style = figure.style
        self.figure.rows, self.figure.cols = figure.rows, figure.cols
        self.figure.title = figure.title
        self.figure.loaded_from = getattr(figure, "loaded_from", "")
        self._undo.clear()
        self._redo.clear()
        self._update_undo()
        self.canvas.selection = None
        self._selection_changed()
        if self._tools is not None:
            self._tools.sync()
        self.refresh()

    def _flatten_panel(self, panel):
        """A 3-D view panel as the picture it shows (an .afig keeps
        pictures and arrays, not live 3-D scenes)."""
        x, y, w, h = panel.frame or (0.0, 0.0, 60.0, 60.0)
        single = copy.copy(panel)
        single.label, single.colorbar, single.frame = "", False, (0.0, 0.0, w, h)
        page = Figure([single], style=copy.deepcopy(self.figure.style))
        page.style.margin_left_mm = page.style.margin_right_mm = 0.0
        page.style.margin_top_mm = page.style.margin_bottom_mm = 0.0
        page.style.width_mm, page.style.height_mm = w, h
        return _qimage_array(FigurePainter(page).to_image())

    def describe(self) -> dict:
        """The figure in numbers: the page, and each panel's frame (mm from
        the top left), title, axis names, colour scale and text sizes --
        what has to be checked before a family of figures is made, without
        looking at a picture of it."""
        figure = self.figure
        width, height, rects = figure.layout()
        style = figure.style
        panels = []
        for rect in rects:
            panel = figure.panels[rect["index"]]
            index = rect["index"]
            (x0, x1), (y0, y1) = figure.panel_ranges(panel)
            panels.append({
                "index": index, "letter": panel.label, "role": panel.role,
                "kind": panel.data.kind, "name": panel.data.name,
                "frame_mm": [round(rect[k], 2) for k in ("x", "y", "w", "h")],
                "span": list(getattr(panel, "span", (1, 1))),
                "title": panel.title, "x_label": panel.label_x(),
                "y_label": panel.label_y(),
                "x_range": [round(float(x0), 4), round(float(x1), 4)],
                "y_range": [round(float(y0), 4), round(float(y1), 4)],
                "x_names_shown": bool(figure.shows_x_labels(index)),
                "y_names_shown": bool(figure.shows_y_labels(index)),
                "colormap": panel.colormap, "flip": bool(panel.flip),
                "levels": [float(v) for v in figure.panel_levels(panel)],
                "gamma": float(panel.gamma), "smooth": bool(panel.smooth),
                "colorbar": bool(panel.colorbar),
                "colorbar_position": panel.colorbar_position,
                "colorbar_ends": panel.colorbar_ends,
                "font_pt": float(panel.font_pt or style.font_pt),
                "overlays": len(panel.overlays), "lines": len(panel.lines),
                "arrows": len(panel.arrows), "texts": len(panel.texts)})
        return {"title": self.windowTitle(),
                "page_mm": [round(width, 2), round(height, 2)],
                "font_pt": style.font_pt,
                "tick_pt": style.tick_pt or style.font_pt,
                "label_pt": style.label_pt or style.font_pt,
                "dpi": style.dpi, "laid_out_by_hand": figure.free,
                "edge_labels_only": style.edge_labels_only,
                "inner_tick_numbers": getattr(style, "inner_tick_numbers", False),
                "shared_levels": bool(style.shared_levels),
                "panels": panels}

    def render(self, path: str, dpi: int = None) -> dict:
        """Write the figure as a PNG at ``dpi`` (the figure's own if None)
        and return :meth:`describe` with the file: the figure as it will be
        printed, not a screenshot of the window."""
        kept = self.figure.style.dpi
        if dpi:
            self.figure.style.dpi = int(dpi)
        try:
            if not path.lower().endswith(".png"):
                path += ".png"
            written = self.write(path, "png")
        finally:
            self.figure.style.dpi = kept
        out = self.describe()
        out["png"] = written[0] if written else path
        out["dpi"] = int(dpi or kept)
        return out

    def write(self, path: str, fmt: str):
        """Write the figure. Returns every file written."""
        if fmt == "layers":
            return self._write_layers(path)
        return write_figure(self.file_painter(), path, fmt)

    def file_painter(self) -> FigurePainter:
        """A painter for files and the clipboard: the canvas's own draws
        the empty slots, which never belong in the figure."""
        return FigurePainter(self.figure)

    def _write_layers(self, path: str):
        """The two-file route: the data as a raster and the axes as vector
        PostScript, for a figure that will be rearranged in Illustrator.

        One panel only -- a page of panels is what the PDF is for.
        """
        panel = self.figure.panels[self.canvas.selected]
        if not panel.data.is_plot():
            raise ValueError("only a panel of data has a separate data layer "
                             "and axes; save this one as PDF, SVG or PNG")
        (x0, x1), (y0, y1) = self.figure.panel_ranges(panel)
        _w, _h, rects = self.figure.layout()
        rect = next(r for r in rects if r["index"] == self.canvas.selected)
        dpi_scale = self.figure.style.dpi / nf.MM_PER_INCH
        rgba = self.painter._raster(
            panel, QRectF(0, 0, rect["w"], rect["h"]), (x0, x1), (y0, y1),
            self.figure.panel_levels(panel), 1.0)
        export.write_image(path, rgba, pil_format="PNG", keep_alpha=True,
                               dpi=self.figure.style.dpi)
        eps = os.path.splitext(path)[0] + "_axes.eps"
        export.axes_eps(
            eps, x_range=(x0, x1), y_range=(y0, y1),
            x_label=nf.plain_text(panel.label_x()),
            y_label=nf.plain_text(panel.label_y()),
            width_mm=rect["w"], height_mm=rect["h"],
            font_size=self.figure.style.label_pt or self.figure.style.font_pt,
            line_width=self.figure.style.axis_width_pt,
            minor_ticks=self.figure.style.minor_ticks,
            ticks_inward=self.figure.style.tick_direction == "in",
            invert_x=panel.invert_x, invert_y=panel.invert_y)
        return [path, eps]

    def copy_to_clipboard(self):
        QApplication.clipboard().setImage(self.file_painter().to_image())
        self.statusBar().showMessage("Figure copied to the clipboard")

    def closeEvent(self, event):
        if self._tools is not None:
            self._tools.close()
        self.closed.emit(self)
        super().closeEvent(event)


def write_figure(painter: FigurePainter, path: str, fmt: str):
    """Write the figure ``painter`` draws as PDF, SVG, PNG or TIFF -- the
    composer's own export, for a window that saves a figure without
    opening one (a 3-D view's "Save the view..."). Returns the files."""
    if fmt == "pdf":
        return [painter.to_pdf(path)]
    if fmt == "svg":
        return [painter.to_svg(path)]
    if fmt in ("png", "tif"):
        image = painter.to_image()
        export.write_image(path, _qimage_array(image),
                           pil_format="PNG" if fmt == "png" else "TIFF",
                           keep_alpha=True, dpi=painter.figure.style.dpi)
        return [path]
    raise ValueError(f"unknown format {fmt!r}")


def _write_png(rgba, path):
    export.write_image(path, np.asarray(rgba), pil_format="PNG", keep_alpha=True)


def open_figure_file(path: str, dataset_source=None, show: bool = True):
    """A composer window with the figure saved in ``path`` (.afig), ready
    to edit."""
    figure = figfile.load(path)
    window = FigureWindow([Panel(data=nf.empty_data())],
                          os.path.splitext(os.path.basename(path))[0],
                          dataset_source=dataset_source)
    window.set_figure(figure)
    window.file_path = os.path.abspath(path)
    if show:
        window.show()
    return window


def keep_figure_window(window):
    from arpes_viewer.ui.viewers.windows import keep_alive

    keep_alive(window)
    window.show()
    window.raise_()
    return window


def open_figure_windows():
    """The figure composers open now, newest last -- for a window that
    offers to add its picture to one of them."""
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, FigureWindow) and w.isVisible()]


def _qimage_array(image: QImage) -> np.ndarray:
    image = image.convertToFormat(QImage.Format_RGBA8888)
    size = (image.sizeInBytes() if hasattr(image, "sizeInBytes")
            else image.byteCount())
    buffer = image.constBits()
    buffer.setsize(int(size))
    array = np.frombuffer(buffer, dtype=np.uint8).reshape(
        image.height(), image.bytesPerLine() // 4, 4)
    return np.array(array[:, :image.width(), :], copy=True)
