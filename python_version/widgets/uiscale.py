"""The size of every window, for sharp text on the beamline servers' remote display.

The servers draw their windows on the X server of the PC in front of you (``DISPLAY=<PC>:0``). When Windows
runs its display at more than 100 % (125 %, 150 %), it stretches the X server's whole picture to match, and
every window comes out blurred. The fix is on the PC -- let the X server draw at the screen's own pixels
(its program's Properties > Compatibility > Change high DPI settings > Override high DPI scaling behavior,
scaled by: Application) -- and then everything is sharp but smaller. This makes it bigger again, without
blur: fonts, window sizes, list rows and plots, by one factor.

The factor: ``$ANTARES_UI_SCALE``, else the number in ``~/.antares_ui_scale`` (e.g. ``1.5``), else 1.

    echo 1.5 > ~/.antares_ui_scale        # every ANTARES program, from the next start

The same file is in python_version/widgets/uiscale.py and beamtime_assistant/arpes_viewer/tkviewer/uiscale.py
(a test checks they are the same).
"""
import os

import tkinter as tk
from tkinter import ttk

FILE = os.path.join(os.path.expanduser("~"), ".antares_ui_scale")
_state = {"factor": None, "patched": False}


def factor():
    """The magnification asked for (0.5 to 4; 1 when nothing or nonsense is set)."""
    if _state["factor"] is not None:
        return _state["factor"]
    text = os.environ.get("ANTARES_UI_SCALE", "")
    if not text.strip():
        try:
            with open(FILE, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = ""
    try:
        value = float(text.strip().rstrip("%").replace(",", ".")) if text.strip() else 1.0
    except ValueError:
        value = 1.0
    if value > 10:                                   # "150" (per cent)
        value /= 100.0
    value = min(4.0, max(0.5, value))
    _state["factor"] = value
    return value


def px(value):
    """A size in pixels, magnified."""
    return int(round(float(value) * factor()))


def dpi(value=90):
    """A matplotlib figure's dots per inch, magnified (a plot is drawn in pixels)."""
    return float(value) * factor()


def _scaled_geometry(text):
    """``"WxH+X+Y"`` with W and H magnified (positions left as they are)."""
    if not isinstance(text, str) or "x" not in text.split("+")[0].split("-")[0]:
        return text
    head = text
    rest = ""
    for sign in ("+", "-"):
        if sign in head[1:]:
            i = head.index(sign, 1)
            head, rest = head[:i], head[i:] + rest
    try:
        w, h = head.split("x")
        return "%dx%d%s" % (px(int(w)), px(int(h)), rest)
    except ValueError:
        return text


def _patch():
    if _state["patched"]:
        return
    _state["patched"] = True
    original_geometry = tk.Wm.wm_geometry

    def wm_geometry(self, newGeometry=None):
        return original_geometry(self, _scaled_geometry(newGeometry) if newGeometry else newGeometry)
    tk.Wm.wm_geometry = tk.Wm.geometry = wm_geometry

    original_column = ttk.Treeview.column

    def column(self, column, option=None, **kw):
        for key in ("width", "minwidth"):
            if key in kw and isinstance(kw[key], (int, float)):
                kw[key] = px(kw[key])
        return original_column(self, column, option, **kw)
    ttk.Treeview.column = column


def apply(root):
    """Magnify the windows of this process: call once, on the Tk root, before any font or window is made
    (fonts are in points, turned into pixels by Tk's scaling). Nothing changes at factor 1."""
    f = factor()
    if abs(f - 1.0) > 1e-3:
        try:
            root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * f)
        except tk.TclError:
            pass
        _patch()
    return f


def rows(root):
    """List rows (ttk.Treeview) as high as their font: call after the theme and the fonts are set."""
    from tkinter import font as tkfont
    try:
        height = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        ttk.Style(root).configure("Treeview", rowheight=max(20, int(height * 1.3) + 2))
    except tk.TclError:
        pass
