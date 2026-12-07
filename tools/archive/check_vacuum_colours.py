"""Server test (2026-11-30): how COOX decides the colour of a vacuum reading (green = normal, orange = abnormal).

Run by tools/archive/test_vacuum_colours.sh, in programs/python_control with site/ on the path. READ ONLY: readings, attribute
configurations and database properties; nothing is written.

COOX's pressure fields had no limits of their own (alarmEnabled = true): their colour is the Tango quality of the
attribute (VALID: green; ALARM / WARNING: orange). This test finds, for every gauge and ion pump of the Vacuum panel,
WHO sets that quality:
    a) the attribute configuration of the Tango database (alarms: min_alarm / max_alarm / min_warning / max_warning),
    b) the device server itself (attributes such as alarmPressure / prealarmPressure, its State / Status),
    c) device properties of the database (names with alarm / warn / threshold / limit / pressure).
For each device it prints the reading, its quality, a), b), c), which of them explains the quality now, and the colour
Python Control gives today (config/vacuum.json) for comparison. The table at the end sums it up.

ANTARES_TEST_SIMULATE=1: the simulation backend (tests of this repository): no configuration or properties there.
"""
import os
import re
import sys
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
PRESSURE_TYPES = ("Ion pump", "BA gauge", "Penning gauge", "Pirani gauge")
PROPERTY_WORDS = re.compile(r"alarm|warn|threshold|limit|pressure|seuil|setpoint", re.I)
EXTRA_ATTRIBUTES = ("alarmPressure", "prealarmPressure", "warningPressure", "thresholdPressure", "statusBits",
                    "gaugeStatus", "pumpStates", "isInterlocked", "warningCounter")


