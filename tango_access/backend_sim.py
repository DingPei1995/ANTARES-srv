# -*- coding: utf-8 -*-
"""
Simulated backend: fake devices, so the interface can be checked on any
computer. Nothing here talks to the network.

Values are invented. They only make the screens look alive:
valves answer Open/Close, pressures wander around 1e-9 mbar, and so on.
"""
import math
import random
import threading
import time

_VALVE_HINTS = ("/vs.", "/ve.", "/vv.", "/vr.", "valve", "obx", "shutter", "/pss")


class SimBackend(object):
    name = "simulation"
    host = "simulation"
    host_source = "simulation"
    writes_allowed = None                   # set by Gateway; the simulation does not need it

    def __init__(self, project=None):
        self._lock = threading.Lock()
        self._state = {}
        self._written = {}
        self._moving = {}
        self._models = {}
        for item in (project or {}).get("equipment", {}).values():
            if item.get("device"):
                self._models[item["device"].lower()] = item.get("type", "")
        self._t0 = time.time()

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
        with self._lock:
            if d in self._moving and time.time() >= self._moving[d][0]:
                self._state[d] = self._moving.pop(d)[1]
            if d in self._moving:
                state = "MOVING"
            elif d in self._state:
                state = self._state[d]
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
        return ["State", "Status", "pressure", "temperature", "current", "voltage"]

    def list_commands(self, device):
        self._check(device)
        if self._is_valve(device):
            return [("State", "DevVoid"), ("Status", "DevVoid"), ("Open", "DevVoid"), ("Close", "DevVoid")]
        return [("State", "DevVoid"), ("Status", "DevVoid"), ("On", "DevVoid"), ("Off", "DevVoid"),
                ("Init", "DevVoid")]

    def read_property(self, device, name):
        return "[sim] %s" % name

    # ---- acting ----------------------------------------------------------
    def command(self, device, name, argument=None):
        self._check(device)
        target = {"open": "OPEN", "close": "CLOSE", "on": "ON", "off": "OFF", "start": "RUNNING",
                  "stop": "STANDBY", "standby": "STANDBY", "init": "ON", "insert": "INSERT",
                  "extract": "EXTRACT", "stopall": "STANDBY", "endrecording": "STANDBY"}.get(name.lower())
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
        if attribute.lower() in ("position", "energy", "x", "y", "z", "gap", "phase"):
            with self._lock:
                self._moving[device.lower()] = (time.time() + 0.4, "STANDBY")
