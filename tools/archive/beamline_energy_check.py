"""Server test (2026-12-03): the beamline energy configuration (HU60 / HU256) - READ ONLY.

Run by tools/archive/test_beamline_energy.sh, in programs/python_control with site/ on the path. Selecting the undulator in
use in Python Control should switch i12-m-c00/ex/beamlineenergy to that configuration with its command
ChangeConfiguration, which takes a DevShort (the number of a configuration): which number is HU60 and which HU256 is
in config/layout.json (exclusive / undulator / change_arguments: HU256 1, HU60 2, from srv12 2026-12-04). This test reads, without
sending anything:

- the device: state, status, currentConfiguration, currentCoupling, energy, every attribute;
- its commands with their argument types and Tango descriptions (ChangeConfiguration, ChangePolarization ...);
- its device properties (the list of configurations is often there) and its class properties;
- the two undulators (HU60, HU256: state, status), the undulator in use selected in Python Control (config/state.json)
  and the arguments configured (change_arguments);
- what Python Control would do now if the other undulator were selected (the plan, nothing sent).

The numbers found are summed up at the end (CANDIDATES). ANTARES_TEST_SIMULATE=1: the simulation backend.
"""
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
DEVICE = "i12-m-c00/ex/beamlineenergy"


def short(value, n=400):
    text = " ".join(str(value).split())
    return text if len(text) <= n else text[:n] + " ..."


