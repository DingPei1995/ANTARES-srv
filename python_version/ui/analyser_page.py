# -*- coding: utf-8 -*-
"""
The Analyser page of the Data acquisition program (srv12 version: Tk): the MBS analyser program
GenAcqTE.vi as it is now, in one window, aligned with its front panel, so that a reading test only
has to compare this page with LabVIEW.

    left   the sections of acquisition/analyser_readout.py (front-panel captions; the Tango attribute is
           in the tooltip): value read now | new value + Set (only where "settable"), and the commands
           Start / Stop / StartLD / DetectorOff
    right  the image E vs K: Image32 with energy vertical (EScale) and angle horizontal (LScale),
           read about every second (analyser_page.image_period_s) while this window is open and "Live" is
           on; colour window as the Data viewer (Min% / Max% / Gamma / Clip)
    "Save readings" writes what the page shows now (and the image) to logs/analyser_readings/.

Numbers are shown in full (%.10g), not with the Tango display format, so that they can be compared
digit by digit with the LabVIEW front panel. The page only reads, except Set and the commands (each asks
for confirmation; all refused in read-only mode).
"""
import json
import os
import threading
import time
import tkinter as tk
from tkinter import ttk

from acquisition import analyser_readout
from widgets import style, tkutil
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton, SetButton, SetEntry
from widgets.indicators import StateChip, StatusText, ValueField

from .imageview import COLOUR_TABLES, DEFAULT_TABLE, ImageView, LevelBar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READINGS_DIR = os.path.join(ROOT, "logs", "analyser_readings")


def full_text(value):
    """A value as LabVIEW would show it in full: numbers with up to 10 significant digits."""
    if value is None:
        return "-----"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "%.10g" % value
    if isinstance(value, (list, tuple)) or hasattr(value, "tolist"):
        items = value.tolist() if hasattr(value, "tolist") else value
        return ", ".join(str(v).strip() for v in items)
    return str(value)


class FullField(ValueField):
    """A ValueField that shows the whole value (see full_text), lists joined by commas."""

    def on_value(self, payload):
        ValueField.on_value(self, payload)
        if payload.get("ok") and self.kind != "bool":
            text = full_text(payload.get("value"))
            self.configure(text=self._fit(text) if self.kind != "list" else text)
            tkutil.tip(self, "%s/%s = %s" % (self.device, self.attribute, text))


class ChoiceEntry(tk.Frame):
    """New value from a drop-down list (AcqMode, Lens Mode, PASS ENERGY) + Set."""

    def __init__(self, parent, field, scope, choices, device, fallback=None):
        tk.Frame.__init__(self, parent, background=style.bg_of(parent))
        self.field, self.scope = field, scope
        self.combo = ttk.Combobox(self, state="readonly", width=13)
        self.button = tkutil.button(self, "Set", self.send, width=3)
        self.combo.pack(side="left")
        self.button.pack(side="left", padx=(3, 0))
        text = "%s/%s  ->  choose, then Set (asks for confirmation)" % (field.device, field.attribute)
        scope.register_control(self.combo, text, field.device)
        scope.register_control(self.button, text, field.device)
        self.touched = False                            # the drop-down shows the analyser's value until chosen
        self.combo.bind("<<ComboboxSelected>>", lambda _e: setattr(self, "touched", True))
        if isinstance(choices, str):                    # the name of the list attribute (LMList / PEList)
            self._set_items(list(fallback or []))
            scope.watch_attribute(device, choices, self._fill)
        else:
            self._set_items(list(choices or []))
        scope.watch_attribute(device, field.attribute, self._follow)

    def items(self):
        return [str(v) for v in (self.combo.cget("values") or ())]

    def _follow(self, payload=None):
        payload = payload if payload is not None else (self.field.payload or {})
        value = payload.get("value") if payload.get("ok") else None
        if self.touched or value is None:
            return
        text = str(value).strip()
        if text in self.items() and self.combo.get() != text:
            self.combo.set(text)

    def _fill(self, payload):
        value = payload.get("value") if payload.get("ok") else None
        if hasattr(value, "tolist"):
            value = value.tolist()
        if isinstance(value, (list, tuple)):
            self._set_items([str(v).strip() for v in value if str(v).strip()])

    def _set_items(self, items):
        if items == self.items():
            return
        current = self.combo.get()
        self.combo.configure(values=items)
        if current in items:
            self.combo.set(current)
        self._follow()

    def send(self):
        value = self.combo.get().strip()
        if not value:
            return
        payload = self.field.payload or {}
        if self.scope.write(self, self.field.device, self.field.attribute, value,
                            current=payload.get("value") if payload.get("ok") else None):
            self.touched = False


