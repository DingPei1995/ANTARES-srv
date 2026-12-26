# -*- coding: utf-8 -*-
"""
ImageView: a 2D array drawn as a colour image with real axes. Used by the Data viewer for the
analyser cut (angle x energy), the constant-energy map (angle x scanned value) and the SPEM image
(X x Y). numpy only, no plotting library.

    view.set_data(array, x_axis, y_axis, x_label, y_label, title)
        array[iy][ix]; x_axis / y_axis = [first, step, n] (n may be omitted) or None (= index)
    view.set_marker(y=None, x=None)     a horizontal / vertical line (e.g. the chosen energy)
    view.set_inverted(x, y)             draw an axis reversed (x: large values on the left; y: large values at
                                        the bottom), as ARPES viewer draws ANTARES spatial scans (display only)
    view.clicked(x, y)                  signal, in axis units, when the image is clicked
    view.set_draw("box" | "line" | None) a drawing tool (a line: horizontal or vertical only) (owner 2026-12-16: only on purpose, never by a click): while
                                        one is set, a press does NOT select a point; the drag draws a box or a line,
                                        which stays drawn, and on release
    view.dragged(x0, y0, x1, y1)        gives its two ends in axis units (inside the image); None: the clicks as
                                        before (clicked)

Pixels without a value (NaN: point not measured yet, energy outside that cut) are light grey.

Colour scale, as the level bar of ARPES viewer (ui/viewers/widgets.py, LevelBar):
    Min% / Max%   ends of the colour window as a percentage of this image's own range, so a
                  setting carries from one image (one frame, one scan) to the next
    Gamma         intensity exponent inside the window (0.05 .. 5; < 1 lifts weak features);
                  display only, applied through a 256-entry table: no extra image in memory
    Clip          puts Min% / Max% at the 1st / 99th percentile (right-click: other pairs),
                  computed on at most 200 000 values
LevelBar is the row of these controls for one ImageView. Colour tables: see COLOUR_TABLES.
"""
import math

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen
from PyQt5.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

try:
    import numpy as np
except ImportError:
    np = None

from widgets import style

# anchor colours, interpolated to 256 entries
COLOUR_TABLES = {
    "Inferno": ["#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925", "#fb9b06",
                "#f7d13d", "#fcffa4"],
    "Gray": ["#000000", "#ffffff"],
    "Gray (inverted)": ["#ffffff", "#000000"],
    "Blue-white-red": ["#2b3bab", "#7f9be8", "#ffffff", "#f08a6c", "#b2182b"],
    "Terrain": ["#333399", "#0294fa", "#00c66a", "#e3d980", "#94744f", "#ffffff"],
}
DEFAULT_TABLE = "Inferno"
try:                                                    # the colour maps of ARPES viewer (same names, same tables)
    from . import arpes_colormaps
    ARPES_TABLES = [n for n in arpes_colormaps.COLORMAP_NAMES if n not in COLOUR_TABLES]
except Exception:                                       # noqa: BLE001 (numpy missing: the anchors above only)
    arpes_colormaps, ARPES_TABLES = None, []
TABLE_NAMES = list(COLOUR_TABLES) + ARPES_TABLES      # the list of the colour-map box


def _lut(name, flip=False):
    """256 RGB entries of a colour map (reversed with flip)."""
    table = _lut_plain(name)
    if flip:
        return table[::-1].copy() if np is not None else table[::-1]
    return table


def _lut_plain(name):
    if name in ARPES_TABLES and np is not None:
        source = arpes_colormaps.get_lut(name).astype(np.float64)     # 64 .. 256 entries: resampled to 256
        t = np.linspace(0.0, len(source) - 1.0, 256)
        return np.column_stack([np.interp(t, np.arange(len(source)), source[:, c]) for c in range(3)]).round() \
            .astype(np.uint8)
    anchors = [QColor(c) for c in COLOUR_TABLES.get(name, COLOUR_TABLES[DEFAULT_TABLE])]
    out = []
    for i in range(256):
        t = i / 255.0 * (len(anchors) - 1)
        k = min(int(t), len(anchors) - 2)
        f = t - k
        a, b = anchors[k], anchors[k + 1]
        out.append((int(a.red() + f * (b.red() - a.red())), int(a.green() + f * (b.green() - a.green())),
                    int(a.blue() + f * (b.blue() - a.blue()))))
    return np.array(out, dtype=np.uint8) if np is not None else out


