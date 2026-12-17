"""Composite viewer panels, level bars, readouts, and cube explorers extracted from ui.viewers.widgets."""
from __future__ import annotations

import os
import weakref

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

from arpes_viewer.loader.cubecache import widen
from arpes_viewer.tools.output import colormaps, export
from arpes_viewer.tools.output.colormaps import COLORMAP_NAMES
from arpes_viewer.ui.viewers.plot_tools import draw_guides, guides_of, plot_tools_button
from arpes_viewer.ui.viewers.data_model import (
    NxsData, MemoryData, KMapData, measured_sum, spatial_profile,
)
from arpes_viewer.ui.viewers.export_dialog import ExportDialog, render_framed
from arpes_viewer.ui.viewers.widgets import (
    DEFAULT_COLORMAP, RED_PEN, EDC_COLOR, MDC_COLOR, AXIS_COLORS, BAND_ALPHA,
    ROI_PEN, ROI_HOVER_PEN, ROI_HANDLE_PEN, ROI_HANDLE_HOVER_PEN,
    ROI_HANDLE_SIZE, CURSOR_LABEL_OPTS, _rgba, apply_colormap, plain_image_view,
    show_frame, fit_frame_view, strip_stock_menu, _menu_action, add_button,
    ButtonRow, AspectBox, disable_data_drag, home_rect, bound_wheel_zoom,
    strip_mouse_mode, interp_factor, upsample2d, smooth2d,
    _InteractiveImageBase, SpatialImageView, FrameImageView,
)



