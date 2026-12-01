# -*- coding: utf-8 -*-
"""
PlotWidget: curve(s) against the scanned value, an image for raster scans, or one spectrum.
Used by the Data viewer program (ui/viewer.py). The control windows do not draw data.
"""
from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPen
from PyQt5.QtWidgets import QWidget

from widgets import style

SERIES_COLOURS = ["#2563eb", "#dc2626", "#16a34a", "#d97706"]

class PlotWidget(QWidget):
    """Curves against the scanned value (one per series), or an image for raster scans."""

    def __init__(self):
        super(PlotWidget, self).__init__()
        self.setMinimumHeight(240)
        self.setMouseTracking(True)                     # cursor read-out (beamline alignment: the peak position)
        self.cursor_x, self.pinned_x = None, None
        self.clear()

    def clear(self):
        self.curves, self.image, self.shape, self.labels = {}, {}, None, ("", "")
        self.cursor_x = self.pinned_x = None
        self.update()

    # ---- cursor: the measured point nearest to the mouse, its value in every series --------------------------
    def _area(self):
        return QRectF(self.rect()).adjusted(46, 44, -14, -30)

    def _x_range(self):
        xs = [c[0] for curve in self.curves.values() for c in curve]
        return (min(xs), max(xs)) if xs else (None, None)

    def nearest_x(self, px):
        """The scanned value of the measured point nearest to the pixel column px, or None."""
        x0, x1 = self._x_range()
        if x0 is None or self.shape:
            return None
        area = self._area()
        x = x0 + (px - area.left()) / (area.width() or 1.0) * ((x1 - x0) or 1.0)
        xs = sorted({c[0] for curve in self.curves.values() for c in curve})
        return min(xs, key=lambda v: abs(v - x)) if xs else None

    def readout(self, x):
        """'M1A -900   Diode CX0 -2.161e-08   Diode C05 ...' at the scanned value x."""
        if x is None:
            return ""
        parts = ["%s %.6g" % (self.labels[0] or "x", x)]
        for name, curve in self.curves.items():
            values = [c[1] for c in curve if c[0] == x]
            if values:
                parts.append("%s %.4g" % (name, values[-1]))
        return "   ".join(parts)

    def peaks(self):
        """{series: (x of the maximum, maximum, x of the minimum, minimum)}."""
        out = {}
        for name, curve in self.curves.items():
            if curve:
                top, bottom = max(curve, key=lambda c: c[1]), min(curve, key=lambda c: c[1])
                out[name] = (top[0], top[1], bottom[0], bottom[1])
        return out

    def mouseMoveEvent(self, event):
        x = self.nearest_x(event.pos().x())
        if x != self.cursor_x:
            self.cursor_x = x
            self.update()

    def leaveEvent(self, event):
        self.cursor_x = None
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:            # a click keeps the cursor there (click again: another one)
            self.pinned_x = self.nearest_x(event.pos().x())
            self.update()

    def add(self, point):
        if point.get("show_spectrum") and point.get("spectrum"):       # test run: the spectrum itself
            axis = point.get("axis") or list(range(len(point["spectrum"])))
            self.curves = {"counts": list(zip(axis, point["spectrum"]))}
            self.image, self.shape = {}, None
            self.labels = ("Test run: kinetic energy (eV)", "counts")
        elif "ix" in point:
            self.shape = (point["nx"], point["ny"])
            self.image[(point["ix"], point["iy"])] = point.get("total") or 0.0
            self.labels = (point.get("x_label", "X"), point.get("y_label", "Y"))
        else:
            x = point.get("x", 0.0)
            series = point.get("series") or {"total counts": point.get("total", 0.0)}
            for name, value in series.items():
                if value is not None:
                    self.curves.setdefault(name, []).append((x, value))
            self.labels = (point.get("x_label", "point"), " / ".join(series))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#ffffff"))
        p.setPen(QPen(QColor(style.BORDER)))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        area = self._area()
        p.setPen(QColor(style.MUTED))
        if self.shape and self.image:
            nx, ny = self.shape
            low, high = min(self.image.values()), max(self.image.values())
            span = (high - low) or 1.0
            img = QImage(nx, ny, QImage.Format_RGB32)
            img.fill(QColor("#eef2f7"))
            for (ix, iy), value in self.image.items():
                level = int(255 * (value - low) / span)
                img.setPixelColor(ix, ny - 1 - iy, QColor(level, level, level))
            p.drawImage(area, img)
            p.drawText(self.rect().adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom,
                       "%s (slow, horizontal)   /   %s (fast, vertical)      min %.4g   max %.4g" % (
                           self.labels[0], self.labels[1], low, high))
        elif any(self.curves.values()):
            xs = [c[0] for curve in self.curves.values() for c in curve]
            x0, x1 = min(xs), max(xs)
            sx = (x1 - x0) or 1.0
            p.drawText(self.rect().adjusted(0, 0, 0, -8), Qt.AlignHCenter | Qt.AlignBottom,
                       "%s   %.6g .. %.6g" % (self.labels[0], x0, x1))
            p.setRenderHint(QPainter.Antialiasing)
            legend_x = area.left()
            for index, (name, curve) in enumerate(self.curves.items()):
                colour = QColor(SERIES_COLOURS[index % len(SERIES_COLOURS)])
                ys = [c[1] for c in curve]
                y0, y1 = min(ys), max(ys)
                sy = (y1 - y0) or 1.0                      # each series uses the full height (own scale)
                p.setPen(QPen(colour, 2))
                last = None
                for x, y in curve:
                    px = area.left() + area.width() * (x - x0) / sx
                    py = area.bottom() - area.height() * (y - y0) / sy
                    if last is not None:
                        p.drawLine(int(last[0]), int(last[1]), int(px), int(py))
                    p.drawEllipse(QRectF(px - 2, py - 2, 4, 4))
                    last = (px, py)
                text = "%s   %.4g .. %.4g" % (name, y0, y1)
                p.drawLine(int(legend_x), 13, int(legend_x) + 16, 13)
                p.setPen(QColor(style.TEXT))
                p.drawText(QRectF(legend_x + 20, 4, 300, 18), Qt.AlignLeft | Qt.AlignVCenter, text)
                legend_x += 40 + p.fontMetrics().horizontalAdvance(text)
            # the peak of each series, and the cursor (mouse, or the point clicked)
            p.setPen(QColor(style.TEXT))
            peak_text = "     ".join("%s: max %.4g at %.6g, min %.4g at %.6g" % (n, top, xt, low, xl)
                                       for n, (xt, top, xl, low) in self.peaks().items())
            p.drawText(QRectF(area.left(), 22, area.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, peak_text)
            for x, colour, style_ in ((self.pinned_x, "#7c3aed", Qt.SolidLine), (self.cursor_x, "#0891b2",
                                                                                 Qt.DashLine)):
                if x is None:
                    continue
                px = area.left() + area.width() * (x - x0) / sx
                p.setPen(QPen(QColor(colour), 1.5, style_))
                p.drawLine(int(px), int(area.top()), int(px), int(area.bottom()))
            shown = self.cursor_x if self.cursor_x is not None else self.pinned_x
            if shown is not None:
                text = self.readout(shown)
                box = QRectF(area.left() + 4, area.top() + 4, p.fontMetrics().horizontalAdvance(text) + 10,
                             p.fontMetrics().height() + 4)
                p.fillRect(box, QColor(255, 255, 255, 220))
                p.setPen(QColor(style.TEXT))
                p.drawText(box, Qt.AlignCenter, text)
        else:
            p.drawText(self.rect(), Qt.AlignCenter, "No data yet")
        p.end()

    def set_curve(self, name, xs, ys, x_label):
        """Replace everything by one curve (a spectrum)."""
        self.curves = {name: list(zip(xs, ys))} if ys else {}
        self.image, self.shape = {}, None
        self.labels = (x_label, name)
        self.update()
