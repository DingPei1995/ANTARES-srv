# -*- coding: utf-8 -*-
"""
Panels placed inside a group page:

ExclusiveBar       choose which option of an exclusive group is in use (HU60 / HU256)
PresetPanel        one-key "Go to" positions of config/presets.json
InstructionPanel   homing instructions copied from the COOX screens (config/homing.json)
"""
from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                             QRadioButton, QVBoxLayout)

from tango_access.gateway import ReadOnlyError
from widgets.device_card import label
from widgets.indicators import ValueField


def _fmt(value):
    return "%g" % value if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


class ExclusiveBar(QFrame):
    def __init__(self, group_id, ctx, scope, on_change=None, parent=None):
        super(ExclusiveBar, self).__init__(parent)
        self.setObjectName("warnBox")
        self.setStyleSheet("#warnBox { background:#fffbeb; border:1px solid #fde68a; border-radius:8px; }")
        self.on_change = on_change
        self.group_id, self.ctx, self.interlock = group_id, ctx, ctx.gateway.interlock
        spec = self.interlock.groups[group_id]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(label(spec.get("title", group_id), "sectionTitle"))
        text = label(spec.get("description", ""), "muted")
        text.setWordWrap(True)
        layout.addWidget(text)
        row = QHBoxLayout()
        row.setSpacing(18)
        self.buttons = QButtonGroup(self)
        self.radios = {}
        for name in list(spec["options"]) + [None]:
            radio = QRadioButton(name or "None (nothing shown, both locked)")
            radio.setStyleSheet("font-weight:600;" if name else "")
            self.buttons.addButton(radio)
            self.radios[name] = radio
            radio.clicked.connect(lambda _=False, option=name: self._choose(option))
            row.addWidget(radio)
        row.addStretch(1)
        info = spec.get("info")
        if info:
            row.addWidget(label(info.get("label", info["attribute"]) + ":", "muted"))
            field = ValueField(info["device"], info["attribute"], scope, "string")
            field.setFixedWidth(120)                    # same width as every read value
            row.addWidget(field)
        layout.addLayout(row)
        self.state = label("", "muted")
        layout.addWidget(self.state)
        self._show()

    def _show(self):
        chosen = self.interlock.selected(self.group_id)
        self.radios[chosen].setChecked(True)
        others = [n for n in self.radios if n and n != chosen]
        self.state.setText("In use: %s. Only its functions are shown; commands and set-points to %s are refused "
                           "by this program." % (chosen, " and ".join(others)) if chosen else
                           "Nothing selected: no undulator function is shown.")

    def _choose(self, option):
        current = self.interlock.selected(self.group_id)
        if option == current:
            return
        text = ("Show %s as the undulator in use?\n\nThis program will then show the functions of %s only and "
                "refuse commands and set-points for the other one.\n\nThe selection itself sends nothing to the "
                "beamline." % (option, option)) if option else "Select none? No undulator function will be shown."
        if option:
            text += ("\n\nReminder: the undulator is not controlled by the beamline. Changing the undulator "
                     "in use is done by the control room.")
        if QMessageBox.question(self, "Undulator in use", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.interlock.select(self.group_id, option)
            self._show()
            if self.on_change is not None:
                self.on_change()
            return
        self._show()


class _Bridge(QObject):
    changed = pyqtSignal(object)


class PresetPanel(QFrame):
    def __init__(self, group_id, ctx, scope, show_stop=True, parent=None):
        super(PresetPanel, self).__init__(parent)
        self.setObjectName("card")
        self.group_id, self.ctx, self.scope, self.manager = group_id, ctx, scope, ctx.presets
        group = next(g for g in self.manager.describe() if g["id"] == group_id)
        self.group = group
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 12)
        outer.setSpacing(8)
        outer.addWidget(label(group["title"], "sectionTitle"))
        info = label("One key: the axes move one at a time, in the order %s, after a confirmation that lists "
                     "every move.  (from %s)" % (" > ".join(group["order"]), group["source"]), "muted")
        info.setWordWrap(True)
        outer.addWidget(info)
        if group["warning"]:
            warn = QLabel(group["warning"])
            warn.setObjectName("warn")
            outer.addWidget(warn)
        if not group["order_verified"]:
            note = QLabel("Not verified on the beamline: target values = text of the COOX screen; order of the "
                          "moves = as set in config/presets.json (the COOX sequence files are not available).")
            note.setObjectName("note")
            note.setWordWrap(True)
            outer.addWidget(note)

        axes = list(group["axes"])
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.addWidget(label("Position", "tableHead"), 0, 0)
        for column, axis in enumerate(axes, 1):
            unit = group["axes"][axis].get("unit", "")
            grid.addWidget(label("%s%s" % (axis, " (%s)" % unit if unit else ""), "tableHead",
                                 "%s/%s" % (group["axes"][axis]["device"], group["axes"][axis]["attribute"])),
                           0, column, Qt.AlignRight)
        grid.addWidget(label("Now", "rowName"), 1, 0)
        self.fields = {}
        for column, axis in enumerate(axes, 1):
            spec = group["axes"][axis]
            field = ValueField(spec["device"], spec["attribute"], scope)
            field.setFixedWidth(120)
            self.fields[axis] = field
            grid.addWidget(field, 1, column)
        row, section = 2, None
        self.go_buttons = []
        for preset in group["presets"]:
            if preset["section"] != section:
                section = preset["section"]
                grid.addWidget(label(section, "badge"), row, 0, 1, len(axes) + 2)
                row += 1
            name = label(preset["label"], "rowName", ("COOX sequence: %s\n" % preset["coox_sequence"]
                                                      if preset["coox_sequence"] else "") + preset["note"])
            grid.addWidget(name, row, 0)
            for column, axis in enumerate(axes, 1):
                target = preset["targets"].get(axis)
                cell = label("-" if target is None else _fmt(target), "mono")
                cell.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                grid.addWidget(cell, row, column)
            if preset["reference_only"]:
                grid.addWidget(label("reference only", "muted", "COOX had no one-key sequence for this line"),
                               row, len(axes) + 1)
            else:
                button = QPushButton("Go")
                button.setObjectName("go")
                button.clicked.connect(lambda _=False, p=preset: self._go(p))
                if preset["can_go"]:
                    first = group["axes"][next(iter(preset["targets"]))]["device"]
                    scope.register_control(button, "Go to: %s (asks for confirmation)" % preset["label"], first)
                    self.go_buttons.append(button)
                else:
                    button.setEnabled(False)
                    button.setToolTip(preset["note"] or "No target values in config/presets.json")
                grid.addWidget(button, row, len(axes) + 1)
            if preset["note"]:
                note = label("note", "muted", preset["note"])      # the text is in the tooltip (keeps the panel narrow)
                grid.addWidget(note, row, len(axes) + 2)
            row += 1
        grid.setColumnStretch(len(axes) + 2, 1)
        outer.addLayout(grid)

        foot = QHBoxLayout()
        self.stop = QPushButton("STOP")
        self.stop.setObjectName("stop")
        self.stop.setEnabled(True)
        self.stop.setToolTip("Stops the list of moves and sends the stop command of these axes")
        self.stop.clicked.connect(self._stop)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        foot.addWidget(self.stop)
        self.stop.setVisible(show_stop)             # hidden when the group already has its STOP (one per group)
        foot.addWidget(self.status, 1)
        outer.addLayout(foot)

        self.bridge = _Bridge()
        self.bridge.changed.connect(self._update)
        self._listener = self.bridge.changed.emit
        self.manager.listen(self._listener)
        scope.on_release(lambda: self.manager.unlisten(self._listener))
        self._update(self.manager.status())

    def _update(self, status):
        mine = status["group"] == self.group_id
        try:
            if mine and status["message"]:
                self.status.setText("%s  [%s, step %d of %d]" % (status["message"], status["label"],
                                                                 status["step"], status["steps"]))
                self.status.setStyleSheet("color:#b91c1c; font-weight:600;" if status["state"] == "error" else "")
            if status["state"] != "running":
                self.scope.poller.refresh_now()
        except RuntimeError:
            self.manager.unlisten(self._listener)

    def _go(self, preset):
        if self.ctx.gateway.read_only:
            QMessageBox.information(self, "Read-only mode", "Read-only mode is on.\nNothing was sent.")
            return
        ask = preset.get("ask")
        if ask:                                         # e.g. "is the manual valve open?" before the carroussel
            box = QMessageBox(QMessageBox.Warning, ask["title"], ask["text"], QMessageBox.NoButton, self)
            yes = box.addButton(ask.get("yes", "Yes"), QMessageBox.YesRole)
            no = box.addButton(ask.get("no", "Cancel"), QMessageBox.NoRole)
            box.setDefaultButton(no)
            box.exec_()
            if box.clickedButton() is not yes:
                self.status.setText("%s: cancelled (the question was not confirmed). Nothing was sent." % preset["label"])
                return
            self.ctx.gateway.log_action("PRESET question confirmed by the operator: %s | %s" % (
                preset["label"], ask["title"]))
        current = {}
        for axis, field in self.fields.items():
            payload = field.payload or {}
            if payload.get("ok") and isinstance(payload.get("value"), (int, float)):
                current[axis] = payload["value"]
        try:
            plan = self.manager.plan(self.group_id, preset["id"], current)
        except Exception as exc:
            QMessageBox.warning(self, "Preset", str(exc))
            return
        lines = [preset["label"], ""]
        if plan["warning"]:
            lines += ["WARNING:  %s" % plan["warning"], ""]
        lines.append("The axes will move ONE AT A TIME, in this order:")
        for number, step in enumerate(plan["steps"], 1):
            now = "unknown" if step["current"] is None else _fmt(step["current"])
            lines.append("  %d.  %-6s  %s  ->  %s %s%s" % (number, step["axis"], now, _fmt(step["target"]), step["unit"],
                                                            "    (already there, skipped)" if step["skip"] else ""))
        lines.append("")
        if not (plan["verified"] and plan["order_verified"]):
            lines += ["NOT VERIFIED ON THE BEAMLINE. Values: text of the COOX screen. Order: an assumption",
                      "(the COOX sequence %s could not be read)." % (plan["coox_sequence"] or "-"), ""]
        lines.append("Start these moves?  Nothing is sent unless you answer Yes.")
        box = QMessageBox(QMessageBox.Warning, "Confirm: %s" % preset["label"], "\n".join(lines),
                          QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No)
        box.setStyleSheet('QLabel { font-family: "Consolas", "Courier New"; }')
        if box.exec_() != QMessageBox.Yes:
            return
        try:
            self.manager.start(self.group_id, preset["id"])
        except ReadOnlyError as exc:
            QMessageBox.information(self, "Not started", str(exc))
        except Exception as exc:
            QMessageBox.warning(self, "Not started", str(exc))

    def _stop(self):
        """Always usable: ends the list of moves and sends the stop command of these axes (StopAll)."""
        if self.ctx.gateway.read_only:
            self.manager.abort()
            QMessageBox.information(self, "Read-only mode", "Read-only mode is on.\nThe stop was NOT sent.")
            return
        self.manager.stop(force=True)