def nice_ticks(low, high, count=6):
    """Round tick values between low and high."""
    if not (math.isfinite(low) and math.isfinite(high)) or high == low:
        return [low]
    if high < low:
        low, high = high, low
    raw = (high - low) / max(1, count)
    power = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * power
        if step >= raw:
            break
    first = math.ceil(low / step) * step
    ticks, value = [], first
    while value <= high + step * 1e-6 and len(ticks) < 50:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _fmt(value):
    if value == 0:
        return "0"
    if abs(value) >= 1000 or abs(value) < 0.01:
        return "%.3g" % value
    return ("%.4f" % value).rstrip("0").rstrip(".")


CLIP_PAIRS = [(0.5, 99.5), (1.0, 99.0), (2.0, 98.0), (5.0, 95.0), (0.0, 100.0)]
SAMPLE = 200000                                         # values used for the percentiles


class ImageView(QWidget):
    clicked = pyqtSignal(float, float)
    dragged = pyqtSignal(float, float, float, float)    # a rectangle drawn with the mouse: start x, y, end x, y
    levelsChanged = pyqtSignal(float, float)            # the colour window, in data units

    def __init__(self, empty_text="No data yet"):
        super(ImageView, self).__init__()
        self.setMinimumSize(260, 220)
        self.setMouseTracking(True)
        self.empty_text = empty_text
        self.table, self.flip = DEFAULT_TABLE, False
        self.min_pct, self.max_pct, self.gamma = 0.0, 100.0, 1.0
        self.data_range = (0.0, 1.0)
        self._lut = _lut(self.table)
        self.data = None
        self.x_axis = self.y_axis = None
        self.labels = ("", "")
        self.title = ""
        self.markers = {"x": None, "y": None}
        self.overlay_lines = []                         # persistent [(x0, y0, x1, y1, label), ...] in axis units
        self.overlay_points = []                        # persistent [(x, y, label), ...] in axis units
        self.inverted = (False, False)                  # (horizontal, vertical) axis drawn reversed
        self.equal_aspect = False                       # one axis unit is as long on the screen in x as in y
        self.hover = ""
        self.describe = None                            # describe(ix, iy) -> text of the point of a pixel, or None
        self._image, self._range = None, (0.0, 1.0)

    # ---- public ------------------------------------------------------------
    def clear(self, text=None):
        self.data, self._image, self.title = None, None, ""
        self.describe = None
        if text is not None:
            self.empty_text = text
        self.update()

    def set_table(self, name, flip=None):
        """A colour map of TABLE_NAMES (ours and ARPES viewer's), reversed with flip (None: unchanged)."""
        self.table = name if name in TABLE_NAMES else DEFAULT_TABLE
        if flip is not None:
            self.flip = bool(flip)
        self._lut = _lut(self.table, self.flip)
        self._render()

    def set_window_percent(self, low, high):
        """Colour window as percentages of the image's range (0 .. 100)."""
        low, high = max(0.0, float(low)), min(100.0, float(high))
        if high > low:
            self.min_pct, self.max_pct = low, high
            self._render()

    def set_gamma(self, gamma):
        gamma = float(gamma)
        if gamma > 0:
            self.gamma = gamma
            self._render()

    def clip(self, low, high):
        """Window from a percentile pair of the values (0, 100 = no clipping)."""
        if low <= 0.0 and high >= 100.0:
            self.set_window_percent(0.0, 100.0)
            return
        if self.data is None:
            return
        flat = self.data.ravel()
        step = max(1, -(-flat.size // SAMPLE))
        sample = flat[::step]
        sample = sample[np.isfinite(sample)]
        if sample.size < 2:
            return
        a, b = (float(v) for v in np.percentile(sample, [low, high]))
        lo, hi = self.data_range
        span = (hi - lo) or 1.0
        self.set_window_percent(100.0 * (a - lo) / span, 100.0 * (b - lo) / span)

    def set_data(self, array, x_axis=None, y_axis=None, x_label="", y_label="", title=""):
        if np is None or array is None:
            self.clear()
            return
        arr = np.asarray(array, dtype=np.float32)
        if arr.ndim != 2 or arr.size == 0:
            self.clear()
            return
        self.data = arr
        self.x_axis = self._axis(x_axis, arr.shape[1])
        self.y_axis = self._axis(y_axis, arr.shape[0])
        self.labels, self.title = (x_label, y_label), title
        self._render()

    def set_inverted(self, x=False, y=False):
        """Draw the horizontal axis large to small (x) / the vertical axis small to large going down (y)."""
        value = (bool(x), bool(y))
        if value != self.inverted:
            self.inverted = value
            self._render()

    def set_marker(self, y=None, x=None):
        self.markers = {"x": x, "y": y}
        self.update()

    def set_overlay_lines(self, lines):
        """Persistent lines [(x0, y0, x1, y1, label), ...] drawn in axis coordinates."""
        self.overlay_lines = [tuple(item) for item in (lines or [])]
        self.update()

    def set_overlay_points(self, points):
        """Persistent labelled points [(x, y, label), ...] drawn in axis coordinates."""
        self.overlay_points = [tuple(item) for item in (points or [])]
        self.update()

    # ---- helpers -------------------------------------------------------------
    @staticmethod
    def _axis(spec, n):
        if not spec:
            return [0.0, 1.0, n]
        first, step = float(spec[0]), float(spec[1]) or 1.0
        return [first, step, n]

    def _render(self):
        if self.data is None:
            self.update()
            return
        arr = self.data
        with np.errstate(all="ignore"):
            dmin, dmax = float(np.nanmin(arr)), float(np.nanmax(arr))
        if not (np.isfinite(dmin) and np.isfinite(dmax)):
            dmin, dmax = 0.0, 1.0
        if dmax <= dmin:
            dmax = dmin + 1.0
        self.data_range = (dmin, dmax)
        low = dmin + (dmax - dmin) * self.min_pct / 100.0
        high = dmin + (dmax - dmin) * self.max_pct / 100.0
        if high <= low:
            high = low + 1e-12
        self._range = (low, high)
        scaled = np.clip((np.nan_to_num(arr, nan=low) - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)
        lut = self._lut
        if self.gamma != 1.0:                           # gamma through the colour table, not the image
            lut = lut[np.round(255.0 * (np.arange(256) / 255.0) ** self.gamma).astype(np.intp)]
        # row 0 of the array = first y value = bottom of the picture
        rgb = lut[scaled[::-1, :]]
        missing = ~np.isfinite(arr[::-1, :])
        if missing.any():                               # not measured (yet), or outside the cut: light grey
            rgb[missing] = (226, 230, 236)
        if self.x_axis[1] < 0:
            rgb = rgb[:, ::-1]
        if self.y_axis[1] < 0:
            rgb = rgb[::-1, :]
        if self.inverted[0]:
            rgb = rgb[:, ::-1]
        if self.inverted[1]:
            rgb = rgb[::-1, :]
        rgb = np.ascontiguousarray(rgb)
        h, w = rgb.shape[0], rgb.shape[1]
        self._buffer = rgb                              # QImage does not own the memory
        self._image = QImage(self._buffer.data, w, h, 3 * w, QImage.Format_RGB888)
        self.levelsChanged.emit(low, high)
        self.update()

    def _extent(self, spec):
        """(low, high) edges in axis units (pixel centres at first + i*step)."""
        first, step, n = spec
        a, b = first - step / 2.0, first + (n - 0.5) * step
        return (min(a, b), max(a, b))

    def set_equal_aspect(self, on):
        """Fix the axis ratio 1:1: the picture keeps the shape of its axis ranges (a unit of x as long as a unit
        of y on the screen) and is centred in the free space. Off: the picture fills the space."""
        if bool(on) != self.equal_aspect:
            self.equal_aspect = bool(on)
            self.update()

    def _area(self):
        area = QRectF(self.rect()).adjusted(58, 24 if self.title else 10, -12, -42)
        if self.equal_aspect and self.data is not None and area.width() > 1 and area.height() > 1:
            x0, x1 = self._extent(self.x_axis)
            y0, y1 = self._extent(self.y_axis)
            span_x, span_y = abs(x1 - x0), abs(y1 - y0)
            if span_x > 0 and span_y > 0:
                scale = min(area.width() / span_x, area.height() / span_y)
                width, height = span_x * scale, span_y * scale
                area = QRectF(area.left() + (area.width() - width) / 2.0,
                              area.top() + (area.height() - height) / 2.0, width, height)
        return area

    def _to_axis(self, pos):
        area = self._area()
        if self.data is None or not area.contains(QPointF(pos)):
            return None
        x0, x1 = self._extent(self.x_axis)
        y0, y1 = self._extent(self.y_axis)
        fx = (pos.x() - area.left()) / area.width()
        fy = (area.bottom() - pos.y()) / area.height()      # 0 at the bottom
        if self.inverted[0]:
            fx = 1.0 - fx
        if self.inverted[1]:
            fy = 1.0 - fy
        return x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)

    def _px(self, area, value, x0, x1):
        f = (value - x0) / ((x1 - x0) or 1)
        return area.left() + (1.0 - f if self.inverted[0] else f) * area.width()

    def _py(self, area, value, y0, y1):
        f = (value - y0) / ((y1 - y0) or 1)
        return area.bottom() - (1.0 - f if self.inverted[1] else f) * area.height()

    def pixel_of(self, x, y):
        """(ix, iy) of the pixel under the axis values x, y, or None."""
        if self.data is None:
            return None
        ix = int(round((x - self.x_axis[0]) / self.x_axis[1]))
        iy = int(round((y - self.y_axis[0]) / self.y_axis[1]))
        if 0 <= iy < self.data.shape[0] and 0 <= ix < self.data.shape[1]:
            return ix, iy
        return None

    def _value_at(self, x, y):
        pixel = self.pixel_of(x, y)
        return None if pixel is None else float(self.data[pixel[1], pixel[0]])

    # ---- events --------------------------------------------------------------
    def set_draw(self, mode):
        """The drawing tool: "box", "line", "free_line" or None (no tool: a click selects a point, as before)."""
        self.drag_mode = mode
        self._drag_start, self._drag_rect, self._drag_line = None, None, None
        self.setCursor(Qt.CrossCursor if mode else Qt.ArrowCursor)
        self.update()

    def clear_drawing(self):
        self._drag_rect, self._drag_line = None, None
        self.update()

    @staticmethod
    def _snapped(start, pos):
        """The end of a line drawn from `start`: horizontal or vertical, whichever the mouse went more."""
        from PyQt5.QtCore import QPoint
        if abs(pos.x() - start.x()) >= abs(pos.y() - start.y()):
            return QPoint(pos.x(), start.y())
        return QPoint(start.x(), pos.y())

    def _clamped(self, pos):
        """The axis values of a screen position, held inside the image."""
        area = self._area()
        x = min(max(pos.x(), area.left()), area.right())
        y = min(max(pos.y(), area.top()), area.bottom())
        return self._to_axis(QPointF(x, y).toPoint()) or self._to_axis(QPointF(area.center()).toPoint())

    def mouseMoveEvent(self, event):
        start = getattr(self, "_drag_start", None)
        if start is not None and getattr(self, "drag_mode", None):
            if (event.pos() - start).manhattanLength() > 6:
                if self.drag_mode == "line":           # horizontal or vertical only (owner 2026-12-16)
                    self._drag_line = (QPointF(start), QPointF(self._snapped(start, event.pos())))
                elif self.drag_mode == "free_line":    # arbitrary angle (e.g. drift reference boundary)
                    self._drag_line = (QPointF(start), QPointF(event.pos()))
                else:
                    self._drag_rect = QRectF(QPointF(start), QPointF(event.pos())).normalized()
                self.update()
        got = self._to_axis(event.pos())
        pixel = None if got is None else self.pixel_of(*got)
        if got is None:
            text = ""
        elif pixel is not None:                         # the exact values of the pixel, not the mouse position
            ix, iy = pixel
            text = self.describe(ix, iy) if self.describe is not None else None
            if not text:
                value = float(self.data[iy, ix])
                text = "%s %s   %s %s   value %s" % (
                    self.labels[0] or "x", _fmt(self.x_axis[0] + ix * self.x_axis[1]), self.labels[1] or "y",
                    _fmt(self.y_axis[0] + iy * self.y_axis[1]), "-" if not np.isfinite(value) else "%.4g" % value)
        else:
            text = ""
        if text != self.hover:
            self.hover = text
            self.update()

    def leaveEvent(self, event):
        self.hover = ""
        self.update()

    def mousePressEvent(self, event):
        got = self._to_axis(event.pos())
        if got is None or event.button() != Qt.LeftButton:
            return
        if getattr(self, "drag_mode", None):            # a drawing tool: the press starts the drawing only
            self._drag_start, self._drag_rect, self._drag_line = event.pos(), None, None
            self.update()
            return
        self.clicked.emit(got[0], got[1])

    def mouseReleaseEvent(self, event):
        start = getattr(self, "_drag_start", None)
        self._drag_start = None
        if start is None or not getattr(self, "drag_mode", None):
            return
        if getattr(self, "_drag_rect", None) is None and getattr(self, "_drag_line", None) is None:
            return                                      # a click with a tool set: nothing drawn
        end = self._snapped(start, event.pos()) if self.drag_mode == "line" else event.pos()
        a, b = self._clamped(start), self._clamped(end)
        if a is not None and b is not None:
            if self.drag_mode == "line":                # exactly along one axis
                if abs(end.x() - start.x()) >= abs(end.y() - start.y()):
                    b = (b[0], a[1])
                else:
                    b = (a[0], b[1])
            self.dragged.emit(a[0], a[1], b[0], b[1])

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#ffffff"))
        p.setPen(QPen(QColor(style.BORDER)))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.data is None or self._image is None:
            p.setPen(QColor(style.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
            p.end()
            return
        area = self._area()
        p.drawImage(area, self._image)
        p.setPen(QPen(QColor(style.TEXT)))
        p.drawRect(area)
        small = QFont(p.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() - 1))
        p.setFont(small)
        fm = p.fontMetrics()
        x0, x1 = self._extent(self.x_axis)
        y0, y1 = self._extent(self.y_axis)
        for value in nice_ticks(x0, x1):
            px = self._px(area, value, x0, x1)
            p.drawLine(QPointF(px, area.bottom()), QPointF(px, area.bottom() + 4))
            text = _fmt(value)
            p.drawText(QPointF(px - fm.horizontalAdvance(text) / 2.0, area.bottom() + 5 + fm.ascent()), text)
        for value in nice_ticks(y0, y1):
            py = self._py(area, value, y0, y1)
            p.drawLine(QPointF(area.left() - 4, py), QPointF(area.left(), py))
            text = _fmt(value)
            p.drawText(QPointF(area.left() - 6 - fm.horizontalAdvance(text), py + fm.ascent() / 2.5), text)
        p.drawText(QRectF(area.left(), area.bottom() + 6 + fm.height(), area.width(), fm.height() + 2),
                   Qt.AlignHCenter, self.labels[0])
        p.save()
        p.translate(max(12.0, area.left() - 46.0), area.center().y())
        p.rotate(-90)
        p.drawText(QRectF(-area.height() / 2.0, -fm.height() + 4, area.height(), fm.height() + 2), Qt.AlignHCenter,
                   self.labels[1])
        p.restore()
        if self.title:
            p.drawText(QRectF(area.left(), 3, area.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.drawText(QRectF(area.left(), 3, area.width(), 18), Qt.AlignRight | Qt.AlignVCenter,
                   "colour %.4g .. %.4g" % self._range)
        pen = QPen(QColor("#22d3ee"), 1.5, Qt.DashLine)
        p.setPen(pen)
        if self.markers.get("y") is not None and y0 <= self.markers["y"] <= y1:
            py = self._py(area, self.markers["y"], y0, y1)
            p.drawLine(QPointF(area.left(), py), QPointF(area.right(), py))
        if self.markers.get("x") is not None and x0 <= self.markers["x"] <= x1:
            px = self._px(area, self.markers["x"], x0, x1)
            p.drawLine(QPointF(px, area.top()), QPointF(px, area.bottom()))
        if self.overlay_lines:
            p.save()
            p.setClipRect(area)
            for item in self.overlay_lines:
                lx0, ly0, lx1, ly1 = (float(item[0]), float(item[1]), float(item[2]), float(item[3]))
                tag = str(item[4]) if len(item) > 4 and item[4] else ""
                p0 = QPointF(self._px(area, lx0, x0, x1), self._py(area, ly0, y0, y1))
                p1 = QPointF(self._px(area, lx1, x0, x1), self._py(area, ly1, y0, y1))
                p.setPen(QPen(QColor("#76ff03"), 2.2))
                p.drawLine(p0, p1)
                p.drawEllipse(p0, 3.0, 3.0)
                p.drawEllipse(p1, 3.0, 3.0)
                if tag:
                    mid = QPointF(0.5 * (p0.x() + p1.x()) + 4.0, 0.5 * (p0.y() + p1.y()) - 4.0)
                    tbox = QRectF(mid.x(), mid.y() - fm.height(), fm.horizontalAdvance(tag) + 6, fm.height() + 2)
                    p.fillRect(tbox, QColor(0, 0, 0, 165))
                    p.setPen(QColor("#76ff03"))
                    p.drawText(tbox, Qt.AlignCenter, tag)
            p.restore()
        if self.overlay_points:
            p.save()
            p.setClipRect(area)
            palette = ("#22d3ee", "#f59e0b", "#ec4899")
            for idx, item in enumerate(self.overlay_points):
                px_val, py_val = float(item[0]), float(item[1])
                tag = str(item[2]) if len(item) > 2 and item[2] else ("P%d" % (idx + 1))
                col = QColor(palette[idx % len(palette)])
                pt = QPointF(self._px(area, px_val, x0, x1), self._py(area, py_val, y0, y1))
                p.setPen(QPen(col, 2.0))
                p.drawEllipse(pt, 5.0, 5.0)
                p.drawLine(QPointF(pt.x() - 8.0, pt.y()), QPointF(pt.x() + 8.0, pt.y()))
                p.drawLine(QPointF(pt.x(), pt.y() - 8.0), QPointF(pt.x(), pt.y() + 8.0))
                tbox = QRectF(pt.x() + 7.0, pt.y() - fm.height() - 2.0, fm.horizontalAdvance(tag) + 6, fm.height() + 2)
                p.fillRect(tbox, QColor(0, 0, 0, 175))
                p.setPen(col)
                p.drawText(tbox, Qt.AlignCenter, tag)
            p.restore()
        if getattr(self, "_drag_rect", None) is not None:
            p.setPen(QPen(QColor("#ffffff"), 1.5, Qt.DashLine))
            p.drawRect(self._drag_rect.intersected(area))
        if getattr(self, "_drag_line", None) is not None:
            p.setPen(QPen(QColor("#ffffff"), 2.0))
            p.drawLine(*self._drag_line)
            for end in self._drag_line:
                p.drawEllipse(end, 3.0, 3.0)
        if self.hover:
            p.setPen(QColor(style.TEXT))
            box = QRectF(area.left() + 4, area.top() + 4, fm.horizontalAdvance(self.hover) + 10, fm.height() + 4)
            p.fillRect(box, QColor(255, 255, 255, 215))
            p.drawText(box, Qt.AlignCenter, self.hover)
        p.end()


class LevelBar(QWidget):
    """Min% / Max% / Gamma / Clip for one ImageView (as the level bar of ARPES viewer)."""

    def __init__(self, view):
        super(LevelBar, self).__init__()
        self.view = view
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.boxes = {}
        for key, text, value, low, high, step, tip in (
                ("min", "Min%", view.min_pct, 0.0, 100.0, 1.0, "Lower end of the colour scale, as a percentage "
                 "of this image's range."),
                ("max", "Max%", view.max_pct, 0.0, 100.0, 1.0, "Upper end of the colour scale, as a percentage "
                 "of this image's range."),
                ("gamma", "Gamma", view.gamma, 0.05, 5.0, 0.1, "Intensity exponent inside the colour window: below "
                 "1 lifts weak features out of the background, above 1 suppresses them. Display only.")):
            row.addWidget(QLabel(text))
            box = QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(2)
            box.setSingleStep(step)
            box.setValue(value)
            box.setKeyboardTracking(False)
            box.setMaximumWidth(70)
            box.setToolTip(tip)
            box.valueChanged.connect(self._typed)
            row.addWidget(box)
            self.boxes[key] = box
        self.clip_button = QPushButton("Clip")
        self.clip_button.setMaximumWidth(46)
        self.clip_button.setToolTip("Min% / Max% at the 1st and 99th percentile of the values (hot pixels out). "
                                    "Right-click for other pairs.")
        self.clip_button.clicked.connect(lambda: self._clip(1.0, 99.0))
        self.clip_button.setContextMenuPolicy(Qt.CustomContextMenu)
        self.clip_button.customContextMenuRequested.connect(self._clip_menu)
        row.addWidget(self.clip_button)
        self.levels = QLabel("")
        self.levels.setObjectName("muted")
        row.addWidget(self.levels, 1)
        view.levelsChanged.connect(lambda lo, hi: self.levels.setText("%.4g .. %.4g" % (lo, hi)))

    def _typed(self, _value):
        self.view.set_gamma(self.boxes["gamma"].value())
        low, high = self.boxes["min"].value(), self.boxes["max"].value()
        if high > low:
            self.view.set_window_percent(low, high)

    def _clip(self, low, high):
        self.view.clip(low, high)
        for key, value in (("min", self.view.min_pct), ("max", self.view.max_pct)):
            box = self.boxes[key]
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)

    def _clip_menu(self, position):
        menu = QMenu(self.clip_button)
        actions = {menu.addAction("%g%% - %g%%" % pair): pair for pair in CLIP_PAIRS}
        chosen = menu.exec_(self.clip_button.mapToGlobal(position))
        if chosen in actions:
            self._clip(*actions[chosen])
