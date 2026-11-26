# -*- coding: utf-8 -*-
"""
Applies config/tango_corrections.json to the data extracted from COOX (data/interface.json):
what the real Tango system showed to be different (attributes that do not exist, real
attributes to show instead (read only), attributes that are read-only, attributes of another type, renamed commands,
commands that need an argument).

    apply(data) -> number of changes (data is changed in place; device entries of
                   data["devices"], data["equipment"][*]["devices"] and data["screens"][*]["devices"])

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


def apply(data, table=None):
    table = table or load()
    changes = 0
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
