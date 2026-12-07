"""The Tango library (2026-12-07): a snapshot of the beamline's Tango database, as Jive and Astor show it, to look up
names, types, units, limits, command arguments and values OFFLINE (without a test on srv11 / srv12).

Made on the servers by tools/archive/tango_scan.sh (double-click; read only): reports/tango_lib_<server>_<time>.json.gz.
Uploaded to GitHub (reports/), then kept in programs/python_control/data/tango_lib/ (the newest one is used).

    python tools/lib/tango_lib.py                      the newest snapshot: summary
    python tools/lib/tango_lib.py find <text>          devices / attributes / commands / properties containing <text>
    python tools/lib/tango_lib.py device <name>        everything about one device (wildcards: i12-m-cx1/ex/*)
    python tools/lib/tango_lib.py check                Python Control's configs against the snapshot (every device,
                                                   attribute and command they name; the sections not verified)
    --file <path>                                  another snapshot

Snapshot format (JSON, gzip): {"meta": {...}, "devices": {name: {"class", "server", "exported", "host", "state",
"status", "properties": {name: [lines]}, "attributes": {name: {"type", "format", "writable", "unit", "label",
"description", "min_value", "max_value", "display_unit", "value", "quality", "error"}}, "commands": {name: {"in_type",
"in_desc", "out_type", "out_desc"}}, "error"}}, "classes": {class: {"properties": {...}}}, "servers": {server: {"host",
"mode", "level", "devices"}}, "starters": {host: {attribute: value}}}.
"""
import argparse
import fnmatch
import glob
import gzip
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTROL = os.path.join(REPO, "programs", "python_control")
LIB_DIR = os.path.join(CONTROL, "data", "tango_lib")
DEVICE_RE = re.compile(r"^[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+$")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CONFIGS = ("acquisition.json", "layout.json", "presets.json", "homing.json", "emergency.json", "vacuum.json")


# ---- files ---------------------------------------------------------------------------------------------------
def newest(paths=None):
    """The newest snapshot of data/tango_lib/ and reports/ (by the time in its name, then the file's time)."""
    if paths is None:
        paths = glob.glob(os.path.join(LIB_DIR, "tango_lib_*.json.gz")) + \
            glob.glob(os.path.join(REPO, "reports", "tango_lib_*.json.gz"))
    if not paths:
        return None
    def stamp(p):                                       # tango_lib[_all]_<server>_<YYYY-MM-DD_HHMMSS>.json.gz
        found = re.search(r"\d{4}-\d{2}-\d{2}_\d{6}", os.path.basename(p))
        return (found.group(0) if found else "", os.path.getmtime(p))
    return max(paths, key=stamp)


def load(path=None):
    path = path or newest()
    if not path:
        raise SystemExit("No Tango library: run tools/archive/tango_scan.sh on srv11 / srv12 and upload the .json.gz")
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        lib = json.load(fh)
    lib.setdefault("meta", {})["file"] = path
    return lib


def save(lib, path):
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(lib, fh, separators=(",", ":"), default=str)


# ---- lookups -------------------------------------------------------------------------------------------------
def _key(lib, device):
    """The device's name as stored (Tango names are not case sensitive)."""
    devices = lib.get("devices", {})
    if device in devices:
        return device
    low = device.lower()
    for name in devices:
        if name.lower() == low:
            return name
    return None


def device(lib, name):
    key = _key(lib, name)
    return lib["devices"][key] if key else None


def _member(table, name):
    for key in table or {}:
        if key.lower() == str(name).lower():
            return key
    return None


def attribute(lib, dev, name):
    info = device(lib, dev)
    key = _member((info or {}).get("attributes"), name)
    return info["attributes"][key] if key else None


def command(lib, dev, name):
    info = device(lib, dev)
    key = _member((info or {}).get("commands"), name)
    return info["commands"][key] if key else None


