# -*- coding: utf-8 -*-
"""
"Stage schematic": push button beside the title of Main Chamber Positions, and the window it opens
(srv12 version: Tk + matplotlib TkAgg).

The window draws the QuickAlignment schematic of ANTARES-stage-alignment (stage_model/schematic.py:
top view + sample plane, at scale) from the LIVE positions of the stage. The drawing follows the
motors while the window is open (redrawn at most once a second, only when a value changed); nothing
is read when it is closed.

On top of the QuickAlignment drawing, this interface marks:
  top view       +ST and +SN (directions in which the sample moves when the motor value grows),
                 SRz, and the analyser entrance slit (along ST)
  sample plane   +ST, +SZ (sample motion seen from the analyser), PIX / PIY of the piezo stage, and
                 the slit direction through the beam spot

Inputs (config/acquisition.json, motors.axes): S-T, S-N, S-Z, S-Rn, S-Rz, PI X, PI Y; the optic
position ZP S (zone plate + OSA) or CAP S (capillary), chosen in the window.
"""
import json
import logging
import os
import time
import tkinter as tk
from tkinter import ttk

from widgets import images, style, tkutil, uiscale

log = logging.getLogger("antares.stage_schematic")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PICTURE = os.path.join(ROOT, "assets", "images", "stage_geometry.png")
# motor of the model -> axis name of config/acquisition.json
AXES = (("st", "S-T"), ("sn", "S-N"), ("sz", "S-Z"), ("srn", "S-Rn"), ("srz", "S-Rz"), ("pix", "PI X"),
        ("piy", "PI Y"))
OPTICS = (("zone plate + OSA", "ZP S"), ("capillary", "CAP S"))
SLIT = "#0f766e"
AXIS = "#15803d"


def picture_window(parent):
    """The static figure of ANTARES-stage-alignment (axis definitions), scaled to the window."""
    top = tk.Toplevel(parent, background="#ffffff")
    top.title("ANTARES - stage geometry and axis definitions (ANTARES-stage-alignment)")
    top.geometry("1300x520")
    box = tk.Label(top, background="#ffffff", text="Picture not found: %s" % PICTURE)
    box.pack(fill="both", expand=True, padx=6, pady=6)
    state = {"size": None}

    def fit(_event=None):
        w, h = max(100, box.winfo_width()), max(80, box.winfo_height())
        if state["size"] == (w, h):
            return
        state["size"] = (w, h)
        a = images.scaled_array(os.path.basename(PICTURE), w, h)
        if a is not None:
            box.image = images.photo_from_array(box, a)
            box.configure(image=box.image, text="")
    box.bind("<Configure>", fit)
    return top


