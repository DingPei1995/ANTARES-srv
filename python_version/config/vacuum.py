# -*- coding: utf-8 -*-
"""Pressure limits of config/vacuum.json -> a level ("good", "warning", "bad", "unknown")."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_cache = {}


def load():
    path = os.path.join(HERE, "vacuum.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"default": {"good_below": 5e-9, "warn_below": 1e-7}, "by_type": {}, "by_device": {}}
    if _cache.get("mtime") != mtime:
        with open(path, "r", encoding="utf-8") as fh:
            _cache["data"] = json.load(fh)
        _cache["mtime"] = mtime
    return _cache["data"]


def limits(device, equipment_type=""):
    config = load()
    by_device = {k.lower(): v for k, v in config.get("by_device", {}).items()}
    return (by_device.get(str(device).lower()) or config.get("by_type", {}).get(equipment_type)
            or config.get("default") or {"good_below": 5e-9, "warn_below": 1e-7})


def level(value, device, equipment_type="", quality="VALID"):
    """Level of a pressure. The Tango quality can only make it worse."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
        return "unknown"
    lim = limits(device, equipment_type)
    result = "good" if value < lim["good_below"] else ("warning" if value < lim["warn_below"] else "bad")
    if quality == "ALARM":
        return "bad"
    if quality == "WARNING" and result == "good":
        return "warning"
    if quality == "INVALID":
        return "unknown"
    return result


def describe(device, equipment_type=""):
    lim = limits(device, equipment_type)
    return "green < %.1e <= yellow < %.1e <= red   (config/vacuum.json)" % (lim["good_below"], lim["warn_below"])
