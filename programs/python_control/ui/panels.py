# -*- coding: utf-8 -*-
"""
Panels placed inside a group page:

ExclusiveBar       choose which option of an exclusive group is in use (HU60 / HU256)
PresetPanel        one-key "Go to" positions of config/presets.json, each with its "Edit" button
InstructionPanel   homing instructions copied from the COOX screens (config/homing.json)
HomingPanel        one-key homing that follows those instructions, with its "Edit" button

edit_values()      the small window of the "Edit" buttons: one number per line, saved in the configuration file
"""
import time

from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPushButton, QRadioButton, QVBoxLayout)

from tango_access.gateway import ReadOnlyError
from widgets.device_card import label
from widgets.indicators import ValueField
from widgets.device_table import VALUE_WIDTH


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
            field.setFixedWidth(VALUE_WIDTH)                  # same width as every read value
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

    def _configuration(self):
        """(device, attribute, command, {option: argument}) of the beamline energy configuration, or None."""
        group = self.interlock.groups[self.group_id]
        info, command = group.get("info"), group.get("change_command")
        if not (info and command):
            return None
        arguments = {k: v for k, v in (group.get("change_arguments") or {}).items() if not k.startswith("_")}
        return info["device"], info["attribute"], command, arguments

    def _announce(self, option):
        spec = self._configuration()
        if spec is None:
            return "\n\nThe selection itself sends nothing to the beamline."
        device, _, command, arguments = spec
        if arguments.get(option) is None:
            return ("\n\nThe beamline energy configuration is NOT changed: the argument of %s/%s for %s is not "
                    "known yet (config/layout.json, change_arguments)." % (device, command, option))
        return ("\n\nIf the beamline energy configuration is not %s yet, %s/%s(%s) is sent to change it." %
                (option, device, command, arguments[option]))

    def _command_description(self, device, command):
        """The Tango description of the command's argument (the numbers of the configurations), or ""."""
        try:
            infos = self.ctx.gateway.backend.command_infos(device)
        except Exception:
            return ""
        for info in infos.values():
            if str(info.get("name", "")).lower() == command.lower():
                return info.get("in_desc", "")
        return ""

    def _change_configuration(self, option):
        """Selecting the undulator in use also switches the beamline energy configuration: send
        ChangeConfiguration(<argument of the option>) when currentConfiguration is not the option yet, then read
        it back. The DevShort argument of each option is in config/layout.json (change_arguments)."""
        spec = self._configuration()
        if spec is None or not option:
            return
        device, attribute, command, arguments = spec
        gateway = self.ctx.gateway
        title = "Beamline energy configuration"
        def read():
            value = gateway.read_attribute(device, attribute)
            return str(value.get("value") if isinstance(value, dict) else value)
        try:
            now = read()
        except Exception:
            now = None
        if now is not None and option.lower() in now.lower():
            self._undulator_note(option, now)
            return
        argument = arguments.get(option)
        if argument is None:
            desc = self._command_description(device, command)
            QMessageBox.warning(self, title, "The undulator in use is %s, but the beamline energy configuration is "
                                "'%s' and was NOT changed: the argument of %s/%s for %s is not known yet.\n\n"
                                "%sSet it in config/layout.json (exclusive / undulator / change_arguments), or change "
                                "the configuration in the COOX / ATK panel." % (
                                    option, now if now is not None else "unreadable", device, command, option,
                                    ("Tango description of the argument: %s\n\n" % desc) if desc else ""))
            return
        try:
            gateway.command(device, command, argument)
            after, end = read(), time.time() + 5.0      # the device takes a moment to switch
            while option.lower() not in after.lower() and time.time() < end:
                time.sleep(0.3)
                after = read()
        except ReadOnlyError as exc:
            QMessageBox.warning(self, title, "%s\n\nThe undulator in use is selected, but the configuration was "
                                "NOT changed." % exc)
            return
        except Exception as exc:
            QMessageBox.warning(self, title, "%s/%s(%s) failed: %s\n\nThe undulator in use is selected, but the "
                                "configuration was NOT changed." % (device, command, argument, exc))
            return
        if option.lower() not in after.lower():
            QMessageBox.warning(self, title, "%s(%s) was sent, but %s is '%s' (it may need a few seconds). Check it "
                                "in the field above." % (command, argument, attribute, after))
            return
        self._undulator_note(option, after)

    def _undulator_note(self, option, configuration):
        """The configuration is switched by the beamline; the undulator itself by the control room: when its device
        is not ready (DISABLE: 'Undulator Locked by the Control Room'), say so."""
        name = (self.interlock.groups[self.group_id].get("undulator_devices") or {}).get(option)
        if not name:
            return
        try:
            state, status = self.ctx.gateway.read_state(name)
        except Exception:                               # noqa: BLE001 (not read: nothing to say)
            return
        if str(state).upper() in ("ON", "STANDBY", "MOVING", "RUNNING"):
            return
        lines = [l.strip(" -") for l in str(status).splitlines() if l.strip(" -") and "WARNING" not in l]
        QMessageBox.information(self, "Beamline energy configuration",
                                "The beamline energy configuration is now '%s'.\n\nThe undulator itself is operated "
                                "by the control room: %s is %s%s.\nCall the control room to give you %s." % (
                                    configuration, name, state, (" (%s)" % "; ".join(lines[-2:])) if lines else "",
                                    option))

    def _choose(self, option):
        current = self.interlock.selected(self.group_id)
        if option == current:
            return
        text = ("Show %s as the undulator in use?\n\nThis program will then show the functions of %s only and "
                "refuse commands and set-points for the other one.%s" % (option, option, self._announce(option))
                ) if option else "Select none? No undulator function will be shown."
        if option:
            text += ("\n\nReminder: the undulator is not controlled by the beamline. Changing the undulator "
                     "in use is done by the control room.")
        if QMessageBox.question(self, "Undulator in use", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.interlock.select(self.group_id, option)
            self._show()
            self._change_configuration(option)
            if self.on_change is not None:
                self.on_change()
            return
        self._show()


class _Bridge(QObject):
    changed = pyqtSignal(object)


def staff_gate(ctx, parent, title):
    """The "Edit" buttons change configuration files: beamline staff only (same question / password as Staff
    mode). True when allowed."""
    gate = getattr(ctx, "_staff_gate", None)
    return True if gate is None else gate(parent, title, "it changes the values in the configuration file "
                                                         "that the one-key buttons use.")


def edit_values(parent, title, intro, rows):
    """rows: [(key, label, value, hint)]. Returns {key: float} of the values changed, {} when nothing changed,
    None when cancelled. A field that is not a number is refused (the window stays open)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    text = QLabel(intro)
    text.setWordWrap(True)
    layout.addWidget(text)
    grid = QGridLayout()
    fields = {}
    for number, (key, name, value, hint) in enumerate(rows):
        grid.addWidget(QLabel(name), number, 0)
        field = QLineEdit("" if value is None else _fmt(value))
        field.setFixedWidth(VALUE_WIDTH)
        field.setAlignment(Qt.AlignRight)
        fields[key] = (field, value)
        grid.addWidget(field, number, 1)
        if hint:
            grid.addWidget(label(hint, "muted"), number, 2)
    layout.addLayout(grid)
    error = QLabel("")
    error.setStyleSheet("color:#b91c1c;")
    layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    layout.addWidget(buttons)
    result = {}

    def accept():
        result.clear()
        for key, (field, old) in fields.items():
            try:
                value = float(field.text().strip().replace(",", "."))
            except ValueError:
                error.setText("'%s' is not a number." % field.text())
                return
            if old is None or abs(value - float(old)) > 1e-12:
                result[key] = value
        dialog.accept()
    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    if dialog.exec_() != QDialog.Accepted:
        return None
    return dict(result)


class PresetPanel(QFrame):
    def __init__(self, group_id, ctx, scope, show_stop=True, parent=None):
        super(PresetPanel, self).__init__(parent)
        self.setObjectName("card")
        self.group_id, self.ctx, self.scope, self.manager = group_id, ctx, scope, ctx.presets
        group = next(g for g in self.manager.describe() if g["id"] == group_id)
        self.group = group
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 8)
        outer.setSpacing(4)
        outer.addWidget(label(group["title"], "sectionTitle",
                              "One key: the axes move one at a time, in the order %s, after a confirmation that lists "
                              "every move; an axis that is DISABLE (cooling) is waited for, not a reason to stop. 'Edit' "
                              "(staff) changes the values of a line.  (from %s)" % (" > ".join(group["order"]),
                                                                                  group["source"])))
        if group["warning"]:
            warn = QLabel(group["warning"])
            warn.setObjectName("warn")
            outer.addWidget(warn)
        if not group["order_verified"]:
            note = QLabel("Order of the moves not verified on the beamline: as set in config/presets.json.")
            note.setObjectName("note")
            note.setWordWrap(True)
            outer.addWidget(note)

        axes = [a for a in group["axes"] if not group["axes"][a].get("hidden")]    # hidden: moved, not shown
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(3)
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
            field.setFixedWidth(VALUE_WIDTH)                # as every read value box of the panels
            self.fields[axis] = field
            grid.addWidget(field, 1, column)
        row, section = 2, None
        self.go_buttons = []
        self.cells = {}                                 # (preset id, axis) -> the target shown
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
                self.cells[(preset["id"], axis)] = cell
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
                edit = QPushButton("Edit")
                edit.setObjectName("command")
                edit.setToolTip("Staff: change the target values of '%s' (saved in config/presets.json; nothing "
                                "moves)%s" % (preset["label"], "\nValues: " + preset["values_source"]
                                              if preset["values_source"] else ""))
                edit.clicked.connect(lambda _=False, p=preset: self._edit(p))
                grid.addWidget(edit, row, len(axes) + 2)
            if preset["note"]:
                note = label("note", "muted", preset["note"])      # the text is in the tooltip (keeps the panel narrow)
                grid.addWidget(note, row, len(axes) + 3)
            row += 1
        grid.setColumnStretch(len(axes) + 3, 1)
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
                self.status.setText("%s  [%s, step %d of %d]%s" % (
                    status["message"], status["label"], status["step"], status["steps"],
                    ("   WAITING: %s" % status["waiting"]) if status.get("waiting") else ""))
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
        lines.append("An axis that is DISABLE (cooling after a move) is waited for; one that is OFF is switched on.")
        lines.append("")
        if not plan["verified"]:
            lines += ["VALUES NOT VERIFIED ON THE BEAMLINE (%s)." % (plan["values_source"] or
                                                                   "text of the COOX screen"), ""]
        if not plan["order_verified"]:
            lines += ["ORDER OF THE MOVES NOT VERIFIED: as set in config/presets.json.", ""]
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

    def _edit(self, preset):
        """Staff: new target values for this line, saved in config/presets.json (nothing moves)."""
        if self.manager.is_busy():
            QMessageBox.information(self, "Edit", "A one-key position is running: change the values when it has "
                                                  "finished.")
            return
        if not staff_gate(self.ctx, self, "Edit: %s" % preset["label"]):
            return
        axes = self.group["axes"]
        rows = [(axis, "%s%s" % (axis, " (%s)" % axes[axis]["unit"] if axes[axis].get("unit") else ""),
                 preset["targets"].get(axis), "%s/%s" % (axes[axis]["device"], axes[axis]["attribute"]))
                for axis in self.group["order"] if axis in preset["targets"] and not axes[axis].get("hidden")]
        changed = edit_values(self, "Edit: %s" % preset["label"],
                              "Target values of '%s'. Saved in config/presets.json when you press Save; the order "
                              "of the moves (%s) does not change. Nothing moves now. The line is marked 'not "
                              "verified' again." % (preset["label"], " > ".join(self.group["order"])), rows)
        if not changed:
            return
        try:
            self.manager.save_targets(self.group_id, preset["id"], changed)
        except Exception as exc:                        # noqa: BLE001
            QMessageBox.warning(self, "Edit", "Not saved: %s" % exc)
            return
        self.status.setText("%s: new values saved in config/presets.json (%s)." % (
            preset["label"], ", ".join("%s %s" % (a, _fmt(v)) for a, v in changed.items())))
        self.group = next(g for g in self.manager.describe() if g["id"] == self.group_id)
        for p in self.group["presets"]:
            if p["id"] == preset["id"]:
                preset.update(p)
        for axis, value in preset["targets"].items():
            if (preset["id"], axis) in self.cells:
                self.cells[(preset["id"], axis)].setText(_fmt(value))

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
        if procedure.get("auto"):
            text = ("One-key homing: below these instructions. It follows THESE texts, not the COOX sequence %s "
                    "(older; the differences are listed there)." % ", ".join(
                        s["name"] for s in procedure.get("sequences", [])) if procedure.get("sequences") else
                    "One-key homing: below these instructions. It follows these texts (COOX had no sequence).")
        elif procedure.get("sequences"):
            names = ", ".join("%s (%s)" % (s["name"], s["label"]) for s in procedure["sequences"])
            text = ("COOX had a one-button homing here (%s), but there is no written procedure, so this program has "
                    "no one-key homing for it (owner, 2026-12-02). The expert commands (InitializeReferencePosition, "
                    "Forward, Backward...) are in the ATK panel of each motor." % names)
        else:
            text = ""
        if text:
            note = QLabel(text)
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
        if procedure.get("sequence_differences") and not procedure.get("auto"):
            layout.addWidget(label("The COOX sequence", "cardTitle"))
            for line in procedure["sequence_differences"]:
                item = label(line, "muted")
                item.setWordWrap(True)
                layout.addWidget(item)
        layout.addStretch(1)


class HomingPanel(QFrame):
    """One-key homing of one procedure (config/homing.json "auto"): a Start and an Edit button per variant
    (M1: the motor configuration x the angle), the steps, the differences with the COOX sequence, the log."""

    def __init__(self, procedure_id, ctx, scope, parent=None):
        super(HomingPanel, self).__init__(parent)
        self.setObjectName("card")
        self.procedure_id, self.ctx, self.scope, self.manager = procedure_id, ctx, scope, ctx.homing_runner
        procedure, auto = self.manager.auto(procedure_id)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 12)
        outer.setSpacing(8)
        outer.addWidget(label("One-key homing (follows the instructions above)", "sectionTitle",
                              "Steps one after the other; an axis that is DISABLE (cooling) is waited for, one that is "
                              "OFF is switched on. A value read after a reference that differs from the text is a "
                              "WARNING in the log. Start asks for a confirmation that lists every step. Edit (staff) "
                              "changes the numbers in config/homing.json.  (from %s)" % auto.get("source", "")))
        if auto.get("warning"):
            warn = QLabel(auto["warning"])
            warn.setObjectName("warn")
            warn.setWordWrap(True)
            outer.addWidget(warn)
        if not auto.get("verified"):
            note = QLabel("Not yet run on the beamline from this program: watch the first run.")
            note.setObjectName("note")
            outer.addWidget(note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        for row, variant in enumerate(auto["variants"]):
            grid.addWidget(label(variant["label"], "rowName", "\n".join(
                "%d. %s" % (n, s["text"]) for n, s in enumerate(variant["steps"], 1))), row, 0)
            start = QPushButton("Start homing")
            start.setObjectName("go")
            start.clicked.connect(lambda _=False, v=variant: self._start(v))
            first = auto["axes"][next(a for s in variant["steps"] for a in (s.get("axes") or [s.get("axis")]) if a)]
            scope.register_control(start, "Homing: %s (asks for confirmation)" % variant["label"], first["device"])
            grid.addWidget(start, row, 1)
            edit = QPushButton("Edit")
            edit.setObjectName("command")
            edit.setToolTip("Staff: change the numbers of '%s' (saved in config/homing.json; nothing moves)"
                            % variant["label"])
            edit.clicked.connect(lambda _=False, v=variant: self._edit(v))
            grid.addWidget(edit, row, 2)
        grid.setColumnStretch(0, 1)
        outer.addLayout(grid)
        if procedure.get("sequence_differences"):
            outer.addWidget(label("Differences with the COOX sequence (the text above is used)", "cardTitle"))
            for line in procedure["sequence_differences"]:
                item = label(line, "muted")
                item.setWordWrap(True)
                outer.addWidget(item)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        outer.addWidget(self.status)

        self.bridge = _Bridge()
        self.bridge.changed.connect(self._update)
        self._listener = self.bridge.changed.emit
        self.manager.listen(self._listener)
        scope.on_release(lambda: self.manager.unlisten(self._listener))
        self._update(self.manager.status())

    def _update(self, status):
        try:
            if status["group"] == self.procedure_id and status["message"]:
                self.status.setText("%s  [%s, step %d of %d]%s" % (
                    status["message"], status["label"], status["step"], status["steps"],
                    ("   WAITING: %s" % status["waiting"]) if status.get("waiting") else ""))
                self.status.setStyleSheet("color:#b91c1c; font-weight:600;" if status["state"] == "error" else "")
                self.status.setToolTip("\n".join(status["log"][-40:]))
            if status["state"] != "running":
                self.scope.poller.refresh_now()
        except RuntimeError:
            self.manager.unlisten(self._listener)

    def _start(self, variant):
        if self.ctx.gateway.read_only:
            QMessageBox.information(self, "Read-only mode", "Read-only mode is on.\nNothing was sent.")
            return
        try:
            plan = self.manager.plan(self.procedure_id, variant["id"])
        except Exception as exc:                        # noqa: BLE001
            QMessageBox.warning(self, "Homing", str(exc))
            return
        ask = plan.get("ask")
        if ask:
            box = QMessageBox(QMessageBox.Warning, ask["title"], ask["text"], QMessageBox.NoButton, self)
            yes = box.addButton(ask.get("yes", "Yes"), QMessageBox.YesRole)
            no = box.addButton(ask.get("no", "Cancel"), QMessageBox.NoRole)
            box.setDefaultButton(no)
            box.exec_()
            if box.clickedButton() is not yes:
                self.status.setText("Cancelled (the question was not confirmed). Nothing was sent.")
                return
        lines = ["HOMING  %s: %s" % (plan["title"], plan["label"]), "(from %s)" % plan["source"], ""]
        if plan["warning"]:
            lines += ["WARNING: %s" % plan["warning"], ""]
        lines.append("The steps, one after the other:")
        for step in plan["steps"]:
            now = "" if step.get("current") is None else "   (now %s)" % _fmt(step["current"])
            lines.append("  %2d.  %s%s" % (step["number"], step["what"], now))
        lines += ["", "DISABLE axes are waited for, OFF axes switched on. Homing changes the reference of the motors.",
                  "", "Start the homing?  Nothing is sent unless you answer Yes."]
        box = QMessageBox(QMessageBox.Warning, "Confirm homing", "\n".join(lines), QMessageBox.Yes | QMessageBox.No,
                          self)
        box.setDefaultButton(QMessageBox.No)
        box.setStyleSheet('QLabel { font-family: "Consolas", "Courier New"; }')
        if box.exec_() != QMessageBox.Yes:
            return
        try:
            self.manager.start(self.procedure_id, variant["id"])
        except ReadOnlyError as exc:
            QMessageBox.information(self, "Not started", str(exc))
        except Exception as exc:                        # noqa: BLE001
            QMessageBox.warning(self, "Not started", str(exc))

    def _edit(self, variant):
        if self.manager.is_busy():
            QMessageBox.information(self, "Edit", "A homing is running: change the values when it has finished.")
            return
        if not staff_gate(self.ctx, self, "Edit homing: %s" % variant["label"]):
            return
        rows = [(index, "step %d  %s" % (index + 1, {"target": "target", "value": "DefinePosition", "expect":
                                                       "expected"}[key]), value, what)
                for index, key, value, what in self.manager.editable(self.procedure_id, variant["id"])]
        changed = edit_values(self, "Edit homing: %s" % variant["label"],
                              "The numbers of this one-key homing, saved in config/homing.json when you press Save. "
                              "Nothing moves now. The order of the steps does not change.", rows)
        if not changed:
            return
        try:
            done = self.manager.save_values(self.procedure_id, variant["id"], changed)
        except Exception as exc:                        # noqa: BLE001
            QMessageBox.warning(self, "Edit", "Not saved: %s" % exc)
            return
        self.status.setText("Saved in config/homing.json: %s" % "; ".join(done))
