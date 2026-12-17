# -*- coding: utf-8 -*-
"""
Applies config/tango_corrections.json to the data extracted from COOX (data/interface.json):
what the real Tango system showed to be different (attributes that do not exist, real
attributes to show instead (read only), attributes that are read-only, attributes of another type, renamed commands,
commands that need an argument).

    apply(data) -> number of changes (data is changed in place; device entries of
                   data["devices"], data["equipment"][*]["devices"] and data["screens"][*]["devices"])

add_devices (owner, 2026-12-17): Tango devices that are NOT in data/interface.json (new hardware, not in COOX) are
added here, so the extracted file is never edited by hand:
    "add_devices": {"<device>": {"like": "<a device of interface.json to copy: its attributes and commands>",
                                 "title": "...", "section": "CX1", "module": "sample", "type": "...",
                                 "attrs": {"position": {"kind": "number", "editable": true}, "velocity": "number"},
                                 "commands": ["Stop", "On"]}}
    attrs: {name: kind} (read only) or {name: {"kind", "editable"}}; kind number | string | bool. attrs and commands
    are added to those of "like" (a name already there is replaced). A device that is already in the file is left
    as it is (and said: add_devices_skipped). The usual corrections (devices / patterns) then apply to it too.

Called wherever data/interface.json is loaded (ui/app.py, tools/readonly_test.py,
mcp_server/server.py, tools/print_tree.py).
"""
import fnmatch
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    path = os.path.join(HERE, "tango_corrections.json")
    if not os.path.exists(path):
        return {"devices": {}, "patterns": {}}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def rules_for(device, table=None):
    table = table or load()
    key = str(device).lower()
    rules = []
    for pattern, rule in table.get("patterns", {}).items():
        if fnmatch.fnmatch(key, pattern.lower()):
            rules.append(rule)
    rule = {k.lower(): v for k, v in table.get("devices", {}).items()}.get(key)
    if rule:
        rules.append(rule)
    return rules


def _fix(entry, rules):
    changes = 0
    for rule in rules:
        remove = {a.lower() for a in rule.get("remove_attrs", [])}
        readonly = {a.lower() for a in rule.get("readonly_attrs", [])}
        before = len(entry.get("attrs", []))
        entry["attrs"] = [a for a in entry.get("attrs", []) if a["name"].lower() not in remove]
        changes += before - len(entry["attrs"])
        for attr in entry["attrs"]:
            if attr["name"].lower() in readonly and attr.get("editable"):
                attr["editable"] = False
                changes += 1
        names = {a["name"].lower() for a in entry["attrs"]}
        for name, kind in rule.get("add_attrs", {}).items():       # real attribute missing from COOX
            if name.lower() not in names:
                entry["attrs"].append({"name": name, "kind": kind, "editable": False})
                changes += 1
        kinds = {k.lower(): v for k, v in rule.get("kind_attrs", {}).items()}
        for attr in entry["attrs"]:                                 # real type differs from COOX
            if attr["name"].lower() in kinds and attr.get("kind") != kinds[attr["name"].lower()]:
                attr["kind"] = kinds[attr["name"].lower()]
                changes += 1
        drop = {c.lower() for c in rule.get("remove_commands", [])}
        renames = {k.lower(): v for k, v in rule.get("rename_commands", {}).items()}
        arguments = {k.lower(): v for k, v in rule.get("argument_commands", {}).items()}
        commands = []
        for command in entry.get("commands", []):
            name = command["name"].lower()
            if name in drop:
                changes += 1
                continue
            if name in renames:
                command = dict(command, name=renames[name])
                changes += 1
            if name in arguments and not command.get("argument"):
                command = dict(command, argument=arguments[name],
                               label="%s ..." % command.get("label", command["name"]))
                changes += 1
            commands.append(command)
        entry["commands"] = commands
    return changes


def _new_entry(device, spec, devices):
    """The entry of data/interface.json for a device of add_devices."""
    like = {k.lower(): v for k, v in devices.items()}.get(str(spec.get("like") or "").lower())
    if spec.get("like") and like is None:
        raise ValueError("add_devices %s: 'like' %s is not a device of data/interface.json" % (device, spec["like"]))
    entry = json.loads(json.dumps(like)) if like else {
        "attrs": [], "caption": "", "combo": False, "commands": [], "instance": None, "module": "", "section": "",
        "state": True, "state_labels": {}, "status": False, "title": "", "type": ""}
    entry["device"] = device
    entry["instance"] = None
    entry["title"] = spec.get("title") or device.split("/")[-1].upper()
    for key in ("section", "module", "type", "state", "status"):
        if key in spec:
            entry[key] = spec[key]
    for name, kind in (spec.get("attrs") or {}).items():
        attr = dict(kind) if isinstance(kind, dict) else {"kind": kind}
        attr = {"name": name, "kind": attr.get("kind", "number"), "editable": bool(attr.get("editable")),
                "confirm": None}
        entry["attrs"] = [a for a in entry["attrs"] if a["name"].lower() != name.lower()] + [attr]
    for name in spec.get("commands") or []:
        entry["commands"] = [c for c in entry["commands"] if c["name"].lower() != str(name).lower()] + [
            {"name": str(name), "label": " ", "argument": False, "confirm": None}]
    return entry


def add_devices(data, table=None):
    """The devices of add_devices that data/interface.json does not have; returns how many were added."""
    table = table or load()
    devices = data.setdefault("devices", {})
    known = {k.lower() for k in devices}
    added, skipped = 0, []
    for device, spec in (table.get("add_devices") or {}).items():
        if device.startswith("_"):
            continue
        if device.lower() in known:
            skipped.append(device)
            continue
        devices[device.lower()] = _new_entry(device.lower(), spec or {}, devices)
        known.add(device.lower())
        added += 1
    data["add_devices_skipped"] = skipped
    return added


def apply(data, table=None):
    table = table or load()
    changes = add_devices(data, table)
    entries = list(data.get("devices", {}).values())
    entries += [d for e in data.get("equipment", {}).values() for d in e.get("devices", [])]
    entries += [d for s in data.get("screens", {}).values() for d in s.get("devices", [])]
    for entry in entries:
        if not entry.get("device"):
            continue
        rules = rules_for(entry["device"], table)
        if rules:
            changes += _fix(entry, rules)
    data["_corrections_applied"] = changes
    return changes
