# -*- coding: utf-8 -*-
"""
One-key homing (staff only), config/homing.json "auto" of each procedure.

The steps FOLLOW THE WRITTEN PROCEDURE of the COOX screen (the "instructions" texts of the same procedure), not
the Passerelle sequence that COOX started with its button: the sequences (repository Test-data) are older and
differ from the texts (homing.json "sequence_differences"); the owner decided that the text wins (2026-12-02). A
procedure without a written text (Wolter mirrors) has no one-key homing.

Steps ("do"), each with the line(s) of the text it follows ("text"):
  move        axis -> target (write the position, wait for the end of the move)
  reference   InitializeReferencePosition of the axis ("times": repeat), wait for the end; ends on a limit switch
              (ALARM accepted); "expect": the value the text says it reads after it (a difference is a WARNING
              in the log, the homing goes on)
  forward / backward   Forward / Backward command (to the limit switch: ALARM accepted)
  define      DefinePosition(value)
  check       read an attribute (e.g. velocity) and stop when it differs from "expect" (more than "tolerance")
  switch_on   the axes listed: Init when FAULT / UNKNOWN / INIT, On when OFF (text: "Init all motors ... and
              motors ON (if it's not already done)")
  manual      a step of the text this program does not do (e.g. "Make a Salsa Scan of RZ2"): shown at the end
DISABLE / OFF axes are waited for / switched on before every step (acquisition/motion.py).
"""
import json
import os
import time

from .motion import Runner, short
from .presets import write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.path.join(ROOT, "config", "homing.json")
EDITABLE = {"move": "target", "define": "value", "reference": "expect", "check": "expect"}


class HomingError(Exception):
    pass


