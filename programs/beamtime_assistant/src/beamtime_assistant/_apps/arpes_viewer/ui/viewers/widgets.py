"""
ui/viewers/widgets.py
=====================
Qt widgets for browsing SOLEIL nano-ARPES ``*.nxs`` files, playing the same
role ``h5Loader_Widgets.py`` played for the old ``*.h5`` format.

What each data ``kind`` (see loader.scan.NxsScan.kind) gets:

- ``spem_4d`` / ``spem_1d`` (real-space scan): :class:`SpatialImageView`
  (spatial overview, drag the red target to move the readout pixel) next to
  a :class:`FrameImageView` showing the **E-vs-k spectrum** there. Both
  panels support a drag-out rectangle selection (:class:`DragBox`): drag on
  either one to draw a box, right-click -> "Update the ... with this box",
  and the other panel shows the sum over that box.
- ``cut``: a single :class:`FrameImageView` of the one E-vs-k spectrum.
- ``map``: :class:`KCubeExplorer`, three linked orthogonal slices through
  the (deflector angle, slit angle, E) cube, each with its own integration
  controls directly above it.

Shared interaction, on every image panel:
- right-click -> "Readout cursor" puts a crosshair you can drag, which
  reports the data coordinates and the value under it;
- right-click -> "Selection box" adds/removes the rectangle ROI;
- the stock pyqtgraph entries ("Mouse Mode", "X axis", "Y axis" and the
  PlotItem's "Plot Options") are removed from the right-click menu, which
  therefore holds only this app's own actions; what was worth keeping from
  them -- axis range, invert, grid, image alpha -- lives in the visible
  :class:`ViewOptionsBar` under each window's colormap (see
  :func:`strip_stock_menu`).

Colormaps (including the lab's Colormap.mat tables and MATLAB's
gray/jet/hsv/hot/copper) come from the generated ``tools.output.colormaps`` module;
:func:`apply_colormap` also handles the flip/reverse option.

All widgets are self-contained PyQt5/pyqtgraph -- no dependency on the lab's
``pyNanoScanSystem``/``tools_packages`` packages.
"""
from __future__ import annotations

import os
import threading
import weakref
import warnings

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import Qt, QObject, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                              QLabel, QSlider, QDoubleSpinBox, QCheckBox,
                              QPushButton, QComboBox, QFrame, QSizePolicy,
                              QScrollArea, QSpinBox, QDialog, QTabWidget,
                              QFormLayout, QLineEdit, QFileDialog, QMessageBox,
                              QMenu, QAction, QGraphicsRectItem)

from arpes_viewer.tools.output import colormaps
from arpes_viewer.tools.output import export
from arpes_viewer.loader.cubecache import widen
from arpes_viewer.loader.scan import to_kspace_cube, NxsScan, CUBE_KINDS
from arpes_viewer.loader.native import save_dataset
from arpes_viewer.loader.beamlines.antares import load_soleil_nxs
from arpes_viewer.ui.viewers.plot_tools import draw_guides, guides_of, plot_tools_button

pg.setConfigOption("background", (245, 241, 249))
pg.setConfigOption("foreground", (102, 126, 161))
pg.setConfigOption("antialias", True)
# Every image in the program is handed to pyqtgraph as (row, column) =
# (y, x). This is global state, so it is set once here, at import, rather
# than from a widget's constructor: set there, an image built before the
# first viewer happened to exist would be drawn with its axes exchanged,
# and which of the two it got would depend on the order the user opened
# windows in.
pg.setConfigOptions(imageAxisOrder="row-major")


_axis_item_init = pg.AxisItem.__init__


def _axis_item_init_plain(self, *args, **kwargs):
    """``pg.AxisItem.__init__`` with automatic SI-prefix scaling off.

    Every axis title here already carries its unit ("X (mm)", "Energy
    (eV)"), so the tick labels must be in that unit. Recent pyqtgraph
    rescales an axis with no ``units`` set whenever its values are small or
    large, and appends a bare factor to the title instead: a coarse spatial
    scan from -0.9 to 0.1 mm came out as ticks -900..100 under
    "X (mm) (x0.001)". Switched off for every axis at once, at import, so a
    plot added later cannot forget it.
    """
    _axis_item_init(self, *args, **kwargs)
    self.enableAutoSIPrefix(False)


pg.AxisItem.__init__ = _axis_item_init_plain


def _register_view_without_name(self, name=None):
    """Stand-in for ``pg.ViewBox.register``: every view is still listed, but
    none is registered under a name.

    pyqtgraph names a view so that other views can link axes to it from the
    context menu, a feature this program never offers. The name costs a
    ``destroyed`` callback that, when the view goes, walks *every* other
    view to update its link menu. Every image viewer here is an
    ``ImageView`` and gets the same name, so two viewers closed and then
    reclaimed together -- a map and its slit cut, or any two windows freed
    in one garbage collection -- run that walk over views already half torn
    down, and the interpreter crashes (a segmentation fault, no traceback).
    """
    pg.ViewBox.AllViews[self] = None
    self.name = None


pg.ViewBox.register = _register_view_without_name

RED_PEN = pg.mkPen("#bd4921", width=3)
EDC_COLOR = "#bd4921"   # the EDC curve and the vertical line that feeds it
MDC_COLOR = "#0d7377"   # the MDC curve and the horizontal line that feeds it

#: One colour per axis of a map, used by every readout cursor: a line at
#: constant deflector angle is red wherever it is drawn, one at constant slit
#: angle green, one at constant energy blue -- so the same coordinate is the
#: same colour in the contour and in both of its cuts, and the EDC or MDC a
#: line feeds is drawn in that line's colour. A lone cut (slit angle against
#: energy) uses the slit and energy colours.
AXIS_COLORS = {"defl": "#d62728", "slit": "#2ca02c", "energy": "#1f77b4"}
#: Opacity (0-255) of the shaded EDC/MDC integration windows around a cursor.
BAND_ALPHA = 60


def _rgba(color: str, alpha: int):
    qcolor = QColor(color)
    return (qcolor.red(), qcolor.green(), qcolor.blue(), int(alpha))
# Selection rectangle: deliberately heavy so the box and its corner grips
# stand out against dense ARPES data, and easy to grab.
ROI_PEN = pg.mkPen("#1f6f8b", width=4)
ROI_HOVER_PEN = pg.mkPen("#2ca6cd", width=5)
ROI_HANDLE_PEN = pg.mkPen("#1f6f8b", width=3)
ROI_HANDLE_HOVER_PEN = pg.mkPen("#f5a623", width=4)
ROI_HANDLE_SIZE = 14   # pyqtgraph's default is 5 px, too small to hit reliably
CURSOR_LABEL_OPTS = {
    "position": 0.1,
    "color": (255, 200, 200),
    "fill": (63, 24, 11, 150),
}

COLORMAP_NAMES = colormaps.COLORMAP_NAMES
DEFAULT_COLORMAP = "gray"


def apply_colormap(view, name: str, flip: bool = False,
                   gamma: float = None) -> bool:
    """Apply a named colormap (see ``colormaps.COLORMAP_NAMES``) to any
    pg.ImageView-based widget, optionally reversed and gamma-shaped via the
    256-entry LUT. Returns False silently if the name is unknown or this
    pyqtgraph version rejects it, so callers can fire-and-forget across
    several views."""
    g = float(getattr(view, "_gamma", 1.0) if gamma is None else gamma)
    if g <= 0.0:
        g = 1.0
    # Already showing it: nothing to do. Every re-slice of every viewer ends
    # by re-applying its colormap, and setColorMap rebuilds the hidden
    # gradient editor tick by tick (256 of them) -- about 20 ms, which was
    # the larger half of an energy-slider tick on an in-memory map.
    if getattr(view, "_applied_colormap", None) == (name, bool(flip), g):
        return True
    try:
        lut = colormaps.get_lut(name, flip=flip)
        if g != 1.0:
            t = np.linspace(0.0, 1.0, len(lut))
            idx = np.clip(np.round((t ** g) * (len(lut) - 1)).astype(int),
                          0, len(lut) - 1)
            lut = lut[idx]
        positions = np.linspace(0.0, 1.0, len(lut))
        colors = np.column_stack([lut, np.full(len(lut), 255, dtype=np.uint8)])
        view.setColorMap(pg.ColorMap(positions, colors))
        view._applied_colormap = (name, bool(flip), g)
        # Remembered so an export can re-create exactly this colouring at a
        # different pixel size; pyqtgraph keeps the ColorMap but not the name
        # it came from, and the export needs the table, not the widget.
        view._colormap_name, view._colormap_flip = name, bool(flip)
        return True
    except Exception:
        return False


def plain_image_view(x_label: str = "", y_label: str = "") -> pg.ImageView:
    """A bare ``pg.ImageView`` set up the way every picture here is drawn.

    The panels that are not built on :class:`_InteractiveImageBase` -- the
    processing previews, the comparison's third panel, the fit panel's cut
    -- each used to construct their own ``pg.ImageView()`` and each got a
    different subset of this right. Two of pyqtgraph's defaults are wrong
    for a physics plot and neither announces itself:

    * ``ImageView`` inverts the y axis, because its default subject is a
      photograph, whose first row is the top one. On a cut of energy
      against momentum that puts the Fermi level at the bottom and the
      picture upside down.
    * ``ImageView`` also locks the aspect ratio, which squashes any plot
      whose two axes carry unrelated units (eV against A^-1).

    Building one here, once, is what keeps those decisions from being made
    three times. Use :func:`show_frame` to put data into it.
    """
    view = pg.ImageView(view=pg.PlotItem())
    view.ui.roiBtn.hide()
    view.ui.menuBtn.hide()
    view.ui.histogram.hide()
    strip_stock_menu(view.view)
    view.view.invertY(False)
    view.view.setAspectLocked(False)
    view.view.setDefaultPadding(0.0)
    if x_label:
        view.view.setLabel("bottom", x_label)
    if y_label:
        view.view.setLabel("left", y_label)
    return view


def show_frame(view, values, x_axis, y_axis, *, levels=None,
               auto_range: bool = False, auto_levels: bool = False):
    """Draw an ``(x, y)``-indexed array on an ImageView, in data coordinates.

    Every array in this program is indexed ``[ix, iy]`` -- momentum down the
    rows, energy across the columns -- because that is the order the axes
    come out of the file in. pyqtgraph is configured to read an image as
    ``(row, column) = (y, x)``, so the array is transposed **here**, on the
    way to the screen, and nowhere else: transposing the stored array
    instead would silently move every cursor, marker and fitted centre onto
    the wrong axis while the picture looked right.

    ``pos`` and ``scale`` place the image so each pixel is *centred* on its
    axis value rather than starting at it, which is what makes a readout at
    a pixel's centre report that pixel's coordinate.
    """
    values = np.asarray(values, dtype=float)
    x = np.asarray(x_axis, dtype=float).ravel()
    y = np.asarray(y_axis, dtype=float).ravel()
    dx = (x[-1] - x[0]) / max(x.size - 1, 1) if x.size else 1.0
    dy = (y[-1] - y[0]) / max(y.size - 1, 1) if y.size else 1.0
    view.setImage(values.T, autoRange=False, autoLevels=auto_levels,
                  levels=levels,
                  pos=(float(x[0] - dx / 2), float(y[0] - dy / 2)),
                  scale=(float(dx) or 1.0, float(dy) or 1.0))
    if auto_range:
        fit_frame_view(view, x, y)
    return float(dx) or 1.0, float(dy) or 1.0


