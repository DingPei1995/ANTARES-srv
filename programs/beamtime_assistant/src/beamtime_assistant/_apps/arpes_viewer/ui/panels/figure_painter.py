"""FigurePainter and Qt paint-device helpers extracted from ui.panels.figure."""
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
PEN_STYLES = {"solid": Qt.SolidLine, "dashed": Qt.DashLine,
              "dotted": Qt.DotLine, "dashdot": Qt.DashDotLine}

#: where a thing can sit inside a panel
CORNERS = ("top left", "top right", "bottom left", "bottom right",
           "top center", "bottom center")


# --------------------------------------------------------------------------
# Painting
# --------------------------------------------------------------------------
class FigurePainter:
    """Draws a :class:`nf.Figure`.

    ``scale`` is device units per millimetre: ``dpi / 25.4`` for a raster,
    ``72 / 25.4`` for a PDF in points. Fonts are sized in device units from
    their point size for the same reason -- one conversion, applied once.
    """

    def __init__(self, figure: Figure):
        self.figure = figure
        #: device units per mm to generate the data raster at; None means
        #: the figure's own dpi (see :meth:`_raster`)
        self._raster_scale = None
        #: draw the empty slots (on screen only: never in a file)
        self.placeholders = False

    # -- sizes -------------------------------------------------------------
    def size_mm(self):
        width, height, _rects = self.figure.layout()
        return width, height

    def pixel_size(self, dpi: float = None):
        dpi = float(dpi or self.figure.style.dpi)
        width, height = self.size_mm()
        scale = dpi / nf.MM_PER_INCH
        return max(int(round(width * scale)), 1), max(int(round(height * scale)), 1)

    # -- small helpers ------------------------------------------------------
    def _font(self, size_pt: float, scale: float, bold: bool = False) -> QFont:
        font = QFont(self.figure.style.font)
        font.setPixelSize(max(1, int(round(pt_to_mm(size_pt) * scale))))
        font.setBold(bool(bold))
        return font

    def _pen(self, color, width_pt: float, scale: float, style="solid") -> QPen:
        pen = QPen(QColor(color))
        pen.setWidthF(max(pt_to_mm(width_pt) * scale, 0.1))
        pen.setStyle(PEN_STYLES.get(style, Qt.SolidLine))
        pen.setCapStyle(Qt.FlatCap)
        return pen

    @staticmethod
    def _runs_width(painter, runs, base: QFont, small: QFont) -> float:
        total = 0.0
        for text, kind in runs:
            painter.setFont(base if kind == "base" else small)
            total += QFontMetricsF(painter.font()).horizontalAdvance(text)
        return total

    def _draw_markup(self, painter, x, y, text, size_pt, scale, color,
                     anchor="left", bold=False, rotate=0.0):
        """Draw a label with ``_``/``^`` honoured, anchored at ``(x, y)``
        on its baseline. Returns the width drawn."""
        runs = parse_markup(text)
        if not runs:
            return 0.0
        base = self._font(size_pt, scale, bold)
        small = self._font(size_pt * 0.72, scale, bold)
        painter.save()
        painter.setPen(QPen(QColor(color)))
        if rotate:
            painter.translate(x, y)
            painter.rotate(rotate)
            x = y = 0.0
        width = self._runs_width(painter, runs, base, small)
        cursor = x - (width / 2 if anchor == "center" else width if anchor == "right" else 0)
        shift = 0.34 * base.pixelSize()
        for run, kind in runs:
            painter.setFont(base if kind == "base" else small)
            offset = 0.0 if kind == "base" else (shift if kind == "sub" else -shift * 1.15)
            painter.drawText(QPointF(cursor, y + offset), run)
            cursor += QFontMetricsF(painter.font()).horizontalAdvance(run)
        painter.restore()
        return width

    def _markup_width(self, painter, text, size_pt, scale, bold=False) -> float:
        runs = parse_markup(text)
        return self._runs_width(painter, runs, self._font(size_pt, scale, bold),
                                self._font(size_pt * 0.72, scale, bold))

    @staticmethod
    def label_centre(centre: float, width: float, page_width: float = None) -> float:
        """Where to centre an axis label of ``width``: under its panel, but
        moved in rather than cut off when it is wider than the panel and the
        panel is at the edge of the page -- "Angle, deflector (de" on the
        right-hand column of a narrow figure."""
        if not page_width or width >= page_width:
            return centre
        return float(min(max(centre, width / 2.0), page_width - width / 2.0))

    @staticmethod
    def _ticks(lo, hi, step, target=4):
        if step and step > 0:
            first = np.ceil(lo / step - 1e-9) * step
            n = int(np.floor((hi - first) / step + 1e-9)) + 1
            values = first + step * np.arange(max(n, 0))
            return values[(values >= lo - 1e-9) & (values <= hi + 1e-9)], step
        return export.tick_values(lo, hi, target)

    # -- the whole figure ---------------------------------------------------
    def paint(self, painter: QPainter, scale: float, selection: int = None):
        """Draw at ``scale`` device units per millimetre. ``selection``
        outlines one panel; exports pass None so the marker never reaches a
        file."""
        figure = self.figure
        style = figure.style
        width, height, rects = figure.layout()
        self._page_width = width * scale
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.fillRect(QRectF(0, 0, width * scale, height * scale),
                         QColor(style.background))

        self._align_labels(rects, scale)
        for rect in rects:
            self._paint_panel(painter, figure.panels[rect["index"]], rect,
                              scale, rect["index"])
        self._draw_zoom_marks(painter, rects, scale)
        for shape in getattr(figure, "shapes", ()):
            self.paint_shape(painter, shape, scale)
        if figure.title:
            self._draw_markup(
                painter, width * scale / 2,
                (style.margin_top_mm * 0.9) * scale,
                figure.title, (style.label_pt or style.font_pt) + 1, scale,
                style.axis_color, anchor="center", bold=True)
        if selection is not None and 0 <= selection < len(rects):
            rect = rects[selection]
            pen = QPen(QColor("#2ca6cd"))
            pen.setWidthF(max(1.2, 0.25 * scale))
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF((rect["x"] - 0.6) * scale, (rect["y"] - 0.6) * scale,
                                    (rect["w"] + 1.2) * scale, (rect["h"] + 1.2) * scale))

    # -- one panel ----------------------------------------------------------
    def _paint_panel(self, painter, panel: Panel, rect, scale, index):
        """One panel, in its own font size when it has one (the figure's
        sizes are swapped for the panel's while it is drawn)."""
        style = self.figure.style
        if not panel.font_pt:
            return self._paint_panel_body(painter, panel, rect, scale, index)
        kept = (style.font_pt, style.tick_pt, style.label_pt,
                style.annotation_pt, style.panel_label_pt)
        style.font_pt = float(panel.font_pt)
        style.tick_pt = style.label_pt = style.annotation_pt = 0.0
        style.panel_label_pt = kept[4] or (kept[0] + 1)
        try:
            return self._paint_panel_body(painter, panel, rect, scale, index)
        finally:
            (style.font_pt, style.tick_pt, style.label_pt,
             style.annotation_pt, style.panel_label_pt) = kept

    def _paint_panel_body(self, painter, panel: Panel, rect, scale, index):
        figure, style = self.figure, self.figure.style
        (x0, x1), (y0, y1) = figure.panel_ranges(panel)
        levels = figure.panel_levels(panel)
        box = QRectF(rect["x"] * scale, rect["y"] * scale,
                     rect["w"] * scale, rect["h"] * scale)

        if panel.data.kind == "empty":
            self._paint_empty(painter, panel, box, scale)
            return
        if panel.data.kind == "picture":
            self._paint_picture(painter, panel, box, scale)
            return
        if panel.data.kind == "scene3d":
            self._paint_scene_panel(painter, panel, box, scale, levels)
            return
        self._draw_image(painter, panel, box, (x0, x1), (y0, y1), levels, scale)
        painter.setClipRect(box)
        self._draw_overlays(painter, panel, box, (x0, x1), (y0, y1), scale)
        painter.setClipping(False)

        self._draw_frame_and_ticks(painter, panel, rect, box, scale, index,
                                   (x0, x1), (y0, y1))
        if panel.inset is not None:
            self._draw_inset(painter, panel, box, scale, levels)
        if panel.scale_bar is not None:
            self._draw_scale_bar(painter, panel, box, scale, (x0, x1))
        if panel.colorbar:
            self._draw_colorbar(painter, panel, rect, box, scale, levels)
        self._draw_panel_label(painter, panel, box, scale)

    def _paint_empty(self, painter, panel, box, scale):
        """An empty slot: a dashed outline with its letter on screen, and
        nothing at all in a file."""
        if not self.placeholders:
            return
        pen = QPen(QColor("#9aa3ad"))
        pen.setWidthF(max(1.0, 0.25 * scale))
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor(240, 243, 247, 160)))
        painter.drawRect(box)
        size = 7.0 if box.width() / scale > 18 else 5.0
        text = ("empty — double-click to load" if box.width() / scale > 45
                else "empty")
        self._draw_markup(painter, box.center().x(),
                          box.center().y() + pt_to_mm(size) * scale / 3,
                          text, size, scale, "#7a828b", anchor="center")
        self._draw_panel_label(painter, panel, box, scale)

    def _paint_picture(self, painter, panel, box, scale):
        """A picture from a file, as large as fits the frame without
        changing its shape, centred in it."""
        rgba = np.ascontiguousarray(panel.data.array, dtype=np.uint8)
        if rgba.ndim == 3 and rgba.shape[0] > 0 and rgba.shape[1] > 0:
            height, width = rgba.shape[:2]
            image = QImage(rgba.data, width, height, width * 4,
                           QImage.Format_RGBA8888)
            fit = min(box.width() / width, box.height() / height)
            target = QRectF(0, 0, width * fit, height * fit)
            target.moveCenter(box.center())
            painter.drawImage(target, image)
        self._draw_panel_label(painter, panel, box, scale)

    def _draw_zoom_marks(self, painter, rects, scale):
        """On each panel an inset magnifies, a dashed box round the region
        the inset shows."""
        figure, style = self.figure, self.figure.style
        boxes = {figure.panels[r["index"]].uid: r for r in rects}
        for panel in figure.panels:
            if panel.role != "inset" or not panel.zoom_of:
                continue
            host = figure.panel_by_uid(panel.zoom_of)
            rect = boxes.get(panel.zoom_of)
            if host is None or rect is None or not host.data.is_plot():
                continue
            box = QRectF(rect["x"] * scale, rect["y"] * scale,
                         rect["w"] * scale, rect["h"] * scale)
            xr, yr = figure.panel_ranges(host)
            (a0, a1), (b0, b1) = panel.ranges()
            corner0 = self._map_point(box, host, xr, yr, a0, b0)
            corner1 = self._map_point(box, host, xr, yr, a1, b1)
            painter.save()
            painter.setClipRect(box)
            painter.setPen(self._pen(style.axis_color if style.axis_color != "#000000"
                                     else "#ffffff", style.axis_width_pt, scale,
                                     "dashed"))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(corner0, corner1).normalized())
            painter.restore()

    def paint_shape(self, painter, shape, scale):
        """One arrow, line, box, ellipse or note of the page (mm -> device
        units by ``scale``)."""
        style = self.figure.style
        start = QPointF(shape.x0 * scale, shape.y0 * scale)
        end = QPointF(shape.x1 * scale, shape.y1 * scale)
        painter.save()
        if shape.kind == "text":
            size = shape.size_pt or style.annotation_pt or style.font_pt
            self._draw_markup(painter, start.x(), start.y(), shape.text or "text",
                              size, scale, shape.color, bold=shape.bold)
            painter.restore()
            return
        pen = self._pen(shape.color, shape.width_pt, scale, shape.style)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        if shape.kind in ("rect", "ellipse"):
            painter.setBrush(QBrush(QColor(shape.fill)) if shape.fill else Qt.NoBrush)
            area = QRectF(start, end).normalized()
            if shape.kind == "rect":
                painter.drawRect(area)
            else:
                painter.drawEllipse(area)
        elif shape.kind == "line":
            painter.drawLine(start, end)
        elif shape.kind == "arrow":
            self._page_arrow(painter, start, end, shape, scale)
        painter.restore()

    def _page_arrow(self, painter, start, end, shape, scale):
        vector = np.array([end.x() - start.x(), end.y() - start.y()])
        length = float(np.hypot(*vector))
        if length < 1e-6:
            return
        unit = vector / length
        head = min(shape.head_mm * scale, 0.45 * length)
        normal = np.array([-unit[1], unit[0]]) * head * 0.38
        tips = [(end, unit)] + ([(start, -unit)] if shape.double else [])
        a = QPointF(start.x() + unit[0] * head, start.y() + unit[1] * head) \
            if shape.double else start
        b = QPointF(end.x() - unit[0] * head, end.y() - unit[1] * head)
        painter.drawLine(a, b)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(shape.color)))
        for tip, direction in tips:
            base = QPointF(tip.x() - direction[0] * head, tip.y() - direction[1] * head)
            painter.drawPolygon(QPolygonF([
                tip, QPointF(base.x() + normal[0], base.y() + normal[1]),
                QPointF(base.x() - normal[0], base.y() - normal[1])]))

    def text_box(self, shape, scale):
        """Where a note is drawn, in device units, for picking it."""
        style = self.figure.style
        size = shape.size_pt or style.annotation_pt or style.font_pt
        font = self._font(size, scale, shape.bold)
        metrics = QFontMetricsF(font)
        width = max(metrics.horizontalAdvance(nf.plain_text(shape.text or "text")), 4.0)
        return QRectF(shape.x0 * scale, shape.y0 * scale - metrics.ascent(),
                      width, metrics.height())

    def _paint_scene_panel(self, painter, panel, box, scale, levels):
        """A 3-D view (ui.panels.volume) as a panel: drawn by the same code
        as on screen, with this figure's font, sizes and line width, so its
        axes are labelled like every other panel's. No frame -- the axes are
        in the picture -- but notes, arrows, a colour bar, the title and the
        panel letter as usual."""
        from arpes_viewer.ui.panels.volume import paint_scene

        style = self.figure.style
        tick_pt = style.tick_pt or style.font_pt
        label_pt = style.label_pt or style.font_pt
        painter.save()
        painter.setClipRect(box)
        drawn = paint_scene(panel.data.scene, painter, box,
                    font=self._font(tick_pt, scale),
                    title_font=self._font(label_pt, scale),
                    line_px=max(pt_to_mm(style.axis_width_pt) * scale, 0.5),
                    tick_px=style.tick_len_mm * scale,
                    color=QColor(style.axis_color))
        painter.restore()
        ranges = ((0.0, 1.0), (0.0, 1.0))
        painter.setClipRect(box)
        self._draw_overlays(painter, panel, box, *ranges, scale)
        painter.setClipping(False)
        if panel.title:
            metrics = QFontMetricsF(self._font(label_pt, scale))
            self._draw_markup(painter, box.center().x(),
                              box.top() - metrics.descent(), panel.title,
                              label_pt, scale, style.axis_color, anchor="center")
        if panel.colorbar:
            # against the cube as drawn, not the whole frame round it: as
            # tall as the cube beside it, as wide as the cube under the frame
            # (below the cube's own axis labels)
            against = box
            if drawn is not None:
                drawn = drawn.intersected(box)
                if getattr(panel, "colorbar_position", "right") == "below":
                    against = QRectF(drawn.left(), box.top(), drawn.width(), box.height())
                else:
                    against = QRectF(box.left(), drawn.top(), box.width(), drawn.height())
            self._draw_colorbar(painter, panel, None, against, scale, levels)
        self._draw_panel_label(painter, panel, box, scale)

    #: no raster wider or taller than this, whatever the dpi asks for
    MAX_RASTER = 8000

    def _raster(self, panel, box, x_range, y_range, levels, scale):
        """The panel's data as pixels.

        Sized from the panel's size in *millimetres* times the figure's dpi,
        not from the device units it is being drawn at: that is what puts a
        600-dpi image inside a vector PDF whose own units are points, and
        what keeps a preview cheap without changing the file.
        """
        target = self._raster_scale or (self.figure.style.dpi / nf.MM_PER_INCH)
        width = max(int(round(box.width() / scale * target)), 1)
        height = max(int(round(box.height() / scale * target)), 1)
        width, height = min(width, self.MAX_RASTER), min(height, self.MAX_RASTER)
        try:
            lut = colormaps.get_lut(panel.colormap, flip=panel.flip)
        except Exception:
            lut = colormaps.get_lut("gray")
        return export.render_rgba(
            panel.data.array, panel.data.x, panel.data.y,
            x_range=x_range, y_range=y_range, lut=lut, levels=levels,
            gamma=panel.gamma, width=width, height=height,
            interpolate=panel.smooth, invert_x=panel.invert_x,
            invert_y=panel.invert_y)

    _RASTER_CACHE_MAX = 64

    def _draw_image(self, painter, panel, box, x_range, y_range, levels, scale):
        target = self._raster_scale or (self.figure.style.dpi / nf.MM_PER_INCH)
        width = min(max(int(round(box.width() / scale * target)), 1), self.MAX_RASTER)
        height = min(max(int(round(box.height() / scale * target)), 1), self.MAX_RASTER)
        arr = panel.data.array
        key = (
            id(arr), getattr(arr, "shape", None), width, height,
            tuple(x_range) if x_range is not None else None,
            tuple(y_range) if y_range is not None else None,
            panel.colormap, bool(panel.flip),
            tuple(levels) if levels is not None else None,
            float(panel.gamma), bool(panel.smooth),
            bool(panel.invert_x), bool(panel.invert_y),
        )
        cache = getattr(self, "_raster_cache", None)
        if cache is None:
            cache = self._raster_cache = {}
        entry = cache.get(key)
        if entry is not None and entry[0] is arr:
            image = entry[1]
        else:
            rgba = self._raster(panel, box, x_range, y_range, levels, scale)
            buffer = np.ascontiguousarray(rgba)
            image = QImage(buffer.data, buffer.shape[1], buffer.shape[0],
                           buffer.shape[1] * 4, QImage.Format_RGBA8888).copy()
            if len(cache) >= self._RASTER_CACHE_MAX:
                cache.pop(next(iter(cache)))
            cache[key] = (arr, image)
        painter.drawImage(box, image)

    # -- the axis furniture -------------------------------------------------
    def _draw_frame_and_ticks(self, painter, panel, rect, box, scale, index,
                              x_range, y_range):
        figure, style = self.figure, self.figure.style
        tick_pt = style.tick_pt or style.font_pt
        label_pt = style.label_pt or style.font_pt
        inward = -1.0 if style.tick_direction == "in" else 1.0
        tick = style.tick_len_mm * scale
        gap = 0.35 * pt_to_mm(tick_pt) * scale
        painter.setBrush(Qt.NoBrush)
        painter.setPen(self._pen(style.axis_color, style.axis_width_pt, scale))
        painter.drawRect(box)

        all_sides = style.tick_sides == "all"
        (x0, x1), (y0, y1) = x_range, y_range

        def px(value):
            frac = (value - x0) / (x1 - x0) if x1 > x0 else 0.0
            if panel.invert_x:
                frac = 1.0 - frac
            return box.left() + frac * box.width()

        def py(value):
            frac = (value - y0) / (y1 - y0) if y1 > y0 else 0.0
            if panel.invert_y:
                frac = 1.0 - frac
            return box.bottom() - frac * box.height()

        target_x, target_y = figure.tick_targets(rect["w"], rect["h"])
        x_ticks, x_step = self._ticks(x0, x1, style.x_tick_step, target_x)
        named = [(float(v), str(t)) for v, t in (panel.x_tick_labels or ())]
        if named:
            # A band-structure path: one tick per labelled point, no
            # numbers and no minor ticks between them.
            x_ticks = np.array([v for v, _t in named])
            x_step = 0.0
        y_ticks, y_step = self._ticks(y0, y1, style.y_tick_step, target_y)
        x_fmt, y_fmt = export.tick_format(x_step), export.tick_format(y_step)

        def draw_ticks(values, length):
            for value in values:
                if value < x0 - 1e-9 or value > x1 + 1e-9:
                    continue
                x = px(value)
                painter.drawLine(QPointF(x, box.bottom()),
                                 QPointF(x, box.bottom() + inward * length))
                if all_sides:
                    painter.drawLine(QPointF(x, box.top()),
                                     QPointF(x, box.top() - inward * length))
            return values

        def draw_yticks(values, length):
            for value in values:
                if value < y0 - 1e-9 or value > y1 + 1e-9:
                    continue
                y = py(value)
                painter.drawLine(QPointF(box.left(), y),
                                 QPointF(box.left() - inward * length, y))
                if all_sides:
                    painter.drawLine(QPointF(box.right(), y),
                                     QPointF(box.right() + inward * length, y))

        draw_ticks(x_ticks, tick)
        draw_yticks(y_ticks, tick)
        if style.minor_ticks > 0:
            minor = style.minor_ticks
            sub_x = np.concatenate([x_ticks + x_step * (i + 1) / (minor + 1)
                                    for i in range(minor)]
                                   + [x_ticks - x_step * (i + 1) / (minor + 1)
                                      for i in range(minor)]) if (
                x_ticks.size and not named) else np.zeros(0)
            sub_y = np.concatenate([y_ticks + y_step * (i + 1) / (minor + 1)
                                    for i in range(minor)]
                                   + [y_ticks - y_step * (i + 1) / (minor + 1)
                                      for i in range(minor)]) if y_ticks.size else y_ticks
            draw_ticks(sub_x, tick * 0.55)
            draw_yticks(sub_y, tick * 0.55)

        metrics = QFontMetricsF(self._font(tick_pt, scale))
        outward = tick if style.tick_direction == "out" else 0.0
        inner_numbers = bool(getattr(style, "inner_tick_numbers", False)) \
            and panel.data.is_plot() and panel.role != "inset"
        x_title = figure.shows_x_labels(index)
        if x_title or inner_numbers:
            baseline = box.bottom() + outward + gap + metrics.ascent()
            names = dict(named)
            for value in x_ticks:
                text = names.get(float(value), None) if named else None
                self._draw_markup(painter, px(value), baseline,
                                  x_fmt % value if text is None else text,
                                  tick_pt, scale, style.axis_color, anchor="center")
        if x_title:
            label_width = self._markup_width(painter, panel.label_x(), label_pt, scale)
            self._draw_markup(painter,
                              self.label_centre(box.center().x(), label_width,
                                                getattr(self, "_page_width", None)),
                              baseline + 1.25 * metrics.height(),
                              panel.label_x(), label_pt, scale, style.axis_color,
                              anchor="center")
        y_title = figure.shows_y_labels(index)
        if y_title or inner_numbers:
            widest = 0.0
            for value in y_ticks:
                text = y_fmt % value
                widest = max(widest, self._markup_width(painter, text, tick_pt, scale))
                self._draw_markup(painter, box.left() - outward - gap,
                                  py(value) + metrics.ascent() / 2 - metrics.descent() / 2,
                                  text, tick_pt, scale, style.axis_color, anchor="right")
        if y_title:
            self._draw_markup(
                painter, box.left() - outward - gap - widest - 0.45 * metrics.height(),
                box.center().y(), panel.label_y(), label_pt, scale,
                style.axis_color, anchor="center", rotate=-90.0)
        if panel.title:
            self._draw_markup(painter, box.center().x(),
                              box.top() - outward - gap - metrics.descent(),
                              panel.title, label_pt, scale, style.axis_color,
                              anchor="center")
        self._draw_secondary(painter, panel, box, scale, x_range, y_range,
                             tick_pt, label_pt, inward, tick, gap)

    def _draw_secondary(self, painter, panel, box, scale, x_range, y_range,
                        tick_pt, label_pt, inward, tick, gap):
        """A second scale on the far edge: binding against kinetic energy,
        Å⁻¹ against degrees, k in units of π/a."""
        style = self.figure.style
        metrics = QFontMetricsF(self._font(tick_pt, scale))
        painter.setPen(self._pen(style.axis_color, style.axis_width_pt, scale))

        axis = panel.top_axis
        if axis is not None and axis.enabled and axis.scale:
            x0, x1 = x_range
            lo, hi = sorted((axis.scale * x0 + axis.offset,
                             axis.scale * x1 + axis.offset))
            values, step = export.tick_values(lo, hi, 4)
            fmt = export.tick_format(step)
            for value in values:
                primary = (value - axis.offset) / axis.scale
                frac = (primary - x0) / (x1 - x0) if x1 > x0 else 0.0
                if panel.invert_x:
                    frac = 1.0 - frac
                if not (-1e-9 <= frac <= 1 + 1e-9):
                    continue
                x = box.left() + frac * box.width()
                painter.drawLine(QPointF(x, box.top()),
                                 QPointF(x, box.top() - inward * tick))
                self._draw_markup(painter, x, box.top() - gap - metrics.descent(),
                                  fmt % value, tick_pt, scale, style.axis_color,
                                  anchor="center")
            if axis.label:
                self._draw_markup(painter, box.center().x(),
                                  box.top() - gap - 1.35 * metrics.height(),
                                  axis.label, label_pt, scale, style.axis_color,
                                  anchor="center")

        axis = panel.right_axis
        if axis is not None and axis.enabled and axis.scale:
            y0, y1 = y_range
            lo, hi = sorted((axis.scale * y0 + axis.offset,
                             axis.scale * y1 + axis.offset))
            values, step = export.tick_values(lo, hi, 4)
            fmt = export.tick_format(step)
            widest = 0.0
            for value in values:
                primary = (value - axis.offset) / axis.scale
                frac = (primary - y0) / (y1 - y0) if y1 > y0 else 0.0
                if panel.invert_y:
                    frac = 1.0 - frac
                if not (-1e-9 <= frac <= 1 + 1e-9):
                    continue
                y = box.bottom() - frac * box.height()
                painter.drawLine(QPointF(box.right(), y),
                                 QPointF(box.right() + inward * tick, y))
                text = fmt % value
                widest = max(widest, self._markup_width(painter, text, tick_pt, scale))
                self._draw_markup(painter, box.right() + gap,
                                  y + metrics.ascent() / 2 - metrics.descent() / 2,
                                  text, tick_pt, scale, style.axis_color)
            if axis.label:
                self._draw_markup(painter, box.right() + gap + widest
                                  + 0.9 * metrics.height(), box.center().y(),
                                  axis.label, label_pt, scale, style.axis_color,
                                  anchor="center", rotate=-90.0)

    # -- what is drawn on top -----------------------------------------------
    def _map_point(self, box, panel, x_range, y_range, x, y):
        (x0, x1), (y0, y1) = x_range, y_range
        fx = (x - x0) / (x1 - x0) if x1 > x0 else 0.0
        fy = (y - y0) / (y1 - y0) if y1 > y0 else 0.0
        if panel.invert_x:
            fx = 1.0 - fx
        if panel.invert_y:
            fy = 1.0 - fy
        return QPointF(box.left() + fx * box.width(), box.bottom() - fy * box.height())

    def _draw_overlays(self, painter, panel, box, x_range, y_range, scale):
        style = self.figure.style
        (x0, x1), (y0, y1) = x_range, y_range
        for line in panel.lines:
            painter.setPen(self._pen(line.color, line.width_pt, scale, line.style))
            if line.axis == "x":
                point = self._map_point(box, panel, x_range, y_range, line.value, y0)
                painter.drawLine(QPointF(point.x(), box.top()),
                                 QPointF(point.x(), box.bottom()))
            else:
                point = self._map_point(box, panel, x_range, y_range, x0, line.value)
                painter.drawLine(QPointF(box.left(), point.y()),
                                 QPointF(box.right(), point.y()))
            if line.label:
                size = style.annotation_pt or style.font_pt
                if line.axis == "x":
                    self._draw_markup(painter, point.x() + 0.5 * scale,
                                      box.top() + 1.6 * pt_to_mm(size) * scale,
                                      line.label, size, scale, line.color)
                else:
                    self._draw_markup(painter, box.left() + 0.6 * scale,
                                      point.y() - 0.5 * scale, line.label, size,
                                      scale, line.color)
        for overlay in panel.overlays:
            self._draw_overlay(painter, panel, box, x_range, y_range, overlay,
                               scale)
        for arrow in panel.arrows:
            self._draw_arrow(painter, panel, box, x_range, y_range, arrow, scale)
        for note in panel.texts:
            size = note.size_pt or style.annotation_pt or style.font_pt
            point = self._map_point(box, panel, x_range, y_range, note.x, note.y)
            self._draw_markup(painter, point.x(), point.y(), note.text, size,
                              scale, note.color, anchor=note.anchor,
                              bold=note.bold)

    def _draw_overlay(self, painter, panel, box, x_range, y_range, overlay,
                      scale):
        """One polyline: broken wherever a point is NaN, with its symbols
        and error bars when it has them."""
        xs = np.asarray(overlay.xs, dtype=float)
        ys = np.asarray(overlay.ys, dtype=float)
        if xs.size == 0 or xs.size != ys.size:
            return
        good = np.isfinite(xs) & np.isfinite(ys)
        points = [self._map_point(box, panel, x_range, y_range, x, y) if ok else None
                  for x, y, ok in zip(xs, ys, good)]
        pen = self._pen(overlay.color, overlay.width_pt, scale, overlay.style)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if getattr(overlay, "line", True) and xs.size >= 2:
            path = QPainterPath()
            drawing = False
            for point in points:
                if point is None:
                    drawing = False
                elif drawing:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
                    drawing = True
            if overlay.closed and all(p is not None for p in points):
                path.closeSubpath()
            painter.drawPath(path)
        cap = 0.5 * max(getattr(overlay, "marker_mm", 1.0), 0.6) * scale
        solid = self._pen(overlay.color, overlay.width_pt, scale, "solid")
        for errors, vertical in ((getattr(overlay, "y_errors", None), True),
                                 (getattr(overlay, "x_errors", None), False)):
            if not errors or len(errors) != xs.size:
                continue
            painter.setPen(solid)
            for x, y, e, ok in zip(xs, ys, errors, good):
                if not ok or not np.isfinite(e) or e <= 0:
                    continue
                if vertical:
                    a = self._map_point(box, panel, x_range, y_range, x, y - e)
                    b = self._map_point(box, panel, x_range, y_range, x, y + e)
                    ends = ((QPointF(a.x() - cap, a.y()), QPointF(a.x() + cap, a.y())),
                            (QPointF(b.x() - cap, b.y()), QPointF(b.x() + cap, b.y())))
                else:
                    a = self._map_point(box, panel, x_range, y_range, x - e, y)
                    b = self._map_point(box, panel, x_range, y_range, x + e, y)
                    ends = ((QPointF(a.x(), a.y() - cap), QPointF(a.x(), a.y() + cap)),
                            (QPointF(b.x(), b.y() - cap), QPointF(b.x(), b.y() + cap)))
                painter.drawLine(a, b)
                for p, q in ends:
                    painter.drawLine(p, q)
        marker = getattr(overlay, "marker", "")
        if marker:
            size = max(float(getattr(overlay, "marker_mm", 1.0)), 0.2) * scale
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(overlay.color)))
            for point in points:
                if point is None:
                    continue
                self._draw_marker(painter, point, marker, size)
            painter.setBrush(Qt.NoBrush)

    @staticmethod
    def _draw_marker(painter, point, marker, size):
        half = size / 2.0
        x, y = point.x(), point.y()
        if marker == "s":
            painter.drawRect(QRectF(x - half, y - half, size, size))
        elif marker in ("^", "v", "d"):
            if marker == "^":
                corners = [(x, y - half), (x + half, y + half), (x - half, y + half)]
            elif marker == "v":
                corners = [(x, y + half), (x + half, y - half), (x - half, y - half)]
            else:
                corners = [(x, y - half), (x + half, y), (x, y + half), (x - half, y)]
            painter.drawPolygon(QPolygonF([QPointF(*c) for c in corners]))
        else:
            painter.drawEllipse(point, half, half)

    def _draw_arrow(self, painter, panel, box, x_range, y_range, arrow, scale):
        start = self._map_point(box, panel, x_range, y_range, arrow.x0, arrow.y0)
        end = self._map_point(box, panel, x_range, y_range, arrow.x1, arrow.y1)
        painter.setPen(self._pen(arrow.color, arrow.width_pt, scale))
        vector = np.array([end.x() - start.x(), end.y() - start.y()])
        length = float(np.hypot(*vector))
        if length < 1e-6:
            return
        unit = vector / length
        head = arrow.head_mm * scale
        base = QPointF(end.x() - unit[0] * head, end.y() - unit[1] * head)
        painter.drawLine(start, base)
        normal = np.array([-unit[1], unit[0]]) * head * 0.38
        painter.setBrush(QBrush(QColor(arrow.color)))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([
            end,
            QPointF(base.x() + normal[0], base.y() + normal[1]),
            QPointF(base.x() - normal[0], base.y() - normal[1])]))
        painter.setBrush(Qt.NoBrush)

    def _draw_scale_bar(self, painter, panel, box, scale, x_range):
        bar = panel.scale_bar
        style = self.figure.style
        x0, x1 = x_range
        span = abs(x1 - x0)
        length = bar.length if bar.length > 0 else nf.nice_bar_length(span)
        fraction = length / span if span > 0 else 0.2
        width = fraction * box.width()
        margin = 0.06 * min(box.width(), box.height())
        thickness = pt_to_mm(bar.thickness_pt) * scale
        left = (box.left() + margin if "left" in bar.position
                else box.center().x() - width / 2 if "center" in bar.position
                else box.right() - margin - width)
        size = style.annotation_pt or style.font_pt
        text_h = pt_to_mm(size) * scale
        top = (box.top() + margin + (text_h * 1.3 if bar.show_label else 0)
               if "top" in bar.position else box.bottom() - margin - thickness)
        painter.fillRect(QRectF(left, top, width, thickness), QColor(bar.color))
        if bar.show_label:
            unit = bar.unit or nf.unit_of(panel.label_x())
            text = f"{length:g} {unit}".strip()
            baseline = top - 0.35 * text_h if "top" not in bar.position else top - 0.35 * text_h
            self._draw_markup(painter, left + width / 2, baseline, text, size,
                              scale, bar.color, anchor="center")

    def _draw_inset(self, painter, panel, box, scale, levels):
        inset = panel.inset
        style = self.figure.style
        x_range = (min(inset.x0, inset.x1), max(inset.x0, inset.x1))
        y_range = (min(inset.y0, inset.y1), max(inset.y0, inset.y1))
        if x_range[1] <= x_range[0] or y_range[1] <= y_range[0]:
            return
        short = min(box.width(), box.height())
        width = max(inset.size * short, 8.0)
        height = width * (box.height() / box.width()) \
            if box.width() > 0 else width
        margin = 0.04 * short
        left = (box.left() + margin if "left" in inset.position
                else box.right() - margin - width)
        top = (box.top() + margin if "top" in inset.position
               else box.bottom() - margin - height)
        target = QRectF(left, top, width, height)
        if inset.indicate:
            painter.setPen(self._pen(style.axis_color, style.axis_width_pt * 0.9,
                                     scale, "dashed"))
            painter.setBrush(Qt.NoBrush)
            corner0 = self._map_point(box, panel, panel.ranges()[0], panel.ranges()[1],
                                      x_range[0], y_range[0])
            corner1 = self._map_point(box, panel, panel.ranges()[0], panel.ranges()[1],
                                      x_range[1], y_range[1])
            painter.drawRect(QRectF(corner0, corner1).normalized())
        self._draw_image(painter, panel, target, x_range, y_range, levels, scale)
        if inset.frame:
            painter.setPen(self._pen(style.axis_color, style.axis_width_pt, scale))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(target)

    def _draw_colorbar(self, painter, panel, rect, box, scale, levels):
        style = self.figure.style
        if getattr(panel, "colorbar_position", "right") == "below":
            return self._draw_colorbar_below(painter, panel, box, scale, levels)
        tick_pt = style.tick_pt or style.font_pt
        left = box.right() + style.colorbar_gap_mm * scale
        width = style.colorbar_mm * scale
        fraction = float(np.clip(getattr(panel, "colorbar_length", 1.0) or 1.0, 0.1, 1.0))
        strip = QRectF(left, box.bottom() - fraction * box.height(), width,
                       fraction * box.height())
        try:
            lut = np.asarray(colormaps.get_lut(panel.colormap, flip=panel.flip))
        except Exception:
            lut = np.asarray(colormaps.get_lut("gray"))
        ramp = np.linspace(0.0, 1.0, 256)
        if panel.gamma and panel.gamma != 1.0:
            shown = ramp ** panel.gamma
        else:
            shown = ramp
        index = np.rint(shown * (lut.shape[0] - 1)).astype(np.intp)
        column = np.empty((256, 1, 4), dtype=np.uint8)
        column[..., :3] = lut[index][:, None, :3][::-1]
        column[..., 3] = 255
        buffer = np.ascontiguousarray(column)
        image = QImage(buffer.data, 1, 256, 4, QImage.Format_RGBA8888)
        painter.drawImage(strip, image)
        painter.setPen(self._pen(style.axis_color, style.axis_width_pt, scale))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(strip)

        lo, hi = levels
        metrics = QFontMetricsF(self._font(tick_pt, scale))
        gap = 0.3 * pt_to_mm(tick_pt) * scale
        widest = 0.0
        ends = getattr(panel, "colorbar_ends", "values")
        for value, y in ((hi, strip.top()), (lo, strip.bottom())):
            if ends == "none":
                continue
            text = (("High" if value == hi else "Low") if ends == "high-low"
                    else f"{value:.4g}")
            widest = max(widest, self._markup_width(painter, text, tick_pt, scale))
            baseline = (y + metrics.ascent() if value == hi and y == strip.top()
                        else y)
            self._draw_markup(painter, strip.right() + gap, baseline, text,
                              tick_pt, scale, style.axis_color)
        if panel.colorbar_label:
            self._draw_markup(
                painter, strip.right() + gap + widest + 0.9 * metrics.height(),
                strip.center().y(), panel.colorbar_label,
                style.label_pt or style.font_pt, scale, style.axis_color,
                anchor="center", rotate=-90.0)

    def _colorbar_column(self, panel, length: int = 256) -> QImage:
        """The colour map as an image ``length`` px long, low to high."""
        try:
            lut = np.asarray(colormaps.get_lut(panel.colormap, flip=panel.flip))
        except Exception:
            lut = np.asarray(colormaps.get_lut("gray"))
        ramp = np.linspace(0.0, 1.0, length)
        if panel.gamma and panel.gamma != 1.0:
            ramp = ramp ** panel.gamma
        index = np.rint(ramp * (lut.shape[0] - 1)).astype(np.intp)
        row = np.empty((1, length, 4), dtype=np.uint8)
        row[..., :3] = lut[index][None, :, :3]
        row[..., 3] = 255
        buffer = np.ascontiguousarray(row)
        return QImage(buffer.data, length, 1, 4 * length,
                      QImage.Format_RGBA8888).copy()

    def _draw_colorbar_below(self, painter, panel, box, scale, levels):
        """A lying colour bar under the panel -- under its tick labels and
        axis title when it has them -- centred, ``colorbar_length`` of the
        panel's width, its ends (or its levels) kept inside the panel box."""
        style = self.figure.style
        tick_pt = style.tick_pt or style.font_pt
        label_pt = style.label_pt or style.font_pt
        below = 0.8 * scale
        if panel.data.is_plot() and panel.x_labels:
            below += (1.3 * pt_to_mm(tick_pt) + 1.6 * pt_to_mm(label_pt)) * scale
        fraction = float(np.clip(getattr(panel, "colorbar_length", 1.0) or 1.0, 0.1, 1.0))
        ends = getattr(panel, "colorbar_ends", "values")
        max_total = fraction * box.width()
        gap = 0.6 * pt_to_mm(tick_pt) * scale
        if ends != "none":
            lo, hi = levels
            low, high = (("Low", "High") if ends == "high-low"
                         else (f"{lo:.4g}", f"{hi:.4g}"))
            w_low = self._markup_width(painter, low, tick_pt, scale)
            w_high = self._markup_width(painter, high, tick_pt, scale)
            avail = box.width() - w_low - w_high - 2.0 * gap
            strip_w = max(min(max_total, avail), min(box.width() * 0.25, 4.0 * scale))
            total_w = w_low + gap + strip_w + gap + w_high
            strip_x = box.center().x() - total_w / 2.0 + w_low + gap
            strip = QRectF(strip_x, box.bottom() + below, strip_w,
                           style.colorbar_mm * scale)
        else:
            low = high = ""
            strip = QRectF(box.center().x() - max_total / 2.0, box.bottom() + below,
                           max_total, style.colorbar_mm * scale)
        painter.drawImage(strip, self._colorbar_column(panel))
        painter.setPen(self._pen(style.axis_color, style.axis_width_pt, scale))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(strip)
        if ends != "none":
            baseline = strip.center().y() + 0.35 * pt_to_mm(tick_pt) * scale
            self._draw_markup(painter, strip.left() - gap, baseline, low, tick_pt,
                              scale, style.axis_color, anchor="right")
            self._draw_markup(painter, strip.right() + gap, baseline, high, tick_pt,
                              scale, style.axis_color, anchor="left")
        if panel.colorbar_label:
            metrics = QFontMetricsF(self._font(label_pt, scale))
            self._draw_markup(painter, strip.center().x(),
                              strip.bottom() + 1.1 * metrics.ascent(),
                              panel.colorbar_label, label_pt, scale,
                              style.axis_color, anchor="center")

    def _draw_panel_label(self, painter, panel, box, scale):
        style = self.figure.style
        if not panel.label:
            return
        size = style.panel_label_pt or (style.font_pt + 1)
        margin = 0.05 * min(box.width(), box.height())
        text_h = pt_to_mm(size) * scale
        inside = style.panel_label_inside
        position = style.panel_label_position
        if "left" in position:
            x, anchor = (box.left() + margin if inside else box.left()), "left"
        elif "right" in position:
            x, anchor = (box.right() - margin if inside else box.right()), "right"
        else:
            x, anchor = box.center().x(), "center"
        if "top" in position:
            # Outside, the letter has to clear whatever else is above the
            # box -- a title, or a second axis with its own numbers and
            # label -- or it lands on top of them.
            above = 0.0
            if not inside:
                label_mm = pt_to_mm(style.label_pt or style.font_pt)
                tick_mm = pt_to_mm(style.tick_pt or style.font_pt)
                if panel.title:
                    above += 1.4 * label_mm * scale
                if panel.top_axis is not None and panel.top_axis.enabled:
                    above += (1.1 * tick_mm + 1.35 * label_mm) * scale
            y = box.top() + margin + text_h if inside else box.top() - margin - above
        else:
            y = box.bottom() - margin if inside else box.bottom() + margin + text_h
        aligned = getattr(self, "_label_at", {}).get(id(panel))
        if aligned is not None and not inside:
            x = aligned[0] if aligned[0] is not None else x
            y = aligned[1] if aligned[1] is not None else y
        dx, dy = getattr(panel, "label_offset", (0.0, 0.0)) or (0.0, 0.0)
        x, y = x + float(dx) * scale, y + float(dy) * scale
        color = style.panel_label_color if inside else style.axis_color
        self._draw_markup(painter, x, y, panel.label, size, scale, color,
                          anchor=anchor, bold=style.panel_label_bold)

    def _natural_label_point(self, panel, box, scale):
        """Where :meth:`_draw_panel_label` puts a letter on its own (outside,
        top left): ``(x, y)`` in device units."""
        style = self.figure.style
        margin = 0.05 * min(box.width(), box.height())
        label_mm = pt_to_mm(style.label_pt or style.font_pt)
        tick_mm = pt_to_mm(style.tick_pt or style.font_pt)
        above = 0.0
        if panel.title:
            above += 1.4 * label_mm * scale
        if panel.top_axis is not None and panel.top_axis.enabled:
            above += (1.1 * tick_mm + 1.35 * label_mm) * scale
        return box.left(), box.top() - margin - above

    def _align_labels(self, rects, scale):
        """The letters of a row of panels at one height (the highest any of
        them needs), and of a column at one left edge -- so (a), (b), (c)
        line up however the panels' titles and axes differ."""
        self._label_at = {}
        style = self.figure.style
        if (not getattr(style, "panel_label_aligned", True) or style.panel_label_inside
                or "top" not in style.panel_label_position
                or "left" not in style.panel_label_position):
            return
        boxes, natural = {}, {}
        for rect in rects:
            panel = self.figure.panels[rect["index"]]
            if not panel.label or panel.role == "inset":
                continue
            boxes[id(panel)] = (rect["x"], rect["y"], rect["w"], rect["h"])
            box = QRectF(rect["x"] * scale, rect["y"] * scale,
                         rect["w"] * scale, rect["h"] * scale)
            natural[id(panel)] = self._natural_label_point(panel, box, scale)
        rows, columns = Figure.label_groups(boxes)
        point = {key: [None, None] for key in boxes}
        for row in rows:
            y = min(natural[key][1] for key in row)
            for key in row:
                point[key][1] = y
        for column in columns:
            x = min(natural[key][0] for key in column)
            for key in column:
                point[key][0] = x
        self._label_at = {key: tuple(value) for key, value in point.items()}

    # -- outputs -------------------------------------------------------------
    def to_image(self, dpi: float = None, selection: int = None) -> QImage:
        dpi = float(dpi or self.figure.style.dpi)
        width, height = self.pixel_size(dpi)
        image = QImage(width, height, QImage.Format_RGBA8888)
        image.fill(QColor(self.figure.style.background))
        painter = QPainter(image)
        try:
            self.paint(painter, dpi / nf.MM_PER_INCH, selection)
        finally:
            painter.end()
        return image

    def preview(self, max_width_px: int, selection: int = None) -> QImage:
        """A screen-sized render. The data raster is generated at the preview
        scale rather than the figure's dpi, which is the difference between
        a preview that redraws while you drag a spin box and one that does
        not."""
        width_mm, _height = self.size_mm()
        scale = max(min(max_width_px / max(width_mm, 1.0), 20.0), 1.0)
        self._raster_scale = scale
        try:
            width = max(int(round(width_mm * scale)), 1)
            height = max(int(round(self.size_mm()[1] * scale)), 1)
            image = QImage(width, height, QImage.Format_RGBA8888)
            image.fill(QColor(self.figure.style.background))
            painter = QPainter(image)
            try:
                self.paint(painter, scale, selection)
            finally:
                painter.end()
        finally:
            self._raster_scale = None
        return image

    def to_pdf(self, path: str):
        """A vector PDF: text is text, the axes are paths, the data is an
        image embedded at the figure's dpi."""
        width_mm, height_mm = self.size_mm()
        writer = QPdfWriter(path)
        writer.setPageSize(QPageSize(
            QSizeF_mm(width_mm, height_mm), QPageSize.Millimeter,
            "figure", QPageSize.ExactMatch))
        writer.setPageMargins(QMarginsF_zero())
        writer.setResolution(1200)
        painter = QPainter(writer)
        try:
            self.paint(painter, writer.resolution() / nf.MM_PER_INCH, None)
        finally:
            painter.end()
        return path

    def to_svg(self, path: str):
        from PyQt5.QtSvg import QSvgGenerator
        width_mm, height_mm = self.size_mm()
        scale = 72.0 / nf.MM_PER_INCH          # points
        generator = QSvgGenerator()
        generator.setFileName(path)
        generator.setSize(QSize(int(round(width_mm * scale)),
                                int(round(height_mm * scale))))
        generator.setViewBox(QRectF(0, 0, width_mm * scale, height_mm * scale))
        generator.setResolution(72)
        painter = QPainter(generator)
        try:
            self.paint(painter, scale, None)
        finally:
            painter.end()
        return path


def QSizeF_mm(width, height):
    from PyQt5.QtCore import QSizeF
    return QSizeF(float(width), float(height))


def QMarginsF_zero():
    from PyQt5.QtCore import QMarginsF
    return QMarginsF(0.0, 0.0, 0.0, 0.0)
