# -*- coding: utf-8 -*-
"""Widgets that ACT on the beamline: commands and set-points.
All of them are registered with the Scope, which disables them in read-only
mode; the Gateway refuses the action anyway if one slips through.

Every button that stops something (Stop, StopAll, Abort, EndRecording) is
drawn larger and red (style "stop")."""
import time

from PyQt5.QtWidgets import QHBoxLayout, QInputDialog, QLineEdit, QMessageBox, QPushButton, QWidget

STOP_WORDS = ("stop", "abort", "endrecording")


def is_stop(name):
    return str(name).lower().startswith(STOP_WORDS)


class CommandButton(QPushButton):
    """Sends one Tango command, after a confirmation (a stop command is sent at once)."""

    def __init__(self, device, command, scope, parent=None):
        super(CommandButton, self).__init__(command["label"], parent)
        self.device, self.command, self.scope = device, command, scope
        self.stop = is_stop(command["name"])
        self.setObjectName("stop" if self.stop else "command")
        if self.stop:
            self.setText(command["label"].upper())
        self.clicked.connect(self.run)
        scope.register_control(self, "%s  ->  command %s" % (device, command["name"]), device)

    def run(self):
        argument = None
        if self.command.get("argument"):
            text, ok = QInputDialog.getText(self, "Command argument", "%s / %s" % (self.device, self.command["name"]))
            if not ok:
                return
            argument = _number_or_text(text)
        self.scope.run_command(self, self.device, self.command["name"], argument, self.command.get("confirm"),
                               ask=not self.stop)


class StopButton(QPushButton):
    """THE red STOP of a group: one per group. Sent at once, without confirmation, to every
    target of the group.  spec: {"label", "targets": [[device, command], ...]}
    (also accepted: {"device", "command"}).  before: called first (ends a running one-key position)."""

    def __init__(self, spec, devices, scope, before=None, parent=None):
        super(StopButton, self).__init__(spec.get("label", "STOP"), parent)
        self.spec, self.scope, self.before = spec, scope, before
        self.setObjectName("stop")
        self.clicked.connect(self.run)
        scope.register_control(self, "STOP (no confirmation):\n" + "\n".join("%s / %s" % t for t in self.targets()))

    def targets(self):
        if self.spec.get("targets"):
            return [tuple(t) for t in self.spec["targets"]]
        return [(self.spec["device"], self.spec["command"])]

    def run(self):
        if self.before is not None:
            self.before()
        if self.scope.gateway.read_only:
            QMessageBox.information(self, "Read-only mode", "Read-only mode is on.\nThe stop was NOT sent.")
            return
        failed = [("%s/%s" % (device, command)) for device, command in self.targets()
                  if not self.scope.run_command(self, device, command, ask=False, show_errors=False)]
        if failed:
            QMessageBox.warning(self, "Stop", "The stop command failed for:\n%s\n\nDetails: logs/actions.log"
                                % "\n".join(failed))
        else:
            self.scope.status("Stop sent: %s" % ", ".join("%s/%s" % t for t in self.targets()))


class SetButton(QPushButton):
    """Changes the set-point of an attribute. `field` is the ValueField that shows it."""

    def __init__(self, field, scope, confirm=None, parent=None):
        super(SetButton, self).__init__("Go", parent)
        self.field, self.scope, self.confirm = field, scope, confirm
        self.setFixedWidth(44)
        self.clicked.connect(self.edit)
        scope.register_control(self, "%s/%s  ->  write a new value (asks for confirmation)" % (
            field.device, field.attribute), field.device)

    def edit(self):
        payload = self.field.payload or {}
        current = payload.get("w_value")
        if current is None:
            current = payload.get("value")
        title = "%s/%s" % (self.field.device, self.field.attribute)
        if self.field.kind == "bool":
            value = not bool(current)
        elif self.field.kind == "string" or isinstance(current, str):
            value, ok = QInputDialog.getText(self, "New value", title, text=str(current or ""))
            if not ok:
                return
        else:
            try:
                start = float(current or 0.0)
            except (TypeError, ValueError):
                start = 0.0
            value, ok = QInputDialog.getDouble(self, "New value", title, start, -1e12, 1e12, 6)
            if not ok:
                return
        shown = None if not payload.get("ok") else (payload.get("value") if payload.get("value") is not None
                                                    else current)
        self.scope.write(self, self.field.device, self.field.attribute, value, self.confirm,
                         current=shown, unit=payload.get("unit") or "")


