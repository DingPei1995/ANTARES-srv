"""Server test (2026-12-02): the one-key lists of Python Control - READ ONLY.

Run by tools/archive/test_one_key.sh, in programs/python_control with site/ on the path. Nothing is written or commanded:
for the one-key positions (config/presets.json) and every one-key homing (config/homing.json "auto"), each axis:
its state, its position now, and whether the device has the commands the homing sends (InitializeReferencePosition,
Forward, Backward, DefinePosition, Init, On) and the attributes it reads (velocity of SN). The plans are printed as
the confirmation boxes show them. A step of a homing whose command the device does not have is listed as MISSING.

ANTARES_TEST_SIMULATE=1: the simulation backend (tests of this repository).
"""
import json
import os
import sys
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"


def main():
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    from acquisition.homing import HomingManager
    from acquisition.presets import PresetManager
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    settings.update(read_only=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(True)                                      # this test never writes
    problems = []

    def describe(name, device):
        try:
            state = gw.read_state(device)[0]
        except Exception as exc:                                # noqa: BLE001
            state = "NOT READ (%s)" % exc
            problems.append("%s %s: state not read" % (name, device))
        try:
            position = gw.read_attribute(device, "position")["value"]
        except Exception as exc:                                # noqa: BLE001
            position = "NOT READ (%s)" % str(exc)[:80]
        return state, position

    print("=== One-key positions (config/presets.json)")
    pm = PresetManager(gw)
    for group in pm.describe():
        print("-- %s (order %s)" % (group["title"], " > ".join(group["order"])))
        for axis, spec in group["axes"].items():
            state, position = describe(axis, spec["device"])
            print("   %-5s %-36s state %-10s position %s" % (axis, spec["device"], state, position))
        for preset in group["presets"]:
            if preset["can_go"]:
                plan = pm.plan(group["id"], preset["id"])
                print("   %s: %s" % (preset["label"], ", ".join("%s %s -> %g" % (s["axis"], s["current"], s["target"])
                                                            for s in plan["steps"])))

    print("\n=== One-key homing (config/homing.json)")
    hm = HomingManager(gw)
    needed = {"reference": "InitializeReferencePosition", "forward": "Forward", "backward": "Backward",
              "define": "DefinePosition"}
    for pid, procedure in hm.procedures().items():
        if not procedure.get("auto"):
            print("-- %s: no one-key homing (no written procedure)" % procedure["title"])
            continue
        auto = procedure["auto"]
        print("-- %s" % procedure["title"])
        commands = {}
        for axis, spec in auto["axes"].items():
            state, position = describe(axis, spec["device"])
            try:
                commands[axis] = {c[0] if isinstance(c, (tuple, list)) else c for c in gw.list_commands(spec["device"])}
            except Exception as exc:                            # noqa: BLE001
                commands[axis] = None
                problems.append("%s %s: commands not listed (%s)" % (pid, axis, str(exc)[:80]))
            print("   %-5s %-36s state %-10s position %s" % (axis, spec["device"], state, position))
        for variant in auto["variants"]:
            print("   * %s" % variant["label"])
            for step in hm.plan(pid, variant["id"])["steps"]:
                note = ""
                want = needed.get(step["do"])
                axis = step.get("axis")
                if want and axis and commands.get(axis) is not None and want not in commands[axis]:
                    note = "   MISSING COMMAND %s" % want
                    problems.append("%s/%s step %d: %s has no %s" % (pid, variant["id"], step["number"], axis, want))
                if step["do"] == "check":
                    try:
                        value = gw.read_attribute(step["device"], step.get("attribute", "velocity"))["value"]
                        note = "   read now: %s" % value
                    except Exception as exc:                    # noqa: BLE001
                        note = "   NOT READ: %s" % str(exc)[:80]
                        problems.append("%s: %s %s not readable" % (pid, axis, step.get("attribute")))
                print("      %2d. %s%s" % (step["number"], step["what"], note))

    print("\n=== Summary")
    print("\n".join(problems) if problems else "no problem found")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
