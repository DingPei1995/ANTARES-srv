# -*- coding: utf-8 -*-
"""
Vacuum (srv12 version: Tk).

VacuumPage    the synoptic, laid out after the COOX "Vacuum Synoptic": three rows of
              chambers (FE..C05, C06..CX0, CX1), the sector valves between
              them, and in each chamber its ion pumps and gauges with coloured
              pressures. "Details" opens the chamber in its own window.
ChamberPage   one chamber: every valve, pump and gauge, by type, with
              commands and ATK.
ValveDialog   the window opened by a click on a valve: state, Open, Close.

Pressure colours: config/vacuum.json (green / yellow / red), see config/vacuum.py.
"""
import tkinter as tk

from config import vacuum as vacuum_config
from widgets import style, tkutil
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton
from widgets.indicators import PressureField, StateChip, ValueField

from .synoptic import ValveMark, picture_label, sector_valves, short_valve_name, valve_place

ROW_BREAK_AFTER = ("C05", "CX0")                # rows: FE..C05, C06..CX0, then CX1 alone (keeps the window narrow)
PRESSURE_TYPES = ("Ion pump", "BA gauge", "Penning gauge", "Pirani gauge")
# CX1 in the COOX synoptic: which gauge stands for which volume
CX1_AREAS = [("Main chamber", ["i12-m-cx1/vi/jba.2", "i12-m-cx1/vi/jpen.2", "i12-m-cx1/vi/pi.2"]),
             ("Prep. chamber", ["i12-m-cx1/vi/jaull.5", "i12-m-cx1/vi/jba.1", "i12-m-cx1/vi/pi.1"]),
             ("Transfer ch.", ["i12-m-cx1/vi/jaull.4"]),
             ("Load lock", ["i12-m-cx1/vi/jaull.1"])]
SYN_BG = "#ffffff"