def load_config(path=None):
    with open(path or CONFIG_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _fmt(value):
    return "%g" % value if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def step_text(step, axes=None):
    """One line saying what a step does."""
    do, axis = step["do"], step.get("axis", "")
    if do == "move":
        return "move %s to %s" % (axis, _fmt(step["target"]))
    if do == "reference":
        return "InitializeReferencePosition %s%s%s" % (axis, " (x%d)" % step["times"] if step.get("times", 1) > 1
                                                       else "", ", the text says it then reads %s" %
                                                       _fmt(step["expect"]) if step.get("expect") is not None else "")
    if do in ("forward", "backward"):
        return "%s %s (to the limit switch)" % (do.capitalize(), axis)
    if do == "define":
        return "DefinePosition %s = %s" % (axis, _fmt(step["value"]))
    if do == "check":
        return "check %s %s = %s" % (axis, step.get("attribute", "velocity"), _fmt(step["expect"]))
    if do == "switch_on":
        return "Init / On (only where needed): %s" % ", ".join(step["axes"])
    if do == "manual":
        return "BY HAND (not done by this program): %s" % step["text"]
    return do


class HomingManager(Runner):
    def __init__(self, gateway, config=None, path=None):
        super(HomingManager, self).__init__(gateway)
        self.path = path or CONFIG_FILE
        self.config = config or load_config(self.path)

    # ---- description -----------------------------------------------------
    @property
    def settings(self):
        return self.config.get("motion", {})

    def procedures(self):
        return self.config["procedures"]

    def auto(self, procedure_id):
        procedure = self.procedures().get(procedure_id)
        if procedure is None:
            raise HomingError("Unknown homing procedure '%s'" % procedure_id)
        auto = procedure.get("auto")
        if not auto:
            raise HomingError("%s has no one-key homing (no written procedure in COOX)." % procedure["title"])
        return procedure, auto

    def variant(self, procedure_id, variant_id):
        procedure, auto = self.auto(procedure_id)
        found = next((v for v in auto["variants"] if v["id"] == variant_id), None)
        if found is None:
            raise HomingError("Unknown one-key homing '%s' of %s" % (variant_id, procedure_id))
        return procedure, auto, found

    def has_auto(self, procedure_id):
        return bool(self.procedures().get(procedure_id, {}).get("auto"))

    # ---- plan (reads only) -----------------------------------------------
    def plan(self, procedure_id, variant_id):
        procedure, auto, variant = self.variant(procedure_id, variant_id)
        axes = auto["axes"]
        steps = []
        for number, step in enumerate(variant["steps"], 1):
            names = step.get("axes") or ([step["axis"]] if step.get("axis") else [])
            unknown = [a for a in names if a not in axes]
            if unknown:
                raise HomingError("Step %d: axis %s is not in the axes of %s" % (number, unknown, procedure_id))
            entry = dict(step, number=number, what=step_text(step), devices=[axes[a]["device"] for a in names])
            if step.get("axis"):
                entry["device"] = axes[step["axis"]]["device"]
                entry["position_attribute"] = axes[step["axis"]].get("attribute", "position")
                try:
                    entry["current"] = self.gateway.read_attribute(entry["device"],
                                                                   entry["position_attribute"])["value"]
                except Exception:                       # noqa: BLE001
                    entry["current"] = None
            steps.append(entry)
        first = next((s["devices"][0] for s in steps if s["devices"]), None)
        return {"procedure": procedure_id, "variant": variant_id, "title": procedure["title"],
                "label": variant["label"], "source": auto.get("source", ""), "ask": auto.get("ask"),
                "warning": auto.get("warning", ""), "verified": bool(auto.get("verified")), "steps": steps,
                "blocked": self.gateway.blocked_reason(first) if first else None}

    # ---- edit ------------------------------------------------------------
    def editable(self, procedure_id, variant_id):
        """[(index, key, current value, what)] of the numbers the "Edit" button may change."""
        _p, _a, variant = self.variant(procedure_id, variant_id)
        out = []
        for index, step in enumerate(variant["steps"]):
            key = EDITABLE.get(step["do"])
            if key and step.get(key) is not None:
                out.append((index, key, step[key], step_text(step)))
        return out

    def save_values(self, procedure_id, variant_id, values, who="operator"):
        """values: {step index: number}, written to config/homing.json at once."""
        if self.is_busy():
            raise HomingError("A homing is running: change the values when it has finished.")
        self.variant(procedure_id, variant_id)
        data = load_config(self.path)
        variant = next(v for v in data["procedures"][procedure_id]["auto"]["variants"] if v["id"] == variant_id)
        changes = []
        for index, value in values.items():
            step = variant["steps"][int(index)]
            key = EDITABLE.get(step["do"])
            if not key:
                raise HomingError("Step %d has no number to change" % (int(index) + 1))
            value = float(value)
            value = int(value) if value == int(value) else value
            changes.append("step %d %s: %s -> %s" % (int(index) + 1, key, _fmt(step.get(key)), _fmt(value)))
            step[key] = value
        if not changes:
            return []
        auto = data["procedures"][procedure_id]["auto"]
        auto["verified"] = False
        auto.setdefault("edits", []).append("%s %s: %s" % (time.strftime("%Y-%m-%d %H:%M"), who, "; ".join(changes)))
        write_json(self.path, data, 1)
        self.config = data
        self.gateway.log_action("HOMING values changed %s/%s: %s" % (procedure_id, variant_id, "; ".join(changes)))
        return changes

    # ---- run -------------------------------------------------------------
    def start(self, procedure_id, variant_id):
        from tango_access.gateway import ReadOnlyError
        if self.is_busy():
            raise HomingError("A homing is already running (%s). Stop it first." % self._status["label"])
        if self.gateway.read_only:
            raise ReadOnlyError("Read-only mode: the homing was not started, nothing was sent.")
        plan = self.plan(procedure_id, variant_id)
        if plan["blocked"]:
            raise ReadOnlyError(plan["blocked"])
        from . import scan_guard                        # no hand moves of the main chamber motors during a scan
        for step in plan["steps"]:
            why = scan_guard.refusal(step.get("device"), "The homing '%s'" % plan["label"])
            if why:
                raise HomingError(why)
        self.gateway.log_action("HOMING start %s/%s (%s)" % (procedure_id, variant_id, plan["label"]))
        self._launch(self._run, (plan,), {"state": "running", "group": procedure_id, "preset": variant_id,
                                          "label": "%s: %s" % (plan["title"], plan["label"]),
                                          "steps": len(plan["steps"])},
                     busy_error=lambda lbl: HomingError("A homing is already running (%s). Stop it first." % lbl))
        return plan

    def _run(self, plan):
        motion = self.new_motion(self.settings)
        commands = dict({"reference": "InitializeReferencePosition", "forward": "Forward",
                         "backward": "Backward", "define": "DefinePosition", "init": "Init"},
                        **self.settings.get("commands", {}))
        tolerance = float(self.settings.get("expect_tolerance", 0.01))
        manual = []
        try:
            for step in plan["steps"]:
                motion.checkpoint("before step %d" % step["number"])
                self._say("step %d: %s" % (step["number"], step["what"]), step=step["number"])
                do, axis, device = step["do"], step.get("axis"), step.get("device")
                if do == "manual":
                    manual.append(step["text"])
                    continue
                if do == "move":
                    motion.write(axis, device, step["position_attribute"], float(step["target"]))
                    motion.wait_end(axis, device)
                elif do in ("forward", "backward"):
                    motion.command(axis, device, commands[do])
                    end = motion.wait_end(axis, device, accept=("ALARM",))
                    self._say("%s stopped (%s)" % (axis, end))
                elif do == "reference":
                    for repeat in range(int(step.get("times", 1))):
                        if repeat:
                            self._say("%s: InitializeReferencePosition again (%d of %d)" % (
                                axis, repeat + 1, step["times"]))
                        motion.command(axis, device, commands["reference"])
                        motion.wait_end(axis, device, accept=("ALARM",))
                    self._compare(motion, step, tolerance)
                elif do == "define":
                    motion.command(axis, device, commands["define"], float(step["value"]))
                    time.sleep(0.2)
                    self._compare(motion, dict(step, expect=step["value"]), tolerance)
                elif do == "check":
                    value = motion.read(device, step.get("attribute", "velocity"))
                    if abs(float(value) - float(step["expect"])) > float(step.get("tolerance", tolerance)):
                        raise HomingError("%s %s is %s, the text asks for %s. Set it (ATK panel) and start the "
                                          "homing again." % (axis, step.get("attribute", "velocity"), _fmt(value),
                                                             _fmt(step["expect"])))
                    self._say("%s %s = %s: as the text asks" % (axis, step.get("attribute", "velocity"), _fmt(value)))
                elif do == "switch_on":
                    for name in step["axes"]:
                        self._switch_on(motion, name, plan, commands["init"])
                else:
                    raise HomingError("unknown step '%s'" % do)
            text = "Finished: %s" % self._status["label"]
            if manual:
                text += ". STILL TO DO BY HAND: %s" % " | ".join(manual)
            self._say(text, state="done")
            self.gateway.log_action("HOMING done %s/%s" % (plan["procedure"], plan["variant"]))
        except Exception as exc:                        # noqa: BLE001
            text = short(exc)
            self._say("INTERRUPTED: %s. The remaining steps were NOT done." % text, state="error")
            self.gateway.log_action("HOMING interrupted %s/%s | %s" % (plan["procedure"], plan["variant"], text))

    def _compare(self, motion, step, tolerance):
        if step.get("expect") is None:
            return
        try:
            value = float(motion.read(step["device"], step["position_attribute"]))
        except Exception as exc:                        # noqa: BLE001
            self._say("WARNING: %s not read after the step (%s)" % (step["axis"], short(exc)))
            return
        if abs(value - float(step["expect"])) > tolerance:
            self._say("WARNING: %s reads %s, the text says %s. Check the motor before using it." % (
                step["axis"], _fmt(value), _fmt(step["expect"])))
        else:
            self._say("%s reads %s, as the text says" % (step["axis"], _fmt(value)))

    def _switch_on(self, motion, name, plan, init):
        device = self.auto(plan["procedure"])[1]["axes"][name]["device"]
        state = motion.state(device)
        if state in ("FAULT", "UNKNOWN", "INIT"):
            self._say("%s is %s: %s" % (name, state, init))
            self.gateway.command(device, init)
            motion.wait_end(name, device, accept=("ALARM",))
            state = motion.state(device)
        if state in motion._set("off_states"):
            motion.switch_on(name, device)
        else:
            self._say("%s is %s: nothing to do" % (name, state))
