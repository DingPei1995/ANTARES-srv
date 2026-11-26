# -*- coding: utf-8 -*-
"""
What Tk does not give ready-made and Qt did (srv12: Tk 8.5, Python 3.6).

tip(widget, text)          a tooltip (the text can be changed later by calling tip again)
set_enabled(widget, flag)  enable / disable a tk or ttk widget (keeps its colours right)
button(parent, text, command, kind)   a push button in one of the styles of widgets/style.py
label(parent, text, kind)  a label in one of the text styles
ScrollFrame                a page that scrolls (QScrollArea)
Flow                       children placed left to right, wrapped at the width (FlowLayout)
StatusBar                  a status line with timed messages (QStatusBar)
ask_yes_no / info / warning / error / ask_text / ask_float / ask_choice
                           every dialog goes through these, so the tests can answer them
                           (DIALOG_HOOK) and none of them is ever a native Qt box.
"""
import gc as _gc
import threading as _threading_mod
import time as _time
import tkinter as tk
from tkinter import messagebox, simpledialog

from . import style

# ---------------------------------------------------------------------------
# Tooltips
# ---------------------------------------------------------------------------


class _Tip(object):
    DELAY_MS = 600

    def __init__(self, widget):
        self.widget, self.text, self.window, self.job = widget, "", None, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, _event=None):
        self._cancel()
        if self.text:
            self.job = self.widget.after(self.DELAY_MS, self._show)

    def _leave(self, _event=None):
        self._cancel()
        if self.window is not None:
            self.window.destroy()
            self.window = None

    def _cancel(self):
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _show(self):
        self.job = None
        if not self.text or self.window is not None:
            return
        try:
            x = self.widget.winfo_rootx() + 12
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        except tk.TclError:
            return
        self.window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry("+%d+%d" % (x, y))
        tk.Label(tw, text=self.text, justify="left", background="#ffffe1", foreground=style.TEXT,
                 relief="solid", borderwidth=1, font=style.font("small"), padx=6, pady=3,
                 wraplength=520).pack()


def tip(widget, text):
    """Set (or change) the tooltip of a widget."""
    t = getattr(widget, "_srv12_tip", None)
    if t is None:
        t = widget._srv12_tip = _Tip(widget)
    t.text = text or ""


def tip_text(widget):
    t = getattr(widget, "_srv12_tip", None)
    return t.text if t is not None else ""


# ---------------------------------------------------------------------------
# Enabled / disabled
# ---------------------------------------------------------------------------

def set_enabled(widget, flag):
    flag = bool(flag)
    try:
        if hasattr(widget, "state") and callable(widget.state) and widget.winfo_class().startswith("T"):
            widget.state(["!disabled"] if flag else ["disabled"])          # ttk
        else:
            widget.configure(state="normal" if flag else "disabled")
        colors = getattr(widget, "_srv12_colors", None)
        if colors is not None:
            bg, fg = colors[0:2] if flag else colors[2:4]
            widget.configure(background=bg, activebackground=bg if not flag else colors[4])
    except tk.TclError:
        pass


def is_enabled(widget):
    try:
        if widget.winfo_class().startswith("T") and hasattr(widget, "instate"):
            return not widget.instate(["disabled"])
        return str(widget.cget("state")) != "disabled"
    except tk.TclError:
        return False


# ---------------------------------------------------------------------------
# Buttons and labels
# ---------------------------------------------------------------------------

def button(parent, text, command=None, kind="plain", width=None, **kw):
    """kind: plain, command, go, stop, atk, link, emergencyStop, emergencyFrontEnd, panelButton."""
    spec = style.BUTTONS.get(kind, style.BUTTONS["plain"])
    b = tk.Button(parent, text=text, command=command, font=style.font(spec["font"]),
                  background=spec["bg"], foreground=spec["fg"], activebackground=spec["active"],
                  activeforeground=spec["fg"], disabledforeground=spec["disabled_fg"],
                  relief=spec.get("relief", "raised"), borderwidth=spec.get("border", 1),
                  highlightthickness=0, padx=spec.get("padx", 8), pady=spec.get("pady", 2),
                  cursor="hand2", **kw)
    if width:
        b.configure(width=width)
    b._srv12_colors = (spec["bg"], spec["fg"], spec["disabled_bg"], spec["disabled_fg"], spec["active"])
    b._srv12_kind = kind
    return b