class InstructionPanel(QFrame):
    def __init__(self, procedure, parent=None):
        super(InstructionPanel, self).__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(label("Instructions (copied from COOX)", "sectionTitle"))
        if procedure.get("sequences"):
            names = ", ".join("%s (%s)" % (s["name"], s["label"]) for s in procedure["sequences"])
            params = [p for s in procedure["sequences"] for p in s.get("parameters", [])]
            note = QLabel("COOX had a one-button automatic homing here: %s%s.\nIt is NOT available in this program: "
                          "it was a Passerelle sequence and its file is not in the project, so its steps are "
                          "unknown. Use the manual procedure below. The expert commands it mentions "
                          "(InitializeReferencePosition, DefinePosition, Forward, Backward...) are in the ATK panel "
                          "of each motor (ATK button)." % (names, "; parameter: " + ", ".join(params) if params else ""))
            note.setObjectName("note")
            note.setWordWrap(True)
            layout.addWidget(note)
        if procedure.get("note"):
            layout.addWidget(label(procedure["note"], "muted"))
        for block in procedure.get("instructions", []):
            layout.addWidget(label(block["title"], "cardTitle", "COOX screen %s" % block["source"]))
            text = QLabel(block["text"])
            text.setObjectName("mono")
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            text.setWordWrap(True)
            layout.addWidget(text)
            layout.addWidget(label("source: COOX screen %s" % block["source"], "device"))
        layout.addStretch(1)
