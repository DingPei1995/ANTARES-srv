#!/usr/bin/env python3
"""COOX's recording list, from a report of tools/test_recording_config.sh (archived) and its Tango library:

    python tools/lib/coox_recording.py reports/recording_config_<server>_<time>.txt [library.json.gz]
        -> programs/python_control/data/coox_recording.json

The SOLEIL recording chain that COOX uses (RecordingManager storage/management/recordingmanager.1, TangoRecorder
storage/recorder/tangorecorder.1) records:
  - the devices of its lists: recordingDevices (context "default": at the start of a scan, "Pre Acquisition") and
    postRecordingDevices (context "post_acq": at its end);
  - for each device, the attributes of its recording schema (TangoRecorder's attribute `configuration`: a schema per
    device, else per Tango class), each in a context: none (= default), [post_acq], [mbsdata] (with EVERY analyser
    frame: the PI stage, Phi, Theta, the photon energy), [scientadata].
The result lists, per context, (device, attribute, NeXus name) as COOX writes them: the card Data format offers them
("COOX's list"). Only reads files.
"""
import gzip
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(REPO, "programs", "python_control", "data", "coox_recording.json")


def _spectrum(lines, start):
    """The values of a SPECTRUM attribute printed by the report ('[0] a', '      [1] b', ...) from line `start`."""
    out = []
    for line in lines[start:]:
        found = re.match(r"^\s+\[(\d+)\] ?(.*)$", line)
        if not found:
            break
        out.append(found.group(2))
    return out


def read_report(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    device, out = None, {}
    for n, line in enumerate(lines):
        if line.startswith("DEVICE "):
            device = line.split()[1]
        found = re.match(r"^    (\w+)  \[8 SPECTRUM READ\]", line)
        if not found:
            continue
        name = found.group(1)
        if device == "storage/management/recordingmanager.1" and name in ("recordingDevices", "postRecordingDevices",
                                                                         "recordingConfigurationList"):
            out[name] = _spectrum(lines, n + 1)
        elif device == "storage/recorder/tangorecorder.1" and name == "configuration":
            out["schema"] = _spectrum(lines, n + 1)
    return out


def parse_schema(lines):
    """{name (lower case: a device or a class): [(context, attribute, nexus name)]}."""
    schemas, name, context = {}, None, "default"
    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if not raw.startswith(" ") and line.endswith(":"):
            name, context = line[:-1].strip().lower(), "default"
            schemas.setdefault(name, [])
            continue
        if name is None:
            continue
        text = line.strip()
        found = re.match(r"^\[(\w+)\]$", text)
        if found:
            context = found.group(1)
            continue
        if text.startswith("@") or text.startswith('"'):
            continue                                    # directives, literal values
        found = re.match(r"^([A-Za-z_][\w<>\-]*)\s*:\s*(\S.*)$", text)
        if found and "<" not in found.group(1):
            schemas[name].append((context, found.group(1), found.group(2).split("/")[-1]))
    return schemas


def classes_of(library_path):
    with gzip.open(library_path, "rt", encoding="utf-8") as fh:
        lib = json.load(fh)
    return {d.lower(): (info.get("class") or "") for d, info in (lib.get("devices") or {}).items()}


def build(report, library):
    got = read_report(report)
    schemas = parse_schema(got.get("schema") or [])
    classes = classes_of(library)
    lists = {"default": got.get("recordingDevices") or [], "post_acq": got.get("postRecordingDevices") or []}
    out = {"source": os.path.basename(report), "configurations": got.get("recordingConfigurationList") or [],
           "contexts": {"default": "at the start of a scan (COOX: Pre Acquisition)",
                        "post_acq": "at the end of a scan (COOX: Post Acquisition)",
                        "mbsdata": "with every analyser frame (COOX: the data of each point)"},
           "items": [], "devices_without_schema": []}
    seen = set()

    def add(context, device, attribute, nexus, why):
        key = (context, device.lower(), attribute.lower())
        if key not in seen:
            seen.add(key)
            out["items"].append({"context": context, "device": device.lower(), "attribute": attribute,
                                 "nexus": nexus, "from": why})
    for listed, devices in lists.items():
        for device in devices:
            dev = device.lower()
            klass = classes.get(dev, "")
            entries = schemas.get(dev)
            why = "device schema"
            if entries is None:
                entries, why = schemas.get(klass.lower()), "class schema %s" % klass
            if not entries:
                out["devices_without_schema"].append("%s (%s)" % (dev, klass or "class unknown"))
                continue
            for context, attribute, nexus in entries:
                # a device of the start list gives its default and frame entries; of the end list its post_acq ones
                if (listed == "default" and context in ("default", "mbsdata")) or \
                        (listed == "post_acq" and context == "post_acq"):
                    add(context, dev, attribute, nexus, why)
    # the [mbsdata] lines of the analyser record these devices with each frame (@record ... [mbsdata])
    for raw in got.get("schema") or []:
        found = re.match(r"^\s*@record\s+(\S+)\s+\[mbsdata\]", raw)
        if found:
            for context, attribute, nexus in schemas.get(found.group(1).lower(), []):
                if context == "mbsdata":
                    add("mbsdata", found.group(1).lower(), attribute, nexus, "device schema (@record)")
    return out


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    report = argv[0]
    library = argv[1] if len(argv) > 1 else None
    if library is None:
        sys.path.insert(0, os.path.join(REPO, "programs", "python_control"))
        from acquisition import data_format
        library = data_format.library_file()
    out = build(report, library)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    counts = {}
    for item in out["items"]:
        counts[item["context"]] = counts.get(item["context"], 0) + 1
    print("written %s: %s; without a schema: %s" % (OUT, counts, ", ".join(out["devices_without_schema"]) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
