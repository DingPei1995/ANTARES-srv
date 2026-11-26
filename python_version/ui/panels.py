# -*- coding: utf-8 -*-
"""
Panels placed inside a group page (srv12 version: Tk):

ExclusiveBar       choose which option of an exclusive group is in use (HU60 / HU256)
PresetPanel        one-key "Go to" positions of config/presets.json
InstructionPanel   homing instructions copied from the COOX screens (config/homing.json)
"""
import tkinter as tk

from tango_access.gateway import ReadOnlyError
from widgets import style, tkutil
from widgets.indicators import ValueField


def _fmt(value):
    return "%g" % value if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


class ExclusiveBar(tk.Frame):
    BG = "#fffbeb"

    def __init__(self, parent, group_id, ctx, scope, on_change=None):
        tk.Frame.__init__(self, parent, background=self.BG, highlightbackground="#fde68a", highlightthickness=1,
                          padx=14, pady=10)
        self.on_change = on_change
        self.group_id, self.ctx, self.interlock = group_id, ctx, ctx.gateway.interlock
        spec = self.interlock.groups[group_id]
        tkutil.label(self, spec.get("title", group_id), "section").pack(anchor="w")
        tkutil.label(self, spec.get("description", ""), "muted", wraplength=700).pack(anchor="w")
        row = tk.Frame(self, background=self.BG)
        row.pack(fill="x", pady=4)
        self.var = tk.StringVar(value="")
        self.radios = {}
        for name in list(spec["options"]) + [None]:
            radio = tk.Radiobutton(row, text=name or "None (nothing shown, both locked)", variable=self.var,
                                   value=name or "", command=lambda option=name: self._choose(option),
                                   background=self.BG, activebackground=self.BG, highlightthickness=0,
                                   font=style.font("bold" if name else "plain"))
            radio.pack(side="left", padx=(0, 18))
            self.radios[name] = radio
        info = spec.get("info")
        if info:
            tkutil.label(row, info.get("label", info["attribute"]) + ":", "muted").pack(side="left", padx=(12, 4))
            ValueField(row, info["device"], info["attribute"], scope, "string").pack(side="left")
        self.state_label = tkutil.label(self, "", "muted", wraplength=760)
        self.state_label.pack(anchor="w")
        self._show()

    def _show(self):
        chosen = self.interlock.selected(self.group_id)
        self.var.set(chosen or "")
        others = [n for n in self.radios if n and n != chosen]
        self.state_label.configure(text="In use: %s. Only its functions are shown; commands and set-points to %s "
                                   "are refused by this program." % (chosen, " and ".join(others)) if chosen else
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
        if tkutil.ask_yes_no(self, "Undulator in use", text):
            self.interlock.select(self.group_id, option)
            self._show()
            if self.on_change is not None:
                self.on_change()
            return
        self._show()


class PresetPanel(tk.Frame):
    def __init__(self, parent, group_id, ctx, scope, show_stop=True):
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=14, pady=10)
        bg = style.CARD
        self.group_id, self.ctx, self.scope, self.manager = group_id, ctx, scope, ctx.presets
        group = next(g for g in self.manager.describe() if g["id"] == group_id)
        self.group = group
        tkutil.label(self, group["title"], "section").pack(anchor="w")
        tkutil.label(self, "One key: the axes move one at a time, in the order %s, after a confirmation that lists "
                     "every move.  (from %s)" % (" > ".join(group["order"]), group["source"]), "muted",
                     wraplength=700).pack(anchor="w")
        if group["warning"]:
            tkutil.label(self, group["warning"], "warn", wraplength=700).pack(fill="x", pady=4)
        if not group["order_verified"]:
            tkutil.label(self, "Not verified on the beamline: target values = text of the COOX screen; order of the "
                         "moves = as set in config/presets.json (the COOX sequence files are not available).",
                         "note", wraplength=700).pack(fill="x", pady=4)

        axes = list(group["axes"])
        grid = tk.Frame(self, background=bg)
        grid.pack(fill="x", pady=4)
        tkutil.label(grid, "Position", "tableHead").grid(row=0, column=0, sticky="w")
        for column, axis in enumerate(axes, 1):
            unit = group["axes"][axis].get("unit", "")
            tkutil.label(grid, "%s%s" % (axis, " (%s)" % unit if unit else ""), "tableHead",
                         "%s/%s" % (group["axes"][axis]["device"], group["axes"][axis]["attribute"])).grid(
                row=0, column=column, sticky="e", padx=5)
        tkutil.label(grid, "Now", "rowName").grid(row=1, column=0, sticky="w")
        self.fields = {}
        for column, axis in enumerate(axes, 1):
            spec = group["axes"][axis]
            field = ValueField(grid, spec["device"], spec["attribute"], scope)
            self.fields[axis] = field
            field.grid(row=1, column=column, padx=5, pady=3)
        row, section = 2, None
        self.go_buttons = []
        self.buttons = {}
        for preset in group["presets"]:
            if preset["section"] != section:
                section = preset["section"]
                tkutil.label(grid, section, "badge").grid(row=row, column=0, columnspan=len(axes) + 2, sticky="w",
                                                         pady=(6, 0))
                row += 1
            tkutil.label(grid, preset["label"], "rowName", ("COOX sequence: %s\n" % preset["coox_sequence"]
                                                            if preset["coox_sequence"] else "") + preset["note"]).grid(
                row=row, column=0, sticky="w")
            for column, axis in enumerate(axes, 1):
                target = preset["targets"].get(axis)
                tkutil.label(grid, "-" if target is None else _fmt(target), "mono", anchor="e").grid(
                    row=row, column=column, sticky="e", padx=5)
            if preset["reference_only"]:
                tkutil.label(grid, "reference only", "muted", "COOX had no one-key sequence for this line").grid(
                    row=row, column=len(axes) + 1, sticky="w")
            else:
                button = tkutil.button(grid, "Go", lambda p=preset: self._go(p), "go")
                self.buttons[preset["id"]] = button
                if preset["can_go"]:
                    first = group["axes"][next(iter(preset["targets"]))]["device"]
                    scope.register_control(button, "Go to: %s (asks for confirmation)" % preset["label"], first)
                    self.go_buttons.append(button)
                else:
                    tkutil.set_enabled(button, False)
                    tkutil.tip(button, preset["note"] or "No target values in config/presets.json")
                button.grid(row=row, column=len(axes) + 1, sticky="w", padx=4, pady=1)
            if preset["note"]:
                tkutil.label(grid, "note", "muted", preset["note"]).grid(row=row, column=len(axes) + 2, sticky="w")
            row += 1
        grid.columnconfigure(len(axes) + 2, weight=1)

        foot = tk.Frame(self, background=bg)
        foot.pack(fill="x", pady=(6, 0))
        self.stop = tkutil.button(foot, "STOP", self._stop, "stop")
        tkutil.tip(self.stop, "Stops the list of moves and sends the stop command of these axes")
        if show_stop:                               # hidden when the group already has its STOP (one per group)
            self.stop.pack(side="left")
        self.status = tkutil.label(foot, "", "muted", wraplength=600)
        self.status.pack(side="left", padx=8, fill="x", expand=True)

        self._listener = lambda status: ctx.post(self._update, status)     # worker thread -> window thread
        self.manager.listen(self._listener)
        scope.on_release(lambda: self.manager.unlisten(self._listener))
        self._update(self.manager.status())

    def _update(self, status):
        mine = status["group"] == self.group_id
        try:
            if mine and status["message"]:
                self.status.configure(text="%s  [%s, step %d of %d]" % (status["message"], status["label"],
                                                                        status["step"], status["steps"]),
                                      foreground="#b91c1c" if status["state"] == "error" else style.MUTED,
                                      font=style.font("bold" if status["state"] == "error" else "plain"))
            if status["state"] != "running":
                self.scope.poller.refresh_now()
        except tk.TclError:
            self.manager.unlisten(self._listener)

    def _go(self, preset):
        if self.ctx.gateway.read_only:
            tkutil.info(self, "Read-only mode", "Read-only mode is on.\nNothing was sent.")
            return
        ask = preset.get("ask")
        if ask:                                         # e.g. "is the manual valve open?" before the carroussel
            answer = tkutil.ask_choice(self, ask["title"], ask["text"], [ask.get("yes", "Yes")], default=1)
            if answer is None:
                self.status.configure(text="%s: cancelled (the question was not confirmed). Nothing was sent."
                                      % preset["label"])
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
            tkutil.warning(self, "Preset", str(exc))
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
        if not tkutil.ask_yes_no(self, "Confirm: %s" % preset["label"], "\n".join(lines)):
            return
        try:
            self.manager.start(self.group_id, preset["id"])
        except ReadOnlyError as exc:
            tkutil.info(self, "Not started", str(exc))
        except Exception as exc:
            tkutil.warning(self, "Not started", str(exc))

    def _stop(self):
        """Always usable: ends the list of moves and sends the stop command of these axes (StopAll)."""
        if self.ctx.gateway.read_only:
            self.manager.abort()
            tkutil.info(self, "Read-only mode", "Read-only mode is on.\nThe stop was NOT sent.")
            return
        self.manager.stop(force=True)


