# -*- coding: utf-8 -*-
"""Widgets that only SHOW something: device state, attribute value."""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QLabel

from . import style
from .base import format_value


class StateChip(QLabel):
    """The state of a device as a coloured pill (OPEN, CLOSE, MOVING, FAULT...).
    `labels` replaces state names, as COOX does (OPEN -> "OPENED")."""

    def __init__(self, device, scope, labels=None, parent=None):
        super(StateChip, self).__init__("...", parent)
        self.device, self.labels = device, labels or {}
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(22)
        self.setMinimumWidth(84)
        self.setStyleSheet(style.pill(style.NO_ANSWER))
        scope.watch_state(device, self.on_state)

    def on_state(self, payload):
        if not payload["ok"]:
            self.setText("NO ANSWER")
            self.setStyleSheet(style.pill(style.NO_ANSWER))
            self.setToolTip("%s\n%s" % (self.device, payload["error"]))
            return
        state = payload["state"]
        self.setText(self.labels.get(state) or state)
        self.setStyleSheet(style.pill(style.STATE_STYLE.get(state, style.STATE_STYLE["UNKNOWN"])))
        self.setToolTip("%s\n%s" % (self.device, payload["status"]))


class StatusText(QLabel):
    """The Status text of a device (first lines; the full text is in the tooltip)."""

    def __init__(self, device, scope, parent=None):
        super(StatusText, self).__init__("", parent)
        self.setObjectName("muted")
        self.setWordWrap(True)
        self.setMaximumHeight(34)
        scope.watch_state(device, self.on_state)

    def on_state(self, payload):
        text = payload["status"] if payload["ok"] else payload["error"]
        text = " ".join(str(text).split())
        self.setText(text if len(text) <= 90 else text[:87] + "...")
        self.setToolTip(str(payload.get("status") or payload.get("error")))


class ValueField(QLabel):
    """One attribute value. `unit_label` (optional) receives the unit.
    The last payload is kept in `self.payload` for the "Go" dialogs."""

    def __init__(self, device, attribute, scope, kind="number", unit_label=None, parent=None):
        super(ValueField, self).__init__("-----", parent)
        self.device, self.attribute, self.kind = device, attribute, kind
        self.unit_label, self.payload = unit_label, None
        self.setObjectName("value")
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)        # every value right-aligned (numbers and texts)
        self.setMinimumWidth(96)
        self.setFixedHeight(24)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._paint("#e5e7eb")
        scope.watch_attribute(device, attribute, self.on_value)

    def _fit(self, text):
        """Shorten a text that does not fit in the box (the whole value is in the tooltip)."""
        room = self.width() - 14
        if room > 20 and self.fontMetrics().horizontalAdvance(text) > room:
            return self.fontMetrics().elidedText(text, Qt.ElideRight, room)
        return text if len(text) <= 28 else text[:25] + "..."

    def _paint(self, background):
        self.setStyleSheet("background:%s;" % background)

    def on_value(self, payload):
        self.payload = payload
        if not payload["ok"]:
            self.setText("-----")
            self._paint("#e5e7eb")
            self.setToolTip("%s/%s\n%s" % (self.device, self.attribute, payload["error"]))
            return
        if self.kind == "bool":
            on = bool(payload.get("value"))
            self.setText("TRUE" if on else "FALSE")
            self._paint(style.READ_TRUE_BG if on else style.READ_BG)   # both are readings: green
        else:
            text = format_value(payload)
            self.setText(self._fit(text))
            self._paint(style.QUALITY_BG.get(payload.get("quality", "VALID"), style.READ_BG))
        if self.unit_label is not None:
            self.unit_label.setText(str(payload.get("unit") or ""))
        self.setToolTip("%s/%s = %s %s" % (self.device, self.attribute, format_value(payload),
                                            payload.get("unit") or ""))


class PressureField(ValueField):
    """A pressure with the colours of config/vacuum.json: as COOX green / orange (Tango quality), or the limits of the
    file green / yellow / red; grey: no value."""

    def __init__(self, device, attribute, scope, equipment_type="", unit_label=None, parent=None):
        self.equipment_type = equipment_type
        super(PressureField, self).__init__(device, attribute, scope, "number", unit_label, parent)
        self.level = "unknown"

    def on_value(self, payload):
        from config import vacuum
        super(PressureField, self).on_value(payload)
        self.level = vacuum.level(payload.get("value") if payload.get("ok") else None, self.device,
                                  self.equipment_type, payload.get("quality", "VALID"))
        background, text = style.LEVEL_STYLE[self.level]
        self.setStyleSheet("background:%s; color:%s; font-weight:600;" % (background, text))
        if payload.get("ok"):
            value = payload.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                self.setText("%.2e" % value)
            self.setToolTip("%s/%s = %s %s\n%s: %s" % (self.device, self.attribute, self.text(),
                                                       payload.get("unit") or "", self.level.upper(),
                                                       vacuum.describe(self.device, self.equipment_type,
                                                                       payload.get("alarms", {}))))
