# -*- coding: utf-8 -*-
"""
Simulated backend: fake devices, so the interface can be checked on any
computer. Nothing here talks to the network.

Values: when data/sim_snapshot.json exists (real readings taken on the beamline by
tools/beamline_check.py, Run_Beamline_Check.bat), every device and attribute in it shows its
real value, unit, format and state; measured values (read only) wander a little around it
(pressures +-3 %, the rest +-0.2 %), set-points stay as they were; a device or attribute that
did not answer on the beamline does not answer here either. Everything not in the snapshot is
invented as before: valves answer Open/Close, pressures wander around 1e-9 mbar, and so on.
The snapshot is switched off with the environment variable ANTARES_SIM_SNAPSHOT=off (the tests do).
"""
import json
import math
import os
import random
import re
import threading
import time

from .units import clean_unit

_VALVE_HINTS = ("/vs.", "/ve.", "/vv.", "/vr.", "valve", "obx", "shutter", "/pss")
SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data",
                             "sim_snapshot.json")


def load_snapshot(path=None):
    """{device.lower(): {...}} of the snapshot file, and when it was taken; ({}, None) if there is none."""
    if os.environ.get("ANTARES_SIM_SNAPSHOT", "").strip().lower() in ("off", "0", "no", "false"):
        return {}, None
    path = path or SNAPSHOT_FILE
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}, None
    return {k.lower(): v for k, v in (data.get("devices") or {}).items()}, data.get("taken")


class SimulatedFailure(Exception):
    """A read that also failed on the beamline when the snapshot was taken."""


