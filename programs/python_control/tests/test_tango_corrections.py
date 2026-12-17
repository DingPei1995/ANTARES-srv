#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks of config/tango_corrections.json "add_devices" (config/corrections.py; owner 2026-12-17): a Tango device that
is not in data/interface.json (new hardware) is added by configuration, never by editing the extracted file.

- the file of the repository adds nothing (an empty add_devices) and the corrections still apply;
- a device "like" S-T: same attributes and commands, its own title; extra attributes and commands; read-only
  and writable attributes;
- placed in a group of config/layout.json it is shown there (and not in "Not classified yet");
- the simulation reads it; a device already in the file is left as it is; a wrong "like" is refused.

    python tests/test_tango_corrections.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from config import corrections, layout as layout_config                 # noqa: E402
from tango_access.backend_sim import SimBackend                          # noqa: E402

CHECKS = []
NEW = "i12-m-cx1/ex/test-mt_new"


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def interface():
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    table = corrections.load()
    check("the repository's file: add_devices is there and empty", table.get("add_devices") == {},
          table.get("add_devices"))
    data = interface()
    before = len(data["devices"])
    changes = corrections.apply(data)
    check("the repository's file adds no device, the other corrections still apply",
          len(data["devices"]) == before and changes > 0, (len(data["devices"]), before, changes))

    table = dict(corrections.load())
    table["add_devices"] = {
        NEW: {"like": "i12-m-cx1/ex/sample-mt_st", "title": "TEST-MT_NEW", "section": "CX1",
              "attrs": {"velocity": "number", "offset": {"kind": "number", "editable": True}},
              "commands": ["Stop", "On"]},
        "i12-m-cx1/ex/pi": {"title": "should not replace"},
        "_note": "keys starting with _ are comments",
    }
    data = interface()
    corrections.apply(data, table)
    entry = data["devices"].get(NEW)
    st = data["devices"]["i12-m-cx1/ex/sample-mt_st"]
    attrs = {a["name"]: a for a in (entry or {}).get("attrs", [])}
    check("a device 'like' S-T: added with S-T's attributes, its own title and section",
          entry is not None and entry["device"] == NEW and entry["title"] == "TEST-MT_NEW" and entry["section"] == "CX1"
          and attrs.get("position", {}).get("editable") is True, entry)
    check("its extra attributes: read only by default, writable when said",
          attrs.get("velocity", {}).get("editable") is False and attrs.get("offset", {}).get("editable") is True,
          attrs)
    check("its commands: S-T's and the extra ones", {c["name"] for c in entry["commands"]} >=
          {c["name"] for c in st["commands"]} | {"Stop", "On"}, entry["commands"])
    check("S-T itself is not changed (a copy)", "velocity" not in {a["name"] for a in st["attrs"]})
    check("a device already in data/interface.json is left as it is (and said)",
          data["devices"]["i12-m-cx1/ex/pi"]["title"] == "PI" and data["add_devices_skipped"] == ["i12-m-cx1/ex/pi"],
          data.get("add_devices_skipped"))

    layout = layout_config.load_layout_file()
    resolved = layout_config.resolve(data, layout)
    unclassified = [d["device"] for d in resolved["unclassified"]]
    check("not placed yet: listed in 'Not classified yet'", NEW in unclassified)
    layout = json.loads(json.dumps(layout))
    chamber = next(p for p in layout["panels"] if p.get("id") == "chamber")
    def raw_groups(groups):                             # the groups of the file (not resolved yet)
        for g in groups:
            yield g
            yield from raw_groups(g.get("children", []))
    group = next(g for g in raw_groups(chamber["groups"]) if "i12-m-cx1/ex/sample-mt_st" in g.get("devices", []))
    group["devices"].append(NEW)
    layout["labels"][NEW] = "New motor"
    resolved = layout_config.resolve(data, layout)
    panel = layout_config.panel_by_id(resolved, "chamber")
    shown = [d for g in layout_config.walk(panel["groups"]) for d in g["devices"] if d["device"] == NEW]
    check("placed in the sample stage group of config/layout.json: shown there with its label",
          shown and shown[0]["label"] == "New motor" and NEW not in [d["device"] for d in resolved["unclassified"]],
          shown)
    sim = SimBackend(data, snapshot=False)
    value = sim.read_attribute(NEW, "position")
    check("the simulation reads it", value.get("value") is not None, value)

    bad = dict(table, add_devices={NEW: {"like": "i12-m-cx1/ex/no-such-device"}})
    try:
        corrections.apply(interface(), bad)
        refused = False
    except ValueError as exc:
        refused = "no-such-device" in str(exc)
    check("a 'like' that is not a device of data/interface.json: refused with its name", refused)
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