def draw_zone(rgba, state, *, x_range, y_range, invert_x=False,
              invert_y=False, scale: float = 1.0) -> np.ndarray:
    """``rgba`` (the inside of a panel's frame, as exported) with the
    Brillouin zone ``state`` (``bz_overlay_state``) drawn on it, as on
    screen; ``scale`` multiplies line widths and text sizes."""
    rgba = np.ascontiguousarray(np.asarray(rgba, dtype=np.uint8))
    if not state:
        return rgba
    height, width = rgba.shape[:2]
    image = QImage(rgba.data, width, height, width * 4,
                   QImage.Format_RGBA8888).copy()
    x0, x1 = float(min(x_range)), float(max(x_range))
    y0, y1 = float(min(y_range)), float(max(y_range))

    def point(x, y):
        fx = (x - x0) / (x1 - x0) if x1 != x0 else 0.0
        fy = (y - y0) / (y1 - y0) if y1 != y0 else 0.0
        return ((1 - fx if invert_x else fx) * width,
                (fy if invert_y else 1 - fy) * height)

    from PyQt5.QtCore import QPointF
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    for layer in (state.get("layers") or {}).values():
        pen = QPen(QColor(layer.get("color", "#39c2ff")))
        pen.setWidthF(float(layer.get("width", 1.4)) * scale)
        painter.setPen(pen)
        from arpes_viewer.tools.crystal.bz2d import unique_edges
        for (x0, y0), (x1, y1) in unique_edges(layer["polygons"]):
            painter.drawLine(QPointF(*point(x0, y0)), QPointF(*point(x1, y1)))
    color = QColor(state.get("label_color", "#ffd166"))
    font = QFont("Helvetica")
    font.setPixelSize(max(6, int(round(11 * scale))))
    painter.setFont(font)
    for text, x, y in state.get("labels") or []:
        px, py = point(float(x), float(y))
        painter.setPen(QPen(QColor("#111111")))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(px, py), 3.0 * scale, 3.0 * scale)
        painter.setPen(color)
        painter.drawText(QPointF(px + 4 * scale, py - 4 * scale), str(text))
    painter.end()
    out = image.convertToFormat(QImage.Format_RGBA8888)
    ptr = out.constBits()
    ptr.setsize(out.sizeInBytes() if hasattr(out, "sizeInBytes")
                else out.byteCount())
    return np.frombuffer(ptr, dtype=np.uint8).reshape(
        height, out.bytesPerLine() // 4, 4)[:, :width].copy()


def _pin_axis_geometry(image_view, curve_readout, left_width: int = 62,
                       bottom_height: int = 30) -> None:
    """Give the image and its two curve panels identical axis extents.

    Linking the views (``setXLink``/``setYLink``) makes the *data* ranges
    match, but the panels only line up on screen if their plot areas start
    at the same pixel -- which means the left axes (image and MDC) and the
    bottom axes (image and EDC) must be exactly as wide/tall as each other.
    pyqtgraph sizes axes to their tick labels, so without pinning them the
    columns drift apart whenever the numbers change length.
    """
    image_view.view.getAxis("left").setWidth(left_width)
    image_view.view.getAxis("bottom").setHeight(bottom_height)
    curve_readout.mdc_plot.getPlotItem().getAxis("left").setWidth(left_width)
    curve_readout.edc_plot.getPlotItem().getAxis("bottom").setHeight(bottom_height)


class LevelBar(QWidget):
    """A slim two-handle min/max bar for the image's colour scaling, sitting
    above the image.

    This replaces pyqtgraph's HistogramLUTWidget, which drew the whole
    intensity distribution and a vertical gradient strip down the side of
    every panel -- a lot of screen space for what is normally a two-number
    decision. Here the distribution is drawn *inside* the bar itself, behind
    the two handles, so it costs no extra height.

    The distribution is worth having because choosing levels blind is
    guesswork: ARPES intensities are heavily skewed, a handful of hot pixels
    can hold the top of the scale ten times above everything else, and the
    only way to see that is to look at where the counts actually are. It is
    drawn on a square-root vertical scale, since on a linear one the
    background peak is the only thing visible and the interesting tail is a
    flat line. The **Clip** button snaps the handles to a percentile pair,
    which is the same judgement made numerically.
    """

    levelsChanged = pyqtSignal(float, float)
    gammaChanged = pyqtSignal(float)
    logChanged = pyqtSignal(bool)
    symChanged = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lo = 0.0
        self._hi = 1.0
        self._syncing = False
        self._sample = None         # the values behind the drawn histogram

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        layout.addWidget(QLabel("Levels"))
        self.min_label = QLabel("-")
        self.min_label.setMinimumWidth(70)
        self.min_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(self.min_label)

        self.bar = pg.PlotWidget()
        self.bar.setFixedHeight(28)
        self.bar.setMenuEnabled(False)
        self.bar.hideAxis("left")
        self.bar.hideAxis("bottom")
        self.bar.setMouseEnabled(x=False, y=False)
        self.bar.getPlotItem().hideButtons()
        self.bar.setYRange(0, 1, padding=0)
        layout.addWidget(self.bar, stretch=1)

        #: the intensity distribution, drawn behind the handles
        self.histogram = pg.PlotCurveItem(
            pen=pg.mkPen("#9aa5ab", width=1), brush=pg.mkBrush(154, 165, 171, 110),
            fillLevel=0.0)
        self.histogram.setZValue(-10)
        self.bar.addItem(self.histogram)

        self.max_label = QLabel("-")
        self.max_label.setMinimumWidth(70)
        layout.addWidget(self.max_label)

        self.clip_button = QPushButton("Clip")
        self.clip_button.setMaximumWidth(46)
        self.clip_button.setToolTip(
            "Put the handles at the 1st and 99th percentile of the counts, "
            "which throws away the hot pixels that otherwise hold the whole "
            "top of the scale. Right-click for other pairs.")
        self.clip_button.clicked.connect(lambda: self.clip_percentiles(1.0, 99.0))
        self.clip_button.setContextMenuPolicy(Qt.CustomContextMenu)
        self.clip_button.customContextMenuRequested.connect(self._clip_menu)
        layout.addWidget(self.clip_button)

        # The same two numbers as a percentage of the data's own range:
        # "show me the bottom 40%" is a setting that carries from one scan to the next, where an absolute
        # count does not.
        layout.addWidget(separator())
        self.min_pct = QDoubleSpinBox()
        self.max_pct = QDoubleSpinBox()
        for box, label, value, tip in (
                (self.min_pct, "Min%", 0.0, "Lower end of the colour scale, as a "
                 "percentage of this image's range."),
                (self.max_pct, "Max%", 100.0, "Upper end of the colour scale, as a "
                 "percentage of this image's range.")):
            layout.addWidget(QLabel(label))
            box.setRange(0.0, 100.0)
            box.setDecimals(2)
            box.setValue(value)
            box.setKeyboardTracking(False)
            box.setButtonSymbols(QDoubleSpinBox.NoButtons)
            box.setMaximumWidth(66)
            box.setToolTip(tip)
            box.editingFinished.connect(self._on_percent_typed)
            layout.addWidget(box)

        layout.addWidget(separator())
        layout.addWidget(QLabel("Gamma"))
        self.gamma_box = QDoubleSpinBox()
        self.gamma_box.setRange(0.05, 5.0)
        self.gamma_box.setSingleStep(0.1)
        self.gamma_box.setDecimals(2)
        self.gamma_box.setValue(1.0)
        self.gamma_box.setKeyboardTracking(False)
        self.gamma_box.setMaximumWidth(64)
        self.gamma_box.setToolTip(
            "Intensity exponent inside the colour window: below 1 lifts weak "
            "features out of the background, above 1 suppresses them. "
            "Display only -- exported data stays raw.")
        self.gamma_box.valueChanged.connect(self.gammaChanged.emit)
        layout.addWidget(self.gamma_box)

        self.log_box = QCheckBox("Log")
        self.log_box.setToolTip(
            "Logarithmic (log10) intensity display scale. Display only.")
        self.log_box.toggled.connect(self.logChanged.emit)
        layout.addWidget(self.log_box)

        self.sym_box = QCheckBox("Sym")
        self.sym_box.setToolTip(
            "Lock colour scale symmetrically around zero (-M .. +M), ideal "
            "for 2nd derivatives, curvature, and spin asymmetry.")
        self.sym_box.toggled.connect(self._on_sym_toggled)
        layout.addWidget(self.sym_box)

        self.region = pg.LinearRegionItem(values=(0.0, 1.0), orientation="vertical",
                                           brush=pg.mkBrush(13, 115, 119, 60),
                                           hoverBrush=pg.mkBrush(13, 115, 119, 100))
        for line in self.region.lines:
            line.setPen(pg.mkPen("#0d7377", width=3))
            line.setHoverPen(pg.mkPen("#bd4921", width=4))
        self.bar.addItem(self.region)
        self.region.sigRegionChanged.connect(self._on_region_changed)

    def set_data_range(self, lo: float, hi: float, keep_levels: bool = False):
        """Point the bar at a new image's value range. Unless ``keep_levels``,
        the handles reset to the full range (which is what autoLevels just
        did to the image)."""
        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
            lo, hi = 0.0, 1.0
        self._lo, self._hi = float(lo), float(hi)
        self.bar.setXRange(self._lo, self._hi, padding=0)
        self.region.setBounds((self._lo, self._hi))
        if not keep_levels:
            self.region.blockSignals(True)
            self.region.setRegion((self._lo, self._hi))
            self.region.blockSignals(False)
        self._update_labels()

    def set_histogram(self, values, bins: int = 256):
        """Draw the intensity distribution of the current image in the bar.

        The vertical scale is the square root of the counts per bin,
        normalised: on a linear scale an ARPES image is one spike at the
        background level and nothing else visible, and the part that decides
        the levels is the tail.
        """
        values = np.asarray(values, dtype=float).ravel()
        values = values[np.isfinite(values)]
        if values.size < 2 or self._hi <= self._lo:
            self.histogram.setData(x=np.array([]), y=np.array([]))
            self._sample = None
            return
        # Keep the values themselves (subsampled if there are a lot of them)
        # rather than reading percentiles back off the drawn bins. An ARPES
        # image spans four decades, so 256 bins put the entire background
        # peak -- most of the pixels -- inside bin zero, and every percentile
        # below about 98% then comes back as the same number.
        self._sample = (values if values.size <= 400_000
                        else values[::int(np.ceil(values.size / 400_000))])
        counts, edges = np.histogram(values, bins=int(bins),
                                     range=(self._lo, self._hi))
        height = np.sqrt(counts.astype(float))
        top = float(height.max()) or 1.0
        centres = (edges[:-1] + edges[1:]) / 2.0
        # 0.9 rather than 1.0 so the tallest bin does not touch the handles
        # and make them hard to grab.
        self.histogram.setData(x=centres, y=0.9 * height / top)

    def clip_percentiles(self, low: float, high: float):
        """Move the handles to a percentile pair of the image's values.
        0%–100% is no clipping at all: the whole bar, which lets the window
        follow each new image's range again."""
        if low <= 0.0 and high >= 100.0:
            self.region.setRegion((self._lo, self._hi))
            return
        sample = getattr(self, "_sample", None)
        if sample is None or sample.size < 2:
            return
        lo, hi = (float(v) for v in np.percentile(sample, [low, high]))
        if hi <= lo:
            lo, hi = self._lo, self._hi
        self.region.setRegion((lo, hi))

    def _clip_menu(self, position):
        menu = QMenu(self.clip_button)
        pairs = [(0.5, 99.5), (1.0, 99.0), (2.0, 98.0), (5.0, 95.0), (0.0, 100.0)]
        actions = {menu.addAction(f"{lo:g}% – {hi:g}%"): (lo, hi)
                   for lo, hi in pairs}
        chosen = menu.exec_(self.clip_button.mapToGlobal(position))
        if chosen in actions:
            self.clip_percentiles(*actions[chosen])

    def levels(self):
        lo, hi = self.region.getRegion()
        return float(lo), float(hi)

    def set_levels(self, lo: float, hi: float):
        """Put the handles at (lo, hi) without emitting levelsChanged."""
        self.region.blockSignals(True)
        self.region.setRegion((float(lo), float(hi)))
        self.region.blockSignals(False)
        self._update_labels()

    def spans_full_range(self, lo: float, hi: float) -> bool:
        """Whether (lo, hi) is the bar's whole range, i.e. no clipping."""
        tol = 1e-6 * (self._hi - self._lo)
        return lo <= self._lo + tol and hi >= self._hi - tol

    def _on_sym_toggled(self, checked: bool):
        self.symChanged.emit(bool(checked))
        if checked:
            lo, hi = self.levels()
            mag = max(abs(lo), abs(hi))
            if mag > 0:
                if self._lo > -mag or self._hi < mag:
                    self._lo = min(self._lo, -mag)
                    self._hi = max(self._hi, mag)
                    self.bar.setXRange(self._lo, self._hi, padding=0)
                    self.region.setBounds((self._lo, self._hi))
                self.region.setRegion((-mag, mag))

    def _on_region_changed(self):
        if self.sym_box.isChecked() and not self._syncing:
            lo, hi = self.levels()
            mag = max(abs(lo), abs(hi))
            if mag > 0 and (abs(lo + mag) > 1e-9 * mag or abs(hi - mag) > 1e-9 * mag):
                self._syncing = True
                try:
                    self.region.blockSignals(True)
                    self.region.setRegion((-mag, mag))
                    self.region.blockSignals(False)
                finally:
                    self._syncing = False
        self._update_labels()
        lo, hi = self.levels()
        if hi > lo:
            self.levelsChanged.emit(lo, hi)

    # -- percentages ------------------------------------------------------
    def _to_percent(self, value: float) -> float:
        span = self._hi - self._lo
        if span <= 0:
            return 0.0
        return float(np.clip(100.0 * (value - self._lo) / span, 0.0, 100.0))

    def _from_percent(self, pct: float) -> float:
        return self._lo + (self._hi - self._lo) * float(pct) / 100.0

    def _on_percent_typed(self):
        if self._syncing:
            return
        lo = self._from_percent(self.min_pct.value())
        hi = self._from_percent(self.max_pct.value())
        if hi <= lo:                    # an inverted window has no meaning
            self._update_labels()
            return
        self.region.setRegion((lo, hi))

    def gamma(self) -> float:
        return float(self.gamma_box.value())

    def _update_labels(self):
        lo, hi = self.levels()
        self.min_label.setText(f"{lo:.4g}")
        self.max_label.setText(f"{hi:.4g}")
        self._syncing = True
        try:
            self.min_pct.setValue(self._to_percent(lo))
            self.max_pct.setValue(self._to_percent(hi))
        finally:
            self._syncing = False


class CurveReadout(QObject):
    """The EDC/MDC pair that goes with the readout cursor on an E-vs-k panel.

    - **EDC** (energy distribution curve): counts vs the vertical axis,
      summed over a window of the horizontal axis centred on the cursor.
      Drawn to the **right** of the image with counts horizontal and energy
      vertical, its energy axis linked to the image's, so features line up
      across the two panels.
    - **MDC** (momentum distribution curve): counts vs the horizontal axis,
      summed over a window of the vertical axis centred on the cursor. Drawn
      **below** the image, angle axis linked to the image's.

    This is a plain QObject, not a widget: the two plots and the width boxes
    are separate widgets that the owning :class:`ImagePanel` places into its
    grid, which is what makes the shared-axis alignment possible.

    Each curve has its own "+/-" half-width in physical units (degrees, eV
    -- whatever the axis carries); 0 means a single row/column, which is the
    plain single-coordinate readout. Integrating over a window is the usual
    way to get a usable curve out of a noisy single-pixel line.

    The names are literal only when the vertical axis really is energy; on
    other axis pairs the titles fall back to generic profiles.

    **EDC → list / MDC → list** put the curve on screen in the launcher's
    list as a one-dimensional dataset, to open in the curve viewer, fit, or
    save. :attr:`curveToList` carries it out as a plain dict; the window
    that owns the panel turns it into a dataset, since it knows the source.
    """

    #: ``{"which": "edc"|"mdc", "x", "y", "x_label", "position",
    #: "position_label", "half_width", "n_summed"}``
    curveToList = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = None          # (x, y) ordered, raw
        self._xarray = None
        self._yarray = None
        self._ix = self._iy = 0
        self._x_label = "x"
        self._y_label = "y"

        # -- EDC: counts (horizontal) vs energy (vertical), right of image --
        self.edc_plot = pg.PlotWidget()
        self.edc_plot.setMinimumWidth(90)
        self.edc_plot.showGrid(x=True, y=True, alpha=0.25)
        self.edc_plot.hideAxis("left")          # energy is already on the image
        strip_stock_menu(self.edc_plot.getPlotItem())
        self.edc_curve = self.edc_plot.plot(pen=pg.mkPen(EDC_COLOR, width=2))

        # -- MDC: angle (horizontal) vs counts (vertical), below image --
        self.mdc_plot = pg.PlotWidget()
        self.mdc_plot.setMinimumHeight(90)
        self.mdc_plot.showGrid(x=True, y=True, alpha=0.25)
        self.mdc_plot.hideAxis("bottom")        # angle is already on the image
        strip_stock_menu(self.mdc_plot.getPlotItem())
        self.mdc_curve = self.mdc_plot.plot(pen=pg.mkPen(MDC_COLOR, width=2))

        # -- the two +/- width boxes, placed in the panel's options row --
        self.controls = QWidget()
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("EDC +/-"))
        self.edc_width = QDoubleSpinBox()
        self.edc_width.setDecimals(3)
        self.edc_width.setRange(0.0, 1e6)
        self.edc_width.setSingleStep(0.1)
        self.edc_width.setMaximumWidth(80)
        self.edc_width.setToolTip(
            "Half-width on the horizontal axis to sum the EDC over "
            "(0 = a single column under the cursor).")
        row.addWidget(self.edc_width)
        row.addWidget(QLabel("MDC +/-"))
        self.mdc_width = QDoubleSpinBox()
        self.mdc_width.setDecimals(3)
        self.mdc_width.setRange(0.0, 1e6)
        self.mdc_width.setSingleStep(0.1)
        self.mdc_width.setMaximumWidth(80)
        self.mdc_width.setToolTip(
            "Half-width on the vertical axis to sum the MDC over "
            "(0 = a single row under the cursor).")
        row.addWidget(self.mdc_width)
        # The positions are reported here rather than as plot titles: a title
        # adds height to the top of the EDC only, which would push its plot
        # area 30 px below the image's and break the shared-axis alignment.
        self.info_label = QLabel("-")
        row.addWidget(self.info_label)
        self.edc_button = QPushButton("EDC → list")
        self.edc_button.setToolTip(
            "Put this EDC (summed over its ± window) in the main list as a "
            "curve of its own: open, fit, or save it from there.")
        self.edc_button.clicked.connect(lambda: self.export_curve("edc"))
        self.mdc_button = QPushButton("MDC → list")
        self.mdc_button.setToolTip(
            "Put this MDC (summed over its ± window) in the main list as a "
            "curve of its own.")
        self.mdc_button.clicked.connect(lambda: self.export_curve("mdc"))
        row.addWidget(self.edc_button)
        row.addWidget(self.mdc_button)
        row.addStretch(1)

        self.edc_width.valueChanged.connect(self.refresh)
        self.mdc_width.valueChanged.connect(self.refresh)

    def set_colors(self, edc_color: str, mdc_color: str):
        """The EDC in the colour of the vertical cursor line that feeds it,
        the MDC in the horizontal line's."""
        self.edc_curve.setPen(pg.mkPen(edc_color, width=2))
        self.mdc_curve.setPen(pg.mkPen(mdc_color, width=2))

    def widgets(self):
        """Everything that shows and hides with the readout cursor."""
        return (self.edc_plot, self.mdc_plot, self.controls)

    def link_to(self, image_view):
        """Share axes with the image: the EDC's vertical axis follows the
        image's vertical axis and the MDC's horizontal axis follows the
        image's horizontal one, so panning or zooming the image keeps all
        three aligned."""
        plot_item = image_view.view
        self.edc_plot.getPlotItem().setYLink(plot_item)
        self.mdc_plot.getPlotItem().setXLink(plot_item)

    def set_source(self, frame, xarray, yarray, x_label="x", y_label="y"):
        """Point the curves at a frame. ``frame`` is (x, y) ordered, the same
        convention ``FrameImageView.set_frame`` uses."""
        self._frame = None if frame is None else np.asarray(frame)
        self._xarray = None if xarray is None else np.asarray(xarray)
        self._yarray = None if yarray is None else np.asarray(yarray)
        self._x_label, self._y_label = x_label or "x", y_label or "y"
        self.edc_plot.setLabel("bottom", "counts")
        self.mdc_plot.setLabel("left", "counts")
        self.refresh()

    def set_cursor(self, ix: int, iy: int):
        self._ix, self._iy = int(ix), int(iy)
        self.refresh()

    def export_curve(self, which: str):
        """Send the EDC (``"edc"``) or MDC (``"mdc"``) now on screen out
        through :attr:`curveToList`. Returns the payload, or None if there
        is no curve yet."""
        payload = _curve_payload(self, which)
        if payload is not None:
            self.curveToList.emit(payload)
        return payload

    @staticmethod
    def _window(axis, centre_idx, half_width):
        """Indices within +/- half_width (axis units) of axis[centre_idx]."""
        centre_idx = int(np.clip(centre_idx, 0, len(axis) - 1))
        if half_width <= 0:
            return np.array([centre_idx])
        centre = axis[centre_idx]
        idxs = np.nonzero((axis >= centre - half_width) & (axis <= centre + half_width))[0]
        return idxs if idxs.size else np.array([centre_idx])

    def refresh(self, *_):
        if self._frame is None or self._xarray is None or self._yarray is None:
            self.edc_curve.setData([], [])
            self.mdc_curve.setData([], [])
            return
        xi = int(np.clip(self._ix, 0, self._frame.shape[0] - 1))
        yi = int(np.clip(self._iy, 0, self._frame.shape[1] - 1))
        energy_like = _is_energy_label(self._y_label)

        xw = self._window(self._xarray, xi, self.edc_width.value())
        edc = np.nansum(self._frame[xw, :], axis=0)
        # counts horizontal, energy vertical -- the axes are swapped relative
        # to the MDC so this panel can sit beside the image and share its
        # vertical axis.
        self.edc_curve.setData(np.asarray(edc, dtype=float),
                               np.asarray(self._yarray, dtype=float))

        yw = self._window(self._yarray, yi, self.mdc_width.value())
        mdc = np.nansum(self._frame[:, yw], axis=1)
        self.mdc_curve.setData(np.asarray(self._xarray, dtype=float),
                               np.asarray(mdc, dtype=float))

        edc_name = "EDC" if energy_like else "profile"
        mdc_name = "MDC" if energy_like else "profile"
        self.edc_button.setText(f"{edc_name} → list")
        self.mdc_button.setText(f"{mdc_name} → list")
        self.info_label.setText(
            f"{edc_name} @ {self._xarray[xi]:.4g} ({len(xw)} pt{'s' if len(xw) > 1 else ''})"
            f"   |   {mdc_name} @ {self._yarray[yi]:.4g} ({len(yw)} pt{'s' if len(yw) > 1 else ''})")