def _binned_axes(read, angles, energies, image):
    """Axes of a binned copy of the image (simulation snapshot): same range, fewer, wider steps."""
    def scaled(axis, n_full, n_now):
        try:
            factor = float(n_full) / float(n_now)
        except (TypeError, ValueError, ZeroDivisionError):
            return axis
        return [axis[0] + (factor - 1) * axis[1] / 2.0, axis[1] * factor] if axis and factor > 1 else axis
    return (scaled(angles, read("NoSlices"), len(image)), scaled(energies, read("NoSteps"), len(image[0])))


class ImageReader(object):
    """Reads Image32 and its scales in a thread (never in the window's thread). One read at a time.
    The result goes to `ready(out)` through ctx.post (window thread)."""

    def __init__(self, ctx, device, spec, simulated, ready):
        self.ctx, self.gateway, self.device, self.spec, self.simulated = ctx, ctx.gateway, device, spec, simulated
        self.ready = ready
        self.busy = False

    def read(self):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._run, name="analyser-image", daemon=True).start()

    def _value(self, attribute):
        try:
            return self.gateway.read_attribute(self.device, attribute).get("value")
        except Exception:
            return None

    def _run(self):
        started = time.time()
        out = {}
        try:
            image = None
            if self.simulated:
                image = self._value(self.spec["image_attribute"])
                if not (isinstance(image, list) and image and isinstance(image[0], list)):
                    image = None
            if self.simulated and image is None:
                from acquisition.analyser import SimulatedAnalyser
                fake = SimulatedAnalyser(0.0)
                fake.configure({"mode": "Fixed", "fix_energy": 95.0})
                result = fake.acquire()
                out.update(image=result["image"], angles=result["angles"][:2], energies=result["energies"][:2],
                           angle_label="Angle (deg) [simulated]", energy_label="Kinetic energy (eV) [simulated]")
            else:
                out["image"] = image if image is not None else \
                    self.gateway.read_attribute(self.device, self.spec["image_attribute"]).get("value")
                angles, energies, a_name, e_name = analyser_readout.image_axes(self._value)
                if image is not None:
                    angles, energies = _binned_axes(self._value, angles, energies, image)
                out.update(angles=angles, energies=energies, angle_label=a_name, energy_label=e_name)
            out["act_scans"], out["n_scans"] = self._value("ActScans"), self._value("NoScans")
        except Exception as exc:
            out["error"] = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        out["elapsed"] = time.time() - started
        self.busy = False
        self.ctx.post(self.ready, out)


class GuardedScope(Scope):
    """While a scan of this program runs, the page sends nothing to the analyser except a stop."""

    def __init__(self, gateway, poller, navigator, owner, busy):
        Scope.__init__(self, gateway, poller, navigator, owner)
        self.busy = busy

    def _scan_running(self, parent, what):
        if self.busy():
            tkutil.info(parent, "A scan is running", "A scan of this program is running: %s was NOT "
                        "sent. Stop the scan first (STOP SCAN), or use the Stop button." % what)
            return True
        return False

    def write(self, parent, device, attribute, value, confirm=None, current=None, unit=""):
        if self._scan_running(parent, "%s = %s" % (attribute, value)):
            return False
        return Scope.write(self, parent, device, attribute, value, confirm, current, unit)

    def run_command(self, parent, device, name, argument=None, confirm=None, ask=True, show_errors=True):
        if not str(name).lower().startswith("stop") and self._scan_running(parent, "command %s" % name):
            return False
        return Scope.run_command(self, parent, device, name, argument, confirm, ask, show_errors)