def mark_directions(ax_top, ax_plane, m, analyser=None):
    """The marks of this interface on top of the QuickAlignment drawing (see the module text)."""
    import numpy as np
    kw = dict(arrowprops=dict(arrowstyle="-|>", color=AXIS, lw=1.6), xycoords="axes fraction",
              textcoords="axes fraction", fontsize=8, color=AXIS)
    o = (0.80, 0.16)
    ax_top.annotate("", xy=(o[0] + 0.09, o[1] - 0.09), xytext=o, **kw)
    ax_top.annotate("", xy=(o[0] + 0.09, o[1] + 0.09), xytext=o, **kw)
    ax_top.text(o[0] + 0.10, o[1] - 0.12, "+ST", transform=ax_top.transAxes, color=AXIS, fontsize=8)
    ax_top.text(o[0] + 0.10, o[1] + 0.10, "+SN", transform=ax_top.transAxes, color=AXIS, fontsize=8)
    ax_top.text(0.02, 0.98, "green arrows: the sample moves this way\nwhen the motor value grows; SRz: about Z",
                transform=ax_top.transAxes, color=AXIS, fontsize=7, va="top")
    if analyser is not None:                              # entrance slit, along ST, at the analyser front
        t = np.array([1.0, -1.0]) / np.sqrt(2.0)
        n = np.array([1.0, 1.0]) / np.sqrt(2.0)
        front = -n * float(analyser.distance)
        half = 1.2 * float(analyser.tip_radius) + 1.0
        a, b = front - half * t, front + half * t
        ax_top.plot([a[0], b[0]], [a[1], b[1]], color=SLIT, lw=3.0, solid_capstyle="butt")
        ax_top.annotate("analyser slit (along ST)", xy=(b[0], b[1]), xytext=(b[0] + 1.0, b[1] - 3.0),
                        color=SLIT, fontsize=7, arrowprops=dict(arrowstyle="-", color=SLIT, lw=0.8))
    o = (0.05, 0.07)
    ax_plane.annotate("", xy=(o[0] + 0.14, o[1]), xytext=o, **kw)
    ax_plane.annotate("", xy=(o[0], o[1] + 0.14), xytext=o, **kw)
    ax_plane.text(o[0] + 0.15, o[1] - 0.01, "+ST", transform=ax_plane.transAxes, color=AXIS, fontsize=8,
                  va="center")
    ax_plane.text(o[0] - 0.01, o[1] + 0.16, "+SZ", transform=ax_plane.transAxes, color=AXIS, fontsize=8)
    ax_plane.text(0.97, 0.03, "piezo: PIX left -> right, PIY down -> up\n(0 .. 300 um, centre 150, 150)",
                  transform=ax_plane.transAxes, color="#8c564b", fontsize=7, ha="right", va="bottom")
    ax_plane.annotate("", xy=(m.st - 6.0, m.sz), xytext=(m.st + 6.0, m.sz),
                      arrowprops=dict(arrowstyle="<->", color=SLIT, lw=1.6, linestyle="--"))
    ax_plane.text(m.st - 6.2, m.sz - 0.5, "slit direction", color=SLIT, fontsize=7, ha="left", va="bottom")


