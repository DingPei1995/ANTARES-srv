# -*- coding: utf-8 -*-
"""Widgets that ACT on the beamline: commands and set-points (srv12 version: Tk).
All of them are registered with the Scope, which disables them in read-only
mode; the Gateway refuses the action anyway if one slips through.

Every button that stops something (Stop, StopAll, Abort, EndRecording) is
drawn larger and red (style "stop")."""
import tkinter as tk

from . import style, tkutil

STOP_WORDS = ("stop", "abort", "endrecording")


def is_stop(name):
    return str(name).lower().startswith(STOP_WORDS)


class CommandButton(tk.Button):
    """Sends one Tango command, after a confirmation (a stop command is sent at once)."""

    def __init__(self, parent, device, command, scope):
        self.device, self.command, self.scope = device, command, scope
        self.stop = is_stop(command["name"])
        spec = style.BUTTONS["stop" if self.stop else "command"]
        tk.Button.__init__(self, parent, text=command["label"].upper() if self.stop else command["label"],
                           command=self.run)
        _dress(self, "stop" if self.stop else "command", spec)
        scope.register_control(self, "%s  ->  command %s" % (device, command["name"]), device)

    def run(self):
        argument = None
        if self.command.get("argument"):
            text = tkutil.ask_text(self, "Command argument", "%s / %s" % (self.device, self.command["name"]))
            if text is None:
                return
            argument = _number_or_text(text)
        self.scope.run_command(self, self.device, self.command["name"], argument, self.command.get("confirm"),
                               ask=not self.stop)


class StopButton(tk.Button):
    """THE red STOP of a group: one per group. Sent at once, without confirmation, to every
    target of the group.  spec: {"label", "targets": [[device, command], ...]}
    (also accepted: {"device", "command"}).  before: called first (ends a running one-key position)."""

    def __init__(self, parent, spec, devices, scope, before=None):
        self.spec, self.scope, self.before = spec, scope, before
        tk.Button.__init__(self, parent, text=spec.get("label", "STOP"), command=self.run)
        _dress(self, "stop", style.BUTTONS["stop"])
        scope.register_control(self, "STOP (no confirmation):\n" + "\n".join("%s / %s" % t for t in self.targets()))

    def targets(self):
        if self.spec.get("targets"):
            return [tuple(t) for t in self.spec["targets"]]
        return [(self.spec["device"], self.spec["command"])]

    def run(self):
        if self.before is not None:
            self.before()
        if self.scope.gateway.read_only:
            tkutil.info(self, "Read-only mode", "Read-only mode is on.\nThe stop was NOT sent.")
            return
        failed = [("%s/%s" % (device, command)) for device, command in self.targets()
                  if not self.scope.run_command(self, device, command, ask=False, show_errors=False)]
        if failed:
            tkutil.warning(self, "Stop", "The stop command failed for:\n%s\n\nDetails: logs/actions.log"
                           % "\n".join(failed))
        else:
            self.scope.status("Stop sent: %s" % ", ".join("%s/%s" % t for t in self.targets()))


class SetButton(tk.Button):
    """Changes the set-point of an attribute (a boolean: toggles it). `field` is the ValueField."""

    def __init__(self, parent, field, scope, confirm=None):
        self.field, self.scope, self.confirm = field, scope, confirm
        tk.Button.__init__(self, parent, text="Set", command=self.edit, width=4)
        _dress(self, "plain", style.BUTTONS["plain"])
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
            value = tkutil.ask_text(self, "New value", title, initial=str(current or ""))
            if value is None:
                return
        else:
            try:
                start = float(current or 0.0)
            except (TypeError, ValueError):
                start = 0.0
            value = tkutil.ask_float(self, "New value", title, start)
            if value is None:
                return
        shown = None if not payload.get("ok") else (payload.get("value") if payload.get("value") is not None
                                                    else current)
        self.scope.write(self, self.field.device, self.field.attribute, value, self.confirm,
                         current=shown, unit=payload.get("unit") or "")