class InstructionPanel(tk.Frame):
    def __init__(self, parent, procedure):
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=14, pady=10)
        tkutil.label(self, "Instructions (copied from COOX)", "section").pack(anchor="w")
        if procedure.get("sequences"):
            names = ", ".join("%s (%s)" % (s["name"], s["label"]) for s in procedure["sequences"])
            params = [p for s in procedure["sequences"] for p in s.get("parameters", [])]
            tkutil.label(self, "COOX had a one-button automatic homing here: %s%s.\nIt is NOT available in this "
                         "program: it was a Passerelle sequence and its file is not in the project, so its steps "
                         "are unknown. Use the manual procedure below. The expert commands it mentions "
                         "(InitializeReferencePosition, DefinePosition, Forward, Backward...) are in the ATK panel "
                         "of each motor (ATK button)." % (names, "; parameter: " + ", ".join(params) if params else ""),
                         "note", wraplength=540).pack(fill="x", pady=6)
        if procedure.get("note"):
            tkutil.label(self, procedure["note"], "muted", wraplength=540).pack(anchor="w")
        for block in procedure.get("instructions", []):
            tkutil.label(self, block["title"], "cardTitle", "COOX screen %s" % block["source"]).pack(anchor="w",
                                                                                                    pady=(8, 2))
            text = tk.Text(self, font=style.font("mono"), wrap="word", height=max(2, block["text"].count("\n") + 2),
                           width=70, relief="flat", background=style.CARD, borderwidth=0)
            text.insert("1.0", block["text"])
            text.configure(state="disabled")           # selectable, not editable
            text.pack(fill="x")
            tkutil.label(self, "source: COOX screen %s" % block["source"], "device").pack(anchor="w")