class StageSchematicWindow(tk.Toplevel):
    def __init__(self, ctx, parent):
        tk.Toplevel.__init__(self, parent, background=style.BG, padx=8, pady=8)
        self.ctx = ctx
        self.title("ANTARES - sample stage, live (QuickAlignment schematic)")
        self.values, self.dirty, self.last_draw, self.scope = {}, True, 0.0, None
        row = tk.Frame(self, background=style.BG)
        row.pack(fill="x")
        tkutil.label(row, "Focusing optic").pack(side="left")
        self.optic_var = tk.StringVar(value=OPTICS[0][0])
        self.optic = ttk.Combobox(row, textvariable=self.optic_var, values=[name for name, _ in OPTICS],
                                  state="readonly", width=18)
        self.optic.bind("<<ComboboxSelected>>", lambda _e: self._changed())
        self.optic.pack(side="left", padx=6)
        self.config_text = tkutil.label(row, "", "muted")
        self.config_text.pack(side="left", padx=6, fill="x", expand=True)
        tkutil.button(row, "Axis definitions (figure)", self._picture).pack(side="right")
        self.readout = tkutil.label(self, "Waiting for the positions...", "mono")
        self.readout.pack(anchor="w", pady=4)
        self.figure = self.canvas = None
        try:
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            from matplotlib.figure import Figure
            self.figure = Figure(figsize=(11, 5), dpi=uiscale.dpi(90))
            self.canvas = FigureCanvasTkAgg(self.figure, master=self)
            self.canvas.get_tk_widget().pack(fill="both", expand=True)
        except ImportError as exc:
            log.warning("matplotlib missing: static figure only (%s)", exc)
            tkutil.label(self, "matplotlib is not installed: only the static figure can be shown.").pack()
        self._picture_window = None
        self._timer = None
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.bind("<Destroy>", lambda e: self._stop() if e.widget is self else None)
        self.geometry("1250x640")
        self.start()

    def optic_index(self):
        names = [name for name, _ in OPTICS]
        return names.index(self.optic_var.get()) if self.optic_var.get() in names else 0

    # ---- readings: only while the window is open -------------------------------------
    def start(self):
        if self.scope is None:
            from widgets.base import Scope
            axes = self._axes()
            self.scope = Scope(self.ctx.gateway, self.ctx.poller, self, self)
            for key, name in AXES + tuple((name, name) for _, name in OPTICS):
                spec = axes.get(name)
                if spec:
                    self.scope.watch_attribute(spec["device"], spec["attribute"],
                                               lambda payload, k=key: self._value(k, payload))
            self._tick()

    def hide(self):
        self._stop()
        self.withdraw()

    def show(self):
        self.deiconify()
        self.lift()
        self.start()

    def _stop(self):
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except Exception:
                pass
            self._timer = None
        if self.scope is not None:
            self.scope.release()
            self.scope = None

    def statusBar(self):
        return None

    def _axes(self):
        try:
            with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
                return json.load(fh)["motors"]["axes"]
        except (OSError, ValueError, KeyError):
            return {}

    def _value(self, key, payload):
        value = payload.get("value") if isinstance(payload, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and self.values.get(key) != value:
            self.values[key] = float(value)
            self._changed()

    def _changed(self):
        self.dirty = True

    def _tick(self):
        if self.dirty and time.time() - self.last_draw >= 0.9:
            self.draw()
        self._timer = self.after(1000, self._tick)

    # ---- drawing -------------------------------------------------------------
    def motors(self):
        from stage_model.stage import MotorPositions
        defaults = MotorPositions()
        return MotorPositions(**{k: self.values.get(k, getattr(defaults, k)) for k, _ in AXES})

    def draw(self):
        self.dirty, self.last_draw = False, time.time()
        m = self.motors()
        missing = [name for key, name in AXES if key not in self.values]
        self.readout.configure(text="ST %.4f   SN %.4f   SZ %.4f mm   SRn %.3f   SRz %.3f deg   PIX %.1f   PIY %.1f um%s"
                               % (m.st, m.sn, m.sz, m.srn, m.srz, m.pix, m.piy,
                                  ("      not read yet (default used): " + ", ".join(missing)) if missing else ""))
        if self.figure is None:
            return
        try:
            from stage_model.calibration import CalibrationStore
            from stage_model.collision import collisions
            from stage_model.geometry import SampleLayout
            from stage_model.schematic import draw_schematic
            from stage_model.stage import StageModel, focus_correction
            optic_type, optic_axis = OPTICS[self.optic_index()]
            record = CalibrationStore().latest(optic_type)
            layout = SampleLayout()
            model = StageModel(record.config, layout.plate)
            cal = record.optics
            position = self.values.get(optic_axis)
            result = focus_correction(model, m, layout, cal, position)
            geo = record.collision_geometry()
            fixed_y = cal.reference_y(model)
            hits = collisions(model, m, layout, geo, [result.focus_y], fixed_y)
            ax_top, ax_plane = draw_schematic(self.figure, model, m, layout, result, optic_type, geo, tuple(hits),
                                              fixed_y)
            mark_directions(ax_top, ax_plane, m, geo.analyzer)
            self.config_text.configure(text="configuration: %s%s" % (
                record.label, "" if position is not None else "   (%s not read: its reference position used)"
                % optic_axis))
            self.error = None
        except Exception as exc:                         # a drawing error never closes the window
            log.exception("stage schematic")
            self.error = exc
            self.figure.clear()
            self.figure.text(0.02, 0.5, "Cannot draw: %s: %s" % (type(exc).__name__, exc), color="#b91c1c")
        self.canvas.draw_idle()

    def _picture(self):
        try:
            if self._picture_window is not None and self._picture_window.winfo_exists():
                self._picture_window.deiconify()
                self._picture_window.lift()
                return
        except tk.TclError:
            pass
        self._picture_window = picture_window(self)


def schematic_button(parent, ctx, parent_window):
    """The push button beside the title; its window is made once and closes with the panel
    (a Toplevel child of the panel window is destroyed with it)."""
    holder = {}

    def show():
        window = holder.get("window")
        try:
            alive = window is not None and window.winfo_exists()
        except tk.TclError:
            alive = False
        if not alive:
            window = holder["window"] = StageSchematicWindow(ctx, parent_window)
        else:
            window.show()

    button = tkutil.button(parent, "Stage schematic", show, "command")
    tkutil.tip(button, "Live drawing of the sample stage (QuickAlignment of ANTARES-stage-alignment): positions, "
               "axis directions, analyser slit")
    button.dialog = lambda: holder.get("window")
    return button
