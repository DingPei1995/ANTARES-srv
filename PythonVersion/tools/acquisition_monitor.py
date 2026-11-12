# -*- coding: utf-8 -*-
"""
Read-only monitor of a measurement that is running NOW (started from COOX / LabVIEW, or from
this interface). Nothing is written, no command is sent.

It answers two questions:
  1. Can the Data viewer catch the data of the running measurement?
     The analyser image (Image32) is read during and after each acquisition, reduced to a
     spectrum and appended to the live file of the Data viewer (scan_results/_live/live.jsonl).
     The viewer is started and shows these spectra as they arrive.
  2. How does the data go back to the server?
     Every change of the analyser, the scan server, the recording manager and the devices of the
     storage chain is written with its time. When a new file is recorded, its path, the
     destination, the file list, the end of the recorder log and the state of the chain are dumped.

    python tools/acquisition_monitor.py                 2 minutes, one reading per second
    python tools/acquisition_monitor.py --duration 1800 --period 0.5
    python tools/acquisition_monitor.py --no-viewer     do not start the Data viewer
    python tools/acquisition_monitor.py --simulate      fake devices: checks this tool only

Stop earlier with Ctrl+C, or close the window: the report is written line by line, only the
summary is missing when the window is closed.
Reports: logs/acquisition_monitor/monitor_<date>_<time>.log and monitor_latest.log
Do not start a scan of the Python interface while this runs: both write the viewer's live file.
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tango_access.gateway import Gateway                                  # noqa: E402

OUT_DIR = os.path.join(ROOT, "logs", "acquisition_monitor")
LIVE_FILE = os.path.join(ROOT, "scan_results", "_live", "live.jsonl")
MBS = "i12-m-cx1/ex/mbs"
RECORDING = "storage/management/recordingmanager.1"
SCAN = "i12-m-c00/ex/scan.1"
SLICER = "i12-m-cx1/ex/dataslicer.1"
CHAIN_PATTERNS = ("storage/*", "*/*/tangorecorder*", "*/*/fsmonitor*", "*/*/filetransfer*", "*/*/datarecorder*")
# read every period; a line is written when the value changes
WATCH = {
    MBS: ["State", "ActScans", "NoScans", "Frames", "Acquisition", "LensMode", "PASSENERGY", "CenterKE", "StartKE",
          "EndKE", "StepSize", "DeflX", "DeflY", "NoSlices", "NoSteps", "TotSteps", "OverRange"],
    RECORDING: ["State", "fileName", "recording", "recordingSession", "currentFileName", "lastFileName", "fileCounter",
                "sessionCounter", "userCounter", "acqName", "rootNode", "startTime", "mbsRegion", "phiIndex",
                "thetaIndex", "dataSubDirectory", "rootFileName", "currentRecordingConfiguration"],
    SCAN: ["State", "runName", "scanNumber", "scanCompletion", "runCompletion", "pointNumber", "dataRecorded",
           "generatedNexusFileName", "scanStartDate", "scanEndDate"],
    SLICER: ["State", "File", "Folder"],
}
# dumped when a new file is recorded
ON_NEW_FILE = ["lastFile", "lastFilePath", "lastDestination", "spoolDestPath", "storageDestPath", "destinationURI",
               "fileList", "recordingHistory", "elapsedTime", "currentRecordingConfiguration"]
FLOAT_NOISE = 0.002                                     # smaller moves of a number are not reported
NOISY = ("currenttime", "elapsedtime", "log")           # change all the time: not reported as changes


def short(value, limit=160):
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], (list, tuple)):
            return "[image %d x %d]" % (len(value), len(value[0]))
        text = "[%s]" % ", ".join(repr(v) for v in value[:60]) + (" ... %d values" % len(value) if len(value) > 60 else "")
    else:
        text = repr(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


class Monitor(object):
    def __init__(self, gateway, real, period, say):
        self.gateway, self.backend, self.real, self.period, self.say = gateway, gateway.backend, real, period, say
        self.last, self.errors = {}, {}
        self.acquisitions, self.files, self.images, self.live = 0, 0, 0, None
        self.running, self.last_partial, self.image_sum = False, 0.0, None

    # ---- reading -----------------------------------------------------------
    def read(self, device, attribute):
        """Value, or None (the error is reported once per attribute)."""
        key = "%s/%s" % (device, attribute)
        try:
            if attribute == "State":
                value = self.gateway.read_state(device)[0]
            else:
                value = self.gateway.read_attribute(device, attribute)["value"]
            if key in self.errors:
                self.say("READ OK AGAIN  %s" % key)
                del self.errors[key]
            return value
        except Exception as exc:
            text = " ".join(str(exc).split())[:200]
            if self.errors.get(key) != text:
                self.errors[key] = text
                self.say("READ FAILED    %s : %s" % (key, text))
            return None

    def devices_of_chain(self):
        find = getattr(self.backend, "find_devices", None)
        found = []
        if find is None:
            return found
        for pattern in CHAIN_PATTERNS:
            try:
                found += [d for d in find(pattern) if d.lower() not in [f.lower() for f in found]]
            except Exception as exc:
                self.say("database search %s failed: %s" % (pattern, " ".join(str(exc).split())[:120]))
        return found

    def snapshot(self, device, skip_images=True, tail=25):
        """Every attribute of a device, once."""
        self.say("")
        self.say("---- %s" % device)
        try:
            if self.real:
                info = self.backend.device_db_info(device)
                self.say("     server %s   class %s   host %s   started %s" % (
                    info.get("ds_full_name"), info.get("class_name"), info.get("host"), info.get("started_date")))
            state, status = self.gateway.read_state(device)
            self.say("     State %s   Status: %s" % (state, " ".join(str(status).split())[:300]))
        except Exception as exc:
            self.say("     NOT REACHABLE: %s" % " ".join(str(exc).split())[:200])
            return
        if not self.real:
            return
        try:
            infos = self.backend.attribute_infos(device)
        except Exception as exc:
            self.say("     attribute list failed: %s" % " ".join(str(exc).split())[:200])
            return
        for key in sorted(infos):
            info = infos[key]
            if key in ("state", "status") or (skip_images and info["data_format"].upper() == "IMAGE"):
                continue
            try:
                value = self.gateway.read_attribute(device, info["name"])["value"]
            except Exception as exc:
                self.say("     %-32s FAILED  %s" % (info["name"], " ".join(str(exc).split())[:140]))
                continue
            if isinstance(value, (list, tuple)) and key in ("log", "recordinghistory", "info") and len(value) > tail:
                self.say("     %-32s last %d of %d lines:" % (info["name"], tail, len(value)))
                for line in value[-tail:]:
                    self.say("         %s" % str(line)[:300])
            elif isinstance(value, (list, tuple)) and value and all(isinstance(v, str) for v in value):
                self.say("     %-32s %d values:" % (info["name"], len(value)))
                for line in value[:120]:
                    self.say("         %s" % str(line)[:300])
            else:
                self.say("     %-32s %s" % (info["name"], short(value, 400)))

    # ---- the analyser image -> the live file of the Data viewer -------------
    def start_live(self):
        try:
            os.makedirs(os.path.dirname(LIVE_FILE), exist_ok=True)
            self.live = open(LIVE_FILE, "w", encoding="utf-8")
            self._live({"type": "start", "scan": "monitor", "title": "Monitor of the running measurement "
                        "(read-only): spectra of the analyser image", "dry_run": False, "saved": False,
                        "started": time.strftime("%Y-%m-%d %H:%M:%S"), "step": 1, "steps": 1})
        except OSError as exc:
            self.say("live file not written (%s): the Data viewer will show nothing" % exc)
            self.live = None

    def _live(self, record):
        if self.live is None:
            return
        try:
            self.live.write(json.dumps(record) + "\n")
            self.live.flush()
        except (OSError, TypeError, ValueError):
            pass

    def image(self, why):
        """Read Image32, report its size, its sum and the time of the read; send the spectrum to the viewer."""
        started = time.time()
        image = self.read(MBS, "Image32")
        took = time.time() - started
        if not isinstance(image, (list, tuple)) or not image:
            return
        rows = image if isinstance(image[0], (list, tuple)) else [image]
        spectrum = [float(sum(column)) for column in zip(*rows)]
        total = float(sum(spectrum))
        low, step = self.read(MBS, "EScaleMin"), self.read(MBS, "EScaleMult")
        try:
            axis = [float(low) + i * float(step) for i in range(len(spectrum))]
        except (TypeError, ValueError):
            axis = list(range(len(spectrum)))
        changed = "" if self.image_sum is None else ("   (changed since the last read)" if total != self.image_sum
                                                     else "   (same as the last read)")
        self.image_sum = total
        self.images += 1
        self.say("IMAGE %-22s %d slices x %d energy steps, total counts %.6g, read in %.2f s%s" % (
            why, len(rows), len(spectrum), total, took, changed))
        self._live({"type": "point", "x": self.images, "x_label": "image read by the monitor (%s)" % why,
                    "total": total, "spectrum": spectrum, "axis": axis,
                    "act_scans": self.last.get(MBS + "/ActScans"), "defl_x": self.last.get(MBS + "/DeflX")})

    # ---- one round ------------------------------------------------------------
    def poll(self, watch):
        for device, attributes in watch.items():
            for attribute in attributes:
                key = "%s/%s" % (device, attribute)
                value = self.read(device, attribute)
                if value is None:
                    continue
                old = self.last.get(key, self)
                if old is self:
                    self.last[key] = value
                    continue
                if isinstance(value, float) and isinstance(old, (int, float)) and not isinstance(old, bool) \
                        and abs(value - old) <= max(FLOAT_NOISE, 1e-5 * abs(old)):
                    continue                            # encoder noise: not a change
                if value != old:
                    self.last[key] = value
                    if attribute.lower() not in NOISY:
                        self.say("CHANGE  %-58s %s  ->  %s" % (key, short(old, 70), short(value, 90)))
                    self.changed(device, attribute, old, value)
        if self.running and time.time() - self.last_partial >= max(5.0, 3 * self.period):
            self.last_partial = time.time()                 # does the image grow during the acquisition?
            self.image("during acquisition")

    def changed(self, device, attribute, old, value):
        if device == MBS and attribute == "State":
            if value == "RUNNING":
                self.running, self.last_partial = True, time.time()
                self.say("ANALYSER  acquisition started")
            elif old == "RUNNING":
                self.running = False
                self.acquisitions += 1
                self.say("ANALYSER  acquisition %d finished (state %s)" % (self.acquisitions, value))
                self.image("after acquisition")
        elif device == MBS and attribute == "ActScans" and not self.running:
            self.image("ActScans changed")
        elif device == RECORDING and attribute == "lastFileName":
            self.files += 1
            self.say("RECORDING  new file %d: %s" % (self.files, value))
            for name in ON_NEW_FILE:
                got = self.read(RECORDING, name)
                if isinstance(got, (list, tuple)):
                    self.say("     %-30s %d values, the last ones:" % (name, len(got)))
                    for line in got[-8:]:
                        self.say("         %s" % str(line)[:300])
                elif got is not None:
                    self.say("     %-30s %s" % (name, short(got, 400)))
            log = self.read(RECORDING, "log")
            if isinstance(log, (list, tuple)):
                self.say("     end of the recorder log:")
                for line in log[-15:]:
                    self.say("         %s" % str(line)[:300])
            for other in self.chain:
                try:
                    state, status = self.gateway.read_state(other)
                    self.say("     %-44s %-8s %s" % (other, state, " ".join(str(status).split())[:160]))
                except Exception as exc:
                    self.say("     %-44s NOT REACHABLE %s" % (other, " ".join(str(exc).split())[:100]))

    chain = ()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only monitor of the running measurement (sends nothing).")
    parser.add_argument("--duration", type=float, default=120.0, help="seconds (default 120)")
    parser.add_argument("--period", type=float, default=1.0, help="seconds between two readings (default 1)")
    parser.add_argument("--tango-host", help="host:port of the Tango database; default: TANGO_HOST, then settings.json")
    parser.add_argument("--no-viewer", action="store_true", help="do not start the Data viewer")
    parser.add_argument("--simulate", action="store_true", help="fake devices: checks this tool, not Tango")
    args = parser.parse_args(argv)

    out_dir = os.path.join(OUT_DIR, "_simulation") if args.simulate else OUT_DIR
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(out_dir, "monitor_%s.log" % stamp)
    report = open(path, "w", encoding="utf-8")
    latest = open(os.path.join(out_dir, "monitor_latest.log"), "w", encoding="utf-8")   # same lines, as they come

    def say(text=""):
        line = "%s  %s" % (time.strftime("%H:%M:%S") + (".%03d" % int((time.time() % 1) * 1000)), text) if text else ""
        print(line)
        sys.stdout.flush()
        for out in (report, latest):
            out.write(line + "\n")
            out.flush()

    with open(os.path.join(ROOT, "config", "settings.json"), "r", encoding="utf-8") as fh:
        settings = {k: v for k, v in json.load(fh).items() if not k.startswith("_")}
    say("ANTARES - read-only monitor of the running measurement (nothing is written, no command is sent)")
    if args.simulate:
        from tango_access.backend_sim import SimBackend
        with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
            backend = SimBackend(json.load(fh))
        say("backend: SIMULATION")
    else:
        from tango_access.backend_tango import TangoBackend, resolve_tango_host
        host, source = resolve_tango_host(args.tango_host or settings.get("tango_host"))
        say("TANGO_HOST = %s   (from: %s)" % (host or "(not defined)", source))
        if not host:
            say("TANGO_HOST is not defined: nothing done.")
            return 2
        try:
            backend = TangoBackend(host, int(settings.get("timeout_ms", 3000)))
            say("PyTango %s" % backend.version)
        except Exception as exc:
            say("Cannot start: %s" % exc)
            return 2
    gateway = Gateway(backend, read_only=True, allow_unlock=False, log_read_errors=False)
    monitor = Monitor(gateway, not args.simulate, args.period, say)

    # 1. what there is now
    say("")
    say("======== 1. SNAPSHOT: every attribute of the devices of the data chain, now ========")
    monitor.chain = [d for d in monitor.devices_of_chain() if d.lower() != RECORDING]
    say("devices found in the database for the storage chain: %s" % (", ".join(monitor.chain) or "none"))
    for device in [MBS, SCAN, RECORDING, SLICER] + list(monitor.chain):
        monitor.snapshot(device)

    # 2. follow the measurement
    watch = dict((d, list(a)) for d, a in WATCH.items())
    for device in monitor.chain:
        watch[device] = ["State"]
    try:
        with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
            axes = json.load(fh)["motors"]["axes"]
        for name in ("S-N", "S-Z", "S-T", "S-Rz", "S-Rn", "PI X", "PI Y"):
            if name in axes:
                watch.setdefault(axes[name]["device"], []).append(axes[name]["attribute"])
    except (OSError, ValueError, KeyError):
        pass
    say("")
    say("======== 2. FOLLOWING for %d s, one reading every %g s (Ctrl+C stops earlier) ========" % (
        args.duration, args.period))
    say("A line is written when a value changes. Positions of the sample stage are followed too.")
    monitor.start_live()
    if not args.no_viewer and not args.simulate:
        try:
            from runtime import programs
            programs.start("Data_Viewer.pyw")
            say("Data viewer started (keep 'Follow the running scan' ticked): it shows the spectra read here")
        except Exception as exc:
            say("Data viewer not started: %s" % exc)
    monitor.poll(watch)                                  # first values
    for device, attributes in watch.items():
        say("NOW     %-44s %s" % (device, "   ".join("%s=%s" % (a, short(monitor.last.get("%s/%s" % (device, a)), 40))
                                                    for a in attributes if "%s/%s" % (device, a) in monitor.last)))
    monitor.running = monitor.last.get(MBS + "/State") == "RUNNING"
    monitor.image("at the start")
    end = time.time() + args.duration
    try:
        while time.time() < end:
            started = time.time()
            try:
                monitor.poll(watch)
            except Exception as exc:                    # one bad reading must not end the monitor
                say("INTERNAL ERROR in this round (%s: %s); going on" % (type(exc).__name__, exc))
            time.sleep(max(0.05, args.period - (time.time() - started)))
    except KeyboardInterrupt:
        say("stopped by Ctrl+C")
    monitor.image("at the end")
    monitor._live({"type": "end", "scan": "monitor", "state": "finished",
                   "message": "%d images read" % monitor.images, "result_file": None})

    # 3. summary
    stats = getattr(backend, "stats", {})
    say("")
    say("======== 3. SUMMARY ========")
    say("acquisitions of the analyser seen (RUNNING -> not RUNNING): %d" % monitor.acquisitions)
    say("images read and sent to the Data viewer: %d" % monitor.images)
    say("new files recorded (lastFileName changed): %d" % monitor.files)
    say("attributes that could not be read: %d" % len(monitor.errors))
    for key, text in sorted(monitor.errors.items()):
        say("     %s : %s" % (key, text))
    say("sent to Tango: commands %s, attribute writes %s   (must be 0 and 0)" % (
        stats.get("commands_sent", 0), stats.get("writes_sent", 0)))
    say("report: %s" % path)
    report.close()
    latest.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
