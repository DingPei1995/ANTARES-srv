# -*- coding: utf-8 -*-
"""
Read a COOX project folder and write the data the Python interface needs:

    data/project.json     views, equipment instances, device panels, navigation
    assets/images/        the pictures the views use

Usage (from the python_control folder):
    python -m extract.build_model  D:\\AntaresSupervision

This step needs the COOX project. The interface itself (main.py) only needs
data/project.json and assets/images, so the python_control folder can be copied
alone to another computer.

How a widget gets its Tango device (the chain decoded from the project):
    engine/*.eng      instance  C01_Valve_Vu0, model res_met_BL_Valve, DeviceName=i12-m-c01/vi/vs.1
    view/*.view       places the visual res_met_BL_Valve_visu_bouton.cbvi for that instance
    *.cbvi            links model property DeviceName -> bean property deviceName
    bean              tangowidget.device.DeviceStateButton(deviceName=...)
"flatten" below follows that chain and writes, for every view, a flat list of
items with absolute positions and final property values.
"""
from __future__ import print_function

import glob
import json
import os
import shutil
import sys
from collections import defaultdict

from . import coox_binary as cb

MAX_DEPTH = 8
ID_KEY = "2147483645"          # reserved parameter id of "$ID"


class Project(object):
    def __init__(self, root):
        self.root = root
        self.docs = {}           # file name (lower case) -> parsed document
        self.models = {}         # model name -> {prop id: prop name}
        self.instances = {}      # instance id -> {name, model, props{id: value}, device}
        self.images = set()
        self.missing = defaultdict(int)

    # ---- loading ---------------------------------------------------------
    def load(self):
        for pattern in ("res/business/*.cbvi", "res/view/*.cview", "view/*.view", "res/layer/*.lay"):
            for path in glob.glob(os.path.join(self.root, pattern)):
                doc = cb.parse_file(path)
                doc['file'] = os.path.basename(path)
                self.docs[os.path.basename(path).lower()] = doc
        for path in glob.glob(os.path.join(self.root, "res/business/*.cbus")):
            with open(path, "rb") as fh:
                table = cb.parse_property_table(fh.read())
            name = os.path.splitext(os.path.basename(path))[0]
            self.models[name] = {str(p["id"]): p["name"] for p in (table or {"props": []})["props"]}
        for path in glob.glob(os.path.join(self.root, "engine/*.eng")):
            self._load_engine(path)

    def _load_engine(self, path):
        with open(path, "rb") as fh:
            b = fh.read()
        for node in cb._scan_nodes(b):
            if node["ntype"] != 1 or node["kind"] != 2:
                continue
            rec = cb._parse_component(b, node)
            if rec is None or not rec["file"].lower().endswith(".cbus"):
                continue
            model = os.path.splitext(rec["file"])[0]
            names = self.models.get(model, {})
            props = {k: v for k, v in rec["params"].items() if int(k) < 2 ** 30}
            named = {names.get(k, k): v for k, v in props.items()}
            device = next((v for k, v in named.items()
                           if isinstance(v, str) and v.count("/") == 2 and "device" in k.lower()), None)
            if device is None:
                device = next((v for v in named.values() if isinstance(v, str) and v.count("/") == 2), None)
            self.instances[rec["params"].get(ID_KEY, node["name"])] = {
                "name": node["name"], "model": model, "props": props, "named_props": named,
                "device": device}

    # ---- flattening ------------------------------------------------------
    def _panel_file(self, model):
        cands = sorted(k for k in self.docs if k.startswith(model.lower() + "_") and "panel" in k)
        exact = model.lower() + "_visu_panel.cbvi"
        return exact if exact in cands else (cands[0] if cands else None)

    def flatten(self, doc, own, bus, ox, oy, instance, depth, out, inherited=None):
        over = defaultdict(lambda: {"bean": {}, "param": {}})

        def apply(links, value):
            if value is None or value == "":
                return
            for link in links:
                if link["kind"] == "BEAN_PARAMS":
                    over[link["node"]]["bean"][link["name"]] = value
                elif link["kind"] == "PARAMETERS":
                    over[link["node"]]["param"][str(link["name"])] = value

        for prop in doc["props"]:
            apply(prop["links"], own.get(str(prop["id"])))
        for pid, links in doc["business_links"].items():
            apply(links, bus.get(pid))

        actions = {n["id"]: n for n in doc["nodes"] if n["type"] == "action"}
        for node in doc["nodes"]:
            if node["type"] == "action" or node["geom"] is None:
                continue
            x, y, w, h = node["geom"]
            base = {"x": ox + x, "y": oy + y, "w": w, "h": h, "name": node["name"]}
            if node["type"] == "graphic":
                item = dict(base, kind="graphic")
                for key in ("shape", "line_width", "line_color", "fill_color", "font", "text",
                            "image", "action", "border_style"):
                    if key in node:
                        item[key] = node[key]
                if "image" in item:
                    self.images.add(item["image"])
                if item.get("action", {}).get("type") == "OPEN_VISUAL":
                    item["action"] = {"type": "OPEN_PANEL", "instance": instance}
                out.append(item)
            elif node["type"] == "bean":
                if not node["class"]:
                    continue
                props = dict(node["props"])
                props.update(over[node["id"]]["bean"])
                item = dict(base, kind="bean", cls=node["class"], props=props)
                for key in ("soleilIcon", "buttonSymbolFileName", "symbolFileName", "ledOn", "ledOff"):
                    val = props.get(key)
                    if isinstance(val, dict):
                        val = next((s for s in val.get("java", []) if s.lower().endswith(cb.IMG_EXT)), None)
                        props[key] = val
                    if isinstance(val, str) and val.lower().endswith(cb.IMG_EXT):
                        self.images.add(val)
                for src, dst in doc["edges"]:
                    if src == node["id"] and dst in actions:
                        act = actions[dst]
                        if act["action"] == "OPEN_VISUAL":
                            item["action"] = {"type": "OPEN_PANEL", "instance": instance}
                        else:
                            item["action"] = {"type": act["action"], "target": act.get("target")}
                if inherited and "action" not in item and node["class"].endswith("DeviceStateButton"):
                    item["action"] = inherited          # the view wired this visual to an action
                out.append(item)
            elif node["type"] == "component":
                child = self.docs.get(node["file"].lower())
                if child is None:
                    self.missing[node["file"]] += 1
                    continue
                if depth >= MAX_DEPTH:
                    continue
                params = dict(node["params"])
                params.update(over[node["id"]]["param"])
                if "attributewrite" in node["file"].lower():
                    # res_visu_BL_AttributeWrite*.cview: an input field and a "Go" button driven by a
                    # COOX script. The script is not readable, but the component parameters give the
                    # device and the attribute: this is a set-point of the interface.
                    target = _write_target(params)
                    if target:
                        out.append({"x": ox + x, "y": oy + y, "w": w, "h": h, "name": node["name"], "kind": "bean",
                                    "cls": "synthetic.AttributeNumberScalarInput",
                                    "props": {"deviceName": target[0], "attributeName": target[1],
                                              "askConfirmation": True}})
                inst = node.get("instance") or instance
                child_bus = self.instances.get(inst, {}).get("props", {}) if node["file"].lower().endswith(".cbvi") else {}
                wired = next(({"type": "VIEW_SWITCH", "target": actions[dst].get("target")}
                              for src, dst in doc["edges"] if src == node["id"] and dst in actions
                              and actions[dst]["action"] == "VIEW_SWITCH"), None)
                self.flatten(child, params, child_bus, ox + x, oy + y, inst, depth + 1, out, wired or inherited)
        return out

    # ---- output ----------------------------------------------------------
    def build(self):
        views = {}
        for key, doc in sorted(self.docs.items()):
            if not key.endswith(".view"):
                continue
            name = os.path.splitext(doc['file'])[0]
            items = []
            layers = [l for l in doc.get("layers", []) if l.lower() + ".lay" in self.docs]
            for layer in layers:                       # the layer is drawn under the view
                self.flatten(self.docs[layer.lower() + ".lay"], {}, {}, 0, 0, None, 0, items)
            items = [i for i in items if i["name"] != "Touche"]      # the COOX navigation bar
            for item in items:
                item["layer"] = True
                if item.get("text") == "Titre":                    # title placeholder of the layer
                    item["text"] = doc["title"] or name
            self.flatten(doc, {}, {}, 0, 0, None, 0, items)
            classes = sorted({i["cls"] for i in items if i["kind"] == "bean"})
            devices = sorted({i["props"].get("deviceName") for i in items
                              if i["kind"] == "bean" and i["props"].get("deviceName")})
            views[name] = {
                "title": doc["title"] or name,
                "width": int(max([i["x"] + i["w"] for i in items] or [400]) + 10),
                "height": int(max([i["y"] + i["h"] for i in items] or [300]) + 10),
                "has_sequence_widgets": any("passerelle" in c for c in classes),
                "has_scan_widgets": any("/ex/scan" in (d or "") for d in devices),
                "devices": devices, "items": items}
        panels = {}
        for inst_id, inst in self.instances.items():
            panel = self._panel_file(inst["model"])
            if panel is None:
                continue
            doc = self.docs[panel]
            items = self.flatten(doc, {}, inst["props"], 0, 0, inst_id, 1, [])
            panels[inst_id] = {
                "title": "%s  [%s]" % (inst["name"], inst["device"] or "-"),
                "visual": panel,
                "width": int(max([i["x"] + i["w"] for i in items] or [300]) + 10),
                "height": int(max([i["y"] + i["h"] for i in items] or [200]) + 10),
                "items": items}
        return {"views": views, "panels": panels,
                "instances": {k: {"name": v["name"], "model": v["model"], "device": v["device"],
                                  "props": v["named_props"]} for k, v in self.instances.items()},
                "navigation": self._navigation(views)}

    def _navigation(self, views):
        """Order of the views in view.nav (the order of the COOX main menu)."""
        order = []
        path = os.path.join(self.root, "view.nav")
        if os.path.exists(path):
            with open(path, "rb") as fh:
                b = fh.read()
            p = b.find(b"GVECTOR")
            p = b.find(b"S\x00", p) if p >= 0 else -1
            lower = {k.lower(): k for k in views}
            while p >= 0:
                s = cb.read_str(b, p)
                if s is None:
                    break
                if s[0].lower() in lower and lower[s[0].lower()] not in order:
                    order.append(lower[s[0].lower()])
                if b[s[1]:s[1] + 1] != b"S":
                    break
                p = s[1]
        order += [v for v in sorted(views) if v not in order]
        return order

    def copy_images(self, dest):
        os.makedirs(dest, exist_ok=True)
        index = {}
        for folder in ("res/image", "res/business", "res/view"):
            for path in glob.glob(os.path.join(self.root, folder, "*")):
                if path.lower().endswith(cb.IMG_EXT):
                    index.setdefault(os.path.basename(path).lower(), path)
        copied, missing = 0, []
        for name in sorted(self.images):
            src = index.get(name.lower())
            if src is None:
                missing.append(name)
                continue
            shutil.copyfile(src, os.path.join(dest, name.lower()))
            copied += 1
        return copied, missing


