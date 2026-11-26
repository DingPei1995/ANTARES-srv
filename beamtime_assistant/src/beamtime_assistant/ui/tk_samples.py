"""Samples & devices on srv12 / srv11 (Tk): the plate is READ from a file prepared on another computer.

Drawing the samples and finding them on photos stays on the computer where QuickAlignment
(ANTARES-stage-alignment) or the Windows Beamtime Assistant runs: its Samples tab, then File > Save, gives a
.json file (a session, or a plate layout) with the plate type, every sample (position, size, height H) and the
devices on the substrates. Here:

    Load sample file (.json)...    the plate, its samples and devices, drawn and listed (read only, with the
                                   placement check of QuickAlignment: outside the sample area, overlapping ...)
    Focusing optic                 its newest configuration (configs/stage_alignment) gives SN_f
    Set SN by eye                  the SN read on the beamline when the sample top surface is on the camera
                                   reference line (SRn 120, SRz 0) gives H (QuickAlignment's height check)
    Samples and devices done       asks whether the heights H are accurate (else SN comes from Set SN by eye),
                                   saves the plate to the work folder and gives it to the assistant

The same steps as upstream's ui/workbench.py (QuickAlignment's Samples tab + "Samples and devices done"); the
computations are QuickAlignment's (core/geometry.py, core/stage.py), unchanged.
"""
import json
import os
import tkinter as tk
from tkinter import filedialog, ttk

from .._vendor.quickalignment.core.calibration import CalibrationStore
from .._vendor.quickalignment.core.geometry import SampleLayout
from .._vendor.quickalignment.core.session import Session
from .._vendor.quickalignment.core.stage import OPTIC_TYPES, check_height, height_from_sn, sn_from_height
from .. import settings as settings_module

DONE = "Samples and devices done \u25b6"
SET_SN = "Set SN by eye"
PREPARE = ("Prepare the samples on another computer first: QuickAlignment (ANTARES-stage-alignment) or the "
           "Windows Beamtime Assistant, Samples tab (draw the samples on the plate, or find them on a photo; mark "
           "the devices), then File > Save: a .json file. Copy it to this computer (e.g. into the data folder) "
           "and load it here.")
LAST_FILE = os.path.join(os.path.expanduser("~"), ".antares_beamtime_assistant", "last_sample_file.txt")

COLOR_PLATE, COLOR_RISER, COLOR_BLOCK = "#c9c9c9", "#e6e6e6", "#d4d4d4"
COLOR_PAD, COLOR_SCREW = "#e8c400", "#4a3c36"
COLOR_SAMPLE, COLOR_SAMPLE_BAD = "#ffb366", "#ec8080"
COLOR_DEVICE, COLOR_BEAM = "#1f4fd6", "#d62728"


