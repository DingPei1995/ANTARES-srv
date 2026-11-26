# -*- coding: utf-8 -*-
"""
ImageView: a 2D array drawn as a colour image with real axes (srv12 version: a Tk Canvas).
Used by the Data viewer for the analyser cut (angle x energy), the constant-energy map (angle x
scanned value) and the SPEM image (X x Y), and by the Analyser page. numpy only.

    view.set_data(array, x_axis, y_axis, x_label, y_label, title)
        array[iy][ix]; x_axis / y_axis = [first, step, n] (n may be omitted) or None (= index)
    view.set_marker(y=None, x=None)     a horizontal / vertical line (e.g. the chosen energy)
    view.on_click = f(x, y)             called, in axis units, when the image is clicked
    view.on_levels = f(low, high)       the colour window, in data units, after each drawing

Pixels without a value (NaN: point not measured yet, energy outside that cut) are light grey.

Colour scale, as the level bar of ARPES viewer:
    Min% / Max%   ends of the colour window as a percentage of this image's own range
    Gamma         intensity exponent inside the window (0.05 .. 5), through a 256-entry table
    Clip          puts Min% / Max% at the 1st / 99th percentile (right-click: other pairs),
                  computed on at most 200 000 values
LevelBar is the row of these controls for one ImageView. Colour tables: see COLOUR_TABLES.
"""
import math
import tkinter as tk

import numpy as np

from widgets import images, style, tkutil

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
CLIP_PAIRS = [(0.5, 99.5), (1.0, 99.0), (2.0, 98.0), (5.0, 95.0), (0.0, 100.0)]
SAMPLE = 200000                                         # values used for the percentiles
MARGIN = (58, 12, 10, 42)                               # left, right, top, bottom (pixels)


def _rgb(colour):
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _lut(name):
    anchors = [_rgb(c) for c in COLOUR_TABLES.get(name, COLOUR_TABLES[DEFAULT_TABLE])]
    out = []
    for i in range(256):
        t = i / 255.0 * (len(anchors) - 1)
        k = min(int(t), len(anchors) - 2)
        f = t - k
        a, b = anchors[k], anchors[k + 1]
        out.append(tuple(int(a[c] + f * (b[c] - a[c])) for c in range(3)))
    return np.array(out, dtype=np.uint8)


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