def _curve_payload(readout: "CurveReadout", which: str):
    frame, xs, ys = readout._frame, readout._xarray, readout._yarray
    if frame is None or xs is None or ys is None:
        return None
    xi = int(np.clip(readout._ix, 0, frame.shape[0] - 1))
    yi = int(np.clip(readout._iy, 0, frame.shape[1] - 1))
    if which == "edc":
        window = readout._window(xs, xi, readout.edc_width.value())
        return {"which": "edc", "x": np.asarray(ys, dtype=float).copy(),
                "y": np.nansum(np.asarray(frame, dtype=float)[window, :], axis=0),
                "x_label": readout._y_label, "position": float(xs[xi]),
                "position_label": readout._x_label,
                "half_width": float(readout.edc_width.value()),
                "n_summed": int(len(window))}
    window = readout._window(ys, yi, readout.mdc_width.value())
    return {"which": "mdc", "x": np.asarray(xs, dtype=float).copy(),
            "y": np.nansum(np.asarray(frame, dtype=float)[:, window], axis=1),
            "x_label": readout._x_label, "position": float(ys[yi]),
            "position_label": readout._y_label,
            "half_width": float(readout.mdc_width.value()),
            "n_summed": int(len(window))}



def separator() -> QFrame:
    """A thin vertical rule, for grouping a row of controls into blocks that
    read as blocks instead of one long undifferentiated strip."""
    line = QFrame()
    line.setFrameShape(QFrame.VLine)
    line.setFrameShadow(QFrame.Sunken)
    line.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
    return line


def section_label(text: str) -> QLabel:
    """A small bold caption naming a block of controls."""
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def scroll_strip(widget: QWidget) -> QWidget:
    """Wrap a row of controls so a narrow window can still show it.

    A control row has a hard minimum width (the sum of its widgets), and a
    window can never be narrower than that. Several windows here size
    themselves to their data's aspect ratio and can legitimately want to be
    narrow, so the row goes in a fixed-height scroll area instead: it looks
    like an ordinary row whenever there is room, and grows a small
    horizontal scrollbar when there is not, rather than forcing the whole
    window wide.
    """
    area = QScrollArea()
    area.setWidget(widget)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    area.setFixedHeight(widget.sizeHint().height() + 14)
    area.setMinimumWidth(0)
    area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return area


