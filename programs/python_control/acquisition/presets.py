# -*- coding: utf-8 -*-
"""
One-key "Go to" positions (config/presets.json): PREVAC manipulator, main chamber sample stage.

A preset is a list of moves: one axis at a time, in the order of the group ("order", taken from the COOX
sequence of that button where it is known: order_verified), waiting for the end of each move. An axis that is
DISABLE (cooling after the last move) or OFF is waited for / switched on, not a reason to stop
(acquisition/motion.py). The "Edit" button beside each preset changes its target values in
config/presets.json (save_targets).

Nothing moves without Gateway: read-only mode refuses a preset before the first write. `plan()` only reads and
can always be used (it is what the confirmation box shows).
"""
import json
import os
import time

from tango_access import errors
from tango_access.gateway import ReadOnlyError

from .motion import Runner, short

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PresetError(Exception):
    pass


CONFIG_FILE = os.path.join(ROOT, "config", "presets.json")


def load_config(path=None):
    with open(path or CONFIG_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, data, indent):
    """Writes a configuration file the way it is kept in the repository (UTF-8, same indent), through a
    temporary file so that a failure never leaves half a file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=indent, ensure_ascii=False))
    os.replace(tmp, path)


class PresetManager(Runner):
    def __init__(self, gateway, config=None, path=None):
        super(PresetManager, self).__init__(gateway)
        self.path = path or CONFIG_FILE
        self.config = config or load_config(self.path)
        self.motion = self.config.get("motion", {})

    # ---- description -----------------------------------------------------
    def groups(self):
        return {k: v for k, v in self.config.items() if isinstance(v, dict) and "presets" in v}

    def group(self, group_id):
        groups = self.groups()
        if group_id not in groups:
            raise PresetError("Unknown preset group '%s' (known: %s)" % (group_id, ", ".join(sorted(groups))))
        return groups[group_id]

    def preset(self, group_id, preset_id):
        group = self.group(group_id)
        found = next((p for p in group["presets"] if p["id"] == preset_id), None)
        if found is None:
            raise PresetError("Unknown preset '%s' in %s" % (preset_id, group_id))
        return group, found

    def describe(self):
        out = []
        for gid, g in self.groups().items():
            out.append({"id": gid, "title": g.get("title", gid), "source": g.get("source", ""),
                        "warning": g.get("warning", ""), "axes": g["axes"], "order": g.get("order", list(g["axes"])),
                        "order_verified": bool(g.get("order_verified")),
                        "order_source": g.get("order_source", ""),
                        "presets": [{"id": p["id"], "label": p["label"], "section": p.get("section", ""),
                                     "coox_sequence": p.get("coox_sequence", ""), "targets": p.get("targets", {}),
                                     "verified": bool(p.get("verified")), "note": p.get("note", ""),
                                     "values_source": p.get("values_source", ""),
                                     "warning": p.get("warning", ""), "ask": p.get("ask"),
                                     "can_go": bool(p.get("targets")) and not p.get("reference_only"),
                                     "reference_only": bool(p.get("reference_only"))} for p in g["presets"]]})
        return out

    # ---- plan (reads only) -----------------------------------------------
    def plan(self, group_id, preset_id, current=None):
        """Steps in order. `current` may give {axis: value} already known (the window does);
        otherwise the positions are read now."""
        group, preset = self.preset(group_id, preset_id)
        targets = preset.get("targets") or {}
        if not targets:
            raise PresetError("'%s' has no target values in config/presets.json." % preset["label"])
        if preset.get("reference_only"):
            raise PresetError("'%s' is a reference table only (COOX had no sequence for it)." % preset["label"])
        unknown = [a for a in targets if a not in group["axes"]]
        if unknown:
            raise PresetError("Axes %s are not defined in the group %s" % (unknown, group_id))
        order = [a for a in group.get("order", list(group["axes"])) if a in targets]
        order += [a for a in targets if a not in order]
        tolerance = float(self.motion.get("tolerance", 0.001))
        steps = []
        for axis in order:
            spec = group["axes"][axis]
            value, problem = None, ""
            if current is not None and axis in current:
                value = current[axis]
            else:
                try:
                    value = self.gateway.read_attribute(spec["device"], spec["attribute"])["value"]
                except Exception as exc:
                    problem = errors.short(exc)
            target = float(targets[axis])
            skip = isinstance(value, (int, float)) and abs(float(value) - target) <= float(
                spec.get("tolerance", tolerance))          # a rotation: within the accuracy of its motor
            steps.append({"axis": axis, "device": spec["device"], "attribute": spec["attribute"],
                          "unit": spec.get("unit", ""), "current": value, "target": target, "skip": skip,
                          "problem": problem})
        return {"group": group_id, "preset": preset["id"], "label": preset["label"], "steps": steps,
                "warning": preset.get("warning") or group.get("warning", ""),
                "verified": bool(preset.get("verified")), "order_verified": bool(group.get("order_verified")),
                "values_source": preset.get("values_source", ""), "order_source": group.get("order_source", ""),
                "coox_sequence": preset.get("coox_sequence", ""), "blocked": self.gateway.blocked_reason(
                    steps[0]["device"]) if steps else None}

    # ---- edit (the "Edit" button beside each preset) --------------------
    def save_targets(self, group_id, preset_id, targets, who="operator"):
        """New target values of one preset, written to config/presets.json at once (and used from now on).
        targets: {axis: number}; an axis left out keeps its value. Refused while a preset runs."""
        if self.is_busy():
            raise PresetError("A preset is running: change the values when it has finished.")
        group, preset = self.preset(group_id, preset_id)
        clean = {}
        for axis, value in targets.items():
            if axis not in group["axes"]:
                raise PresetError("Axis '%s' is not in the group %s" % (axis, group_id))
            try:
                clean[axis] = float(value)
            except (TypeError, ValueError):
                raise PresetError("%s: '%s' is not a number" % (axis, value))
        data = load_config(self.path)
        stored = next(p for p in data[group_id]["presets"] if p["id"] == preset_id)
        old = dict(stored.get("targets") or {})
        new = dict(old)
        new.update({a: (int(v) if v == int(v) else v) for a, v in clean.items()})
        stored["targets"] = {a: new[a] for a in [x for x in data[group_id].get("order", group["axes"]) if x in new]
                             + [x for x in new if x not in data[group_id].get("order", group["axes"])]}
        stored["verified"] = False                  # new values: to be checked on the beamline again
        stored["values_source"] = "changed with the Edit button (%s, %s)" % (who, time.strftime("%Y-%m-%d %H:%M"))
        write_json(self.path, data, 2)
        self.config = data
        self.motion = data.get("motion", {})
        self.gateway.log_action("PRESET values changed %s/%s: %s -> %s" % (group_id, preset_id, old,
                                                                          stored["targets"]))
        return stored["targets"]

    # ---- run -------------------------------------------------------------
    def start(self, group_id, preset_id):
        if self.is_busy():
            raise PresetError("A preset is already running (%s). Stop it first." % self._status["label"])
        if self.gateway.read_only:
            raise ReadOnlyError("Read-only mode: the preset was not started, nothing was sent.")
        plan = self.plan(group_id, preset_id)
        if plan["blocked"]:
            raise ReadOnlyError(plan["blocked"])
        from . import scan_guard                        # no hand moves of the main chamber motors during a scan
        for step in plan["steps"]:
            why = scan_guard.refusal(step.get("device"), "The one-key position '%s'" % plan["label"])
            if why:
                raise PresetError(why)
        bad = [s for s in plan["steps"] if s["problem"]]
        if bad:
            raise PresetError("Cannot read %s (%s). The preset was not started." % (
                ", ".join(s["axis"] for s in bad), bad[0]["problem"]))
        self.gateway.log_action("PRESET start %s/%s (%s): %s" % (group_id, preset_id, plan["label"], ", ".join(
            "%s->%g" % (s["axis"], s["target"]) for s in plan["steps"])))
        self._launch(self._run, (plan,), {"state": "running", "group": group_id, "preset": preset_id,
                                          "label": plan["label"], "steps": len(plan["steps"])},
                     busy_error=lambda lbl: PresetError("A preset is already running (%s). Stop it first." % lbl))
        return plan

    def stop(self, force=False):
        """Stops the sequence of moves and sends the stop command of the group (StopAll).
        force=True: send the stop command even when no preset is running (the STOP button of the panel)."""
        self._stop.set()
        status = self.status()
        if status["group"]:
            stop = self.group(status["group"]).get("stop")
            if stop and (self.is_busy() or force):
                try:
                    self.gateway.command(stop["device"], stop["command"])
                    self._say("Stop sent: %s/%s" % (stop["device"], stop["command"]))
                except Exception as exc:
                    self._say("STOP COMMAND FAILED: %s" % errors.short(exc))
        return self.status()

    def _shutter_when(self, group_id, motion):
        """End of a preset: the axis of group.shutter_when above its value (SN > 50: the sample stage is at the
        transfer position) -> the shutter (VS.10) is closed, unless it is closed already."""
        rule = self.group(group_id).get("shutter_when")
        if not rule:
            return
        spec = self.group(group_id)["axes"][rule["axis"]]
        value = float(self.gateway.read_attribute(spec["device"], spec["attribute"])["value"])
        if value <= float(rule["above"]):
            return
        label = rule.get("label", rule["device"])
        state = motion.state(rule["device"])
        if state in {s.upper() for s in rule.get("closed_states", ["CLOSE", "CLOSED"])}:
            self._say("%s: %s is %s, already closed" % (rule["axis"], label, state))
            return
        self._say("%s = %g (> %g, transfer position): closing %s" % (rule["axis"], value, rule["above"], label))
        self.gateway.command(rule["device"], rule.get("command", "Close"))

    def _run(self, plan):
        motion = self.new_motion(self.motion)
        try:
            for index, step in enumerate(plan["steps"], 1):
                motion.checkpoint("before %s" % step["axis"])
                if step["skip"]:
                    self._say("%s already at %g: skipped" % (step["axis"], step["target"]), step=index)
                    continue
                self._say("moving %s to %g %s  (%s/%s)" % (step["axis"], step["target"], step["unit"],
                                                           step["device"], step["attribute"]), step=index)
                motion.write(step["axis"], step["device"], step["attribute"], step["target"])
                end = motion.wait_end(step["axis"], step["device"])
                self._say("%s done%s" % (step["axis"], " (now %s: the next move waits for it)" % end
                                         if end in motion._set("wait_states") else ""))
            self._shutter_when(plan["group"], motion)
            self._say("Finished: %s" % plan["label"], state="done")
            self.gateway.log_action("PRESET done %s/%s" % (plan["group"], plan["preset"]))
        except Exception as exc:                        # noqa: BLE001
            text = short(exc)
            self._say("INTERRUPTED: %s. The remaining axes were NOT moved." % text, state="error")
            self.gateway.log_action("PRESET interrupted %s/%s | %s" % (plan["group"], plan["preset"], text))

