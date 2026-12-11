"""Server test (2026-12-11): the limits of the motors as Tango knows them - READ ONLY. Run by
tools/archive/test_motor_limits.sh (done on srv12 2026-12-11, archived).

Why: the staff card "Motor limits" of Python Control (config/motor_limits.py, off by default) has defaults only where
something is known (config/motor_limits.json). For every value typed in the panels (the keys device/attribute of
config/motor_limits.json: beamline optics, undulator, main and prep chambers) this reads:

  * the attribute configuration of its position: min_value / max_value (and the alarm / warning range), unit;
  * the position now (read attribute) and the state;
  * every attribute whose name holds "limit" or "soft" (PowerPMAC min/maxPositionSoftwareLimit, the limit switches,
    Galil soft limits ...) and every device property that holds "limit", "init" or "range";
then proposes the limits per axis (Tango attribute min / max first, else the controller's software limits when they
are not 0 / 0) as JSON lines to copy into config/motor_limits.json.

Nothing is written to any device; no command is sent.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))                  # tools/archive -> the repository
ACQUISITION = os.path.join(ROOT, "programs", "python_control", "config", "acquisition.json")
DEFAULTS = os.path.join(ROOT, "programs", "python_control", "config", "motor_limits.json")
NOT_SET = ("not specified", "", "nan", "none")


def number(text):
    if text is None or str(text).strip().lower() in NOT_SET:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def main():
    try:
        import tango
    except ImportError as exc:
        print("PyTango not available: %s" % exc)
        return 2
    print("TANGO_HOST=%s" % os.environ.get("TANGO_HOST", "?"))
    with open(ACQUISITION, "r", encoding="utf-8") as fh:
        reads = {(s["device"] + "/" + s.get("attribute", "position")).lower(): s.get("read_attribute")
                 for s in json.load(fh)["motors"]["axes"].values()}
    with open(DEFAULTS, "r", encoding="utf-8") as fh:
        defaults = json.load(fh)["limits"]               # every value typed in the panels, by device/attribute
    proposed = {}
    for axis, default in defaults.items():
        device, _, attribute = axis.rpartition("/")
        spec = {"read_attribute": reads.get(axis)}
        print("\n=== %s (%s): %s/%s" % (default.get("label", ""), default.get("panel", ""), device, attribute))
        print("default now: min %s, max %s (%s)" % (default.get("min"), default.get("max"), default.get("source", "")))
        try:
            proxy = tango.DeviceProxy(device)
            proxy.set_timeout_millis(3000)
            print("class: %s   state: %s" % (proxy.info().dev_class, proxy.state()))
        except Exception as exc:                         # noqa: BLE001
            print("NOT REACHED: %s" % exc)
            continue
        low = high = None
        try:
            conf = proxy.get_attribute_config(attribute)
            print("attribute config: min_value=%s max_value=%s unit=%r min_alarm=%s max_alarm=%s min_warning=%s "
                  "max_warning=%s" % (conf.min_value, conf.max_value, conf.unit, conf.alarms.min_alarm,
                                      conf.alarms.max_alarm, conf.alarms.min_warning, conf.alarms.max_warning))
            low, high = number(conf.min_value), number(conf.max_value)
        except Exception as exc:                         # noqa: BLE001
            print("attribute config: NOT READ: %s" % exc)
        for name in (spec.get("read_attribute"), attribute):
            if not name:
                continue
            try:
                print("%s now: %s" % (name, proxy.read_attribute(name).value))
                break
            except Exception as exc:                     # noqa: BLE001
                print("%s now: NOT READ: %s" % (name, exc))
        soft = {}
        try:
            names = [a for a in proxy.get_attribute_list() if "limit" in a.lower() or "soft" in a.lower()]
        except Exception as exc:                         # noqa: BLE001
            names = []
            print("attribute list: NOT READ: %s" % exc)
        for name in names:
            try:
                value = proxy.read_attribute(name).value
            except Exception as exc:                     # noqa: BLE001
                value = "NOT READ: %s" % exc
            print("  %s = %s" % (name, value))
            soft[name.lower()] = value
        found_props = {}
        try:
            props = [p for p in proxy.get_property_list("*") if any(k in p.lower() for k in ("limit", "init", "range",
                                                                                              "min", "max"))]
            for name, value in proxy.get_property(props).items():
                found_props[name] = list(value)
                print("  property %s = %s" % (name, list(value)))
        except Exception as exc:                         # noqa: BLE001
            print("properties: NOT READ: %s" % exc)
        s_low = number(soft.get("minpositionsoftwarelimit"))
        s_high = number(soft.get("maxpositionsoftwarelimit"))
        source = "Tango attribute min/max"
        if low is None and high is None and s_low is not None and s_high is not None and (s_low, s_high) != (0.0, 0.0):
            low, high, source = s_low, s_high, "controller software limits"
        props = {k.lower(): v for k, v in found_props.items()}
        if low is None and high is None and props.get("axisbackwardlimit") and props.get("axisforwardlimit"):
            low, high = number(props["axisbackwardlimit"][0]), number(props["axisforwardlimit"][0])
            source = "properties AxisBackwardLimit / AxisForwardLimit"
        if low is not None or high is not None:
            proposed[axis] = {"min": low, "max": high, "source": "%s (%s, %s)" % (source, device,
                                                                                  time.strftime("%Y-%m-%d"))}
            print("PROPOSED: min %s, max %s (%s)" % (low, high, source))
        else:
            print("PROPOSED: nothing (no limit in Tango)")
    print("\n=== Proposed limits (copy into config/motor_limits.json where they are right)")
    for axis, entry in proposed.items():
        print('    "%s": %s,' % (axis, json.dumps(entry)))
    missing = [a for a in defaults if a not in proposed]
    print("no limit in Tango: %s" % (", ".join(missing) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
