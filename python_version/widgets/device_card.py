# -*- coding: utf-8 -*-
"""
DeviceCard: one device with many values (monochromator, HU60 energy, cryo-cooler...):
state, status, attributes (with Set for the set-points), commands, ATK button.
Devices with few values are drawn as one line of a DeviceTable instead.

entry["readonly"] = True: values only (no Set, no command, no ATK).
(srv12 version: Tk.)
"""
import tkinter as tk

from . import style, tkutil
from .base import humanize
from .controls import AtkButton, CommandButton, set_control
from .indicators import StateChip, StatusText, ValueField

CARD_WIDTH = 480


def label(parent, text, name=None, tooltip=None):
    """Upstream's label(text, object name, tooltip), with the parent first."""
    return tkutil.label(parent, text, name or "plain", tooltip)


class DeviceCard(tk.Frame):
    def __init__(self, parent, entry, scope, columns=1):
        """columns > 1: the attributes are laid out in several columns (wide card)."""
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=12, pady=10)
        self.fields = []
        device = entry["device"]
        readonly = bool(entry.get("readonly"))
        bg = style.CARD

        head = tk.Frame(self, background=bg)
        head.pack(fill="x")
        titles = tk.Frame(head, background=bg)
        titles.pack(side="left", anchor="n")
        tkutil.label(titles, entry.get("label") or entry.get("caption") or entry["title"], "cardTitle",
                     wraplength=CARD_WIDTH - 200 if columns == 1 else 600).pack(anchor="w")
        tkutil.label(titles, device, "device").pack(anchor="w")
        StateChip(head, device, scope, entry.get("state_labels")).pack(side="left", anchor="n", padx=(10, 4))
        if not readonly:                                # ATK right beside the state
            AtkButton(head, device, scope).pack(side="left", anchor="n")

        if entry.get("status"):
            StatusText(self, device, scope).pack(fill="x", pady=(4, 0))

        if entry["attrs"]:
            grid = tk.Frame(self, background=bg)
            grid.pack(fill="x", pady=(6, 0))
            per_column = -(-len(entry["attrs"]) // columns)
            for index, attr in enumerate(entry["attrs"]):
                row, base = index % per_column, 5 * (index // per_column)
                unit = tkutil.label(grid, "", "muted")
                field = ValueField(grid, device, attr["name"], scope, attr["kind"], unit)
                self.fields.append(field)
                tkutil.label(grid, humanize(attr["name"]), tooltip=attr["name"]).grid(
                    row=row, column=base, sticky="w", padx=(0, 6), pady=2)
                field.grid(row=row, column=base + 1, sticky="e", pady=2)
                unit.grid(row=row, column=base + 2, sticky="w", padx=4)
                if attr["editable"] and not readonly:
                    set_control(grid, field, scope, attr.get("confirm")).grid(row=row, column=base + 3, sticky="w")
                if columns > 1:
                    grid.columnconfigure(base + 4, minsize=18)
            grid.columnconfigure(0 if columns == 1 else 5 * columns, weight=1)

        if entry["commands"] and not readonly:
            holder = tkutil.Flow(self, spacing=6, background=bg)
            holder.pack(fill="x", pady=(6, 0))
            for command in entry["commands"]:
                holder.add(CommandButton(holder, device, command, scope))
        if columns == 1:
            self.configure(width=CARD_WIDTH)
