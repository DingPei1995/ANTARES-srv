# -*- coding: utf-8 -*-
"""Colour of a pressure reading -> a level ("good", "alarm", "warning", "bad", "unknown").

config/vacuum.json "mode":
  "coox" (default): as COOX, the Tango quality of the reading only: VALID -> good (green), ALARM / WARNING -> alarm
         (orange), no value / INVALID -> unknown (grey). The quality is set by the alarm limits of the attribute
         configuration in the Tango database (min_alarm / max_alarm, min_warning / max_warning): orange outside them,
         also when the pressure is LOWER than min_alarm. Found on srv11, 2026-11-30 (tools/check_vacuum_colours.py of
         ANTARES-srv): 13 of the 34 gauges and ion pumps have such limits, the others are always green; the device
         thresholds alarmPressure / prealarmPressure are those of the interlocks, not of the colour.
  "limits": the limits of this file (good_below / warn_below: green / yellow / red), the Tango quality making it worse.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_cache = {}


def load():
    path = os.path.join(HERE, "vacuum.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"mode": "coox", "default": {"good_below": 5e-9, "warn_below": 1e-7}, "by_type": {}, "by_device": {}}
    if _cache.get("mtime") != mtime:
        with open(path, "r", encoding="utf-8") as fh:
            _cache["data"] = json.load(fh)
        _cache["mtime"] = mtime
    return _cache["data"]


def mode():
    return "limits" if load().get("mode") == "limits" else "coox"


def limits(device, equipment_type=""):
    config = load()
    by_device = {k.lower(): v for k, v in config.get("by_device", {}).items()}
    return (by_device.get(str(device).lower()) or config.get("by_type", {}).get(equipment_type)
            or config.get("default") or {"good_below": 5e-9, "warn_below": 1e-7})


def level(value, device, equipment_type="", quality="VALID"):
    """Level of a pressure reading (see the module text)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
        return "unknown"
    if quality == "INVALID":
        return "unknown"
    if mode() == "coox":
        return "alarm" if quality in ("ALARM", "WARNING") else "good"
    lim = limits(device, equipment_type)
    result = "good" if value < lim["good_below"] else ("warning" if value < lim["warn_below"] else "bad")
    if quality == "ALARM":
        return "bad"
    if quality == "WARNING" and result == "good":
        return "warning"
    return result


def describe(device, equipment_type="", alarms=None):
    """The rule of the colour, for a tooltip. alarms: the alarm limits of the attribute (reading "alarms")."""
    if mode() == "coox":
        if alarms is None:
            return "as COOX: orange when Tango says ALARM / WARNING (alarm limits of the attribute configuration)"
        parts = []
        for low, high, what in (("min_alarm", "max_alarm", "alarm"), ("min_warning", "max_warning", "warning")):
            if alarms.get(low) is not None or alarms.get(high) is not None:
                parts.append("%s outside %s .. %s" % (what, "%.1e" % alarms[low] if alarms.get(low) is not None
                                                      else "-", "%.1e" % alarms[high] if alarms.get(high) is not None
                                                      else "-"))
        return ("as COOX: orange when %s (Tango attribute configuration)" % "; ".join(parts) if parts else
                "as COOX: no alarm limits set in Tango for this attribute: always green")
    lim = limits(device, equipment_type)
    return "green < %.1e <= yellow < %.1e <= red   (config/vacuum.json)" % (lim["good_below"], lim["warn_below"])
