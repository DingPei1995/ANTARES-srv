# -*- coding: utf-8 -*-
"""
What the NeXus file of a scan records about the beamline (the card "Data format" of Data acquisition,
ui/data_format_page.py). Two lists of Tango attributes (device + attribute):

    snapshot    read ONCE at the start of each scan step, written into every entry's ANTARES group as COOX does
                (<device with '-' for '/'>/<attribute>); every motor of motors.axes is always written too (ARPES
                viewer's experiment log and the positions not scanned need them). Default: nexus_file.snapshot of
                config/acquisition.json (photon energy, sample temperature, ring current).
    per_point   read at EVERY point, right after the point is measured (as the SOLEIL ScanServer recorded its
                "sensors" at every point): e.g. the sample temperature or the ring current along a long SPEM.
                Written as scan_data/data_NN (one value per point, on the grid of the scan, NaN when not read;
                attribute long_name = the Tango attribute), from data_13 on in the entries with the analyser's cut,
                after the sensors in the others; a photon-energy entry (one point) has it in its ANTARES group.
                Every value is also in the point records (pythoncontrol/record_json, key "recorded").
                Default: nexus_file.per_point (empty: nothing more than before). Each item costs one Tango read per
                point (a few ms), counted in the scan log's "time per point" as "recorded".

The choice of the person is kept in ~/.antares_data_format.json (the home is shared by srv11 and srv12;
$ANTARES_DATA_FORMAT_FILE for the tests). "Default" removes it: the config's lists apply again.
"""
import json
import os

FIELDS = ("snapshot", "per_point")


def settings_file():
    return os.environ.get("ANTARES_DATA_FORMAT_FILE") or os.path.join(os.path.expanduser("~"),
                                                                      ".antares_data_format.json")


def clean(items):
    """[{"device", "attribute", "label"?}] without empty or repeated items (device / attribute compared in lower
    case, as Tango does)."""
    out, seen = [], set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        device = str(item.get("device") or "").strip().strip("/")
        attribute = str(item.get("attribute") or "").strip().strip("/")
        if not device or not attribute or device.count("/") != 2 or "/" in attribute:
            continue
        key = (device.lower(), attribute.lower())
        if key in seen:
            continue
        seen.add(key)
        entry = {"device": device, "attribute": attribute}
        if str(item.get("label") or "").strip():
            entry["label"] = str(item["label"]).strip()
        out.append(entry)
    return out


def parse(text):
    """'device/attribute' (a full Tango attribute name: domain/family/member/attribute) -> (device, attribute),
    else ValueError."""
    parts = [p for p in str(text or "").strip().strip("/").split("/")]
    if len(parts) != 4 or not all(p.strip() for p in parts):
        raise ValueError("a Tango attribute is domain/family/member/attribute (got %r)" % text)
    return "/".join(p.strip() for p in parts[:3]), parts[3].strip()


def defaults(config):
    spec = config.get("nexus_file") or {}
    return {"snapshot": clean(spec.get("snapshot")), "per_point": clean(spec.get("per_point"))}


def saved():
    """The person's choice ({} when none, or unreadable)."""
    try:
        with open(settings_file(), "r", encoding="utf-8") as fh:
            content = json.load(fh)
        return content if isinstance(content, dict) else {}
    except (OSError, ValueError):
        return {}


def current(config):
    """The lists that apply now: the person's choice where it has one, else the config's."""
    out = defaults(config)
    mine = saved()
    for name in FIELDS:
        if isinstance(mine.get(name), list):
            out[name] = clean(mine[name])
    return out


def is_default(config):
    return current(config) == defaults(config)


def save(values):
    """Keep the person's lists (atomic write). Raises OSError when the file cannot be written."""
    content = {name: clean(values.get(name)) for name in FIELDS}
    path = settings_file()
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(content, fh, indent=1)
    os.replace(path + ".tmp", path)
    return content


def reset():
    """Back to the config's lists."""
    try:
        os.remove(settings_file())
    except OSError:
        pass


def name_of(item):
    return "%s/%s" % (item["device"], item["attribute"])


def suggestions(config):
    """Attributes offered in the editor: [(label, device, attribute)]: the config's lists, the read-backs beside the
    forms (monitors), the photodiodes, the thermocouples, the ring current and every motor."""
    out, seen = [], set()

    def add(text, device, attribute):
        if device and attribute and (device.lower(), attribute.lower()) not in seen:
            seen.add((device.lower(), attribute.lower()))
            out.append((text, device, attribute))
    add("Sample temperature (TC2)", "i12-m-cx1/ex/tc.2", "temperature")
    add("Temperature TC1", "i12-m-cx1/ex/tc.1", "temperature")
    add("Ring current", "ans/ca/machinestatus", "current")
    for item in defaults(config)["snapshot"] + defaults(config)["per_point"]:
        add(item.get("label") or name_of(item), item["device"], item["attribute"])
    for key, spec in sorted((config.get("monitors") or {}).items()):
        if isinstance(spec, dict):
            add(spec.get("label") or key, spec.get("device"), spec.get("attribute"))
    for key, spec in sorted((config.get("diodes") or {}).items()):
        if isinstance(spec, dict):
            add("Diode %s" % key, spec.get("device"), spec.get("attribute"))
    for axis, spec in sorted(((config.get("motors") or {}).get("axes") or {}).items()):
        if isinstance(spec, dict):
            add("Motor %s" % axis, spec.get("device"), spec.get("attribute", "position"))
    return out


def read_point(gateway, items):
    """The per-point values now: {"device/attribute": number or text}; an item that cannot be read is None."""
    out = {}
    for item in items:
        try:
            value = gateway.read_attribute(item["device"], item["attribute"])["value"]
        except Exception:                               # noqa: BLE001 (a device off: NaN in the file)
            value = None
        if isinstance(value, bool):
            value = float(value)
        elif not isinstance(value, (int, float, str)):
            value = None
        out[name_of(item)] = value
    return out
