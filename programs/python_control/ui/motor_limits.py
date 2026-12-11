# -*- coding: utf-8 -*-
"""
Motor limits (staff only): the limits of each motor typed by hand (config/motor_limits.py).

One line per axis of config/acquisition.json (motors.axes): its device, Min, Max (empty: no limit on that side),
where the value comes from, and the position read now. "Use these limits" is OFF by default; switched on and saved,
they limit the values typed in the panels: a set-point outside is refused before anything is sent, and Data
acquisition's scan forms use them (new scan windows). The anti-collision check before a run stays separate. "Defaults" puts back the values of config/motor_limits.json (not saved
until Save).
"""
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QDoubleValidator
from PyQt5.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QWidget)

from config import motor_limits
from widgets.device_card import label

from .pages import Page

INTRO = ("Limits of the motors, typed by hand (beamline staff). <b>Off by default</b>: switched on and saved, they "
         "limit the values typed in the panels (a set-point outside is refused before anything is sent) and in Data "
         "acquisition's scan forms. The anti-collision check before a move or a scan stays a separate double check. "
         "Empty: no limit on that side. The defaults come from what is known (scan limits of acquisition.json, the "
         "travel of SN, the Tango database read on srv12 on 2026-12-07); the values saved here are kept in %s for "
         "srv11 and srv12.")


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
        try:
            from acquisition import engine
            axes = engine.load_config().get("motors", {}).get("axes", {})
        except Exception:                               # noqa: BLE001 (the list of the defaults only)
            axes = {}
        names = list(axes) + [a for a in data["axes"] if a not in axes]
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setHorizontalSpacing(10)
        for col, head in enumerate(("Axis", "Device", "Min", "Max", "Unit", "Now", "Default / source")):
            grid.addWidget(label(head, "sectionTitle"), 0, col)
        self.fields = {}
        self.now = {}
        validator = QDoubleValidator()
        validator.setLocale(validator.locale().c())
        for row, axis in enumerate(names, 1):
            spec = axes.get(axis, {})
            entry = data["axes"].get(axis, {})
            low, high = QLineEdit(_text(entry.get("min"))), QLineEdit(_text(entry.get("max")))
            for box in (low, high):
                box.setValidator(validator)
                box.setPlaceholderText("none")
                box.setMaximumWidth(110)
            self.fields[axis] = (low, high)
            grid.addWidget(QLabel(axis), row, 0)
            grid.addWidget(label("%s/%s" % (spec.get("device", "?"), spec.get("attribute", "position")), "device"),
                           row, 1)
            grid.addWidget(low, row, 2)
            grid.addWidget(high, row, 3)
            grid.addWidget(QLabel(spec.get("unit", "")), row, 4)
            now = QLabel("")
            self.now[axis] = now
            grid.addWidget(now, row, 5)
            source = label(entry.get("source", ""), "muted")
            source.setWordWrap(True)
            grid.addWidget(source, row, 6)
            if spec.get("device"):                       # the position read now (while the window is open)
                self.scope.watch_attribute(spec["device"], spec.get("read_attribute") or spec.get("attribute")
                                           or "position", lambda value, l=now: l.setText(_value(value)))
        grid.setColumnStretch(6, 1)
        self.body.addWidget(holder)
        row = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("command")
        self.save_button.clicked.connect(self.save)
        defaults = QPushButton("Defaults")
        defaults.setToolTip("The values of config/motor_limits.json in the fields (not saved until Save)")
        defaults.clicked.connect(self.put_defaults)
        row.addWidget(self.save_button)
        row.addWidget(defaults)
        row.addStretch(1)
        self.body.addLayout(row)
        self.status = label(self._facts(data), "muted")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.body.addStretch(1)

    @staticmethod
    def _facts(data):
        state = "ON" if data.get("enabled") else "off"
        when = (" (saved %s)" % data["time"]) if data.get("time") else " (defaults, never saved)"
        return "Motor limits typed by the staff: %s%s." % (state, when)

    def put_defaults(self):
        axes = motor_limits.defaults()["axes"]
        for axis, (low, high) in self.fields.items():
            entry = axes.get(axis, {})
            low.setText(_text(entry.get("min")))
            high.setText(_text(entry.get("max")))

    def values(self):
        return {axis: (low.text().strip() or None, high.text().strip() or None)
                for axis, (low, high) in self.fields.items()}

    def save(self):
        try:
            data = motor_limits.save(self.enabled.isChecked(), self.values(), by="Python Control (staff)")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Motor limits", "Not saved: %s" % exc)
            return None
        self.status.setText(self._facts(data))
        return data


def _value(payload):
    """The poller's payload {"ok", "value", ...} as a number, or "?"."""
    try:
        return "%.4f" % float(payload.get("value")) if payload.get("ok") else "?"
    except (AttributeError, TypeError, ValueError):
        return "?"
