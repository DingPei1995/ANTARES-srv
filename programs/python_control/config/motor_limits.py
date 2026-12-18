# -*- coding: utf-8 -*-
"""
Limits of the values typed in the panels, set by hand by the beamline staff (owner, 2026-12-11): the staff card
"Motor limits" of the main panel (ui/motor_limits.py, staff mode only). OFF by default: nothing changes until a staff
member switches them on there.

What they cover: every value that can be typed in a panel (a numeric set-point of config/layout.json), keyed by
"device/attribute" (lower case): the positions of the motors of the beamline optics (M1, slits, monochromator,
Wolter mirrors), of the main chamber (ZP, OSA, capillary, pinhole, sample stage, piezo) and of the prep chamber, and the
beamline / monochromator / undulator set-points (energies, gaps, exit slit, currents).

They limit the VALUES TYPED, nothing else. Switched on, the limits of an entry (min and/or max; empty = no limit on
that side) are used
  * by the set-point fields of every panel (widgets/base.py Scope.write): a value outside is refused before the
    confirmation box, nothing is sent;
  * by Data acquisition's scan forms (acquisition/engine.py load_config): they replace motors.axes.<axis>.limits of
    config/acquisition.json for the axes on the same device/attribute.
The anti-collision check (acquisition/preflight.py, the Beamtime Assistant's control/safety.py) is a separate
double check before a move or a scan runs; it does not use these limits and these limits do not repeat it.

Defaults: config/motor_limits.json (what is known: the scan limits of acquisition.json, the travel of SN, the Tango
database read on srv12; null where nothing is known). What the staff saves goes to ~/.antares_motor_limits.json (the
home folder is shared by srv11 and srv12), or the file named by ANTARES_MOTOR_LIMITS_FILE; the repository file is
never written (git pull never stops).
"""
import copy
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = os.path.join(HERE, "motor_limits.json")
ACQUISITION = os.path.join(HERE, "acquisition.json")
INFO = ("panel", "group", "label", "unit")

_cache = {}