def number(text):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def main():
    from config import settings as settings_module
    from config import vacuum as vacuum_config
    from tango_access.gateway import make_gateway
    from ui.app import _load_data
    from ui.vacuum import main_device, vacuum_equipment

    settings = settings_module.load(["--simulate" if SIMULATE else "--tango", "--read-only"])
    data = _load_data()
    gateway = make_gateway(settings, data)
    backend = gateway.backend
    print("backend %s, host %s, READ ONLY: %s" % (backend.name, getattr(backend, "host", "?"), gateway.read_only))
    if not gateway.read_only:
        print("NOT READ ONLY: stopped")
        return 1
    database = None
    if not SIMULATE:
        try:
            import tango
            database = tango.Database()
        except Exception as exc:                                # noqa: BLE001
            print("Tango database not reached: %s" % exc)

    devices = [e for e in vacuum_equipment(data) if e["type"] in PRESSURE_TYPES]
    print("%d gauges and ion pumps on the Vacuum panel" % len(devices))
    table = []
    for e in sorted(devices, key=lambda e: (e["section"], e["device"])):
        main = main_device(e)
        numbers = [a for a in main["attrs"] if a["kind"] == "number"]
        attribute = next((a["name"] for a in numbers if a["name"].lower() == "pressure"),
                         numbers[0]["name"] if numbers else "pressure")
        device = e["device"]
        print("\n=== %s  (%s, %s)  attribute %s" % (device, e["type"], e["section"], attribute))
        row = {"device": device, "type": e["type"], "value": None, "quality": "?", "cause": "?"}
        try:
            state = gateway.read_state(device)
            print("  State %s | Status %s" % (state[0] if isinstance(state, (tuple, list)) else state,
                                              " ".join(str(state[1] if isinstance(state, (tuple, list)) else "").split())[:200]))
        except Exception as exc:                                # noqa: BLE001
            print("  State: ERROR %s" % str(exc).splitlines()[0][:200])
        try:
            reading = gateway.read_attribute(device, attribute)
            row.update(value=reading["value"], quality=reading["quality"])
            print("  %s = %s %s   quality %s" % (attribute, reading["value"], reading.get("unit", ""), reading["quality"]))
        except Exception as exc:                                # noqa: BLE001
            print("  %s: ERROR %s" % (attribute, str(exc).splitlines()[0][:200]))
        # a) the attribute configuration (alarm limits)
        alarms = {}
        if not SIMULATE:
            try:
                cfg = backend._proxy(device).get_attribute_config(attribute)
                a = cfg.alarms
                alarms = {k: getattr(a, k, "") for k in ("min_alarm", "max_alarm", "min_warning", "max_warning",
                                                         "delta_t", "delta_val")}
                print("  a) attribute config alarms: %s" % ", ".join("%s=%s" % (k, v) for k, v in alarms.items()))
                print("     min_value=%s max_value=%s unit=%s format=%s" % (cfg.min_value, cfg.max_value, cfg.unit,
                                                                           cfg.format))
            except Exception as exc:                            # noqa: BLE001
                print("  a) attribute config: ERROR %s" % str(exc).splitlines()[0][:200])
        # b) what the device server offers about its own alarm
        own = {}
        try:
            names = [n for n in gateway.list_attributes(device)]
        except Exception:                                       # noqa: BLE001
            names = []
        wanted = [n for n in names if n in EXTRA_ATTRIBUTES or PROPERTY_WORDS.search(n)] if names else list(EXTRA_ATTRIBUTES)
        for name in wanted:
            if name.lower() == attribute.lower():
                continue
            try:
                own[name] = gateway.read_attribute(device, name)["value"]
            except Exception:                                   # noqa: BLE001
                continue
        print("  b) device attributes: %s" % (", ".join("%s=%s" % kv for kv in own.items()) or "none of these"))
        # c) device properties of the database
        props = {}
        if database is not None:
            try:
                for name in database.get_device_property_list(device, "*"):
                    if PROPERTY_WORDS.search(name):
                        props[name] = list(database.get_device_property(device, name)[name])
            except Exception as exc:                            # noqa: BLE001
                print("  c) properties: ERROR %s" % str(exc).splitlines()[0][:200])
        print("  c) device properties: %s" % (", ".join("%s=%s" % kv for kv in props.items()) or "none"))
        # which one explains the quality now
        value = row["value"] if isinstance(row["value"], (int, float)) else None
        causes = []
        if value is not None:
            for key, test in (("max_alarm", lambda v, lim: v > lim), ("min_alarm", lambda v, lim: v < lim),
                              ("max_warning", lambda v, lim: v > lim), ("min_warning", lambda v, lim: v < lim)):
                lim = number(alarms.get(key))
                if lim is not None:
                    causes.append("%s %s %g: %s" % (key, ">" if "max" in key else "<", lim,
                                                    "PASSED" if test(value, lim) else "not passed"))
            for name, lim in list(own.items()) + [(k, v[0] if v else None) for k, v in props.items()]:
                lim = number(lim)
                if lim is not None and "pressure" in name.lower():
                    causes.append("%s %g: value %s" % (name, lim, "ABOVE" if value > lim else "below"))
        expected = "orange" if row["quality"] in ("ALARM", "WARNING") else ("green" if row["quality"] == "VALID" else
                                                                         "grey/unknown")
        if any("PASSED" in c for c in causes):
            row["cause"] = "attribute config (a)"
        elif row["quality"] in ("ALARM", "WARNING") and any("ABOVE" in c for c in causes):
            row["cause"] = "device threshold (b/c)"
        elif row["quality"] in ("ALARM", "WARNING"):
            row["cause"] = "set by the device (no limit found)"
        elif row["quality"] == "VALID":
            row["cause"] = "no limit passed"
        print("  -> COOX colour now: %s (quality %s); limits checked: %s" % (expected, row["quality"],
                                                                         "; ".join(causes) or "no numeric limit"))
        level = vacuum_config.level(value, device, e["type"], row["quality"])
        print("  -> Python Control today (config/vacuum.json): %s  [%s]" % (level, vacuum_config.describe(device, e["type"])))
        row.update(coox=expected, ours=level, max_alarm=alarms.get("max_alarm", ""),
                   max_warning=alarms.get("max_warning", ""),
                   own=", ".join("%s=%s" % kv for kv in own.items() if "pressure" in kv[0].lower()))
        table.append(row)

    print("\n=== Summary: COOX colour = Tango quality (green VALID, orange ALARM / WARNING)")
    print("%-26s %-13s %-11s %-8s %-7s %-12s %-12s %-30s %s" % ("device", "type", "value", "quality", "COOX",
                                                                  "max_alarm", "max_warning", "device threshold", "cause"))
    for r in table:
        print("%-26s %-13s %-11s %-8s %-7s %-12s %-12s %-30s %s" % (
            r["device"], r["type"][:13], ("%.2e" % r["value"]) if isinstance(r["value"], (int, float)) else r["value"],
            r["quality"], r.get("coox", "?"), str(r.get("max_alarm", ""))[:12], str(r.get("max_warning", ""))[:12],
            r.get("own", "")[:30], r["cause"]))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