def vacuum_equipment(data, section_id=None):
    """Vacuum equipment, one entry per device (COOX has several panels for some gauges)."""
    seen, out = set(), []
    for e in data["equipment"].values():
        if not e["vacuum"] or (section_id and e["section"] != section_id):
            continue
        key = e["device"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def main_device(equipment):
    return next((d for d in equipment["devices"] if d["device"].lower() == equipment["device"].lower()),
                equipment["devices"][0])


def short_name(equipment):
    return equipment["device"].rsplit("/", 1)[-1].upper()


def _natural(device):
    return [int(p) if p.isdigit() else p for p in device.replace(".", " ").split()]


def legend(parent):
    box = tkutil.card(parent, padx=12, pady=6)
    row = tk.Frame(box, background=style.CARD)
    row.pack(fill="x")
    tkutil.label(row, "Pressure", "section").pack(side="left", padx=(0, 8))
    for level, text in (("good", "good"), ("warning", "warning"), ("bad", "bad"), ("unknown", "no value")):
        bg, fg = style.LEVEL_STYLE[level]
        tk.Label(row, text=text, background=bg, foreground=fg, font=style.font("bold"), padx=8).pack(side="left",
                                                                                                    padx=3)
    tkutil.label(row, "Valve", "section").pack(side="left", padx=(16, 8))
    for state, text in (("OPEN", "open"), ("CLOSE", "closed"), ("MOVING", "moving"), ("FAULT", "fault")):
        chip = tk.Label(row, text=text, font=style.font("smallBold"), padx=8)
        style.pill(chip, style.STATE_STYLE[state])
        chip.pack(side="left", padx=3)
    tkutil.label(row, "click a valve to open or close it", "muted").pack(side="left", padx=8)
    limits = vacuum_config.load()
    tkutil.label(box, "Pressure limits per gauge: config/vacuum.json%s. The Tango alarm quality also counts." % (
        "" if limits.get("verified") else " (starting values, NOT yet adjusted to the beamline)"),
        "muted").pack(anchor="w", pady=(4, 0))
    return box


def pressure_row(parent, equipment, scope, name=None):
    """'PI.2  1.2e-09'."""
    main = main_device(equipment)
    row = tk.Frame(parent, background=style.bg_of(parent))
    tkutil.label(row, name or short_name(equipment), "rowName", "%s\n%s  (%s)" % (
        equipment["title"], equipment["device"], equipment["type"]), width=7).pack(side="left")
    numbers = [a for a in main["attrs"] if a["kind"] == "number"]
    attribute = next((a["name"] for a in numbers if a["name"].lower() == "pressure"),
                     numbers[0]["name"] if numbers else None)
    if attribute:
        PressureField(row, equipment["device"], attribute, scope, equipment["type"], width=10).pack(
            side="left", fill="x", expand=True)
    else:
        StateChip(row, equipment["device"], scope, main.get("state_labels")).pack(side="left", fill="x", expand=True)
    return row


class ChamberBox(tk.Frame):
    """One chamber of the synoptic."""

    def __init__(self, parent, section, rows, data, scope, navigator, extra=None):
        tk.Frame.__init__(self, parent, background=SYN_BG, highlightbackground="#b6c2d2", highlightthickness=1,
                          padx=8, pady=6)
        code = section["id"]
        self.code = code
        head = tk.Frame(self, background=SYN_BG)
        head.pack(fill="x")
        tkutil.label(head, code, "synTitle").pack(side="left")
        tkutil.label(head, section["title"] or "", "device").pack(side="left", padx=6)
        if data["section_pictures"].get(code) and code != "CX1":
            picture_label(self, data["section_pictures"][code], 56, 48, same_height=True).pack()
        if extra is not None:
            extra(self).pack(fill="x")
        by_device = {e["device"].lower(): e for e in rows}
        if code == "CX1":
            grid = tk.Frame(self, background=SYN_BG)
            grid.pack(fill="x")
            for column, (title, devices) in enumerate(CX1_AREAS):
                tkutil.label(grid, title, "badge").grid(row=0, column=column, sticky="w", padx=(0, 14))
                line = 1
                for device in devices:
                    if device in by_device:
                        pressure_row(grid, by_device[device], scope).grid(row=line, column=column, sticky="ew",
                                                                          padx=(0, 14), pady=1)
                        line += 1
        else:
            for kind in ("Ion pump", "BA gauge", "Penning gauge"):
                for e in sorted((r for r in rows if r["type"] == kind), key=lambda r: r["name"]):
                    pressure_row(self, e, scope).pack(fill="x", pady=1)
        inner = [e for e in rows if e["type"] == "Valve" and not e.get("connects")]
        if inner:
            holder = tk.Frame(self, background=SYN_BG)
            holder.pack(fill="x", pady=(2, 0))
            per_row = 6 if code == "CX1" else 3
            for index, e in enumerate(sorted(inner, key=lambda r: _natural(r["device"]))):
                ValveMark(holder, e, scope, short_name(e), 7).grid(row=index // per_row, column=index % per_row,
                                                                    padx=1, pady=1)
        self.details = tkutil.button(self, "%s details" % code, lambda: navigator.open_chamber(code))
        tkutil.tip(self.details, "Every valve, pump and gauge of %s in its own window" % code)
        self.details.pack(side="bottom", anchor="w", pady=(4, 0))


def valve_gap(parent, data, upstream, downstream, scope):
    """The pipe between two chambers with its sector valve(s)."""
    box = tk.Frame(parent, background=style.CARD)
    for equipment in sector_valves(data, upstream, downstream):
        tkutil.label(box, short_valve_name(equipment), "badge", background=style.CARD).pack()
        ValveMark(box, equipment, scope, short_name(equipment), 7).pack()
    tk.Frame(box, background="#94a3b8", height=4, width=34).pack(fill="x", pady=2)
    return box


class VacuumPage(tk.Frame):
    def __init__(self, parent, ctx, navigator):
        tk.Frame.__init__(self, parent, background=style.BG, padx=16, pady=12)
        self.ctx = ctx
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        data = ctx.data
        legend(self).pack(fill="x", pady=(0, 10))
        sections = [s for s in data["sections"] if s["id"] != "C00"]
        rows = {s["id"]: vacuum_equipment(data, s["id"]) for s in sections}
        lines = []
        for _ in range(len(ROW_BREAK_AFTER) + 1):
            card = tkutil.card(self, padx=10, pady=10)
            card.pack(fill="x", pady=(0, 10), anchor="w")
            lines.append(card)
        current = 0
        self.boxes = []
        for index, section in enumerate(sections):
            code = section["id"]
            line = lines[current]
            if code == "FE":
                box = self._front_end(line, section, rows[code], navigator)
            else:
                box = ChamberBox(line, section, rows[code], data, self.scope, navigator, self._extra(code))
            self.boxes.append(box)
            box.pack(side="left", anchor="n", fill="y")
            if index + 1 < len(sections):
                nxt = sections[index + 1]["id"]
                if code in ROW_BREAK_AFTER:              # the beamline continues on the next row
                    tkutil.label(line, "  ↵ continues below", "muted", background=style.CARD).pack(side="left")
                    current += 1
                    line = lines[current]
                    tkutil.label(line, "from %s  " % code, "muted", background=style.CARD).pack(side="left")
                valve_gap(line, data, code, nxt, self.scope).pack(side="left")
        self._equal_heights()

    def _equal_heights(self):
        """Every chamber box (FE ... CX1) has the height of the tallest; its details button at its bottom."""
        self.update_idletasks()
        height = max(b.winfo_reqheight() for b in self.boxes)
        for box in self.boxes:
            box.configure(height=height, width=box.winfo_reqwidth())
            box.pack_propagate(False)

    def _extra(self, code):
        """What COOX shows beside the chamber on the synoptic: a function(parent) -> frame."""
        scope = self.scope
        if code == "C02":
            def build(parent):
                box = tk.Frame(parent, background=SYN_BG)
                tkutil.label(box, "M1 cryocooler", "rowName", "i12-m-c02/op/cryocooler").grid(row=0, column=0,
                                                                                             sticky="w")
                StateChip(box, "i12-m-c02/op/cryocooler", scope).grid(row=0, column=1, sticky="ew", padx=4)
                tkutil.label(box, "LN2 level", "rowName", "i12-m-c02/op/lt19 level  (COOX: 25 < level < 40 %)").grid(
                    row=1, column=0, sticky="w")
                ValueField(box, "i12-m-c02/op/lt19", "level", scope, width=10).grid(row=1, column=1, sticky="ew",
                                                                                    padx=4, pady=2)
                return box
            return build
        if code == "CX1":
            def build(parent):
                row = tk.Frame(parent, background=SYN_BG)
                tkutil.label(row, "Sample temp. (°C)", "rowName", "i12-m-cx1/ex/tc.2 temperature").pack(
                    side="left")
                ValueField(row, "i12-m-cx1/ex/tc.2", "temperature", scope, width=10).pack(side="left", padx=4)
                return row
            return build
        return None

    def _front_end(self, parent, section, rows, navigator):
        frame = tk.Frame(parent, background=SYN_BG, highlightbackground="#b6c2d2", highlightthickness=1,
                         padx=8, pady=6)
        tkutil.label(frame, "Front end", "synTitle").pack(anchor="w")
        device = "tdl-i12-m/vi/tdl.1"
        grid = tk.Frame(frame, background=SYN_BG)
        grid.pack(fill="x")
        tkutil.label(grid, "TDL", "rowName", device).grid(row=0, column=0, sticky="w")
        StateChip(grid, device, self.scope).grid(row=0, column=1, sticky="ew", padx=4, pady=1)
        buttons = tk.Frame(frame, background=SYN_BG)
        buttons.pack(fill="x", pady=2)
        for name in ("Open", "Close"):
            CommandButton(buttons, device, {"name": name, "label": name, "argument": False,
                                            "confirm": "%s the front end ?" % name}, self.scope).pack(side="left",
                                                                                                    padx=(0, 4))
        row = 1
        grid2 = tk.Frame(frame, background=SYN_BG)
        grid2.pack(fill="x")
        if self.ctx.data["devices"].get("tdl-i12-m/vi/pi.4"):
            tkutil.label(grid2, "PI.4", "rowName", "tdl-i12-m/vi/pi.4").grid(row=0, column=0, sticky="w")
            PressureField(grid2, "tdl-i12-m/vi/pi.4", "pressure", self.scope, "Ion pump", width=10).grid(
                row=0, column=1, sticky="ew", padx=4, pady=1)
        for text, name in (("HU256", "ans-c12/ei/m-hu256.2"), ("HU60", "ans-c12/ei/m-hu60.1"),
                           ("Diaphragm", "tdl-i12-m/vi/diaph.1")):
            tkutil.label(grid2, text, "rowName", name).grid(row=row, column=0, sticky="w")
            StateChip(grid2, name, self.scope).grid(row=row, column=1, sticky="ew", padx=4, pady=1)
            AtkButton(grid2, name, self.scope).grid(row=row, column=2)
            row += 1
        frame.details = tkutil.button(frame, "FE details", lambda: navigator.open_chamber("FE"))
        frame.details.pack(side="bottom", anchor="w", pady=(4, 0))
        frame.code = "FE"
        return frame

    def release(self):
        self.scope.release()


class ChamberPage(tk.Frame):
    """Every vacuum equipment of one chamber, by type."""

    def __init__(self, parent, ctx, section, navigator):
        tk.Frame.__init__(self, parent, background=style.BG, padx=16, pady=12)
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        data, code = ctx.data, section["id"]
        tkutil.label(self, "%s   %s" % (code, section["title"] or ""), "pageTitle").pack(anchor="w", pady=(0, 10))
        rows = sorted(vacuum_equipment(data, code), key=lambda e: (e["type"], _natural(e["device"])))
        extra = []
        if code == "FE":                                     # front-end devices that have no equipment panel
            for name in ("tdl-i12-m/vi/tdl.1", "tdl-i12-m/vi/ve.1", "tdl-i12-m/vi/pi.4", "tdl-i12-m/vi/diaph.1"):
                entry = data["devices"].get(name)
                if entry and not any(e["device"].lower() == name for e in rows):
                    extra.append({"device": entry["device"], "devices": [entry], "title": entry["title"],
                                  "name": entry["title"], "type": entry["type"] or "Front end", "section": "FE",
                                  "connects": None, "role": ""})
        card = tkutil.card(self, padx=14, pady=10)
        card.pack(fill="x", anchor="w")
        pictures = tk.Frame(card, background=style.CARD)
        pictures.pack(side="left", anchor="n", padx=(0, 16))
        names = [data["section_pictures"].get(code)] if code != "CX1" else ["cx1_main.jpg", "cx1_prep.jpg"]
        for name in names:
            if name:
                picture_label(pictures, name, 80, 180, "no drawing", same_height=True).pack(pady=(0, 6))
        grid = tk.Frame(card, background=style.CARD)
        grid.pack(side="left", anchor="n", fill="x", expand=True)
        grid.columnconfigure(7, weight=1)
        row, last_type = 0, None
        self.fields = []
        for equipment in rows + extra:
            if equipment["type"] != last_type:              # heading with the symbol of the type
                last_type = equipment["type"]
                picture_label(grid, data["type_icons"].get(last_type), 24, 24).grid(row=row, column=0, pady=(6, 2))
                tkutil.label(grid, last_type.upper(), "badge").grid(row=row, column=1, columnspan=6, sticky="w")
                row += 1
            main = main_device(equipment)
            device = main["device"]
            short = equipment["title"]
            if short.upper().startswith(code.upper() + " "):
                short = short[len(code) + 1:]
            names_box = tk.Frame(grid, background=style.CARD)
            tkutil.label(names_box, short, tooltip="%s\n%s" % (equipment["title"], device)).pack(anchor="w")
            tkutil.label(names_box, valve_place(equipment) if equipment["type"] == "Valve" else device,
                         "device").pack(anchor="w")
            names_box.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=2)
            StateChip(grid, device, self.scope, main.get("state_labels")).grid(row=row, column=2, padx=4)
            numbers = [a for a in main["attrs"] if a["kind"] == "number"]
            if numbers:
                unit = tkutil.label(grid, "", "muted", width=5)
                first = next((a for a in numbers if a["name"].lower() == "pressure"), numbers[0])
                if first["name"].lower() == "pressure":
                    field = PressureField(grid, device, first["name"], self.scope, equipment["type"], unit)
                else:
                    field = ValueField(grid, device, first["name"], self.scope, "number", unit)
                self.fields.append(field)
                field.grid(row=row, column=3, padx=4)
                unit.grid(row=row, column=4, sticky="w")
            buttons = tk.Frame(grid, background=style.CARD)
            for command in main["commands"]:
                CommandButton(buttons, device, dict(command, label=command["name"]), self.scope).pack(
                    side="left", padx=(0, 4))
            buttons.grid(row=row, column=5, sticky="w", padx=4)
            AtkButton(grid, device, self.scope).grid(row=row, column=6, sticky="w")
            row += 1

    def release(self):
        self.scope.release()