def label(parent, text="", kind="plain", tooltip=None, **kw):
    """kind: plain, muted, title, appTitle, pageTitle, section, cardTitle, device, tableHead,
    rowName, mono, note, warn, badge."""
    spec = style.LABELS.get(kind, style.LABELS["plain"])
    options = dict(text=text, font=style.font(spec["font"]), foreground=spec.get("fg", style.TEXT),
                   background=kw.pop("background", spec.get("bg", style.bg_of(parent))), anchor="w",
                   justify="left")
    if spec.get("box"):
        options.update(relief="solid", borderwidth=1, padx=8, pady=6)
    options.update(kw)
    widget = tk.Label(parent, **options)
    if tooltip:
        tip(widget, tooltip)
    return widget


def card(parent, **kw):
    """A white frame with a thin border (#card)."""
    return tk.Frame(parent, background=style.CARD, highlightbackground=style.BORDER,
                    highlightcolor=style.BORDER, highlightthickness=1, **kw)


# ---------------------------------------------------------------------------
# A scrolling page
# ---------------------------------------------------------------------------

class ScrollFrame(tk.Frame):
    """``.body`` is the frame to fill; it scrolls vertically (and horizontally when wider)."""

    def __init__(self, parent, background=style.BG, **kw):
        tk.Frame.__init__(self, parent, background=background, **kw)
        self.canvas = tk.Canvas(self, background=background, highlightthickness=0, borderwidth=0)
        self.vbar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.hbar = tk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.body = tk.Frame(self.canvas, background=background)
        self._item = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._body_changed)
        self.canvas.bind("<Configure>", self._canvas_changed)
        for sequence in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.canvas.bind_all(sequence, self._wheel, add="+")

    def _body_changed(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._canvas_changed()

    def _canvas_changed(self, _event=None):
        width = self.canvas.winfo_width()
        need = self.body.winfo_reqwidth()
        self.canvas.itemconfigure(self._item, width=max(width, need))
        self._bars()

    def _bars(self):
        try:
            show_h = self.body.winfo_reqwidth() > self.canvas.winfo_width() + 2
            show_v = self.body.winfo_reqheight() > self.canvas.winfo_height() + 2
            (self.hbar.grid if show_h else self.hbar.grid_remove)()
            (self.vbar.grid if show_v else self.vbar.grid_remove)()
        except tk.TclError:
            pass

    def _wheel(self, event):
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return
        while widget is not None and widget is not self:
            widget = getattr(widget, "master", None)
        if widget is None or not self.vbar.winfo_ismapped():
            return
        step = -1 if (getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0) else 1
        self.canvas.yview_scroll(step * 3, "units")

    def wanted_size(self):
        self.update_idletasks()
        return self.body.winfo_reqwidth(), self.body.winfo_reqheight()


# ---------------------------------------------------------------------------
# Flow: left to right, wrapped
# ---------------------------------------------------------------------------

class Flow(tk.Frame):
    """Children added with add(widget) are placed left to right and wrap at the frame width."""

    def __init__(self, parent, spacing=10, background=None, **kw):
        tk.Frame.__init__(self, parent, background=background or style.bg_of(parent), **kw)
        self.spacing, self.items, self._width = spacing, [], 0
        self.bind("<Configure>", self._on_configure)

    def add(self, widget):
        self.items.append(widget)
        self._place(self._width or 1400)
        return widget

    def _on_configure(self, event):
        if event.width != self._width:
            self._width = event.width
            self._place(event.width)

    def _place(self, width):
        x = y = line = 0
        s = self.spacing
        for w in self.items:
            ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
            if x and x + ww > width:
                x, y, line = 0, y + line + s, 0
            w.place(x=x, y=y)
            x += ww + s
            line = max(line, wh)
        self.configure(height=max(1, y + line), width=max(1, min(width, 1400)))


# ---------------------------------------------------------------------------
# Status bar
# ---------------------------------------------------------------------------

class StatusBar(tk.Frame):
    def __init__(self, parent, **kw):
        tk.Frame.__init__(self, parent, background=style.BG, highlightthickness=0, **kw)
        self.text = tk.Label(self, text="", anchor="w", background=style.BG, foreground=style.MUTED,
                             font=style.font("small"))
        self.text.pack(side="left", fill="x", expand=True, padx=8, pady=2)
        self._job = None

    def showMessage(self, text, timeout_ms=0):          # the Qt name: the converted code calls it
        self.text.configure(text=text)
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        if timeout_ms:
            self._job = self.after(timeout_ms, lambda: self.text.configure(text=""))

    def currentMessage(self):
        return self.text.cget("text")


# ---------------------------------------------------------------------------
# Dialogs (one place, so that the tests can answer them)
# ---------------------------------------------------------------------------

#: When set (tests), every dialog calls DIALOG_HOOK(kind, title, text, **extra) instead of opening;
#: its return value is the answer.
DIALOG_HOOK = None


def _hook(kind, title, text, **extra):
    return DIALOG_HOOK(kind, title, text, **extra)


def ask_yes_no(parent, title, text, default_no=True):
    if DIALOG_HOOK is not None:
        return bool(_hook("question", title, text))
    return messagebox.askyesno(title, text, parent=_top(parent), default="no" if default_no else "yes",
                               icon="warning")


def info(parent, title, text):
    if DIALOG_HOOK is not None:
        return _hook("info", title, text)
    messagebox.showinfo(title, text, parent=_top(parent))


def warning(parent, title, text):
    if DIALOG_HOOK is not None:
        return _hook("warning", title, text)
    messagebox.showwarning(title, text, parent=_top(parent))


def error(parent, title, text):
    if DIALOG_HOOK is not None:
        return _hook("error", title, text)
    messagebox.showerror(title, text, parent=_top(parent))


def ask_text(parent, title, text, initial="", password=False):
    """-> the text, or None (cancelled)."""
    if DIALOG_HOOK is not None:
        return _hook("text", title, text, initial=initial)
    return simpledialog.askstring(title, text, initialvalue=initial, parent=_top(parent),
                                  show="*" if password else None)


def ask_float(parent, title, text, initial=0.0):
    """-> a number, or None (cancelled)."""
    if DIALOG_HOOK is not None:
        return _hook("float", title, text, initial=initial)
    return simpledialog.askfloat(title, text, initialvalue=initial, parent=_top(parent))


def ask_choice(parent, title, text, choices, default=0):
    """A box with one button per choice (+ Cancel). -> the chosen text, or None."""
    if DIALOG_HOOK is not None:
        return _hook("choice", title, text, choices=choices)
    top = _top(parent)
    dialog = tk.Toplevel(top)
    dialog.title(title)
    dialog.configure(background=style.BG)
    dialog.transient(top)
    result = [None]
    tk.Label(dialog, text=text, justify="left", wraplength=480, background=style.BG,
             font=style.font("plain")).pack(padx=16, pady=(14, 10), anchor="w")
    row = tk.Frame(dialog, background=style.BG)
    row.pack(padx=12, pady=(0, 12), anchor="e")

    def choose(value):
        result[0] = value
        dialog.destroy()

    for i, choice in enumerate(list(choices) + ["Cancel"]):
        b = button(row, choice, lambda c=choice: choose(None if c == "Cancel" else c),
                   "command" if i == default else "plain")
        b.pack(side="left", padx=4)
        if i == default:
            b.focus_set()
    dialog.bind("<Escape>", lambda _e: choose(None))
    dialog.grab_set()
    dialog.wait_window()
    return result[0]


def _top(widget):
    try:
        return widget.winfo_toplevel() if widget is not None else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Tk variables deleted by the window thread only
# ---------------------------------------------------------------------------
# A StringVar / BooleanVar of a closed window is freed whenever the garbage collector runs, which can
# be in a worker thread (poller, scan engine); Tk then refuses ("main thread is not in main loop").
# install_variable_guard() makes such a deletion wait for flush_variables(), which the window thread
# calls (ui/app.py, AppContext.pump).
import threading as _threading

_PENDING = []
_PENDING_LOCK = _threading.Lock()

#: How often the window thread collects the garbage (automatic collection is off: see install_variable_guard).
COLLECT_S = 2.0
_GC = {"last": 0.0}


def install_variable_guard():
    variable = tk.Variable
    if getattr(variable, "_srv12_guard", False):
        return
    original = variable.__del__

    def guarded(self):
        if _threading.current_thread() is _threading.main_thread():
            original(self)
        else:
            with _PENDING_LOCK:
                _PENDING.append(self)             # kept until the window thread deletes it

    variable.__del__ = guarded
    # Python collects reference cycles in whichever thread allocates; a worker thread (Tango readings, a file
    # being read) would then delete the Tk objects of closed windows (images, Tcl objects) from the wrong
    # thread, and Tcl aborts the program. Automatic collection is off; the window thread collects
    # (flush_variables, every COLLECT_S).
    _gc.disable()
    variable._srv12_guard = True
    variable._srv12_original_del = original


def flush_variables():
    """In the window thread: delete the Tk variables put off by the guard, and every COLLECT_S collect the
    garbage (cycles of closed windows: images, Tcl objects) -- here, not in whatever thread allocates."""
    now = _time.time()
    if now - _GC["last"] >= COLLECT_S and _threading_mod.current_thread() is _threading_mod.main_thread():
        _GC["last"] = now
        _gc.collect()
    with _PENDING_LOCK:
        pending = _PENDING[:]
        del _PENDING[:]
    original = getattr(tk.Variable, "_srv12_original_del", None)
    for item in pending:
        try:
            original(item)
        except Exception:
            pass
