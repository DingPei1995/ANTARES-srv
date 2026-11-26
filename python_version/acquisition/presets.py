# -*- coding: utf-8 -*-
"""
One-key "Go to" positions (config/presets.json): PREVAC manipulator.

In COOX each button started a Passerelle sequence. Those sequence files are
not available, so a preset here is a plain list of moves: one axis at a time,
in the order given in the configuration, waiting for the end of each move
(the device state leaves MOVING). The target values come from the texts of
the COOX screens; the ORDER is an assumption until checked (order_verified).

Nothing moves without Gateway: read-only mode refuses a preset before the
first write. `plan()` only reads and can always be used (it is what the
confirmation box shows).
"""
import json
import os
import threading
import time

from tango_access import errors
from tango_access.gateway import ReadOnlyError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PresetError(Exception):
    pass


def load_config():
    with open(os.path.join(ROOT, "config", "presets.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


class PresetManager(object):
    def __init__(self, gateway, config=None):
        self.gateway = gateway
        self.config = config or load_config()
        self.motion = self.config.get("motion", {})
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._listeners = []
        self._status = {"state": "idle", "group": None, "preset": None, "label": "", "step": 0, "steps": 0,
                        "message": "", "log": []}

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
                        "presets": [{"id": p["id"], "label": p["label"], "section": p.get("section", ""),
                                     "coox_sequence": p.get("coox_sequence", ""), "targets": p.get("targets", {}),
                                     "verified": bool(p.get("verified")), "note": p.get("note", ""),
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
            skip = isinstance(value, (int, float)) and abs(float(value) - target) <= tolerance
            steps.append({"axis": axis, "device": spec["device"], "attribute": spec["attribute"],
                          "unit": spec.get("unit", ""), "current": value, "target": target, "skip": skip,
                          "problem": problem})
        return {"group": group_id, "preset": preset["id"], "label": preset["label"], "steps": steps,
                "warning": preset.get("warning") or group.get("warning", ""),
                "verified": bool(preset.get("verified")), "order_verified": bool(group.get("order_verified")),
                "coox_sequence": preset.get("coox_sequence", ""), "blocked": self.gateway.blocked_reason(
                    steps[0]["device"]) if steps else None}

    # ---- run -------------------------------------------------------------
    def listen(self, callback):
        self._listeners.append(callback)

    def unlisten(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _emit(self):
        snapshot = self.status()
        for callback in list(self._listeners):
            try:
                callback(snapshot)
            except Exception:
                pass

    def _say(self, text, **changes):
        with self._lock:
            self._status.update(changes)
            self._status["message"] = text
            self._status["log"] = (self._status["log"] + ["%s  %s" % (time.strftime("%H:%M:%S"), text)])[-200:]
        self._emit()

    def status(self):
        with self._lock:
            return dict(self._status, log=list(self._status["log"]))

    def is_busy(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, group_id, preset_id):
        if self.is_busy():
            raise PresetError("A preset is already running (%s). Stop it first." % self._status["label"])
        if self.gateway.read_only:
            raise ReadOnlyError("Read-only mode: the preset was not started, nothing was sent.")
        plan = self.plan(group_id, preset_id)
        if plan["blocked"]:
            raise ReadOnlyError(plan["blocked"])
        bad = [s for s in plan["steps"] if s["problem"]]
        if bad:
            raise PresetError("Cannot read %s (%s). The preset was not started." % (
                ", ".join(s["axis"] for s in bad), bad[0]["problem"]))
        self._stop.clear()
        with self._lock:
            self._status = {"state": "running", "group": group_id, "preset": preset_id, "label": plan["label"],
                            "step": 0, "steps": len(plan["steps"]), "message": "", "log": []}
        self.gateway.log_action("PRESET start %s/%s (%s): %s" % (group_id, preset_id, plan["label"], ", ".join(
            "%s->%g" % (s["axis"], s["target"]) for s in plan["steps"])))
        self._thread = threading.Thread(target=self._run, args=(plan,), name="preset", daemon=True)
        self._thread.start()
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

    def abort(self):
        """Used when the program closes: ends the list of moves WITHOUT sending anything."""
        self._stop.set()

    def _run(self, plan):
        moving = set(self.motion.get("moving_states", ["MOVING", "RUNNING"]))
        timeout = float(self.motion.get("move_timeout_s", 300))
        try:
            for index, step in enumerate(plan["steps"], 1):
                if self._stop.is_set():
                    raise PresetError("stopped by the operator before %s" % step["axis"])
                if step["skip"]:
                    self._say("%s already at %g: skipped" % (step["axis"], step["target"]), step=index)
                    continue
                self._say("moving %s to %g %s  (%s/%s)" % (step["axis"], step["target"], step["unit"],
                                                           step["device"], step["attribute"]), step=index)
                self.gateway.write_attribute(step["device"], step["attribute"], step["target"])
                deadline = time.time() + timeout
                time.sleep(0.3)
                while True:
                    if self._stop.is_set():
                        raise PresetError("stopped by the operator while %s was moving" % step["axis"])
                    state = self.gateway.read_state(step["device"])[0]
                    if state in ("FAULT", "ALARM"):
                        raise PresetError("%s is in %s" % (step["device"], state))
                    if state not in moving:
                        break
                    if time.time() > deadline:
                        raise PresetError("%s did not finish moving within %g s" % (step["axis"], timeout))
                    time.sleep(0.2)
                self._say("%s done" % step["axis"])
            self._say("Finished: %s" % plan["label"], state="done")
            self.gateway.log_action("PRESET done %s/%s" % (plan["group"], plan["preset"]))
        except Exception as exc:
            text = str(exc) if isinstance(exc, (PresetError, ReadOnlyError)) else errors.short(exc)
            self._say("INTERRUPTED: %s. The remaining axes were NOT moved." % text, state="error")
            self.gateway.log_action("PRESET interrupted %s/%s | %s" % (plan["group"], plan["preset"], text))
