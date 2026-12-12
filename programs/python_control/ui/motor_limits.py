# -*- coding: utf-8 -*-
"""
Motor limits (staff only): the limits of the values typed in the panels, set by hand (config/motor_limits.py).

One line for every value that can be typed in a panel (config/layout.json), grouped by panel: the beamline optics
(M1, slits, monochromator, Wolter mirrors), the undulator and beamline energy, the main chamber (ZP, OSA, capillary,
pinhole, sample stage, piezo), the prep chamber. Each line: what it is, its device/attribute, Min, Max (empty: no limit
on that side), the unit, the value read now, where the default comes from. "Use these limits" is OFF by default;
switched on and saved, they limit the values typed in the panels (a set-point outside is refused before anything is
sent) and Data acquisition's scan forms use them (new scan windows). The anti-collision check before a run stays
separate. "Defaults" puts back the values of config/motor_limits.json (not saved until Save).
"""
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QDoubleValidator
from PyQt5.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QWidget

from config import motor_limits
from widgets import style
from widgets.device_card import label

from .pages import Page

INTRO = ("Limits of every value typed in the panels (beamline optics, undulator, main chamber, prep chamber), set "
         "by hand (beamline staff). <b>Off by default</b>: switched on and saved, a value outside them is refused "
         "before anything is sent, and Data acquisition's scan forms use them. The anti-collision check before a "
         "move or a scan stays a separate double check. Empty: no limit on that side. The defaults come from what is "
         "known (scan limits of acquisition.json, the travel of SN, the Tango database read on srv12); the values "
         "saved here are kept in %s for srv11 and srv12.")


def _text(value):
    return "" if value is None else "%g" % float(value)


class MotorLimitsPage(Page):
    def __init__(self, ctx, navigator):
        super(MotorLimitsPage, self).__init__(ctx, navigator)
        intro = QLabel(INTRO % motor_limits.path())
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.RichText)
        self.body.addWidget(intro)
        data = motor_limits.load()
        self.enabled = QCheckBox("Use these limits (off by default)")
        self.enabled.setChecked(bool(data.get("enabled")))
        self.body.addWidget(self.enabled)
        rows = motor_limits.entries(ctx.layout)
        known = {name for name, _ in rows}
        rows += [(name, spec) for name, spec in data["limits"].items() if name not in known]
        # the panels in two columns side by side (47 lines: one screen), one line each; device/attribute and the
        # whole source of the default in the tooltips
        blocks = []
        for name, info in rows:
            entry = data["limits"].get(name, {})
            panel = info.get("panel", entry.get("panel", "")) or "Other"
            if not blocks or blocks[-1][0] != panel:
                blocks.append((panel, []))
            blocks[-1][1].append((name, info, entry))
        holder = QWidget()
        columns = QHBoxLayout(holder)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)
        sides = [[], []]                                # the largest panels first into the shorter column
        for index in sorted(range(len(blocks)), key=lambda i: -len(blocks[i][1])):
            min(sides, key=lambda side: sum(len(blocks[i][1]) + 1 for i in side)).append(index)
        order = [(side, i) for side in (0, 1) for i in sorted(sides[side])]
        grids = []
        self.fields, self.now = {}, {}
        validator = QDoubleValidator()
        validator.setLocale(validator.locale().c())
        for side, index in order:
            panel, lines = blocks[index]
            if len(grids) <= side:
                grid = QGridLayout()
                grid.setHorizontalSpacing(8)
                grid.setVerticalSpacing(2)
                for col, head in enumerate(("", "Min", "Max", "Unit", "Now", "Default / source")):
                    grid.addWidget(label(head, "tableHead"), 0, col)
                grid.setColumnStretch(5, 1)
                grids.append([grid, 1])
                box = QWidget()
                box.setLayout(grid)
                columns.addWidget(box, 1, Qt.AlignTop)
            grid, row = grids[-1]
            grid.addWidget(label(panel, "cardTitle"), row, 0, 1, 6)
            row += 1
            for name, info, entry in lines:
                low, high = QLineEdit(_text(entry.get("min"))), QLineEdit(_text(entry.get("max")))
                for box in (low, high):
                    box.setValidator(validator)
                    box.setPlaceholderText("none")
                    box.setFixedWidth(86)
                self.fields[name] = (low, high)
                what = info.get("label") or entry.get("label") or name
                group = info.get("group") or entry.get("group") or ""
                text = label("%s  (%s)" % (what, group) if group else what, None, name)
                text.setTextInteractionFlags(Qt.TextSelectableByMouse)
                grid.addWidget(text, row, 0)
                grid.addWidget(low, row, 1)
                grid.addWidget(high, row, 2)
                grid.addWidget(QLabel(entry.get("unit", "")), row, 3)
                now = QLabel("")
                now.setMinimumWidth(84)
                now.setStyleSheet("background:%s; border-radius:3px; padding:0 4px;" % style.READ_BG)   # a reading
                self.now[name] = now
                grid.addWidget(now, row, 4)
                whole = entry.get("source", "")
                source = label(short_source(whole), "muted", "%s\n%s" % (name, whole) if whole else name)
                grid.addWidget(source, row, 5)
                device, _, attribute = name.rpartition("/")
                if device:                              # the value read now (while the window is open)
                    self.scope.watch_attribute(device, attribute, lambda payload, l=now: l.setText(_value(payload)))
                row += 1
            grids[-1][1] = row
        self.body.addWidget(holder)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("command")
        self.save_button.clicked.connect(self.save)
        defaults = QPushButton("Defaults")
        defaults.setToolTip("The values of config/motor_limits.json in the fields (not saved until Save)")
        defaults.clicked.connect(self.put_defaults)
        buttons.addWidget(self.save_button)
        buttons.addWidget(defaults)
        buttons.addStretch(1)
        self.body.addLayout(buttons)
        self.status = label(self._facts(data), "muted")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.body.addStretch(1)

    @staticmethod
    def _facts(data):
        state = "ON" if data.get("enabled") else "off"
        when = (" (saved %s)" % data["time"]) if data.get("time") else " (defaults, never saved)"
        return "Limits set by the staff: %s%s." % (state, when)

    def put_defaults(self):
        found = motor_limits.defaults()["limits"]
        for name, (low, high) in self.fields.items():
            entry = found.get(name, {})
            low.setText(_text(entry.get("min")))
            high.setText(_text(entry.get("max")))

    def values(self):
        return {name: (low.text().strip() or None, high.text().strip() or None)
                for name, (low, high) in self.fields.items()}

    def save(self):
        try:
            data = motor_limits.save(self.enabled.isChecked(), self.values(), by="Python Control (staff)")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Motor limits", "Not saved: %s" % exc)
            return None
        self.status.setText(self._facts(data))
        return data


def short_source(text):
    """The source of a default in a few words (the whole text is in the tooltip)."""
    text = str(text or "")
    for mark in (" (", ":", ";"):
        if mark in text:
            text = text[:text.index(mark)]
    return text if len(text) <= 34 else text[:31] + "..."


def _value(payload):
    """The poller's payload {"ok", "value", ...} as a number, or "?"."""
    try:
        return "%.4f" % float(payload.get("value")) if payload.get("ok") else "?"
    except (AttributeError, TypeError, ValueError):
        return "?"