def find(lib, text):
    """Lines "device [kind name]: detail" where the device, an attribute, command or property name, a property
    line or a description contains `text` (case ignored)."""
    low, out = text.lower(), []
    for name, info in sorted(lib.get("devices", {}).items()):
        if low in name.lower() or low in str(info.get("class", "")).lower():
            out.append("%s: class %s, server %s, %s" % (name, info.get("class"), info.get("server"),
                                                         "exported" if info.get("exported") else "NOT exported"))
        for kind in ("attributes", "commands", "properties"):
            for key, value in (info.get(kind) or {}).items():
                blob = json.dumps(value, default=str)
                if low in key.lower() or low in blob.lower():
                    out.append("%s [%s %s]: %s" % (name, kind[:-1] if kind != "properties" else "property", key,
                                                   _short(blob, 200)))
    return out


def _short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n] + " ..."


# ---- the configs against the snapshot ------------------------------------------------------------------------
def references(config, where=""):
    """(device, name, kind, where) of every name a config gives with a device: in a dict with "device", its other
    plain names (attribute or command: kind "attribute" / "command" when the key says so, else "any"), also in
    nested string lists / string dicts; and every device name given anywhere (kind "device")."""
    out = []

    def names_in(value):
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            return [v for item in value for v in names_in(item)]
        if isinstance(value, dict):
            return [v for item in value.values() for v in names_in(item)]
        return []

    def walk(node, path):
        if isinstance(node, dict):
            dev = node.get("device") if isinstance(node.get("device"), str) else None
            if dev and DEVICE_RE.match(dev):
                for key, value in node.items():
                    if key.startswith("_") or key == "device" or isinstance(value, dict) and "device" in value:
                        continue
                    low = key.lower()
                    kind = "command" if "command" in low else "attribute" if ("attribute" in low or low in (
                        "attrs", "attr", "status_row", "readback")) else "any"
                    if kind == "any" and not isinstance(value, str):
                        continue
                    for name in names_in(value):
                        if NAME_RE.match(name):
                            out.append((dev, name, kind, "%s.%s" % (path, key)))
            for key, value in node.items():
                if not str(key).startswith("_"):
                    walk(value, "%s.%s" % (path, key))
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, "%s[%d]" % (path, i))
        elif isinstance(node, str) and DEVICE_RE.match(node) and ".exclude" not in path and \
                not path.endswith(".pattern"):                  # patterns of devices left out: not names
            out.append((node, None, "device", path))
    walk(config, where)
    return out


def unverified(config, where=""):
    """Paths of the sections with "verified": false."""
    out = []

    def walk(node, path):
        if isinstance(node, dict):
            if node.get("verified") is False:
                out.append(path or "(top)")
            for key, value in node.items():
                walk(value, "%s.%s" % (path, key) if path else key)
    walk(config, where)
    return out


def check(lib, config_dir=None):
    """Report lines: every device / attribute / command the configs name, against the snapshot."""
    config_dir = config_dir or os.path.join(CONTROL, "config")
    lines, missing = [], 0
    for file in CONFIGS:
        path = os.path.join(config_dir, file)
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
        lines.append("\n--- config/%s" % file)
        for section in unverified(config):
            lines.append("NOT VERIFIED section: %s" % section)
        seen = set()
        for dev, name, kind, where in references(config, file):
            if (dev, name, kind) in seen:
                continue
            seen.add((dev, name, kind))
            info = device(lib, dev)
            if info is None:
                if (dev, "missing") in seen:
                    continue
                seen.add((dev, "missing"))
                if any(fnmatch.fnmatch(dev.lower(), p.lower()) for p in lib.get("meta", {}).get("patterns", [])):
                    lines.append("MISSING device %s (%s): not in the Tango database" % (dev, where))
                    missing += 1
                continue                                # outside the scanned patterns: nothing to say
            if name is None:
                if not info.get("exported"):
                    lines.append("NOT RUNNING device %s (%s): in the database, not exported" % (dev, where))
                continue
            attr, cmd = attribute(lib, dev, name), command(lib, dev, name)
            if kind in ("attribute", "any") and attr is not None:
                lines.append("ok attribute %s/%s: %s" % (dev, name, describe_attribute(attr)))
            elif kind in ("command", "any") and cmd is not None:
                lines.append("ok command %s %s: in %s%s -> out %s" % (dev, name, cmd.get("in_type"),
                                                                     " (%s)" % cmd["in_desc"] if cmd.get("in_desc")
                                                                     and cmd["in_desc"] != "Uninitialised" else "",
                                                                     cmd.get("out_type")))
            elif kind != "any":
                if kind == "attribute" and info.get("attributes_error"):
                    lines.append("NOT LISTED attribute %s/%s (%s): this snapshot lost the device's attribute list "
                                 "(%s); scan again" % (dev, name, where, _short(info["attributes_error"], 80)))
                elif not info.get("attributes") and not info.get("commands"):
                    lines.append("NOT READ %s %s/%s (%s): nothing of this device read (not answering, or nothing listed)" % (
                        kind, dev, name, where))
                else:
                    wrong = "a command" if cmd is not None else "an attribute" if attr is not None else None
                    lines.append("MISSING %s %s/%s (%s)%s" % (kind, dev, name, where,
                                                             ": it is %s" % wrong if wrong else ""))
                    missing += 1
    lines.insert(0, "Configs against the Tango library %s (%s, %s): %d missing" % (
        os.path.basename(lib.get("meta", {}).get("file", "")), lib.get("meta", {}).get("server"),
        lib.get("meta", {}).get("date"), missing))
    return lines