class AnalyserPage(tk.Frame):
    def __init__(self, parent, ctx, window):
        tk.Frame.__init__(self, parent, background=style.BG, padx=14, pady=10)
        self.ctx, self.manager = ctx, ctx.scans
        self.config = self.manager.config
        self.spec = analyser_readout.page_config(self.config)
        self.device = self.config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs")
        self.direct = self.config.get("_mode", {}).get("mode") == "direct"
        self.scope = scope = GuardedScope(ctx.gateway, ctx.poller, window, self, self.manager.is_busy)
        self.fields = {}
        self.last_image = None
        self.released = False

        head = tk.Frame(self, background=style.BG)
        head.pack(fill="x")
        tkutil.label(head, "GenAcqTE.vi", "cardTitle", self.device).pack(side="left")
        StateChip(head, self.device, scope, width=12).pack(side="left", padx=6)
        if self.direct:
            d = self.config.get("direct", {})
            where = "TCP server %s:%s (direct mode, no Tango)" % (d.get("host", "127.0.0.1"),
                                                                   (d.get("ports") or {}).get("command", 1234))
        else:
            where = "Tango device %s (as COOX)" % self.device
        tkutil.label(head, where, "muted").pack(side="left")
        if not self.direct:
            AtkButton(head, self.device, scope).pack(side="right")
        save = tkutil.button(head, "Save readings", self.save_readings)
        tkutil.tip(save, "Write every value shown here, and the image, to logs/analyser_readings/ (reads only)")
        save.pack(side="right", padx=6)
        tkutil.label(self, "The same items as the front panel of GenAcqTE.vi (captions of LabVIEW; the Tango name is "
                     "in the tooltip). Numbers are shown in full to compare them with LabVIEW. Set and the commands "
                     "ask for confirmation and are refused in read-only mode. Grey 'settable = false' items are "
                     "changed in GenAcqTE.vi (config/acquisition.json, analyser_page).", "note",
                     wraplength=1380).pack(fill="x", pady=6)
        columns = tk.Frame(self, background=style.BG)
        columns.pack(fill="both", expand=True)
        left = tk.Frame(columns, background=style.BG)
        left.pack(side="left", fill="both", expand=True, anchor="n", padx=(0, 12))
        self._acquisition_card(left).pack(fill="x", pady=(0, 8))
        for section in self.spec["sections"]:
            if section["key"] == "acquisition":
                continue
            self._section_card(left, section).pack(fill="x", pady=(0, 8))
        right = tk.Frame(columns, background=style.BG)
        right.pack(side="left", fill="both", expand=True, anchor="n")
        self._image_card(right).pack(fill="x")

        self.reader = ImageReader(ctx, self.device, self.spec, ctx.gateway.backend.name == "simulation",
                                  self._show_image)
        self.period_ms = int(1000 * max(0.2, float(self.spec.get("image_period_s", 1.0))))
        self._timer = self.after(200, self._tick)

    # ---- the left column --------------------------------------------------
    def _card(self, parent, title):
        frame = tkutil.card(parent, padx=12, pady=8)
        tkutil.label(frame, title, "section").pack(anchor="w")
        return frame

    def _field(self, grid, line, col, caption, attribute, kind, settable):
        tkutil.label(grid, caption, "rowName", "%s / %s" % (self.device, attribute), anchor="e").grid(
            row=line, column=col, sticky="e", padx=(6, 4), pady=1)
        shown = "string" if kind in ("choice", "list") else kind
        field = FullField(grid, self.device, attribute, self.scope, "list" if kind == "list" else shown,
                          width=14 if kind != "list" else 32)
        self.fields[attribute] = field
        if kind == "list":
            field.grid(row=line, column=col + 1, columnspan=2, sticky="w")
            return
        field.grid(row=line, column=col + 1, sticky="w")
        if not settable:
            return
        if kind == "choice":
            fallback = (self.config.get("analyser", {}).get("choices_fallback") or {}).get(
                {"LensMode": "lens_mode", "PASSENERGY": "pass_energy"}.get(attribute, ""))
            control = ChoiceEntry(grid, field, self.scope, self.spec["choices"].get(attribute), self.device, fallback)
        elif kind == "bool":
            control = SetButton(grid, field, self.scope)
        else:
            field.integer = kind == "int"
            control = SetEntry(grid, field, self.scope)
        control.grid(row=line, column=col + 2, sticky="w", padx=2)

    def _section_card(self, parent, section):
        frame = self._card(parent, section["title"])
        grid = tk.Frame(frame, background=style.CARD)
        grid.pack(fill="x")
        items = section["fields"]
        per_column = len(items) if len(items) <= 4 or section["key"] == "lists" else -(-len(items) // 2)
        for index, item in enumerate(items):
            col = 0 if index < per_column else 4
            self._field(grid, index % per_column, col, item[0], item[1], item[2],
                        bool(item[3]) if len(item) > 3 else False)
        grid.columnconfigure(3, minsize=14)
        return frame

    def _acquisition_card(self, parent):
        section = next((s for s in self.spec["sections"] if s["key"] == "acquisition"),
                       {"title": "Acquisition", "fields": []})
        frame = self._card(parent, section["title"])
        line = tk.Frame(frame, background=style.CARD)
        line.pack(fill="x")
        for name, caption in self.spec["commands"]:
            confirm = None if name.lower().startswith("stop") else (
                "%s in GenAcqTE.vi with the settings it has now. Nothing is saved by this program." % caption)
            CommandButton(line, self.device, {"name": name, "label": caption, "argument": False,
                                              "confirm": confirm}, self.scope).pack(side="left", padx=(0, 6))
        self.progress = ttk.Progressbar(line, mode="determinate", maximum=1, length=160)
        self.progress.pack(side="left", fill="x", expand=True, padx=6)
        self.progress_text = tkutil.label(line, "scan 0 of 0", "muted")
        self.progress_text.pack(side="left")
        StatusText(frame, self.device, self.scope).pack(fill="x")
        grid = tk.Frame(frame, background=style.CARD)
        grid.pack(fill="x")
        for index, item in enumerate(section["fields"]):
            self._field(grid, index // 3, 3 * (index % 3), item[0], item[1], item[2], False)
        self.scope.watch_attribute(self.device, "ActScans", lambda p: self._progress(p, "value"))
        self.scope.watch_attribute(self.device, "NoScans", lambda p: self._progress(p, "maximum"))
        return frame

    def _progress(self, payload, which):
        try:
            number = int(payload.get("value")) if payload.get("ok") else 0
        except (TypeError, ValueError):
            number = 0
        if which == "maximum":
            self.progress.configure(maximum=max(1, number))
        else:
            self.progress.configure(value=min(number, float(self.progress.cget("maximum"))))
        self.progress_text.configure(text="scan %d of %d" % (int(float(self.progress.cget("value"))),
                                                             int(float(self.progress.cget("maximum")))))

    # ---- the image ---------------------------------------------------------
    def _image_card(self, parent):
        frame = self._card(parent, "Image  E vs K  (%s)" % self.spec["image_attribute"])
        controls = tk.Frame(frame, background=style.CARD)
        controls.pack(fill="x")
        self.live = tk.BooleanVar(value=True)
        live = tk.Checkbutton(controls, text="Live (every %g s)" % float(self.spec.get("image_period_s", 1.0)),
                              variable=self.live, background=style.CARD, activebackground=style.CARD,
                              highlightthickness=0)
        tkutil.tip(live, "Read the image again and again while this window is open (reading only)")
        live.pack(side="left")
        tkutil.button(controls, "Read now", self.reader_read).pack(side="left", padx=6)
        tkutil.label(controls, "Colours").pack(side="left")
        tables = ttk.Combobox(controls, values=list(COLOUR_TABLES), state="readonly", width=16)
        tables.set(DEFAULT_TABLE)
        tables.pack(side="left", padx=4)
        self.image = ImageView(frame, "No image read yet", width=600, height=600)
        tables.bind("<<ComboboxSelected>>", lambda _e: self.image.set_table(tables.get()))
        self.image.pack(fill="both", expand=True, pady=4)
        LevelBar(frame, self.image).pack(fill="x")
        self.image_info = tkutil.label(frame, "", "muted", wraplength=600)
        self.image_info.pack(fill="x")
        return frame

    def reader_read(self):
        self.reader.read()

    def _tick(self):
        if self.released:
            return
        try:
            if self.live.get() and self.winfo_viewable():
                self.reader.read()
        except tk.TclError:
            return
        self._timer = self.after(self.period_ms, self._tick)

    def _show_image(self, out):
        if self.released:
            return
        if out.get("error"):
            self.image.clear("Image not read: %s" % out["error"])
            self.image_info.configure(text=out["error"])
            return
        from acquisition import livedata
        arr = livedata.as_image(out.get("image"))
        if arr is None:
            self.image.clear("No image from %s / %s" % (self.device, self.spec["image_attribute"]))
            self.image_info.configure(text="")
            return
        self.last_image = (arr, out)
        angles = out.get("angles") + [arr.shape[0]] if out.get("angles") else None
        energies = out.get("energies") + [arr.shape[1]] if out.get("energies") else None
        title = "%d slices x %d energy steps   scan %s / %s" % (arr.shape[0], arr.shape[1],
                                                              out.get("act_scans"), out.get("n_scans"))
        self.image.set_data(arr.T, angles, energies, out.get("angle_label", ""), out.get("energy_label", ""), title)
        self.image_info.configure(text="total %.6g counts, max %.6g;  angle %s;  energy %s;  read in %.2f s  (%s)" % (
            float(arr.sum()), float(arr.max()),
            "%.4g .. %.4g" % (angles[0], angles[0] + angles[1] * (angles[2] - 1)) if angles else "index",
            "%.4g .. %.4g eV" % (energies[0], energies[0] + energies[1] * (energies[2] - 1)) if energies
            else "index", out.get("elapsed", 0.0), time.strftime("%H:%M:%S")))

    # ---- readings file -------------------------------------------------------
    def readings(self):
        out = {"device": self.device, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
               "mode": self.config.get("_mode", {}).get("mode"), "sections": {}}
        for key, caption, attribute, kind, settable in analyser_readout.fields(self.config):
            payload = (self.fields.get(attribute).payload if self.fields.get(attribute) is not None else None) or {}
            value = payload.get("value") if payload.get("ok") else None
            if hasattr(value, "tolist"):
                value = value.tolist()
            row = {"label": caption, "attribute": attribute, "value": value}
            if payload and not payload.get("ok"):
                row["error"] = payload.get("error")
            out["sections"].setdefault(key, []).append(row)
        return out

    def save_readings(self):
        data = self.readings()
        stamp = time.strftime("%Y%m%d_%H%M%S")
        try:
            os.makedirs(READINGS_DIR, exist_ok=True)
            base = os.path.join(READINGS_DIR, "analyser_%s" % stamp)
            with open(base + ".json", "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1, default=str)
            lines = ["GenAcqTE.vi readings %s  (%s, mode %s)" % (data["time"], self.device, data["mode"]), ""]
            for section in self.spec["sections"]:
                lines.append("[%s]" % section["title"])
                for row in data["sections"].get(section["key"], []):
                    lines.append("  %-24s %-14s %s" % (row["label"], row["attribute"],
                                                       row.get("error") and "ERROR " + row["error"]
                                                       or full_text(row["value"])))
                lines.append("")
            if self.last_image is not None:
                from acquisition import livedata
                arr, out = self.last_image
                livedata.np.save(base + "_image.npy", arr)
                lines.append("[Image] %s  shape %s (slices x energy steps), total %.6g, saved as %s" % (
                    self.spec["image_attribute"], list(arr.shape), float(arr.sum()),
                    os.path.basename(base) + "_image.npy"))
            with open(base + ".txt", "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError as exc:
            tkutil.warning(self, "Save readings", "Not written: %s" % exc)
            return None
        self.scope.status("Readings saved: %s.txt / .json" % base)
        return base

    def release(self):
        self.released = True
        try:
            self.after_cancel(self._timer)
        except Exception:
            pass
        self.scope.release()
