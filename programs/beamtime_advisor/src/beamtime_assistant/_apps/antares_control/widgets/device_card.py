# -*- coding: utf-8 -*-
"""
DeviceCard: one device with many values (monochromator, HU60 energy, cryo-cooler...):
state, status, attributes (with Set for the set-points), commands, ATK button.
Devices with few values are drawn as one line of a DeviceTable instead.

entry["readonly"] = True: values only (no Set, no command, no ATK).
"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .base import humanize
from .controls import AtkButton, CommandButton, set_control
from .flow_layout import FlowLayout
from .indicators import StateChip, StatusText, ValueField

CARD_WIDTH = 480
VALUE_WIDTH = 120            # same width as in DeviceTable


def label(text, name=None, tooltip=None):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    if tooltip:
        label.setToolTip(tooltip)
    return label


class DeviceCard(QFrame):
    def __init__(self, entry, scope, columns=1, parent=None):
        """columns > 1: the attributes are laid out in several columns (wide card)."""
        super(DeviceCard, self).__init__(parent)
        self.setObjectName("card")
        if columns == 1:
            self.setFixedWidth(CARD_WIDTH)
        device = entry["device"]
        readonly = bool(entry.get("readonly"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = label(entry.get("label") or entry.get("caption") or entry["title"], "cardTitle")
        title.setWordWrap(True)
        titles.addWidget(title)
        name = label(device, "device")
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        titles.addWidget(name)
        head.addLayout(titles)
        head.addSpacing(10)
        head.addWidget(StateChip(device, scope, entry.get("state_labels")), 0, Qt.AlignTop)
        if not readonly:                                # ATK right beside the state, never pushed far away
            head.addWidget(AtkButton(device, scope), 0, Qt.AlignTop)
        head.addStretch(1)
        layout.addLayout(head)

        if entry.get("status"):
            layout.addWidget(StatusText(device, scope))

        if entry["attrs"]:
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(4)
            per_column = -(-len(entry["attrs"]) // columns)
            for index, attr in enumerate(entry["attrs"]):
                row, base = index % per_column, 5 * (index // per_column)
                unit = label("", "muted")
                unit.setMinimumWidth(34)
                field = ValueField(device, attr["name"], scope, attr["kind"], unit)
                field.setFixedWidth(VALUE_WIDTH)
                grid.addWidget(label(humanize(attr["name"]), tooltip=attr["name"]), row, base)
                grid.addWidget(field, row, base + 1)
                grid.addWidget(unit, row, base + 2)
                if attr["editable"] and not readonly:
                    grid.addWidget(set_control(field, scope, attr.get("confirm")), row, base + 3)
                if columns > 1:
                    grid.setColumnMinimumWidth(base + 4, 18)
            if columns == 1:
                grid.setColumnStretch(0, 1)
            else:
                grid.setColumnStretch(5 * columns, 1)
            layout.addLayout(grid)

        if entry["commands"] and not readonly:
            holder = QWidget()
            flow = FlowLayout(holder, 0, 6)
            for command in entry["commands"]:
                flow.addWidget(CommandButton(device, command, scope))
            layout.addWidget(holder)
        layout.addStretch(1)