SECTION_TITLES = {          # subtitles read from the COOX vacuum synoptic
    "FE": "Front end and machine", "C00": "Common devices", "C01": "DiagOn", "C02": "Mirror M1",
    "C03": "Pinhole diagnostic", "C04": "Monochromator", "C05": "Diagnostic and slits",
    "C08": "Mirrors M3 and M4", "CX0": "Diagnostic", "CX1": "Experimental and preparation chambers",
}


def _write_target(params):
    """(device, attribute) of an AttributeWrite component, or None."""
    values = [v.strip() for k, v in sorted(params.items()) if isinstance(v, str) and not k.startswith("21474")]
    full = next((v for v in values if v.count("/") == 3 and " " not in v), None)
    if full:
        return tuple(full.rsplit("/", 1))
    device = next((v for v in values if v.count("/") == 2 and " " not in v), None)
    attribute = params.get("0")
    if device and isinstance(attribute, str) and attribute.strip() and "/" not in attribute:
        return device, attribute.strip()
    return None


def section_of(device):
    domain = device.split("/")[0].lower()
    if domain.startswith("i12-m-c"):
        return domain[len("i12-m-"):].upper()
    return "FE"


def screen_group(name, screen):
    low = name.lower()
    if any("Passerelle" in k or "scan" in k for k in screen["not_reproduced"]):
        return "Screens with sequence or scan parts"
    if "synoptic" in low or low in ("view_index", "view_beamlinecontrol"):
        return "Synoptics"
    if "vacuum" in low or "valve" in low or "emergency" in low:
        return "Vacuum"
    return "Optics, motors and other hardware"


