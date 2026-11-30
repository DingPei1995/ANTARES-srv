# -*- coding: utf-8 -*-
"""
Splits the interface into functional modules and prepares the pictures.

A device belongs to exactly one module, decided from its Tango name
(domain/family/member). A COOX screen goes to the module that owns most of
its devices. Change MODULES to move things around, then rebuild the data.
"""
import glob
import os
import re
import shutil

# id, title, description, rule(device lower-case) -> bool.  First match wins.
MODULES = [
    ("vacuum", "Vacuum",
     "Valves, pumps and gauges of every chamber, from the front end to the experimental chamber.",
     lambda d: "/vi/" in d),
    ("source", "Source and beamline optics",
     "Undulators, front end, mirror M1, monochromator, slits, diagnostics and beamline energy (C00 to CX0).",
     lambda d: d.startswith(("ans-c12/", "ans/", "tdl-")) or d == "i12-m-c00/ex/beamlineenergy"
     or bool(re.match(r"i12-m-c0[1-8]/(op|dt|ex)/", d)) or d.startswith("i12-m-cx0/")),
    ("focusing", "Downstream optics",
     "Zone plate (ZP), order sorting aperture (OSA), capillary and pinhole in the experimental chamber.",
     lambda d: d.startswith("i12-m-cx1/op/")),
    ("prep", "Prep chamber sample stage",
     "PREVAC manipulator of the preparation chamber.",
     lambda d: d.startswith("i12-m-cx1/prep/")),
    ("acquisition", "Acquisition",
     "The scans (Multi ARPES DeflX, photon energy scan, image acquisition, ZP OSA alignment, beamline alignment), "
     "analyser, detectors, scan server and data recording.",
     lambda d: d.startswith(("i12-m-cx1/dt/vg", "i12-m-cx1/dt/dtc", "storage/"))
     or d in ("i12-m-cx1/ex/mbs", "i12-m-cx1/ex/mbsacquisition-analyzer", "i12-m-cx1/ex/scienta",
              "i12-m-cx1/ex/dataslicer.1", "i12-m-c00/ex/scan.1", "i12-m-c00/ex/config-input-pub")),
    ("sample", "Main chamber sample stage",
     "Sample stage axes, piezo stage, interferometer, sample temperature and current in the main chamber.",
     lambda d: d.startswith(("i12-m-cx1/ex/", "i12-m-cx1/dt/cryocon", "i12-m-cx1/ca/"))),
    ("other", "Other", "Devices that fit none of the modules above.", lambda d: True),
]

# Screens placed by name (checked before the "most devices" rule).
SCREEN_OVERRIDES = [
    (("prevac", "manipulator"), "prep"),
    (("sample", "heason", "uhr", "operando", "predefined_positions"), "sample"),
    (("zp", "osa", "capillary", "pinholes", "devices_pinhole", "homing_pinhole", "microsoptics"), "focusing"),
    (("camera", "leed", "mbs", "scienta", "xia", "storage", "scanviewer"), "acquisition"),
]

# equipment type -> picture in the COOX project (res/image)
TYPE_ICONS = {
    "Valve": "icon_VALVE.jpg", "Valve group": "icon_VALVE.jpg", "Ion pump": "icon_IONPUMP.jpg",
    "Turbo pump": "icon_TURBO.jpg", "BA gauge": "icon_BAGAUGE.jpg", "Pirani gauge": "icon_PIRANI.jpg",
    "Penning gauge": "icon_PENNGAUGE.jpg", "Ti sublimator": "icon_TITSUB.jpg",
    "Undulator": "icon_UNDULATOR.jpg", "Monochromator": "icon_monoc.jpg", "Slits": "icon_slits.jpg",
    "Imager": "icon_IMG.jpg", "Motor": "icon_motdevice.jpg", "Analyser": "icon_scienta.jpg",
    "Intensity monitor": "icon_deb.jpg", "Cryo-cooler": "icon_TC.jpg", "Front end": "icon_DIAPHRAGM.jpg",
}
# CX0_schema.png in the COOX project is not a chamber drawing (it is a cartoon), so CX0 has no picture.
SECTION_PICTURES = {c: "%s_schema.png" % c for c in
                    ("C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "CX1")}


def module_of(device):
    d = device.lower()
    for mid, _title, _text, rule in MODULES:
        if rule(d):
            return mid
    return "other"


def merge_devices(screens, equipment):
    """One entry per device with every attribute and command seen in any screen or panel."""
    merged = {}
    sources = [d for e in equipment.values() for d in e["devices"]]
    sources += [d for s in screens.values() for d in s["devices"]]
    for entry in sources:
        key = entry["device"].lower()
        if key not in merged:
            merged[key] = dict(entry, attrs=[], commands=[], caption="")
        target = merged[key]
        target["state"] = target["state"] or entry["state"]
        target["status"] = target["status"] or entry["status"]
        target["combo"] = target["combo"] or entry["combo"]
        target["state_labels"].update(entry["state_labels"])
        for attr in entry["attrs"]:
            same = next((a for a in target["attrs"] if a["name"].lower() == attr["name"].lower()), None)
            if same is None:
                target["attrs"].append(dict(attr))
            else:
                same["editable"] = same["editable"] or attr["editable"]
        for command in entry["commands"]:
            if not any(c["name"].lower() == command["name"].lower() for c in target["commands"]):
                target["commands"].append(dict(command))
    return merged


def build_modules(screens, equipment):
    """Returns (modules list, devices dict). Each module lists its devices and its COOX screens."""
    devices = merge_devices(screens, equipment)
    for key, entry in devices.items():
        entry["module"] = module_of(key)
    modules = []
    for mid, title, text, _rule in MODULES:
        mine = sorted((k for k, e in devices.items() if e["module"] == mid),
                      key=lambda k: (k.split("/")[0], k.split("/")[1], _natural(k)))
        modules.append({"id": mid, "title": title, "description": text, "devices": mine, "screens": []})
    by_id = {m["id"]: m for m in modules}
    for name, screen in screens.items():
        if not screen["devices"]:
            continue
        if any("Passerelle" in key for key in screen["not_reproduced"]):
            # A Passerelle sequence screen. The four scans kept are rebuilt in the Acquisition
            # module; the devices of these screens stay available in the module overviews.
            screen["module"] = None
            continue
        forced = next((mid for words, mid in SCREEN_OVERRIDES if any(w in name.lower() for w in words)), None)
        if forced:
            screen["module"] = forced
            by_id[forced]["screens"].append(name)
            continue
        counts = {}
        for entry in screen["devices"]:
            mid = module_of(entry["device"])
            counts[mid] = counts.get(mid, 0) + 1
        best = max(counts, key=lambda m: (counts[m], -[x[0] for x in MODULES].index(m)))
        screen["module"] = best
        by_id[best]["screens"].append(name)
    return modules, devices


def _natural(text):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text)]


