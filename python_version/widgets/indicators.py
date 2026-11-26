# -*- coding: utf-8 -*-
"""Widgets that only SHOW something: device state, attribute value (srv12 version: Tk)."""
import tkinter as tk

from . import style, tkutil
from .base import format_value

VALUE_CHARS = 14                       # ~120 px in the value font


class StateChip(tk.Label):
    """The state of a device as a coloured pill (OPEN, CLOSE, MOVING, FAULT...).
    `labels` replaces state names, as COOX does (OPEN -> "OPENED")."""

    def __init__(self, parent, device, scope, labels=None, width=11):
        tk.Label.__init__(self, parent, text="...", width=width, font=style.font("smallBold"), padx=6, pady=1)
        self.device, self.labels = device, labels or {}
        style.pill(self, style.NO_ANSWER)
        scope.watch_state(device, self.on_state)

    def on_state(self, payload):
        if not payload["ok"]:
            self.configure(text="NO ANSWER")
            style.pill(self, style.NO_ANSWER)
            tkutil.tip(self, "%s\n%s" % (self.device, payload["error"]))
            return
        state = payload["state"]
        self.configure(text=self.labels.get(state) or state)
        style.pill(self, style.STATE_STYLE.get(state, style.STATE_STYLE["UNKNOWN"]))
        tkutil.tip(self, "%s\n%s" % (self.device, payload["status"]))

    def text(self):
        return self.cget("text")


class StatusText(tk.Label):
    """The Status text of a device (first lines; the full text is in the tooltip)."""

    def __init__(self, parent, device, scope):
        tk.Label.__init__(self, parent, text="", foreground=style.MUTED, background=style.bg_of(parent),
                          font=style.font("plain"), anchor="w", justify="left", wraplength=440)
        scope.watch_state(device, self.on_state)

    def on_state(self, payload):
        text = payload["status"] if payload["ok"] else payload["error"]
        text = " ".join(str(text).split())
        self.configure(text=text if len(text) <= 90 else text[:87] + "...")
        tkutil.tip(self, str(payload.get("status") or payload.get("error")))


class ValueField(tk.Label):
    """One attribute value. `unit_label` (optional) receives the unit.
    The last payload is kept in `self.payload` for the "Set" dialogs."""

    def __init__(self, parent, device, attribute, scope, kind="number", unit_label=None, width=VALUE_CHARS):
        tk.Label.__init__(self, parent, text="-----", width=width, anchor="e", font=style.font("mono"),
                          relief="solid", borderwidth=1, padx=4, background="#e5e7eb", foreground=style.TEXT)
        self.device, self.attribute, self.kind = device, attribute, kind
        self.unit_label, self.payload = unit_label, None
        self.chars = width
        scope.watch_attribute(device, attribute, self.on_value)

    def text(self):
        return self.cget("text")

    def _fit(self, text):
        """Shorten a text that does not fit in the box (the whole value is in the tooltip)."""
        room = max(4, self.chars - 1)
        return text if len(text) <= room else text[:room - 3] + "..."

    def _paint(self, background, foreground=style.TEXT, bold=False):
        self.configure(background=background, foreground=foreground,
                       font=style.font("monoBold" if bold else "mono"))

    def on_value(self, payload):
        self.payload = payload
        if not payload["ok"]:
            self.configure(text="-----")
            self._paint("#e5e7eb")
            tkutil.tip(self, "%s/%s\n%s" % (self.device, self.attribute, payload["error"]))
            return
        if self.kind == "bool":
            on = bool(payload.get("value"))
            self.configure(text="TRUE" if on else "FALSE")
            self._paint("#dcfce7" if on else "#f1f5f9")
        else:
            text = format_value(payload)
            self.configure(text=self._fit(text))
            self._paint(style.QUALITY_BG.get(payload.get("quality", "VALID"), "#f8fafc"))
        if self.unit_label is not None:
            self.unit_label.configure(text=str(payload.get("unit") or ""))
        tkutil.tip(self, "%s/%s = %s %s" % (self.device, self.attribute, format_value(payload),
                                            payload.get("unit") or ""))


class PressureField(ValueField):
    """A pressure with the colours of config/vacuum.json: green / yellow / red (grey: no value)."""

    def __init__(self, parent, device, attribute, scope, equipment_type="", unit_label=None, width=VALUE_CHARS):
        self.equipment_type = equipment_type
        self.level = "unknown"
        ValueField.__init__(self, parent, device, attribute, scope, "number", unit_label, width)

    def on_value(self, payload):
        from config import vacuum
        ValueField.on_value(self, payload)
        self.level = vacuum.level(payload.get("value") if payload.get("ok") else None, self.device,
                                  self.equipment_type, payload.get("quality", "VALID"))
        background, text = style.LEVEL_STYLE[self.level]
        self._paint(background, text, bold=True)
        if payload.get("ok"):
            value = payload.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                self.configure(text="%.2e" % value)
            tkutil.tip(self, "%s/%s = %s %s\n%s: %s" % (self.device, self.attribute, self.cget("text"),
                                                        payload.get("unit") or "", self.level.upper(),
                                                        vacuum.describe(self.device, self.equipment_type)))