class ViewOptionsBar(QWidget):
    """The axis / grid / alpha controls, as a visible row under the window's
    colormap rather than entries in the right-click menu.

    It replaces pyqtgraph's stock "X axis"/"Y axis" submenus and its "Plot
    Options" menu, keeping only what means something here:

    - per-axis **min/max** boxes (type a range, press Enter) and **Auto**,
      which is this app's tight fit to the data, not pyqtgraph's padded
      auto-range;
    - per-axis **Invert**;
    - **Grid**, which applies to every panel in the window (like the colormap
      above it), since it is how the window is drawn rather than where one
      panel is looking. Intensity scaling (Min%/Max%/Gamma) lives with each
      panel's own level bar instead, where the numbers it works in are.

    Dropped with the menus: "visible data only" and "auto pan only" (both
    only matter for live-updating curves), axis linking (these panels have
    different axes, so linking them is never right), and the mouse-enabled
    switch -- dragging is now always on.

    A window with more than one panel gets a panel chooser in front of the
    axis boxes; with a single panel there is nothing to choose and the
    chooser stays hidden.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.panels = []
        self._syncing = False

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        row.addWidget(section_label("View"))
        self.panel_combo = QComboBox()
        self.panel_combo.setToolTip("Which panel the axis boxes act on.")
        self.panel_combo.currentIndexChanged.connect(lambda *_: self.sync_from_view())
        self.panel_combo.setVisible(False)
        row.addWidget(self.panel_combo)

        self.axis_boxes = []      # [(min, max), ...] per axis
        self.auto_boxes = []
        self.invert_boxes = []
        for axis, name in enumerate(("X", "Y")):
            row.addWidget(separator())
            row.addWidget(QLabel(f"{name}:"))
            spins = []
            for which in ("min", "max"):
                spin = QDoubleSpinBox()
                spin.setDecimals(4)
                spin.setRange(-1e9, 1e9)
                spin.setMaximumWidth(72)
                spin.setKeyboardTracking(False)
                # No up/down arrows: nudging a view range one step at a time
                # is not how anyone uses these, and the arrows cost more width
                # than the digits do.
                spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
                spin.setToolTip(f"{name} axis {which}. Press Enter to apply.")
                spin.editingFinished.connect(
                    lambda axis=axis: self._apply_range(axis))
                row.addWidget(spin)
                spins.append(spin)
            self.axis_boxes.append(spins)

            auto = QCheckBox("Auto")
            auto.setChecked(True)
            auto.setToolTip("Keep this panel fitted tightly to its data. "
                            "Zooming or typing a range turns it off.")
            auto.toggled.connect(lambda on, axis=axis: self._apply_auto(on))
            row.addWidget(auto)
            self.auto_boxes.append(auto)

            invert = QCheckBox("Inv")
            invert.setToolTip(f"Reverse the {name} axis direction.")
            invert.toggled.connect(lambda on, axis=axis: self._apply_invert(axis, on))
            row.addWidget(invert)
            self.invert_boxes.append(invert)

        row.addWidget(separator())
        self.reset_button = QPushButton("Reset")
        self.reset_button.setToolTip("Fit the panel back to its data.")
        self.reset_button.clicked.connect(self._reset)
        row.addWidget(self.reset_button)

        row.addWidget(separator())
        self.grid_cb = QCheckBox("Grid")
        self.grid_cb.setToolTip("Draw a grid over every panel in this window.")
        self.grid_cb.toggled.connect(self._apply_grid)
        row.addWidget(self.grid_cb)

        row.addStretch(1)

    # -- binding ---------------------------------------------------------
    def bind(self, panels):
        """Point the bar at this window's panels. Called once the panels
        exist, which is after the toolbar is built."""
        self.panels = [p for p in panels if p is not None]
        self.panel_combo.blockSignals(True)
        self.panel_combo.clear()
        for panel in self.panels:
            self.panel_combo.addItem(panel.title_label.text())
        self.panel_combo.setCurrentIndex(0)
        self.panel_combo.blockSignals(False)
        self.panel_combo.setVisible(len(self.panels) > 1)
        for panel in self.panels:
            view = panel.view
            view.view_box.sigRangeChanged.connect(
                lambda *_, v=view: self._on_view_ranged(v))
            view.view_box.sigRangeChangedManually.connect(
                lambda *_, v=view: self._on_manual_range(v))
        self.sync_from_view()

    def current_view(self):
        if not self.panels:
            return None
        index = max(0, min(self.panel_combo.currentIndex(), len(self.panels) - 1))
        return self.panels[index].view

    # -- view -> boxes ---------------------------------------------------
    def sync_from_view(self):
        view = self.current_view()
        if view is None:
            return
        self._syncing = True
        try:
            for axis in range(2):
                lo, hi = view.axis_range(axis)
                for spin, value in zip(self.axis_boxes[axis], (lo, hi)):
                    spin.setValue(value)
                self.invert_boxes[axis].setChecked(view.axis_inverted(axis))
                self.auto_boxes[axis].setChecked(not view._user_ranged)
        finally:
            self._syncing = False

    def _on_view_ranged(self, view):
        if view is self.current_view() and not self._syncing:
            self._syncing = True
            try:
                for axis in range(2):
                    lo, hi = view.axis_range(axis)
                    for spin, value in zip(self.axis_boxes[axis], (lo, hi)):
                        spin.setValue(value)
            finally:
                self._syncing = False

    def _on_manual_range(self, view):
        """A drag or wheel zoom is a deliberate range, so Auto comes off --
        otherwise the next resize would silently undo what the user just
        did."""
        if view is self.current_view():
            self._syncing = True
            try:
                for box in self.auto_boxes:
                    box.setChecked(False)
            finally:
                self._syncing = False

    # -- boxes -> view ---------------------------------------------------
    def _apply_range(self, axis: int):
        view = self.current_view()
        if view is None or self._syncing:
            return
        lo = self.axis_boxes[axis][0].value()
        hi = self.axis_boxes[axis][1].value()
        current = view.axis_range(axis)
        # Leaving a box without changing it is not a request to fix the range,
        # so an unchanged value must not switch Auto off.
        if abs(lo - current[0]) < 1e-12 and abs(hi - current[1]) < 1e-12:
            return
        if view.set_axis_range(axis, lo, hi):
            self._syncing = True
            try:
                for box in self.auto_boxes:
                    box.setChecked(False)
            finally:
                self._syncing = False
        else:
            self.sync_from_view()

    def _apply_auto(self, on: bool):
        view = self.current_view()
        if view is None or self._syncing:
            return
        # The two axes cannot be fitted independently (an aspect lock ties
        # them together), so the pair moves as one.
        self._syncing = True
        try:
            for box in self.auto_boxes:
                box.setChecked(on)
        finally:
            self._syncing = False
        view.set_auto_range(on)
        self._on_view_ranged(view)

    def _apply_invert(self, axis: int, on: bool):
        view = self.current_view()
        if view is None or self._syncing:
            return
        view.set_axis_inverted(axis, on)
        if self.auto_boxes[axis].isChecked():
            view.fit_to_data()

    def _reset(self):
        view = self.current_view()
        if view is None:
            return
        view.fit_to_data()
        self._syncing = True
        try:
            for box in self.auto_boxes:
                box.setChecked(True)
        finally:
            self._syncing = False
        self._on_view_ranged(view)

    # -- whole-window options --------------------------------------------
    def _apply_grid(self, on: bool):
        for panel in self.panels:
            panel.view.set_grid(on)


def _is_energy_label(label: str) -> bool:
    """Whether an axis label denotes energy, so the curves can be called
    EDC/MDC rather than generic profiles."""
    return "eV" in (label or "") or "energy" in (label or "").lower()


class ImagePanel(QWidget):
    """An image view plus the controls that belong under it: a Smooth
    checkbox, the x/y ratio controls, and -- whenever a selection box is
    active -- the coordinates of its two draggable corners with a Refresh
    button.

    The coordinate boxes are two-way: they follow the rectangle while it is
    dragged, and typing values then pressing Refresh moves the rectangle
    there and re-runs the integration. That makes an exact region (e.g.
    x 110..120, y 110..120) reproducible, which dragging by eye is not.

    ``selectionApplied`` fires for the Refresh button. A panel whose box is
    a :class:`DragBox` (drawn by dragging, applied from the right-click
    menu) has this row off (:attr:`selection_row_enabled`).
    """

    selectionApplied = pyqtSignal()
    #: pixels the pictures beside and under the image take (see
    #: set_side_views): the side spectra, and the line spectra beyond them
    SIDE_SIZE = 170
    FAR_SIZE = 120
    #: ... and what they shrink to at most, on a panel too small for both
    STRIP_MIN = 50
    #: the share of the panel's width (height) the strips may take together
    STRIP_SHARE = 0.45
    #: an EDC or MDC to list (see :attr:`CurveReadout.curveToList`)
    curveToList = pyqtSignal(dict)

    def __init__(self, title: str, view: "_InteractiveImageBase",
                 equal_ratio_option: bool = False, curves: bool = False,
                 lock_ratio: bool = False, parent=None):
        super().__init__(parent)
        self.view = view
        view.setParent(self)
        # The panel's own title is what an export of it is called; the
        # window fills in the file name and the slice position around it.
        view.export_title = title

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(3)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        # -- min/max level bar, directly above the image --
        self.level_bar = LevelBar(self)
        # In a scroll strip: its numeric boxes must not become the panel's
        # (and so the window's) minimum width -- a contour window has to stay
        # free to open narrow, at its data's aspect.
        layout.addWidget(scroll_strip(self.level_bar))
        self.level_bar.levelsChanged.connect(self._on_levels_changed)
        self.level_bar.gammaChanged.connect(self.view.set_gamma)
        self.level_bar.logChanged.connect(self.view.set_log_scale)
        #: the min/max the user set, kept while the slice position moves
        #: (energy bar, cursor, ...); None follows each image's full range
        self._user_levels = None
        self._syncing_levels = False

        # -- image, with the EDC to its right and the MDC underneath --
        # A grid, not nested boxes: the curves have to share a cell edge with
        # the image for their linked axes to line up on screen.
        self.curves = CurveReadout(self) if curves else None
        if self.curves is not None:
            self.curves.curveToList.connect(self.curveToList.emit)
        # The image and its curves live in a widget of their own so that the
        # whole block can be reshaped as one: a locked ratio is enforced by
        # giving the plotting area the data's shape (see AspectBox), and on a
        # curves panel the image cannot be resized alone without unpinning it
        # from the EDC and MDC beside it. The layout divides the block in
        # fixed proportions, so resizing the block gets the image right.
        plot_cell = QWidget()
        plot_grid = QGridLayout(plot_cell)
        plot_grid.setContentsMargins(0, 0, 0, 0)
        plot_grid.setSpacing(2)
        plot_grid.addWidget(view, 0, 0)
        plot_grid.setColumnStretch(0, 4)
        plot_grid.setRowStretch(0, 4)
        self._plot_grid = plot_grid
        #: the two pictures a window may put beside and under the image
        #: (see :meth:`set_side_views`)
        self.side_views = ()
        #: whether the selection coordinates show under the image; a window
        #: whose box is a :class:`DragBox` turns this off
        self.selection_row_enabled = True
        if self.curves is not None:
            plot_grid.addWidget(self.curves.edc_plot, 0, 1)
            plot_grid.addWidget(self.curves.mdc_plot, 1, 0)
            # The side panels get a quarter of the space, so the image itself
            # stays the thing you are actually looking at.
            plot_grid.setColumnStretch(1, 1)
            plot_grid.setRowStretch(1, 1)
            self.curves.link_to(view)
            _pin_axis_geometry(view, self.curves)
        self.aspect_box = AspectBox(plot_cell, view, self)
        view.attach_aspect_box(self.aspect_box)
        layout.addWidget(self.aspect_box, stretch=1)

        # -- the readout cursor's position, typed (shown while it is on) --
        self._build_cursor_row(layout)

        # -- display options row --
        options = QHBoxLayout()
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(6)
        self.smooth_cb = QCheckBox("Smooth")
        self.smooth_cb.setToolTip(
            "Draw the image interpolated between data points instead of as one "
            "rectangle per point -- what a coarse deflector map needs to stop looking like a mosaic. "
            "Display only: exported data stays raw.")
        options.addWidget(self.smooth_cb)

        options.addWidget(QLabel("blur"))
        self.smooth_sigma = QDoubleSpinBox()
        self.smooth_sigma.setRange(0.0, 10.0)
        self.smooth_sigma.setSingleStep(0.2)
        self.smooth_sigma.setValue(0.0)
        self.smooth_sigma.setDecimals(1)
        self.smooth_sigma.setMaximumWidth(56)
        self.smooth_sigma.setToolTip(
            "Extra Gaussian blur on top of the interpolation, in data pixels. "
            "0 keeps every measured feature and only removes the blockiness; "
            "raise it to average down noise.")
        self.smooth_sigma.setEnabled(False)
        options.addWidget(self.smooth_sigma)

        if self.curves is not None:
            self.curves_separator = separator()
            options.addWidget(self.curves_separator)
            options.addWidget(self.curves.controls)
        options.addStretch(1)
        options.addWidget(separator())
        self.ratio_cb = QCheckBox("Equal ratio" if equal_ratio_option else "Lock x/y")
        self.ratio_cb.setToolTip(
            "Lock the on-screen x:y scale to the ratio on the right "
            "(1 = one x unit occupies the same space as one y unit). "
            "Unchecked, the image stretches to fill the panel.")
        options.addWidget(self.ratio_cb)

        self.ratio_spin = QDoubleSpinBox()
        self.ratio_spin.setRange(0.001, 1000.0)
        self.ratio_spin.setDecimals(3)
        self.ratio_spin.setSingleStep(0.1)
        self.ratio_spin.setValue(1.0)
        self.ratio_spin.setMaximumWidth(80)
        self.ratio_spin.setToolTip("x:y ratio applied when the lock is on.")
        self.ratio_spin.setEnabled(False)
        options.addWidget(self.ratio_spin)
        # Panels whose two axes carry the same physical unit (a spatial map,
        # a constant-E contour) start locked at 1:1 rather than stretched.
        if lock_ratio:
            self.ratio_cb.setChecked(True)
            self.ratio_spin.setEnabled(True)
        layout.addLayout(options)

        # -- selection coordinates row (hidden until a box exists) --
        self.selection_widget = QWidget()
        sel = QHBoxLayout(self.selection_widget)
        sel.setContentsMargins(0, 0, 0, 0)
        sel.setSpacing(6)
        sel.addWidget(section_label("Selection"))
        self.corner_spins = []
        for label in ("x0", "y0", "x1", "y1"):
            sel.addWidget(QLabel(label))
            spin = QDoubleSpinBox()
            spin.setDecimals(4)
            spin.setRange(-1e9, 1e9)
            spin.setMaximumWidth(90)
            sel.addWidget(spin)
            self.corner_spins.append(spin)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setToolTip(
            "Apply the coordinates above to the selection box and update the data.")
        sel.addWidget(self.refresh_button)
        sel.addStretch(1)
        layout.addWidget(self.selection_widget)
        self.selection_widget.setVisible(False)

        self.smooth_cb.toggled.connect(self._on_smooth_changed)
        self.smooth_sigma.valueChanged.connect(self._on_smooth_changed)
        self.ratio_cb.toggled.connect(self._on_ratio_changed)
        self.ratio_spin.valueChanged.connect(self._on_ratio_changed)
        self.refresh_button.clicked.connect(self._on_refresh_clicked)
        # Enter in a corner field applies the box, as Refresh does
        self.selection_widget.enter_redraws = self._on_refresh_clicked
        if self.curves is not None:
            for widget in self._curve_widgets():
                widget.setVisible(False)
            self._plot_grid.setColumnStretch(1, 0)
            self._plot_grid.setRowStretch(1, 0)

        view.selectionChanged.connect(self._sync_from_selection)
        view.readoutToggled.connect(self._on_cursor_toggled)
        view.readoutMoved.connect(lambda *_: self._sync_cursor_row())
        self.set_axis_colors(*view._readout_colors)
        if self.curves is not None:
            # Right-click -> Integrate around the cursor: the EDC/MDC windows
            # as bands whose edges are dragged (the +/- boxes, kept in step)
            view.enable_cursor_integration(True)
            view.readoutWindowDragged.connect(self._window_dragged)
            view.readoutToggled.connect(self._on_readout_toggled)
            view.readoutMoved.connect(self.curves.set_cursor)
            view.readoutMoved.connect(lambda *_: self._sync_readout_bands())
            self.curves.edc_width.valueChanged.connect(self._sync_readout_bands)
            self.curves.mdc_width.valueChanged.connect(self._sync_readout_bands)

    # -- the cursor row -----------------------------------------------------
    def _build_cursor_row(self, layout):
        """``Cursor  <x name> [____]  <y name> [____]  value  <message>``.

        The two boxes follow the cursor as it is dragged; typing a value and
        pressing Enter moves the cursor there (and, on a map, the windows
        linked to it). A value outside the data leaves the cursor where it
        is and says so in the message, in red.
        """
        self.cursor_widget = QWidget()
        row = QHBoxLayout(self.cursor_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(section_label("Cursor"))
        self.cursor_labels, self.cursor_edits = [], []
        for axis in (0, 1):
            label = QLabel(("x", "y")[axis])
            edit = QLineEdit()
            edit.setMaximumWidth(96)
            edit.setToolTip("Type a position and press Enter to move the cursor there.")
            edit.returnPressed.connect(lambda axis=axis: self._on_cursor_typed(axis))
            row.addWidget(label)
            row.addWidget(edit)
            self.cursor_labels.append(label)
            self.cursor_edits.append(edit)
        self.cursor_value = QLabel("")
        row.addWidget(self.cursor_value)
        self.cursor_message = QLabel("")
        self.cursor_message.setStyleSheet("color: #c0392b;")
        self.cursor_message.setWordWrap(True)
        row.addWidget(self.cursor_message, 1)
        layout.addWidget(self.cursor_widget)
        self.cursor_widget.setVisible(False)

    def set_axis_colors(self, x_color: str, y_color: str):
        """Colour the cursor lines, their bands, the EDC/MDC they feed and
        the names in the cursor row by axis (see ``AXIS_COLORS``)."""
        self.view.set_readout_colors(x_color, y_color)
        if self.curves is not None:
            self.curves.set_colors(x_color, y_color)
        for label, color in zip(self.cursor_labels, (x_color, y_color)):
            label.setStyleSheet(f"color: {color}; font-weight: bold;")

    def _on_cursor_toggled(self, visible: bool):
        self.cursor_widget.setVisible(visible)
        self.cursor_message.setText("")
        if visible:
            self._sync_cursor_row()

    def _sync_cursor_row(self):
        """Show where the cursor is -- the data point it reads, not the
        pixel the mouse let go of."""
        indices = self.view.readout_indices()
        if indices is None:
            return
        view = self.view
        names = (view.x_label or "x", view.y_label or "y")
        for axis, (label, edit) in enumerate(zip(self.cursor_labels, self.cursor_edits)):
            label.setText(names[axis])
            values = view._xarray if axis == 0 else view._yarray
            if not edit.hasFocus() or not edit.isModified():
                edit.setText(f"{float(values[indices[axis]]):.6g}")
                edit.setModified(False)
        value = view.readout_value()
        self.cursor_value.setText("" if value is None else f"value {value:.6g}")

    def _on_cursor_typed(self, axis: int):
        edit = self.cursor_edits[axis]
        text = edit.text().strip().replace(",", ".")
        try:
            value = float(text)
        except ValueError:
            message = f"“{edit.text()}” is not a number."
        else:
            message = self.view.move_readout_to(**{("x", "y")[axis]: value})
        edit.setModified(False)
        self.cursor_message.setText(message or "")
        if message:
            window = self.window()
            status = getattr(window, "statusBar", None)
            if callable(status):
                status().showMessage(message, 8000)
        self._sync_cursor_row()
        return message

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.side_views:
            self._size_strips()
        self.view.refit_if_untouched()

    def showEvent(self, event):
        super().showEvent(event)
        self.view.refit_if_untouched()

    # -- levels ----------------------------------------------------------
    def _on_levels_changed(self, lo: float, hi: float):
        if not self._syncing_levels:
            # Handles dragged back to both ends mean "no clipping": follow
            # each image's own range again.
            self._user_levels = (None if self.level_bar.spans_full_range(lo, hi)
                                 else (lo, hi))
        self.view.set_level_window(lo, hi)

    def user_levels(self):
        """The min/max the user set, or None while following the data."""
        return self._user_levels

    def set_user_levels(self, lo: float, hi: float):
        """Hold the colour window at (lo, hi) for every image shown."""
        if np.isfinite(lo) and np.isfinite(hi) and hi > lo:
            self._user_levels = (float(lo), float(hi))
            self.sync_level_range()

    def reset_levels(self):
        """Forget the user's min/max and go back to each image's range."""
        self._user_levels = None
        self.sync_level_range()

    def sync_level_range(self):
        """Point the level bar at the current image's value range. Called
        after new data lands, when setImage's autoLevels has just reset the
        image's own levels to the full range.

        A min/max the user has set is kept: moving the slice position (the
        energy of a constant-E contour, the cursor of a map, ...) shows the
        new image in the same colour window, and the bar widens to hold it
        where it reaches past this image's values."""
        frame = getattr(self.view, "last_frame", None)
        if frame is None:
            frame = getattr(self.view, "_image2d", None)
        if frame is None:
            return
        finite = np.asarray(frame, dtype=float)
        finite = finite[np.isfinite(finite)]
        if finite.size == 0:
            return
        lo, hi = float(finite.min()), float(finite.max())
        user = self._user_levels
        self._syncing_levels = True
        try:
            if user is None:
                self.level_bar.set_data_range(lo, hi)
            else:
                self.level_bar.set_data_range(min(lo, user[0]), max(hi, user[1]),
                                              keep_levels=True)
                self.level_bar.set_levels(*user)
        finally:
            self._syncing_levels = False
        self.level_bar.set_histogram(finite)
        # New data means a new window; tell the view, so gamma keeps being
        # applied inside the levels actually on screen.
        self.view.set_level_window(*self.level_bar.levels())

    # -- EDC / MDC -------------------------------------------------------
    def _on_readout_toggled(self, visible: bool):
        """The curves only mean something while the cursor that defines them
        is on screen, so they appear and disappear with it."""
        if self.curves is None:
            return
        if visible:
            self.sync_curve_source()
        for widget in self._curve_widgets():
            widget.setVisible(visible)
        # A grid keeps the stretch of a row or column whose widgets are all
        # hidden, so without this the image never took back the quarter of
        # the panel the EDC and MDC had: an empty strip on the right and
        # another underneath, whenever the cursor was off.
        grid = getattr(self, "_plot_grid", None)
        if grid is not None:
            grid.setColumnStretch(1, 1 if visible else 0)
            grid.setRowStretch(1, 1 if visible else 0)
        if visible:
            self._sync_readout_bands()

    def _curve_widgets(self):
        """The EDC/MDC plots, their controls, and the rule that separates
        those controls from the rest of the row -- all of which appear and
        disappear with the readout cursor."""
        if self.curves is None:
            return ()
        return tuple(self.curves.widgets()) + (self.curves_separator,)

    def _sync_readout_bands(self, *_):
        """Mirror the EDC/MDC integration widths onto the image as shaded
        bands around the crosshair."""
        if self.curves is None:
            return
        edc, mdc = self.curves.edc_width.value(), self.curves.mdc_width.value()
        self.view.set_readout_bands(edc, mdc)
        self.view.set_integration_checked(edc > 0 or mdc > 0)

    def _window_dragged(self, x_half, y_half):
        """A band's edge dragged (or the menu entry ticked): the EDC and MDC
        windows, as the +/- boxes."""
        if self.curves is None:
            return
        self.curves.edc_width.setValue(float(x_half))
        self.curves.mdc_width.setValue(float(y_half))

    def sync_curve_source(self):
        """Re-point the curves at whatever the view is currently showing.
        Called when the readout is switched on and after new data lands."""
        if self.curves is None:
            return
        frame = getattr(self.view, "last_frame", None)
        self.curves.set_source(frame, self.view._xarray, self.view._yarray,
                               self.view.x_label or "x", self.view.y_label or "y")

    # -- pictures beside and under the image ---------------------------------
    def set_side_views(self, right, bottom, far_right=None, far_bottom=None,
                       left_width: int = 62, bottom_height: int = 30):
        """Put ``right`` beside the image and ``bottom`` under it, in the
        cells the EDC and MDC use on a curves panel -- and, optionally,
        ``far_right`` beyond ``right`` and ``far_bottom`` below ``bottom`` --
        all hidden until :meth:`show_side_views`. All are pyqtgraph
        PlotWidgets; their facing axes are pinned to the image's so they
        line up with it."""
        if self.curves is not None:
            raise ValueError("a curves panel has no free cells for side views")
        # Fixed sizes, not shares of the panel: on a panel with a locked
        # ratio, a share of the height taken by a new row had the aspect
        # solver narrow the image to keep its shape -- a map squeezed to a
        # strip when a line spectrum appeared under it. A fixed strip is a
        # fixed margin, and the window grows by it instead.
        right.setFixedWidth(self.SIDE_SIZE)
        bottom.setFixedHeight(self.SIDE_SIZE)
        if far_right is not None:
            far_right.setFixedWidth(self.FAR_SIZE)
        if far_bottom is not None:
            far_bottom.setFixedHeight(self.FAR_SIZE)
        self._plot_grid.addWidget(right, 0, 1)
        self._plot_grid.addWidget(bottom, 1, 0)
        self.view.view.getAxis("left").setWidth(left_width)
        self.view.view.getAxis("bottom").setHeight(bottom_height)
        bottom.getPlotItem().getAxis("left").setWidth(left_width)
        right.getPlotItem().getAxis("bottom").setHeight(bottom_height)
        if far_right is not None:
            self._plot_grid.addWidget(far_right, 0, 2)
            far_right.getPlotItem().getAxis("bottom").setHeight(bottom_height)
        if far_bottom is not None:
            self._plot_grid.addWidget(far_bottom, 2, 0)
            far_bottom.getPlotItem().getAxis("left").setWidth(left_width)
        self.side_views = (right, bottom)
        self.far_views = (far_right, far_bottom)
        self.show_side_views(False)

    def _strips(self):
        """``[(widget, nominal size, horizontal)]`` of the side and far views."""
        right, bottom = self.side_views or (None, None)
        far_right, far_bottom = getattr(self, "far_views", (None, None))
        return [(widget, size, horizontal) for widget, size, horizontal in (
            (right, self.SIDE_SIZE, True), (far_right, self.FAR_SIZE, True),
            (bottom, self.SIDE_SIZE, False), (far_bottom, self.FAR_SIZE, False))
            if widget is not None]

    def _side_extent(self):
        """Pixels the shown side and far views ask for (width, height), at
        their nominal sizes."""
        spacing = self._plot_grid.spacing()
        width = height = 0
        for widget, size, horizontal in self._strips():
            if widget.isHidden():
                continue
            if horizontal:
                width += size + spacing
            else:
                height += size + spacing
        return width, height

    def _size_strips(self):
        """Give the strips their nominal sizes while they take no more than
        :attr:`STRIP_SHARE` of the panel, and shrink them together (to
        :attr:`STRIP_MIN` at most) when they would: on a small window the
        image keeps most of the room rather than the strips."""
        strips = self._strips()
        if not strips:
            return
        for horizontal in (True, False):
            mine = [(w, n) for w, n, h in strips if h == horizontal]
            shown = sum(n for w, n in mine if not w.isHidden())
            room = self.STRIP_SHARE * (self.aspect_box.width() if horizontal
                                       else self.aspect_box.height())
            scale = 1.0 if shown <= 0 or room <= 0 or shown <= room else room / shown
            for widget, nominal in mine:
                size = max(int(nominal * scale), self.STRIP_MIN)
                if horizontal:
                    if widget.maximumWidth() != size:
                        widget.setFixedWidth(size)
                elif widget.maximumHeight() != size:
                    widget.setFixedHeight(size)

    def show_side_views(self, visible: bool, far_right: bool = False,
                        far_bottom: bool = False):
        """Show or hide the side views (and the far ones, each only with
        the side views). The window grows by what appears and gives it back
        when it goes, so the image keeps its size (as far as the screen
        allows)."""
        before = self._side_extent()
        for widget in self.side_views:
            widget.setVisible(bool(visible))
        far = getattr(self, "far_views", (None, None))
        for widget, wanted in ((far[0], far_right), (far[1], far_bottom)):
            if widget is not None:
                widget.setVisible(bool(visible and wanted))
        after = self._side_extent()
        self._grow_window(after[0] - before[0], after[1] - before[1])
        self._size_strips()
        self.aspect_box.relayout()

    def _grow_window(self, dw: int, dh: int):
        """Make the window ``dw`` x ``dh`` larger (or smaller), within the
        screen; a shrink gives back no more than was grown."""
        window = self.window()
        if (window is self or not window.isVisible() or window.isMaximized()
                or window.isFullScreen() or (dw == 0 and dh == 0)):
            return
        grown = list(getattr(self, "_grown", (0, 0)))
        size = [window.width(), window.height()]
        limit = None
        try:
            from arpes_viewer.ui.common import screen as screen_module
            if screen_module.LIMIT_TO_SCREEN and window.screen() is not None:
                available = window.screen().availableGeometry()
                limit = (available.width(), available.height())
        except Exception:                                   # noqa: BLE001
            limit = None
        for axis, delta in ((0, dw), (1, dh)):
            if delta > 0:
                room = delta if limit is None else max(0, min(delta, limit[axis] - size[axis]))
                size[axis] += room
                grown[axis] += room
            elif delta < 0:
                give = min(-delta, grown[axis])
                size[axis] -= give
                grown[axis] -= give
        self._grown = tuple(grown)
        if size != [window.width(), window.height()]:
            window.resize(*size)

    # -- display options -------------------------------------------------
    def _on_smooth_changed(self, *_):
        on = self.smooth_cb.isChecked()
        self.smooth_sigma.setEnabled(on)
        self.view.set_smoothing(on, self.smooth_sigma.value())

    def _on_ratio_changed(self, *_):
        on = self.ratio_cb.isChecked()
        self.ratio_spin.setEnabled(on)
        self.view.set_aspect(on, self.ratio_spin.value())
        # Re-fit: locking stretches an axis and unlocking should give the
        # space straight back, rather than leaving the view as the previous
        # setting left it.
        self.view.fit_to_data()

    def apply_display_options(self):
        """Re-assert smoothing and aspect after new data is loaded (a fresh
        setImage with autoRange resets the view's aspect state), and re-point
        the EDC/MDC curves at the new frame. New data starts from its own
        full range, not the previous data's min/max."""
        self._on_smooth_changed()
        self._on_ratio_changed()
        self.reset_levels()
        if self.curves is not None and self.curves.edc_plot.isVisibleTo(self):
            self.sync_curve_source()

    # -- selection -------------------------------------------------------
    def _sync_from_selection(self):
        corners = self.view.selection_corners()
        self.selection_widget.setVisible(corners is not None
                                         and self.selection_row_enabled)
        if corners is None:
            return
        for spin, value in zip(self.corner_spins, corners):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    def _on_refresh_clicked(self):
        values = [spin.value() for spin in self.corner_spins]
        self.view.set_selection_corners(*values)
        self.selectionApplied.emit()

