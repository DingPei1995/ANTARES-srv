# -*- coding: utf-8 -*-
"""
Reads config/layout.json: the panels of the main panel and, for each panel,
its groups of devices. No Qt here: used by the windows, the API and
tools/print_tree.py.

resolve(data) -> {"panels": [panel, ...], "unclassified": [device entries],
                  "excluded": [{"device", "reason"}], "exclusive": {...}}
panel = {"id", "title", "description", "kind", "columns", "staff", "groups": [group]}
group = {"id", "path", "title", "note", "devices": [device entries], "children": [groups],
         "presets", "instructions", "exclusive", "option", "readonly", "stop", "popup",
         "picture", "picture2", "span", "wide"}
A device entry is the entry of data/interface.json plus "label" (name to show),
"place" (valves) and "readonly"; its attributes and commands are already
filtered by the "attrs" / "hide_commands" options of the group.
"""
import fnmatch
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))


def load_layout_file():
    path = os.path.join(HERE, "layout.json")
    if not os.path.exists(path):
        return {"panels": [], "exclusive": {}, "labels": {}, "exclude": []}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _natural(text):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text)]


def label_of(layout, device, fallback=""):
    labels = {k.lower(): v for k, v in layout.get("labels", {}).items()}
    return labels.get(str(device).lower(), fallback)


def excluded_reason(layout, key):
    for rule in layout.get("exclude", []):
        if fnmatch.fnmatch(key, rule["pattern"].lower()):
            return rule.get("reason", "excluded")
    return None


def _elsewhere(layout, key):
    for rule in layout.get("exclude", []):
        if fnmatch.fnmatch(key, rule["pattern"].lower()):
            return bool(rule.get("elsewhere"))
    return False


def resolve(data, layout=None):
    layout = layout or load_layout_file()
    labels = {k.lower(): v for k, v in layout.get("labels", {}).items()}
    places = {}                                     # valves: which chambers they separate
    for e in data.get("equipment", {}).values():
        link = e.get("connects")
        if link:
            places[e["device"].lower()] = "%s | %s" % (link["upstream"], link["downstream"])
        elif e.get("role"):
            places[e["device"].lower()] = e["role"]
    keys = sorted(data["devices"], key=_natural)
    taken = set()
    current = {"homing": False}                     # the panel being built (homing keeps every command)

    def entry_of(key, spec):
        entry = dict(data["devices"][key])
        only = {k.lower(): v for k, v in (spec.get("attrs") or {}).items()}.get(key)
        attrs = [dict(a) for a in entry["attrs"] if "/" not in a["name"]]     # drop mis-extracted names
        if only is not None:
            wanted = [n.lower() for n in only]
            attrs = sorted((a for a in attrs if a["name"].lower() in wanted),
                           key=lambda a: wanted.index(a["name"].lower()))
        hidden = [c.lower() for c in spec.get("hide_commands", [])]
        if not current["homing"]:                           # e.g. "Init": hidden everywhere except Homing
            hidden += [c.lower() for c in layout.get("hide_commands_everywhere", [])]
        commands, stops = [], []
        for command in entry["commands"]:
            if command["name"].lower() in hidden:
                continue
            if command["name"].lower().startswith("stop"):  # never a button of its own: part of the group's STOP
                stops.append(command["name"])
                continue
            command = dict(command)
            if not command.get("label", "").strip():        # COOX buttons without text (small "Init" squares)
                command["label"] = command["name"]
            commands.append(command)
        entry.update(attrs=attrs, commands=commands, combo=False, label=labels.get(key, ""),
                     place=places.get(key, ""), readonly=bool(spec.get("readonly")), stop_commands=stops,
                     table=bool(spec.get("table")))
        return entry

    def stop_of(spec, devices):
        """ONE stop per group: {"label", "targets": [[device, command], ...]} or None.
        Targets = the "stop" of the group in layout.json plus the Stop command of each of its devices."""
        stop = spec.get("stop") or {}
        targets = []
        if stop.get("device"):
            targets.append([stop["device"], stop["command"]])
        skip = {k.lower() for k in stop.get("skip", [])}       # e.g. a temperature sensor in a motor group
        for e in devices:
            if e["device"].lower() in skip:
                continue
            names = list(e["stop_commands"])
            if stop.get("each") and not names:
                names = [stop["each"]]
            for name in names:
                if not e["readonly"] and [e["device"], name] not in targets:
                    targets.append([e["device"], name])
        if not targets:
            return None
        return {"label": stop.get("label", "STOP"), "targets": targets}

    def build(spec, parent_path, virtual):
        path = "%s/%s" % (parent_path, spec["id"])
        group = {"id": spec["id"], "path": path, "title": spec.get("title", spec["id"]),
                 "note": spec.get("note", ""), "devices": [], "children": [],
                 "presets": spec.get("presets"), "instructions": spec.get("instructions"),
                 "exclusive": spec.get("exclusive"), "option": spec.get("option"),
                 "readonly": bool(spec.get("readonly")), "stop": spec.get("stop"),
                 "popup": bool(spec.get("popup")), "picture": spec.get("picture"),
                 "picture2": spec.get("picture2"), "span": int(spec.get("span", 1)),
                 "column": spec.get("column"),
                 "wide": bool(spec.get("wide"))}
        for pattern in spec.get("devices", []):
            wild = any(c in pattern for c in "*?")
            found = [k for k in keys if fnmatch.fnmatch(k, pattern.lower())
                     and (virtual or k not in taken)
                     and not (wild and excluded_reason(layout, k)
                              and not fnmatch.fnmatch(k, "*/ca/bai.*"))]
            for key in found:
                if not virtual:
                    taken.add(key)
                group["devices"].append(entry_of(key, spec))
        for name in spec.get("repeat", []):                 # shown again here, although it lives elsewhere
            if name.lower() in data["devices"]:
                group["devices"].append(entry_of(name.lower(), dict(spec, readonly=True)))   # display only
        group["stop"] = stop_of(spec, group["devices"])
        group["children"] = [build(child, path, virtual) for child in spec.get("children", [])]
        return group

    panels = []
    for spec in layout.get("panels", []):
        virtual = spec.get("kind") == "homing"              # may repeat devices of the other panels
        current["homing"] = virtual
        panels.append({"id": spec["id"], "title": spec.get("title", spec["id"]),
                       "description": spec.get("description", ""), "kind": spec.get("kind", "devices"),
                       "columns": int(spec.get("columns", 1)), "staff": bool(spec.get("staff")),
                       "column_titles": spec.get("column_titles") or [], "motors": spec.get("motors", True),
                       "groups": [build(g, spec["id"], virtual) for g in spec.get("groups", [])]})
    # devices of the homing panel that exist nowhere else (BAI controllers) count as classified
    for panel in panels:
        if panel["kind"] == "homing":
            taken.update(e["device"].lower() for g in walk(panel["groups"]) for e in g["devices"])
    excluded, rest = [], []
    for key in keys:
        if key in taken:
            continue
        reason = excluded_reason(layout, key)
        if reason:
            excluded.append({"device": data["devices"][key]["device"], "reason": reason,
                             "elsewhere": _elsewhere(layout, key)})
        else:
            rest.append(entry_of(key, {}))
    return {"panels": panels, "unclassified": rest, "excluded": excluded,
            "exclusive": layout.get("exclusive", {})}