class SetEntry(tk.Frame):
    """A set-point: an input field and its Set button, placed beside the read-only value.
    Type the new value, then Set (or Enter): the confirmation box shows current -> new, and
    nothing is sent before "Yes". `field` is the ValueField that shows the read value."""

    def __init__(self, parent, field, scope, confirm=None):
        tk.Frame.__init__(self, parent, background=style.bg_of(parent))
        self.field, self.scope, self.confirm = field, scope, confirm
        self.edit = tk.Entry(self, width=11 if field.kind != "string" else 16, font=style.font("mono"),
                             relief="solid", borderwidth=1, highlightthickness=0)
        self.edit.bind("<Return>", lambda _e: self.send())
        self.button = tkutil.button(self, "Set", self.send, "plain", width=3)
        self.edit.pack(side="left", ipady=2)
        self.button.pack(side="left", padx=(3, 0))
        text = "%s/%s  ->  type a new value, then Set (asks for confirmation)" % (field.device, field.attribute)
        scope.register_control(self.edit, text, field.device)
        scope.register_control(self.button, text, field.device)

    def text(self):
        return self.edit.get()

    def set_text(self, text):
        """Show a value in the field, even while it is disabled (read only): e.g. the next position."""
        state = str(self.edit.cget("state"))
        self.edit.configure(state="normal")
        self.edit.delete(0, "end")
        self.edit.insert(0, text)
        self.edit.configure(state=state)

    def send(self):
        text = self.edit.get().strip()
        if not text:
            self.edit.focus_set()
            return
        payload = self.field.payload or {}
        if self.field.kind == "string":
            value = text
        else:
            try:
                value = float(text.replace(",", "."))
            except ValueError:
                tkutil.warning(self, "New value", "'%s' is not a number." % text)
                return
            if getattr(self.field, "integer", False):   # e.g. the detector window: whole numbers only
                if value != int(value):
                    tkutil.warning(self, "New value", "'%s' is not a whole number." % text)
                    return
                value = int(value)
        shown = payload.get("value") if payload.get("ok") else None
        if self.scope.write(self, self.field.device, self.field.attribute, value, self.confirm,
                            current=shown, unit=payload.get("unit") or ""):
            self.edit.delete(0, "end")


def set_control(parent, field, scope, confirm=None):
    """The control that changes a set-point: input field + Set, or a toggle button for a boolean."""
    return SetButton(parent, field, scope, confirm) if field.kind == "bool" else SetEntry(parent, field, scope, confirm)


class AtkButton(tk.Button):
    """Opens the ATKPanel of the device (the standard Tango panel), as the COOX "Atk" buttons.
    Read-only mode or an exclusive lock -> the panel is opened read-only (see runtime/atk.py)."""

    def __init__(self, parent, device, scope):
        self.device, self.scope = device, scope
        tk.Button.__init__(self, parent, text="ATK", width=4, command=lambda: scope.open_atk(self, device))
        _dress(self, "atk", style.BUTTONS["atk"])
        real = scope.gateway.backend.name == "tango"
        tkutil.set_enabled(self, real)
        tkutil.tip(self, ("Open the ATKPanel of %s.\nRead-only mode or a locked device: opened read-only.\n"
                          "Otherwise full control: what is done in ATKPanel is outside this program's "
                          "confirmations and log." % device) if real else
                   "ATKPanel of %s.\nIt needs the real Tango system (this is the simulation)." % device)


def _dress(button, kind, spec):
    button.configure(font=style.font(spec["font"]), background=spec["bg"], foreground=spec["fg"],
                     activebackground=spec["active"], activeforeground=spec["fg"],
                     disabledforeground=spec["disabled_fg"], relief=spec.get("relief", "raised"),
                     borderwidth=spec.get("border", 1), highlightthickness=0, padx=spec.get("padx", 8),
                     pady=spec.get("pady", 2), cursor="hand2")
    button._srv12_colors = (spec["bg"], spec["fg"], spec["disabled_bg"], spec["disabled_fg"], spec["active"])
    button._srv12_kind = kind


def _number_or_text(text):
    try:
        return float(text) if any(c in text.lower() for c in ".e") else int(text)
    except ValueError:
        return text