class DragBox(QObject):
    """The selection box of a picture whose integration goes to another
    picture (the two windows of a spatial scan).

    The box is drawn by dragging on the picture, like a desktop selection
    (see :meth:`_InteractiveImageBase.enable_drag_select`) -- no checkbox,
    no corner boxes, no grips -- and nothing is computed while it is drawn.
    The picture's right-click menu says what to do with it; once used, the
    box goes, and a single click on the picture dismisses it unused:

    - *apply_text* (e.g. "Update the spectrum with this box"): emits
      :attr:`applied`, which is when the owner integrates. On a large
      spatial scan an integration reads a good part of the file, so it is
      run when asked for, not on every pixel the mouse crosses;
    There is no menu entry to leave the integration: the owner leaves it
    (:meth:`clear_result`, which emits :attr:`reset`) when the cursor that
    drives the other picture is moved.
    """

    #: "update the other picture" was chosen, with a box on the picture
    applied = pyqtSignal()
    #: back from the integration to the plain view
    reset = pyqtSignal()
    #: a box was drawn (the mouse released)
    drawn = pyqtSignal()

    def __init__(self, view, apply_text: str, parent=None):
        super().__init__(parent)
        self.view = view
        #: whether the owner is showing an integration made with this box;
        #: it stays when the box is removed, until reset
        self.result_shown = False
        view.enable_drag_select(True)
        view.selectionDrawn.connect(self.drawn.emit)
        menu = view.view_box.menu
        first = menu.actions()[0] if menu.actions() else None
        # Made from Python and kept (see _menu_action); first in the menu.
        self.action_apply = QAction(apply_text, menu)
        self.action_apply.setToolTip(
            "Integrate over the box drawn on this picture and show the sum "
            "in the other one. Draw the box by dragging on the picture.")
        self._separator = QAction(menu)
        self._separator.setSeparator(True)
        for action in (self.action_apply, self._separator):
            menu.insertAction(first, action)
        self.action_apply.triggered.connect(lambda *_: self.apply())
        menu.aboutToShow.connect(self._sync_menu)
        self._sync_menu()

    def _sync_menu(self):
        self.action_apply.setEnabled(self.view.selection_roi is not None)

    def corners(self):
        """The box's ``(x0, y0, x1, y1)``, or None with no box drawn."""
        return self.view.selection_corners()

    def set_corners(self, x0, y0, x1, y1, apply: bool = True):
        """Put the box at these corners and (``apply``) update the other
        picture -- the scripted equivalent of dragging it out and choosing
        the menu entry."""
        self.view.set_selection_corners(x0, y0, x1, y1)
        if apply:
            self.apply()

    def apply(self):
        """Emit :attr:`applied` if there is a box; the box goes once the
        owner has integrated over it."""
        if self.view.selection_roi is None:
            return
        self.result_shown = True
        try:
            self.applied.emit()
        finally:
            self.view.set_selection_visible(False)
            self._sync_menu()

    def clear_result(self):
        """Back to the plain view (:attr:`reset`): the owner calls it when
        the cursor is moved."""
        if not self.result_shown:
            return
        self.result_shown = False
        self._sync_menu()
        self.reset.emit()

    def remove(self):
        """Take the box off the picture unused (as a click on the picture
        does); an integration shown stays."""
        self.view.set_selection_visible(False)
        self._sync_menu()

    def transpose(self):
        """Exchange the box's x and y (the picture's two axes were
        swapped)."""
        corners = self.view.selection_corners()
        if corners is not None:
            x0, y0, x1, y1 = corners
            self.view.set_selection_corners(y0, x0, y1, x1)


