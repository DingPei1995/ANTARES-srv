# -*- coding: utf-8 -*-
"""
The saved trends to choose from when the Trend opens (owner, 2026-12-16: "choose what to read when the trend opens,
not look for the folder and open a config step by step").

Two kinds, both in config/trends/library/ (copied from the beamline's own folders, Test-data repository):

    atk/     the ATK Trend's own settings files ("Save configuration" of the Trends window: Config_Trends): opened
             as they are by the ATK Trend; turned into curves for this program's trend window
    lists/   lists of attributes, one "domain/family/member/attribute" a line, "# ..." a comment (the ATK Tuning
             panel's files: ConfigTuning): a trend is made of them (pressures on the left axis, logarithmic; the other
             values on the right)

catalogue() lists them with their curves; settings_file(entry) gives the ATK settings file to open; trend_config(entry)
the configuration of this program's trend window (ui/trend.py apply_config). Only reading: a trend never writes.
New files dropped into these folders appear in the list (no code to change).
"""
import glob
import os
import re

from . import atk_trend

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBRARY = os.path.join(ROOT, "config", "trends", "library")
ATTRIBUTE = re.compile(r"^[\w.\-]+/[\w.\-]+/[\w.\-]+/[\w.\-]+$")
COLOURS = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#8c564b", "#e377c2", "#7f7f7f",
           "#bcbd22", "#000000", "#0000ff"]


def _rgb_hex(text):
    try:
        r, g, b = (int(x) for x in str(text).split(",")[:3])
        return "#%02x%02x%02x" % (r, g, b)
    except ValueError:
        return None


def _value(raw):
    raw = raw.strip()
    return raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] == "'" else raw


def parse_atk(path):
    """{key: value} of an ATK Trend settings file, and its curves [{"device", "attribute", "axis", "color",
    "width"}] (dv<i>_selected: 2 = left axis y1, 3 = right axis y2, 1 = x)."""
    values = {}
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if ":" in line:
                key, _, raw = line.rstrip("\n").partition(":")
                values[key.strip()] = _value(raw)
    curves = []
    for i in range(int(values.get("dv_number", "0") or 0)):
        name = values.get("dv%d_name" % i, "")
        if not ATTRIBUTE.match(name):
            continue
        device, attribute = name.rsplit("/", 1)
        axis = {"3": "y2", "1": "x"}.get(values.get("dv%d_selected" % i, "2"), "y1")
        curves.append({"device": device.lower(), "attribute": attribute, "axis": axis,
                       "color": _rgb_hex(values.get("dv%d_linecolor" % i)) or COLOURS[i % len(COLOURS)],
                       "width": float(values.get("dv%d_linewidth" % i, "2") or 2)})
    return values, curves


def parse_list(path):
    """[(comment above, "domain/family/member/attribute")] of an attribute list."""
    out, comment = [], ""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            if text.startswith("#"):
                comment = text.lstrip("#").strip() or comment
                continue
            name = text.split()[0]
            if ATTRIBUTE.match(name):
                out.append((comment, name))
    return out


def _title(path, kind):
    name = os.path.splitext(os.path.basename(path))[0] if kind == "atk" else os.path.basename(path)
    name = re.sub(r"^(?i:configtuning)_?", "", name)
    folder = os.path.basename(os.path.dirname(path))
    title = name.replace("_", " ").strip()
    return ("%s - %s" % (folder, title)) if folder not in ("atk", "lists") else title


def _is_pressure(attribute):
    return attribute.lower() == "pressure"


def catalogue(library=LIBRARY, known=None):
    """Every saved trend: [{"id", "title", "kind" ("atk" / "list"), "path", "curves", "unknown"}], sorted by kind
    and title. known: the set of "device/attribute" (lower case) of the Tango library, to flag the curves that no
    longer exist (None: not checked)."""
    entries = []
    for path in sorted(glob.glob(os.path.join(library, "atk", "**", "*.txt"), recursive=True)):
        values, curves = parse_atk(path)
        graph = values.get("graph_title", "")
        title = _title(path, "atk")
        if graph and graph.lower() != "null" and graph.lower() not in title.lower():
            title += " (%s)" % graph
        entries.append({"id": "atk:" + os.path.relpath(path, os.path.join(library, "atk")), "title": title,
                        "kind": "atk", "path": path, "curves": curves,
                        "refresh_s": float(values.get("refresh_time", "1000") or 1000) / 1000.0,
                        "axes": {a: {"log": values.get("%sscale" % a) == "1",
                                     "auto": values.get("%sautoscale" % a, "true") != "false",
                                     "min": float(values.get("%smin" % a, "0") or 0),
                                     "max": float(values.get("%smax" % a, "1") or 1)} for a in ("y1", "y2")}})
    for path in sorted(p for p in glob.glob(os.path.join(library, "lists", "**", "*"), recursive=True)
                       if os.path.isfile(p) and not p.endswith("~")):
        items = parse_list(path)
        if not items:
            continue
        curves = []
        for i, (comment, name) in enumerate(items):
            device, attribute = name.rsplit("/", 1)
            curves.append({"device": device.lower(), "attribute": attribute, "label": comment,
                           "axis": "y1" if _is_pressure(attribute) else "y2", "color": COLOURS[i % len(COLOURS)],
                           "width": 2.0})
        has_pressure = any(c["axis"] == "y1" for c in curves)
        entries.append({"id": "list:" + os.path.relpath(path, os.path.join(library, "lists")),
                        "title": _title(path, "list"), "kind": "list", "path": path, "curves": curves,
                        "refresh_s": 1.0, "axes": {"y1": {"log": has_pressure, "auto": True},
                                                   "y2": {"log": False, "auto": True}}})
    entries = [e for e in entries if e["curves"]]        # a file saved without any curve: nothing to choose
    for entry in entries:
        entry["unknown"] = [] if known is None else [
            "%s/%s" % (c["device"], c["attribute"]) for c in entry["curves"]
            if "%s/%s" % (c["device"], c["attribute"].lower()) not in known]
    return entries


def known_attributes():
    """{"device/attribute"} (lower case) of the newest Tango library, or None when there is none."""
    try:
        from acquisition import data_format
        found = data_format.library_attributes()
    except Exception:                                   # noqa: BLE001
        return None
    return {"%s/%s" % (d, a.lower()) for d, a, _ in found} or None


def find(entry_id, library=LIBRARY):
    return next((e for e in catalogue(library) if e["id"] == entry_id), None)


def settings_file(entry):
    """The ATK settings file to open: the saved file itself, or one made of an attribute list."""
    if entry["kind"] == "atk":
        return entry["path"]
    text = atk_trend.settings_text(entry["curves"], entry.get("refresh_s", 1.0), entry.get("axes"), entry["title"])
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", entry["title"])[:60]
    return atk_trend.write_settings(text, "list_%s.txt" % safe)


def trend_config(entry):
    """The configuration of this program's trend window (ui/trend.py apply_config)."""
    return {"type": "antares-trend", "version": 1, "interval_s": max(0.2, entry.get("refresh_s", 1.0)),
            "span_min": 0.0, "axes": {a: dict({"log": False, "auto": True, "min": 0.0, "max": 1.0},
                                              **(entry.get("axes") or {}).get(a, {})) for a in ("y1", "y2")},
            "curves": [{"device": c["device"], "attribute": c["attribute"],
                        "axis": c["axis"] if c["axis"] in ("y1", "y2") else "y1", "label": c.get("label", ""),
                        "color": c.get("color"), "width": c.get("width", 2.0), "enabled": True}
                       for c in entry["curves"]]}