def path():
    return os.environ.get("ANTARES_MOTOR_LIMITS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                       ".antares_motor_limits.json")


def key(device, attribute):
    return ("%s/%s" % (device, attribute or "position")).lower()


def _number(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return float(value)


def _read(name):
    try:
        stamp = os.path.getmtime(name)
    except OSError:
        return None
    hit = _cache.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        with open(name, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    _cache[name] = (stamp, data)
    return data


def _axes():
    """{axis of Data acquisition: its device/attribute key} (config/acquisition.json motors.axes)."""
    data = _read(ACQUISITION) or {}
    return {axis: key(spec["device"], spec.get("attribute")) for axis, spec in
            ((data.get("motors") or {}).get("axes") or {}).items() if spec.get("device")}


def defaults():
    """The defaults of the repository: {"enabled": False, "limits": {device/attribute: {"panel", "group", "label",
    "unit", "min", "max", "source"}}}."""
    data = _read(DEFAULTS) or {}
    return {"enabled": False, "limits": copy.deepcopy(data.get("limits") or {})}


def load():
    """The limits in use: the defaults with what the staff saved over them. {"enabled", "limits", "time", "by"}."""
    out = defaults()
    saved = _read(path())
    if isinstance(saved, dict):
        out["enabled"] = bool(saved.get("enabled", False))
        axes = _axes()
        for name, spec in (saved.get("limits") or saved.get("axes") or {}).items():
            if not isinstance(spec, dict):
                continue
            name = axes.get(name, name).lower()             # an axis name (first version of the card): its key
            entry = out["limits"].setdefault(name, {})
            for side in ("min", "max"):
                if side in spec:
                    entry[side] = spec[side]
            entry["source"] = spec.get("source") or "typed by the staff"
        out["time"], out["by"] = saved.get("time", ""), saved.get("by", "")
    return out


def save(enabled, limits, by=""):
    """Save the staff's limits: enabled (bool), limits {device/attribute: (min, max)} (None or "": no limit on that
    side). ValueError for a min not below its max. Returns what load() gives now."""
    clean = {}
    for name, (low, high) in limits.items():
        low, high = _number(low), _number(high)
        if low is not None and high is not None and not low < high:
            raise ValueError("%s: the min (%g) must be below the max (%g)" % (name, low, high))
        clean[name.lower()] = {"min": low, "max": high, "source": "typed by the staff"}
    target = path()
    folder = os.path.dirname(target)
    if folder:
        os.makedirs(folder, exist_ok=True)
    import socket
    tmp = "%s.%s.%d.tmp" % (target, socket.gethostname().split(".")[0], os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"enabled": bool(enabled), "limits": clean, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by},
                  fh, indent=1)
    os.replace(tmp, target)
    _cache.pop(target, None)
    return load()


def limits(data=None):
    """{device/attribute: (min or None, max or None)} of the entries with at least one limit, when switched on; {}
    when off."""
    data = data or load()
    if not data.get("enabled"):
        return {}
    out = {}
    for name, spec in data["limits"].items():
        try:
            low, high = _number(spec.get("min")), _number(spec.get("max"))
        except (TypeError, ValueError):
            continue
        if low is not None or high is not None:
            out[name] = (low, high)
    return out


def apply(config):
    """Data acquisition's configuration with the staff's limits (when switched on) in motors.axes.<axis>.limits. A
    side left empty keeps the limit of acquisition.json on that side (else no limit there)."""
    found = limits()
    if not found:
        return config
    big = 1e12
    for axis, spec in ((config.get("motors") or {}).get("axes") or {}).items():
        name = key(spec.get("device", ""), spec.get("attribute"))
        if name not in found:
            continue
        low, high = found[name]
        old = spec.get("limits") or [None, None]
        known = None not in old
        low = (min(old) if known else -big) if low is None else low
        high = (max(old) if known else big) if high is None else high
        spec["limits"] = [low, high]
        spec["limits_from"] = "staff (config/motor_limits.py)"
    return config


def entries(layout):
    """The values that can be typed in the panels of a resolved layout (config/layout.py resolve), in the order of the
    panels: [(device/attribute, {"panel", "group", "label", "unit"})] (Homing left out: its motors are elsewhere)."""
    from config import layout as layout_config
    out, seen = [], set()
    for panel in layout.get("panels", []):
        if panel.get("kind") == "homing":
            continue
        for group in layout_config.walk(panel.get("groups", [])):
            for device in group.get("devices", []):
                if device.get("readonly"):
                    continue
                for attr in device.get("attrs", []):
                    if not (attr.get("editable") and attr.get("kind") == "number"):
                        continue
                    name = key(device["device"], attr["name"])
                    if name in seen:
                        continue
                    seen.add(name)
                    label = device.get("label") or device["device"]
                    if attr["name"].lower() != "position":
                        label = "%s %s" % (label, attr["name"])
                    out.append((name, {"panel": panel.get("title", ""), "group": group.get("title") or "",
                                       "label": label}))
    return out


def refusal(device, attribute, value):
    """Why a value typed for device/attribute is refused by the staff's limits, or None (allowed; also when they are
    off, when this entry has no limit or the value is not a number)."""
    import math
    found = limits()
    name = key(device, attribute)
    if name not in found:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    low, high = found[name]
    if math.isnan(x) or math.isinf(x):
        return "%s/%s = %r is not a finite number (limits set by the staff: %s .. %s): not sent." % (
            device, attribute, value, "-" if low is None else "%g" % low, "-" if high is None else "%g" % high)
    if (low is not None and x < low) or (high is not None and x > high):
        return "%s/%s = %g is outside the limits set by the staff (%s .. %s): not sent." % (
            device, attribute, x, "-" if low is None else "%g" % low, "-" if high is None else "%g" % high)
    return None
