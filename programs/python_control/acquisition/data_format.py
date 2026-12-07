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


def suggestions(config, with_library=True):
    """Attributes offered in the editor: [(label, device, attribute)]: first the usual ones (the config's lists, the
    read-backs beside the forms, the photodiodes, the thermocouples, the ring current, every motor), then COOX's
    recording list (coox_list), then every
    single-value attribute of the Tango library (Jive's view of the database), "device/attribute (type, unit)"."""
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
    for key in FIELDS:                                  # COOX's recording list (both of its tables)
        for item in coox_list(key):
            add(item["label"], item["device"], item["attribute"])
    if with_library:
        for device, attribute, text in library_attributes():
            add("%s/%s%s" % (device, attribute, "  (%s)" % text if text else ""), device, attribute)
    return out


# ---- the Tango library (Jive's view of the database; tools/lib/tango_lib.py, data/tango_lib/) ---------------------
LIB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tango_lib")
# Tango's data types (tango.CmdArgType numbers, as the library stores them) that give one value
TYPES = {"1": "bool", "2": "short", "3": "long", "4": "float", "5": "double", "6": "ushort", "7": "ulong",
         "8": "string", "23": "long64", "24": "ulong64", "27": "enum"}
_LIBRARY = {}


def library_file(folder=None):
    """The newest snapshot of the Tango library (data/tango_lib/tango_lib_<server>_<time>.json.gz), or None."""
    import glob
    import re
    paths = glob.glob(os.path.join(folder or LIB_DIR, "tango_lib_*.json.gz"))
    if not paths:
        return None
    def stamp(p):                                       # tango_lib[_all]_<server>_<YYYY-MM-DD_HHMMSS>.json.gz
        found = re.search(r"\d{4}-\d{2}-\d{2}_\d{6}", os.path.basename(p))
        return (found.group(0) if found else "", os.path.getmtime(p))
    return max(paths, key=stamp)


def library_attributes(path=None):
    """Every attribute of the library that gives ONE value (SCALAR; not State / Status), sorted:
    [(device, attribute, text)] where text says the type, unit and label. [] without a library."""
    import gzip
    path = path or library_file()
    if not path:
        return []
    if path in _LIBRARY:
        return _LIBRARY[path]
    out = []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            lib = json.load(fh)
    except (OSError, ValueError):
        _LIBRARY[path] = out
        return out
    for device, info in (lib.get("devices") or {}).items():
        for attribute, spec in (info.get("attributes") or {}).items():
            if attribute.lower() in ("state", "status") or not isinstance(spec, dict):
                continue
            if str(spec.get("format", "SCALAR")).split(".")[-1] != "SCALAR":
                continue
            kind = TYPES.get(str(spec.get("type")).split(".")[-1], str(spec.get("type") or ""))
            unit = str(spec.get("unit") or "").strip()
            unit = "" if unit.lower() in ("no unit", "none") else unit
            label = str(spec.get("label") or "").strip()
            text = ", ".join(t for t in (kind, unit, label if label and label.lower() != attribute.lower() else "")
                             if t)
            out.append((device.lower(), attribute, text))
    out.sort(key=lambda t: (t[0], t[1].lower()))
    _LIBRARY[path] = out
    return out


def library_devices(pattern="*", path=None):
    """The devices of the library matching a wildcard pattern (case ignored)."""
    import fnmatch
    pattern = (pattern or "*").lower()
    return sorted({d for d, _a, _t in library_attributes(path) if fnmatch.fnmatchcase(d, pattern)})


# ---- COOX's recording list (the SOLEIL recording chain: RecordingManager + TangoRecorder schemas) ------------------
COOX_FILE = os.path.join(os.path.dirname(LIB_DIR), "coox_recording.json")
# the context of COOX's schema -> the table of Data format: default = at the start of a scan, mbsdata = with every
# analyser frame (= at every point here). post_acq (at the end of a scan) has no table here.
COOX_TABLES = {"default": "snapshot", "mbsdata": "per_point"}
ANALYSER = "i12-m-cx1/ex/mbs"                           # its data and region are written by the scan itself


def coox_list(key, path=None, library=None):
    """What COOX records (data/coox_recording.json, made by tools/lib/coox_recording.py from the server test of
    2026-12-07) for a table of Data format: key "snapshot" (its start list) or "per_point" (with every analyser
    frame: photon energy, PI X / Y / Z, Phi, Theta). Only attributes that give one value (the library knows the
    format); not the analyser's own (written by the scan anyway). [{"device", "attribute", "label"}]."""
    try:
        with open(path or COOX_FILE, "r", encoding="utf-8") as fh:
            content = json.load(fh)
    except (OSError, ValueError):
        return []
    single = {(d, a.lower()) for d, a, _t in library_attributes(library)}
    out = []
    for item in content.get("items") or []:
        if COOX_TABLES.get(item.get("context")) != key or item.get("device") == ANALYSER:
            continue
        if single and (item["device"], item["attribute"].lower()) not in single:
            continue                                    # an image, a spectrum, a device gone
        nexus = str(item.get("nexus") or "").replace("$(post)", "").replace("$(mbs_region)", "").strip("_")
        out.append({"device": item["device"], "attribute": item["attribute"],
                    "label": "COOX %s %s" % (item["device"].split("/")[-1], nexus)})
    return clean(out)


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
