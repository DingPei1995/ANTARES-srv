#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ONE read-only check of everything the acquisition update needs from the beamline, made so that it
does not disturb a measurement in progress. Double-click Run_Beamline_Check.bat; send back the one
file it names at the end: logs/beamline_check/beamline_check_<time>.zip

What it does NOT do (so the users measuring now are not disturbed):
  - writes nothing, sends no Tango command (Gateway forced read-only; the backend lock refuses too)
  - sends NOTHING to the TCP server of GenAcqTE.vi: whether its ports listen is read from the list
    of this PC (netstat), without connecting
  - opens no window (no Data viewer), changes no file outside logs/beamline_check/
  - reads the analyser image once only; every read is spaced (about 20 reads per second at most,
    and 2 analyser reads per second during the watch)

Steps (test items of docs/ACQUISITION_MODES_CN.md in brackets):
  1. this PC, Python, PyTango, TANGO_HOST, the acquisition configuration
  2. A1Soft files: *TangoInstance, EPICS\\EpicsPar.txt                                       (D1)
  3. TCP ports of GenAcqTE.vi listening? which program owns them (netstat, no connection)  (D1)
  4. the analyser: every item of the Analyser page, read once, + one image summary;
     attribute list of the device against the page                                      (R1, R3, R4)
  5. ScanServer scan.1: attributes the ScanServer mode would write (type, writable), commands (T1)
  6. RecordingManager: commands, recordingDevices (MBS in it?), last log lines           (T2, T3)
  7. snapshot of the REAL readings: every value the interface shows (same list as readonly_test.py),
     read once and spaced, + the Analyser page + the image binned -> _sim_snapshot.json; copied to
     data/sim_snapshot.json it makes the simulation show the real values (backend_sim.py)
  8. passive watch (default 5 min) of the analyser, ScanServer and RecordingManager while the
     users measure: state changes, points, entries recorded, RecordingManager actions    (T2, T4)
Everything is packed into ONE file to send: logs/beamline_check/beamline_check_<time>.zip

    python tools/beamline_check.py                 default: watch 300 s
    python tools/beamline_check.py --watch 900
    python tools/beamline_check.py --simulate      checks the tool itself (no beamline)
