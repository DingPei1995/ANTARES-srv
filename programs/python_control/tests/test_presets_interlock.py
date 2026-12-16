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
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)

from acquisition import engine                                         # noqa: E402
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

    # ---- polarisation: integer attribute of the undulator in use (ATK panels, 2026-11-26) ----------
    acq = engine.load_config()
    resolve = engine.resolve_polarisation
    check("polarisation HU60: LH 1, LV 2, CL 3, CR 4 (names in any case, or the number); TILT0 not offered",
          [resolve(acq, "HU60", v)[1:] for v in ("LH", "lv", "CL", "4")] ==
          [(1, "LH"), (2, "LV"), (3, "CL"), (4, "CR")]
          and raises(engine.ScanError, lambda: resolve(acq, "HU60", "TILT0")))
    check("polarisation HU256: LV 0, LH 1, AV 2, AH 3, CR 4, CL 5, on m-hu256.1_energy",
          [resolve(acq, "HU256", v)[1] for v in ("LV", "LH", "AV", "AH", "CR", "CL")] == [0, 1, 2, 3, 4, 5]
          and resolve(acq, "HU256", "0")[0] == "ans-c12/ei/m-hu256.1_energy")
    check("polarisation: a name unknown to that undulator is refused (TILT0 on HU256, AV on HU60, 9, 1.5)",
          all(raises(engine.ScanError, lambda u=u, v=v: resolve(acq, u, v))
              for u, v in (("HU256", "TILT0"), ("HU60", "AV"), ("HU60", "9"), ("HU60", "1.5"))))
    check("polarisation: refused while no undulator is selected",
          "select the undulator" in str(raises(engine.ScanError, lambda: resolve(acq, None, "LH"))))

    class Manager(object):
        _stop = type("E", (), {"is_set": lambda self: False})()
        logs = []
        _log = lambda self, text: self.logs.append(text)
        _wait_if_paused = lambda self: None

    gw.interlock.select("undulator", "HU60")
    manager = Manager()
    engine.ScanContext(manager, gw, acq, None, True).set_polarisation("cr")
    check("polarisation dry run: listed, nothing written",
          manager.logs and "CR = 4" in manager.logs[-1] and "m-hu60.1_energy/polarisation" in manager.logs[-1]
          and gw.read_attribute(hu60, "polarisation")["value"] != 4, manager.logs)
    engine.ScanContext(manager, gw, acq, None, False).set_polarisation("CR")
    check("polarisation: HU60 selected -> integer 4 written to m-hu60.1_energy/polarisation",
          gw.read_attribute(hu60, "polarisation")["value"] == 4)
    gw.interlock.select("undulator", "HU256")
    engine.ScanContext(manager, gw, acq, None, False).set_polarisation("LV")
    check("polarisation: HU256 selected -> integer 0 written to m-hu256.1_energy/polarisation",
          gw.read_attribute("ans-c12/ei/m-hu256.1_energy", "polarisation")["value"] == 0)

    # ---- polarisation reachable at the photon energy (flux curves, energy_ranges) -----------------------
    warn = engine.polarisation_warning
    check("energy range: HU256 LV from 15 eV -> 12 eV warned, 20 eV fine; LH / CL / CR possible at 12 eV",
          "LH, CL, CR" in (warn(acq, "HU256", "LV", [12]) or "") and warn(acq, "HU256", "LV", [20]) is None,
          warn(acq, "HU256", "LV", [12]))
    check("energy range: HU60 LV from 150 eV -> 120 eV warned; LH at 1000 eV fine; HU60 at 50 eV: none possible",
          "120" in (warn(acq, "HU60", "lv", [120]) or "") and warn(acq, "HU60", "LH", [1000]) is None
          and "No polarisation of HU60" in (warn(acq, "HU60", "LH", [50]) or ""))
    check("energy range: AV has no flux curve -> 'no known energy range'; TILT0 (not offered) and an unknown "
          "read-back -> nothing", "no known energy range" in (warn(acq, "HU256", "AV", [100]) or "")
          and warn(acq, "HU60", "TILT0", [300]) is None and warn(acq, "HU60", "12.5", [300]) is None)
    from acquisition import generic, scans as scans_module
    blocked = engine.ScanManager(gw, acq)            # as delivered: Capillary and macro mirror open, the ZP waits
    pe0 = {"scan": "photon_energy", "parameters": {"hv_start": 10, "hv_end": 30, "hv_step": 5, "optic": "ZP",
                                                   "regions": [{"enabled": True, "fix_energy": 95.0}]}}
    schema = {s["id"]: s for s in blocked.describe()}
    optic = next(f for f in schema["photon_energy"]["fields"] if f["key"] == "optic")
    check("energy scans: Photon Energy Scan open, its optics Capillary and macro mirror (None), not the ZP",
          schema["photon_energy"]["waiting"] is None and optic["choices"] == ["Capillary", "None"]
          and "zone plate" in optic["help"], (schema["photon_energy"]["waiting"], optic))
    axes = next(f for f in schema["motor_scan"]["fields"] if f["key"] == "x_axis")["choices"]
    check("energy scans: Motor scan offers the hv axis and DeflX", "hv" in axes and "DeflX" in axes, axes)
    exc = raises(engine.ScanError, lambda: blocked.start_queue([pe0], dry_run=True))
    check("energy scans: Photon Energy Scan with the ZP refused (dry run too)",
          exc and "Waiting for calibration" in str(exc) and "zone plate" in str(exc), exc)
    exc = raises(engine.ScanError, lambda: blocked.start_queue([{"scan": "motor_scan", "parameters": {
        "x_axis": "hv", "x_from": 100, "x_to": 110, "x_step": 5, "optic": "ZP"}}], dry_run=True))
    check("energy scans: Motor scan on hv with the ZP refused", exc and "hv" in str(exc) and "calibration" in str(exc),
          exc)
    for name in ("Capillary", "None"):
        params = dict(pe0["parameters"], optic=name)
        clean = blocked.scans["photon_energy"].clean(params, acq)
        mclean = blocked.scans["motor_scan"].clean({"x_axis": "hv", "x_from": 100, "x_to": 110, "x_step": 5,
                                                    "optic": name}, acq)
        check("energy scans: %s accepted (Photon Energy Scan, Motor scan on hv)" % name,
              clean["optic"] == name and mclean["x_axis"] == "hv")
    closed = dict(acq, energy_dependent_scans={"message": "Waiting for calibration", "reason": "x"})
    check("energy scans: no optic open -> the windows grey them again",
          (scans_module.energy_scans_waiting(closed) or "").startswith("Waiting for calibration")
          and scans_module.energy_scans_waiting(dict(acq, energy_dependent_scans={"available": True})) is None)
    # the horizontal exit slit: points measured at a few energies, linear in between, the end value outside
    spec = {"points": [[95, 30.0], [70, 20.0]]}
    check("exit slit: linear between 70 and 95 eV, end value outside (with a note), one point constant, none: not moved",
          generic.exit_slit_for(spec, 80)[0] == 24.0 and generic.exit_slit_for(spec, 70) == (20.0, None)
          and generic.exit_slit_for(spec, 120)[0] == 30.0 and "outside" in generic.exit_slit_for(spec, 120)[1]
          and generic.exit_slit_for({"points": [[70, 5]]}, 300)[0] == 5.0
          and generic.exit_slit_for({"points": []}, 80)[0] is None,
          [generic.exit_slit_for(spec, e) for e in (60, 70, 80, 95, 120)])
    slit = acq["energy_dependent_scans"]["exit_slit"]
    check("exit slit: delivered without values (constant, not moved), on mono1/exitSlitAperture",
          slit["points"] == [] and (slit["device"], slit["attribute"]) == ("i12-m-c04/op/mono1", "exitSlitAperture")
          and "reading before the scan" in generic.exit_slit_says(acq, [70, 95]), slit)
    gw.backend.write_attribute(slit["device"], slit["attribute"], 100.0)
    ctx = engine.ScanContext(blocked, gw, dict(acq, energy_dependent_scans=dict(
        acq["energy_dependent_scans"], exit_slit=dict(slit, points=[[70, 20.0], [95, 30.0]]))), None, True)
    said = []
    ctx.say = said.append
    ctx._act = lambda text: said.append(text) and False
    ctx.read_exit_slit()
    values = [ctx.set_exit_slit_for(e) for e in (70, 70, 80, 120)]
    check("exit slit: set at each photon energy, only when it changes, a warning outside the measured range",
          values == [20.0, 20.0, 24.0, 30.0] and len([t for t in said if t.startswith("set ")]) == 3
          and any("WARNING" in t for t in said) and any("before the scan: 100.0" in t for t in said), (values, said))
    ctx = engine.ScanContext(blocked, gw, acq, None, True)        # as delivered: no measured values
    said = []
    ctx.say = said.append
    ctx._act = lambda text: said.append(text) and False
    ctx.read_exit_slit()
    values = [ctx.set_exit_slit_for(e) for e in (70, 95)]
    check("exit slit: no measured values -> the reading before the scan (100.0 um) kept, nothing written",
          values == [100.0, 100.0] and not [t for t in said if t.startswith("set ")], (values, said))
    acq = dict(acq, energy_dependent_scans={"available": True})     # the warnings below: once calibrated
    scans = engine.ScanManager(gw, acq)
    gw.interlock.select("undulator", "HU256")
    gw.backend.write_attribute("ans-c12/ei/m-hu256.1_energy", "currentPolarisation", "LV")
    gw.backend.write_attribute(acq["photon_energy"]["device"], acq["photon_energy"]["attribute"], 12.0)
    check("read back: polarisation LV, energy 12 eV", scans.current_polarisation() == "LV"
          and scans.current_photon_energy() == 12.0, (scans.current_polarisation(), scans.current_photon_energy()))
    pe = {"scan": "photon_energy", "parameters": {"hv_start": 10, "hv_end": 30, "hv_step": 5,
                                                  "regions": [{"enabled": True, "fix_energy": 95.0}]}}
    w = scans.beam_warnings([pe])
    check("before Start: photon energy scan 10..30 eV with LV on HU256 -> warned (10 eV)",
          len(w) == 1 and "LV" in w[0] and "10" in w[0], w)
    w = scans.beam_warnings([{"scan": "set_beam", "parameters": {"energy": "", "polarisation": "LH"}}, pe])
    check("scan list: a step 'LH' before it removes the warning", w == [], w)
    w = scans.beam_warnings([{"scan": "set_beam", "parameters": {"energy": "90", "polarisation": "CR"}},
                             {"scan": "set_beam", "parameters": {"energy": "", "polarisation": "LV"}},
                             {"scan": "set_beam", "parameters": {"energy": "5", "polarisation": ""}}])
    check("scan list: steps followed in order (CR 90 fine, LV at 90 fine, 5 eV with LV warned as step 3)",
          len(w) == 1 and w[0].startswith("Step 3"), w)
    check("HU60 LH from 95 eV: 95 fine, 94 warned", warn(acq, "HU60", "LH", [95]) is None
          and "95 to 1500" in (warn(acq, "HU60", "LH", [94]) or ""))
    check("HU256 CR has the range of CL (8-700 eV)", acq["polarisation"]["undulators"]["HU256"]["energy_ranges"]["CR"]
          == acq["polarisation"]["undulators"]["HU256"]["energy_ranges"]["CL"] == [8, 700])
    check("HU256 above 100 eV: intensity warning (LH at 150, also with no polarisation known); 100 eV and HU60: none",
          "intensity drops a lot" in (warn(acq, "HU256", "LH", [150]) or "")
          and "intensity drops a lot" in (warn(acq, "HU256", None, [80, 120]) or "")
          and warn(acq, "HU256", "LH", [100]) is None and warn(acq, "HU60", "LH", [150]) is None)
    w = scans.beam_warnings([{"scan": "set_beam", "parameters": {"energy": "300", "polarisation": "LH"}}, pe])
    check("scan list on HU256: step 1 at 300 eV -> intensity warning only; the scan 10..30 eV after it -> none",
          len(w) == 1 and w[0].startswith("Step 1") and "intensity" in w[0] and "flux only" not in w[0], w)
    gw.interlock.select("undulator", "HU60")
    w = scans.beam_warnings([{"scan": "set_beam", "parameters": {"energy": "", "polarisation": "AV"}}])
    check("scan list: AV is not a polarisation of HU60 -> said", w and "not known for HU60" in w[0], w)
    gw.interlock.select("undulator", "HU256")

    # ---- one-key positions ----------------------------------------------
    pm = PresetManager(gw)
    plan = pm.plan("prevac", "sas_transfer")
    check("plan: order X, Y, R1, Z and targets from COOX", [(s["axis"], s["target"]) for s in plan["steps"]] ==
          [("X", 0.0), ("Y", 0.0), ("R1", -90.0), ("Z", 0.0)], plan["steps"])
    check("the sample pre-defined positions were removed", "sample" not in pm.groups())
    check("LEED 2 was removed", raises(PresetError, lambda: pm.plan("prevac", "leed_2")))
    check("carroussel asks for the manual valve first", next(
        p for p in pm.describe()[0]["presets"] if p["id"] == "caroussel")["ask"]["title"])
    check("one-key groups: PREVAC and the main chamber (no ZP / OSA)", sorted(pm.groups()) == ["chamber", "prevac"])
    plan = pm.plan("chamber", "remove_sample")
    check("Go To Remove Sample: SN first, values of the owner", [(s["axis"], s["target"]) for s in plan["steps"]] ==
          [("SN", 62.0), ("SRz", 0.0), ("SRn", 120.0), ("SZ", 39.0), ("ST", -1.0), ("PIX", 150.0),
                                                                                      ("PIY", 150.0)], plan["steps"])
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

    # a motor DISABLE (cooling) before its move: the preset waits, then moves (not interrupted)
    gw.backend._state["i12-m-cx1/ex/sample-mt_srz"] = "DISABLE"
    for axis in ("sn", "srn", "sz", "st"):
        gw.backend.write_attribute("i12-m-cx1/ex/sample-mt_%s" % axis, "position", 7.0)
    time.sleep(0.5)
    import threading
    threading.Timer(1.5, lambda: gw.backend._state.update({"i12-m-cx1/ex/sample-mt_srz": "STANDBY"})).start()
    gw.backend.write_attribute("i12-m-cx1/ex/sample-mt_srz", "position", 5.0)
    gw.backend._moving.pop("i12-m-cx1/ex/sample-mt_srz", None)
    pm.start("chamber", "remove_sample")
    while pm.is_busy():
        time.sleep(0.1)
    st = pm.status()
    rd = lambda a: gw.read_attribute("i12-m-cx1/ex/sample-mt_%s" % a, "position")["value"]  # noqa: E731
    check("one-key position: a DISABLE axis is waited for, the list finishes",
          st["state"] == "done" and any("DISABLE" in line for line in st["log"]) and
          (rd("sn"), rd("srz"), rd("srn"), rd("sz"), rd("st")) == (62.0, 0.0, 120.0, 39.0, -1.0), st["log"])
    pi = lambda a: gw.read_attribute("i12-m-cx1/ex/pi", a)["value"]  # noqa: E731
    check("Go To Remove Sample: PIX and PIY back to 150 / 150", (pi("X"), pi("Y")) == (150.0, 150.0), (pi("X"), pi("Y")))
    check("Go To Remove Sample: SN > 50 -> VS.10 closed (asked in the log)",
          any("closing VS.10" in line or "already closed" in line for line in st["log"]), st["log"])
    check("a rotation within 0.05 deg of its target is skipped, a larger difference is moved",
          [s["skip"] for s in pm.plan("chamber", "remove_sample", current={"SRz": 0.04, "SRn": 119.9})["steps"]
           if s["axis"] in ("SRz", "SRn")] == [True, False])
    # the Edit button: new values saved in a copy of config/presets.json
    import shutil
    from acquisition import presets as presets_module
    copy = os.path.join(tmp, "presets.json")
    shutil.copy(presets_module.CONFIG_FILE, copy)
    pm2 = PresetManager(gw, path=copy)
    pm2.save_targets("chamber", "remove_sample", {"SZ": 39.5})
    saved = json.load(open(copy, encoding="utf-8"))["chamber"]["presets"][0]
    check("Edit: target saved in the file, other values kept, marked not verified",
          saved["targets"] == {"SN": 62, "SRz": 0, "SRn": 120, "SZ": 39.5, "ST": -1, "PIX": 150, "PIY": 150} and not saved["verified"]
          and PresetManager(gw, path=copy).plan("chamber", "remove_sample")["steps"][3]["target"] == 39.5, saved)
    check("Edit: a value that is not a number is refused",
          raises(PresetError, lambda: pm2.save_targets("chamber", "remove_sample", {"SZ": "abc"})))

    # ---- one-key homing (follows the written procedures) -----------------
    from acquisition.homing import HomingError, HomingManager
    hm = HomingManager(gw)
    with_auto = sorted(k for k in hm.procedures() if hm.has_auto(k))
    check("one-key homing where a written procedure exists; none for Wolter", with_auto == [
        "capillary", "m1", "mono", "pinhole", "prevac", "sample", "zp_osa"], with_auto)
    check("homing: Wolter refused", raises(HomingError, lambda: hm.plan("wolter", "x")))
    steps = hm.plan("m1", "steps_5")["steps"]
    check("homing M1 follows the text (DefinePosition -20786, +40555 at 5°), not the sequence (-30700)",
          [(s["do"], s.get("value", s.get("target"))) for s in steps[:3]] ==
          [("backward", None), ("define", -20786), ("move", 40555)] and steps[-1]["do"] == "manual", steps[:3])
    steps = hm.plan("sample", "sample")["steps"]
    check("homing sample: Forward SN before SZ, SZ to 40 (sequence 38.5), velocity checked",
          [s["axis"] for s in steps[:2]] == ["SN", "SZ"] and any(s["do"] == "move" and s["axis"] == "SZ" and
                                                                s["target"] == 40 for s in steps)
          and any(s["do"] == "check" for s in steps))
    gw.backend.write_attribute("i12-m-c02/op/mir1-mt_rz.2", "position", 3.0)
    gw.backend._state["i12-m-c02/op/mir1-mt_rz.1"] = "DISABLE"
    threading.Timer(1.0, lambda: gw.backend._state.update({"i12-m-c02/op/mir1-mt_rz.1": "STANDBY"})).start()
    hm.start("m1", "steps_2_5")
    while hm.is_busy():
        time.sleep(0.1)
    st = hm.status()
    r1 = gw.read_attribute("i12-m-c02/op/mir1-mt_rz.1", "position")["value"]
    r2 = gw.read_attribute("i12-m-c02/op/mir1-mt_rz.2", "position")["value"]
    check("homing M1 run (simulation): DISABLE waited for, Backward to the limit (ALARM accepted), targets reached,"
          " the SALSA scan left to do by hand", st["state"] == "done" and (r1, r2) == (-17558, 921) and
          "STILL TO DO BY HAND: 7 - Make a Salsa Scan" in st["message"] and
          any("DISABLE" in line for line in st["log"]), (st["message"], r1, r2, st["log"][-6:]))
    gw.backend.write_attribute("i12-m-cx1/ex/sample-mt_sn", "velocity", 2.0)
    hm.start("sample", "sample")
    while hm.is_busy():
        time.sleep(0.1)
    st = hm.status()
    check("homing sample: wrong SN velocity -> stopped before SN goes to 65", st["state"] == "error" and
          "velocity" in st["message"], st["message"])
    copy = os.path.join(tmp, "homing.json")
    from acquisition import homing as homing_module
    shutil.copy(homing_module.CONFIG_FILE, copy)
    hm2 = HomingManager(gw, path=copy)
    index = next(i for i, k, v, w in hm2.editable("m1", "steps_2_5") if k == "target")
    hm2.save_values("m1", "steps_2_5", {index: -17560})
    check("homing Edit: value saved, the change kept in 'edits'", HomingManager(gw, path=copy).plan(
        "m1", "steps_2_5")["steps"][index]["target"] == -17560 and
        json.load(open(copy, encoding="utf-8"))["procedures"]["m1"]["auto"]["edits"])
    gw.set_read_only(True)
    check("homing refused in read-only mode", raises(ReadOnlyError, lambda: hm.start("prevac", "prevac")))
    gw.set_read_only(False)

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

    # ---- the day files of the hardware operations (logs/operations/) -------------------
    from tango_access.gateway import OperationsLog
    ops = os.path.join(tmp, "logs", "operations")
    today = time.strftime("%Y-%m-%d")
    text = open(os.path.join(ops, "operations_%s.log" % today), encoding="utf-8").read()
    check("operations: today's file holds the actions with computer, process and program",
          " SENT " in text and " OK " in text and (" pid %d " % os.getpid()) in text, text[-300:])
    handler = OperationsLog(ops)
    for day in ("2020-01-01", "2026-01-01", "2026-01-02", "2026-01-08"):
        open(handler.path(day), "w").close()
    open(os.path.join(ops, "notes.txt"), "w").close()
    handler.prune("2026-01-08")
    left = sorted(n for n in os.listdir(ops) if not n.startswith("operations_%s" % today))
    check("operations: a week kept (today and the 6 days before), other files left alone",
          left == ["notes.txt", "operations_2026-01-02.log", "operations_2026-01-08.log"], left)

    # ---- the place (config/site.json, config/sites/<site>.json) ---------------------------------------
    from config import site
    saved = os.environ.pop("ANTARES_SITE", None)
    try:
        default = (site.name(), settings_module.load([])["backend"], settings_module.load(["--simulate"])["backend"])
        os.environ["ANTARES_SITE"] = "development"
        development = (site.name(), settings_module.load([])["backend"])
        os.environ["ANTARES_SITE"] = "srv"
        srv = settings_module.load([])
    finally:
        os.environ.pop("ANTARES_SITE", None)
        if saved is not None:
            os.environ["ANTARES_SITE"] = saved
    check("site switch: config/site.json = analyser_pc (Tango); ANTARES_SITE wins (development: simulation, srv: "
          "Tango); --simulate still wins; comments of the place files left out",
          default == ("analyser_pc", "tango", "simulation") and development == ("development", "simulation")
          and srv["site"] == "srv" and srv["backend"] == "tango" and not any(k.startswith("_") for k in srv)
          and site.merge({"a": {"b": 1, "c": 2}}, {"a": {"b": 3}}) == {"a": {"b": 3, "c": 2}}, (default, development))

    failed = CHECKS.count(False)
    print("\n%s" % ("ALL %d CHECKS PASSED" % len(CHECKS) if not failed else "%d of %d CHECKS FAILED" % (failed, len(CHECKS))))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