# --------------------------------------------------------------------------
# Angle-cube explorer (the "3D" visualization for `map` data)
# --------------------------------------------------------------------------
class _SliceControl(QWidget):
    """A labeled slider with typed **Pos** and **Ind** boxes and a "+/-"
    integration half-width, sized to sit directly above the plot panel it
    drives (so it inherits that panel's column width exactly).

    Pos and Ind are the two ways of naming the same slice: type a value in data units (eV, degrees) and the nearest
    measured point is shown; type an index and that point is shown. Either
    box, and the ``<`` / ``>`` step buttons, move the slider, so there is
    one source of truth. Indices are **1-based**.

    The spin box is ``width_spin``, not ``width``: a ``width`` attribute
    would shadow ``QWidget.width()`` and silently break any layout code
    that asks this widget how wide it is.
    """

    changed = pyqtSignal()

    def __init__(self, title: str, unit: str, width_step: float, parent=None):
        super().__init__(parent)
        self.unit = unit
        self.axis = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title_label)

        self.readout = QLabel("-")
        self.readout.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.readout)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.slider = QSlider(Qt.Horizontal)
        row.addWidget(self.slider, stretch=1)

        row.addWidget(QLabel("Pos"))
        self.pos_box = QDoubleSpinBox()
        self.pos_box.setDecimals(4)
        self.pos_box.setRange(-1e9, 1e9)
        self.pos_box.setKeyboardTracking(False)
        self.pos_box.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.pos_box.setMaximumWidth(86)
        self.pos_box.setToolTip(
            f"Slice position in {unit}. Type a value and press Enter -- the "
            "nearest measured point is shown.")
        row.addWidget(self.pos_box)

        row.addWidget(QLabel("Ind"))
        self.prev_button = QPushButton("<")
        self.next_button = QPushButton(">")
        for button in (self.prev_button, self.next_button):
            button.setFixedWidth(24)
            button.setToolTip("Step one point along the axis.")
        self.ind_box = QSpinBox()
        self.ind_box.setRange(1, 1)
        self.ind_box.setKeyboardTracking(False)
        self.ind_box.setButtonSymbols(QSpinBox.NoButtons)
        self.ind_box.setMaximumWidth(64)
        self.ind_box.setToolTip(
            "Slice index, 1-based. Type and press Enter.")
        row.addWidget(self.prev_button)
        row.addWidget(self.ind_box)
        row.addWidget(self.next_button)

        row.addWidget(QLabel("+/-"))
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setDecimals(3)
        self.width_spin.setSingleStep(width_step)
        self.width_spin.setRange(0.0, 1e6)
        self.width_spin.setValue(0.0)
        self.width_spin.setMaximumWidth(80)
        self.width_spin.setToolTip(
            f"Integration half-width in {unit}: every point within +/- this "
            "much of the position goes into the slice. The slider's range "
            "shrinks to match, so the window always stays inside the data.")
        row.addWidget(self.width_spin)

        self.reduce_combo = QComboBox()
        self.reduce_combo.addItems(["mean", "sum"])
        self.reduce_combo.setMaximumWidth(72)
        self.reduce_combo.setToolTip(
            "How the points in the window are combined. mean keeps the "
            "brightness the same however wide the window is, so the levels "
            "stay put; sum gives total "
            "counts, which doubles when you double the window.")
        row.addWidget(self.reduce_combo)
        layout.addLayout(row)

        self.slider.valueChanged.connect(self._on_slider_moved)
        self.width_spin.valueChanged.connect(self._on_width_changed)
        self.reduce_combo.currentTextChanged.connect(lambda *_: self.changed.emit())
        self.pos_box.editingFinished.connect(self._on_pos_typed)
        self.ind_box.editingFinished.connect(self._on_index_typed)
        self.prev_button.clicked.connect(lambda: self.step(-1))
        self.next_button.clicked.connect(lambda: self.step(+1))

    def configure(self, n: int, axis=None):
        self.axis = None if axis is None else np.asarray(axis, dtype=float)
        self.slider.setRange(0, max(n - 1, 0))
        self.ind_box.setRange(1, max(n, 1))
        self.slider.setValue(n // 2)
        self._sync_boxes()

    @property
    def index(self) -> int:
        return self.slider.value()

    # -- keeping slider, Pos and Ind in step ------------------------------
    def _on_slider_moved(self, *_):
        self._sync_boxes()
        self.changed.emit()

    def _sync_boxes(self):
        """Show the slider's slice in both boxes without re-triggering a
        redraw -- they are a readout as much as an input."""
        for box in (self.pos_box, self.ind_box):
            box.blockSignals(True)
        try:
            self.ind_box.setValue(self.index + 1)
            if self.axis is not None and self.axis.size:
                idx = int(np.clip(self.index, 0, self.axis.size - 1))
                self.pos_box.setValue(float(self.axis[idx]))
        finally:
            for box in (self.pos_box, self.ind_box):
                box.blockSignals(False)

    def set_index(self, index: int):
        index = int(np.clip(index, self.slider.minimum(), self.slider.maximum()))
        if index == self.index:
            self._sync_boxes()      # snap a typed value back onto its point
            return
        self.slider.setValue(index)

    def step(self, delta: int):
        self.set_index(self.index + int(delta))

    def _on_pos_typed(self):
        """A typed position is matched to the nearest measured point: the
        data only exists at those points, so showing anything else would be
        a lie about which slice is on screen."""
        if self.axis is None or not self.axis.size:
            return
        target = self.pos_box.value()
        self.set_index(int(np.argmin(np.abs(self.axis - target))))

    def _on_index_typed(self):
        self.set_index(self.ind_box.value() - 1)

    @property
    def half_width(self) -> float:
        return self.width_spin.value()

    @property
    def reduce(self) -> str:
        return self.reduce_combo.currentText()

    def combine(self, values, axis: int):
        """Collapse the integration window the way the combo box says.
        A float16 k-map is widened first: a window of counts summed in half
        precision overflows (see ``loader.cubecache.widen``)."""
        values = widen(np.asarray(values))
        return values.mean(axis=axis) if self.reduce == "mean" else values.sum(axis=axis)

    # -- integration window ------------------------------------------------
    def _on_width_changed(self, *_):
        self._apply_width_limits()
        self.changed.emit()

    def _apply_width_limits(self):
        """Keep the integration window inside the measured range.

        With a half-width of w, a slice centred nearer than w to either end
        would silently be integrated over fewer points than one in the
        middle -- the same slice, quietly weaker. So the slider's own limits
        are pulled in by w; a
        half-width wider than half the axis is clamped rather than refused,
        so the box always shows a width that is actually in use.
        """
        if self.axis is None or self.axis.size < 2:
            return
        lo_v, hi_v = float(self.axis.min()), float(self.axis.max())
        width = self.width_spin.value()
        limit = (hi_v - lo_v) / 2.0
        if width > limit:
            width = limit
            self.width_spin.blockSignals(True)
            self.width_spin.setValue(width)
            self.width_spin.blockSignals(False)
        tol = 1e-9 * max(1.0, abs(hi_v - lo_v))
        valid = np.nonzero((self.axis >= lo_v + width - tol)
                           & (self.axis <= hi_v - width + tol))[0]
        if valid.size == 0:
            valid = np.array([int(np.argmin(np.abs(self.axis - (lo_v + hi_v) / 2)))])
        first, last = int(valid.min()), int(valid.max())
        self.slider.setRange(first, last)
        self.ind_box.setRange(first + 1, last + 1)
        self._sync_boxes()

    def show_value(self, center, idxs, axis):
        if len(idxs) == 1:
            self.readout.setText(f"{center:.4g} {self.unit}")
        else:
            self.readout.setText(
                f"{center:.4g} {self.unit} ({self.reduce} "
                f"{axis[idxs[0]]:.4g}~{axis[idxs[-1]]:.4g}, {len(idxs)} pts)")


class FrameWindow(QWidget):
    """A standalone window holding one frozen E-vs-k frame.

    Opened from the spatial panel's right-click menu to snapshot the
    spectrum at the cursor's current position. Several can be open at once
    and each keeps its own copy of the data, so they stay put while the main
    window's cursor moves on -- which is the whole point: comparing several
    sample positions side by side.

    The window carries the same ImagePanel controls as the main panels
    (Smooth, x/y ratio, readout cursor with EDC/MDC), so a snapshot is as
    inspectable as the live view.
    """

    #: emitted on close so the owner can drop its reference
    closed = pyqtSignal(object)

    def __init__(self, title: str, frame, x_axis, y_axis,
                 x_label=None, y_label=None, colormap=None, flip=False,
                 levels=None, gamma=1.0):
        super().__init__()
        self.setWindowTitle(title)
        self.resize(560, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        # Its own colormap control: giving one snapshot a different scale from
        # another is exactly what makes two positions easy to tell apart.
        self.colormap = colormap or DEFAULT_COLORMAP
        self.flip = flip
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(section_label("Colormap"))
        self.colormap_combo = QComboBox()
        self.colormap_combo.addItems(COLORMAP_NAMES)
        self.colormap_combo.setCurrentText(self.colormap)
        self.flip_cb = QCheckBox("Flip")
        self.flip_cb.setChecked(self.flip)
        bar.addWidget(self.colormap_combo)
        bar.addWidget(self.flip_cb)
        bar.addWidget(separator())
        # Two buttons with two jobs. "Plot tools" draws on this live panel
        # (guide lines, labels); "Figure composer" makes a figure for a
        # paper out of it, in a window of its own with its own "Figure
        # tools".
        self.plot_tools_button = plot_tools_button(self)
        bar.addWidget(self.plot_tools_button)
        self.figure_button = QPushButton("Figure composer...")
        self.figure_button.setToolTip(
            "Turn this panel into a figure for a paper: panel letters, a "
            "colour bar, editable labels, annotations, a second axis, and "
            "export at a journal's column width.")
        self.figure_button.clicked.connect(self.open_figure)
        bar.addWidget(self.figure_button)
        # Export: data, image or axes of this panel (a viewer window has the
        # same three in its Functions menu).
        self.export_button = QPushButton("Export")
        export_menu = QMenu(self.export_button)
        for text, page, tip in (
                ("Data (.nxs, Igor)...", 0, "This panel's data, axes and metadata."),
                ("Image...", 1, "This panel as an image, with or without its axes."),
                ("Axes only (.eps)...", 2, "Frame, ticks and labels as vector PostScript.")):
            action = _menu_action(export_menu, text)
            action.setToolTip(tip)
            action.triggered.connect(lambda *_, page=page: self.view._open_export_dialog(page))
        export_menu.setToolTipsVisible(True)
        self.export_button.setMenu(export_menu)
        self._export_menu = export_menu
        bar.addWidget(self.export_button)
        bar.addStretch(1)
        layout.addLayout(bar)
        #: {"entries": callable, "loader": callable} so the figure composer
        #: can take further panels from the launcher's list
        self.figure_source = None
        self.figure_windows = []

        self.view = FrameImageView()
        self.panel = ImagePanel(title, self.view, curves=True, parent=self)
        # Same axis/grid/alpha row as the main viewers, directly under the
        # colormap, so a snapshot is as adjustable as the live view.
        self.view_bar = ViewOptionsBar(self)
        layout.addWidget(scroll_strip(self.view_bar))
        layout.addWidget(self.panel)

        self.colormap_combo.currentTextChanged.connect(
            lambda *_: self.set_colormap(self.colormap_combo.currentText(),
                                          self.flip_cb.isChecked()))
        self.flip_cb.toggled.connect(
            lambda *_: self.set_colormap(self.colormap_combo.currentText(),
                                          self.flip_cb.isChecked()))

        self.view.set_axis_labels(x_label, y_label)
        # A frozen panel is named after itself: its title already carries the
        # file and the position it was taken at.
        self.view.export_prefix = title
        self.view.export_title = ""
        # a copy, not a reference: the main view's array is replaced whenever
        # the cursor moves, and this window must not follow it
        self.view.set_frame(np.array(frame, copy=True),
                            np.array(x_axis, copy=True), np.array(y_axis, copy=True))
        if colormap:
            apply_colormap(self.view, colormap, flip)
        self.panel.apply_display_options()
        # The live panel's colour window and gamma come along, so snapshots
        # of different positions compare on one colour scale.
        if levels is not None:
            self.panel.set_user_levels(*levels)
        self.panel.level_bar.gamma_box.setValue(float(gamma))
        self.view_bar.bind([self.panel])

    def set_colormap(self, name: str, flip: bool = False):
        self.colormap, self.flip = name, flip
        apply_colormap(self.view, name, flip)

    def open_figure(self):
        """Hand this panel to the figure composer.

        Imported here rather than at the top of the module: the composer
        pulls in Qt's PDF and SVG writers, and a viewer that never makes a
        figure should not pay for them.
        """
        from arpes_viewer.ui.panels.figure import FigureWindow, panel_from_arrays

        panel = panel_from_arrays(
            self.view.last_frame, self.view._xarray, self.view._yarray,
            self.view.x_label or "", self.view.y_label or "",
            name=self.windowTitle(), info=dict(getattr(self, "source_info", {})),
            colormap=self.colormap, flip=self.flip,
            smooth=self.panel.smooth_cb.isChecked())
        panel.levels = self.view._levels
        panel.gamma = self.view._gamma
        window = FigureWindow([panel], f"Figure — {self.windowTitle()}",
                              dataset_source=self.figure_source)
        window.closed.connect(lambda w: self.figure_windows.remove(w)
                              if w in self.figure_windows else None)
        self.figure_windows.append(window)
        window.show()
        return window

    def closeEvent(self, event):
        for window in list(self.figure_windows):
            window.close()
        self.closed.emit(self)
        super().closeEvent(event)


class KCubeExplorer(QWidget):
    """Three linked orthogonal slice views of a (deflector angle, slit
    angle, E) cube, laid out as three equal columns:

    - column 1: constant-E map      (deflector angle vs slit angle)
    - column 2: deflector angle vs E, integrated over a slit-angle window
    - column 3: slit angle vs E, integrated over a deflector-angle window

    Each column's integration control sits directly above that column's
    plot and therefore shares its exact width.

    Deliberately labeled in raw **angles**, not kx/ky: converting the
    deflector axis to momentum needs a reference kinetic energy and a
    small-angle approximation (see loader.scan.deflector_angle_to_k),
    a modeling choice better made explicitly during analysis than baked
    into the default viewer. Use ``NxsData.kcube()`` for the converted
    version in a script.

    The "+/-" box on each control is a half-width in physical units: 0
    gives a single-pixel slice, while e.g. 0.25 at a slider position of
    88 eV sums every channel in [87.75, 88.25] eV -- the usual way to cut
    noise in a constant-energy map.

    Needs no OpenGL. If ``pyqtgraph.opengl`` + PyOpenGL are importable, a
    volumetric rendering is offered additionally via
    :meth:`try_build_gl_volume`; the slice viewer alone already gives full
    access to the cube.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle_defl = self.angle_slit = self.E = None
        self.cube = None  # (len(angle_defl), len(angle_slit), len(E))

        grid = QGridLayout(self)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        grid.setRowStretch(0, 0)   # slice controls: natural height
        grid.setRowStretch(1, 1)   # ImagePanels take the rest

        self.energy_map = FrameImageView()
        self.defl_e_cut = FrameImageView()
        self.slit_e_cut = FrameImageView()

        # Wrapped in ImagePanels so each column carries its own Smooth and
        # x/y-ratio controls under the plot. Only the constant-E map has two
        # axes in the same units (both angles), so it is the one that gets
        # the explicit "Equal ratio" tickbox; the E cuts mix degrees with eV,
        # where a 1:1 lock would be meaningless, so they get the general
        # ratio lock instead.
        self.energy_panel = ImagePanel(
            "Constant-E map: angle (deflector) vs angle (along slit)",
            self.energy_map, equal_ratio_option=True, parent=self)
        self.defl_panel = ImagePanel("Angle (deflector) vs E", self.defl_e_cut,
                                     curves=True, parent=self)
        self.slit_panel = ImagePanel("Angle (along slit) vs E", self.slit_e_cut,
                                     curves=True, parent=self)

        # The control above each column collapses the axis that column's
        # panel does NOT show, which is what makes the label meaningful.
        self.e_control = _SliceControl("Energy (eV)", "eV", 0.05, self)
        self.slit_control = _SliceControl("Integrate over angle (along slit)", "deg", 0.1, self)
        self.defl_control = _SliceControl("Integrate over angle (deflector)", "deg", 0.1, self)

        # Row 0 is the slice control, row 1 the ImagePanel (which carries its
        # own title and display controls), so control and plot share a column
        # and therefore an exact width.
        for col, (control, panel) in enumerate([
            (self.e_control, self.energy_panel),
            (self.slit_control, self.defl_panel),
            (self.defl_control, self.slit_panel),
        ]):
            grid.addWidget(control, 0, col)
            grid.addWidget(panel, 1, col)

        self.e_control.changed.connect(self._refresh_e)
        self.slit_control.changed.connect(self._refresh_defl_cut)
        self.defl_control.changed.connect(self._refresh_slit_cut)

        self.gl_view = None

    def set_cube(self, angle_defl, angle_slit, E, cube):
        self.angle_defl = np.asarray(angle_defl)
        self.angle_slit = np.asarray(angle_slit)
        self.E = np.asarray(E)
        self.cube = cube
        self.e_control.configure(len(self.E), self.E)
        self.slit_control.configure(len(self.angle_slit), self.angle_slit)
        self.defl_control.configure(len(self.angle_defl), self.angle_defl)
        self._refresh_e()
        self._refresh_defl_cut()
        self._refresh_slit_cut()
        # A fresh setImage with autoRange drops the aspect lock, so put the
        # user's Smooth/ratio choices back after reloading the cube.
        for panel in self.image_panels():
            panel.apply_display_options()
        self.try_build_gl_volume()

    @staticmethod
    def _index_range(axis: np.ndarray, center_idx: int, half_width: float) -> np.ndarray:
        """Indices to sum over for a center index +/- a physical half-width
        (same units as ``axis``); half_width<=0 gives just the center."""
        if half_width <= 0:
            return np.array([center_idx])
        center_val = axis[center_idx]
        idxs = np.nonzero((axis >= center_val - half_width) & (axis <= center_val + half_width))[0]
        return idxs if idxs.size else np.array([center_idx])

    def _refresh_e(self):
        if self.cube is None:
            return
        ei = self.e_control.index
        idxs = self._index_range(self.E, ei, self.e_control.half_width)
        self.e_control.show_value(self.E[ei], idxs, self.E)
        self.energy_map.set_frame(self.e_control.combine(self.cube[:, :, idxs], 2),
                                   self.angle_defl, self.angle_slit)
        self.energy_panel.sync_level_range()

    def _refresh_defl_cut(self):
        """Deflector-vs-E panel: collapses the slit-angle axis."""
        if self.cube is None:
            return
        si = self.slit_control.index
        idxs = self._index_range(self.angle_slit, si, self.slit_control.half_width)
        self.slit_control.show_value(self.angle_slit[si], idxs, self.angle_slit)
        self.defl_e_cut.set_frame(self.slit_control.combine(self.cube[:, idxs, :], 1),
                                  self.angle_defl, self.E)
        self.defl_panel.sync_curve_source()
        self.defl_panel.sync_level_range()

    def _refresh_slit_cut(self):
        """Slit-vs-E panel: collapses the deflector-angle axis."""
        if self.cube is None:
            return
        di = self.defl_control.index
        idxs = self._index_range(self.angle_defl, di, self.defl_control.half_width)
        self.defl_control.show_value(self.angle_defl[di], idxs, self.angle_defl)
        self.slit_e_cut.set_frame(self.defl_control.combine(self.cube[idxs, :, :], 0),
                                  self.angle_slit, self.E)
        self.slit_panel.sync_curve_source()
        self.slit_panel.sync_level_range()

    def current_energy_map_frame(self):
        """The (deflector, slit) frame currently shown in the constant-E
        panel -- used for 'save current view' in ARPES_viewer.py."""
        return self.energy_map.last_frame

    def set_axis_labels(self, defl_label: str, slit_label: str, energy_label: str):
        """Label all three panels from the scan's axis names/units. Each
        panel shows a different pair, so the labels are distributed rather
        than applied uniformly."""
        self.energy_map.set_axis_labels(defl_label, slit_label)
        self.defl_e_cut.set_axis_labels(defl_label, energy_label)
        self.slit_e_cut.set_axis_labels(slit_label, energy_label)

    def image_panels(self):
        return (self.energy_panel, self.defl_panel, self.slit_panel)

    def panels(self):
        return (self.energy_map, self.defl_e_cut, self.slit_e_cut)

    def set_colormap(self, name: str, flip: bool = False):
        for view in self.panels():
            apply_colormap(view, name, flip)

    def try_build_gl_volume(self):
        """Best-effort bonus: a real 3D volume rendering, if
        pyqtgraph.opengl + PyOpenGL happen to be installed. Skipped
        silently otherwise -- the slice viewer already gives full access."""
        try:
            import pyqtgraph.opengl as gl
        except ImportError:
            return
        if self.gl_view is None:
            self.gl_view = gl.GLViewWidget()
            self.gl_view.setWindowTitle("Deflector angle / slit angle / E volume (bonus 3D view)")
            self.gl_view.opts["distance"] = 200
        self.gl_view.clear()
        vol = np.nan_to_num(self.cube, nan=0.0)
        vol = vol - vol.min()
        vmax = vol.max()
        if vmax > 0:
            vol = vol / vmax
        rgba = np.zeros(vol.shape + (4,), dtype=np.ubyte)
        rgba[..., 0] = (vol * 255).astype(np.ubyte)
        rgba[..., 3] = (np.clip(vol, 0, 1) ** 1.5 * 180).astype(np.ubyte)
        item = gl.GLVolumeItem(rgba, sliceDensity=1)
        item.translate(-vol.shape[0] / 2, -vol.shape[1] / 2, -vol.shape[2] / 2)
        self.gl_view.addItem(item)
        self.gl_view.show()
