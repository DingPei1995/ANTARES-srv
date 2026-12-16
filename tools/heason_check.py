"""Server test (2026-12-16): the HEASON anticollision of the main chamber and the limits of its 11 motors - READ ONLY.
Run by tools/test_heason.sh.

What it is (owner's Test-data repository, folders HEASON_anticollision / HEASON_anticollision_py3): the motors of the
main chamber (sample stage SN, SRz, SRn, ST, SZ; OSA OS, OX, OZ; zone plate ZS, ZX, ZZ) are driven by one PowerPMAC
controller (ds_PowerPMAC on srv7). Its supplier's anticollision (HEASON) runs IN the controller; the Tango device
pbr.antares/ca/heason-anticollision-ctrl_dataviewer (PowerPMACDataViewer, srv7) shows it: anticollision_RUNNING
(on / off), dutycycle_RUNNING, and for each axis the position and the negative / positive soft limits (<axis>_BL /
<axis>_FL) the controller applies. The old script antares_anticollision_manager.py only switches it on or off (it
writes a code to Admin_CTRL after a password); the Tango library of 2026-12-07 found it OFF ("Anticollision
currently disabled", state ALARM) and every limit and position of the data viewer at 0 (SN read 0 while the motor
was at 64.6 mm): the data viewer did not give real values then.

This test reads, for each of the 11 axes, side by side: the data viewer (position, BL, FL), the motor itself
(position, min / maxPositionSoftwareLimit, the min / max of its position attribute), and Python Control's motor
limits (config/motor_limits.json). Then the anticollision state. NOTHING is written, no command is sent (the
anticollision is neither switched on nor off).
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE) if os.path.basename(HERE) == "tools" else os.path.dirname(os.path.dirname(HERE))
VIEWER = "pbr.antares/ca/heason-anticollision-ctrl_dataviewer"
INIT = "pbr.antares/ca/heason-init-ctrl_dataviewer"
AXES = [("SN", "i12-m-cx1/ex/sample-mt_sn", "mm"), ("SRz", "i12-m-cx1/ex/sample-mt_srz", "deg"),
        ("SRn", "i12-m-cx1/ex/sample-mt_srn", "deg"), ("ST", "i12-m-cx1/ex/sample-mt_st", "mm"),
        ("SZ", "i12-m-cx1/ex/sample-mt_sz", "mm"), ("OS", "i12-m-cx1/op/osa-mt_os", "mm"),
        ("OX", "i12-m-cx1/op/osa-mt_ox", "mm"), ("OZ", "i12-m-cx1/op/osa-mt_oz", "mm"),
        ("ZS", "i12-m-cx1/op/zp-mt_zs", "mm"), ("ZX", "i12-m-cx1/op/zp-mt_zx", "mm"),
        ("ZZ", "i12-m-cx1/op/zp-mt_zz", "mm")]


def first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


def fmt(value):
    if value is None:
        return "-"
    try:
        x = float(value)
    except (TypeError, ValueError):
        return str(value)[:12]
    return "NaN" if math.isnan(x) else "%.4g" % x


def read(proxy, attribute):
    try:
        return proxy.read_attribute(attribute).value
    except Exception as exc:                            # noqa: BLE001
        return "ERR"


def attribute_range(proxy, attribute):
    try:
        conf = proxy.get_attribute_config(attribute)
        low, high = str(conf.min_value), str(conf.max_value)
        return (None if "Not specified" in low else low), (None if "Not specified" in high else high)
    except Exception:                                   # noqa: BLE001
        return None, None


def motor_limits():
    try:
        with open(os.path.join(REPO, "programs", "python_control", "config", "motor_limits.json"), encoding="utf-8") as fh:
            return {k.lower(): v for k, v in json.load(fh)["limits"].items()}
    except (OSError, ValueError, KeyError):
        return {}


def main(tango=None):
    if tango is None:
        try:
            import tango                                # noqa: F811
        except ImportError as exc:
            print("PyTango is not available here (%s): run this on srv11 / srv12 (tools/test_heason.sh)." % exc)
            return 0
    print("=== 1. The HEASON anticollision (%s)" % VIEWER)
    try:
        viewer = tango.DeviceProxy(VIEWER)
        print("  state %s | %s" % (viewer.state(), " / ".join(str(viewer.status()).splitlines())))
        running, duty = read(viewer, "anticollision_RUNNING"), read(viewer, "dutycycle_RUNNING")
        running = None if isinstance(running, str) else bool(running)
        print("  anticollision_RUNNING: %s   dutycycle_RUNNING: %s" % (running, duty))
    except Exception as exc:                            # noqa: BLE001
        viewer, running = None, None
        print("  NOT READABLE: %s" % first_line(exc))
    try:
        init = tango.DeviceProxy(INIT)
        homed = {a: read(init, "InitSate_%s" % a) for a in ("SAMPLE_SN", "SAMPLE_SRz", "SAMPLE_SRn", "SAMPLE_ST",
                                                             "SAMPLE_SZ", "OSA_OS", "OSA_OX", "OSA_OZ", "ZP_ZS",
                                                             "ZP_ZX", "ZP_ZZ")}
        print("  homed (heason-init): %s" % ", ".join("%s %s" % (k.split("_")[-1], v) for k, v in homed.items()))
    except Exception as exc:                            # noqa: BLE001
        print("  heason-init not readable: %s" % first_line(exc))
    limits = motor_limits()
    print("\n=== 2. The limits of each axis, side by side (read now; nothing written)")
    print("  %-4s %-28s | %-30s | %-34s | %-22s | %s" % (
        "axis", "motor", "HEASON viewer: pos  BL .. FL", "motor: pos  softlimit min .. max", "position attr min..max",
        "Python Control limits"))
    findings = []
    for name, device, unit in AXES:
        row = ["%-4s %-28s" % (name, device.split("/")[-1])]
        if viewer is not None:
            vpos, bl, fl = (read(viewer, "%s_%s" % (name, s)) for s in ("pos", "BL", "FL"))
        else:
            vpos = bl = fl = None
        try:
            motor = tango.DeviceProxy(device)
            mpos = read(motor, "position")
            smin, smax = read(motor, "minPositionSoftwareLimit"), read(motor, "maxPositionSoftwareLimit")
            amin, amax = attribute_range(motor, "position")
        except Exception as exc:                        # noqa: BLE001
            mpos = smin = smax = amin = amax = None
            findings.append("%s: the motor cannot be read (%s)" % (name, first_line(exc)))
        mine = limits.get("%s/position" % device, {})
        row.append("%9s  %8s .. %-8s" % (fmt(vpos), fmt(bl), fmt(fl)))
        row.append("%9s  %8s .. %-8s %s" % (fmt(mpos), fmt(smin), fmt(smax), unit))
        row.append("%8s .. %-8s" % (fmt(amin), fmt(amax)))
        row.append("%s .. %s" % (fmt(mine.get("min")), fmt(mine.get("max"))))
        print("  " + " | ".join(row))
        try:
            if viewer is not None and abs(float(vpos) - float(mpos)) > 0.01:
                findings.append("%s: the HEASON viewer says %s, the motor %s: the viewer's values are not the "
                                "controller's now" % (name, fmt(vpos), fmt(mpos)))
        except (TypeError, ValueError):
            pass
        try:
            if float(bl) == 0 and float(fl) == 0:
                findings.append("%s: HEASON limits 0 / 0 (no limit applied, or not read)" % name)
        except (TypeError, ValueError):
            pass
    print("\n=== Findings")
    if running is False:
        findings.insert(0, "the HEASON anticollision is OFF (anticollision_RUNNING False): the controller does not "
                           "protect against collisions now; only Python Control's check before a scan / a write does")
    for line in findings or ["nothing to report"]:
        print("  - " + line)
    print("\nheason: anticollision %s" % ({True: "ON", False: "OFF"}.get(running, "not read")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