class ImageView(tk.Canvas):
    def __init__(self, parent, empty_text="No data yet", width=520, height=420):
        tk.Canvas.__init__(self, parent, background="#ffffff", highlightthickness=1,
                           highlightbackground=style.BORDER, width=width, height=height)
        self.empty_text = empty_text
        self.table = DEFAULT_TABLE
        self.min_pct, self.max_pct, self.gamma = 0.0, 100.0, 1.0
        self.data_range = (0.0, 1.0)
        self._lut = _lut(self.table)
        self.data = None
        self.x_axis = self.y_axis = None
        self.labels = ("", "")
        self.title = ""
        self.markers = {"x": None, "y": None}
        self.hover = ""
        self._rgb, self._range, self._photo = None, (0.0, 1.0), None
        self.on_click = None
        self.on_levels = None
        self._job = None
        self.bind("<Configure>", lambda _e: self._schedule())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_hover(""))
        self.bind("<Button-1>", self._press)
        self._schedule()

    # ---- public ------------------------------------------------------------
    def clear(self, text=None):
        self.data, self._rgb, self.title = None, None, ""
        if text is not None:
            self.empty_text = text
        self._schedule()

    def set_table(self, name):
        self.table = name if name in COLOUR_TABLES else DEFAULT_TABLE
        self._lut = _lut(self.table)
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
        if array is None:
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

    def set_marker(self, y=None, x=None):
        self.markers = {"x": x, "y": y}
        self._schedule()

    # ---- helpers -------------------------------------------------------------
    @staticmethod
    def _axis(spec, n):
        if not spec:
            return [0.0, 1.0, n]
        first, step = float(spec[0]), float(spec[1]) or 1.0
        return [first, step, n]

    def _render(self):
        """Colours of the data (data resolution); the drawing follows."""
        if self.data is None:
            self._schedule()
            return
        arr = self.data
        finite = np.isfinite(arr)
        if finite.any():
            dmin, dmax = float(arr[finite].min()), float(arr[finite].max())
        else:
            dmin, dmax = 0.0, 1.0
        if dmax <= dmin:
            dmax = dmin + 1.0
        self.data_range = (dmin, dmax)
        low = dmin + (dmax - dmin) * self.min_pct / 100.0
        high = dmin + (dmax - dmin) * self.max_pct / 100.0
        if high <= low:
            high = low + 1e-12
        self._range = (low, high)
        filled = np.where(finite, arr, low)                    # numpy 1.15: no nan_to_num(nan=)
        scaled = np.clip((filled - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)
        lut = self._lut
        if self.gamma != 1.0:                           # gamma through the colour table, not the image
            lut = lut[np.round(255.0 * (np.arange(256) / 255.0) ** self.gamma).astype(np.intp)]
        rgb = lut[scaled[::-1, :]]                      # row 0 of the array = first y value = bottom
        missing = ~finite[::-1, :]
        if missing.any():
            rgb[missing] = (226, 230, 236)
        if self.x_axis[1] < 0:
            rgb = rgb[:, ::-1]
        if self.y_axis[1] < 0:
            rgb = rgb[::-1, :]
        self._rgb = rgb
        if self.on_levels is not None:
            self.on_levels(low, high)
        self._schedule()

    def _schedule(self):
        if self._job is None:
            try:
                self._job = self.after_idle(self._draw)
            except tk.TclError:
                pass

    def _extent(self, spec):
        """(low, high) edges in axis units (pixel centres at first + i*step)."""
        first, step, n = spec
        a, b = first - step / 2.0, first + (n - 0.5) * step
        return (min(a, b), max(a, b))

    def _area(self):
        w, h = max(40, self.winfo_width()), max(40, self.winfo_height())
        top = 24 if self.title else MARGIN[2]
        return MARGIN[0], top, w - MARGIN[1], h - MARGIN[3]

    def _to_axis(self, px, py):
        left, top, right, bottom = self._area()
        if self.data is None or not (left <= px <= right and top <= py <= bottom):
            return None
        x0, x1 = self._extent(self.x_axis)
        y0, y1 = self._extent(self.y_axis)
        x = x0 + (px - left) / float(right - left) * (x1 - x0)
        y = y1 - (py - top) / float(bottom - top) * (y1 - y0)
        return x, y

    def _value_at(self, x, y):
        ix = int(round((x - self.x_axis[0]) / self.x_axis[1]))
        iy = int(round((y - self.y_axis[0]) / self.y_axis[1]))
        if 0 <= iy < self.data.shape[0] and 0 <= ix < self.data.shape[1]:
            return float(self.data[iy, ix])
        return None

    # ---- events --------------------------------------------------------------
    def _motion(self, event):
        got = self._to_axis(event.x, event.y)
        if got is None:
            text = ""
        else:
            value = self._value_at(*got)
            text = "%s %s   %s %s   value %s" % (self.labels[0] or "x", _fmt(got[0]), self.labels[1] or "y",
                                                   _fmt(got[1]), "-" if value is None else "%.4g" % value)
        self._set_hover(text)

    def _set_hover(self, text):
        if text != self.hover:
            self.hover = text
            self.delete("hover")
            if text:
                left, top, _r, _b = self._area()
                item = self.create_text(left + 8, top + 6, text=text, anchor="nw", font=style.font("small"),
                                        tags="hover")
                box = self.bbox(item)
                if box:
                    self.create_rectangle(box[0] - 4, box[1] - 2, box[2] + 4, box[3] + 2, fill="#ffffff",
                                          outline="", tags="hover")
                    self.tag_raise(item)

    def _press(self, event):
        got = self._to_axis(event.x, event.y)
        if got is not None and self.on_click is not None:
            self.on_click(got[0], got[1])

    def _draw(self):
        self._job = None
        try:
            self.delete("all")
        except tk.TclError:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if self.data is None or self._rgb is None:
            self.create_text(w / 2, h / 2, text=self.empty_text, fill=style.MUTED, width=max(100, w - 40),
                             font=style.font("plain"), justify="center")
            return
        left, top, right, bottom = self._area()
        aw, ah = max(2, right - left), max(2, bottom - top)
        ys = (np.arange(ah) * self._rgb.shape[0] // ah).clip(0, self._rgb.shape[0] - 1)
        xs = (np.arange(aw) * self._rgb.shape[1] // aw).clip(0, self._rgb.shape[1] - 1)
        self._photo = images.photo_from_array(self, self._rgb[ys][:, xs])
        self.create_image(left, top, image=self._photo, anchor="nw")
        self.create_rectangle(left, top, right, bottom, outline=style.TEXT)
        small = style.font("small")
        x0, x1 = self._extent(self.x_axis)
        y0, y1 = self._extent(self.y_axis)
        for value in nice_ticks(x0, x1):
            px = left + (value - x0) / ((x1 - x0) or 1) * aw
            self.create_line(px, bottom, px, bottom + 4, fill=style.TEXT)
            self.create_text(px, bottom + 6, text=_fmt(value), anchor="n", font=small)
        for value in nice_ticks(y0, y1):
            py = bottom - (value - y0) / ((y1 - y0) or 1) * ah
            self.create_line(left - 4, py, left, py, fill=style.TEXT)
            self.create_text(left - 6, py, text=_fmt(value), anchor="e", font=small)
        self.create_text(left + aw / 2, bottom + 22, text=self.labels[0], anchor="n", font=small)
        try:
            self.create_text(12, top + ah / 2, text=self.labels[1], angle=90, font=small)
        except tk.TclError:                              # Tk 8.5: no rotated text
            self.create_text(4, top - 2, text=self.labels[1], anchor="sw", font=small)
        if self.title:
            self.create_text(left, 4, text=self.title, anchor="nw", font=small)
        self.create_text(right, 4, text="colour %.4g .. %.4g" % self._range, anchor="ne", font=small)
        if self.markers.get("y") is not None and y0 <= self.markers["y"] <= y1:
            py = bottom - (self.markers["y"] - y0) / ((y1 - y0) or 1) * ah
            self.create_line(left, py, right, py, fill="#22d3ee", width=2, dash=(6, 4))
        if self.markers.get("x") is not None and x0 <= self.markers["x"] <= x1:
            px = left + (self.markers["x"] - x0) / ((x1 - x0) or 1) * aw
            self.create_line(px, top, px, bottom, fill="#22d3ee", width=2, dash=(6, 4))
        text, self.hover = self.hover, ""
        self._set_hover(text)


class LevelBar(tk.Frame):
    """Min% / Max% / Gamma / Clip for one ImageView (as the level bar of ARPES viewer)."""

    def __init__(self, parent, view):
        tk.Frame.__init__(self, parent, background=style.bg_of(parent))
        self.view = view
        self.boxes = {}
        for key, text, value, low, high, step, tip in (
                ("min", "Min%", view.min_pct, 0.0, 100.0, 1.0, "Lower end of the colour scale, as a percentage "
                 "of this image's range."),
                ("max", "Max%", view.max_pct, 0.0, 100.0, 1.0, "Upper end of the colour scale, as a percentage "
                 "of this image's range."),
                ("gamma", "Gamma", view.gamma, 0.05, 5.0, 0.1, "Intensity exponent inside the colour window: below "
                 "1 lifts weak features out of the background, above 1 suppresses them. Display only.")):
            tkutil.label(self, text).pack(side="left", padx=(0, 2))
            box = tk.Spinbox(self, from_=low, to=high, increment=step, width=6, format="%.2f",
                             command=self._typed)
            box.delete(0, "end")
            box.insert(0, "%.2f" % value)
            box.bind("<Return>", lambda _e: self._typed())
            box.bind("<FocusOut>", lambda _e: self._typed())
            tkutil.tip(box, tip)
            box.pack(side="left", padx=(0, 6))
            self.boxes[key] = box
        self.clip_button = tkutil.button(self, "Clip", lambda: self._clip(1.0, 99.0))
        tkutil.tip(self.clip_button, "Min% / Max% at the 1st and 99th percentile of the values (hot pixels out). "
                   "Right-click for other pairs.")
        self.clip_button.bind("<Button-3>", self._clip_menu)
        self.clip_button.pack(side="left")
        self.levels = tkutil.label(self, "", "muted")
        self.levels.pack(side="left", padx=8)
        view.on_levels = lambda lo, hi: self.levels.configure(text="%.4g .. %.4g" % (lo, hi))

    def value(self, key):
        try:
            return float(self.boxes[key].get())
        except ValueError:
            return None

    def set_value(self, key, value):
        self.boxes[key].delete(0, "end")
        self.boxes[key].insert(0, "%.2f" % value)

    def _typed(self):
        gamma = self.value("gamma")
        if gamma:
            self.view.set_gamma(gamma)
        low, high = self.value("min"), self.value("max")
        if low is not None and high is not None and high > low:
            self.view.set_window_percent(low, high)

    def _clip(self, low, high):
        self.view.clip(low, high)
        self.set_value("min", self.view.min_pct)
        self.set_value("max", self.view.max_pct)

    def _clip_menu(self, event):
        menu = tk.Menu(self, tearoff=False)
        for pair in CLIP_PAIRS:
            menu.add_command(label="%g%% - %g%%" % pair, command=lambda p=pair: self._clip(*p))
        menu.tk_popup(event.x_root, event.y_root)