Closing the window or Ctrl+C at any time is harmless: the report written so far stays.
"""
from __future__ import print_function

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from acquisition.analyser_readout import error_text           # noqa: E402

OUT = os.path.join(ROOT, "logs", "beamline_check")
MBS_TANGO = "i12-m-cx1/ex/mbs"


class Report(object):
    """Sections written as they come (a crash or a closed window keeps them); at the end the file is
    written again with the SUMMARY and the ERRORS first."""

    def __init__(self, path):
        self.path = path
        self.sections, self.summary, self.errors = [], [], []
        self.data = {}
        self._current = None

    def section(self, title):
        self._current = [title, []]
        self.sections.append(self._current)
        print("\n== %s" % title)
        self._flush()

    def line(self, text=""):
        print("   " + text if text else "")
        self._current[1].append(text)

    def result(self, status, text):
        """status: OK | PROBLEM | INFO | ANSWER"""
        self.summary.append("[%-7s] %s" % (status, text))
        print("   => [%s] %s" % (status, text))

    def error(self, where, exc):
        text = error_text(exc, 300)
        tb = traceback.format_exc().strip().splitlines()[-4:]
        self.errors.append("%s | %s\n      %s" % (where, text, "\n      ".join(tb)))
        self.line("ERROR %s" % text)
        self._flush()

    def _text(self, final):
        lines = []
        if final:
            lines += ["SUMMARY", "-------"] + (self.summary or ["(nothing)"]) + [""]
            lines += ["ERRORS (%d)" % len(self.errors), "----------"] + (self.errors or ["none"]) + [""]
            lines += ["DETAILS", "-------"]
        for title, body in self.sections:
            lines += ["", "== " + title] + ["   " + l if l else "" for l in body]
        return "\n".join(lines) + "\n"

    def _flush(self, final=False):
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.write(self._text(final))
        except OSError:
            pass

    def close(self):
        self._flush(final=True)
        latest = os.path.join(OUT, "beamline_check_latest.log")
        try:
            with open(latest, "w", encoding="utf-8") as fh:
                fh.write(self._text(True))
            with open(self.path[:-4] + ".json", "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=1, default=str)
        except OSError:
            pass


class Spaced(object):
    """The Gateway, with a pause before every read (never more than `rate` reads per second)."""

    def __init__(self, gateway, rate=20.0):
        self.gateway, self.gap, self.last = gateway, 1.0 / rate, 0.0
        self.reads = 0

    def _wait(self):
        pause = self.last + self.gap - time.time()
        if pause > 0:
            time.sleep(pause)
        self.last = time.time()
        self.reads += 1

    def read_state(self, device):
        self._wait()
        return self.gateway.read_state(device)

    def read_attribute(self, device, attribute):
        self._wait()
        return self.gateway.read_attribute(device, attribute)


def short(value, n=160):
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)) and len(value) > 8:
        value = "%s ... (%d values)" % (list(value[:6]), len(value))
    text = repr(value)
    return text if len(text) <= n else text[:n - 3] + "..."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--watch", type=float, default=300.0, help="seconds of passive watch (default 300)")
    parser.add_argument("--tango-host", default=None)
    parser.add_argument("--simulate", action="store_true", help="fake devices: checks the tool, not the beamline")
    parser.add_argument("--rate", type=float, default=20.0, help="reads per second at most (default 20)")
    args = parser.parse_args(argv)

    os.makedirs(OUT, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    rep = Report(os.path.join(OUT, "beamline_check_%s.log" % stamp))
    started = time.time()
    try:
        run(rep, args)
    except KeyboardInterrupt:
        rep.result("INFO", "stopped by the user (Ctrl+C) after %.0f s; what was done is above" % (time.time() - started))
    except Exception as exc:                            # the tool itself failed: still write the report
        rep.section("Tool failure")
        rep.error("beamline_check", exc)
    rep.result("INFO", "duration %.0f s; nothing was written, no command sent, nothing sent to GenAcqTE.vi's TCP "
               "server" % (time.time() - started))
    rep.close()
    bundle = rep.path[:-4] + ".zip"
    try:                                                # ONE file to send: report + its data + the snapshot
        import zipfile
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in (rep.path, rep.path[:-4] + ".json", getattr(rep, "snapshot_path", None)):
                if path and os.path.isfile(path):
                    zf.write(path, os.path.basename(path))
        import shutil
        shutil.copyfile(bundle, os.path.join(OUT, "beamline_check_latest.zip"))
    except OSError as exc:
        print("zip not written (%s): send the .log and the _sim_snapshot.json instead" % exc)
        bundle = rep.path
    print("\n" + "=" * 78)
    print("Send this ONE file:  %s" % bundle)
    print("(inside: the report %s, its data and the snapshot of the real readings)" % os.path.basename(rep.path))
    print("%d problem(s), %d error(s)" % (sum(1 for s in rep.summary if s.startswith("[PROBLEM")), len(rep.errors)))
    return 0


def run(rep, args):
    from acquisition import analyser_readout, engine, modes, scanserver
    from config import settings as settings_module
    from tango_access.gateway import Gateway

    # ---- 1 -------------------------------------------------------------------------------
    rep.section("1. This PC and the program")
    rep.line("time %s, computer %s, Windows %s, Python %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), platform.node(),
                                                            platform.release(), platform.python_version()))
    settings = settings_module.load([])
    config = engine.load_config()
    mode = config["_mode"]
    rep.line("settings.json: backend=%s read_only=%s (this check is read-only whatever it says)"
             % (settings.get("backend"), settings.get("read_only")))
    rep.line("acquisition_mode = %s; analyser device %s; storage %s" % (mode["mode"], mode["analyser_device"],
                                                                     mode["storage"]))
    if args.simulate:
        from tango_access.backend_sim import SimBackend
        from ui import app as app_module
        backend = SimBackend(app_module._load_data())
        rep.result("INFO", "SIMULATION: this run checks the tool only, not the beamline")
    else:
        from tango_access.backend_tango import TangoBackend
        backend = TangoBackend(args.tango_host or settings.get("tango_host") or None, settings.get("timeout_ms", 3000))
        try:
            import tango
            rep.line("PyTango %s, TANGO_HOST %s" % (tango.__version__, backend.host))
        except Exception as exc:
            rep.error("PyTango", exc)
    gateway = Gateway(backend, read_only=True, allow_unlock=False, log_read_errors=False)
    gw = Spaced(gateway, max(0.5, min(float(args.rate), 50.0)))   # never faster than 50 reads per second
    rep.data["mode"] = mode

    # ---- 2 -------------------------------------------------------------------------------
    rep.section("2. A1Soft files (read only)  [D1]")
    try:
        a1 = modes.a1soft_interface(config)
        for key in ("folder", "file", "tango_instance", "interface", "note"):
            if a1.get(key) is not None:
                rep.line("%-15s %s" % (key, a1[key]))
        epics = None
        if a1.get("file"):
            epics = os.path.join(os.path.dirname(os.path.dirname(a1["file"])), "EPICS", "EpicsPar.txt")
            if os.path.isfile(epics):
                rep.line("EpicsPar.txt: " + " | ".join(l.strip() for l in open(epics, encoding="latin-1") if l.strip()))
            else:
                rep.line("EpicsPar.txt: not found (%s): GenAcqTE.vi uses its default ports" % epics)
        if a1.get("interface"):
            rep.result("ANSWER", "D1 file: *TangoInstance = %s -> GenAcqTE.vi starts its %s interface"
                       % (a1["tango_instance"], a1["interface"]))
        else:
            rep.result("INFO", "A1Soft files not readable here (%s)" % a1.get("note", "?"))
        rep.data["a1soft"] = a1
    except Exception as exc:
        rep.error("A1Soft files", exc)

    # ---- 3 -------------------------------------------------------------------------------
    rep.section("3. TCP ports of GenAcqTE.vi (netstat of this PC, NO connection)  [D1]")
    try:
        ports = config.get("direct", {}).get("ports", {})
        wanted = {int(ports.get("command", 1234)): "command", int(ports.get("data", 1235)): "data",
                  int(ports.get("live", 1236)): "live"}
        listening = listening_ports()
        names = process_names()
        found = {}
        for port, role in sorted(wanted.items()):
            pid = listening.get(port)
            found[role] = pid
            rep.line("%-8s %5d  %s" % (role, port, "LISTENING, process %s (%s)" % (pid, names.get(pid, "?"))
                                        if pid else "not listening"))
        labview = sorted({pid for pid, name in names.items() if "labview" in name.lower()})
        rep.line("LabVIEW processes: %s" % (", ".join("%s" % p for p in labview) or "none found"))
        if labview:
            own = sorted(p for p, pid in listening.items() if pid in labview)
            rep.line("ports LabVIEW listens on: %s" % (own or "none"))
        if all(found.values()):
            rep.result("ANSWER", "D1: the TCP server of GenAcqTE.vi IS listening now (with the Tango interface) -> "
                       "step 2 may not need a change of HardwareDefinitions.txt")
        elif any(found.values()):
            rep.result("PROBLEM", "D1: only some TCP ports listen: %s" % found)
        else:
            rep.result("ANSWER", "D1: the TCP server of GenAcqTE.vi is NOT listening (Tango interface only)")
        rep.data["ports"] = {"wanted": wanted, "found": found, "labview": labview}
    except Exception as exc:
        rep.error("netstat", exc)

    # ---- 4 -------------------------------------------------------------------------------
    mbs = config.get("analyser", {}).get("device", MBS_TANGO)
    rep.section("4. The analyser %s: every item of the Analyser page, read once  [R1 R3 R4]" % mbs)
    readings = None
    try:
        readings = analyser_readout.read_all(gw, config, with_image=False)
        values = {r["attribute"]: r.get("value") for rows in readings["sections"].values() for r in rows}
        try:                                            # the image: read ONCE, kept for the snapshot
            from acquisition import livedata
            raw = gw.read_attribute(mbs, analyser_readout.page_config(config)["image_attribute"])["value"]
            rep.image_array = livedata.as_image(raw)
            readings["image"] = analyser_readout.summarize_image(raw, values.get)
        except Exception as exc:
            readings["image"] = {"error": error_text(exc, 300)}
        rep.line("State %s | %s" % (readings["state"], " ".join(str(readings["status"]).split())[:200]))
        bad = []
        for section in analyser_readout.page_config(config)["sections"]:
            rep.line("[%s]" % section["title"])
            for row in readings["sections"].get(section["key"], []):
                if row.get("error"):
                    bad.append(row["attribute"])
                    rep.line("  %-24s %-12s ERROR %s" % (row["label"], row["attribute"], row["error"]))
                else:
                    rep.line("  %-24s %-12s %s" % (row["label"], row["attribute"], full(row["value"])))
        image = readings.get("image") or {}
        if image.get("error"):
            rep.line("[Image] ERROR %s" % image["error"])
            bad.append("Image32")
        else:
            rep.line("[Image] %s: %s (rows = slices / angle, columns = energy steps), total %.6g, max %.6g" % (
                analyser_readout.page_config(config)["image_attribute"], image.get("shape"), image.get("total", 0),
                image.get("max", 0)))
            rep.line("        angle axis %s %s; energy axis %s %s" % (image.get("angles"), image.get("angle_label"),
                                                                     image.get("energies"), image.get("energy_label")))
        rep.data["analyser_readings"] = readings
        if readings["state"] == "NO ANSWER":
            rep.result("PROBLEM", "analyser %s does not answer: %s" % (mbs, readings["status"]))
        elif bad:
            rep.result("PROBLEM", "R1: %d item(s) of the Analyser page cannot be read: %s" % (len(bad), ", ".join(bad)))
        else:
            rep.result("OK", "R1: every item of the Analyser page and the image were read (compare section 4 "
                       "with the LabVIEW front panel)")
    except Exception as exc:
        rep.error("analyser readings", exc)
    try:
        infos = getattr(backend, "attribute_infos", None)
        if infos is not None and not args.simulate:
            names = infos(mbs)
            page = [f[2] for f in analyser_readout.fields(config)]
            missing = [a for a in page if a.lower() not in names]
            extra = sorted(n["name"] for k, n in names.items() if k not in {a.lower() for a in page}
                           and k not in ("state", "status"))
            rep.line("device attributes: %d; on the page but not on the device: %s" % (len(names), missing or "none"))
            rep.line("on the device but not on the page: %s" % (", ".join(extra) or "none"))
            writable_page = {f[2] for f in analyser_readout.fields(config) if f[4]}
            not_w = [a for a in writable_page if a.lower() in names and not names[a.lower()]["writable"]]
            if missing or not_w:
                rep.result("PROBLEM", "R4: page items missing on the device %s; settable on the page but read only "
                           "on the device %s" % (missing, not_w))
            else:
                rep.result("OK", "R4: every page item exists on the device; every settable one is writable")
    except Exception as exc:
        rep.error("analyser attribute list", exc)

    # ---- 5 -------------------------------------------------------------------------------
    spec = scanserver.spec_of(config)
    scan = spec["device"]
    rep.section("5. ScanServer %s  [T1]" % scan)
    try:
        rep.line("State %s | %s" % tuple(" ".join(str(v).split())[:160] for v in gw.read_state(scan)))
        infos = getattr(backend, "attribute_infos", None)
        problems = []
        if infos is not None and not args.simulate:
            found = infos(scan)
            for key, name in sorted(spec["attributes"].items()):
                info = found.get(name.lower())
                if info is None:
                    problems.append("%s missing" % name)
                    rep.line("%-18s %-18s MISSING" % (key, name))
                else:
                    rep.line("%-18s %-18s %s %s %s" % (key, name, info["type"], info["data_format"],
                                                       "WRITABLE" if info["writable"] else "read only"))
                    if key not in ("point_number",) and not info["writable"]:
                        problems.append("%s read only" % name)
            commands = {k: v["name"] for k, v in backend.command_infos(scan).items()}
            rep.line("commands: %s" % ", ".join(sorted(commands.values())))
            for key, name in spec["commands"].items():
                if name.lower() not in commands:
                    problems.append("command %s missing" % name)
        for name in ("runName", "actuators", "sensors", "timebases", "trajectories", "integrationTimes",
                     "pointNumber", "scanCompletion", "dataRecorded"):
            try:
                rep.line("now %-17s %s" % (name, short(gw.read_attribute(scan, name)["value"])))
            except Exception as exc:
                rep.line("now %-17s not read (%s)" % (name, error_text(exc, 100)))
        if not args.simulate:
            rep.result("PROBLEM" if problems else "OK", "T1: ScanServer attributes for the ScanServer mode: %s"
                       % ("; ".join(problems) if problems else "all present and writable"))
    except Exception as exc:
        rep.error("ScanServer", exc)

    # ---- 6 -------------------------------------------------------------------------------
    rec = config.get("recording", {}).get("device", "storage/management/recordingmanager.1")
    rep.section("6. RecordingManager %s  [T2 T3]" % rec)
    log_seen = []
    try:
        rep.line("State %s | %s" % tuple(" ".join(str(v).split())[:200] for v in gw.read_state(rec)))
        if not args.simulate:
            commands = sorted(v["name"] for v in backend.command_infos(rec).values())
            rep.line("commands: %s" % ", ".join(commands))
            wanted = (config.get("recording", {}).get("per_point") or {}).get("command", "RecordDefaultList")
            rep.result("OK" if wanted in commands else "PROBLEM", "T2: per-point command %s %s on the "
                       "RecordingManager" % (wanted, "exists" if wanted in commands else "does NOT exist"))
        devices = gw.read_attribute(rec, "recordingDevices")["value"]
        devices = list(devices) if isinstance(devices, (list, tuple)) else [devices]
        has_mbs = any(str(d).strip().lower() == MBS_TANGO for d in devices)
        rep.line("recordingDevices (%d): %s" % (len(devices), ", ".join(str(d) for d in devices)))
        if not args.simulate:
            rep.result("ANSWER", "T3: I12-M-CX1/EX/MBS %s in recordingDevices" % ("IS" if has_mbs else "is NOT"))
        for name in ("currentRecordingConfiguration", "recordingConfigurationList", "rootNode", "fileCounter",
                     "recording", "expName", "acqName"):
            try:
                rep.line("now %-30s %s" % (name, short(gw.read_attribute(rec, name)["value"])))
            except Exception as exc:
                rep.line("now %-30s not read (%s)" % (name, error_text(exc, 100)))
        log = gw.read_attribute(rec, "log")["value"]
        log_seen = [str(l) for l in (log if isinstance(log, (list, tuple)) else [log])]
        rep.line("last 60 lines of its log:")
        for line in log_seen[-60:]:
            rep.line("   " + line)
    except Exception as exc:
        rep.error("RecordingManager", exc)

    # ---- 6b ------------------------------------------------------------------------------
    rep.section("6b. STOP buttons and emergency STOP ALL MOTORS: do their targets exist? (command lists only)")
    try:
        stop_targets(rep, backend, args)
    except Exception as exc:
        rep.error("stop targets", exc)

    # ---- 7 -------------------------------------------------------------------------------
    rep.section("7. Snapshot of the real readings of the interface (for the simulation)")
    try:
        snapshot(rep, gw, config, mbs, readings, args)
    except Exception as exc:
        rep.error("snapshot", exc)

    # ---- 8 -------------------------------------------------------------------------------
    rep.section("8. Passive watch %.0f s of the analyser, ScanServer, RecordingManager  [T2 T4]" % args.watch)
    watch(rep, gw, mbs, scan, rec, args.watch, log_seen)


def stop_targets(rep, backend, args):
    """Every (device, command) of config/emergency.json and of the group STOP buttons of config/layout.json:
    the command list of each device is read (Tango database / device, never the command itself)."""
    from config import corrections, layout as layout_config
    with open(os.path.join(ROOT, "config", "emergency.json"), "r", encoding="utf-8") as fh:
        emergency = json.load(fh)
    targets = []
    fe = emergency.get("close_front_end") or {}
    if fe.get("device"):
        targets.append((fe["device"], fe["command"], "CLOSE FRONT END"))
    targets += [(t["device"], t["command"], "STOP ALL MOTORS: %s" % t.get("what", "")) for t in
                emergency.get("stop_all_motors", [])]
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    corrections.apply(data)
    for panel in layout_config.resolve(data)["panels"]:
        for group in layout_config.walk(panel["groups"]):
            for device, name in (group.get("stop") or {}).get("targets", []):
                targets.append((device, name, "STOP of %s / %s" % (panel["title"], group["title"])))
    info = getattr(backend, "command_infos", None)
    if info is None or args.simulate:
        rep.line("%d targets (simulation: not checked)" % len(targets))
        return
    missing, cache = [], {}
    for device, command, used_by in targets:
        key = device.lower()
        if key not in cache:
            try:
                cache[key] = {c.lower() for c in info(device)}
            except Exception as exc:
                cache[key] = error_text(exc, 120)
        found = cache[key]
        if isinstance(found, str):
            missing.append("%s/%s (device: %s)" % (device, command, found))
            rep.line("MISSING  %-45s %-10s %s  <- %s" % (device, command, found, used_by))
        elif command.lower() not in found:
            missing.append("%s/%s (no such command)" % (device, command))
            rep.line("MISSING  %-45s %-10s no such command  <- %s" % (device, command, used_by))
    rep.line("%d targets on %d devices checked, %d missing" % (len(targets), len(cache), len(missing)))
    rep.result("PROBLEM" if missing else "OK", "STOP / emergency targets: %s" % (
        "; ".join(missing[:10]) + (" ..." if len(missing) > 10 else "") if missing else
        "every device exists and has its stop command"))


SNAPSHOT_MAX_VALUES = 200          # longer spectra are cut (the length is kept)
SNAPSHOT_IMAGE = (100, 250)        # the analyser image is kept binned to at most angles x energies


def snapshot(rep, gw, config, mbs, readings, args):
    """Every value the interface reads (the same list as tools/readonly_test.py: devices of the panels, of
    the scans, of the Data storage window), read once, spaced, plus the items of the Analyser page and a
    binned copy of the analyser image. Written to sim_snapshot_<time>.json: tango_access/backend_sim.py
    uses such a file (data/sim_snapshot.json) so that the simulation shows the real values."""
    from acquisition import livedata
    from config import corrections
    from tools import readonly_test
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    corrections.apply(data)
    with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
        acq = json.load(fh)
    expected = readonly_test.build_expected(data, acq)
    items = [i for i in expected.values() if i.get("in_interface")]
    pairs = sum(len(i["attrs"]) + 1 for i in items)
    rate = 1.0 / gw.gap
    rep.line("%d devices, %d values (State included); about %.0f s at %g reads per second" % (
        len(items), pairs, pairs / rate, rate))
    out = {"_comment": "Real readings of the ANTARES interface, read-only (tools/beamline_check.py). Copy to "
                       "data/sim_snapshot.json: the simulation then shows these values (tango_access/backend_sim.py).",
           "taken": time.strftime("%Y-%m-%d %H:%M:%S"), "simulated_source": bool(args.simulate), "devices": {}}
    failed_devices, failed_values, done = [], 0, 0
    next_note = time.time() + 15
    for item in sorted(items, key=lambda i: i["device"].lower()):
        device = item["device"]
        entry = {"device": device, "attributes": {}}
        try:
            entry["state"], entry["status"] = gw.read_state(device)
            entry["status"] = str(entry["status"])[:500]
        except Exception as exc:
            entry["error"] = error_text(exc)
            failed_devices.append(device)
            out["devices"][device.lower()] = entry
            done += len(item["attrs"]) + 1
            continue                                    # the device does not answer: do not insist
        for key, spec in sorted(item["attrs"].items()):
            try:
                payload = gw.read_attribute(device, spec["name"])
                entry["attributes"][key] = snap_value(payload, spec["name"])
            except Exception as exc:
                failed_values += 1
                entry["attributes"][key] = {"name": spec["name"], "error": error_text(exc, 160)
                                            if str(exc) else type(exc).__name__}
        out["devices"][device.lower()] = entry
        done += len(item["attrs"]) + 1
        if time.time() > next_note:
            next_note = time.time() + 15
            print("   ... snapshot %d / %d values" % (done, pairs))
    # the Analyser page (more items than the interface list) and the image, binned
    page = out["devices"].setdefault(mbs.lower(), {"device": mbs, "attributes": {}})
    for rows in ((readings or {}).get("sections") or {}).values():
        for row in rows:
            if not row.get("error"):
                page["attributes"].setdefault(row["attribute"].lower(), {"name": row["attribute"],
                                                                         "value": row["value"]})
    image = getattr(rep, "image_array", None)
    if image is not None:
        small, angles, energies = livedata.reduce_cut(image, None, None, *SNAPSHOT_IMAGE)
        page["attributes"]["image32"] = {"name": "Image32", "value": [[round(float(v), 2) for v in row]
                                                                     for row in small.tolist()],
                                         "binned_from": list(image.shape), "writable": False}
    path = rep.path[:-4] + "_sim_snapshot.json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, default=str)
    rep.snapshot_path = path
    rep.line("written: %s (%.0f kB)" % (os.path.basename(path), os.path.getsize(path) / 1024.0))
    rep.line("devices that did not answer (%d): %s" % (len(failed_devices), ", ".join(failed_devices) or "none"))
    rep.line("values that could not be read: %d (marked 'error' in the file)" % failed_values)
    rep.result("OK", "snapshot of the real readings: %d devices, %d values (%d devices did not answer, %d values "
               "unreadable) -> %s" % (len(items), pairs, len(failed_devices), failed_values, os.path.basename(path)))


def snap_value(payload, name):
    """What the simulation needs of one reading: value (spectra cut, images left out), unit, format,
    quality, writable."""
    value = payload.get("value")
    if hasattr(value, "tolist"):
        value = value.tolist()
    out = {"name": name, "unit": payload.get("unit") or "", "format": payload.get("format") or "",
           "quality": payload.get("quality") or "VALID", "writable": bool(payload.get("writable"))}
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], (list, tuple)):
        out.update(value=None, image_shape=[len(value), len(value[0])])          # images: shape only
    elif isinstance(value, (list, tuple)) and len(value) > SNAPSHOT_MAX_VALUES:
        out.update(value=list(value[:SNAPSHOT_MAX_VALUES]), length=len(value))
    else:
        out["value"] = value if isinstance(value, (int, float, str, bool, list, tuple, type(None))) else str(value)
    return out


RM_LOG_ACTIONS = ((re.compile(r"Handle action (\w+)"), None),
                  (re.compile(r"associated with context default"), "RecordDefaultList"),
                  (re.compile(r"associated with context post_acq"), "RecordPostAcqList"))


def rm_action(line):
    """The RecordingManager action a log line stands for, or None. RecordDefaultList / RecordPostAcqList
    do not write 'Handle action': they show as 'Recording devices associated with context default /
    post_acq' (log of 2026-11-24)."""
    for pattern, name in RM_LOG_ACTIONS:
        match = pattern.search(line)
        if match:
            return name or match.group(1)
    return None