def open_chamber(ctx, section_id, parent_window):
    from .pages import make_window
    section = next((s for s in ctx.data["sections"] if s["id"] == section_id), None)
    if section is None:
        return None
    return ctx.open_window("chamber:" + section_id, lambda parent: make_window(
        ctx, "Vacuum %s" % section_id, lambda w, holder: ChamberPage(holder, ctx, section, w), parent,
        emergency=False), parent_window)


class ValveDialog(tk.Toplevel):
    """Opened by a click on a valve: its state, and Open / Close (each asks once more)."""

    def __init__(self, equipment, ctx, parent=None):
        tk.Toplevel.__init__(self, parent, background=style.BG, padx=18, pady=14)
        self.title("Valve %s" % short_valve_name(equipment))
        self.scope = Scope(ctx.gateway, ctx.poller, parent, self)
        main = main_device(equipment)
        device = main["device"]
        tkutil.label(self, equipment["title"], "pageTitle").pack(anchor="w")
        tkutil.label(self, device, "device").pack(anchor="w")
        tkutil.label(self, "Valve %s" % valve_place(equipment), "muted").pack(anchor="w", pady=(4, 8))
        row = tk.Frame(self, background=style.BG)
        row.pack(fill="x")
        tkutil.label(row, "State", "rowName").pack(side="left")
        self.chip = StateChip(row, device, self.scope, main.get("state_labels"), width=14)
        self.chip.pack(side="left", padx=8)
        AtkButton(row, device, self.scope).pack(side="right")
        buttons = tk.Frame(self, background=style.BG)
        buttons.pack(fill="x", pady=10)
        self.buttons = []
        for command in [c["name"] for c in main["commands"]] or ["Open", "Close"]:
            b = CommandButton(buttons, device, {"name": command, "label": command, "argument": False,
                                                "confirm": "%s the valve %s ?" % (command, equipment["title"])},
                              self.scope)
            b.configure(width=10, pady=8)
            b.pack(side="left", padx=(0, 12))
            self.buttons.append(b)
        if ctx.gateway.read_only:
            tkutil.label(self, "Read-only mode is on: the buttons are disabled.", "note").pack(fill="x", pady=(0, 8))
        tkutil.button(self, "Close this window", self.close).pack(anchor="e")
        self.protocol("WM_DELETE_WINDOW", self.close)
        ctx.poller.refresh_now()

    def close(self):
        self.scope.release()
        self.destroy()
