# -*- coding: utf-8 -*-
"""Colours and fonts of the interface (srv12 version: Tk). Change the look here.

The colours are upstream's (ANTARES Python Control, widgets/style.py); the Qt style
sheet becomes font names, button styles and label styles used by widgets/tkutil.py.
"""
import tkinter as tk
from tkinter import font as tkfont

BG = "#f3f4f6"
CARD = "#ffffff"
BORDER = "#dfe3e8"
TEXT = "#1f2933"
MUTED = "#6b7280"
ACCENT = "#2563eb"
OK_GREEN = "#15803d"
DANGER = "#b91c1c"

# state -> (background, text, border). Hues follow the usual Tango convention
# (OPEN/ON green, CLOSE/OFF white, MOVING blue, STANDBY yellow, FAULT red, ALARM orange).
STATE_STYLE = {
    "ON": ("#16a34a", "#ffffff", "#16a34a"), "OPEN": ("#16a34a", "#ffffff", "#16a34a"),
    "EXTRACT": ("#16a34a", "#ffffff", "#16a34a"), "RUNNING": ("#166534", "#ffffff", "#166534"),
    "OFF": ("#ffffff", TEXT, "#9aa5b1"), "CLOSE": ("#ffffff", TEXT, "#9aa5b1"),
    "INSERT": ("#ffffff", TEXT, "#9aa5b1"),
    "MOVING": ("#3b82f6", "#ffffff", "#3b82f6"), "STANDBY": ("#facc15", TEXT, "#eab308"),
    "FAULT": ("#dc2626", "#ffffff", "#dc2626"), "ALARM": ("#f97316", "#ffffff", "#f97316"),
    "INIT": ("#d6c97a", TEXT, "#bfb15f"), "DISABLE": ("#c026d3", "#ffffff", "#c026d3"),
    "UNKNOWN": ("#9ca3af", "#ffffff", "#9ca3af"),
}
NO_ANSWER = ("#e5e7eb", MUTED, "#cbd5e1")
QUALITY_BG = {"VALID": "#f8fafc", "ALARM": "#ffedd5", "WARNING": "#fef9c3", "CHANGING": "#dbeafe",
              "INVALID": "#e5e7eb"}

# Pressure colours (config/vacuum.json gives the limits): level -> (background, text)
LEVEL_STYLE = {"good": ("#dcfce7", "#14532d"), "warning": ("#fef08a", "#713f12"),
               "bad": ("#fecaca", "#7f1d1d"), "unknown": ("#e5e7eb", MUTED)}

# ---------------------------------------------------------------------------
# Fonts: DejaVu Sans / Liberation Sans exist on srv12 (CentOS 7); Segoe UI does not.
# ---------------------------------------------------------------------------
SANS = ("DejaVu Sans", "Liberation Sans", "Helvetica")
MONO = ("DejaVu Sans Mono", "Liberation Mono", "Courier")
_FONTS = {}
_SPEC = {   # name -> (mono?, size in points, weight)
    "plain": (False, 9, "normal"), "bold": (False, 9, "bold"), "small": (False, 8, "normal"),
    "smallBold": (False, 8, "bold"), "appTitle": (False, 12, "bold"), "pageTitle": (False, 15, "bold"),
    "section": (False, 11, "bold"), "cardTitle": (False, 10, "bold"), "mono": (True, 9, "normal"),
    "monoBold": (True, 9, "bold"), "big": (False, 11, "bold"), "panel": (False, 10, "bold"),
}


def _family(choices, root):
    try:
        have = set(tkfont.families(root))
    except tk.TclError:
        have = set()
    for name in choices:
        if name in have:
            return name
    return choices[-1]