def copy_pictures(root, dest):
    """Copy the chamber pictures and equipment symbols into assets/. Returns the names found."""
    os.makedirs(dest, exist_ok=True)
    index = {os.path.basename(p).lower(): p for p in glob.glob(os.path.join(root, "res", "image", "*"))}
    found = {}
    for name in sorted(set(TYPE_ICONS.values()) | set(SECTION_PICTURES.values())):
        src = index.get(name.lower())
        if src:
            shutil.copyfile(src, os.path.join(dest, name.lower()))
            found[name] = name.lower()
    return found


def valve_connections(items, valve_devices, section_of):
    """Which two sections each beamline valve separates, read from the COOX vacuum synoptic.

    In that screen the chambers are drawn left to right in beam order, on two rows, and each
    sector valve button sits between two chambers. For a valve, the nearest marker on its left
    (same row) gives the upstream section, the nearest on its right the downstream section.
    Markers are the other devices of the row, and the chamber frames that contain no device
    (their section code is read from the frame text, e.g. "C07").
    Returns {device (lower case): {"upstream": code, "downstream": code}}.
    """
    frames = [g for g in items if g["kind"] == "graphic" and g.get("layer") and g["h"] >= 300 and g["w"] <= 450
              and (g.get("text") or "").strip()]
    if not frames:
        return {}
    bands = sorted({(round(g["y"]), round(g["y"] + g["h"])) for g in frames})
    rows = []                                           # merge overlapping bands into rows
    for top, bottom in bands:
        if rows and top < rows[-1][1]:
            rows[-1] = (rows[-1][0], max(rows[-1][1], bottom))
        else:
            rows.append((top, bottom))

    def row_of(y):
        for index, (top, bottom) in enumerate(rows):
            if top - 40 <= y <= bottom + 40:
                return index
        return None

    markers = {index: [] for index in range(len(rows))}
    valves = []
    for item in items:
        if item.get("layer") or item["kind"] != "bean":
            continue
        device = (item["props"].get("deviceName") or "").strip().lower()
        row = row_of(item["y"] + item["h"] / 2.0)
        if device.count("/") != 2 or row is None or not device.startswith("i12-m-c"):
            continue
        centre = item["x"] + item["w"] / 2.0
        if device in valve_devices:
            if item["cls"].endswith("DeviceStateButton"):
                valves.append((row, centre, device))
        else:
            markers[row].append((centre, section_of(device)))
    for frame in frames:                                # chambers drawn without any device
        row = row_of(frame["y"] + frame["h"] / 2.0)
        inside = [m for m in markers.get(row, []) if frame["x"] <= m[0] <= frame["x"] + frame["w"]]
        code = re.search(r"\bC[0X]\d\b", frame["text"].upper())
        if row is not None and not inside and code:
            markers[row].append((frame["x"] + frame["w"] / 2.0, code.group()))
    for row in markers:
        markers[row].sort()

    out = {}
    for row, centre, device in valves:
        left = [m for m in markers[row] if m[0] < centre]
        right = [m for m in markers[row] if m[0] > centre]
        upstream = left[-1][1] if left else next(
            (markers[r][-1][1] for r in range(row - 1, -1, -1) if markers[r]), None)
        downstream = right[0][1] if right else next(
            (markers[r][0][1] for r in range(row + 1, len(rows)) if markers[r]), None)
        if upstream and downstream and upstream != downstream:
            out[device] = {"upstream": upstream, "downstream": downstream}
    return out