# -*- coding: utf-8 -*-
"""
DeviceTable: several devices of the same family in ONE panel, as a real grid so
that every column lines up across all rows (one row per attribute):

    name | state | caption | read value | unit | new value + Set | commands | ATK | (stretch)

A device with several attributes takes several rows; its name, state, commands
and ATK stay on its first row. The stretch is the LAST column, so ATK stays next
to the other buttons whatever the width of the window.
entry["readonly"] = True: values only (no Set, no command, no ATK).
Per-attribute read-only (attr["editable"] False) shows the value without Set.
(srv12 version: Tk grid.)
"""
import tkinter as tk

from . import style, tkutil
from .base import humanize
from .controls import AtkButton, CommandButton, set_control
from .indicators import StateChip, ValueField

MAX_ROW_ATTRS = 4
NAME_MIN_WIDTH = 150         # same first column in every table: the groups of a panel line up too
UNIT_WIDTH = 40

(C_NAME, C_STATE, C_CAPTION, C_VALUE, C_UNIT, C_SET, C_COMMANDS, C_ATK, C_STRETCH) = range(9)


def is_simple(entry):
    return len(entry["attrs"]) <= MAX_ROW_ATTRS or bool(entry.get("table"))


class DeviceTable(tk.Frame):
    def __init__(self, parent, entries, scope, framed=True):
        bg = style.CARD if framed else style.bg_of(parent)
        if framed:
            tk.Frame.__init__(self, parent, background=bg, highlightbackground=style.BORDER,
                              highlightthickness=1, padx=12, pady=8)
        else:
            tk.Frame.__init__(self, parent, background=bg)
        self.fields, self.chips = [], []
        self.columnconfigure(C_STRETCH, weight=1)
        self.columnconfigure(C_NAME, minsize=NAME_MIN_WIDTH)
        self.columnconfigure(C_UNIT, minsize=UNIT_WIDTH)
        names = {a["name"].lower() for e in entries for a in e["attrs"]}
        common = names.pop() if len(names) == 1 else None
        settable = any(a["editable"] and not e.get("readonly") for e in entries for a in e["attrs"])
        pad = dict(padx=4, pady=2)
        tkutil.label(self, "Device", "tableHead").grid(row=0, column=C_NAME, sticky="w", **pad)
        tkutil.label(self, "State", "tableHead").grid(row=0, column=C_STATE, sticky="w", **pad)
        tkutil.label(self, humanize(common) + " (read)" if common else "Read value", "tableHead",
                     anchor="e").grid(row=0, column=C_VALUE, sticky="e", **pad)
        if settable:
            tkutil.label(self, "New value + Set", "tableHead").grid(row=0, column=C_SET, sticky="w", **pad)
        row = 1
        for entry in entries:
            device = entry["device"]
            readonly = bool(entry.get("readonly"))
            name = tkutil.label(self, entry.get("label") or entry.get("caption") or entry["title"], "rowName",
                                device)
            name.grid(row=row, column=C_NAME, sticky="w", **pad)
            chip = StateChip(self, device, scope, entry.get("state_labels"))
            chip.grid(row=row, column=C_STATE, sticky="w", **pad)
            self.chips.append(chip)
            first = row
            for attr in entry["attrs"] or [None]:
                if attr is not None:
                    if not common:
                        tkutil.label(self, humanize(attr["name"]), "muted", attr["name"], anchor="e").grid(
                            row=row, column=C_CAPTION, sticky="e", **pad)
                    unit = tkutil.label(self, "", "muted")
                    field = ValueField(self, device, attr["name"], scope, attr["kind"], unit)
                    field.grid(row=row, column=C_VALUE, sticky="e", **pad)
                    unit.grid(row=row, column=C_UNIT, sticky="w", **pad)
                    self.fields.append(field)
                    if attr["editable"] and not readonly:
                        set_control(self, field, scope, attr.get("confirm")).grid(
                            row=row, column=C_SET, sticky="w", **pad)
                row += 1
            if not readonly:
                if entry["commands"]:
                    commands = tk.Frame(self, background=bg)
                    for command in entry["commands"]:
                        CommandButton(commands, device, command, scope).pack(side="left", padx=(0, 4))
                    commands.grid(row=first, column=C_COMMANDS, sticky="w", **pad)
                AtkButton(self, device, scope).grid(row=first, column=C_ATK, sticky="w", **pad)
