"""
ui/curves.py
============
The curve viewer: one-dimensional data (an EDC or MDC taken off a viewer
with "to list"). Every channel is drawn, with error bars where the dataset
carries a ``σ <name>`` channel (see :mod:`tools.curves`); channels can be
hidden and offset into a waterfall, and the table exported as text.
"""
import numpy as np
import tkinter as tk
from tkinter import ttk

from arpes_viewer.tools.spectra import curves as C
from tkviewer import tkbase as T

CHANNEL_COLOURS = ("#1f5aa6", "#c23b22", "#2a8a3e", "#8a4fb0", "#d08a00",
                   "#2aa1a8", "#6b6b6b", "#b0306e")


def colour(index):
    return CHANNEL_COLOURS[index % len(CHANNEL_COLOURS)]


class CurveWindow(tk.Toplevel):
    """Every channel of a curve dataset as a curve."""

    def __init__(self, app, data, filename, colormap="gray", flip=False, master=None):
        tk.Toplevel.__init__(self, master or (app.root if app is not None else None))
        self.app, self.data, self.filename = app, data, filename
        self.colormap, self.flip = colormap, flip
        self.kind = data.kind
        scan = data.scan
        self.x = np.asarray(scan.x, dtype=float).reshape(-1)
        values = np.asarray(scan.value, dtype=float)
        self.values = values[:, None] if values.ndim == 1 else values
        if self.values.shape[0] != self.x.size and self.values.shape[1] == self.x.size:
            self.values = self.values.T
        self.info = dict(scan.info or {})
        self.names = C.channel_names(self.info, self.values.shape[1], self.kind)
        self.x_label = (scan.labels or {}).get("x") or (
            "Energy (eV)" if self.kind != "mdc" else "Angle (deg)")
        self.value_label = C.value_label(self.info)
        self.children_windows = []
        self.title("%s  [%s]" % (filename, self.kind))
        self.geometry("1000x700")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        self.redraw()

    # -- layout ------------------------------------------------------------------
    def _build(self):
        menubar = tk.Menu(self)
        self.configure(menu=menubar)
        functions = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Export", menu=functions)
        functions.add_command(label="Export as text...", command=self.export_text)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=4, pady=2)
        self.errors_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Error bars", variable=self.errors_var,
                        command=self.redraw).pack(side="left")
        ttk.Label(bar, text="Offset").pack(side="left", padx=(8, 2))
        self.offset_var = tk.StringVar(value="0")
        e = ttk.Entry(bar, textvariable=self.offset_var, width=8)
        e.pack(side="left")
        e.bind("<Return>", lambda ev: self.redraw())
        self.readout = ttk.Label(bar, text="")
        self.readout.pack(side="left", padx=8)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=4)
        ttk.Label(left, text="Channels").pack(anchor="w")
        self.channel_vars = {}
        for index in C.data_channels(self.names):
            var = tk.BooleanVar(value=True)
            tk.Checkbutton(left, text=self.names[index], variable=var, fg=colour(index),
                           command=self.redraw, anchor="w").pack(fill="x")
            self.channel_vars[index] = var
        self.plot = T.PlotFrame(body, figsize=(7.5, 5))
        self.plot.pack(side="left", fill="both", expand=True)
        self.ax = self.plot.figure.add_subplot(111)
        self.plot.canvas.mpl_connect("motion_notify_event", self._moved)
        self.status = ttk.Label(self, text="", anchor="w", relief="sunken")
        self.status.pack(side="bottom", fill="x")

    def say(self, text):
        self.status.configure(text=text)

    def close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        for window in list(self.children_windows):
            try:
                window.destroy()
            except tk.TclError:
                pass
        try:
            self.data.close()           # this window's reference to it
        except Exception:                                  # noqa: BLE001
            pass
        if self.app is not None:
            self.app.forget_viewer(self)
        self.destroy()

    def set_colormap(self, name, flip):
        self.colormap, self.flip = name, flip

    def shown_channels(self):
        return [i for i, var in self.channel_vars.items() if var.get()]

    def offset(self):
        try:
            return float(self.offset_var.get())
        except ValueError:
            return 0.0

    def redraw(self):
        ax = self.ax
        xlim = ax.get_xlim() if ax.lines else None
        ax.clear()
        offset = self.offset()
        for order, index in enumerate(self.shown_channels()):
            y = self.values[:, index] + order * offset
            ax.plot(self.x, y, "o-", ms=2.5, lw=1.2, color=colour(index),
                    label=self.names[index])
            s = C.sigma_of(self.names, index)
            if s is not None and self.errors_var.get():
                sigma = self.values[:, s]
                good = np.isfinite(sigma) & np.isfinite(y)
                ax.errorbar(self.x[good], y[good], yerr=sigma[good], fmt="none",
                            ecolor=colour(index), elinewidth=0.8)
        ax.set_xlabel(self.x_label)
        ax.set_ylabel(self.value_label)
        ax.grid(True, alpha=0.25)
        if self.shown_channels():
            ax.legend(fontsize=8)
        if xlim is not None:
            ax.set_xlim(xlim)
        self.plot.draw()

    def _moved(self, event):
        if event.inaxes is self.ax and event.xdata is not None:
            self.readout.configure(text="x = %.5g   y = %.5g" % (event.xdata, event.ydata))

    def export_text(self):
        path = T.save_path(self, "Export curves", T.safe_stem(self.filename) + ".txt",
                           [("Text", "*.txt"), ("CSV", "*.csv")])
        if not path:
            return
        delimiter = "," if path.lower().endswith(".csv") else "\t"
        table = np.column_stack([self.x, self.values])
        header = delimiter.join([self.x_label] + list(self.names))
        np.savetxt(path, table, delimiter=delimiter, fmt="%.8g", header=header,
                   comments="", encoding="utf-8")
        self.say("Wrote %s" % path)
