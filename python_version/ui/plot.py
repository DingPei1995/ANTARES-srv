# -*- coding: utf-8 -*-
"""
PlotWidget: curve(s) against the scanned value, an image for raster scans, or one spectrum
(srv12 version: a Tk Canvas). Used by the Data viewer program (ui/viewer.py).
"""
import tkinter as tk

import numpy as np

from widgets import images, style

SERIES_COLOURS = ["#2563eb", "#dc2626", "#16a34a", "#d97706"]


class PlotWidget(tk.Canvas):
    """Curves against the scanned value (one per series), or an image for raster scans."""

    def __init__(self, parent, width=520, height=300):
        tk.Canvas.__init__(self, parent, background="#ffffff", highlightthickness=1,
                           highlightbackground=style.BORDER, width=width, height=height)
        self._job, self._photo = None, None
        self.bind("<Configure>", lambda _e: self.update_plot())
        self.clear()

    def clear(self):
        self.curves, self.image, self.shape, self.labels = {}, {}, None, ("", "")
        self.update_plot()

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
        self.update_plot()

    def set_curve(self, name, xs, ys, x_label):
        """Replace everything by one curve (a spectrum)."""
        self.curves = {name: list(zip(xs, ys))} if ys else {}
        self.image, self.shape = {}, None
        self.labels = (x_label, name)
        self.update_plot()

    def update_plot(self):
        if self._job is None:
            try:
                self._job = self.after_idle(self._draw)
            except tk.TclError:
                pass

    def _draw(self):
        self._job = None
        try:
            self.delete("all")
        except tk.TclError:
            return
        w, h = max(60, self.winfo_width()), max(60, self.winfo_height())
        left, top, right, bottom = 46, 26, w - 14, h - 30
        small = style.font("small")
        if self.shape and self.image:
            nx, ny = self.shape
            values = list(self.image.values())
            low, high = min(values), max(values)
            span = (high - low) or 1.0
            img = np.empty((ny, nx, 3), dtype=np.uint8)
            img[:] = (0xee, 0xf2, 0xf7)
            for (ix, iy), value in self.image.items():
                level = int(255 * (value - low) / span)
                img[ny - 1 - iy, ix] = (level, level, level)
            aw, ah = max(2, right - left), max(2, bottom - top)
            ys = (np.arange(ah) * ny // ah).clip(0, ny - 1)
            xs = (np.arange(aw) * nx // aw).clip(0, nx - 1)
            self._photo = images.photo_from_array(self, img[ys][:, xs])
            self.create_image(left, top, image=self._photo, anchor="nw")
            self.create_text(w / 2, h - 6, anchor="s", font=small, fill=style.MUTED,
                             text="%s (slow, horizontal)   /   %s (fast, vertical)      min %.4g   max %.4g" % (
                                 self.labels[0], self.labels[1], low, high))
        elif any(self.curves.values()):
            xs = [c[0] for curve in self.curves.values() for c in curve]
            x0, x1 = min(xs), max(xs)
            sx = (x1 - x0) or 1.0
            self.create_rectangle(left, top, right, bottom, outline=style.BORDER)
            self.create_text(w / 2, h - 6, anchor="s", font=small, fill=style.MUTED,
                             text="%s   %.6g .. %.6g" % (self.labels[0], x0, x1))
            legend_x = left
            for index, (name, curve) in enumerate(self.curves.items()):
                colour = SERIES_COLOURS[index % len(SERIES_COLOURS)]
                ys = [c[1] for c in curve]
                y0, y1 = min(ys), max(ys)
                sy = (y1 - y0) or 1.0                      # each series uses the full height (own scale)
                coords = []
                for x, y in curve:
                    px = left + (right - left) * (x - x0) / sx
                    py = bottom - (bottom - top) * (y - y0) / sy
                    coords += [px, py]
                    if len(curve) < 400:
                        self.create_oval(px - 2, py - 2, px + 2, py + 2, outline=colour)
                if len(coords) >= 4:
                    self.create_line(*coords, fill=colour, width=2)
                text = "%s   %.4g .. %.4g" % (name, y0, y1)
                self.create_line(legend_x, 13, legend_x + 16, 13, fill=colour, width=2)
                item = self.create_text(legend_x + 20, 13, text=text, anchor="w", font=small, fill=style.TEXT)
                box = self.bbox(item)
                legend_x = (box[2] if box else legend_x + 200) + 20
        else:
            self.create_text(w / 2, h / 2, text="No data yet", fill=style.MUTED, font=style.font("plain"))