def walk(groups):
    for group in groups:
        yield group
        for item in walk(group["children"]):
            yield item


def count(group):
    return len(group["devices"]) + sum(count(c) for c in group["children"])


def find(groups, path):
    return next((g for g in walk(groups) if g["path"] == path), None)


def panel_by_id(resolved, panel_id):
    return next((p for p in resolved["panels"] if p["id"] == panel_id), None)


def tree_text(data, resolved=None, presets=None, scans=None, homing=None):
    """The whole tree as indented text (tools/print_tree.py, ANTARES-srv docs/python_control/UI_TREE.md)."""
    resolved = resolved or resolve(data)
    homing = homing or {}
    presets = presets or {}
    lines = ["MAIN PANEL  (one window: the list of pages on the left, the page on the right; ui/shell.py, "
             "settings ui_layout = tabs; ui_layout = windows: one window per page)",
             "    header: title | data source | mode | Staff mode | [STOP ALL MOTORS] [CLOSE FRONT END]"
             " (hidden on the pages that move no motor: Vacuum, Undulator, Trend, vacuum chamber pages)",
             "    Overview: beamline map (chambers upstream -> downstream; click a valve = Open / Close window; "
             "click a chamber = its vacuum details page) and the cards of the pages, 3 a row",
             "    pages (left list): " + "  |  ".join(p["title"] for p in resolved["panels"]),
             "    a window opened from a page: an entry below that page, x closes it",
             "    staff only: Homing, Motor limits, Jive, Astor (Jive and Astor start the Tango Java tools)",
             "    Data acquisition: opened from the Beamtime Assistant (its own window), see below",
             ""]

    def show(group, depth):
        pad = "    " * depth
        extra = []
        if group["exclusive"]:
            extra.append("only the selected option is shown")
        if group["option"]:
            extra.append("shown when %s is selected" % group["option"])
        if group["popup"]:
            extra.append("push button -> own window")
        if group["readonly"]:
            extra.append("read only: no Set, no ATK")
        if group["stop"]:
            extra.append("one STOP = %s" % ", ".join("%s/%s" % (d.rsplit("/", 1)[-1], c)
                                                      for d, c in group["stop"]["targets"]))
        if group["picture"]:
            extra.append("drawing")
        n = count(group)
        lines.append("%s- %s%s%s" % (pad, group["title"], "  (%d)" % n if n else "",
                                     "  [%s]" % "; ".join(extra) if extra else ""))
        proc = homing.get(group.get("instructions") or "")
        if proc:
            for seq in proc.get("sequences", []):
                lines.append("%s    * COOX sequence (%s): %s" % (pad, "older than the text, not used" if proc.get(
                    "auto") else "not used: no written procedure, no one-key homing", seq["name"]))
            for variant in (proc.get("auto") or {}).get("variants", []):
                lines.append("%s    * one-key homing [Start homing | Edit]: %s  (%d steps, follows the text)" % (
                    pad, variant["label"], len(variant["steps"])))
            for block in proc.get("instructions", []):
                lines.append("%s    * instructions: %s  (%d lines, from %s)" % (
                    pad, block["title"], len(block["text"].splitlines()), block["source"]))
        if group["presets"] and group["presets"] in presets:
            for p in presets[group["presets"]].get("presets", []):
                kind = "reference" if p.get("reference_only") else ("GO" if p.get("targets") else "no target")
                lines.append("%s    * preset [%s | Edit]: %s%s" % (pad, kind, p["label"],
                                                         "  (asks: %s)" % p["ask"]["title"] if p.get("ask") else ""))
        for entry in group["devices"]:
            what = []
            sets = [a["name"] for a in entry["attrs"] if a["editable"] and not entry["readonly"]]
            reads = [a["name"] for a in entry["attrs"] if not (a["editable"] and not entry["readonly"])]
            if sets:
                what.append("set: " + ", ".join(sets[:4]) + (" +%d" % (len(sets) - 4) if len(sets) > 4 else ""))
            if reads:
                what.append("read: " + ", ".join(reads[:4]) + (" +%d" % (len(reads) - 4) if len(reads) > 4 else ""))
            if entry["commands"] and not entry["readonly"]:
                what.append("cmd: " + ", ".join(c["name"] for c in entry["commands"]))
            lines.append("%s    . %-24s %-40s %s" % (pad, entry.get("label") or entry["title"], entry["device"],
                                                     " | ".join(what)))
        for child in group["children"]:
            show(child, depth + 1)

    for panel in resolved["panels"]:
        lines.append("%s%s" % (panel["title"].upper(), "  (staff only)" if panel["staff"] else ""))
        if panel["kind"] == "vacuum":
            lines.append("    - synoptic as in COOX (three rows, upstream -> downstream): valves, ion pumps, gauges "
                         "with coloured pressures")
            lines.append("    - 'Details' of a chamber -> own window with every valve, pump and gauge of that chamber")
            for section in data["sections"]:
                rows = [e for e in data["equipment"].values() if e["vacuum"] and e["section"] == section["id"]]
                if rows:
                    lines.append("        . %-4s %-28s %d valves, pumps and gauges" % (
                        section["id"], section["title"], len({e["device"].lower() for e in rows})))
        elif panel["kind"] == "trend":
            lines.append("    - new window at each click: curves on Y1 / Y2, interval, colours, config file, CSV data")
        for group in panel["groups"]:
            show(group, 1)
        lines.append("")
    lines.append("DATA ACQUISITION  (one window: acquisition mode, Setup, beam loss, Data storage above; the list of "
                 "pages on the left; scan state and STOP SCAN below)")
    lines.append("    Overview: the cards, 3 a row")
    for title in scans or []:
        lines.append("    - page: %s" % title)
    lines.append("    - own window: Analyser (GenAcqTE.vi), Data format;  own program: Data viewer")
    lines.append("")
    lines.append("NOT CLASSIFIED YET  (%d devices; window 'Not classified yet' of the main panel)"
                 % len(resolved["unclassified"]))
    for entry in resolved["unclassified"]:
        lines.append("    . %-24s %s" % (entry["title"], entry["device"]))
    lines.append("")
    for title, flag in (("SHOWN BY ANOTHER PART OF THE PROGRAM", True), ("REMOVED FROM THE INTERFACE", False)):
        items = [i for i in resolved["excluded"] if i["elsewhere"] == flag]
        lines.append("%s  (%d devices, config/layout.json 'exclude')" % (title, len(items)))
        by_reason = {}
        for item in items:
            by_reason.setdefault(item["reason"], []).append(item["device"])
        for reason, devices in by_reason.items():
            lines.append("    - %s  (%d)" % (reason, len(devices)))
            if not flag:
                for device in devices:
                    lines.append("        . %s" % device)
        lines.append("")
    return "\n".join(lines)