def read_sample_file(path):
    """A QuickAlignment session or plate layout file -> SampleLayout (ValueError if it is not one)."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return Session.from_dict(data).layout


def remembered_file():
    try:
        with open(LAST_FILE, "r", encoding="utf-8") as fh:
            path = fh.read().strip()
        return path if os.path.exists(path) else ""
    except OSError:
        return ""


def remember_file(path):
    try:
        os.makedirs(os.path.dirname(LAST_FILE), exist_ok=True)
        with open(LAST_FILE, "w", encoding="utf-8") as fh:
            fh.write(path)
    except OSError:
        pass


class PlateCanvas(tk.Canvas):
    """The plate seen from the sample side, tab up, with the samples and devices (read only)."""

    def __init__(self, parent, width=520, height=460):
        tk.Canvas.__init__(self, parent, width=width, height=height, background="#ffffff", highlightthickness=1,
                           highlightbackground="#dfe3e8")
        self.layout_model = None
        self.selected = None
        self.on_motion = None
        self.bind("<Configure>", lambda _e: self.draw())
        self.after_idle(lambda: self.winfo_toplevel().bind("<Configure>", lambda e: e.widget is
                                                           self.winfo_toplevel() and self.draw(), add="+"))
        self.bind("<Motion>", self._motion)

    def set_layout(self, layout):
        self.layout_model = layout
        self.draw()

    def _frame(self):
        plate = self.layout_model.plate
        top = plate.height / 2 + plate.neck_height + plate.tab_height
        lowest = plate.lowest_v()                       # negative: the bottom edge of the plate (mm)
        u0, u1 = -plate.width / 2 - 2.5, plate.width / 2 + 2.5
        v0, v1 = lowest - 2.5, top + 2.5
        w, h = max(50, self.winfo_width()), max(50, self.winfo_height())
        try:                                            # the part of the canvas that is on screen
            top_level = self.winfo_toplevel()
            visible = top_level.winfo_height() - (self.winfo_rooty() - top_level.winfo_rooty()) - 6
            if visible > 50:
                h = min(h, visible)
        except tk.TclError:
            pass
        scale = min(w / (u1 - u0), h / (v1 - v0))
        ox = (w - scale * (u1 - u0)) / 2 - scale * u0
        oy = (h - scale * (v1 - v0)) / 2 + scale * v1
        return scale, ox, oy

    def xy(self, u, v):
        scale, ox, oy = self._frame()
        return ox + scale * u, oy - scale * v

    def uv(self, x, y):
        scale, ox, oy = self._frame()
        return (x - ox) / scale, (oy - y) / scale

    def _rect(self, r, fill, outline="black", width=1):
        u0, v0, u1, v1 = r
        x0, y0 = self.xy(u0, v1)
        x1, y1 = self.xy(u1, v0)
        return self.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=width)

    def _motion(self, event):
        if self.layout_model is not None and self.on_motion is not None:
            self.on_motion(*self.uv(event.x, event.y))

    def draw(self):
        self.delete("all")
        if self.layout_model is None:
            self.create_text(self.winfo_width() / 2, self.winfo_height() / 2, width=max(100, self.winfo_width() - 40),
                             text="No sample file loaded yet.\n\n" + PREPARE, fill="#6b7280", justify="center")
            return
        layout, plate = self.layout_model, self.layout_model.plate
        points = []
        for u, v in plate.outline():
            points += self.xy(u, v)
        self.create_polygon(*points, fill=COLOR_PLATE, outline="black", width=1.5)
        self._rect(plate.riser_bounds(), COLOR_RISER)
        if plate.contact_block:
            self._rect(plate.contact_block, COLOR_BLOCK)
            for pad in plate.contact_pads:
                self._rect(pad, COLOR_PAD, "#8a7400")
            r = plate.screw_diameter / 2
            for u, v in plate.screws:
                x0, y0 = self.xy(u - r, v + r)
                x1, y1 = self.xy(u + r, v - r)
                self.create_oval(x0, y0, x1, y1, fill=COLOR_SCREW, outline="black")
        u0, v0, u1, v1 = plate.riser_bounds()
        for i in range(int(u0), int(u1) + 1):
            self.create_line(*(self.xy(i, v0) + self.xy(i, v1)), fill="#808080" if i % 5 == 0 else "#b8b8b8",
                             dash=(1, 3))
        for j in range(int(v0), int(v1) + 1):
            self.create_line(*(self.xy(u0, j) + self.xy(u1, j)), fill="#808080" if j % 5 == 0 else "#b8b8b8",
                             dash=(1, 3))
        for i in (-5, 0, 5):
            x, y = self.xy(i, plate.lowest_v())
            self.create_text(x, y + 10, text=str(i), font=("TkDefaultFont", 8))
            x, y = self.xy(-plate.width / 2, i)
            self.create_text(x - 12, y, text=str(i), font=("TkDefaultFont", 8))
        for sample in layout.samples:
            ok = not layout.warnings(sample)
            s0, t0, s1, t1 = sample.bounds()
            item = self._rect((s0, t0, s1, t1), COLOR_SAMPLE if ok else COLOR_SAMPLE_BAD,
                              "#1d4ed8" if sample is self.selected else "black",
                              3 if sample is self.selected else 1)
            x, y = self.xy(s0, t1)
            self.create_text(x + 3, y + 2, text=sample.name, anchor="nw", font=("TkDefaultFont", 8, "bold"))
            for device in sample.devices:
                du, dv = device.position(sample)
                good = not layout.device_warnings(sample, device)
                self._rect((du - device.length / 2, dv - device.width / 2, du + device.length / 2,
                            dv + device.width / 2), "", COLOR_DEVICE if good else "#c00000")
                x, y = self.xy(du, dv)
                self.create_oval(x - 5, y - 5, x + 5, y + 5, outline=COLOR_DEVICE if good else "#c00000", width=2)
                self.create_line(x - 8, y, x + 8, y, fill=COLOR_DEVICE)
                self.create_line(x, y - 8, x, y + 8, fill=COLOR_DEVICE)
                self.create_text(x + 8, y - 8, text=device.name, anchor="sw", fill=COLOR_DEVICE,
                                 font=("TkDefaultFont", 8))
            del item
        x, y = self.xy(0, 0)
        self.create_line(x - 6, y, x + 6, y, fill=COLOR_BEAM, width=2)
        self.create_line(x, y - 6, x, y + 6, fill=COLOR_BEAM, width=2)


class SamplesWindow(tk.Toplevel):
    """Samples & devices. on_done() after "Samples and devices done" (the plate given to the assistant)."""

    def __init__(self, parent, assistant, on_done=None, optic=None, path=None):
        tk.Toplevel.__init__(self, parent)
        from widgets import style, tkutil
        self.style, self.tk_util = style, tkutil
        self.a, self.on_done = assistant, on_done
        self.title("ANTARES Beamtime Assistant \u2014 samples and devices")
        self.configure(background=style.BG)
        self.store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
        self.layout_model, self.path = None, None
        self._sn_typed = False
        self.closed = False
        self.optic = tk.StringVar(value=optic if optic in OPTIC_TYPES else assistant.settings.get("optic",
                                                                                                  OPTIC_TYPES[0]))
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.geometry("1380x860")
        start = path or remembered_file()
        if start:
            self.load(start, quiet=True)

    # ---- layout -----------------------------------------------------------------
    def _build(self):
        style, tkutil = self.style, self.tk_util
        top = tk.Frame(self, background=style.BG, padx=12, pady=8)
        top.pack(fill="x")
        tkutil.label(top, PREPARE, "note", wraplength=1340).pack(fill="x")
        row = tk.Frame(top, background=style.BG)
        row.pack(fill="x", pady=(8, 0))
        tkutil.button(row, "Load sample file (.json)\u2026", self.choose_file, "command").pack(side="left")
        self.file_label = tkutil.label(row, "no file loaded", "muted")
        self.file_label.pack(side="left", padx=10)
        optic = tk.Frame(row, background=style.BG)
        optic.pack(side="right")
        tkutil.label(optic, "Focusing optic").pack(side="left", padx=(0, 6))
        for name in OPTIC_TYPES:
            tk.Radiobutton(optic, text=name[0].upper() + name[1:], value=name, variable=self.optic,
                           command=self._optic_changed, background=style.BG, activebackground=style.BG,
                           highlightthickness=0).pack(side="left", padx=4)
        self.config_label = tkutil.label(top, "", "muted")
        self.config_label.pack(anchor="e")

        body = tk.Frame(self, background=style.BG, padx=12)
        body.pack(fill="both", expand=True)
        self.canvas = PlateCanvas(body)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.on_motion = lambda u, v: self.cursor.configure(text="cursor: x = %.2f mm, y = %.2f mm" % (u, v))
        right = tk.Frame(body, background=style.BG, padx=10)
        right.pack(side="left", fill="both", expand=True)
        tkutil.label(right, "Plate seen from the sample side, tab up. x, y: mm on the plate (origin = centre of the "
                     "back plate, red cross), not motor positions. Read from the file: change it on the computer "
                     "where it was prepared, save it again and load it again.", "muted", wraplength=640).pack(
            anchor="w")
        tkutil.label(right, "Samples / substrates", "section").pack(anchor="w", pady=(8, 2))
        self.table = ttk.Treeview(right, columns=("name", "type", "x", "y", "L", "W", "H", "sn", "status"),
                                  show="headings", height=6, selectmode="browse")
        for key, text, width in (("name", "Name", 70), ("type", "Type", 95), ("x", "x (mm)", 64), ("y", "y (mm)", 64),
                                 ("L", "L (mm)", 60), ("W", "W (mm)", 60), ("H", "H (mm)", 64),
                                 ("sn", "SN by eye", 74), ("status", "Status", 200)):
            self.table.heading(key, text=text)
            self.table.column(key, width=width, anchor="w" if key in ("name", "type", "status") else "e",
                              stretch=key == "status")
        self.table.tag_configure("bad", foreground="#c00000")
        self.table.bind("<<TreeviewSelect>>", lambda _e: self._selected())
        self.table.pack(fill="x")
        tkutil.label(right, "Devices (dx, dy: distances from two substrate edges to the device centre)", "section").pack(
            anchor="w", pady=(10, 2))
        self.dev_table = ttk.Treeview(right, columns=("name", "sub", "xref", "dx", "yref", "dy", "x", "y", "status"),
                                      show="headings", height=4, selectmode="none")
        for key, text, width in (("name", "Device", 64), ("sub", "Substrate", 74), ("xref", "X ref", 56),
                                 ("dx", "dx (mm)", 64), ("yref", "Y ref", 56), ("dy", "dy (mm)", 64),
                                 ("x", "x (mm)", 64), ("y", "y (mm)", 64), ("status", "Status", 160)):
            self.dev_table.heading(key, text=text)
            self.dev_table.column(key, width=width, anchor="w" if key in ("name", "sub", "xref", "yref", "status")
                                  else "e", stretch=key == "status")
        self.dev_table.tag_configure("bad", foreground="#c00000")
        self.dev_table.pack(fill="x")

        box = tkutil.card(right, padx=12, pady=8)
        box.pack(fill="x", pady=(12, 0))
        tkutil.label(box, "Set SN by eye (optional, rough \u00b10.05 mm): top surface on the camera reference line",
                     "cardTitle").pack(anchor="w")
        line = tk.Frame(box, background=style.CARD)
        line.pack(fill="x", pady=4)
        tkutil.label(line, "Sample").pack(side="left")
        self.check_sample = ttk.Combobox(line, state="readonly", width=12)
        self.check_sample.bind("<<ComboboxSelected>>", lambda _e: (self._typed_state(self._sn_typed),
                                                                    self._refresh_hint()))
        self.check_sample.pack(side="left", padx=6)
        tkutil.label(line, "SN at SRn 120\u00b0, SRz 0\u00b0 (mm)").pack(side="left", padx=(10, 4))
        self.check_sn = tk.StringVar(value="0.000")
        entry = tk.Entry(line, textvariable=self.check_sn, width=10, font=style.font("mono"))
        entry.pack(side="left")
        self.check_sn.trace_add("write", lambda *_: self._typed_state(True)) if hasattr(self.check_sn, "trace_add") \
            else self.check_sn.trace("w", lambda *_: self._typed_state(True))
        tkutil.tip(entry, "SN read when the sample top surface is on the camera reference line (analyser focal "
                   "plane), at SRn = 120\u00b0, SRz = 0\u00b0. Set by eye: about \u00b10.05 mm.")
        tkutil.button(line, SET_SN, lambda: self.apply_height_check()).pack(side="left", padx=6)
        self.sn_hint = tkutil.label(box, "", "plain", wraplength=620)
        self.sn_hint.pack(anchor="w")
        self.check_label = tkutil.label(box, "", "muted", wraplength=620)
        self.check_label.pack(anchor="w")
        self.done_button = tkutil.button(box, DONE, self.finish, "go")
        tkutil.tip(self.done_button, "All samples and devices loaded: asks whether the heights H are accurate (else "
                   "SN is estimated from Set SN by eye), saves the plate to the work folder and closes this window.")
        self.done_button.pack(anchor="e", pady=(6, 0))
        self.info = tkutil.label(right, "", "muted", wraplength=640)
        self.info.pack(anchor="w", pady=(8, 0))
        self.cursor = tkutil.label(right, "cursor: x = \u2013, y = \u2013", "muted")
        self.cursor.pack(anchor="w")
        self._optic_changed()

    # ---- file -------------------------------------------------------------------
    def choose_file(self):
        folder = os.path.dirname(self.path or remembered_file()) or self.a.data.path or os.path.expanduser("~")
        path = filedialog.askopenfilename(parent=self, title="Sample file prepared on another computer",
                                          initialdir=folder if os.path.isdir(folder) else None,
                                          filetypes=[("QuickAlignment session or plate", "*.json"), ("All files", "*")])
        if path:
            self.load(path)

    def load(self, path, quiet=False):
        try:
            layout = read_sample_file(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if not quiet:
                self.tk_util.warning(self, "Sample file", "Cannot use %s:\n%s\n\n%s" % (os.path.basename(path), exc,
                                                                                        PREPARE))
            return False
        if not layout.samples:
            if not quiet:
                self.tk_util.warning(self, "Sample file", "%s has no sample.\n\n%s" % (os.path.basename(path), PREPARE))
            return False
        self.layout_model, self.path = layout, path
        remember_file(path)
        self.file_label.configure(text="%s   (plate: %s, %d sample(s), %d device(s))" % (
            path, layout.plate.name, len(layout.samples), sum(len(s.devices) for s in layout.samples)))
        self.canvas.set_layout(layout)
        self._fill()
        return True

    def _optic_changed(self):
        self.record = self.store.latest(self.optic.get())
        self.config_label.configure(text="Configuration: %s" % self.record.label)
        self._refresh_hint()

    def config(self):
        layout = self.layout_model
        return self.record.config_for(layout.plate.key, layout.plate_offset_v)

    # ---- tables -------------------------------------------------------------------
    def _fill(self):
        layout = self.layout_model
        self.table.delete(*self.table.get_children())
        self.dev_table.delete(*self.dev_table.get_children())
        for sample in layout.samples:
            warnings = layout.warnings(sample)
            self.table.insert("", "end", iid="s:" + sample.name, tags=("bad",) if warnings else (), values=(
                sample.name, "substrate (%d)" % len(sample.devices) if sample.devices else "sample",
                "%.3f" % sample.u, "%.3f" % sample.v, "%.3f" % sample.length, "%.3f" % sample.width,
                "%.3f" % sample.height, "" if sample.sn_checked is None else "%.3f" % sample.sn_checked,
                "; ".join(warnings) or "ok"))
            for device in sample.devices:
                u, v = device.position(sample)
                warnings = layout.device_warnings(sample, device)
                self.dev_table.insert("", "end", tags=("bad",) if warnings else (), values=(
                    device.name, sample.name, device.x_edge, "%.3f" % device.dx, device.y_edge, "%.3f" % device.dy,
                    "%.3f" % u, "%.3f" % v, "; ".join(warnings) or "ok"))
        names = [s.name for s in layout.samples]
        current = self.check_sample.get()
        self.check_sample.configure(values=names)
        self.check_sample.set(current if current in names else names[0])
        done = ["%s: SN %.3f \u2192 H %.3f mm" % (s.name, s.sn_checked, s.height) for s in layout.samples
                if s.sn_checked is not None]
        self.check_label.configure(text="Checked: " + "; ".join(done) if done else
                                   "Drive the sample top surface onto the camera reference line at SRn 120\u00b0, "
                                   "SRz 0\u00b0, type the SN read there and press %s." % SET_SN)
        self._refresh_hint()
        self.info.configure(text="%d sample(s), %d device(s)." % (len(layout.samples),
                                                                  sum(len(s.devices) for s in layout.samples)))

    def _selected(self):
        selection = self.table.selection()
        if not selection or self.layout_model is None:
            return
        sample = self.layout_model.sample_of(selection[0][2:])
        self.canvas.selected = sample
        self.canvas.draw()
        if sample is not None:
            self.check_sample.set(sample.name)
            self._refresh_hint()
            u0, v0, u1, v1 = sample.bounds()
            self.info.configure(text="%s (%s): x in [%.2f, %.2f], y in [%.2f, %.2f] mm on the plate, height %.3f mm "
                                "above the plate surface" % (sample.name, sample.kind, u0, u1, v0, v1, sample.height))

    # ---- Set SN by eye (QuickAlignment's height check) -------------------------------
    def chosen(self):
        if self.layout_model is None:
            return None
        return next((s for s in self.layout_model.samples if s.name == self.check_sample.get()), None)

    def sn_value(self):
        try:
            return float(self.check_sn.get().replace(",", "."))
        except ValueError:
            return None

    def _typed_state(self, typed):
        sample = self.chosen()
        value = self.sn_value()
        set_sn = None if sample is None else sample.sn_checked
        self._sn_typed = bool(typed and sample is not None and value is not None
                              and (set_sn is None or abs(value - set_sn) > 5e-4))

    def _refresh_hint(self):
        sample = self.chosen()
        if sample is None or self.layout_model is None:
            self.sn_hint.configure(text="")
            return
        sn = round(sn_from_height(self.config(), sample.height, self.layout_model.plate), 3) + 0.0
        if sample.sn_checked is not None:
            color, text = "#207020", ("%s: the SN set by eye, %.3f mm, is used (H = %.3f mm follows from it)."
                                      % (sample.name, sample.sn_checked, sample.height))
        else:
            color, text = "#c00000", ("If H = %.3f mm of %s is exact, its SN is %.3f mm (from H and SN_f; used for "
                                      "the start positions). If H is not exact, correct it with %s."
                                      % (sample.height, sample.name, sn, SET_SN))
        self.sn_hint.configure(text=text, foreground=color)

    def apply_height_check(self, sn=None, name=None):
        """H of the chosen sample from the SN at which its top surface is on the reference line; returns dH."""
        if name is not None:
            self.check_sample.set(name)
        sample = self.chosen()
        if sample is None:
            self.tk_util.info(self, SET_SN, "Load the sample file first.")
            return None
        sn = self.sn_value() if sn is None else sn
        if sn is None:
            self.tk_util.warning(self, SET_SN, "'%s' is not a number." % self.check_sn.get())
            return None
        config = self.config()
        h = height_from_sn(config, sn, self.layout_model.plate)
        if h < 0:
            self.tk_util.warning(self, SET_SN, "SN = %.3f puts the reference line %.3f mm below the plate top "
                                 "(SN_f = %.3f): check the SN value and the configuration. H is not changed."
                                 % (sn, -h, config.sn_f))
            return None
        dh = check_height(config, self.layout_model, sample, sn)
        self._sn_typed = False
        self._fill()
        self.canvas.draw()
        self.info.configure(text="%s: H = %.3f mm from SN = %.3f (dH = %+.3f mm; SN_f = %.3f)."
                            % (sample.name, sample.height, sn, dh, config.sn_f))
        return dh

    def confirm_sn_by_eye(self):
        """QuickAlignment's question before going on: an SN typed but not set, and the SNs already set."""
        sample = self.chosen()
        if self._sn_typed and sample is not None:
            sn = self.sn_value()
            answer = self.tk_util.ask_choice(
                self, SET_SN, "The SN field holds %.3f mm for %s, not set yet.\n\nIs SN = %.3f mm the SN at which the "
                "top surface of %s is on the camera reference line (SRn 120\u00b0, SRz 0\u00b0)?\n\nSet it: H "
                "follows. Go on without it: H stays." % (sn, sample.name, sn, sample.name),
                ["Set it and go on", "Go on without it"])
            if answer is None:
                return False
            if answer == "Set it and go on" and self.apply_height_check() is None:
                return False
            self._sn_typed = False
            return True
        done = [s for s in self.layout_model.samples if s.sn_checked is not None]
        if not done:
            return True
        lines = "\n".join("  %s: SN = %.3f mm (H = %.3f mm)" % (s.name, s.sn_checked, s.height) for s in done)
        return self.tk_util.ask_yes_no(
            self, SET_SN, "Is this the SN at which the top surface of each sample is on the camera reference line "
            "(SRn 120\u00b0, SRz 0\u00b0)?\n\n%s\n\nYes: go on. No: stay here to correct it." % lines, default_no=False)

    def heights_question(self):
        """True: SN from H. False: SN from Set SN by eye. None: stay."""
        layout = self.layout_model
        by_eye = [s for s in layout.samples if s.sn_checked is not None]
        lines = "\n".join("  %s: H = %.3f mm" % (s.name, s.height) + (", SN set by eye %.3f mm" % s.sn_checked
                                                                       if s.sn_checked is not None else "")
                          for s in layout.samples)
        others = [s.name for s in layout.samples if s.sn_checked is None]
        answer = self.tk_util.ask_choice(
            self, "Sample heights",
            "Are these sample heights accurate (e.g. wafers of known thickness)?\n\n%s\n\n"
            "Yes: the start positions take SN from H.\n"
            "No: SN is estimated from the values of Set SN by eye%s." % (
                lines, " (not set for %s: asked at First position\u2026)" % ", ".join(others) if others and by_eye
                else " (none set yet: asked at First position\u2026)" if not by_eye else ""),
            ["Yes", "No"], default=1)
        return None if answer is None else answer == "Yes"

    def finish(self):
        if self.layout_model is None or not self.layout_model.samples:
            self.tk_util.info(self, "Samples", "Load the sample file first.\n\n" + PREPARE)
            return False
        if not self.confirm_sn_by_eye():
            return False
        exact = self.heights_question()
        if exact is None:
            return False
        layout, optic = self.layout_model, self.optic.get()
        path = os.path.join(self.a.work_path, "plate_session.json")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            Session(layout).save(path)
        except OSError:
            path = None
        self.a.stage.adopt(layout, self.record, optic)
        self.a.exp.session_loaded = True
        self.a.heights_exact = bool(exact)
        self.a.journal.add("setup", plate=layout.plate.name, optic=optic, samples=[s.name for s in layout.samples],
                           heights_exact=bool(exact), sn_by_eye={s.name: s.sn_checked for s in layout.samples
                                                                 if s.sn_checked is not None}, session=path,
                           sample_file=self.path)
        self.close()
        if self.on_done is not None:
            self.on_done()
        return True

    def close(self):
        self.closed = True
        try:
            self.destroy()
        except tk.TclError:
            pass
