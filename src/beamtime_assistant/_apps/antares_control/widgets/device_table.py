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
"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QWidget

from .base import humanize
from .controls import AtkButton, CommandButton, set_control
from .device_card import label
from .indicators import StateChip, ValueField

MAX_ROW_ATTRS = 4
VALUE_WIDTH = 120            # every read value box has this width (all panels)
UNIT_WIDTH = 40
NAME_MIN_WIDTH = 150         # same first column in every table: the groups of a panel line up too
STATE_WIDTH = 84

(C_NAME, C_STATE, C_CAPTION, C_VALUE, C_UNIT, C_SET, C_COMMANDS, C_ATK, C_STRETCH) = range(9)


def is_simple(entry):
    return len(entry["attrs"]) <= MAX_ROW_ATTRS or bool(entry.get("table"))


class DeviceTable(QFrame):
    def __init__(self, entries, scope, framed=True, parent=None):
        super(DeviceTable, self).__init__(parent)
        if framed:
            self.setObjectName("card")
        grid = QGridLayout(self)
        margin = (12, 8, 12, 8) if framed else (0, 0, 0, 0)
        grid.setContentsMargins(*margin)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(C_STRETCH, 1)
        grid.setColumnMinimumWidth(C_NAME, NAME_MIN_WIDTH)
        grid.setColumnMinimumWidth(C_VALUE, VALUE_WIDTH)
        # the attribute name is written only when it is not obvious (one common name for all rows)
        names = {a["name"].lower() for e in entries for a in e["attrs"]}
        common = names.pop() if len(names) == 1 else None
        settable = any(a["editable"] and not e.get("readonly") for e in entries for a in e["attrs"])
        grid.addWidget(label("Device", "tableHead"), 0, C_NAME)
        grid.addWidget(label("State", "tableHead"), 0, C_STATE)
        head = label(humanize(common) + " (read)" if common else "Read value", "tableHead")
        head.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(head, 0, C_VALUE)
        if settable:
            grid.addWidget(label("New value + Set", "tableHead"), 0, C_SET)
        row = 1
        for entry in entries:
            device = entry["device"]
            readonly = bool(entry.get("readonly"))
            name = label(entry.get("label") or entry.get("caption") or entry["title"], "rowName", device)
            name.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(name, row, C_NAME)
            chip = StateChip(device, scope, entry.get("state_labels"))
            chip.setFixedWidth(STATE_WIDTH)
            grid.addWidget(chip, row, C_STATE)
            first = row
            for attr in entry["attrs"] or [None]:
                if attr is not None:
                    if not common:
                        caption = label(humanize(attr["name"]), "muted", attr["name"])
                        caption.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                        grid.addWidget(caption, row, C_CAPTION)
                    unit = label("", "muted")
                    unit.setFixedWidth(UNIT_WIDTH)
                    field = ValueField(device, attr["name"], scope, attr["kind"], unit)
                    field.setFixedWidth(VALUE_WIDTH)
                    grid.addWidget(field, row, C_VALUE)
                    grid.addWidget(unit, row, C_UNIT)
                    if attr["editable"] and not readonly:
                        grid.addWidget(set_control(field, scope, attr.get("confirm")), row, C_SET)
                row += 1
            if not readonly:
                if entry["commands"]:
                    commands = QWidget()
                    buttons = QHBoxLayout(commands)
                    buttons.setContentsMargins(0, 0, 0, 0)
                    buttons.setSpacing(4)
                    for command in entry["commands"]:
                        buttons.addWidget(CommandButton(device, command, scope))
                    grid.addWidget(commands, first, C_COMMANDS)
                grid.addWidget(AtkButton(device, scope), first, C_ATK)
