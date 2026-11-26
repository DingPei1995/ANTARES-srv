#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
READ-ONLY test of the connection between this program and the Tango system.
Run it BEFORE opening the interface on the real beamline.

    python tools/readonly_test.py                    real Tango, TANGO_HOST of this PC
    python tools/readonly_test.py --tango-host tangodb:20001
    python tools/readonly_test.py --module vacuum    one module only
    python tools/readonly_test.py --device "i12-m-cx1/ex/*"
    python tools/readonly_test.py --all-attributes   also read every other attribute of each device
    python tools/readonly_test.py --simulate         fake devices (checks the tool itself)

What it does, for every device of the interface (data/interface.json) and of
the scans (config/acquisition.json):
    database entry -> ping -> State/Status -> attribute and command lists ->
    read every attribute the interface shows -> check that the attributes the
    interface wants to SET are writable in Tango and that the commands it
    offers exist (configuration is read; nothing is written, no command is sent).

It goes through the same Gateway and backend as the interface, with the
read-only switch forced ON, and it proves at the end that both locks refuse.

Files written in logs/tango_test/ :
    error_log_<time>.log        ONLY what failed, grouped by cause  <- send this one
    readonly_test_<time>.log    full report (every device, every value read)
    readonly_test_<time>.json   the same for a program / the next session
    *_latest.*                  copies of the last run