def describe_attribute(attr):
    parts = [str(attr.get("type")), str(attr.get("format", "")).lower(), str(attr.get("writable", "")).lower()]
    if attr.get("unit"):
        parts.append("unit %s" % attr["unit"])
    for key in ("min_value", "max_value"):
        if attr.get(key) not in (None, "", "Not specified"):
            parts.append("%s %s" % (key.split("_")[0], attr[key]))
    if "error" in attr:
        parts.append("value NOT READ (%s)" % _short(attr["error"], 80))
    elif "value" in attr:
        parts.append("value %s" % _short(json.dumps(attr["value"], default=str), 80))
    return ", ".join(p for p in parts if p and p != "none")


def summary(lib):
    meta, devices = lib.get("meta", {}), lib.get("devices", {})
    exported = sum(1 for d in devices.values() if d.get("exported"))
    answered = sum(1 for d in devices.values() if d.get("attributes") or d.get("commands"))
    lines = ["Tango library %s" % meta.get("file"),
             "made on %s, %s, TANGO_HOST %s, in %.0f s%s" % (meta.get("server"), meta.get("date"),
                                                           meta.get("tango_host"), meta.get("seconds") or 0,
                                                           "" if meta.get("complete", True) else " (INCOMPLETE: "
                                                           "stopped at the time limit)"),
             "patterns: %s" % ", ".join(meta.get("patterns", [])),
             "%d devices (%d exported, %d answered), %d classes, %d servers, %d hosts with a Starter" % (
                 len(devices), exported, answered, len(lib.get("classes", {})), len(lib.get("servers", {})),
                 len(lib.get("starters", {})))]
    stopped = []
    for host, info in sorted((lib.get("starters") or {}).items()):
        for server in info.get("StoppedServers") or []:
            stopped.append("%s on %s" % (server, host))
    if stopped:
        lines.append("servers STOPPED (Astor): %s" % ", ".join(stopped))
    not_running = sorted(n for n, d in devices.items() if not d.get("exported"))
    if not_running:
        lines.append("devices NOT exported (%d): %s" % (len(not_running), _short(", ".join(not_running), 1500)))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", nargs="?", default="summary", choices=("summary", "find", "device", "check"))
    parser.add_argument("text", nargs="?")
    parser.add_argument("--file")
    args = parser.parse_args(argv)
    lib = load(args.file)
    if args.what == "summary":
        print("\n".join(summary(lib)))
    elif args.what == "find":
        print("\n".join(find(lib, args.text or "")) or "nothing found")
    elif args.what == "device":
        names = [n for n in lib["devices"] if fnmatch.fnmatch(n.lower(), (args.text or "").lower())]
        for name in sorted(names) or ["nothing found"]:
            print(json.dumps({name: lib["devices"].get(name)}, indent=1, default=str))
    else:
        print("\n".join(check(lib)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