def fit_frame_view(view, x_axis, y_axis) -> None:
    """Put the whole frame in the box, by explicit range.

    Not ``autoRange``: these views carry infinite cursor lines, which an
    automatic range has to treat as items without bounds, and a view that
    has not been laid out yet has no size to compute a padding against.
    Between them the picture arrives flattened.
    """
    x = np.asarray(x_axis, dtype=float).ravel()
    y = np.asarray(y_axis, dtype=float).ravel()
    if x.size == 0 or y.size == 0:
        return
    dx = abs((x[-1] - x[0]) / max(x.size - 1, 1))
    dy = abs((y[-1] - y[0]) / max(y.size - 1, 1))
    view.view.setXRange(float(x.min() - dx / 2), float(x.max() + dx / 2),
                        padding=0)
    view.view.setYRange(float(y.min() - dy / 2), float(y.max() + dy / 2),
                        padding=0)


#: stock right-click submenus removed from every plot here. "Mouse Mode"
#: only toggles pan-vs-rubber-band dragging and fights the rectangle
#: selection; "X axis"/"Y axis" are replaced by the visible
#: :class:`ViewOptionsBar`, which offers the same range/invert controls
#: without the options this app has no use for (visible-data-only, auto-pan,
#: axis linking, and a mouse-enabled switch that is now always on).
STOCK_SUBMENUS = ("mouse mode", "x axis", "y axis")


def strip_stock_menu(plot_item) -> None:
    """Cut pyqtgraph's stock entries out of a plot's right-click menu,
    leaving room for this app's own actions.

    Removed: the "X axis"/"Y axis" submenus and "Mouse Mode" from the
    ViewBox menu, and the PlotItem's whole "Plot Options" menu. Everything
    worth keeping from those (range, invert, grid, alpha) now lives in the
    :class:`ViewOptionsBar` under the window's colormap, where it is visible
    instead of buried three levels into a context menu.

    Takes the PlotItem when there is one (so "Plot Options" can go too) or a
    bare ViewBox. Handles both menu layouts: pyqtgraph <= 0.13 exposed the
    mouse-mode submenu as ``ViewBoxMenu.leftMenu``, while 0.14 dropped that
    attribute and only leaves the submenu action in place, so it has to be
    matched by title.
    """
    view_box = getattr(plot_item, "vb", plot_item)
    try:
        # "Plot Options" (transforms, downsample, average, alpha, grid,
        # points) belongs to the PlotItem, not the ViewBox. Disabling only
        # the PlotItem's menu leaves the ViewBox's -- and therefore this
        # app's own actions on it -- untouched.
        if hasattr(plot_item, "setMenuEnabled") and hasattr(plot_item, "vb"):
            plot_item.setMenuEnabled(False, None)
    except Exception:
        pass
    try:
        # The wheel zooms on both axes; the switch that could turn it off is
        # gone rather than left in a state nothing exposes.
        view_box.setMouseEnabled(x=True, y=True)
    except Exception:
        pass
    if type(view_box) is pg.ViewBox:
        # No dragging of the data (owner, 2026-12-08): a drag -- left (pan),
        # right (stretch) or on an axis -- slid the picture off to odd axis
        # ranges that only "View all" brought back. A drag on the picture
        # does nothing now, except where a view asks for it (the box drawn
        # by dragging, enable_drag_select); items on the picture (cursors,
        # boxes, lines) take their drags first and still move.
        view_box.mouseDragEvent = _no_data_drag
        bound_wheel_zoom(view_box)
    try:
        # pyqtgraph's scene appends its own "Export..." (its exporter dialog)
        # to every context menu. This program has its own Export submenu,
        # which writes the three things a figure is actually built from, so
        # the stock one is only a second door to a worse answer.
        scene = plot_item.scene()
        if scene is not None:
            scene.contextMenu = []
    except Exception:
        pass
    try:
        menu = view_box.menu
        left_menu = getattr(menu, "leftMenu", None)
        if left_menu is not None:
            menu.removeAction(left_menu.menuAction())
        for action in list(menu.actions()):
            title = action.text().replace("&", "").strip().lower()
            if action.menu() is not None and title in STOCK_SUBMENUS:
                menu.removeAction(action)
            # "View All" (owner, 2026-12-08): the view's Reset (top row) does
            # the same, and with no drag moving the data it is rarely needed.
            elif title == "view all":
                menu.removeAction(action)
    except Exception:
        pass



def _menu_action(menu, text: str) -> "QAction":
    """``menu.addAction(text)``, but with the action made from Python.

    ``QMenu.addAction(text)`` has Qt create the action, and PyQt is not told
    when an object Qt created is deleted; a reference kept to one (every
    image view keeps its right-click entries) can outlive it. An action made
    here is PyQt's own and its deletion is tracked. Defensive only: the
    random crashes on opening and closing windows had another cause (see
    ui/common/gcguard.py).
    """
    action = QAction(text, menu)
    menu.addAction(action)
    return action



def add_button(box, text: str, role):
    """``box.addButton(text, role)`` with the button made from Python, for
    the same reason as :func:`_menu_action`."""
    button = QPushButton(text)
    box.addButton(button, role)
    return button


class ButtonRow(QWidget):
    """A dialog's row of buttons, in the order they were added.

    Takes the place of a ``QDialogButtonBox``, which sorts its buttons by
    role in the platform's own order -- on Windows that put **Close** to the
    left of **Apply**, and on GNOME Close before every action. Here the
    buttons stand right-aligned in the order they are added, so the window
    reads its actions left to right and Close, added last, ends the row on
    every system. A ``ResetRole`` widget (a "Live preview" tick) goes to the
    far left instead. ``accepted``/``rejected`` fire like the box's do.
    """

    accepted = pyqtSignal()
    rejected = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addStretch(1)
        self._leading = 0

    def addButton(self, button, role):
        from PyQt5.QtWidgets import QDialogButtonBox
        if role == QDialogButtonBox.ResetRole:
            self._layout.insertWidget(self._leading, button)
            self._leading += 1
            return button
        self._layout.addWidget(button)
        if role in (QDialogButtonBox.AcceptRole, QDialogButtonBox.YesRole):
            button.clicked.connect(self.accepted)
        elif role in (QDialogButtonBox.RejectRole, QDialogButtonBox.NoRole):
            button.clicked.connect(self.rejected)
        return button


