#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The focusing optic in use, one global setting (config/current_optics.py; the Beamtime Assistant's Current optics):
written and read back, names normalised, and used by Data acquisition: the anti-collision model of preflight.py and
the default optic of the scan forms. Without the file, each keeps its own default.

    python tests/test_current_optics.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    base = tempfile.mkdtemp(prefix="optics_test_")
    os.environ["ANTARES_OPTICS_FILE"] = os.path.join(base, "optics.json")
    from config import current_optics as co
    from acquisition import preflight, scans
    from acquisition.engine import load_config
    config = load_config()
    focus = next(s for s in scans.ALL if s.id == "focus")
    motor = next(s for s in scans.ALL if s.id == "motor_scan")

    def default(scan):
        return next(f for f in scan._fields(config) if f["key"] == "optic")["default"]

    check("not set: read() gives the default; the anti-collision keeps the config's optic",
          co.read() is None and co.read("x") == "x"
          and preflight.settings(config)["optic"] == (config.get("collision_check") or {}).get("optic", "ZP"))
    check("names normalised (ZP, CAP S, Marco mirror ...)",
          co.normalise("ZP") == co.ZONE_PLATE and co.normalise("CAP S") == co.CAPILLARY
          and co.normalise("Marco mirror") == co.MACRO_MIRROR)
    co.write("Capillary", by="test")
    check("capillary: read back; anti-collision and the forms' default Capillary",
          co.read() == co.CAPILLARY and preflight.settings(config)["optic"] == "Capillary"
          and default(focus) == "Capillary" and default(motor) == "Capillary",
          (co.read(), default(focus), default(motor)))
    co.write("zone plate + OSA")
    check("zone plate: anti-collision ZP, forms ZP", preflight.settings(config)["optic"] == "ZP"
          and default(focus) == "ZP" and default(motor) == "ZP")
    co.write("macro mirror")
    check("macro mirror: no optic body (None); Focus scan (ZP / capillary only) keeps ZP",
          preflight.settings(config)["optic"] == "None" and default(motor) == "None" and default(focus) == "ZP",
          (default(motor), default(focus)))
    try:
        co.write("lens")
        refused = False
    except ValueError:
        refused = True
    check("an unknown optic is refused and the file kept", refused and co.read() == co.MACRO_MIRROR)
    print("\n%d checks, %d failed" % (len(CHECKS), CHECKS.count(False)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