def setup(root):
    """Create the named fonts and set the default font of the Tk root. Call once."""
    sans, mono = _family(SANS, root), _family(MONO, root)
    for name, (is_mono, size, weight) in _SPEC.items():
        _FONTS[name] = tkfont.Font(root=root, family=mono if is_mono else sans, size=size, weight=weight)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=sans, size=9)
        except tk.TclError:
            pass
    try:
        tkfont.nametofont("TkFixedFont").configure(family=mono, size=9)
    except tk.TclError:
        pass
    root.option_add("*Background", BG)
    root.option_add("*Entry.Background", "#ffffff")
    root.option_add("*Listbox.Background", "#ffffff")
    root.option_add("*Text.Background", "#ffffff")
    root.option_add("*Spinbox.Background", "#ffffff")
    root.option_add("*selectBackground", "#dbeafe")
    root.option_add("*selectForeground", TEXT)
    try:
        from tkinter import ttk
        s = ttk.Style(root)
        if "clam" in s.theme_names():
            s.theme_use("clam")
        s.configure(".", font=_FONTS["plain"], background=BG)
        s.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", rowheight=22)
        s.configure("Treeview.Heading", font=_FONTS["smallBold"])
        s.configure("TNotebook.Tab", font=_FONTS["bold"], padding=(14, 5))
    except Exception:
        pass


def font(name="plain"):
    """A named font (after setup()), else a tuple Tk understands."""
    if name in _FONTS:
        return _FONTS[name]
    is_mono, size, weight = _SPEC.get(name, _SPEC["plain"])
    return ((MONO if is_mono else SANS)[0], size, weight)


# ---------------------------------------------------------------------------
# Button and label styles (the object names of the Qt style sheet)
# ---------------------------------------------------------------------------
BUTTONS = {
    "plain": dict(bg="#ffffff", fg=TEXT, active="#eef2ff", disabled_bg="#f3f4f6", disabled_fg="#a0a7b3",
                  font="plain"),
    "command": dict(bg="#ffffff", fg=TEXT, active="#eef2ff", disabled_bg="#f3f4f6", disabled_fg="#a0a7b3",
                    font="bold"),
    "atk": dict(bg="#ffffff", fg="#6d28d9", active="#eef2ff", disabled_bg="#f3f4f6", disabled_fg="#b6bcc6",
                font="bold", padx=4),
    "go": dict(bg="#1d4ed8", fg="#ffffff", active="#1e40af", disabled_bg="#e5e7eb", disabled_fg="#9ca3af",
               font="bold", padx=14, pady=3),
    "stop": dict(bg="#dc2626", fg="#ffffff", active="#b91c1c", disabled_bg="#f0a3a3", disabled_fg="#ffffff",
                 font="big", padx=18, pady=5, border=2),
    "emergencyStop": dict(bg="#dc2626", fg="#ffffff", active="#b91c1c", disabled_bg="#fecaca",
                          disabled_fg="#ffffff", font="big", padx=14, pady=6, border=2),
    "emergencyFrontEnd": dict(bg="#7f1d1d", fg="#fde047", active="#450a0a", disabled_bg="#d6b4b4",
                              disabled_fg="#fff7c2", font="big", padx=14, pady=6, border=2),
    "panelButton": dict(bg="#ffffff", fg=TEXT, active="#eef2ff", disabled_bg="#f3f4f6",
                        disabled_fg="#a0a7b3", font="panel", padx=16, pady=10),
    "link": dict(bg=BG, fg=ACCENT, active=BG, disabled_bg=BG, disabled_fg="#a0a7b3", font="plain",
                 relief="flat", border=0, padx=2),
}

LABELS = {
    "plain": dict(font="plain"),
    "bold": dict(font="bold"),
    "muted": dict(font="plain", fg=MUTED),
    "appTitle": dict(font="appTitle"),
    "pageTitle": dict(font="pageTitle"),
    "pageSub": dict(font="plain", fg=MUTED),
    "section": dict(font="section"),
    "sectionTitle": dict(font="section"),
    "cardTitle": dict(font="cardTitle"),
    "device": dict(font="small", fg=MUTED),
    "badge": dict(font="smallBold", fg=MUTED),
    "tableHead": dict(font="smallBold", fg=MUTED),
    "rowName": dict(font="bold"),
    "mono": dict(font="mono"),
    "note": dict(font="plain", fg="#78350f", bg="#fffbeb", box=True),
    "warn": dict(font="bold", fg="#991b1b", bg="#fef2f2", box=True),
    "synTitle": dict(font="cardTitle"),
}


def bg_of(widget):
    try:
        return widget.cget("background")
    except (tk.TclError, AttributeError):
        return BG


def pill(widget, colors):
    """A label drawn as the coloured pill of a state (background, text, border)."""
    widget.configure(background=colors[0], foreground=colors[1], highlightbackground=colors[2],
                     highlightcolor=colors[2], highlightthickness=1)