class AspectBox(QWidget):
    """Holds a plot and gives it the *shape* the data needs.

    This is the answer to a problem that has no good solution inside a
    ViewBox. An equal-aspect image in a panel that is not the image's shape
    can be handled two ways: stretch the picture, or widen the view range
    past the data. pyqtgraph does the second, which is why a square map in a
    wide window ends up with an axis running to +-40 degrees when the data
    stops at 12 -- the axes no longer sit against the data, and every export
    taken from that view carries the empty margins with it.

    The third way, and the right one for a measurement, is to leave the view
    range exactly on the data and make the *plot box* the shape the data is.
    So this widget sizes its child -- allowing for whatever the axes and
    their labels consume inside it -- until the plotting area has the pixel
    aspect the data asks for, and centres it. The empty space then lands
    outside the frame, where it belongs, and the axes hug the data at every
    window size. With the range no longer being padded, pyqtgraph's own
    aspect lock is switched off: the geometry already guarantees the scale.

    ``child`` is the widget that gets resized and ``view`` the image whose
    plotting area must end up the right shape. They are usually the same
    widget, but not on a panel that also carries EDC and MDC curves: there
    the image's edges are pinned to the curves beside it, so what gets
    resized is the whole block of three and the image's share of it comes
    out right because the layout divides the block in fixed proportions.
    Either way the arithmetic is the same -- everything between the block's
    edge and the image's plotting area is "margin".

    ``set_target(None)`` goes back to filling the whole box, which is what
    an unlocked ratio means.
    """

    #: corrections allowed per resize (see :meth:`_verify`)
    BUDGET = 4
    #: the plotting area never goes below this, in pixels
    MIN_PLOT = 48.0

    def __init__(self, child, view, parent=None):
        super().__init__(parent)
        child.setParent(self)
        self.child = child
        self.view = view
        self._target = None          # wanted inner height / inner width
        self._retries = 0
        self._busy = False
        self._clamped = False
        self._effective = None       # the wanted shape, capped to what fits
        self._margins = (60.0, 44.0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(80, 80)

    def plot_margins(self):
        """Pixels spent on everything that is not the image's plotting area
        -- its axes and labels, and on a curves panel the EDC and MDC too.
        What is left is what the data is drawn in.

        Remembered between calls, and a reading is only believed when it is
        plausible. pyqtgraph re-lays its axes out on the next turn of the
        event loop rather than inside ``setGeometry``, so asking twice within
        one pass gives the old ViewBox size against the new widget size -- a
        difference that can come out negative. The last sane pair is a far
        better answer than a fresh nonsensical one.
        """
        try:
            box = self.view.view_box
            margin_x = float(self.child.width() - box.width())
            margin_y = float(self.child.height() - box.height())
            if (0 < margin_x < 0.95 * self.child.width()
                    and 0 < margin_y < 0.95 * self.child.height()):
                self._margins = (margin_x, margin_y)
        except Exception:
            pass
        return self._margins

    def set_target(self, ratio):
        ratio = None if not ratio or not np.isfinite(ratio) or ratio <= 0 else float(ratio)
        if ratio is not None and self._target is not None \
                and abs(ratio - self._target) < 1e-4:
            return
        self._target = ratio
        self._retries = self.BUDGET
        self.relayout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._retries = self.BUDGET
        self.relayout()

    def recheck(self):
        """The child's plotting area changed size without us asking -- which
        happens whenever pyqtgraph decides its tick labels need a wider or
        narrower axis. If that has knocked the shape out, spend one of the
        corrections this resize is allowed."""
        self._verify()

    def relayout(self):
        """Re-solve the child's geometry, once.

        Deliberately one pass and no loop. The margins are read from the
        child's *current* layout, and pyqtgraph only re-lays its axes out on
        the next turn of the event loop -- so a second pass inside the same
        call would solve against a widget that has already been resized and a
        ViewBox that has not, and land further from the answer than it
        started. The iterating is done by :meth:`_verify` instead, one pass
        per event-loop turn, where every reading is real.
        """
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0 or self._busy:
            return
        self._busy = True
        try:
            if self._target is None:
                self.child.setGeometry(0, 0, width, height)
                return
            margin_x, margin_y = self.plot_margins()
            inner_w = max(width - margin_x, self.MIN_PLOT)
            inner_h = max(height - margin_y, self.MIN_PLOT)

            # A ratio can ask for a shape this box cannot hold: 1:1 between
            # 28 degrees and 0.8 eV wants a strip 35 times wider than tall,
            # which on a panel carrying EDC and MDC curves leaves the image
            # nothing at all. The wanted shape is therefore capped to what
            # still leaves a usable plot, and the cap -- not the original --
            # is what the geometry then solves for, so it converges instead
            # of chasing an impossible target. The axes still sit exactly on
            # the data, which is the guarantee that matters; what is given
            # up is the last of the scale, on a setting that was already
            # asking for something unreadable.
            thinnest, tallest = self.MIN_PLOT / inner_w, inner_h / self.MIN_PLOT
            target = min(max(self._target, thinnest), tallest)
            self._clamped = abs(target - self._target) > 1e-9 * max(target, 1.0)
            self._effective = target

            if inner_w * target <= inner_h:
                inner_h = inner_w * target
            else:
                inner_w = inner_h / target
            child_w = int(round(inner_w + margin_x))
            child_h = int(round(inner_h + margin_y))
            self.child.setGeometry((width - child_w) // 2, (height - child_h) // 2,
                                   child_w, child_h)
        finally:
            self._busy = False
        self._verify()

    def _verify(self):
        """Check the plotting area really came out the shape asked for, and
        if not, try again after the event loop has let pyqtgraph finish
        laying its axes out.

        A correction budget, rather than a loop, is what makes this safe: a
        pass is spent only when the shape is actually wrong, and the budget
        is refilled only by a real resize. A good result leaves the budget
        alone, because the axis widths can still change afterwards -- which
        is exactly the case this exists for, a panel that comes out right and
        is then knocked out of shape when the tick labels get shorter.
        """
        if self._target is None or self._busy:
            return
        box = getattr(self.view, "view_box", None)
        if box is None or box.width() < 1 or box.height() < 1:
            return
        # Against the capped shape, not the asked-for one: an impossible
        # ratio would otherwise spend every correction and never arrive.
        wanted = self._effective or self._target
        achieved = float(box.height()) / float(box.width())
        if abs(achieved - wanted) <= 0.01 * wanted or self._retries <= 0:
            return
        self._retries -= 1
        QTimer.singleShot(0, self.relayout)


def _no_data_drag(event, axis=None):
    """A view box's drag that moves nothing (see :func:`strip_stock_menu`)."""
    event.accept()


def disable_data_drag(plot) -> None:
    """No drag moves the data of ``plot`` (a PlotWidget, PlotItem or
    ViewBox) -- what :func:`strip_stock_menu` does, for a plot that keeps
    pyqtgraph's menu."""
    if hasattr(plot, "getPlotItem"):
        plot = plot.getPlotItem()
    view_box = getattr(plot, "vb", plot)
    if type(view_box) is pg.ViewBox:
        view_box.mouseDragEvent = _no_data_drag
        bound_wheel_zoom(view_box)


def home_rect(view_box):
    """The whole of what ``view_box`` shows -- its items' bounds (cursors
    and other items added with ignoreBounds left out) with the padding
    auto-range gives them: where zooming out stops. None while empty."""
    bounds = view_box.childrenBounds()
    if bounds is None or any(b is None for b in bounds):
        return None
    (x0, x1), (y0, y1) = bounds
    if not all(np.isfinite(v) for v in (x0, x1, y0, y1)):
        return None
    out = []
    for axis, (lo, hi) in enumerate(((x0, x1), (y0, y1))):
        width = hi - lo
        if width <= 0:
            width = abs(lo) * 0.1 or 1.0
            lo, hi = lo - 0.5 * width, hi + 0.5 * width
        pad = view_box.suggestPadding(axis) * width
        out.append((lo - pad, hi + pad))
    return out


def _clamp_to_home(view_box, before):
    """After a wheel step out: no further out than the whole picture (then
    exactly the whole picture, where it opened), and no blank beyond its
    edges. ``before`` is the range before the step."""
    home = home_rect(view_box)
    if home is None:
        return
    now = view_box.viewRange()
    widths = [r[1] - r[0] for r in now]
    if all(w <= b[1] - b[0] + 1e-12 for w, b in zip(widths, before)):
        return                                    # zoomed in: nothing to do
    full = [h[1] - h[0] for h in home]
    locked = view_box.state.get("aspectLocked")
    covers = [w >= f * (1 - 1e-9) for w, f in zip(widths, full)]
    if all(covers):
        view_box.setRange(xRange=home[0], yRange=home[1], padding=0)
        return
    ranges = []
    for (lo, hi), (h0, h1), width, cover in zip(now, home, widths, covers):
        if cover and not locked:
            ranges.append((h0, h1))
        elif cover:                       # aspect-locked: centred on it
            middle = 0.5 * (h0 + h1)
            ranges.append((middle - width / 2, middle + width / 2))
        elif lo < h0:
            ranges.append((h0, h0 + width))
        elif hi > h1:
            ranges.append((h1 - width, h1))
        else:
            ranges.append((lo, hi))
    view_box.setRange(xRange=ranges[0], yRange=ranges[1], padding=0)


def bound_wheel_zoom(view_box) -> None:
    """The wheel of ``view_box`` zooms out no further than the whole picture
    (owner, 2026-12-08): zoomed out all the way it is the picture as it
    opened, not a speck in an empty plot that is hard to zoom back to."""
    import weakref
    ref = weakref.ref(view_box)

    def wheel(event, axis=None):
        box = ref()
        if box is None:
            return
        before = box.viewRange()
        pg.ViewBox.wheelEvent(box, event, axis)
        _clamp_to_home(box, before)

    view_box.wheelEvent = wheel


def strip_mouse_mode(view_box) -> None:
    """Backwards-compatible alias for :func:`strip_stock_menu`."""
    strip_stock_menu(view_box)


def _convolve1d(array: np.ndarray, kernel: np.ndarray, axis: int) -> np.ndarray:
    """Separable 1D convolution with edge padding, using only numpy (scipy
    is not a dependency of this app)."""
    pad = len(kernel) // 2
    widths = [(pad, pad) if i == axis else (0, 0) for i in range(array.ndim)]
    padded = np.pad(array, widths, mode="edge")
    out = np.zeros_like(array, dtype=float)
    for offset, weight in enumerate(kernel):
        sl = [slice(None)] * array.ndim
        sl[axis] = slice(offset, offset + array.shape[axis])
        out += weight * padded[tuple(sl)]
    return out


#: A displayed image is resampled up to about this many samples along each
#: axis before it is drawn, which is what turns a coarse scan from a wall of
#: rectangles into a continuous picture.
INTERP_TARGET = 500
#: ... but never by more than this, so a tiny array cannot blow up into a
#: huge texture.
MAX_INTERP_FACTOR = 16


def interp_factor(n: int, target: int = INTERP_TARGET) -> int:
    """How many display samples to put between each pair of data points.

    Data that is already dense gets 1 (no resampling): there is nothing to
    gain from interpolating a 500-point axis onto 500 points.
    """
    if n < 2:
        return 1
    return int(np.clip(int(np.ceil(target / n)), 1, MAX_INTERP_FACTOR))


def _upsample_axis(array: np.ndarray, factor: int, axis: int) -> np.ndarray:
    """Linear interpolation along one axis onto ``factor`` times as many
    samples, covering exactly the same extent.

    Sample j of the output sits at index ``-0.5 + (j + 0.5)/factor`` of the
    input, i.e. the output pixels tile the input's outer bounds (each input
    pixel is centred on its axis value and spans half a step either side).
    That keeps the image in exactly the same place on the axes, so only the
    ``scale`` passed to setImage changes.
    """
    if factor <= 1:
        return array
    n = array.shape[axis]
    pos = np.clip(-0.5 + (np.arange(n * factor) + 0.5) / factor, 0, n - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    w = (pos - i0).reshape([-1 if d == axis else 1 for d in range(array.ndim)])
    return np.take(array, i0, axis=axis) * (1 - w) + np.take(array, i1, axis=axis) * w


def upsample2d(array: np.ndarray, factors) -> np.ndarray:
    """Bilinear resampling of a 2D array, NaN-aware.

    This is what makes a coarse scan look continuous where a plain image of
    it looks like a mosaic: a deflector map is
    typically only a few tens of points across, so each data point covers a
    big block of screen. Blurring alone cannot fix that -- a Gaussian on the
    coarse grid just makes softer *blocks* -- so the array is resampled onto
    a finer grid first.

    Missing points are carried by the same weights as the values, so a NaN
    pulls in its neighbours instead of spreading a hole the size of the
    interpolation kernel.
    """
    fy, fx = (int(max(1, f)) for f in factors)
    if fy <= 1 and fx <= 1:
        return array
    data = np.asarray(array, dtype=float)
    finite = np.isfinite(data)
    if finite.all():
        out = _upsample_axis(_upsample_axis(data, fy, 0), fx, 1)
        return out
    filled = np.where(finite, data, 0.0)
    num = _upsample_axis(_upsample_axis(filled, fy, 0), fx, 1)
    den = _upsample_axis(_upsample_axis(finite.astype(float), fy, 0), fx, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    return np.where(den > 1e-9, out, np.nan)


def smooth2d(array: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    """Gaussian-smooth a 2D array for *display*, to take the staircase edges
    off sparsely-sampled scans.

    NaN-aware: missing points are excluded from both the weighted sum and
    its normalisation, so a gap pulls in its neighbours' values instead of
    poisoning the whole neighbourhood (plain convolution would spread the
    NaN). Pixels with no finite neighbour at all stay NaN.

    This never touches stored data -- callers keep the raw array and smooth
    only what they hand to setImage, so exports stay unsmoothed.
    """
    data = np.asarray(array, dtype=float)
    if sigma <= 0 or data.ndim != 2:
        return data
    radius = max(1, int(np.ceil(2 * sigma)))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()

    finite = np.isfinite(data)
    filled = np.where(finite, data, 0.0)
    numerator = _convolve1d(_convolve1d(filled, kernel, 0), kernel, 1)
    denominator = _convolve1d(_convolve1d(finite.astype(float), kernel, 0), kernel, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = numerator / denominator
    return np.where(denominator > 0, out, np.nan)
from arpes_viewer.ui.viewers.data_model import (
    _options_key, _drawable, measured_sum, spatial_profile,
    NxsData, _MemScan, MemoryData, KMapData,
)
from arpes_viewer.ui.viewers.export_dialog import (
    _qimage_to_rgba, render_framed, ExportDialog,
)


# --------------------------------------------------------------------------
# Shared interaction: readout cursor + rectangle selection
# --------------------------------------------------------------------------
class _InteractiveImageBase(pg.ImageView):
    """Common machinery for every image panel here: axis bookkeeping, an
    optional draggable readout crosshair, an optional rectangle selection,
    and a cleaned-up right-click menu.

    Subclasses call :meth:`_store_axes` whenever they set new image data so
    coordinate<->index conversion stays correct.
    """

    def setImage(self, img, *args, **kwargs):            # noqa: N802 (Qt's name)
        """pyqtgraph's, safe for a picture with no finite value: its
        histogram raised "Cannot set range [nan, nan]" there (a plane
        beyond a k conversion's cone, a fully masked result). Such a
        picture is drawn as zeros on fixed levels."""
        try:
            array = np.asarray(img)
            empty = (array.dtype.kind == "f" and
                     (array.size == 0 or not np.isfinite(array).any()))
        except Exception:                                   # noqa: BLE001
            empty = False
        if empty:
            img = np.zeros(array.shape, dtype=float)
            kwargs["autoLevels"] = False
            kwargs["levels"] = (0.0, 1.0)
        return super().setImage(img, *args, **kwargs)

    #: emitted whenever the selection rectangle moves or is created/removed,
    #: so the coordinate boxes below the panel can follow it.
    selectionChanged = pyqtSignal()
    #: emitted when a box drawn by dragging (see enable_drag_select) is
    #: released
    selectionDrawn = pyqtSignal()
    #: emitted when such a box is dismissed by a click on the picture
    selectionDismissed = pyqtSignal()
    #: emitted with the readout cursor's (ix, iy) array indices whenever it
    #: moves, so the EDC/MDC curves under the panel can follow it.
    readoutMoved = pyqtSignal(int, int)
    #: emitted when the readout cursor is switched on or off.
    readoutToggled = pyqtSignal(bool)
    #: the window around the readout cursor was dragged (or switched on or
    #: off from the menu): its half-widths ``(x, y)`` along the picture's
    #: axes, in data units; (0, 0) = the single point
    readoutWindowDragged = pyqtSignal(float, float)
    #: emitted when the user asks to snapshot the current position into its
    #: own window (spatial panel only).
    popoutRequested = pyqtSignal()

    def __init__(self, parent=None, name="view"):
        self.plot = pg.PlotItem()
        super().__init__(parent=parent, name=name, view=self.plot)
        self.ui.roiBtn.hide()
        self.ui.menuBtn.hide()
        # Box frame: all four axes drawn, values only on the bottom and left.
        # Without the top/right lines the data just fades out at the edge of
        # the panel, which makes it hard to see where the data actually ends.
        self.plot.showAxes(True, showValues=(True, False, False, True))
        # No padding: the axes sit tight against the data instead of leaving
        # pyqtgraph's default margin of blank space around every image.
        self.view_box.setDefaultPadding(0.0)
        # The panel's LevelBar replaces this: same job, far less screen space,
        # and no intensity distribution to draw.
        self.ui.histogram.hide()
        self.view.invertY(False)

        self.x_label = None   # remembered axis titles (units included)
        self.y_label = None
        self._xarray = None   # horizontal axis values
        self._yarray = None   # vertical axis values

        self.readout_cursor = None
        self.readout_label = None
        #: colours of the vertical (constant x) and horizontal (constant y)
        #: cursor lines and their bands; see AXIS_COLORS
        self._readout_colors = (AXIS_COLORS["slit"], AXIS_COLORS["energy"])
        self.readout_vline = self.readout_hline = None
        self.readout_vband = self.readout_hband = None
        self._band_half = {}        # band -> half-width it was last given
        #: the dashed box drawn around the cursor (set_readout_box) and its
        #: half-widths, (x, y) in data units; (0, 0) = none
        self.readout_box = None
        self._box_half = (0.0, 0.0)
        #: set while the program itself moves the bands or the box, so only
        #: a drag by the person reports readoutWindowDragged
        self._placing_window = False
        self.selection_roi = None
        self._value_lookup = None   # callable(ix, iy) -> value, set by subclass
        self._smooth_on = False     # display interpolation + optional blur
        self._smooth_sigma = 0.0    # extra Gaussian blur, in data pixels
        #: how many display samples per data point the last _for_display
        #: produced, per array axis -- setImage's scale divides by these
        self._display_factors = (1, 1)
        self._gamma = 1.0           # display-only intensity exponent
        self._log_scale = False     # display-only log10 intensity scale
        self._levels = None         # the colour window gamma is applied in
        self._aspect_ratio = None   # locked x:y scale, or None to stretch
        self._aspect_box = None     # the AspectBox shaping this view, if any
        self._fitting = False       # re-entrancy guard for fit_to_data
        self._pick_callback = None  # set while a dialog is collecting points
        self._pick_markers = None
        self._overlay_curve = None
        self._bz_layers = {}
        self._bz_labels = []
        self._bz_drawn = {}           # what the two hold, as plain data
        self._colormap_name, self._colormap_flip = DEFAULT_COLORMAP, False

        # What an export calls this panel and what metadata travels with it.
        # Set by whoever owns the view: ImagePanel supplies the title, the
        # viewer window the file name and the file's metadata. Plain data
        # only -- deliberately no reference back to the window, because a
        # view holding its own window alive turns the whole viewer into a
        # reference cycle, and a cycle is freed at whatever moment the
        # garbage collector chooses rather than when the window closes.
        # Qt objects destroyed at an arbitrary moment crash pyqtgraph.
        self.export_title = ""
        self.export_prefix = "export"
        self.export_info = {}
        self.export_source_path = ""
        self._export_dialog = None

        # Re-fitting on resize must not fight a user who has zoomed or
        # panned deliberately, so track whether they have.
        self._user_ranged = False
        self.view_box.sigRangeChangedManually.connect(self._on_manual_range)
        # The required range depends on the viewbox's pixel size whenever an
        # aspect is locked, and the final size is only known after the layout
        # has settled -- later than any showEvent we could hook. sigResized
        # fires on every geometry change, including that last pass.
        self.view_box.sigResized.connect(lambda *_: self.refit_if_untouched())
        self.view_box.sigResized.connect(self._on_plot_area_resized)
        # The plot box's shape follows the range it is showing, so a zoom
        # reshapes the box instead of re-introducing padding.
        self.view_box.sigRangeChanged.connect(self.update_aspect_box)

        strip_stock_menu(self.plot)
        self._add_context_actions()

    def _on_manual_range(self, *_):
        self._user_ranged = True

    def refit_if_untouched(self):
        """Re-apply the tight fit after a resize. An aspect lock stretches
        whichever axis is short *for the widget's current shape*, so the
        right range changes every time the panel is resized; this keeps the
        image tight and centred as the window changes, but leaves the view
        alone once the user has zoomed or panned."""
        if not self._user_ranged:
            self.fit_to_data()

    @property
    def view_box(self):
        """The ViewBox owning the right-click menu. ``self.view`` is the
        PlotItem we passed to ImageView, not the ViewBox itself, so the menu
        lives one level down in ``.vb``."""
        return getattr(self.view, "vb", self.view)

    # -- display options -------------------------------------------------
    def set_axis_labels(self, x_label: str = None, y_label: str = None):
        """Label the axes and remember the labels, so anything built on top
        of this view (the EDC/MDC curves, pop-out windows) can reuse the
        same names and units instead of re-deriving them."""
        if x_label:
            self.x_label = x_label
            self.view.setLabel("bottom", x_label)
        if y_label:
            self.y_label = y_label
            self.view.setLabel("left", y_label)

    def set_smoothing(self, enabled: bool, sigma: float = 0.0):
        """Turn display smoothing on or off, with ``sigma`` pixels of extra
        Gaussian blur on top of it (0 = interpolation only). Display only:
        the stored arrays and every export stay raw."""
        self._smooth_on = bool(enabled)
        self._smooth_sigma = max(0.0, float(sigma))
        self.redraw()

    def set_log_scale(self, enabled: bool):
        """Toggle display-only logarithmic (log10) intensity scaling."""
        self._log_scale = bool(enabled)
        self._levels = None
        self.redraw()

    @staticmethod
    def _apply_log(data: np.ndarray) -> np.ndarray:
        finite = data[np.isfinite(data)]
        if finite.size == 0:
            return data
        lo = float(finite.min())
        hi = float(finite.max())
        if hi <= lo:
            return np.zeros_like(data, dtype=float)
        if lo >= 0.0:
            pos = finite[finite > 0.0]
            floor = max(float(pos.min()) * 0.5, hi * 1e-4) if pos.size else 1.0
            with np.errstate(invalid="ignore", divide="ignore"):
                return np.log10(np.maximum(data, floor))
        shift = -lo + (hi - lo) * 1e-4
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.log10(np.maximum(data + shift, (hi - lo) * 1e-4))

    def _for_display(self, array: np.ndarray) -> np.ndarray:
        """Turn a data array into what is actually drawn.

        Two steps, in this order because it is much the cheaper one:

        1. an optional Gaussian blur on the *data* grid, where the kernel is
           a few pixels rather than a few hundred;
        2. bilinear resampling onto a finer grid (:func:`upsample2d`), which
           is what removes the mosaic of rectangles a coarse scan otherwise
           draws.

        Records the per-axis resampling factors so the caller can divide the
        image scale by them and leave the picture exactly where it was.
        """
        cache_key = (id(array), getattr(array, "shape", None),
                     self._smooth_on, self._smooth_sigma, self._log_scale)
        cached = getattr(self, "_display_cache", None)
        if cached is not None and cached[0] == cache_key and cached[1] is array:
            self._display_factors = cached[2]
            return self._apply_gamma(cached[3])
        data = np.asarray(array, dtype=float)
        if not self._smooth_on:
            factors = (1, 1)
            base = data
        else:
            if self._smooth_sigma > 0:
                data = smooth2d(data, self._smooth_sigma)
            factors = tuple(interp_factor(n) for n in data.shape[:2])
            base = upsample2d(data, factors)
        if self._log_scale:
            base = self._apply_log(base)
        self._display_factors = factors
        self._display_cache = (cache_key, array, factors, base)
        return self._apply_gamma(base)

    def _apply_gamma(self, data: np.ndarray) -> np.ndarray:
        """Gamma is folded into the 256-entry colormap LUT by
        :func:`apply_colormap`, so display arrays are returned unchanged
        without per-pixel exponentiation."""
        return data

    def _reapply_levels(self):
        """setImage resets the levels whenever autoLevels runs; put the
        user's window back so a redraw never changes the contrast."""
        if self._levels is not None:
            self.setLevels(*self._levels)

    def redraw(self):
        """Re-render the current data with the present display options.
        Subclasses override to re-issue their own setImage call."""

    def set_aspect(self, locked: bool, ratio: float = 1.0):
        """Lock the on-screen x:y scale to ``ratio`` data units, or let the
        image stretch freely to fill its box.

        Where the panel gave us an :class:`AspectBox` -- which is every panel
        now, curves or not -- the lock is enforced by the plot box's *shape*,
        so the view range can stay exactly on the data at any window size.
        pyqtgraph's own lock is the fallback for a view nobody has given a
        box to, and it keeps the scale honest at the price of padding the
        range, which is what the box exists to avoid.
        """
        self._aspect_ratio = float(ratio) if (locked and ratio > 0) else None
        if self._aspect_box is not None:
            self.view.setAspectLocked(False)
            self.update_aspect_box()
        elif self._aspect_ratio is not None:
            self.view.setAspectLocked(True, ratio=self._aspect_ratio)
        else:
            self.view.setAspectLocked(False)

    def attach_aspect_box(self, box):
        self._aspect_box = box
        self.set_aspect(self._aspect_ratio is not None, self._aspect_ratio or 1.0)

    def aspect_target(self):
        """Wanted plot-area height/width for the range on screen, or None
        when the image is free to stretch."""
        if self._aspect_ratio is None:
            return None
        (x0, x1), (y0, y1) = self.view_box.viewRange()
        span_x, span_y = abs(x1 - x0), abs(y1 - y0)
        if span_x <= 0 or span_y <= 0:
            return None
        return span_y / (self._aspect_ratio * span_x)

    def update_aspect_box(self, *_):
        if self._aspect_box is not None:
            self._aspect_box.set_target(self.aspect_target())

    def _on_plot_area_resized(self, *_):
        """The plotting area changed size -- which, when we did not ask for
        it, means pyqtgraph has re-measured its axes and the shape may have
        drifted."""
        if self._aspect_box is not None:
            self._aspect_box.recheck()

    def export_aspect(self):
        """Height/width an export of this panel should have.

        With a locked ratio this comes from the data and the ratio, never
        from the window: an export must not change shape because the window
        was dragged wider. Unlocked, the image genuinely is whatever shape
        the panel is, so the panel's shape is the honest answer.
        """
        target = self.aspect_target()
        if target is not None:
            return target
        try:
            box = self.view_box
            if box.width() > 1 and box.height() > 1:
                return float(box.height()) / float(box.width())
        except Exception:
            pass
        return 0.75

    # -- what the ViewOptionsBar drives ---------------------------------
    def set_grid(self, on: bool, alpha: float = 0.25):
        """Draw (or drop) the x/y grid over the image."""
        try:
            self.plot.showGrid(x=bool(on), y=bool(on), alpha=float(alpha))
        except Exception:
            pass

    def set_gamma(self, gamma: float):
        """Intensity exponent applied inside the colour window via the
        256-entry colormap LUT. Below 1 lifts weak features out of the
        background; above 1 suppresses them. Display only."""
        gamma = float(gamma)
        if gamma <= 0:
            return
        self._gamma = gamma
        apply_colormap(self, self._colormap_name,
                       flip=self._colormap_flip, gamma=self._gamma)

    def set_level_window(self, lo: float, hi: float):
        """The min/max the colours span."""
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            return
        self._levels = (float(lo), float(hi))
        self.setLevels(float(lo), float(hi))

    def axis_range(self, axis: int):
        """Current (min, max) of axis 0 = x, 1 = y."""
        return tuple(float(v) for v in self.view_box.viewRange()[axis])

    def set_axis_range(self, axis: int, lo: float, hi: float):
        """Fix one axis to an exact range. Counts as a deliberate range, so
        the automatic re-fit on resize leaves it alone."""
        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
            return False
        self.view_box.disableAutoRange()
        # Marked deliberate *before* the range moves, not after: setXRange
        # emits while it runs, the plot box reshapes itself to the new range,
        # and the resize that follows would otherwise see a view nobody had
        # touched yet and fit it straight back to the data.
        self._user_ranged = True
        if axis == 0:
            self.view_box.setXRange(lo, hi, padding=0)
        else:
            self.view_box.setYRange(lo, hi, padding=0)
        return True

    def set_axis_inverted(self, axis: int, inverted: bool):
        if axis == 0:
            self.view_box.invertX(bool(inverted))
        else:
            self.view_box.invertY(bool(inverted))

    def axis_inverted(self, axis: int) -> bool:
        return bool(self.view_box.state["yInverted" if axis else "xInverted"])

    def set_auto_range(self, on: bool):
        """"Auto" here means this app's tight fit to the data (see
        :meth:`fit_to_data`), not pyqtgraph's padded autoRange: the whole
        point of these panels is that the axes sit against the data."""
        if on:
            self.fit_to_data()
        else:
            self._user_ranged = True

    # -- context menu ---------------------------------------------------
    def _add_context_actions(self):
        menu = self.view_box.menu
        menu.addSeparator()
        self.action_readout = _menu_action(menu, "Readout cursor")
        self.action_readout.setCheckable(True)
        self.action_readout.toggled.connect(self.set_readout_cursor_visible)
        # What the cursor reads, summed over a window around it (the EDC and
        # MDC of a cut, the spectrum of a spatial map). Only on the views
        # that ask for it (enable_cursor_integration); greyed while the
        # cursor is off.
        self.action_integrate = _menu_action(menu, "Integrate around the cursor")
        self.action_integrate.setCheckable(True)
        self.action_integrate.setVisible(False)
        self.action_integrate.setEnabled(False)
        self.action_integrate.toggled.connect(self._integration_toggled)

        # Only advertised on panels where it means something (the spatial
        # overview); enable_popout_action() turns it on.
        self.action_popout = _menu_action(menu, "Open this position in a new window")
        self.action_popout.setVisible(False)
        self.action_popout.triggered.connect(self.popoutRequested.emit)

        # Exporting is in the window's Functions menu (Export), not here;
        # exchanging axes is a dataset operation (Datasets -> Swap axes...).

    # -- export ----------------------------------------------------------
    def export_arrays(self):
        """``(array_xy, x_axis, y_axis)`` for this panel, raw -- never the
        smoothed or gamma-shaped version that is drawn. Subclasses that hold
        an image provide it."""
        return None

    def export_name(self) -> str:
        """What the export is called by default: the file, this panel, and
        -- for a window whose slider moves through a cube -- where the
        slider is *now*.

        The position is asked of the window through ``self.window()`` rather
        than kept here, so nothing about exporting makes a panel hold its
        window alive (see :meth:`__init__`).
        """
        parts = [str(self.export_prefix or "export")]
        if self.export_title:
            parts.append(f"[{self.export_title}]")
        owner = self.window()
        position = owner.slice_label() if hasattr(owner, "slice_label") else ""
        if position:
            parts.append(str(position))
        return " ".join(parts)

    def export_lut(self):
        try:
            return colormaps.get_lut(self._colormap_name, flip=self._colormap_flip)
        except Exception:
            return colormaps.get_lut(DEFAULT_COLORMAP)

    def export_ranges(self):
        """The (x, y) ranges an export covers: what the view is showing.

        There used to be a choice here -- the data's own extent, or the view
        -- because an aspect lock made the view wider than the data and
        neither answer was right. The plot box is reshaped instead of the
        range now (see :class:`AspectBox`), so the view *is* the data until
        somebody zooms, and then the zoom is what they want exported.
        """
        return self.axis_range(0), self.axis_range(1)

    def _open_export_dialog(self, page: int):
        arrays = self.export_arrays()
        if arrays is None or arrays[0] is None:
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Export", "Nothing displayed to export yet.")
            return None
        existing = self._export_dialog
        if existing is not None and existing.isVisible():
            existing.tabs.setCurrentIndex(page)
            existing.raise_()
            existing.activateWindow()
            return existing
        dialog = ExportDialog(self, page)
        self._export_dialog = dialog
        weak = weakref.ref(self)
        def forget(*_):
            view = weak()
            if view is not None:
                view._export_dialog = None
        dialog.finished.connect(forget)
        dialog.show()
        return dialog

    def export_dataset(self):
        return self._open_export_dialog(0)

    def export_image(self):
        return self._open_export_dialog(1)

    def export_axes(self):
        return self._open_export_dialog(2)

    def enable_popout_action(self, enabled: bool, text: str = None):
        self.action_popout.setVisible(enabled)
        if text:
            self.action_popout.setText(text)

    # -- picking points off the image ------------------------------------
    def start_point_picking(self, callback):
        """Left-clicking the image now reports (x, y) to ``callback``.

        This is how both tools that need points off a picture get them --
        the corners of an arbitrary cut and the points along a feature to
        straighten. The window stays live throughout, so the picked points can be looked at,
        dragged and retyped while the dialog that collects them is open.
        """
        self.stop_point_picking()
        self._pick_callback = callback
        self._pick_connection = self.scene.sigMouseClicked.connect(self._on_pick_click)

    def stop_point_picking(self):
        if getattr(self, "_pick_callback", None) is None:
            return
        try:
            self.scene.sigMouseClicked.disconnect(self._on_pick_click)
        except (TypeError, RuntimeError):
            pass
        self._pick_callback = None

    def _on_pick_click(self, event):
        callback = getattr(self, "_pick_callback", None)
        if callback is None or event.button() != Qt.LeftButton:
            return
        point = self.view_box.mapSceneToView(event.scenePos())
        callback(float(point.x()), float(point.y()))

    def show_picked_points(self, xs, ys):
        """Draw (or clear) the markers for the points picked so far."""
        if not len(xs):
            if self._pick_markers is not None:
                self.view_box.removeItem(self._pick_markers)
                self._pick_markers = None
            return
        if self._pick_markers is None:
            # Bright, not black: these markers sit on top of the data, which
            # is dark wherever it matters -- a black cross on a band is
            # invisible exactly where it is being placed.
            self._pick_markers = pg.ScatterPlotItem(
                size=15, symbol="+", pen=pg.mkPen("#f5a623", width=3),
                brush=None)
            self._pick_markers.setZValue(30)
            self.view_box.addItem(self._pick_markers, ignoreBounds=True)
        self._pick_markers.setData(np.asarray(xs, dtype=float),
                                   np.asarray(ys, dtype=float))

    def show_overlay_path(self, xs, ys, dashed: bool = False):
        """Draw (or clear) a line over the image: the path an arbitrary cut
        will follow, or the curve fitted through picked points."""
        if xs is None or not len(xs):
            if self._overlay_curve is not None:
                self.view_box.removeItem(self._overlay_curve)
                self._overlay_curve = None
            return
        if self._overlay_curve is None:
            pen = pg.mkPen("#bd4921", width=2,
                           style=Qt.DashLine if dashed else Qt.SolidLine)
            self._overlay_curve = pg.PlotDataItem(pen=pen)
            self._overlay_curve.setZValue(29)
            self.view_box.addItem(self._overlay_curve, ignoreBounds=True)
        self._overlay_curve.setData(np.asarray(xs, dtype=float),
                                    np.asarray(ys, dtype=float))

    def clear_overlays(self):
        self.show_picked_points([], [])
        self.show_overlay_path(None, None)

    # -- Brillouin-zone overlay --------------------------------------------
    # Deliberately separate from show_overlay_path/clear_overlays above:
    # those are transient picking aids that every tool wipes on its own
    # close (see _PickerDialog._release), while a Brillouin-zone drawing is
    # something the user turns on and expects to stay on the contour while
    # they go use some other tool (an arbitrary cut, a k-conversion redo,
    # ...) alongside it.
    #
    # Kept as named layers (rather than one curve) so the moire mode can
    # show the top layer's, the bottom layer's and the moire cell's own
    # zone at once, each in its own colour, and update or drop any one of
    # them without touching the others.
    def set_bz_layer(self, name: str, polygons, color: str = "#39c2ff",
                     width: float = 1.4):
        """Draw (``polygons`` non-empty) or remove (empty/None) one named
        Brillouin-zone layer. Each polygon is ``(xs, ys)``; a layer with
        several (a tiled zone) is drawn as one
        :class:`pyqtgraph.PlotDataItem` with ``NaN`` separating each
        polygon -- pyqtgraph treats that as a break in the line, so this is
        one GPU-friendly item per layer rather than one per polygon, which
        matters once tiling hands this a few dozen of them.
        """
        if not polygons:
            item = self._bz_layers.pop(name, None)
            if item is not None:
                self.view_box.removeItem(item)
            self._bz_drawn.get("layers", {}).pop(name, None)
            return
        # Six significant figures: far finer than a pixel, and small enough
        # that a tiled zone still fits the file attribute it is saved in.
        self._bz_drawn.setdefault("layers", {})[name] = {
            "color": str(color), "width": float(width),
            "polygons": [[[float(f"{v:.6g}") for v in np.asarray(px, dtype=float)],
                          [float(f"{v:.6g}") for v in np.asarray(py, dtype=float)]]
                         for px, py in polygons]}
        # Drawn edge by edge, each once: tiled zones share their edges.
        from arpes_viewer.tools.crystal.bz2d import unique_edges
        xs, ys = [], []
        for (x0, y0), (x1, y1) in unique_edges(polygons):
            xs.extend((x0, x1, np.nan))
            ys.extend((y0, y1, np.nan))
        item = self._bz_layers.get(name)
        if item is None:
            item = pg.PlotDataItem(pen=pg.mkPen(color, width=width), connect="finite")
            item.setZValue(28)
            self.view_box.addItem(item, ignoreBounds=True)
            self._bz_layers[name] = item
        else:
            item.setPen(pg.mkPen(color, width=width))
        item.setData(np.asarray(xs), np.asarray(ys))

    def set_bz_labels(self, labels, color: str = "#ffd166"):
        """Write the names of high-symmetry points on the picture:
        ``labels`` is ``[(text, x, y), ...]``, each drawn as a dot with its
        name beside it; empty removes them. Replaces whatever was there."""
        for item in self._bz_labels:
            self.view_box.removeItem(item)
        self._bz_labels = []
        self._bz_drawn["labels"] = [[str(t), float(x), float(y)]
                                    for t, x, y in (labels or [])]
        self._bz_drawn["label_color"] = str(color)
        if not labels:
            return
        xs = [float(x) for _text, x, _y in labels]
        ys = [float(y) for _text, _x, y in labels]
        dots = pg.ScatterPlotItem(xs, ys, size=6, pen=pg.mkPen("#111111"),
                                  brush=pg.mkBrush(color))
        dots.setZValue(29)
        self.view_box.addItem(dots, ignoreBounds=True)
        self._bz_labels.append(dots)
        for text, x, y in labels:
            item = pg.TextItem(str(text), color=color, anchor=(-0.15, 1.0))
            item.setZValue(29)
            item.setPos(float(x), float(y))
            self.view_box.addItem(item, ignoreBounds=True)
            self._bz_labels.append(item)

    def clear_bz_overlay(self):
        """Remove every Brillouin-zone layer set by :meth:`set_bz_layer`,
        and the point labels set by :meth:`set_bz_labels`."""
        for name in list(self._bz_layers):
            self.set_bz_layer(name, [])
        self.set_bz_labels([])

    def bz_overlay_state(self):
        """What the zone overlay draws now, as plain lists (JSON as it
        stands): ``{"layers": {name: {"color", "width", "polygons"}},
        "labels": [[text, x, y], ...], "label_color"}``; None when nothing
        is drawn. The zone is kept with the dataset in this form, so it can
        be shown again and exported without the dialog that worked it out."""
        layers = self._bz_drawn.get("layers") or {}
        if not layers:
            return None
        return {"layers": {name: dict(layer) for name, layer in layers.items()},
                "labels": list(self._bz_drawn.get("labels") or []),
                "label_color": self._bz_drawn.get("label_color", "#ffd166")}

    def show_bz_overlay(self, state):
        """Draw a zone kept by :meth:`bz_overlay_state` (None clears)."""
        self.clear_bz_overlay()
        if not state:
            return
        for name, layer in (state.get("layers") or {}).items():
            self.set_bz_layer(name, [tuple(polygon) for polygon in layer["polygons"]],
                              color=layer.get("color", "#39c2ff"),
                              width=float(layer.get("width", 1.4)))
        self.set_bz_labels([tuple(label) for label in state.get("labels") or []],
                           color=state.get("label_color", "#ffd166"))

    # -- axes ------------------------------------------------------------
    def _store_axes(self, xarray, yarray):
        self._xarray = np.asarray(xarray)
        self._yarray = np.asarray(yarray)

    @staticmethod
    def _step(axis):
        return (axis[1] - axis[0]) if len(axis) > 1 else 1.0

    def data_extent(self):
        """The image's outer bounds, i.e. the axis range extended by half a
        pixel at each end (pixels are centred on their axis values)."""
        if self._xarray is None or self._yarray is None:
            return None
        dx, dy = self._step(self._xarray), self._step(self._yarray)
        return (float(self._xarray[0]) - dx / 2, float(self._xarray[-1]) + dx / 2,
                float(self._yarray[0]) - dy / 2, float(self._yarray[-1]) + dy / 2)

    def fit_to_data(self):
        """Set the view to exactly the image's bounds, with no padding.

        Done explicitly rather than through ``autoRange()``, which pads. On
        a panel shaped by an :class:`AspectBox` there is nothing more to it:
        no aspect is locked in the ViewBox, so both axes land exactly on the
        data at every window size.

        The other case is a panel with EDC/MDC curves pinned to the image's
        edges, which cannot be reshaped and so keeps pyqtgraph's own aspect
        lock. There one axis has to be widened past the data, and pyqtgraph
        does it around the *previous* view centre -- leaving the data off to
        one side and inflating both axes past what the lock needs. So the
        expansion is solved for here and applied symmetrically instead.
        """
        if self._fitting:
            return
        extent = self.data_extent()
        if extent is None:
            return
        x0, x1, y0, y1 = extent
        if not all(np.isfinite(v) for v in (x0, x1, y0, y1)):
            return          # an axis with no position (a scan stopped early)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        dx, dy = x1 - x0, y1 - y0
        vb = self.view_box
        vb.disableAutoRange()

        aspect = vb.state["aspectLocked"]
        if aspect:
            # pyqtgraph's lock enforces exactly
            #     (x_span / width_px) == aspect * (y_span / height_px)
            # so the expansion can be solved for directly. Letting setRange
            # discover it instead takes several passes and settles slightly
            # wide on *both* axes; solving it keeps one axis exactly on the
            # data and grows only the other, symmetrically about the centre.
            w_px = max(float(vb.width()), 1.0)
            h_px = max(float(vb.height()), 1.0)
            x_needed = aspect * dy * w_px / h_px
            if x_needed >= dx:
                dx = x_needed          # y stays tight
            else:
                dy = dx * h_px / (aspect * w_px)   # x stays tight

        # Guarded, because setRange emits while it runs: the plot box
        # reshapes, the child resizes, and the resize asks for a fit again.
        self._fitting = True
        try:
            vb.setRange(xRange=(cx - dx / 2, cx + dx / 2),
                        yRange=(cy - dy / 2, cy + dy / 2), padding=0)
        finally:
            self._fitting = False
        self._user_ranged = False

    def _image_origin(self):
        """Bottom-left corner for setImage so that each pixel is *centred* on
        its axis value.

        pyqtgraph places the first pixel's corner at ``pos``, so passing
        ``axis[0]`` shifts the whole image half a pixel against the tick
        labels and makes the image extend a full step past the last data
        point -- invisible while the view had padding, obvious once the axes
        sit tight against the data.
        """
        return (self._xarray[0] - self._step(self._xarray) / 2.0,
                self._yarray[0] - self._step(self._yarray) / 2.0)

    # -- readout cursor --------------------------------------------------
    def set_readout_cursor_visible(self, visible: bool):
        if visible and self.readout_cursor is None:
            self._build_readout_cursor()
        elif not visible and self.readout_cursor is not None:
            for item in (self.readout_cursor, self.readout_vline, self.readout_hline,
                         self.readout_vband, self.readout_hband):
                self.removeItem(item)
            self.plot.removeItem(self.readout_label)
            self.readout_cursor = None
            self.readout_label = None
            self.readout_vline = self.readout_hline = None
            self.readout_vband = self.readout_hband = None
            self._band_half = {}
            if self.readout_box is not None:
                self.plot.removeItem(self.readout_box)
                self.readout_box = None
        if self.action_readout.isChecked() != visible:
            self.action_readout.setChecked(visible)
        self.action_integrate.setEnabled(self.readout_cursor is not None)
        self.readoutToggled.emit(visible)
        if self.readout_cursor is not None and any(self._box_half):
            self.set_readout_box(*self._box_half)

    def _build_readout_cursor(self):
        if self._xarray is None:
            return
        cx = float(self._xarray[len(self._xarray) // 2])
        cy = float(self._yarray[len(self._yarray) // 2])
        self.readout_cursor = pg.TargetItem(size=14, pos=(cx, cy),
                                             pen=pg.mkPen("#222222", width=2))

        # Crosshair lines, like the spatial map's, so it is obvious *which*
        # column and row the EDC and MDC are being taken from. Each is drawn
        # in the colour of the axis it holds constant (AXIS_COLORS), and the
        # curve it feeds -- the vertical line the EDC, the horizontal the
        # MDC -- in the same colour.
        self.readout_vline = pg.InfiniteLine(angle=90, movable=False)
        self.readout_hline = pg.InfiniteLine(angle=0, movable=False)
        # Shaded bands showing the "+/-" integration windows, so a widened
        # EDC/MDC shows on the image exactly how much it is summing.
        self.readout_vband = pg.LinearRegionItem(orientation="vertical", movable=False)
        self.readout_hband = pg.LinearRegionItem(orientation="horizontal", movable=False)
        for band in (self.readout_vband, self.readout_hband):
            # Over the image, translucent: behind it (a negative z) the
            # bands would never be seen.
            band.setZValue(5)
            band.hide()
            # The edges are dragged to widen or narrow the window; the other
            # edge follows, so the band stays centred on the cursor. The band
            # itself does not move (the cursor does that).
            for line in band.lines:
                line.setMovable(True)
                line.setCursor(Qt.SizeHorCursor if band is self.readout_vband
                               else Qt.SizeVerCursor)
                line.sigPositionChanged.connect(
                    lambda line, band=band: self._band_edge_dragged(band, line))
        self.readout_vline.setZValue(10)
        self.readout_hline.setZValue(10)
        self._apply_readout_colors()

        # ignoreBounds: these are overlays, not data -- an InfiniteLine or a
        # floating label must never take part in working out the view range.
        for item in (self.readout_vband, self.readout_hband,
                     self.readout_vline, self.readout_hline, self.readout_cursor):
            self.plot.addItem(item, ignoreBounds=True)
        self.readout_label = pg.TextItem(color="#111111", anchor=(0, 1),
                                         fill=pg.mkBrush(255, 255, 255, 190))
        self.readout_label.setZValue(30)
        self.readout_cursor.setZValue(20)
        self.plot.addItem(self.readout_label, ignoreBounds=True)
        self.readout_cursor.sigPositionChanged.connect(self._update_readout)
        # the gap is in screen pixels: kept when the view is zoomed or panned
        view = self.plot.getViewBox() if hasattr(self.plot, "getViewBox") else self.plot
        if hasattr(view, "sigRangeChanged") and not getattr(
                self, "_readout_range_hooked", False):
            self._readout_range_hooked = True
            view.sigRangeChanged.connect(
                lambda *_: self._keep_readout_label_inside())
            if hasattr(view, "sigResized"):          # same range, new size
                view.sigResized.connect(
                    lambda *_: self._keep_readout_label_inside())
        self._update_readout()

    def set_readout_colors(self, x_color: str, y_color: str):
        """Colours for the vertical line (constant x) and the horizontal one
        (constant y), with their integration bands."""
        self._readout_colors = (x_color, y_color)
        self._apply_readout_colors()

    def _apply_readout_colors(self):
        if self.readout_cursor is None:
            return
        x_color, y_color = self._readout_colors
        self.readout_vline.setPen(pg.mkPen(x_color, width=2))
        self.readout_hline.setPen(pg.mkPen(y_color, width=2))
        # Translucent fill, and dashed edges in the same colour: a blue band
        # on the blue end of a colormap is invisible as a fill alone.
        for band, color in ((self.readout_vband, x_color), (self.readout_hband, y_color)):
            band.setBrush(pg.mkBrush(*_rgba(color, BAND_ALPHA)))
            for line in band.lines:
                line.setPen(pg.mkPen(color, width=1, style=Qt.DashLine))
                # thicker under the mouse: an edge that can be dragged
                line.setHoverPen(pg.mkPen(color, width=3))
            band.update()

    def readout_position(self):
        """The cursor's (x, y) in data units, or None when it is off."""
        if self.readout_cursor is None:
            return None
        x, y = self.readout_cursor.pos()
        return float(x), float(y)

    def readout_indices(self):
        """The data point under the cursor as (ix, iy), or None."""
        position = self.readout_position()
        if position is None or self._xarray is None:
            return None
        return (int(np.argmin(np.abs(self._xarray - position[0]))),
                int(np.argmin(np.abs(self._yarray - position[1]))))

    def axis_bounds(self, axis: int):
        """(lowest, highest) data value on axis 0 = x or 1 = y."""
        values = self._xarray if axis == 0 else self._yarray
        return float(np.nanmin(values)), float(np.nanmax(values))

    def move_readout_to(self, x=None, y=None):
        """Put the cursor at ``(x, y)`` in data units; None keeps that
        coordinate. Returns None on success, or -- if either value is outside
        the data -- a sentence saying so, and the cursor does not move at
        all (not even along the axis whose value was fine)."""
        if self.readout_cursor is None or self._xarray is None:
            return "The readout cursor is not on."
        current = self.readout_position()
        target = [current[0] if x is None else float(x),
                  current[1] if y is None else float(y)]
        for axis, value, given in ((0, target[0], x), (1, target[1], y)):
            if given is None:
                continue
            lo, hi = self.axis_bounds(axis)
            tol = 1e-9 * max(1.0, abs(hi - lo))
            if not np.isfinite(value) or value < lo - tol or value > hi + tol:
                name = (self.x_label if axis == 0 else self.y_label) or ("x", "y")[axis]
                return (f"{name} = {value:.6g} is outside the data "
                        f"({lo:.6g} … {hi:.6g}); the cursor stays where it is.")
        self.readout_cursor.setPos(target[0], target[1])
        return None

    def set_readout_index(self, ix=None, iy=None):
        """Put the cursor on a data point; None keeps that coordinate. Does
        nothing if it is already there, so a cursor being dragged between
        two points is not snapped back onto one."""
        indices = self.readout_indices()
        if indices is None:
            return
        ix = indices[0] if ix is None else int(np.clip(ix, 0, len(self._xarray) - 1))
        iy = indices[1] if iy is None else int(np.clip(iy, 0, len(self._yarray) - 1))
        if (ix, iy) == indices:
            return
        x, y = self.readout_position()
        if ix != indices[0]:
            x = float(self._xarray[ix])
        if iy != indices[1]:
            y = float(self._yarray[iy])
        self.readout_cursor.setPos(x, y)

    def refresh_readout_text(self):
        """Re-read the value under the cursor after new data has landed,
        without reporting a move."""
        if self.readout_cursor is None or self._xarray is None:
            return
        indices = self.readout_indices()
        self.readout_label.setText(self._readout_text(*indices))

    def _readout_text(self, ix, iy):
        text = f"x={self._xarray[ix]:.4g}\ny={self._yarray[iy]:.4g}"
        if self._value_lookup is not None:
            try:
                value = self._value_lookup(ix, iy)
                if value is not None:
                    text += f"\nvalue={value:.6g}"
            except Exception:
                pass
        return text

    def readout_value(self):
        """The data value under the cursor, or None."""
        indices = self.readout_indices()
        if indices is None or self._value_lookup is None:
            return None
        try:
            value = self._value_lookup(*indices)
            return None if value is None else float(value)
        except Exception:
            return None

    def set_readout_bands(self, x_half_width: float, y_half_width: float):
        """Show/hide the shaded integration windows around the crosshair.
        Called by the panel whenever an EDC/MDC "+/-" box changes."""
        self._set_bands(self.readout_vband, self.readout_hband,
                        x_half_width, y_half_width)

    def band_half_width(self, band) -> float:
        """The half-width a band is drawn with (0 when hidden)."""
        return float(self._band_half.get(band, 0.0)) if band is not None else 0.0

    def _set_bands(self, vband, hband, x_half_width, y_half_width):
        if self.readout_cursor is None or self._xarray is None:
            return
        x, y = self.readout_cursor.pos()
        self._placing_window = True
        try:
            for band, centre, half in ((vband, x, x_half_width), (hband, y, y_half_width)):
                half = float(half or 0.0)
                self._band_half[band] = half
                if half > 0:
                    band.setRegion((centre - half, centre + half))
                    band.show()
                else:
                    band.hide()
        finally:
            self._placing_window = False

    def _band_edge_dragged(self, band, line):
        """An edge of an integration band dragged: the half-width is its
        distance from the cursor."""
        if self._placing_window or self.readout_cursor is None:
            return
        x, y = self.readout_cursor.pos()
        vertical = band is self.readout_vband
        half = abs(float(line.value()) - (x if vertical else y))
        widths = [self._band_half.get(self.readout_vband, 0.0),
                  self._band_half.get(self.readout_hband, 0.0)]
        widths[0 if vertical else 1] = half
        self.readoutWindowDragged.emit(*widths)

    def _update_readout(self):
        if self.readout_cursor is None or self._xarray is None:
            return
        x, y = self.readout_cursor.pos()
        ix = int(np.argmin(np.abs(self._xarray - x)))
        iy = int(np.argmin(np.abs(self._yarray - y)))
        self.readout_label.setText(self._readout_text(ix, iy))
        self._keep_readout_label_inside(x, y)
        self.readout_vline.setPos(x)
        self.readout_hline.setPos(y)
        self._reposition_bands(x, y)
        self.readoutMoved.emit(ix, iy)

    #: How far the readout label stands off the cursor, in screen pixels,
    #: along each axis: clear of the crosshair and of the data right at it.
    READOUT_GAP_PX = 24

    def _keep_readout_label_inside(self, x=None, y=None):
        """Put the readout label off the cursor, on whichever side keeps it
        in view. It sits above and to the right by default, which near the
        top or the right edge of the plot pushed it out of sight -- exactly
        where a Fermi edge or a band top is read. It stands
        :data:`READOUT_GAP_PX` screen pixels away along both axes: with its
        corner on the cursor it covered the very data being read."""
        if self.readout_cursor is None or self.readout_label is None:
            return
        if x is None or y is None:
            x, y = self.readout_cursor.pos()
        try:
            box = self.plot.getViewBox() if hasattr(self.plot, "getViewBox") else self.plot
            (x0, x1), (y0, y1) = box.viewRange()
            fx = (x - x0) / (x1 - x0) if x1 != x0 else 0.0
            fy = (y - y0) / (y1 - y0) if y1 != y0 else 0.0
            if box.xInverted():
                fx = 1.0 - fx
            if box.yInverted():
                fy = 1.0 - fy
            pixel = box.viewPixelSize()
            px = abs(float(pixel[0])) if pixel else 0.0
            py = abs(float(pixel[1])) if pixel else 0.0
        except Exception:                                  # noqa: BLE001
            self.readout_label.setPos(x, y)
            return
        if not (np.isfinite(px) and np.isfinite(py)):
            px = py = 0.0
        right, up = fx <= 0.7, fy <= 0.75
        # a step on screen to the right / up, in data units (an inverted
        # axis runs the other way)
        sx = -1.0 if box.xInverted() else 1.0
        sy = -1.0 if box.yInverted() else 1.0
        gap = self.READOUT_GAP_PX
        self.readout_label.setAnchor((0 if right else 1, 1 if up else 0))
        self.readout_label.setPos(
            x + (1 if right else -1) * sx * gap * px,
            y + (1 if up else -1) * sy * gap * py)

    def _reposition_bands(self, x, y):
        """Keep the integration bands centred on the crosshair as it moves,
        preserving each band's current width."""
        self._placing_window = True
        try:
            for band, centre in ((self.readout_vband, x), (self.readout_hband, y)):
                half = self._band_half.get(band, 0.0)
                if half > 0:
                    band.setRegion((centre - half, centre + half))
            if self.readout_box is not None:
                hx, hy = self._box_half
                self.readout_box.setPos((x - hx, y - hy), update=False)
                self.readout_box.setSize((2 * hx, 2 * hy))
        finally:
            self._placing_window = False

    def set_readout_box(self, x_half_width: float, y_half_width: float):
        """A dashed box of these half-widths (data units) around the cursor,
        following it: the area a spatial map's spectrum is summed over. Its
        handles -- corners and edge middles -- resize it about the cursor
        (:attr:`readoutWindowDragged`, when let go). Both 0 takes it away."""
        self._box_half = (max(float(x_half_width or 0.0), 0.0),
                          max(float(y_half_width or 0.0), 0.0))
        if not any(self._box_half):
            if self.readout_box is not None:
                self.plot.removeItem(self.readout_box)
                self.readout_box = None
            return
        if self.readout_cursor is None:
            return                         # drawn when the cursor comes back
        if self.readout_box is None:
            colour = self._readout_colors[0]
            pen = pg.mkPen(colour, width=1.5, style=Qt.DashLine)
            box = pg.ROI((0, 0), (1, 1), pen=pen, movable=False,
                         rotatable=False, resizable=False,
                         handlePen=pg.mkPen(colour, width=2),
                         handleHoverPen=pg.mkPen("#ffffff", width=2))
            # every handle scales about the middle: the box stays centred
            # on the cursor; an edge's middle changes one width only
            for where in ((0, 0), (1, 1), (0, 1), (1, 0),
                          (0.5, 0), (0.5, 1), (0, 0.5), (1, 0.5)):
                box.addScaleHandle(where, (0.5, 0.5))
            box.setZValue(15)              # under the cursor, which stays grabbable
            box.sigRegionChangeFinished.connect(self._box_dragged)
            self.plot.addItem(box, ignoreBounds=True)
            self.readout_box = box
        self._reposition_bands(*self.readout_position())

    def _box_dragged(self, box):
        if self._placing_window or box is not self.readout_box:
            return
        size = box.size()
        self._box_half = (abs(float(size[0])) / 2, abs(float(size[1])) / 2)
        self.readoutWindowDragged.emit(*self._box_half)

    # -- "Integrate around the cursor" --------------------------------------
    def enable_cursor_integration(self, on: bool = True):
        """Offer "Integrate around the cursor" in this picture's right-click
        menu, just under "Readout cursor" (greyed while the cursor is off).
        Ticked, a window a couple of points wide opens around the cursor,
        whose edges (the bands of a cut, the box of a spatial map) are
        dragged to size it; unticked, the single point again. The owner
        hears :attr:`readoutWindowDragged` and draws the window back
        (:meth:`set_readout_bands` or :meth:`set_readout_box`), telling
        this entry whether it is on (:meth:`set_integration_checked`)."""
        self.action_integrate.setVisible(bool(on))
        self.action_integrate.setEnabled(bool(on) and self.readout_cursor is not None)

    def set_integration_checked(self, on: bool):
        """Tick or untick the menu entry without asking for a window."""
        action = self.action_integrate
        if action.isChecked() != bool(on):
            action.blockSignals(True)
            action.setChecked(bool(on))
            action.blockSignals(False)

    def default_window(self):
        """Where a newly ticked window starts: two points either way."""
        return tuple(2.0 * self._step(values) if values is not None and len(values) > 1
                     else 0.0 for values in (self._xarray, self._yarray))

    def _integration_toggled(self, on: bool):
        if on and self.readout_cursor is None:
            self.set_integration_checked(False)
            return
        self.readoutWindowDragged.emit(*(self.default_window() if on else (0.0, 0.0)))

    # -- rectangle selection ---------------------------------------------
    def enable_drag_select(self, on: bool = True):
        """Draw the selection box by dragging, as on a desktop: a left drag
        on an empty part of the picture opens a box from where the button
        went down to where it is, replacing any box there was. The box is a
        dashed see-through rectangle with no grips (:meth:`_build_drag_band`),
        like a desktop selection; it stays until it is used. No drag pans
        the data (see :func:`strip_stock_menu`); the wheel still zooms, and
        the readout cursor is dragged as before (it takes the drag first).
        A single left click on the picture dismisses the box
        (:attr:`selectionDismissed`).
        :attr:`selectionDrawn` is emitted when the button is released."""
        self._drag_select = bool(on)
        box = self.view_box
        if on and getattr(self, "_stock_drag", None) is None:
            self._stock_drag = box.mouseDragEvent
            # weak: the view box must not keep this view alive (see __init__)
            owner = weakref.ref(self)

            def drag(event, axis=None, owner=owner, stock=self._stock_drag):
                view = owner()
                if axis is not None or view is None or not view._box_drag(event):
                    stock(event, axis=axis)
            box.mouseDragEvent = drag

            # A single left click on the picture dismisses the box, as a
            # click beside a desktop selection does.
            stock_click = box.mouseClickEvent

            def click(event, owner=owner, stock=stock_click):
                view = owner()
                if (view is not None and getattr(view, "_drag_select", False)
                        and event.button() == Qt.LeftButton
                        and view.selection_roi is not None):
                    view.set_selection_visible(False)
                    view.selectionDismissed.emit()
                    event.accept()
                    return
                stock(event)
            box.mouseClickEvent = click

    def _box_drag(self, event) -> bool:
        """One step of a drag on the view box; False to leave it to
        pyqtgraph (panning)."""
        if (not getattr(self, "_drag_select", False) or self._xarray is None
                or event.button() != Qt.LeftButton):
            return False
        event.accept()
        box = self.view_box
        start = box.mapToView(event.buttonDownPos())
        end = box.mapToView(event.pos())
        self.set_selection_corners(start.x(), start.y(), end.x(), end.y())
        if event.isFinish():
            self.selectionDrawn.emit()
        return True

    def set_selection_visible(self, visible: bool):
        if visible and self.selection_roi is None:
            self._build_selection_roi()
        elif not visible and self.selection_roi is not None:
            self.removeItem(self.selection_roi)
            self.selection_roi = None
        self.selectionChanged.emit()

    def _build_selection_roi(self):
        if self._xarray is None:
            return
        if getattr(self, "_drag_select", False):
            self._build_drag_band()
            return
        # default box: the middle half of each axis, so it is immediately
        # visible and grabbable rather than a zero-size box in a corner
        x0, x1 = float(self._xarray[0]), float(self._xarray[-1])
        y0, y1 = float(self._yarray[0]), float(self._yarray[-1])
        w, h = (x1 - x0), (y1 - y0)
        self.selection_roi = pg.RectROI([x0 + 0.25 * w, y0 + 0.25 * h],
                                         [0.5 * w, 0.5 * h],
                                         pen=ROI_PEN, hoverPen=ROI_HOVER_PEN,
                                         handlePen=ROI_HANDLE_PEN,
                                         handleHoverPen=ROI_HANDLE_HOVER_PEN)
        # Bigger grab targets than pyqtgraph's 5px default -- the stock
        # handles are fiddly to hit, especially on a high-DPI screen.
        self.selection_roi.handleSize = ROI_HANDLE_SIZE
        # Corner handles on the two draggable corners whose coordinates the
        # panel below reports.
        self.selection_roi.addScaleHandle([1, 1], [0, 0])
        self.selection_roi.addScaleHandle([0, 0], [1, 1])
        self.plot.addItem(self.selection_roi, ignoreBounds=True)
        self.selection_roi.sigRegionChanged.connect(lambda *_: self.selectionChanged.emit())

    def _build_drag_band(self):
        """The box of :meth:`enable_drag_select`: a desktop-style selection
        rectangle, dashed and see-through, with no grips and not draggable,
        so a drag on it draws a new one and a right-click on it reaches the
        picture's menu. It goes once it has been used (see DragBox)."""
        x0, y0 = float(self._xarray[0]), float(self._yarray[0])
        roi = pg.ROI([x0, y0], [abs(self._step(self._xarray)), abs(self._step(self._yarray))],
                     movable=False, rotatable=False, resizable=False, removable=False,
                     pen=pg.mkPen("#2ca6cd", width=2, style=Qt.DashLine))
        roi.setAcceptedMouseButtons(Qt.NoButton)
        fill = QGraphicsRectItem(0, 0, 1, 1, roi)
        fill.setBrush(pg.mkBrush(44, 166, 205, 50))
        fill.setPen(pg.mkPen(None))
        fill.setAcceptedMouseButtons(Qt.NoButton)

        def follow(*_):
            size = roi.size()
            fill.setRect(0, 0, float(size[0]), float(size[1]))
        roi.sigRegionChanged.connect(follow)
        follow()
        self.selection_roi = roi
        self.plot.addItem(roi, ignoreBounds=True)
        roi.sigRegionChanged.connect(lambda *_: self.selectionChanged.emit())

    def selection_corners(self):
        """The two draggable corners as ``(x0, y0, x1, y1)`` in data
        coordinates (lower-left then upper-right), or None."""
        if self.selection_roi is None:
            return None
        pos = self.selection_roi.pos()
        size = self.selection_roi.size()
        x0, x1 = sorted([float(pos[0]), float(pos[0] + size[0])])
        y0, y1 = sorted([float(pos[1]), float(pos[1] + size[1])])
        return x0, y0, x1, y1

    def set_selection_corners(self, x0, y0, x1, y1):
        """Move/resize the selection to the given data coordinates, creating
        it if necessary. Used by the coordinate boxes below the panel so a
        region can be typed in exactly instead of dragged by eye."""
        if self.selection_roi is None:
            self.set_selection_visible(True)
        if self.selection_roi is None:   # still nothing to place it on
            return
        x0, x1 = sorted([float(x0), float(x1)])
        y0, y1 = sorted([float(y0), float(y1)])
        # A zero-width box would select nothing; widen it to one pixel.
        if self._xarray is not None and x1 <= x0:
            x1 = x0 + abs(self._step(self._xarray))
        if self._yarray is not None and y1 <= y0:
            y1 = y0 + abs(self._step(self._yarray))
        self.selection_roi.setPos((x0, y0), finish=False)
        self.selection_roi.setSize((x1 - x0, y1 - y0), finish=True)
        self.selectionChanged.emit()

    def selection_index_ranges(self):
        """Current selection as ``((ix0, ix1), (iy0, iy1))`` inclusive index
        bounds into the stored axes, or None if there's no selection.
        Bounds are clipped to the data and always span at least one pixel,
        so a box dragged partly outside the image still yields a usable
        region rather than an empty sum."""
        if self.selection_roi is None or self._xarray is None:
            return None
        pos = self.selection_roi.pos()
        size = self.selection_roi.size()
        xlo, xhi = sorted([pos[0], pos[0] + size[0]])
        ylo, yhi = sorted([pos[1], pos[1] + size[1]])

        def bounds(axis, lo, hi):
            i0 = int(np.clip(np.searchsorted(axis, lo, side="left"), 0, len(axis) - 1))
            i1 = int(np.clip(np.searchsorted(axis, hi, side="right") - 1, 0, len(axis) - 1))
            if i1 < i0:
                i0, i1 = min(i0, i1), max(i0, i1)
            return i0, i1

        ascending_x = len(self._xarray) < 2 or self._xarray[1] >= self._xarray[0]
        ascending_y = len(self._yarray) < 2 or self._yarray[1] >= self._yarray[0]
        xr = bounds(self._xarray if ascending_x else self._xarray[::-1], xlo, xhi)
        yr = bounds(self._yarray if ascending_y else self._yarray[::-1], ylo, yhi)
        if not ascending_x:
            xr = (len(self._xarray) - 1 - xr[1], len(self._xarray) - 1 - xr[0])
        if not ascending_y:
            yr = (len(self._yarray) - 1 - yr[1], len(self._yarray) - 1 - yr[0])
        return xr, yr

    def selection_summary(self):
        """Human-readable description of the current selection, for the
        status bar."""
        ranges = self.selection_index_ranges()
        if ranges is None:
            return "no selection"
        (ix0, ix1), (iy0, iy1) = ranges
        return (f"x[{self._xarray[ix0]:.4g}..{self._xarray[ix1]:.4g}] "
                f"y[{self._yarray[iy0]:.4g}..{self._yarray[iy1]:.4g}] "
                f"({ix1 - ix0 + 1}x{iy1 - iy0 + 1} px)")


class SpatialImageView(_InteractiveImageBase):
    """Spatial overview (x, y) map for spem_4d/spem_1d. The readout cursor
    (right-click -> Readout cursor; the spatial-scan window turns it on)
    picks the pixel whose spectrum is shown: :attr:`pixelChanged` reports
    it, once per pixel, as ``(row, col)`` of the drawn image."""

    pixelChanged = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent, name="SpatialImageView")
        # Both axes are the same physical length unit here, so 1:1 is the
        # honest default -- a stretched spatial map misrepresents the shape
        # of whatever is on the sample.
        self.view.setAspectLocked(True, ratio=1.0)
        self._image2d = None
        self._last_pixel = None
        #: where the cursor was when it was last switched off, so switching
        #: it on again does not jump the spectrum to the middle of the map
        self._remembered_readout = None
        self.readoutMoved.connect(self._on_readout_moved)

    def set_data(self, array2d: np.ndarray, xarray: np.ndarray, yarray: np.ndarray,
                 reset_cursor: bool = True):
        """``array2d`` is (row, col) i.e. (len(yarray), len(xarray))."""
        self._store_axes(xarray, yarray)
        self._image2d = array2d
        self._value_lookup = lambda ix, iy: self._image2d[iy, ix]
        self._render(auto_range=True)
        if reset_cursor and self.readout_cursor is not None:
            self.readout_cursor.setPos(float(self._xarray[len(self._xarray) // 2]),
                                       float(self._yarray[len(self._yarray) // 2]))
        self.refresh_readout_text()

    def set_readout_cursor_visible(self, visible: bool):
        if not visible and self.readout_cursor is not None:
            self._remembered_readout = self.readout_position()
        super().set_readout_cursor_visible(visible)

    def _build_readout_cursor(self):
        super()._build_readout_cursor()
        remembered = self._remembered_readout
        if self.readout_cursor is not None and remembered is not None:
            (x0, x1), (y0, y1) = self.axis_bounds(0), self.axis_bounds(1)
            if x0 <= remembered[0] <= x1 and y0 <= remembered[1] <= y1:
                self.readout_cursor.setPos(*remembered)

    def cursor_position(self):
        """The cursor's (x, y), or where it was last, or None."""
        return self.readout_position() or self._remembered_readout

    def set_cursor_position(self, x: float, y: float):
        """Put the cursor at (x, y) -- remembered for later while it is off."""
        if self.readout_cursor is not None:
            self.readout_cursor.setPos(float(x), float(y))
        else:
            self._remembered_readout = (float(x), float(y))

    def _render(self, auto_range=False):
        # _image2d is (row, col) = (y, x), so the display factors come back
        # in that order too.
        image = _drawable(self._for_display(self._image2d))
        fy, fx = self._display_factors
        self.setImage(image,
                      pos=self._image_origin(),
                      scale=(self._step(self._xarray) / fx,
                             self._step(self._yarray) / fy),
                      autoRange=False, autoLevels=self._levels is None)
        self._reapply_levels()
        if auto_range:
            self.fit_to_data()

    def redraw(self):
        if self._image2d is not None and self._xarray is not None:
            self._render()

    def export_arrays(self):
        if self._image2d is None or self._xarray is None:
            return None
        # stored (row, col) = (y, x); exports are (x, y) throughout
        return np.asarray(self._image2d).T, self._xarray, self._yarray

    def _on_readout_moved(self, ix: int, iy: int):
        if (iy, ix) == self._last_pixel:
            return
        self._last_pixel = (iy, ix)
        self.pixelChanged.emit(iy, ix)


class FrameImageView(_InteractiveImageBase):
    """2D frame display (E vs k, constant-E map, ...). Aspect starts
    unlocked, because the two axes usually carry unrelated physical units
    (eV vs degrees) where an equal on-screen scale would just squash the
    image; the panel's ratio controls can lock it when that does make
    sense (e.g. a constant-E map, whose axes are both degrees)."""

    def __init__(self, parent=None):
        super().__init__(parent, name="FrameImageView")
        self.view.setAspectLocked(False)
        self._last_frame = None

    def set_frame(self, frame: np.ndarray, x_axis: np.ndarray, y_axis: np.ndarray):
        """``frame`` has shape (len(x_axis), len(y_axis)) and is displayed
        with x_axis horizontal, y_axis vertical (transposed for row-major
        rendering). ``last_frame`` keeps the *raw* array, so smoothing stays
        a display effect and exports write unsmoothed data.

        A lazy frame (a cut opened straight from its file) is read here, once:
        kept lazy, every redraw, level sync and EDC/MDC under the moving
        cursor read it from the file again."""
        if not isinstance(frame, np.ndarray):
            frame = np.asarray(frame)
        self._last_frame = frame
        self._store_axes(x_axis, y_axis)
        self._value_lookup = lambda ix, iy: self._last_frame[ix, iy]
        self._render(auto_range=True)
        # The cursor stays put; what is under it has changed.
        self.refresh_readout_text()

    def _render(self, auto_range=False):
        # last_frame is (x, y); it is transposed for row-major drawing, so
        # the first display factor is the x one.
        image = _drawable(self._for_display(self._last_frame))
        fx, fy = self._display_factors
        self.setImage(image.T,
                      pos=self._image_origin(),
                      scale=(self._step(self._xarray) / fx,
                             self._step(self._yarray) / fy),
                      autoRange=False, autoLevels=self._levels is None)
        self._reapply_levels()
        if auto_range:
            self.fit_to_data()

    def redraw(self):
        if self._last_frame is not None and self._xarray is not None:
            self._render()

    @property
    def last_frame(self):
        return self._last_frame

    def export_arrays(self):
        if self._last_frame is None or self._xarray is None:
            return None
        return np.asarray(self._last_frame), self._xarray, self._yarray

from arpes_viewer.ui.viewers.controls import (  # noqa: E402
    draw_zone, _pin_axis_geometry, LevelBar, CurveReadout, _curve_payload,
    separator, section_label, scroll_strip, ViewOptionsBar, _is_energy_label,
    ImagePanel, DragBox, _SliceControl, FrameWindow, KCubeExplorer,
)