def build_interface(model):
    """From the flattened views to the data of the redesigned interface (data/interface.json)."""
    from . import functions as fn
    instances = model["instances"]
    index = {v["device"].lower(): k for k, v in instances.items() if v.get("device")}

    equipment = {}
    for key, inst in instances.items():
        if not fn.valid_device(inst.get("device") or ""):
            continue
        panel = model["panels"].get(key)
        described = fn.extract(panel["items"], index, instances) if panel else {"devices": []}
        devices = described["devices"]
        if not any(d["device"].lower() == inst["device"].lower() for d in devices):
            devices.insert(0, {"device": inst["device"], "title": fn.pretty_name(inst["name"]),
                               "type": fn.type_label(inst["model"]), "instance": key, "caption": "",
                               "state": True, "status": True, "state_labels": {}, "attrs": [],
                               "commands": [], "combo": False})
        label = fn.type_label(inst["model"])
        equipment[key] = {"name": inst["name"], "title": fn.pretty_name(inst["name"]), "type": label,
                          "vacuum": label in fn.VACUUM_TYPES, "device": inst["device"],
                          "section": section_of(inst["device"]), "devices": devices}

    codes = sorted({e["section"] for e in equipment.values()},
                   key=lambda c: (0 if c == "FE" else 1, c))
    sections = [{"id": c, "title": SECTION_TITLES.get(c, ""),
                 "equipment": sorted((k for k, e in equipment.items() if e["section"] == c),
                                     key=lambda k: (equipment[k]["type"], equipment[k]["name"]))}
                for c in codes]

    screens = {}
    for name, view in model["views"].items():
        screen = fn.extract([i for i in view["items"] if not i.get("layer")], index, instances)
        title = view["title"] if view["title"] != name else name.replace("view_", "").replace("View_", "").replace("_", " ")
        screen.update(title=title, group=screen_group(name, screen))
        screens[name] = screen
    layer = next(([i for i in v["items"] if i.get("layer")] for v in model["views"].values()
                  if any(i.get("layer") for i in v["items"])), None)
    if layer:                                           # the header shared by the synoptic screens
        common = fn.extract([dict(i, layer=False) for i in layer], index, instances)
        common.update(title="Common header of the synoptics", group="Synoptics")
        screens["(common header)"] = common
    for screen in screens.values():                     # links: keep those that point to a known screen
        lower = {n.lower(): n for n in screens}
        screen["links"] = [dict(l, target=lower[l["target"].lower()], text=l["text"] or screens[lower[l["target"].lower()]]["title"])
                           for l in screen["links"] if l["target"].lower() in lower]
    from . import modules as md
    modules, devices = md.build_modules(screens, equipment)
    for e in equipment.values():
        e["module"] = md.module_of(e["device"])
    for d in devices.values():
        d["section"] = section_of(d["device"])
    # Valves: which two sections they separate (sector valves), or what they serve (text of the COOX screens).
    synoptic = model["views"].get("view_VacuumSynoptic", {"items": []})["items"]
    valve_devices = {e["device"].lower() for e in equipment.values() if e["type"] == "Valve"}
    links = md.valve_connections(synoptic, valve_devices, section_of)
    captions = {}
    for screen in screens.values():
        for entry in screen["devices"]:
            if entry.get("caption"):
                captions.setdefault(entry["device"].lower(), entry["caption"])
    for e in equipment.values():
        key = e["device"].lower()
        e["connects"] = links.get(key)
        e["role"] = captions.get(key, "")
    known = {s["id"] for s in sections}
    for code in sorted({d["section"] for d in devices.values()} - known):
        sections.append({"id": code, "title": SECTION_TITLES.get(code, ""), "equipment": []})
    sections.sort(key=lambda s: (0 if s["id"] == "FE" else 1, s["id"]))
    return {"sections": sections, "equipment": equipment, "screens": screens, "modules": modules,
            "devices": devices, "type_icons": md.TYPE_ICONS, "section_pictures": md.SECTION_PICTURES,
            "navigation": model["navigation"], "device_index": index}


def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    project = Project(argv[0])
    project.load()
    data = build_interface(project.build())
    os.makedirs(os.path.join(here, "data"), exist_ok=True)
    with open(os.path.join(here, "data", "interface.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    print("screens: %d   equipment: %d   sections: %d" % (
        len(data["screens"]), len(data["equipment"]), len(data["sections"])))
    count = lambda key: sum(len(d[key]) for s in data["screens"].values() for d in s["devices"])
    print("functions in screens: %d devices, %d attributes, %d commands" % (
        sum(len(s["devices"]) for s in data["screens"].values()), count("attrs"), count("commands")))
    print("widgets without device name: %d" % sum(s["unresolved"] for s in data["screens"].values()))
    from . import modules as md
    found = md.copy_pictures(argv[0], os.path.join(here, "assets", "images"))
    data["pictures"] = sorted(found.values())
    with open(os.path.join(here, "data", "interface.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    print("pictures copied: %d" % len(found))
    for m in data["modules"]:
        print("  module %-12s %3d devices  %3d screens" % (m["id"], len(m["devices"]), len(m["screens"])))
    if project.missing:
        print("visuals referenced but not found: %s" % dict(project.missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