"""
from __future__ import print_function

import argparse
import difflib
import fnmatch
import json
import os
import platform
import re
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tango_access import errors                                  # noqa: E402
from tango_access.gateway import Gateway, ReadOnlyError         # noqa: E402

OUT_DIR = os.path.join(ROOT, "logs", "tango_test")
# The window "Data storage" of Data acquisition (ui/acquisition.py, RecordingPage): (device, attribute, SET?)
RECORDING_MANAGER = "storage/management/recordingmanager.1"
RECORDING_WINDOW_ATTRS = [
    (RECORDING_MANAGER, "fileName", False),             # the NeXus output name shown on the Scan line
    (RECORDING_MANAGER, "dataSubDirectory", True),
    (RECORDING_MANAGER, "rootFileName", True),
    (RECORDING_MANAGER, "acqName", True),
    (RECORDING_MANAGER, "experimentalType", True),
    (RECORDING_MANAGER, "experimentalConditions", True),
    (RECORDING_MANAGER, "sampleConditions", True),
    (RECORDING_MANAGER, "storageProjectPath", False),
    (RECORDING_MANAGER, "spoolProjectPath", False),
    (RECORDING_MANAGER, "lastFileName", False),
    (RECORDING_MANAGER, "currentFileName", False),
    (RECORDING_MANAGER, "startTime", False),
    (RECORDING_MANAGER, "currentRecordingConfiguration", False),
    (RECORDING_MANAGER, "projectCode", False),
    (RECORDING_MANAGER, "recording", False),
    (RECORDING_MANAGER, "fileCounter", False),
    (RECORDING_MANAGER, "sessionCounter", False),
    (RECORDING_MANAGER, "userCounter", False),
    ("i12-m-c00/ex/scan.1", "scanDuration", False),
    ("i12-m-c00/ex/scan.1", "scanRemainingTime", False),
]
ACQUISITION_EXTRA = ("i12-m-cx1/ex/dataslicer.1", "i12-m-cx1/ex/mbsacquisition-analyzer")
RECORDING_WINDOW_COMMANDS = [
    (RECORDING_MANAGER, "ResetFileCounter"),
    (RECORDING_MANAGER, "ResetSessionCounter"),
    (RECORDING_MANAGER, "ResetUserCounter"),
]


def build_expected(data, acq):
    """{device.lower(): {"device", "module", "attrs": {lower: {...}}, "commands": {lower: {...}}}}"""
    expected = {}

    def entry(device, module=""):
        item = expected.setdefault(device.lower(), {"device": device, "module": module or "",
                                                    "attrs": {}, "commands": {}, "used_by": set()})
        if module and not item["module"]:
            item["module"] = module
        return item

    def attr(item, name, write, used_by):
        a = item["attrs"].setdefault(name.lower(), {"name": name, "write": False, "used_by": set()})
        a["write"] = a["write"] or bool(write)
        a["used_by"].add(used_by)

    def command(item, name, argument, used_by):
        c = item["commands"].setdefault(name.lower(), {"name": name, "argument": argument, "used_by": set()})
        c["used_by"].add(used_by)

    module_of = {}
    for module in data.get("modules", []):
        for device in module.get("devices", []):
            module_of[device.lower()] = module["id"]

    sources = [("equipment " + e.get("name", ""), d) for e in data.get("equipment", {}).values() for d in e["devices"]]
    sources += [("screen " + name, d) for name, s in data.get("screens", {}).items() for d in s["devices"]]
    sources += [("interface", d) for d in data.get("devices", {}).values()]
    for used_by, d in sources:
        if not d.get("device"):
            continue
        item = entry(d["device"], d.get("module") or module_of.get(d["device"].lower(), ""))
        item["used_by"].add(used_by.split(" ")[0])
        for a in d.get("attrs", []):
            attr(item, a["name"], a.get("editable"), used_by)
        for c in d.get("commands", []):
            command(item, c["name"], c.get("argument"), used_by)

    # devices used by the scans
    an = acq.get("analyser", {})
    if an.get("device") and an.get("type", "tango_mbs") == "tango_mbs":
        item = entry(an["device"], "acquisition")
        for key, name in an.get("attributes", {}).items():
            attr(item, name, key not in ("image",), "scan analyser (%s)" % key)
        for key, name in an.get("readbacks", {}).items():
            attr(item, name, False, "scan analyser read-back (%s)" % key)
        for key in ("start_command", "stop_command"):
            if an.get(key):
                command(item, an[key], False, "scan analyser")
    for axis, spec in acq.get("motors", {}).get("axes", {}).items():
        attr(entry(spec["device"]), spec["attribute"], True, "scan axis %s" % axis)
    for group in ("diodes", "counters"):
        for name, spec in acq.get(group, {}).items():
            if isinstance(spec, dict) and spec.get("device"):
                attr(entry(spec["device"]), spec["attribute"], False, "scan %s %s" % (group, name))
    pe = acq.get("photon_energy", {})
    if pe.get("device"):
        attr(entry(pe["device"]), pe["attribute"], True, "scan photon energy")
    rec = acq.get("recording", {})
    if rec.get("device"):
        item = entry(rec["device"], "acquisition")
        for name in ("StartRecording", "NewFile", "RecordDefaultList", "RecordPostAcqList", "EndRecording"):
            command(item, name, None, "scan recording (disabled)" if not rec.get("enabled") else "scan recording")
    pol = acq.get("polarisation", {})
    for und, spec in pol.get("undulators", {}).items():
        attr(entry(spec["device"]), pol["attribute"], True, "scan list polarisation (%s)" % und)
        if pol.get("readback"):
            attr(entry(spec["device"]), pol["readback"], False, "scan list polarisation read-back (%s)" % und)
    for name, spec in acq.get("monitors", {}).items():
        if isinstance(spec, dict) and spec.get("device"):
            attr(entry(spec["device"]), spec["attribute"], False, "scan monitor %s" % name)
    # the window "Scan server and data recording" (same names as in ui/acquisition.py)
    for device, name, write in RECORDING_WINDOW_ATTRS:
        attr(entry(device, "acquisition"), name, write, "scan window recording")
    for device, name in RECORDING_WINDOW_COMMANDS:
        command(entry(device, "acquisition"), name, False, "scan window recording")

    # the STOP buttons: emergency buttons (config/emergency.json) and the STOP of each group (config/layout.json)
    try:
        with open(os.path.join(ROOT, "config", "emergency.json"), "r", encoding="utf-8") as fh:
            emergency = json.load(fh)
        fe = emergency.get("close_front_end", {})
        if fe.get("device"):
            command(entry(fe["device"]), fe["command"], False, "emergency CLOSE FRONT END")
        for target in emergency.get("stop_all_motors", []):
            command(entry(target["device"]), target["command"], False, "emergency STOP ALL MOTORS")
    except (OSError, ValueError):
        pass
    shown = set()
    try:
        from config import layout as layout_config
        resolved = layout_config.resolve(data)
        for panel in resolved["panels"]:
            for group in layout_config.walk(panel["groups"]):
                shown.update(e["device"].lower() for e in group["devices"])
                for device, name in (group.get("stop") or {}).get("targets", []):
                    command(entry(device), name, False, "STOP button of %s" % group["title"])
                    shown.add(device.lower())
    except Exception:
        pass
    # what the interface really shows or uses (the rest only appears on COOX screens)
    shown.update(d["device"].lower() for e in data.get("equipment", {}).values() if e.get("vacuum")
                 for d in e["devices"])
    shown.update(("tdl-i12-m/vi/tdl.1", "tdl-i12-m/vi/pi.4", "tdl-i12-m/vi/diaph.1", "i12-m-c02/op/lt19",
                  "i12-m-c02/op/cryocooler", "i12-m-cx1/ex/tc.2", "ans-c12/ei/m-hu256.2", "ans-c12/ei/m-hu60.1"))
    for key, item in expected.items():
        used_by_tools = any(u.startswith(("scan", "emergency", "STOP")) for a in item["attrs"].values()
                            for u in a["used_by"]) or any(u.startswith(("scan", "emergency", "STOP"))
                                                          for c in item["commands"].values() for u in c["used_by"])
        item["in_interface"] = key in shown or used_by_tools
    return expected


def acquisition_devices(expected):
    """Devices of the Data acquisition program: everything a scan or the recording window uses,
    plus the data slicer and the image analyser that work on the MBS data."""
    def used(item):
        users = [u for a in item["attrs"].values() for u in a["used_by"]]
        users += [u for c in item["commands"].values() for u in c["used_by"]]
        return any(u.startswith("scan") for u in users)
    return [i for i in expected.values() if used(i) or i["device"].lower() in ACQUISITION_EXTRA]


# ---------------------------------------------------------------------------
# one device
# ---------------------------------------------------------------------------
def _summary(value):
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], (list, tuple)):
            return "[image %d x %d]" % (len(value), len(value[0]))
        if value and len(value) <= 32 and all(isinstance(v, str) for v in value):
            return "[%s]" % ", ".join(repr(v) for v in value)       # short text lists (LMList, PEList): in full
        return "[%d values]" % len(value)
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


# srv12 fix: missing upstream. Problems that do not stop the interface from working.
WARNING_CATEGORIES = ("INVALID_QUALITY", "CONFIG_ENCODING", "EXTRA_ATTRIBUTE_FAILED")


def test_device(gateway, item, all_attributes=False):
    backend = gateway.backend
    real = backend.name == "tango"
    device = item["device"]
    result = {"device": device, "module": item["module"], "in_interface": item.get("in_interface", True),
              "db": None, "ping_us": None, "state": None,
              "status": None, "attributes": [], "commands": [], "problems": [], "n_device_attributes": None}

    def problem(category, what, message, extra=None):
        row = {"category": category, "what": what, "message": message,
               "severity": "WARNING" if category in WARNING_CATEGORIES else "ERROR"}
        if extra:
            row.update(extra)
        result["problems"].append(row)

    def failed(what, exc):
        category, reason, text = errors.describe(exc)
        problem(category, what, "%s: %s" % (reason, text))

    # 1. database (does not contact the device)
    if real:
        try:
            result["db"] = backend.device_db_info(device)
        except Exception as exc:
            failed("database entry", exc)
            if result["problems"] and result["problems"][-1]["category"] == "NOT_IN_DATABASE" and \
                    hasattr(backend, "find_devices"):
                member = device.rsplit("/", 1)[-1]
                base = re.sub(r"[._-]?\d.*$", "", member) or member
                try:
                    found = [d for d in backend.find_devices("*%s*" % base) if d.lower() != device.lower()]
                    result["problems"][-1]["similar"] = found[:10]
                except Exception:
                    pass
            return result
        if result["db"].get("exported") is False:
            problem("NOT_EXPORTED", "device", "The database says the device is not exported "
                    "(server %s stopped)" % result["db"].get("ds_full_name", "?"))
            return result
        # 2. is the device server reachable?
        try:
            result["ping_us"] = backend.ping(device)
        except Exception as exc:
            failed("ping", exc)
            return result

    # 3. state and status
    try:
        result["state"], status = gateway.read_state(device)
        result["status"] = " ".join(str(status).split())[:300]
    except Exception as exc:
        failed("State/Status", exc)
        if errors.is_connection_error(exc):
            return result

    # 4. what the device offers
    infos = commands = None
    if real:
        try:
            infos = backend.attribute_infos(device)
            result["n_device_attributes"] = len(infos)
            result["device_attributes"] = sorted(i["name"] for i in infos.values())
        except Exception as exc:
            failed("attribute list", exc)
        try:
            commands = backend.command_infos(device)
            result["device_commands"] = sorted(c["name"] for c in commands.values())
        except Exception as exc:
            failed("command list", exc)

    # 5. attributes the interface uses
    def read(name, wanted_write, used_by, extra=False):
        row = {"name": name, "ok": False, "wanted_write": bool(wanted_write), "used_by": sorted(used_by)}
        info = infos.get(name.lower()) if infos is not None else None
        if infos is not None and info is None:
            close = difflib.get_close_matches(name.lower(), list(infos), n=3, cutoff=0.6)
            row["error"] = "no such attribute"
            problem("ATTRIBUTE_NOT_FOUND", "attribute %s" % name,
                    "The device has no attribute '%s'" % name,
                    {"similar": [infos[c]["name"] for c in close], "used_by": row["used_by"]})
            result["attributes"].append(row)
            return
        if info:
            row.update(type=info["type"], data_format=info["data_format"], writable=info["writable"])
            if wanted_write and not info["writable"]:
                problem("NOT_WRITABLE", "attribute %s" % name,
                        "The interface wants to SET %s but Tango declares it read-only" % info["name"],
                        {"used_by": row["used_by"]})
        try:
            payload = gateway.read_attribute(device, name)
            row.update(ok=True, value=_summary(payload["value"]), quality=payload.get("quality"),
                       unit=payload.get("unit", ""))
            if payload.get("enum_label") is not None:
                row["value"] += " (%s)" % payload["enum_label"]
            if payload.get("quality") == "INVALID":
                problem("INVALID_QUALITY", "attribute %s" % name, "Read, but the quality is INVALID (no value)")
            if payload.get("config_note") and not extra:
                problem("CONFIG_ENCODING", "attribute %s" % name, "Read OK; %s" % payload["config_note"])
        except Exception as exc:
            category, reason, text = errors.describe(exc)
            row["error"] = "%s: %s" % (reason, text)
            if extra:
                problem("EXTRA_ATTRIBUTE_FAILED", "attribute %s" % name,
                        "(not used by the interface) %s: %s" % (reason, text))
            else:
                problem(category, "attribute %s" % name, row["error"], {"used_by": row["used_by"]})
        result["attributes"].append(row)

    for a in sorted(item["attrs"].values(), key=lambda a: a["name"].lower()):
        read(a["name"], a["write"], a["used_by"])
    if all_attributes and infos:
        for key, info in sorted(infos.items()):
            if key in item["attrs"] or key in ("state", "status") or info["data_format"].upper() == "IMAGE":
                continue
            read(info["name"], False, ["(all attributes)"], extra=True)

    # 6. commands the interface offers (existence and argument only; nothing is sent)
    for c in sorted(item["commands"].values(), key=lambda c: c["name"].lower()):
        row = {"name": c["name"], "ok": True, "used_by": sorted(c["used_by"])}
        if commands is not None:
            info = commands.get(c["name"].lower())
            if info is None:
                close = difflib.get_close_matches(c["name"].lower(), list(commands), n=3, cutoff=0.6)
                row["ok"] = False
                problem("COMMAND_NOT_FOUND", "command %s" % c["name"],
                        "The device has no command '%s'" % c["name"],
                        {"similar": [commands[k]["name"] for k in close], "used_by": row["used_by"]})
            else:
                row["in_type"] = info["in_type"]
                takes = "void" not in info["in_type"].lower()
                if c["argument"] is not None and bool(c["argument"]) != takes:
                    problem("ARGUMENT_MISMATCH", "command %s" % c["name"],
                            "The interface %s an argument but Tango says the input type is %s" % (
                                "asks for" if c["argument"] else "sends no", info["in_type"]))
        result["commands"].append(row)
    return result


# ---------------------------------------------------------------------------
# before the devices: network, PyTango, database
# ---------------------------------------------------------------------------
def preflight(host, say):
    """Returns the list of fatal problems (empty = go on).
    TANGO_HOST may list several databases (e.g. tangodb:20001,tangodb:20002: redundant databases).
    PyTango uses any one that answers, so only "none answers" is fatal; one that does not answer is a warning."""
    fatal, problems, reachable = [], [], 0
    entries = [e.strip() for e in host.split(",") if e.strip()]
    for entry in entries:
        try:
            name, port = entry.rsplit(":", 1)
            port = int(port)
        except ValueError:
            problems.append("TANGO_HOST entry '%s' is not host:port" % entry)
            continue
        try:
            ip = socket.gethostbyname(name)
            say("   name resolution   OK      %s -> %s" % (name, ip))
        except socket.error as exc:
            say("   name resolution   FAILED  %s (%s)" % (name, exc))
            problems.append("Cannot resolve the host name '%s'. Check DNS or "
                            "C:\\Windows\\System32\\drivers\\etc\\hosts." % name)
            continue
        try:
            socket.create_connection((ip, port), timeout=3).close()
            say("   database port     OK      %s:%d is reachable" % (ip, port))
            reachable += 1
        except socket.error as exc:
            say("   database port     FAILED  %s:%d (%s)" % (ip, port, exc))
            problems.append("Cannot open %s:%d (network route or firewall)." % (name, port))
    if reachable == 0:
        fatal.extend(problems or ["TANGO_HOST is empty"])
    else:
        for text in problems:
            say("   WARNING (another database of TANGO_HOST answers, the test goes on): %s" % text)
        if len(entries) > 1:
            say("   %d of %d databases of TANGO_HOST answer" % (reachable, len(entries)))
    return fatal


def lock_self_check(gateway, device):
    """Shows that both locks refuse. Nothing is sent: both raise before any network call."""
    out = {}
    try:
        gateway.write_attribute(device, "__lock_self_check__", 0)
        out["gateway"] = "NOT REFUSED"
    except ReadOnlyError:
        out["gateway"] = "refused"
    except Exception as exc:
        out["gateway"] = "unexpected %s" % type(exc).__name__
    try:
        gateway.backend.command(device, "__lock_self_check__")
        out["backend"] = "NOT REFUSED" if gateway.backend.name == "tango" else "not applicable (simulation)"
    except ReadOnlyError:
        out["backend"] = "refused"
    except Exception as exc:
        out["backend"] = "unexpected %s" % type(exc).__name__
    return out


# ---------------------------------------------------------------------------
# reports
# ---------------------------------------------------------------------------
def write_reports(report, stamp):
    os.makedirs(OUT_DIR, exist_ok=True)
    results = report["devices"]
    head = [
        "ANTARES Python interface - READ-ONLY Tango test",
        "date            %s" % report["date"],
        "computer        %s (%s, Python %s)" % (report["computer"], report["platform"], report["python"]),
        "backend         %s   PyTango %s   encoding %s" % (report["backend"], report.get("pytango", "-"),
                                                             report.get("encoding", "-")),
        "TANGO_HOST      %s   (from: %s)" % (report["tango_host"], report["tango_host_source"]),
        "selection       %s" % report["selection"],
        "timeout         %d ms" % report["timeout_ms"],
        "locks           gateway: %s   backend: %s" % (report["locks"].get("gateway"), report["locks"].get("backend")),
        "sent to Tango   commands: %d   attribute writes: %d   (must be 0 and 0)" % (
            report["sent"]["commands_sent"], report["sent"]["writes_sent"]),
        "",
        "devices tested  %d" % len(results),
        "  fully OK      %d" % report["counts"]["ok"],
        "  with errors   %d" % report["counts"]["with_errors"],
        "  warnings only %d" % report["counts"]["warnings_only"],
        "attributes read %d OK, %d failed" % (report["counts"]["attributes_ok"], report["counts"]["attributes_failed"]),
        "",
    ]
    if report.get("fatal"):
        head += ["FATAL - the test could not reach the devices:"] + ["  " + f for f in report["fatal"]] + [""]

    # ---- error log: only what failed, grouped by cause --------------------
    lines = list(head)
    by_category = {}
    hidden = {}                                         # devices that only appear on COOX screens
    for r in results:
        if not r.get("in_interface", True):
            if r["problems"]:
                hidden[r["device"]] = r
            continue
        for p in r["problems"]:
            by_category.setdefault(p["category"], []).append((r, p))
    lines.append("Devices used by this interface first. Devices that only appear on COOX screens are listed "
                 "at the end, for information.")
    lines.append("")
    if not by_category and not report.get("fatal"):
        lines.append("No error: every device of the interface answered and every attribute it uses was read.")
    order = ["DATABASE_UNREACHABLE", "NOT_IN_DATABASE", "NOT_EXPORTED", "SERVER_UNREACHABLE", "TIMEOUT",
             "ATTRIBUTE_NOT_FOUND", "COMMAND_NOT_FOUND", "NOT_WRITABLE", "READ_FAILED", "OTHER",
             "INVALID_QUALITY", "ARGUMENT_MISMATCH", "CONFIG_ENCODING", "EXTRA_ATTRIBUTE_FAILED"]
    for category in order + sorted(set(by_category) - set(order)):
        rows = by_category.get(category)
        if not rows:
            continue
        severity = "WARNING" if category in WARNING_CATEGORIES else "ERROR"
        lines.append("=" * 100)
        lines.append("%s  %s  (%d)" % (severity, category, len(rows)))
        if errors.HINTS.get(category):
            lines.append("  what to do: %s" % errors.HINTS[category])
        lines.append("-" * 100)
        for r, p in sorted(rows, key=lambda rp: (rp[0]["device"].lower(), rp[1]["what"].lower())):
            server = (r.get("db") or {}).get("ds_full_name")
            lines.append("  %-40s %-28s %s" % (r["device"], p["what"], p["message"]))
            details = []
            if p.get("similar"):
                details.append(("devices with a similar name in the database: %s" if category == "NOT_IN_DATABASE"
                                else "similar names on the device: %s") % ", ".join(p["similar"]))
            elif category == "ATTRIBUTE_NOT_FOUND" and r.get("device_attributes"):
                details.append("attributes of the device: %s" % ", ".join(r["device_attributes"]))
            elif category == "COMMAND_NOT_FOUND" and r.get("device_commands") is not None:
                details.append("commands of the device: %s" % (", ".join(r["device_commands"]) or "-"))
            if p.get("used_by"):
                used = p["used_by"]
                details.append("used by: %s%s" % ("; ".join(used[:4]), " ... (+%d)" % (len(used) - 4) if len(used) > 4 else ""))
            if server and category in errors.CONNECTION_CATEGORIES:
                details.append("server: %s" % server)
            for d in details:
                lines.append("  %-40s   %s" % ("", d))
        lines.append("")
    servers = {}
    for r in results:
        if any(p["category"] in errors.CONNECTION_CATEGORIES for p in r["problems"]):
            servers.setdefault((r.get("db") or {}).get("ds_full_name") or "(unknown server)", []).append(r["device"])
    if servers:
        lines.append("=" * 100)
        lines.append("Devices that do not answer, by device server (one stopped server explains all its devices):")
        for server, devices in sorted(servers.items()):
            lines.append("  %-45s %d device(s): %s" % (server, len(devices), ", ".join(sorted(devices))))
        lines.append("")
    if hidden:
        lines.append("=" * 100)
        lines.append("FOR INFORMATION: %d devices NOT used by this interface (only on COOX screens, or removed "
                     "from the interface) had problems:" % len(hidden))
        for device, r in sorted(hidden.items(), key=lambda kv: kv[0].lower()):
            cats = sorted({p["category"] for p in r["problems"]})
            lines.append("  %-42s %s" % (device, ", ".join(cats)))
        lines.append("")
    error_text = "\n".join(lines) + "\n"

    # ---- full report ------------------------------------------------------
    lines = list(head)
    for r in sorted(results, key=lambda r: (r["module"], r["device"].lower())):
        n_err = sum(1 for p in r["problems"] if p["severity"] == "ERROR")
        n_warn = len(r["problems"]) - n_err
        verdict = "OK" if not r["problems"] else ("%d ERROR" % n_err if n_err else "") + (
            " %d WARNING" % n_warn if n_warn else "")
        lines.append("=" * 100)
        lines.append("%s   [%s]   %s" % (r["device"], r["module"] or "-", verdict.strip()))
        db = r.get("db") or {}
        if db:
            lines.append("  server %s   class %s   exported %s" % (db.get("ds_full_name"), db.get("class_name"),
                                                                    db.get("exported")))
        if r["state"] is not None:
            ping = "" if r["ping_us"] is None else "   ping %.1f ms" % (r["ping_us"] / 1000.0)
            lines.append("  state %s%s   status: %s" % (r["state"], ping, r["status"]))
        if r["n_device_attributes"] is not None:
            lines.append("  the device has %d attributes; the interface uses %d" % (
                r["n_device_attributes"], len([a for a in r["attributes"] if "(all attributes)" not in a["used_by"]])))
            lines.append("  attributes of the device: %s" % ", ".join(r.get("device_attributes") or []))
        if r.get("device_commands") is not None:
            lines.append("  commands of the device: %s" % ", ".join(r["device_commands"]))
        for a in r["attributes"]:
            if a["ok"]:
                flags = []
                if a.get("writable") is not None:
                    flags.append("RW" if a["writable"] else "R")
                if a["wanted_write"]:
                    flags.append("interface SETs it")
                lines.append("    attr %-28s = %-28s %-8s %-8s %s" % (
                    a["name"], a["value"], a.get("unit") or "", a.get("quality") or "", ", ".join(flags)))
            else:
                lines.append("    attr %-28s FAILED  %s" % (a["name"], a.get("error", "")))
        for c in r["commands"]:
            lines.append("    cmd  %-28s %s" % (c["name"], ("exists, input %s" % c["in_type"]) if c.get("in_type")
                                               else ("not checked" if c["ok"] else "MISSING")))
        for p in r["problems"]:
            lines.append("  %-7s %-20s %-28s %s" % (p["severity"], p["category"], p["what"], p["message"]))
    full_text = "\n".join(lines) + "\n"

    paths = {}
    for name, text in (("error_log", error_text), ("readonly_test", full_text)):
        for suffix in (stamp, "latest"):
            path = os.path.join(OUT_DIR, "%s_%s.log" % (name, suffix))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            paths.setdefault(name, path)
    for suffix in (stamp, "latest"):
        path = os.path.join(OUT_DIR, "readonly_test_%s.json" % suffix)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, default=lambda o: sorted(o) if isinstance(o, set) else str(o))
        paths.setdefault("json", path)
    return paths, error_text


# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only test of the Tango connection (sends nothing).")
    parser.add_argument("host", nargs="?", help="same as --tango-host")
    parser.add_argument("--tango-host", help="host:port of the Tango database; default: TANGO_HOST, then settings.json")
    parser.add_argument("--simulate", action="store_true", help="fake devices: checks this tool, not Tango")
    parser.add_argument("--module", help="only the devices of one module (vacuum, source, focusing, sample, prep, acquisition, other)")
    parser.add_argument("--device", help="only devices matching this pattern, e.g. i12-m-cx1/vi/*")
    parser.add_argument("--all-attributes", action="store_true",
                        help="also read every other attribute of each device (images excepted)")
    parser.add_argument("--acquisition", action="store_true",
                        help="only the devices of the Data acquisition program (analyser, scan axes, diodes, "
                             "photon energy, scan server, recording), reading EVERY attribute of each; "
                             "reports go to logs/acquisition_test/")
    parser.add_argument("--timeout-ms", type=int, help="Tango timeout per call (default: settings.json)")
    parser.add_argument("--workers", type=int, default=8, help="devices tested in parallel (default 8)")
    args = parser.parse_args(argv)
    global OUT_DIR
    if args.acquisition:
        OUT_DIR = os.path.join(ROOT, "logs", "acquisition_test")
        args.all_attributes = True
    if args.simulate:                           # never over the reports of a real test
        OUT_DIR = os.path.join(OUT_DIR, "_simulation")

    def say(text=""):
        print(text)
        sys.stdout.flush()

    with open(os.path.join(ROOT, "config", "settings.json"), "r", encoding="utf-8") as fh:
        settings = {k: v for k, v in json.load(fh).items() if not k.startswith("_")}
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    from config import corrections
    corrections.apply(data)       # config/tango_corrections.json
    with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
        acq = json.load(fh)
    timeout_ms = args.timeout_ms or int(settings.get("timeout_ms", 3000))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    report = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "computer": socket.gethostname(),
              "platform": platform.platform(), "python": platform.python_version(),
              "backend": "simulation" if args.simulate else "tango", "timeout_ms": timeout_ms,
              "tango_host": "-", "tango_host_source": "-", "fatal": [], "devices": [],
              "selection": "%smodule=%s device=%s all_attributes=%s" % (
                  "DATA ACQUISITION devices, " if args.acquisition else "", args.module or "all",
                  args.device or "all", args.all_attributes),
              "locks": {}, "sent": {"commands_sent": 0, "writes_sent": 0},
              "counts": {"ok": 0, "with_errors": 0, "warnings_only": 0, "attributes_ok": 0, "attributes_failed": 0}}

    say("ANTARES - read-only Tango test (nothing is written, no command is sent)")
    backend = None
    if args.simulate:
        from tango_access.backend_sim import SimBackend
        backend = SimBackend(data)
        report["tango_host"] = "simulation"
    else:
        from tango_access.backend_tango import TangoBackend, resolve_tango_host
        host, source = resolve_tango_host(args.tango_host or args.host or settings.get("tango_host"))
        report["tango_host"], report["tango_host_source"] = host or "(not defined)", source
        say("1. TANGO_HOST = %s   (from: %s)" % (host or "(not defined)", source))
        if not host:
            report["fatal"].append("TANGO_HOST is not defined. On the operation PC type  echo %TANGO_HOST%  ; "
                                   "then run:  python tools/readonly_test.py --tango-host <host:port>")
        else:
            report["fatal"] += preflight(host, say)
        if not report["fatal"]:
            try:
                backend = TangoBackend(host, timeout_ms)
                report["pytango"] = backend.version
                from tango_access import backend_tango as _bt
                report["encoding"] = "fix %s, ORBnativeCharCodeSet=%s" % (
                    getattr(_bt, "ENCODING_FIX", "ABSENT (old backend_tango.py on this PC)"),
                    os.environ.get("ORBnativeCharCodeSet", "-"))
                say("2. PyTango           OK      version %s" % backend.version)
            except ImportError as exc:
                say("2. PyTango           FAILED  %s" % exc)
                report["fatal"].append("PyTango cannot be imported (%s). Install it:  pip install pytango" % exc)
        if backend is not None:
            try:
                info = backend.database_info()
                say("3. Tango database    OK      %s:%s" % (info["host"], info["port"]))
            except Exception as exc:
                say("3. Tango database    FAILED  %s" % errors.short(exc))
                report["fatal"].append("The Tango database does not answer: %s" % errors.short(exc))
                backend = None

    if backend is not None:
        gateway = Gateway(backend, read_only=True, allow_unlock=False, log_read_errors=False)
        expected = build_expected(data, acq)
        items = sorted(acquisition_devices(expected) if args.acquisition else expected.values(),
                       key=lambda i: i["device"].lower())
        if args.module:
            items = [i for i in items if i["module"] == args.module.lower()]
        if args.device:
            items = [i for i in items if fnmatch.fnmatch(i["device"].lower(), args.device.lower())]
        say("4. devices: %d to test, %d at a time, timeout %d ms" % (len(items), args.workers, timeout_ms))
        if items:
            report["locks"] = lock_self_check(gateway, items[0]["device"])
        done = [0]

        def run(item):
            try:
                result = test_device(gateway, item, args.all_attributes)
            except Exception as exc:                     # a bug here must not stop the whole test
                result = {"device": item["device"], "module": item["module"], "db": None, "ping_us": None,
                          "state": None, "status": None, "attributes": [], "commands": [],
                          "n_device_attributes": None,
                          "problems": [{"category": "OTHER", "severity": "ERROR", "what": "test tool",
                                        "message": "%s: %s" % (type(exc).__name__, exc)}]}
            done[0] += 1
            n_err = sum(1 for p in result["problems"] if p["severity"] == "ERROR")
            first = next((p for p in result["problems"] if p["severity"] == "ERROR"), None)
            say("   [%3d/%d] %-42s %s" % (done[0], len(items), item["device"],
                                         "OK" if not result["problems"] else
                                         ("%d error(s): %s %s" % (n_err, first["category"], first["what"]) if first
                                          else "%d warning(s)" % len(result["problems"]))))
            return result

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            report["devices"] = list(pool.map(run, items))
        stats = getattr(backend, "stats", {})
        report["sent"] = {"commands_sent": stats.get("commands_sent", 0), "writes_sent": stats.get("writes_sent", 0)}
        for r in report["devices"]:
            n_err = sum(1 for p in r["problems"] if p["severity"] == "ERROR")
            key = "with_errors" if n_err else ("warnings_only" if r["problems"] else "ok")
            report["counts"][key] += 1
            report["counts"]["attributes_ok"] += sum(1 for a in r["attributes"] if a["ok"])
            report["counts"]["attributes_failed"] += sum(1 for a in r["attributes"] if not a["ok"])

    paths, error_text = write_reports(report, stamp)
    say()
    say(error_text)
    say("Error log   : %s" % paths["error_log"])
    say("Full report : %s" % paths["readonly_test"])
    say("JSON        : %s" % paths["json"])
    if report["fatal"]:
        return 2
    return 1 if report["counts"]["with_errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
