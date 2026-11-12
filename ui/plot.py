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
        self.clear()

    def clear(self):
        self.curves, self.image, self.shape, self.labels = {}, {}, None, ("", "")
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
        area = QRectF(self.rect()).adjusted(46, 26, -14, -30)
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
        else:
            p.drawText(self.rect(), Qt.AlignCenter, "No data yet")
        p.end()

    def set_curve(self, name, xs, ys, x_label):
        """Replace everything by one curve (a spectrum)."""
        self.curves = {name: list(zip(xs, ys))} if ys else {}
        self.image, self.shape = {}, None
        self.labels = (x_label, name)
        self.update()