class SimBackend(object):
    name = "simulation"
    host = "simulation"
    host_source = "simulation"
    writes_allowed = None                   # set by Gateway; the simulation does not need it

    def __init__(self, project=None, snapshot=None):
        self._lock = threading.Lock()
        self._state = {}
        self._written = {}
        self._moving = {}
        self._models = {}
        for item in (project or {}).get("equipment", {}).values():
            if item.get("device"):
                self._models[item["device"].lower()] = item.get("type", "")
        self._t0 = time.time()
        self._snap, self.snapshot_taken = load_snapshot(snapshot) if snapshot is not False else ({}, None)
        if self.snapshot_taken:
            self.host_source = "simulation (real readings of %s)" % self.snapshot_taken

    def _snapshot_attr(self, device, attribute):
        entry = self._snap.get(device.lower())
        if entry is None:
            return None, None
        if entry.get("error"):
            raise SimulatedFailure("[simulated] %s did not answer on the beamline: %s" % (device, entry["error"]))
        return entry, (entry.get("attributes") or {}).get(attribute.lower())

    MEASURED_UNITS = ("mbar", "a", "ma", "ua", "na", "ampere", "v", "kv", "w", "k", "degc", "°c", "c")
    MEASURED_NAMES = ("pressure", "current", "temperature", "temp", "voltage", "power", "intensity", "flux")

    def _wobble(self, key, spec):
        """A MEASURED value (pressure, current, temperature, voltage, power: by unit or name) moves a little
        around the real one; settings, positions, scales, texts and set-points stay exactly as read."""
        value = spec.get("value")
        if not isinstance(value, float) or spec.get("writable"):
            return value
        unit = str(spec.get("unit") or "").strip().lower()
        if unit not in self.MEASURED_UNITS and not any(n in key[1] for n in self.MEASURED_NAMES):
            return value
        phase = (hash(key) & 0xFFFF) / 1000.0
        s = math.sin((time.time() - self._t0) / 4.0 + phase)
        if "mbar" in str(spec.get("unit", "")).lower() or "pressure" in key[1]:
            return value * (1.0 + 0.03 * s)
        return value + abs(value) * 0.002 * s

    def _is_valve(self, device):
        d = device.lower()
        return "valve" in self._models.get(d, "").lower() or any(h in d for h in _VALVE_HINTS)

    def _check(self, device):
        if not device or device.count("/") != 2:
            raise ValueError("'%s' is not a Tango device name" % device)

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0                            # no connection to release

    def open_connections(self):
        return 0

    # ---- reading ---------------------------------------------------------
    def read_state(self, device):
        self._check(device)
        d = device.lower()
        entry, _ = self._snapshot_attr(device, "state")
        with self._lock:
            if d in self._moving and time.time() >= self._moving[d][0]:
                self._state[d] = self._moving.pop(d)[1]
            if d in self._moving:
                state = "MOVING"
            elif d in self._state:
                state = self._state[d]
            elif entry is not None and entry.get("state"):
                return entry["state"], "[simulated: beamline reading of %s] %s" % (self.snapshot_taken,
                                                                                  entry.get("status", ""))
            elif self._is_valve(d):
                state = "OPEN" if (hash(d) % 5) else "CLOSE"
            else:
                state = "ON" if (hash(d) % 11) else "STANDBY"
        return state, "[simulated] %s is %s" % (device, state)

    def read_attribute(self, device, attribute):
        self._check(device)
        key = (device.lower(), attribute.lower())
        a = attribute.lower()
        rnd = random.Random(hash(key) & 0xFFFF)
        t = time.time() - self._t0
        wobble = 1 + 0.05 * math.sin(t / 3.0 + rnd.random() * 6)
        out = {"quality": "VALID", "unit": "", "format": "%6.3f", "label": attribute,
               "writable": True, "w_value": self._written.get(key)}
        _entry, spec = self._snapshot_attr(device, attribute)
        if spec is not None:                            # the real reading of the beamline
            if spec.get("error"):
                raise SimulatedFailure("[simulated] %s/%s was not readable on the beamline: %s"
                                       % (device, attribute, spec["error"]))
            out.update(unit=clean_unit(spec.get("unit", ""), attribute), format=spec.get("format") or out["format"],
                       quality=spec.get("quality", "VALID"), writable=bool(spec.get("writable", True)))
            out["value"] = self._written[key] if key in self._written else self._wobble(key, spec)
            return out
        if key in self._written:
            out["value"] = self._written[key]
        elif a.startswith(("is", "has", "enable")) or a.endswith(("enabled", "locked", "ready")):
            out["value"] = False
            out["format"] = "%s"
        elif "pressure" in a or a in ("vacuum",):
            out.update(value=rnd.uniform(1, 9) * 10 ** rnd.choice([-10, -9, -9, -8]) * wobble,
                       unit="mbar", format="%.2e", writable=False)
        elif "temp" in a:
            out.update(value=rnd.uniform(20, 30) * wobble, unit="degC", format="%.1f", writable=False)
        elif "current" in a:
            out.update(value=rnd.uniform(0, 5) * wobble, unit="A", format="%.3f")
        elif "voltage" in a:
            out.update(value=rnd.uniform(0, 7) * wobble, unit="kV", format="%.2f")
        elif any(s in a for s in ("status", "name", "mode", "file", "path", "message", "info")):
            out.update(value="[sim] %s" % attribute, format="%s")
        else:
            out.update(value=rnd.uniform(-10, 10), unit="")
        return out

    def list_attributes(self, device):
        self._check(device)
        entry = self._snap.get(device.lower())
        if entry and entry.get("attributes"):
            return ["State", "Status"] + [a.get("name", k) for k, a in sorted(entry["attributes"].items())]
        return ["State", "Status", "pressure", "temperature", "current", "voltage"]

    def list_commands(self, device):
        self._check(device)
        if self._is_valve(device):
            return [("State", "DevVoid"), ("Status", "DevVoid"), ("Open", "DevVoid"), ("Close", "DevVoid")]
        out = [("State", "DevVoid"), ("Status", "DevVoid"), ("On", "DevVoid"), ("Off", "DevVoid"),
               ("Init", "DevVoid")]
        if re.search(r"mt[-_]", device.lower()):       # a motor axis: the commands of the homing
            out += [("InitializeReferencePosition", "DevVoid"), ("Forward", "DevVoid"), ("Backward", "DevVoid"),
                    ("DefinePosition", "DevDouble"), ("Stop", "DevVoid")]
        return out

    def read_property(self, device, name):
        return "[sim] %s" % name

    # ---- acting ----------------------------------------------------------
    def command(self, device, name, argument=None):
        self._check(device)
        target = {"open": "OPEN", "close": "CLOSE", "on": "ON", "off": "OFF", "start": "RUNNING",
                  "stop": "STANDBY", "standby": "STANDBY", "init": "ON", "insert": "INSERT",
                  "extract": "EXTRACT", "stopall": "STANDBY", "endrecording": "STANDBY"}.get(name.lower())
        lower = name.lower()
        if lower in ("initializereferenceposition", "forward", "backward"):     # homing of a motor axis
            with self._lock:                    # a reference ends at home, Forward / Backward on a limit (ALARM)
                self._moving[device.lower()] = (time.time() + 0.3, "STANDBY" if lower.startswith("init") else "ALARM")
            return None
        if lower == "defineposition":
            self._written[(device.lower(), "position")] = float(argument)
            return None
        if name.lower() in ("stop", "stopall"):
            with self._lock:
                self._moving.pop(device.lower(), None)
            return None
        if target:
            with self._lock:
                self._moving[device.lower()] = (time.time() + 1.5, target)
        return None

    def write_attribute(self, device, attribute, value):
        self._check(device)
        self._written[(device.lower(), attribute.lower())] = value
        if device.lower() == "i12-m-cx1/ex/pi" and attribute.lower() in ("x", "y", "z"):
            # the piezo parser: Xmao / Ymao / Zmao are the value written read back (srv12 2026-12-07)
            self._written[(device.lower(), attribute.lower() + "mao")] = value
        if attribute.lower() in ("position", "energy", "x", "y", "z", "gap", "phase"):
            with self._lock:
                self._moving[device.lower()] = (time.time() + 0.4, "STANDBY")