class SetEntry(QWidget):
    """A set-point: an input field and its Go button, placed beside the read-only value.
    Type the new value, then Go (or Enter): the confirmation box shows current -> new, and
    nothing is sent before "Yes". The typed value stays in the field afterwards (sent or not), so
    the last value asked for is always visible; its tooltip says whether and when it was sent.
    `field` is the ValueField that shows the read value."""

    def __init__(self, field, scope, confirm=None, parent=None):
        super(SetEntry, self).__init__(parent)
        self.field, self.scope, self.confirm = field, scope, confirm
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("new value")
        self.edit.setFixedWidth(92 if field.kind != "string" else 130)
        self.edit.setFixedHeight(24)
        self.edit.returnPressed.connect(self.send)
        self.button = QPushButton("Go")
        self.button.setFixedWidth(40)
        self.button.clicked.connect(self.send)
        row.addWidget(self.edit)
        row.addWidget(self.button)
        text = "%s/%s  ->  type a new value, then Go (asks for confirmation)" % (field.device, field.attribute)
        scope.register_control(self.edit, text, field.device)
        scope.register_control(self.button, text, field.device)

    def send(self):
        text = self.edit.text().strip()
        if not text:
            self.edit.setFocus()
            return
        payload = self.field.payload or {}
        if self.field.kind == "string":
            value = text
        else:
            try:
                value = float(text.replace(",", "."))
            except ValueError:
                QMessageBox.warning(self, "New value", "'%s' is not a number." % text)
                return
            if getattr(self.field, "integer", False):   # e.g. the detector window: whole numbers only
                if value != int(value):
                    QMessageBox.warning(self, "New value", "'%s' is not a whole number." % text)
                    return
                value = int(value)
        shown = payload.get("value") if payload.get("ok") else None
        sent = self.scope.write(self, self.field.device, self.field.attribute, value, self.confirm,
                                current=shown, unit=payload.get("unit") or "")
        if sent:                                        # kept in the field: the last value asked for
            self.edit.setToolTip("Last value sent: %s (%s)" % (text, time.strftime("%H:%M:%S")))
            self.edit.selectAll()


def set_control(field, scope, confirm=None):
    """The control that changes a set-point: input field + Go, or a toggle button for a boolean."""
    return SetButton(field, scope, confirm) if field.kind == "bool" else SetEntry(field, scope, confirm)


class AtkButton(QPushButton):
    """Opens the ATKPanel of the device (the standard Tango panel), as the COOX "Atk" buttons.
    Read-only mode or an exclusive lock -> the panel is opened read-only (see runtime/atk.py)."""

    def __init__(self, device, scope, parent=None):
        super(AtkButton, self).__init__("ATK", parent)
        self.device, self.scope = device, scope
        self.setFixedWidth(44)
        self.setObjectName("atk")
        real = scope.gateway.backend.name == "tango"
        self.setEnabled(real)
        self.setToolTip(("Open the ATKPanel of %s.\nRead-only mode or a locked device: opened read-only.\n"
                         "Otherwise full control: what is done in ATKPanel is outside this program's "
                         "confirmations and log." % device) if real else
                        "ATKPanel of %s.\nIt needs the real Tango system (this is the simulation)." % device)
        self.clicked.connect(lambda: scope.open_atk(self, device))


def _number_or_text(text):
    try:
        return float(text) if any(c in text.lower() for c in ".e") else int(text)
    except ValueError:
        return text
