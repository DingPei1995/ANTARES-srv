"""The Undulator and Beamline optics panels of Python Control: read them, and change what they let change.

The panels are a snapshot of Python Control's interface (configs/beamline_panels.json, written by
devtools/sync_upstream.py from its config/layout.json, data/interface.json and corrections): Machine (read only),
Beamline energy (energy, monochromator), the undulator in use (HU60 / HU256: gap, phase, polarisation ...), mirror
M1, slits, Wolter mirrors M3 / M4, monochromator. Only the set-points and commands listed there can be sent, and
only through the Gateway (read-only switch, actions.log) and the assistant's approval queue.

The undulator is not controlled by the beamline: the control room changes HU60 <-> HU256. As in Python Control,
the undulator in use is selected (configs/state.json, Python Control's Interlock copied): set-points and
commands of the other one are refused by the Gateway.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import os

from .._vendor.antares_control.tango_access.interlock import Interlock
from ..settings import CONFIGS


class Panels:
    def __init__(self, beamline, path: 'str | None' = None, state_file: 'str | None' = None):
        self.beamline = beamline
        with open(path or os.path.join(CONFIGS, "beamline_panels.json"), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.panels = {p["id"]: p for p in data["panels"]}
        self.interlock = Interlock(data.get("exclusive", {}), state_file or os.path.join(CONFIGS, "state.json"))
        beamline.gateway.interlock = self.interlock
        beamline.gateway.add_rule(self.interlock.blocked_reason)

    # ------------------------------------------------------------------ the tree
    def _devices(self, group, out=None, path=""):
        out = [] if out is None else out
        here = f"{path} / {group['title']}" if path else group["title"]
        for d in group["devices"]:
            out.append(dict(d, group=here, read_only_group=group["read_only"], option=group.get("option")))
        for child in group["groups"]:
            self._devices(child, out, here)
        return out

    def devices(self, panel: 'str | None' = None) -> 'list[dict]':
        out = []
        for pid, p in self.panels.items():
            if panel in (None, pid):
                for g in p["groups"]:
                    self._devices(g, out)
        return out

    def find(self, device: 'str') -> 'dict':
        for d in self.devices():
            if d["device"].lower() == str(device).lower():
                return d
        raise ValueError(f"{device} is not in the Undulator / Beamline optics panels")

    def list(self) -> 'list[dict]':
        return [{"panel": pid, "title": p["title"],
                 "groups": [g["title"] for g in p["groups"]], "devices": len(self.devices(pid))}
                for pid, p in self.panels.items()]

    def undulator(self) -> 'dict':
        """The undulator in use (selected as in Python Control) and the options."""
        out = {}
        for name, group in self.interlock.groups.items():
            out[name] = {"title": group.get("title", name), "selected": self.interlock.selected(name),
                         "options": list(group.get("options", {})), "description": group.get("description", "")}
        return out

    # ------------------------------------------------------------------ reading
    def read(self, panel: 'str') -> 'dict':
        """Every value of a panel (`source` = Undulator, `optics` = Beamline optics), read now."""
        if panel not in self.panels:
            raise ValueError(f"panel: one of {sorted(self.panels)}")
        gw = self.beamline.gateway
        selected = {g: self.interlock.selected(g) for g in self.interlock.groups}
        rows = []
        for d in self.devices(panel):
            if d.get("option") and d["option"] not in selected.values():
                continue                                       # the undulator not in use: not shown
            values = {}
            for a in d["attributes"]:
                try:
                    r = gw.read_attribute(d["device"], a)
                    v = r.get("value")
                    values[a] = round(v, 6) if isinstance(v, float) else v
                except Exception as exc:                        # noqa: BLE001 (failed reads are logged)
                    values[a] = f"read failed: {str(exc).splitlines()[0][:80]}"
            try:
                state = gw.read_state(d["device"])[0]
            except Exception:                                   # noqa: BLE001
                state = "?"
            rows.append({"device": d["device"], "label": d["label"], "group": d["group"], "state": state,
                         "values": values, "setpoints": d["setpoints"], "commands": d["commands"]})
        return {"panel": panel, "title": self.panels[panel]["title"], "devices": rows,
                "undulator_in_use": selected}

    # ------------------------------------------------------------------ checks before acting
    def check_setpoint(self, device: 'str', attribute: 'str') -> 'dict':
        d = self.find(device)
        if d["read_only_group"] or attribute not in d["setpoints"]:
            raise ValueError(f"{device}/{attribute} is not a set-point of the panels (set-points of {d['label']}: "
                             f"{d['setpoints'] or 'none'})")
        reason = self.interlock.blocked_reason(d["device"])
        if reason:
            raise ValueError(reason)
        return d

    def check_command(self, device: 'str', command: 'str') -> 'dict':
        d = self.find(device)
        if d["read_only_group"] or command not in d["commands"]:
            raise ValueError(f"{device}: '{command}' is not a command of the panels (commands of {d['label']}: "
                             f"{d['commands'] or 'none'})")
        reason = self.interlock.blocked_reason(d["device"])
        if reason:
            raise ValueError(reason)
        return d

    # ------------------------------------------------------------------ acting (called once approved)
    def write(self, device: 'str', attribute: 'str', value) -> 'dict':
        self.check_setpoint(device, attribute)
        self.beamline._check_allowed()
        self.beamline.gateway.write_attribute(device, attribute, value)
        return {"state": "finished", "written": f"{device}/{attribute} = {value!r}"}

    def command(self, device: 'str', command: 'str', argument=None) -> 'dict':
        self.check_command(device, command)
        self.beamline._check_allowed()
        result = self.beamline.gateway.command(device, command, argument)
        return {"state": "finished", "sent": f"{device}/{command}({'' if argument is None else argument})",
                "answer": None if result is None else str(result)}

    def select_undulator(self, option: 'str') -> 'dict':
        """Which undulator the control room has given (sends nothing to the beamline)."""
        group = next(iter(self.interlock.groups), None)
        if group is None:
            raise ValueError("No exclusive group in the panels")
        self.interlock.select(group, option)
        return {"state": "finished", "undulator_in_use": option}