def main():
    from config import layout as layout_config
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    settings.update(read_only=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(True)                                      # this test never writes
    group = layout_config.load_layout_file().get("exclusive", {}).get("undulator", {})
    device = (group.get("info") or {}).get("device", DEVICE)
    texts = []                                                  # every description read: searched for numbers

    print("=== Configuration in Python Control (config/layout.json, exclusive / undulator)")
    print("info: %s" % json.dumps(group.get("info")))
    print("change_command: %s" % group.get("change_command"))
    print("change_arguments: %s" % json.dumps(group.get("change_arguments")))
    for option, spec in (group.get("options") or {}).items():
        print("option %s: devices %s" % (option, ", ".join(spec.get("devices", []))))
    try:
        selected = gw.interlock.selected("undulator") if gw.interlock else None
    except Exception as exc:                                    # noqa: BLE001
        selected = "NOT READ (%s)" % exc
    print("undulator in use selected in Python Control (config/state.json): %s" % selected)

    print("\n=== %s: state and attributes" % device)
    try:
        state, status = gw.read_state(device)
        print("state: %s" % state)
        print("status:\n    " + "\n    ".join(str(status).splitlines()))
    except Exception as exc:                                    # noqa: BLE001
        print("state NOT READ: %s" % short(exc))
    for name in ("currentConfiguration", "currentCoupling", "energy"):
        try:
            print("%s = %r" % (name, gw.read_attribute(device, name)["value"]))
        except Exception as exc:                                # noqa: BLE001
            print("%s NOT READ: %s" % (name, short(exc)))
    try:
        names = gw.list_attributes(device)
        print("all attributes: %s" % ", ".join(str(n) for n in names))
        for name in names:
            if str(name).lower() in ("currentconfiguration", "currentcoupling", "energy", "state", "status"):
                continue
            try:
                print("    %s = %s" % (name, short(gw.read_attribute(device, name)["value"], 200)))
            except Exception as exc:                            # noqa: BLE001
                print("    %s NOT READ: %s" % (name, short(exc, 120)))
    except Exception as exc:                                    # noqa: BLE001
        print("attribute list NOT READ: %s" % short(exc))

    print("\n=== %s: commands (argument type and Tango description)" % device)
    proxy = None
    if not SIMULATE:
        try:
            import tango
            proxy = tango.DeviceProxy(device)
            proxy.set_timeout_millis(int(settings.get("timeout_ms", 3000)))
        except Exception as exc:                                # noqa: BLE001
            print("DeviceProxy NOT made: %s" % short(exc))
    if proxy is not None:
        try:
            for info in proxy.command_list_query():
                line = "%s: in %s (%s) -> out %s (%s)" % (info.cmd_name, info.in_type, info.in_type_desc,
                                                          info.out_type, info.out_type_desc)
                print(line)
                texts.append(line)
        except Exception as exc:                                # noqa: BLE001
            print("command list NOT READ: %s" % short(exc))
        print("\n=== %s: device properties" % device)
        try:
            names = list(proxy.get_property_list("*"))
            props = proxy.get_property(names) if names else {}
            for name in names:
                values = list(props.get(name, []))
                print("%s:" % name)
                for value in values:
                    print("    %s" % value)
                texts.append("%s: %s" % (name, " | ".join(values)))
            if not names:
                print("(none)")
        except Exception as exc:                                # noqa: BLE001
            print("device properties NOT READ: %s" % short(exc))
        print("\n=== %s: class properties" % device)
        try:
            db = tango.Database()
            cls = proxy.info().dev_class
            print("class: %s" % cls)
            names = list(db.get_class_property_list(cls))
            props = db.get_class_property(cls, names) if names else {}
            for name in names:
                values = list(props.get(name, []))
                print("%s: %s" % (name, " | ".join(values)))
                texts.append("%s: %s" % (name, " | ".join(values)))
            if not names:
                print("(none)")
        except Exception as exc:                                # noqa: BLE001
            print("class properties NOT READ: %s" % short(exc))
    else:
        try:
            for key, info in gw.backend.command_infos(device).items():
                line = "%s: in %s (%s) -> out %s" % (info["name"], info["in_type"], info.get("in_desc", ""),
                                                     info["out_type"])
                print(line)
                texts.append(line)
        except Exception as exc:                                # noqa: BLE001
            print("command list NOT READ (simulation): %s" % short(exc))

    print("\n=== The undulators")
    for option, spec in (group.get("options") or {}).items():
        for pattern in spec.get("devices", []):
            for name in [d for d in data.get("devices", {}) if re.fullmatch(pattern.replace("*", ".*"), d)] or [pattern]:
                if "*" in name:
                    continue
                try:
                    state, status = gw.read_state(name)
                    print("%s %s: %s | %s" % (option, name, state, short(status, 200)))
                except Exception as exc:                        # noqa: BLE001
                    print("%s %s: NOT READ %s" % (option, name, short(exc, 120)))

    print("\n=== What Python Control would do (nothing sent)")
    now = None
    try:
        now = str(gw.read_attribute(device, "currentConfiguration")["value"])
    except Exception:                                           # noqa: BLE001
        pass
    arguments = {k: v for k, v in (group.get("change_arguments") or {}).items() if not k.startswith("_")}
    for option in group.get("options") or {}:
        if now is not None and option.lower() in now.lower():
            print("select %s: currentConfiguration is already '%s': nothing sent" % (option, now))
        elif arguments.get(option) is None:
            print("select %s: NOT changed: the argument of %s for %s is not known (change_arguments)"
                  % (option, group.get("change_command"), option))
        else:
            print("select %s: %s/%s(%s) would be sent, then currentConfiguration read back"
                  % (option, device, group.get("change_command"), arguments[option]))

    print("\n=== Front end (beam loss watch, config/acquisition.json beam_loss: down_states to confirm)")
    try:
        with open(os.path.join("config", "acquisition.json"), "r", encoding="utf-8") as fh:
            beam = json.load(fh).get("beam_loss") or {}
        fe = (beam.get("front_end") or {}).get("device", "tdl-i12-m/vi/tdl.1")
        print("beam_loss: %s" % json.dumps(beam))
        state, status = gw.read_state(fe)
        print("%s state: %s" % (fe, state))
        print("status:\n    " + "\n    ".join(str(status).splitlines()))
        for name in gw.list_attributes(fe):
            try:
                print("    %s = %s" % (name, short(gw.read_attribute(fe, name)["value"], 200)))
            except Exception as exc:                            # noqa: BLE001
                print("    %s NOT READ: %s" % (name, short(exc, 120)))
        print("(during a beam loss the state should be one of %s; if not, tell Claude what it was)"
              % (beam.get("front_end") or {}).get("down_states"))
    except Exception as exc:                                    # noqa: BLE001
        print("front end NOT READ: %s" % short(exc))

    print("\n=== CANDIDATES (lines of the descriptions and properties that name an undulator or a number)")
    found = False
    for text in texts:
        if re.search(r"hu\s*60|hu\s*256|config", text, re.I):
            print("    " + short(text, 600))
            found = True
    if not found:
        print("    none found: the numbers must be read in COOX (the HU60 / HU256 buttons of the energy bar) or "
              "asked to the control room")
    print("\nThe numbers in use: change_arguments above (1 = LOW ENERGY = HU256, 2 = HIGH ENERGY = HU60).")


if __name__ == "__main__":
    try:
        main()
    except Exception:                                           # noqa: BLE001 (the report says why)
        traceback.print_exc()
        sys.exit(1)
