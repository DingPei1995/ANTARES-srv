#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Make the simulation show the real beamline readings: install the snapshot written by
Run_Beamline_Check.bat (tools/beamline_check.py) as data/sim_snapshot.json.

    python tools/use_snapshot.py logs/beamline_check/beamline_check_latest.zip
    python tools/use_snapshot.py some_folder/beamline_check_20261125_101500_sim_snapshot.json
    python tools/use_snapshot.py --remove          back to the invented values

The simulation (tango_access/backend_sim.py) reads the file when a program starts: restart the
windows opened with --simulate. The tests always ignore it (ANTARES_SIM_SNAPSHOT=off).
"""
from __future__ import print_function

import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "data", "sim_snapshot.json")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--remove":
        if os.path.isfile(TARGET):
            os.remove(TARGET)
            print("removed %s: the simulation uses invented values again" % TARGET)
        else:
            print("no snapshot installed")
        return 0
    source = argv[0]
    if source.lower().endswith(".zip"):
        with zipfile.ZipFile(source) as zf:
            names = [n for n in zf.namelist() if n.endswith("_sim_snapshot.json")]
            if not names:
                print("no *_sim_snapshot.json in %s" % source)
                return 1
            text = zf.read(names[0]).decode("utf-8")
            source = "%s:%s" % (source, names[0])
    else:
        with open(source, "r", encoding="utf-8") as fh:
            text = fh.read()
    data = json.loads(text)
    devices = data.get("devices") or {}
    if not devices:
        print("%s has no devices: not installed" % source)
        return 1
    if data.get("simulated_source"):
        print("WARNING: this snapshot was taken in SIMULATION (--simulate), not on the beamline")
    with open(TARGET, "w", encoding="utf-8") as fh:
        fh.write(text)
    values = sum(len(d.get("attributes") or {}) for d in devices.values())
    silent = sum(1 for d in devices.values() if d.get("error"))
    print("installed %s\n  -> %s\n  taken %s: %d devices (%d did not answer), %d values" % (
        source, TARGET, data.get("taken"), len(devices), silent, values))
    print("Restart the programs opened with --simulate to see the real values.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
