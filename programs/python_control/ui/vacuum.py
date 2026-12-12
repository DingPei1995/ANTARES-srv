# -*- coding: utf-8 -*-
"""
Vacuum.

VacuumPage    the synoptic, laid out after the COOX "Vacuum Synoptic": three rows of
              chambers (FE..C05, C06..CX0, CX1), the sector valves between
              them, and in each chamber its ion pumps and gauges with coloured
              pressures. "Details" opens the chamber in its own window.
ChamberPage   one chamber: every valve, pump and gauge, by type, with
              commands and ATK.
ValveDialog   the window opened by a click on a valve: state, Open, Close.

Pressure colours: config/vacuum.json (as COOX: green / orange from the Tango quality; or limits), see config/vacuum.py.
"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from config import vacuum as vacuum_config
from widgets import style
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton
from widgets.device_card import label
from widgets.indicators import PressureField, StateChip, ValueField

from .synoptic import ValveMark, picture_label, sector_valves, short_valve_name, valve_place

ROW_BREAK_AFTER = ("C05", "CX0")                # rows: FE..C05, C06..CX0, then CX1 alone (keeps the window narrow)
PRESSURE_TYPES = ("Ion pump", "BA gauge", "Penning gauge", "Pirani gauge")
# CX1 in the COOX synoptic: which gauge stands for which volume
CX1_AREAS = [("Main chamber", ["i12-m-cx1/vi/jba.2", "i12-m-cx1/vi/jpen.2", "i12-m-cx1/vi/pi.2"]),
             ("Prep. chamber", ["i12-m-cx1/vi/jaull.5", "i12-m-cx1/vi/jba.1", "i12-m-cx1/vi/pi.1"]),
             ("Transfer ch.", ["i12-m-cx1/vi/jaull.4"]),
             ("Load lock", ["i12-m-cx1/vi/jaull.1"])]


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


def legend():
    box = QFrame()
    box.setObjectName("card")
    column = QVBoxLayout(box)
    column.setContentsMargins(12, 6, 12, 6)
    column.setSpacing(4)
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addWidget(label("Pressure", "sectionTitle"))
    levels = ((("good", "normal"), ("alarm", "alarm (Tango)"), ("unknown", "no value")) if vacuum_config.mode() == "coox"
              else (("good", "good"), ("warning", "warning"), ("bad", "bad"), ("unknown", "no value")))
    for level, text in levels:
        chip = QLabel(text)
        chip.setStyleSheet("background:%s; color:%s; border-radius:4px; padding:2px 8px; font-weight:600;"
                           % style.LEVEL_STYLE[level])
        row.addWidget(chip)
    row.addSpacing(16)
    row.addWidget(label("Valve", "sectionTitle"))
    for state, text in (("OPEN", "open"), ("CLOSE", "closed"), ("MOVING", "moving"), ("FAULT", "fault")):
        chip = QLabel(text)
        chip.setStyleSheet(style.pill(style.STATE_STYLE[state]))
        row.addWidget(chip)
    row.addWidget(label("click a valve to open or close it", "muted"))
    row.addStretch(1)
    column.addLayout(row)
    limits = vacuum_config.load()
    if vacuum_config.mode() == "coox":
        column.addWidget(label("Pressure colours as COOX: orange when Tango reports ALARM / WARNING (the alarm limits of "
                               "each attribute in the Tango database; tooltip of a reading). config/vacuum.json, mode.",
                               "muted"))
    else:
        column.addWidget(label("Pressure limits per gauge: config/vacuum.json%s. The Tango alarm quality also counts." % (
            "" if limits.get("verified") else " (starting values, NOT yet adjusted to the beamline)"), "muted"))
    return box


def pressure_row(equipment, scope, name=None):
    """'PI.2  1.2e-09' with the state of the device as a small dot in the tooltip of the name."""
    main = main_device(equipment)
    row = QHBoxLayout()
    row.setSpacing(4)
    text = label(name or short_name(equipment), "rowName", "%s\n%s  (%s)" % (
        equipment["title"], equipment["device"], equipment["type"]))
    text.setMinimumWidth(54)
    row.addWidget(text)
    numbers = [a for a in main["attrs"] if a["kind"] == "number"]
    attribute = next((a["name"] for a in numbers if a["name"].lower() == "pressure"),
                     numbers[0]["name"] if numbers else None)
    if attribute:
        field = PressureField(equipment["device"], attribute, scope, equipment["type"])
        field.setMinimumWidth(84)
        field.setFixedHeight(22)
        row.addWidget(field, 1)
    else:
        row.addWidget(StateChip(equipment["device"], scope, main.get("state_labels")), 1)
    return row


class ChamberBox(QFrame):
    """One chamber of the synoptic."""

    def __init__(self, section, rows, data, scope, navigator, extra=None):
        super(ChamberBox, self).__init__()
        self.setObjectName("synBox")
        code = section["id"]
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(label(code, "synTitle"))
        sub = label(section["title"] or "", "device")
        head.addWidget(sub, 1)
        box.addLayout(head)
        if data["section_pictures"].get(code) and code != "CX1":
            box.addWidget(picture_label(data["section_pictures"][code], 56, 48, same_height=True), 0, Qt.AlignHCenter)
        if extra is not None:
            box.addLayout(extra)
        by_device = {e["device"].lower(): e for e in rows}
        if code == "CX1":
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(3)
            for column, (title, devices) in enumerate(CX1_AREAS):
                grid.addWidget(label(title, "badge"), 0, column)
                line = 1
                for device in devices:
                    if device in by_device:
                        grid.addLayout(pressure_row(by_device[device], scope), line, column)
                        line += 1
            box.addLayout(grid)
        else:
            for kind in ("Ion pump", "BA gauge", "Penning gauge"):
                for e in sorted((r for r in rows if r["type"] == kind), key=lambda r: r["name"]):
                    box.addLayout(pressure_row(e, scope))
        inner = [e for e in rows if e["type"] == "Valve" and not e.get("connects")]
        if inner:
            holder = QWidget()
            grid = QGridLayout(holder)
            grid.setContentsMargins(0, 2, 0, 0)
            grid.setSpacing(3)
            per_row = 6 if code == "CX1" else 3
            for index, e in enumerate(sorted(inner, key=lambda r: [int(p) if p.isdigit() else p for p in
                                                                    r["device"].replace(".", " ").split()])):
                grid.addWidget(ValveMark(e, scope, short_name(e), 50), index // per_row, index % per_row)
            box.addWidget(holder)
        box.addStretch(1)
        details = QPushButton("%s details" % code)
        details.setToolTip("Every valve, pump and gauge of %s in its own window" % code)
        details.clicked.connect(lambda: navigator.open_chamber(code))
        box.addWidget(details)


def valve_gap(data, upstream, downstream, scope):
    """The pipe between two chambers with its sector valve(s)."""
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(3)
    column.addStretch(1)
    valves = sector_valves(data, upstream, downstream)
    for equipment in valves:
        column.addWidget(label(short_valve_name(equipment), "badge"), 0, Qt.AlignHCenter)
        column.addWidget(ValveMark(equipment, scope, short_name(equipment), 52), 0, Qt.AlignHCenter)
    pipe = QFrame()
    pipe.setObjectName("pipe")
    pipe.setFixedHeight(4)
    pipe.setMinimumWidth(34)
    column.addWidget(pipe)
    column.addStretch(1)
    return box


class VacuumPage(QWidget):
    def __init__(self, ctx, navigator):
        super(VacuumPage, self).__init__()
        self.setObjectName("page")
        self.ctx = ctx
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        data = ctx.data
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(10)
        body.addWidget(legend())
        sections = [s for s in data["sections"] if s["id"] != "C00"]
        rows = {s["id"]: vacuum_equipment(data, s["id"]) for s in sections}
        lines = [QHBoxLayout() for _ in range(len(ROW_BREAK_AFTER) + 1)]
        for line in lines:
            line.setSpacing(2)
        current = 0
        self.boxes = []
        for index, section in enumerate(sections):
            code = section["id"]
            if code == "FE":
                box = self._front_end(section, rows[code], navigator)
            else:
                box = ChamberBox(section, rows[code], data, self.scope, navigator, self._extra(code))
            self.boxes.append(box)
            lines[current].addWidget(box, 0, Qt.AlignTop)
            if index + 1 < len(sections):
                nxt = sections[index + 1]["id"]
                if code in ROW_BREAK_AFTER:              # the beamline continues on the next row
                    lines[current].addWidget(label("  ↵ continues below", "muted"), 0, Qt.AlignVCenter)
                    current += 1
                    lines[current].addWidget(label("from %s  " % code, "muted"), 0, Qt.AlignVCenter)
                lines[current].addWidget(valve_gap(data, code, nxt, self.scope), 0, Qt.AlignVCenter)
        for line in lines:
            line.addStretch(1)
            card = QFrame()
            card.setObjectName("card")
            card.setLayout(line)
            line.setContentsMargins(10, 10, 10, 10)
            body.addWidget(card)
        body.addStretch(1)
        # every chamber box (FE ... CX1) has the same height: the tallest one's; the "details" button
        # of each box sits at its bottom (stretch above it)
        height = max(box.sizeHint().height() for box in self.boxes)
        for box in self.boxes:
            box.setFixedHeight(height)

    def _extra(self, code):
        """What COOX shows beside the chamber on the synoptic."""
        if code == "C02":
            box = QVBoxLayout()
            box.setSpacing(3)
            row = QHBoxLayout()
            row.addWidget(label("M1 cryocooler", "rowName", "i12-m-c02/op/cryocooler"))
            row.addWidget(StateChip("i12-m-c02/op/cryocooler", self.scope), 1)
            box.addLayout(row)
            row = QHBoxLayout()
            row.addWidget(label("LN2 level", "rowName", "i12-m-c02/op/lt19 level  (COOX: 25 < level < 40 %)"))
            field = ValueField("i12-m-c02/op/lt19", "level", self.scope)
            field.setFixedHeight(22)
            row.addWidget(field, 1)
            box.addLayout(row)
            return box
        if code == "CX1":
            row = QHBoxLayout()
            row.addWidget(label("Sample temp. (°C)", "rowName", "i12-m-cx1/ex/tc.2 temperature"))
            field = ValueField("i12-m-cx1/ex/tc.2", "temperature", self.scope)
            field.setFixedHeight(22)
            field.setMaximumWidth(110)
            row.addWidget(field)
            row.addStretch(1)
            return row
        return None

    def _front_end(self, section, rows, navigator):
        frame = QFrame()
        frame.setObjectName("synBox")
        box = QVBoxLayout(frame)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(4)
        box.addWidget(label("Front end", "synTitle"))
        device = "tdl-i12-m/vi/tdl.1"
        row = QHBoxLayout()
        row.addWidget(label("TDL", "rowName", device))
        row.addWidget(StateChip(device, self.scope), 1)
        box.addLayout(row)
        row = QHBoxLayout()
        for name in ("Open", "Close"):
            row.addWidget(CommandButton(device, {"name": name, "label": name, "argument": False,
                                                 "confirm": "%s the front end ?" % name}, self.scope))
        box.addLayout(row)
        entry = self.ctx.data["devices"].get("tdl-i12-m/vi/pi.4")
        if entry:
            row = QHBoxLayout()
            row.addWidget(label("PI.4", "rowName", "tdl-i12-m/vi/pi.4"))
            row.addWidget(PressureField("tdl-i12-m/vi/pi.4", "pressure", self.scope, "Ion pump"), 1)
            box.addLayout(row)
        for text, name in (("HU256", "ans-c12/ei/m-hu256.2"), ("HU60", "ans-c12/ei/m-hu60.1"),
                           ("Diaphragm", "tdl-i12-m/vi/diaph.1")):
            row = QHBoxLayout()
            row.addWidget(label(text, "rowName", name))
            row.addWidget(StateChip(name, self.scope), 1)
            row.addWidget(AtkButton(name, self.scope))
            box.addLayout(row)
        box.addStretch(1)
        details = QPushButton("FE details")
        details.clicked.connect(lambda: navigator.open_chamber("FE"))
        box.addWidget(details)
        return frame

    def release(self):
        self.scope.release()


class ChamberPage(QWidget):
    """Every vacuum equipment of one chamber, by type."""

    def __init__(self, ctx, section, navigator):
        super(ChamberPage, self).__init__()
        self.setObjectName("page")
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        data, code = ctx.data, section["id"]
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 8, 12, 10)
        body.setSpacing(6)
        body.addWidget(label("%s   %s" % (code, section["title"] or ""), "pageTitle"))
        rows = sorted(vacuum_equipment(data, code), key=lambda e: (e["type"], [
            int(p) if p.isdigit() else p for p in e["device"].replace(".", " ").split()]))
        extra = []
        if code == "FE":                                     # front-end devices that have no equipment panel
            for name in ("tdl-i12-m/vi/tdl.1", "tdl-i12-m/vi/ve.1", "tdl-i12-m/vi/pi.4", "tdl-i12-m/vi/diaph.1"):
                entry = data["devices"].get(name)
                if entry and not any(e["device"].lower() == name for e in rows):
                    extra.append({"device": entry["device"], "devices": [entry], "title": entry["title"],
                                  "name": entry["title"], "type": entry["type"] or "Front end", "section": "FE",
                                  "connects": None, "role": ""})
        card = QFrame()
        card.setObjectName("card")
        line = QHBoxLayout(card)
        line.setContentsMargins(10, 6, 10, 8)
        line.setSpacing(12)
        pictures = QVBoxLayout()
        names = [data["section_pictures"].get(code)] if code != "CX1" else ["cx1_main.jpg", "cx1_prep.jpg"]
        for name in names:
            if name:
                pictures.addWidget(picture_label(name, 80, 180, "no drawing", same_height=True))
        pictures.addStretch(1)
        line.addLayout(pictures)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(7, 1)                  # stretch after ATK: ATK stays beside the other buttons
        row, last_type = 0, None
        for equipment in rows + extra:
            if equipment["type"] != last_type:              # heading with the symbol of the type
                last_type = equipment["type"]
                grid.addWidget(picture_label(data["type_icons"].get(last_type), 18, 18), row, 0)
                grid.addWidget(label(last_type.upper(), "badge"), row, 1, 1, 6)
                row += 1
            main = main_device(equipment)
            device = main["device"]
            short = equipment["title"]
            if short.upper().startswith(code.upper() + " "):
                short = short[len(code) + 1:]
            # name and device (or place of a valve) on ONE line: twice as many lines on the screen
            text = "%s&nbsp;&nbsp;<span style='color:#6b7280; font-size:8pt;'>%s</span>" % (
                short, valve_place(equipment) if equipment["type"] == "Valve" else device)
            name = label(text, tooltip="%s\n%s" % (equipment["title"], device))
            name.setTextFormat(Qt.RichText)
            name.setMinimumWidth(330)
            grid.addWidget(name, row, 1)
            grid.addWidget(StateChip(device, self.scope, main.get("state_labels")), row, 2)
            numbers = [a for a in main["attrs"] if a["kind"] == "number"]
            if numbers:
                unit = label("", "muted")
                unit.setFixedWidth(38)
                first = next((a for a in numbers if a["name"].lower() == "pressure"), numbers[0])
                if first["name"].lower() == "pressure":
                    field = PressureField(device, first["name"], self.scope, equipment["type"], unit)
                else:
                    field = ValueField(device, first["name"], self.scope, "number", unit)
                    field.setToolTip(first["name"])
                grid.addWidget(field, row, 3)
                grid.addWidget(unit, row, 4)
            buttons = QHBoxLayout()
            buttons.setSpacing(4)
            for command in main["commands"]:
                button = CommandButton(device, dict(command, label=command["name"]), self.scope)
                button.setMinimumWidth(54)
                buttons.addWidget(button)
            buttons.addStretch(1)
            grid.addLayout(buttons, row, 5)
            grid.addWidget(AtkButton(device, self.scope), row, 6)
            row += 1
        holder = QWidget()
        holder.setLayout(grid)
        line.addWidget(holder, 1, Qt.AlignTop)
        body.addWidget(card)
        body.addStretch(1)

    def release(self):
        self.scope.release()


def open_chamber(ctx, section_id, parent_window):
    from .pages import make_window
    section = next((s for s in ctx.data["sections"] if s["id"] == section_id), None)
    if section is None:
        return None
    return ctx.open_window("chamber:" + section_id, lambda parent: make_window(
        ctx, "Vacuum %s" % section_id, lambda w: ChamberPage(ctx, section, w), parent, emergency=False),
        parent_window)


class ValveDialog(QDialog):
    """Opened by a click on a valve: its state, and Open / Close (each asks once more)."""

    def __init__(self, equipment, ctx, parent=None):
        super(ValveDialog, self).__init__(parent)
        self.setWindowTitle("Valve %s" % short_valve_name(equipment))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.scope = Scope(ctx.gateway, ctx.poller, parent, self)
        main = main_device(equipment)
        device = main["device"]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(label(equipment["title"], "pageTitle"))
        name = label(device, "device")
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(name)
        layout.addWidget(label("Valve %s" % valve_place(equipment), "muted"))
        row = QHBoxLayout()
        row.addWidget(label("State", "rowName"))
        chip = StateChip(device, self.scope, main.get("state_labels"))
        chip.setMinimumWidth(120)
        row.addWidget(chip)
        row.addStretch(1)
        row.addWidget(AtkButton(device, self.scope))
        layout.addLayout(row)
        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        names = [c["name"] for c in main["commands"]] or ["Open", "Close"]
        for command in names:
            button = CommandButton(device, {"name": command, "label": command, "argument": False,
                                            "confirm": "%s the valve %s ?" % (command, equipment["title"])},
                                   self.scope)
            button.setMinimumSize(110, 38)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        if ctx.gateway.read_only:
            note = QLabel("Read-only mode is on: the buttons are disabled.")
            note.setObjectName("note")
            layout.addWidget(note)
        close = QPushButton("Close this window")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        ctx.poller.refresh_now()

    def done(self, code):
        self.scope.release()
        super(ValveDialog, self).done(code)
