#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
READ-ONLY probe for the tango acquisition mode (step 1): the ScanServer and the RecordingManager.
Answered test items T1-T4 of ANTARES-srv docs/python_control/ACQUISITION_MODES.md (section 3; only for the ScanServer way, not in use). Reads configuration only: nothing is
written, no command is sent (the Gateway is forced read-only, as in tools/readonly_test.py).

    python tools/scanserver_probe.py

What it prints:
  - ScanServer i12-m-c00/ex/scan.1: type / format / writable of every attribute that
    acquisition/scanserver.py would write (actuators, sensors, timebases, trajectories,
    integrationTimes, runName, actuatorsDelay, recordData) and of pointNumber; its commands
  - RecordingManager: its commands (is RecordDefaultList there? which Record... commands exist?), the
    recordingDevices list (is I12-M-CX1/EX/MBS in it?), and the last lines of its log, to see which
    action COOX sends after each cut
  - the MBS device: commands and whether Image32 / DeflX are writable / readable
Result: logs/scanserver_probe/probe_<time>.log (+ probe_latest.log).
"""
from __future__ import print_function

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from acquisition import engine, scanserver                        # noqa: E402
from config import settings as settings_module                     # noqa: E402
from tango_access.gateway import Gateway                           # noqa: E402

OUT = os.path.join(ROOT, "logs", "scanserver_probe")


def main():
    lines = []

    def say(text=""):
        print(text)
        lines.append(text)

    settings = settings_module.load()
    from tango_access.backend_tango import TangoBackend
    backend = TangoBackend(settings.get("tango_host") or None, settings.get("timeout_ms", 3000))
    gateway = Gateway(backend, read_only=True, allow_unlock=False, log_read_errors=False)
    config = engine.load_config()
    spec = scanserver.spec_of(config)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    say("ScanServer / RecordingManager probe (read only), %s, TANGO_HOST %s" % (stamp, backend.host))

    def infos(device):
        try:
            return backend.attribute_infos(device)
        except Exception as exc:
            say("   attributes of %s not read: %s" % (device, str(exc).splitlines()[0]))
            return {}

    def commands(device):
        try:
            return backend.command_infos(device)
        except Exception as exc:
            say("   commands of %s not read: %s" % (device, str(exc).splitlines()[0]))
            return {}

    device = spec["device"]
    say("\n1. ScanServer %s" % device)
    try:
        say("   State %s | %s" % gateway.read_state(device))
    except Exception as exc:
        say("   State not read: %s" % str(exc).splitlines()[0])
    found = infos(device)
    for key, name in sorted(spec["attributes"].items()):
        info = found.get(name.lower())
        say("   %-18s %-18s %s" % (key, name, "MISSING" if info is None else
                                   "%s %s %s" % (info["type"], info["data_format"],
                                                 "WRITABLE" if info["writable"] else "read only")))
    cmds = commands(device)
    say("   commands: %s" % ", ".join(sorted(c["name"] for c in cmds.values())))
    for key, name in spec["commands"].items():
        say("   command %-6s %-8s %s" % (key, name, "present" if name.lower() in cmds else "MISSING"))
    for name in ("trajectories", "integrationTimes", "actuators", "sensors", "timebases"):
        try:
            value = gateway.read_attribute(device, name)["value"]
            say("   now %-17s %r" % (name, value if not isinstance(value, list) or len(value) < 10 else value[:10]))
        except Exception as exc:
            say("   now %-17s not read (%s)" % (name, str(exc).splitlines()[0][:100]))

    rec = config.get("recording", {}).get("device", "storage/management/recordingmanager.1")
    say("\n2. RecordingManager %s" % rec)
    cmds = commands(rec)
    say("   commands: %s" % ", ".join(sorted(c["name"] for c in cmds.values())))
    wanted = (config.get("recording", {}).get("per_point") or {}).get("command", "RecordDefaultList")
    say("   per-point command %s: %s" % (wanted, "present" if wanted.lower() in cmds else "MISSING"))
    for name in ("recordingDevices", "preRecordingDevices", "postRecordingDevices", "log"):
        try:
            value = gateway.read_attribute(rec, name)["value"]
            value = list(value) if isinstance(value, (list, tuple)) else [value]
            if name == "recordingDevices":
                say("   %s: %d, MBS in it: %s" % (name, len(value), any("cx1/ex/mbs" == str(v).lower()[-10:]
                                                                         or str(v).lower().endswith("cx1/ex/mbs")
                                                                         for v in value)))
            if name == "log":
                say("   last 40 log lines (which 'Handle action ...' follows each cut?):")
                for line in value[-40:]:
                    say("      " + str(line))
            else:
                for item in value:
                    say("      " + str(item))
        except Exception as exc:
            say("   %s not read (%s)" % (name, str(exc).splitlines()[0][:100]))

    mbs = "i12-m-cx1/ex/mbs"
    say("\n3. MBS %s" % mbs)
    cmds = commands(mbs)
    say("   commands: %s" % ", ".join(sorted(c["name"] for c in cmds.values())))
    found = infos(mbs)
    for name in ("DeflX", "Image32", "State"):
        info = found.get(name.lower())
        say("   %-8s %s" % (name, "MISSING" if info is None else "%s %s %s" % (
            info["type"], info["data_format"], "WRITABLE" if info["writable"] else "read only")))

    text = "\n".join(lines) + "\n"
    os.makedirs(OUT, exist_ok=True)
    for name in ("probe_%s.log" % stamp, "probe_latest.log"):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    print("\nwritten: %s" % os.path.join(OUT, "probe_%s.log" % stamp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
