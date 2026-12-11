# -*- coding: utf-8 -*-
"""
Motor limits typed by hand by the beamline staff (owner, 2026-12-11): the staff card "Motor limits" of the main panel
(ui/motor_limits.py, staff mode only). OFF by default: nothing changes until a staff member switches them on there.

They limit the VALUES TYPED in the panels (owner, 2026-12-11), nothing else. Switched on, the limits of an axis (min
and/or max; empty = no limit on that side) are used
  * by the set-point fields of every panel (widgets/base.py Scope.write): a value outside is refused before the
    confirmation box, nothing is sent;
  * by Data acquisition's scan forms (acquisition/engine.py load_config): they replace motors.axes.<axis>.limits of
    config/acquisition.json (the limits of the values typed in a scan window).
The anti-collision check (acquisition/preflight.py, the Beamtime Assistant's control/safety.py) is a separate
double check before a move or a scan runs; it does not use these limits and these limits do not repeat it.

Defaults: config/motor_limits.json (what is known: the scan limits of acquisition.json, the travel of SN, the limits
in the Tango database read on srv12 on 2026-12-07; null where nothing is known). What the staff saves goes to
~/.antares_motor_limits.json (the home folder is shared by srv11 and srv12), or the file named by
ANTARES_MOTOR_LIMITS_FILE; the repository file is never written (git pull never stops).
"""
import copy
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = os.path.join(HERE, "motor_limits.json")
ACQUISITION = os.path.join(HERE, "acquisition.json")

_cache = {}


def path():
    return os.environ.get("ANTARES_MOTOR_LIMITS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                       ".antares_motor_limits.json")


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


def defaults():
    """The defaults of the repository: {"enabled": False, "axes": {axis: {"min", "max", "source"}}}."""
    data = _read(DEFAULTS) or {}
    return {"enabled": False, "axes": copy.deepcopy(data.get("axes") or {})}


def load():
    """The limits in use: the defaults, with what the staff saved over them. {"enabled", "axes", "time", "by"}."""
    out = defaults()
    saved = _read(path())
    if isinstance(saved, dict):
        out["enabled"] = bool(saved.get("enabled", False))
        for axis, spec in (saved.get("axes") or {}).items():
            if isinstance(spec, dict):
                entry = out["axes"].setdefault(axis, {})
                for key in ("min", "max"):
                    if key in spec:
                        entry[key] = spec[key]
                entry["source"] = spec.get("source") or "typed by the staff"
        out["time"], out["by"] = saved.get("time", ""), saved.get("by", "")
    return out


def save(enabled, axes, by=""):
    """Save the staff's limits: enabled (bool), axes {axis: (min, max)} (None: no limit on that side). ValueError
    for a min not below its max. Returns what load() gives now."""
    clean = {}
    for axis, (low, high) in axes.items():
        low, high = _number(low), _number(high)
        if low is not None and high is not None and not low < high:
            raise ValueError("%s: the min (%g) must be below the max (%g)" % (axis, low, high))
        clean[axis] = {"min": low, "max": high, "source": "typed by the staff"}
    target = path()
    folder = os.path.dirname(target)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(target + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"enabled": bool(enabled), "axes": clean, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by},
                  fh, indent=1)
    os.replace(target + ".tmp", target)
    _cache.pop(target, None)
    return load()


def limits(data=None):
    """{axis: (min or None, max or None)} of the axes with at least one limit, when switched on; {} when off."""
    data = data or load()
    if not data.get("enabled"):
        return {}
    out = {}
    for axis, spec in data["axes"].items():
        try:
            low, high = _number(spec.get("min")), _number(spec.get("max"))
        except (TypeError, ValueError):
            continue
        if low is not None or high is not None:
            out[axis] = (low, high)
    return out


def apply(config):
    """Data acquisition's configuration with the staff's limits (when switched on) in motors.axes.<axis>.limits. A
    side left empty keeps the limit of acquisition.json on that side (else the other side's only)."""
    found = limits()
    axes = (config.get("motors") or {}).get("axes") or {}
    for axis, (low, high) in found.items():
        spec = axes.get(axis)
        if spec is None:
            continue
        old = spec.get("limits") or [None, None]
        old_low = min(old) if None not in old else None
        old_high = max(old) if None not in old else None
        low = old_low if low is None else low
        high = old_high if high is None else high
        big = 1e12
        spec["limits"] = [low if low is not None else -big, high if high is not None else big]
        spec["limits_from"] = "staff (config/motor_limits.py)"
    return config


def _axes_of_devices():
    data = _read(ACQUISITION) or {}
    out = {}
    for axis, spec in ((data.get("motors") or {}).get("axes") or {}).items():
        if spec.get("device"):
            out[(spec["device"].lower(), str(spec.get("attribute") or "position").lower())] = axis
    return out


def refusal(device, attribute, value):
    """Why a value typed for device/attribute is refused by the staff's limits, or None (allowed; also when they are
    off, when this attribute is no motor position or the value is not a number)."""
    found = limits()
    if not found:
        return None
    axis = _axes_of_devices().get((str(device).lower(), str(attribute).lower()))
    if axis is None or axis not in found:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    low, high = found[axis]
    if (low is not None and x < low) or (high is not None and x > high):
        return "%s = %g is outside the motor limits set by the staff (%s .. %s): not sent." % (
            axis, x, "-" if low is None else "%g" % low, "-" if high is None else "%g" % high)
    return None
