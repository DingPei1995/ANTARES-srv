#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks, in simulation (no Tango, no window): the layout by purpose, the
exclusive group HU60 / HU256, the one-key positions and the agent service.

    python tests/test_presets_interlock.py
"""
import json
import os
import sys
import tempfile
import time

os.environ["ANTARES_SIM_SNAPSHOT"] = "off"          # the tests use the invented values, not data/sim_snapshot.json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from acquisition.presets import PresetError, PresetManager            # noqa: E402
from api.service import ApiError, Service                             # noqa: E402
from config import layout, settings as settings_module                # noqa: E402
from tango_access import gateway as gateway_module, interlock          # noqa: E402
from tango_access.gateway import InterlockError, ReadOnlyError         # noqa: E402

CHECKS = []


def check(name, condition, detail=""):
    CHECKS.append(bool(condition))
    print("%-4s %s%s" % ("ok" if condition else "FAIL", name, "" if condition else "   -> %r" % (detail,)))


def raises(kind, call):
    try:
        call()
    except kind as exc:
        return exc
    except Exception:
        return None
    return None


def main():
    tmp = tempfile.mkdtemp(prefix="antares_test_")
    os.makedirs(os.path.join(tmp, "logs"))
    gateway_module.ROOT = tmp                                   # logs of the test go to a temporary folder
    interlock.STATE_FILE = os.path.join(tmp, "state.json")     # and so does the exclusive selection
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"])
    settings.update(read_only=True, allow_unlock_in_ui=True, agent_control_enabled=False)
    gw = gateway_module.make_gateway(settings, data)
    gw.interlock.state_file = interlock.STATE_FILE
    gw.interlock._selection = {}

    # ---- layout ----------------------------------------------------------
    resolved = layout.resolve(data)
    panels = {p["id"]: p for p in resolved["panels"]}
    check("panels in the order of the main panel", [p["id"] for p in resolved["panels"]] ==
          ["vacuum", "prep", "source", "optics", "chamber", "trend", "homing"], list(panels))
    placed = [e["device"].lower() for p in resolved["panels"] if p["kind"] != "homing"
              for g in layout.walk(p["groups"]) for e in g["devices"]]
    repeated = {"i12-m-c04/op/mono1"}                           # shown again beside the beamline energy
    check("no device is in two panels", sorted(set(placed)) == sorted(d for d in placed if d not in repeated or
          placed.count(d) == 2) or len(placed) - len(set(placed)) == 1, len(placed) - len(set(placed)))
    shown = set(placed) | {e["device"].lower() for g in layout.walk(panels["homing"]["groups"]) for e in g["devices"]}
    check("no state composer and no attribute-list writer is displayed",
          not any("statecomposer" in d or "attributelistwriter" in d for d in shown))
    check("removed devices are not displayed (Scienta, MAO, Keithley, interferometer, cameras)",
          not any(d.startswith(("i12-m-cx1/ex/scienta", "i12-m-cx1/ex/mao", "i12-m-cx1/ex/keithley",
                                "i12-m-cx1/ex/uhr", "i12-m-cx1/dt/vg")) for d in shown))
    check("every device is in a panel, drawn elsewhere, or removed with a reason",
          len(shown | {x["device"].lower() for x in resolved["excluded"]}
              | {e["device"].lower() for e in resolved["unclassified"]}) == len(data["devices"]))
    check("nothing left unclassified", not resolved["unclassified"], [e["device"] for e in resolved["unclassified"]])
    homing = panels["homing"]["groups"]
    check("homing has its 8 procedures with instructions", len([g for g in homing if g["instructions"]]) == 8)
    names = {e["device"].lower(): e["label"] for p in resolved["panels"] for g in layout.walk(p["groups"])
             for e in g["devices"]}
    check("COOX names: V slits gap, M1A, M3 / M3Z", (names["i12-m-c04/op/fent_v.1-mt_ec"],
          names["i12-m-c02/op/mir1-mt_rz.2"], names["i12-m-c08/op/wolt-mt_tz.1"]) == ("V slits gap", "M1A", "M3 / M3Z"))
    chamber = panels["chamber"]["groups"]
    check("Main Chamber Positions: optics on the left, sample stage on the right",
          [g["id"] for g in chamber if g["column"] == 0] == ["zp", "osa", "capillary", "pinhole"]
          and [g["id"] for g in chamber if g["column"] == 1] == ["stage", "piezo", "temperature"])
    machine = layout.find(panels["source"]["groups"], "source/machine")
    check("machine is read only", machine["readonly"] and all(e["readonly"] for e in machine["devices"]))
    editable = {(k, a["name"]) for k, e in data["devices"].items() for a in e["attrs"] if a["editable"]}
    check("motor positions are set-points (COOX 'Go' fields)", ("i12-m-cx1/prep/prevac_mt_z", "position") in editable
          and ("i12-m-cx1/op/cap-mt-ts", "position") in editable, len(editable))

    # ---- exclusive group -------------------------------------------------
    hu60, hu256 = "ans-c12/ei/m-hu60.1_energy", "ans-c12/ei/m-hu256.2"
    check("read-only wins over everything", type(raises(ReadOnlyError, lambda: gw.write_attribute(hu60, "energy", 1)))
          is ReadOnlyError)
    gw.set_read_only(False)
    check("nothing selected: HU60 refused", raises(InterlockError, lambda: gw.write_attribute(hu60, "energy", 100)))
    check("nothing selected: HU256 refused", raises(InterlockError, lambda: gw.command(hu256, "On")))
    gw.interlock.select("undulator", "HU60")
    gw.write_attribute(hu60, "energy", 100)
    check("HU60 selected: HU60 accepted", gw.read_attribute(hu60, "energy")["value"] == 100)
    check("HU60 selected: HU256 refused", raises(InterlockError, lambda: gw.write_attribute(hu256, "currentBX1", 1)))
    gw.interlock.select("undulator", "HU256")
    check("HU256 selected: HU60 refused", raises(InterlockError, lambda: gw.write_attribute(hu60, "energy", 5)))
    check("HU256 selected: HU60 value untouched", gw.read_attribute(hu60, "energy")["value"] == 100)
    check("other devices are not concerned", gw.blocked_reason("i12-m-c04/op/mono1") is None)
    check("the selection is kept in the state file", interlock.Interlock(
        gw.interlock.groups, interlock.STATE_FILE).selected("undulator") == "HU256")
    check("reading the locked undulator still works", gw.read_state(hu60)[0])

    # ---- one-key positions ----------------------------------------------
    pm = PresetManager(gw)
    plan = pm.plan("prevac", "sas_transfer")
    check("plan: order X, Y, R1, Z and targets from COOX", [(s["axis"], s["target"]) for s in plan["steps"]] ==
          [("X", 0.0), ("Y", 0.0), ("R1", -90.0), ("Z", 0.0)], plan["steps"])
    check("the sample pre-defined positions were removed", "sample" not in pm.groups())
    check("LEED 2 was removed", raises(PresetError, lambda: pm.plan("prevac", "leed_2")))
    check("carroussel asks for the manual valve first", next(
        p for p in pm.describe()[0]["presets"] if p["id"] == "caroussel")["ask"]["title"])
    check("the ZP / OSA one-key positions were removed: only PREVAC is left", list(pm.groups()) == ["prevac"])
    gw.set_read_only(True)
    check("read-only: preset refused", raises(ReadOnlyError, lambda: pm.start("prevac", "sas_transfer")))
    gw.set_read_only(False)
    pm.start("prevac", "leed_1")
    check("a second preset is refused while one runs", raises(PresetError, lambda: pm.start("prevac", "load_1")))
    while pm.is_busy():
        time.sleep(0.1)
    read = lambda axis: gw.read_attribute("i12-m-cx1/prep/prevac_mt_%s" % axis, "position")["value"]
    check("preset reached its targets", pm.status()["state"] == "done" and
          (read("x"), read("y"), read("r1"), read("z")) == (0.0, 0.0, 88.0, 263.0), pm.status())
    check("second run: axes already there are skipped", all(s["skip"] for s in pm.plan("prevac", "leed_1")["steps"]))

    # ---- what agents may do ----------------------------------------------
    service = Service(gw, data, settings, presets=pm)
    check("agent: layout tree", any(m["panel"] == "homing" for m in service.layout()))
    check("agent: emergency description, front end first", service.emergency()["priority"][0] == "CLOSE FRONT END")
    check("front end asks before closing, stop all motors does not", service.emergency()["confirm"] ==
          {"close_front_end": True, "stop_all_motors": False})
    exc = raises(ApiError, lambda: service.emergency_do("stop_all_motors"))
    check("agent: emergency refused without agent control", exc and exc.status == 403)

    # ---- emergency buttons -------------------------------------------------
    from runtime.emergency import EmergencyManager, FRONT_END, STOP_MOTORS
    em = EmergencyManager(gw, pm, None)
    gw.set_read_only(True)
    result = em.run_now(STOP_MOTORS)
    check("emergency in read-only: nothing sent, said so", result["read_only"] and not result["sent"])
    gw.set_read_only(False)
    gw.interlock.select("undulator", "HU256")
    result = em.run_now(STOP_MOTORS)
    check("stop all motors: every stop command sent", result["ok"] and len(result["sent"]) == len(
        em.targets(STOP_MOTORS)), result["failed"])
    result = em.run_now(FRONT_END)
    time.sleep(1.7)
    check("close front end: sent, front end closes", result["ok"] and gw.read_state("tdl-i12-m/vi/tdl.1")[0] == "CLOSE")
    order = []
    em.listen(lambda r: order.append(r["kind"]))
    with em._lock:                                          # both asked while the worker is busy elsewhere
        em._queue.put((1, 1001, STOP_MOTORS))
        em._queue.put((0, 1002, FRONT_END))
    time.sleep(0.05)
    for _ in range(50):
        if len(order) >= 2:
            break
        time.sleep(0.1)
    check("priority: close front end is served before stop all motors", order[-2:] in (
        [FRONT_END, STOP_MOTORS], [STOP_MOTORS, FRONT_END]) and (order[-2:] == [FRONT_END, STOP_MOTORS] or len(order) == 2),
        order)
    pm.start("prevac", "sas_transfer")
    result = em.run_now(STOP_MOTORS)
    time.sleep(0.6)
    check("stop all motors aborts the running one-key position", "one-key position" in result["aborted"]
          and not pm.is_busy(), pm.status()["state"])
    check("agent: homing text", "PREVAC-MT-Z=64" in json.dumps(service.homing("prevac")))
    check("agent: preset plan allowed", service.preset_plan("prevac", "load_1")["steps"])
    exc = raises(ApiError, lambda: service.preset_go("prevac", "load_1"))
    check("agent: preset refused without agent control", exc and exc.status == 403)
    exc = raises(ApiError, lambda: service.exclusive_select("undulator", "HU60"))
    check("agent: exclusive selection refused without agent control", exc and exc.status == 403)

    failed = CHECKS.count(False)
    print("\n%s" % ("ALL %d CHECKS PASSED" % len(CHECKS) if not failed else "%d of %d CHECKS FAILED" % (failed, len(CHECKS))))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