def watch(rep, gw, mbs, scan, rec, seconds, log_seen):
    """Every second: analyser State + ActScans, ScanServer state / point, RecordingManager state / entry.
    Every 10 s: new lines of the RecordingManager log. Written: ONE line per analyser cut (start, end,
    duration, scans, ScanServer point, gap to the previous cut) and every change of the other values;
    ActScans itself is not written at every step. At the end: timings and the answers T2 / T4."""
    items = [(mbs, None), (mbs, "ActScans"), (scan, None), (scan, "pointNumber"), (scan, "runName"),
             (rec, None), (rec, "recording"), (rec, "rootNode"), (rec, "fileCounter")]
    last, actions, cuts = {}, [], []
    seen = set(log_seen)
    cut_start, last_end, max_scans, point_at_end, point_steps = None, None, 0, None, []
    end = time.time() + seconds
    next_log, next_dot = time.time() + 10, time.time() + 30
    rep.line("(one line per analyser cut; other values: only their changes)")
    while time.time() < end:
        cycle = time.time()
        now = time.strftime("%H:%M:%S")
        for device, attribute in items:
            try:
                value = gw.read_state(device)[0] if attribute is None else gw.read_attribute(device, attribute)["value"]
            except Exception as exc:
                value = "ERROR %s" % error_text(exc, 100)
            key = "%s/%s" % (device, attribute or "State")
            old = last.get(key, "<none>")
            last[key] = value
            if key == "%s/ActScans" % mbs:              # summarised per cut, not written at every step
                if isinstance(value, (int, float)):
                    max_scans = max(max_scans, value)
                continue
            if old == value:
                continue
            if key == "%s/State" % mbs and old != "<none>":
                if value == "RUNNING" and cut_start is None:
                    cut_start, max_scans = time.time(), 0
                elif old == "RUNNING" and value != "RUNNING" and cut_start is not None:
                    duration, gap = time.time() - cut_start, (cut_start - last_end) if last_end else None
                    last_end = time.time()
                    cuts.append({"duration": duration, "gap": gap, "scans": max_scans})
                    rep.line("%s  cut %d: %.1f s, ActScans up to %s%s; ScanServer point %s" % (
                        now, len(cuts), duration, max_scans, "" if gap is None else ", %.1f s after the previous"
                        % gap, last.get("%s/pointNumber" % scan)))
                    cut_start = None
                elif old == "RUNNING" and value != "RUNNING":   # the cut began before the watch: no timing
                    last_end = time.time()
                    rep.line("%s  cut ended (it began before the watch); ScanServer point %s" % (
                        now, last.get("%s/pointNumber" % scan)))
                continue
            if key == "%s/pointNumber" % scan and old != "<none>":
                # does the point counter step when a cut ends? (T4)
                point_steps.append(last_end is not None and time.time() - last_end <= 2.5
                                   or last.get("%s/State" % mbs) != "RUNNING")
                continue
            if old == "<none>":
                rep.line("%s  %-45s %s" % (now, key, short(value, 80)))
            else:
                rep.line("%s  %-45s %s -> %s" % (now, key, short(old, 60), short(value, 60)))
        if time.time() >= next_log:
            next_log = time.time() + 10
            try:
                log = gw.read_attribute(rec, "log")["value"]
                for line in (log if isinstance(log, (list, tuple)) else [log]):
                    line = str(line)
                    if line not in seen:
                        seen.add(line)
                        rep.line("%s  RM log: %s" % (time.strftime("%H:%M:%S"), line))
                        action = rm_action(line)
                        if action:
                            actions.append(action)
            except Exception:
                pass
        if time.time() >= next_dot:
            next_dot = time.time() + 30
            rep._flush()
            print("   ... %.0f s left, %d cut(s) seen" % (max(0, end - time.time()), len(cuts)))
        time.sleep(max(0.0, 1.0 - (time.time() - cycle)))
    rep.data["watch"] = {"cuts": cuts, "rm_actions": actions, "point_steps_at_cut_end": point_steps}
    if cuts:
        durations = [c["duration"] for c in cuts]
        gaps = [c["gap"] for c in cuts if c["gap"] is not None]
        rep.result("ANSWER", "timing: %d cut(s), each %.1f s on average (%.1f .. %.1f)%s" % (
            len(cuts), sum(durations) / len(durations), min(durations), max(durations),
            "; dead time between cuts %.1f s on average" % (sum(gaps) / len(gaps)) if gaps else ""))
    rep.result("ANSWER", "T2 watch: RecordingManager actions during the watch: %s" % (
        ", ".join(actions) if actions else "none (during a ScanServer scan the ScanServer records the points)"))
    if point_steps:
        rep.result("ANSWER", "T4 watch: the ScanServer pointNumber went up %d time(s), %d of them when an analyser "
                   "cut ended -> pointNumber = number of points done" % (len(point_steps), sum(point_steps)))
    if not cuts:
        rep.result("INFO", "no acquisition during the watch: T2/T4 need the check again while COOX measures")


def full(value):
    if hasattr(value, "tolist"):
        value = value.tolist()
    if value is None:
        return "-----"
    if isinstance(value, float):
        return "%.10g" % value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v).strip() for v in value)
    return str(value)


def listening_ports():
    """{port: pid} of the TCP ports LISTENING on this PC (netstat -ano), no connection made."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=30).stdout
    ports = {}
    for line in out.splitlines():
        parts = line.split()
        # a listening socket has no remote end (0.0.0.0:0 / [::]:0); the state word depends on the Windows language
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[2] in ("0.0.0.0:0", "[::]:0") \
                and parts[3].upper() != "ESTABLISHED":
            try:
                ports[int(parts[1].rsplit(":", 1)[1])] = parts[4]
            except (ValueError, IndexError):
                pass
    return ports


def process_names():
    """{pid: image name} (tasklist)."""
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=30).stdout
    names = {}
    for line in out.splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) >= 2:
            names[cells[1].strip('"')] = cells[0].strip('"')
    return names


if __name__ == "__main__":
    sys.exit(main())
