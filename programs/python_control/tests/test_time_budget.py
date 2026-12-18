"""
The time budget and the scan timing records (owner, 2026-12-16; acquisition/time_budget.py, scan_timing.py):

- the budget: Map/Cut and the PI (fine) SPEM only; it changes the number of frames (Nb scans), NEVER the step time;
  a SPEM may change its number of points instead; Map/Cut asks its DeflX range and step first (the user's values
  are kept); when even 1 frame is too long it says so; the time per point beyond the measuring time is learned from
  the records (3 finished runs) or a default;
- the records: every real scan step adds one (start from the file name, end when the file is closed, the measuring
  time, each rough axis's distance and move time, the DISABLE waits); fit() learns the conversion;
- the windows: the "Time budget" row in Map/Cut and SPEM (not in Focus); Fit fills the form; a rough SPEM is refused.

    QT_QPA_PLATFORM=offscreen python tests/test_time_budget.py
"""
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_budget_")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
os.environ["ANTARES_LIVE_DIR"] = os.path.join(TMP, "_live")
os.environ["ANTARES_SCAN_TIMING_FILE"] = os.path.join(TMP, "scan_timing.jsonl")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from acquisition import engine, modes, scan_timing, time_budget          # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.backend_sim import SimBackend                         # noqa: E402

CHECKS = []
REGION = {"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0,
          "step_time_ms": 100, "n_scans": 2, "position": "All", "deflx_from": -2.0, "deflx_to": 2.0, "deflx_step": 0.5}
MAP = {"regions": [dict(REGION), dict(REGION, n_scans=4)], "positions": [{"enabled": True}]}
FINE = {"mode": "fine", "x_from": 140, "x_to": 160, "x_step": 1, "y_from": 140, "y_to": 160, "y_step": 1,
        "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0, "step_time_ms": 100, "n_scans": 1}


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def config():
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["local_storage"]["folder"] = os.path.join(TMP, "local_data")
    cfg["a1soft"]["folder"] = os.path.join(TMP, "A1Soft")
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    cfg["motors"]["disable_poll_s"] = 0.1
    return modes.apply_mode(cfg)


class Backend(SimBackend):
    """Moves end at once; S-T is DISABLE (cooling) for 0.5 s after each of its moves."""
    disable_until = 0.0

    def write_attribute(self, device, attribute, value):
        SimBackend.write_attribute(self, device, attribute, value)
        with self._lock:
            self._moving.pop(device.lower(), None)
        if device.lower() == ST:
            Backend.disable_until = time.time() + 0.5

    def read_state(self, device):
        if device.lower() == ST and time.time() < Backend.disable_until:
            return "DISABLE", "cooling"
        return SimBackend.read_state(self, device)


def manager():
    backend = Backend(None, snapshot=False)
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    engine.LIVE_DIR = os.path.join(TMP, "_live")
    engine.RESULTS = os.path.join(TMP, "results")
    return engine.ScanManager(gw, config()), backend


def run(scan_id, params):
    m, backend = manager()
    m.set_setup("no_beam_no_optic")                     # no optic body: the anti-collision model lets S-T / S-Z move
    m.start(scan_id, params)
    end = time.time() + 120
    while m.is_busy() and time.time() < end:
        time.sleep(0.05)
    return m.status()


def budget_tests():
    m, _ = manager()
    cfg = m.config
    spem, mapcut = m.scans["spem"], m.scans["map_cut"]
    fine = spem.clean(dict(FINE), cfg)
    check("open: Map/Cut only (SPEM shows Estimated time instead of Time budget)",
          time_budget.is_open(cfg, "map_cut") and not time_budget.is_open(cfg, "spem", {"mode": "fine"})
          and not time_budget.is_open(cfg, "spem", {"mode": "rough"}) and not time_budget.is_open(cfg, "focus")
          and not time_budget.is_open(cfg, "photon_energy"))
    est = time_budget.estimate(spem, fine, cfg)
    check("estimate (fine SPEM): 441 points x (100 ms + 0.25 s default)", est["points"] == 441
          and abs(est["total_s"] - 441 * 0.35) < 1e-6 and est["source"] == "default", est)
    rough_params = spem.clean(dict(FINE, mode="rough", x_from=-1.0, x_to=1.0, x_step=0.2,
                                   y_from=34.0, y_to=35.0, y_step=0.5), cfg)
    est_r = time_budget.estimate(spem, rough_params, cfg)
    check("estimate (rough SPEM): 11 S-T lines x 25 s + 33 pts x 0.4 s + 3.3 s measure",
          est_r["lines"] == 11 and est_r["points"] == 33
          and abs(est_r["total_s"] - (3.3 + 11 * 25.0 + 33 * 0.4)) < 1e-6
          and est_r["source"] == "measured on srv12", est_r)
    changed, result, note = time_budget.fit(spem, fine, cfg, 3600, "n_scans")
    check("SPEM, 1 h: Nb scans (frames) raised, the step time stays 100 ms",
          changed["step_time_ms"] == 100 and changed["n_scans"] == 79 and abs(result["total_s"] - 3600) < 60,
          (changed["step_time_ms"], changed["n_scans"], result["total_s"]))
    changed, result, note = time_budget.fit(spem, fine, cfg, 3600, "points")
    check("SPEM, 1 h by the points: finer steps, frames and step time unchanged", changed["step_time_ms"] == 100
          and changed["n_scans"] == 1 and changed["x_step"] == changed["y_step"] < 1 and result["points"] > 441,
          (changed["x_step"], result["points"]))
    changed, result, note = time_budget.fit(spem, fine, cfg, 30, "n_scans")
    check("too short for even 1 frame: said (fewer points or a shorter step time, the user's)",
          changed["n_scans"] == 1 and changed["step_time_ms"] == 100 and "even 1 frame" in note, note)
    q = mapcut.clean(json.loads(json.dumps(MAP)), cfg)
    changed, result, note = time_budget.fit(mapcut, q, cfg, 1800, "n_scans")
    regions = changed["regions"]
    check("Map/Cut, 30 min: every region's frames by the same factor (2 : 4 kept), step time and DeflX untouched",
          [r["step_time_ms"] for r in regions] == [100, 100]
          and abs(regions[1]["n_scans"] - 2 * regions[0]["n_scans"]) <= 1
          and [r["deflx_step"] for r in regions] == [0.5, 0.5] and abs(result["total_s"] - 1800) < 120,
          ([(r["n_scans"], r["step_time_ms"], r["deflx_step"]) for r in regions], result["total_s"]))
    check("Map/Cut: no 'number of points' choice (its DeflX is the user's)", [k for k, _ in
                                                                        time_budget.adjust_choices("map_cut")] == ["n_scans"])
    from acquisition import generic
    swept = dict(REGION, mode="Swept", low_energy=90.0, high_energy=92.0, energy_step=0.5)
    check("Swept: 5 energy steps x 100 ms x 2 scans = 1.0 s; Fixed: 100 ms x 2 = 0.2 s",
          abs(generic.region_seconds(swept) - 1.0) < 1e-9 and abs(generic.region_seconds(REGION) - 0.2) < 1e-9,
          (generic.region_seconds(swept), generic.region_seconds(REGION)))
    qs = mapcut.clean({"regions": [swept], "positions": [{"enabled": True}]}, cfg)
    est = time_budget.estimate(mapcut, qs, cfg)
    check("Map/Cut Swept: 9 DeflX points x 1.0 s measured", abs(est["measure_s"] - 9.0) < 1e-6, est)
    changed, result, note = time_budget.fit(mapcut, qs, cfg, 600, "n_scans")
    check("Map/Cut Swept, 10 min: Nb scans from the sweep time (about (600 - 9 x 0.3) / 9 / 0.5 = 133)",
          abs(changed["regions"][0]["n_scans"] - 133) <= 1 and changed["regions"][0]["step_time_ms"] == 100,
          changed["regions"][0]["n_scans"])
    check("durations: 2:30, 1.5h, 90min, 90 -> seconds", [time_budget.parse_duration(t) for t in
                                                          ("2:30", "1.5h", "90min", "90")] == [9000, 5400, 5400, 5400])
    records = [{"scan": "spem", "mode": "fine", "state": "finished", "wall_s": 441 * 0.1 + 441 * w, "measure_s": 44.1,
                "points": 441} for w in (0.2, 0.22, 0.24)]
    est = time_budget.estimate(spem, fine, cfg, records)
    check("learned from 3 finished SPEMs: 0.22 s per point", abs(est["per_point_s"] - 0.22) < 1e-6
          and "learned from 3" in est["source"], est)


def timing_tests():
    if os.path.exists(os.environ["ANTARES_SCAN_TIMING_FILE"]):
        os.remove(os.environ["ANTARES_SCAN_TIMING_FILE"])
    status = run("map_cut", json.loads(json.dumps(MAP)))
    axes = config()["motors"]["axes"]
    mid = {a: (min(axes[a]["limits"]) + max(axes[a]["limits"])) / 2.0 for a in ("S-T", "S-Z")}
    rough = dict(FINE, mode="rough", x_from=mid["S-T"], x_to=mid["S-T"] + 0.2, x_step=0.1, y_from=mid["S-Z"],
                 y_to=mid["S-Z"] + 0.2, y_step=0.1)
    status2 = run("spem", rough)
    records = scan_timing.load()
    check("a record per real scan step (Map/Cut, rough SPEM)", status["state"] == "finished"
          and status2["state"] == "finished" and [r["scan"] for r in records] == ["map_cut", "spem"],
          (status["state"], status2["state"], [r.get("scan") for r in records]))
    if len(records) < 2:
        return
    mc, sp = records
    started, t0 = scan_timing.start_from_name(sp["file"])
    check("start from the file name, end when the file is closed, wall = their difference",
          sp["started"] == started and sp["wall_s"] is not None and 0 <= sp["wall_s"] < 120, sp)
    check("the pure measuring time: points x step time x Nb scans (Map/Cut 9 x (0.2 + 0.4))",
          abs(mc["measure_s"] - 9 * 0.6) < 1e-6 and mc["points"] == 18, (mc["measure_s"], mc["points"]))
    check("Map/Cut: no rough motor moved (DeflX is fast)", not mc["rough_scan"] and "DeflX" in mc["fast"], mc)
    swept = dict(REGION, mode="Swept", low_energy=90.0, high_energy=92.0, energy_step=0.5, n_scans=1)
    status3 = run("map_cut", {"regions": [swept], "positions": [{"enabled": True}]})
    last = scan_timing.load()[-1]
    check("a swept Map/Cut: measuring time 9 x 5 steps x 0.1 s, all of it in Swept (swept_measure_s)",
          status3["state"] == "finished" and abs(last["measure_s"] - 4.5) < 1e-6
          and abs(last["swept_measure_s"] - 4.5) < 1e-6, last)
    st = sp["rough"].get("S-T") or {}
    check("rough SPEM: S-T and S-Z distances and moves recorded, a rough scan",
          sp["rough_scan"] and st.get("moves", 0) >= 3 and st.get("distance", 0) > 0 and "S-Z" in sp["rough"], sp["rough"])
    check("rough SPEM: the DISABLE waits of S-T recorded apart from its moves", sp["disable_wait_s"] >= 0.4
          and st.get("seconds", 99) < sp["disable_wait_s"], (sp["disable_wait_s"], st))
    # the conversion, learned from records made with known costs
    import random
    rng = random.Random(3)
    synthetic = []
    for k in range(12):
        measure, points = rng.uniform(100, 900), rng.randint(50, 400)
        dist, wait = rng.uniform(0, 10), rng.uniform(0, 60)
        synthetic.append({"scan": "spem", "state": "finished", "measure_s": measure, "points": points,
                          "rough": {"S-T": {"distance": dist}}, "disable_wait_s": wait, "off_wait_s": 0.0,
                          "wall_s": 1.02 * measure + 0.4 * points + 6.0 * dist + 1.0 * wait + 5.0, "rough_scan": True})
    model = scan_timing.fit(synthetic)
    check("fit: the conversion found (1.02 per s measured, 0.4 s per point, 6 s per mm of S-T, 1 per s of DISABLE)",
          model is not None and abs(model["coef"][0] - 1.02) < 1e-6 and abs(model["coef"][1] - 0.4) < 1e-6
          and abs(model["coef"][2] - 6.0) < 1e-6 and abs(model["coef"][3] - 1.0) < 1e-6, model)
    check("report: readable", any("per unit of S-T" in line for line in scan_timing.report(synthetic)))
    from tango_access.backend_route import RoutingBackend
    from tango_access.backend_tango import TangoBackend

    class FakeTango(SimBackend):
        name = "tango"                                  # as some tests call their fake backend

    class Gw(object):
        def __init__(self, backend):
            self.backend = backend
    real = object.__new__(TangoBackend)
    check("records only on the real Tango backend (also behind the direct mode's router); never the simulation or a "
          "test's fake 'tango'", scan_timing.real_beamline(Gw(real))
          and scan_timing.real_beamline(Gw(RoutingBackend(real, {})))
          and not scan_timing.real_beamline(Gw(FakeTango(None, snapshot=False)))
          and not scan_timing.real_beamline(Gw(SimBackend(None, snapshot=False))))


def ui_tests():
    from PyQt5.QtWidgets import QApplication, QDialog, QLabel
    from config import settings as settings_module
    from tango_access import interlock
    from tango_access.poller import Poller
    from ui import app as app_module
    from ui import scan_page
    from ui.acquisition import AcquisitionWindow
    app = QApplication.instance() or QApplication([])
    os.makedirs(os.path.join(TMP, "logs"), exist_ok=True)
    gateway_module.ROOT = TMP
    interlock.STATE_FILE = os.path.join(TMP, "state.json")
    settings = settings_module.load(["--simulate"])
    settings.update(confirm_on_close=False, api_enabled=False, read_only=False)
    data = app_module._load_data()
    gw = gateway_module.make_gateway(settings, data)
    poller = Poller(gw, 0.25, 4, 20, 1)
    scans = engine.ScanManager(gw)
    ctx = app_module.AppContext(settings, data, gw, poller, scans)
    ctx.bind_viewer = False
    win = AcquisitionWindow(ctx)
    ctx.main = win
    page = win.ensure_page("map_cut")
    check("Map/Cut window: the 'Time budget' row", hasattr(page, "budget_time"))
    page.form.set_values(json.loads(json.dumps(MAP)))
    page.budget_time.setValue(30)
    page.fit_budget()
    values = page.form.values()
    regions = values["regions"]
    check("Map/Cut Fit: from the Analyser Setting as it is (DeflX -2 .. 2 step 0.5 kept, step time 100), the frames "
          "changed", [float(r["deflx_from"]) for r in regions] == [-2.0, -2.0]
          and [float(r["deflx_step"]) for r in regions] == [0.5, 0.5]
          and [float(r["step_time_ms"]) for r in regions] == [100.0, 100.0]
          and abs(int(regions[1]["n_scans"]) - 2 * int(regions[0]["n_scans"])) <= 1 and int(regions[0]["n_scans"]) > 2,
          regions)
    check("Map/Cut Fit: the result line; the hint 'Set the Analyser Setting first' beside Fit",
          "Nb scans" in page.budget_note.text() and "about" in page.budget_note.text()
          and any("Set the Analyser Setting first" in w.text() for w in page.findChildren(QLabel)),
          page.budget_note.text())
    page.form.set_cell("regions", 1, "deflx_step", "")
    before = page.form.values()["regions"]
    said = []
    original = scan_page.QMessageBox.information
    scan_page.QMessageBox.information = staticmethod(lambda *a, **k: said.append(a[2]))
    try:
        page.fit_budget()
    finally:
        scan_page.QMessageBox.information = original
    check("Map/Cut Fit, a region without its DeflX step: said, nothing changed", said and "region(s) 2" in said[0]
          and page.form.values()["regions"] == before, said)
    spem = win.ensure_page("spem")
    check("SPEM: no Time budget row, has live Estimated time card instead",
          not hasattr(spem, "budget_time") and hasattr(spem, "estimated_time_label"))
    spem.form.set_values(dict(FINE, mode="rough", x_from=-1.0, x_to=1.0, x_step=0.2,
                              y_from=34.0, y_to=35.0, y_step=0.5))
    rough_est = spem.estimate()
    check("SPEM rough: Estimated time shows S-T lines incl. DISABLE and step hint",
          "S-T 11 lines incl. DISABLE" in rough_est
          and "S-T 11 lines incl. DISABLE" in spem.estimated_time_label.text()
          and "increase S-T step" in spem.estimated_time_label.text(),
          (rough_est, spem.estimated_time_label.text()))
    spem.form.set_values(dict(FINE))
    fine_est = spem.estimate()
    check("SPEM fine: Estimated time includes moves and readout",
          "with the moves and readout" in fine_est and "moves / readout" in spem.estimated_time_label.text(),
          (fine_est, spem.estimated_time_label.text()))
    focus = win.ensure_page("focus")
    check("Focus: no time budget and no SPEM estimated time card",
          not hasattr(focus, "budget_time") and not hasattr(focus, "estimated_time_label"))
    win.force_close = True
    win.close()
    poller.stop()
    app.processEvents()


ST = "i12-m-cx1/op/sample-mt_ts"


def main():
    global ST
    cfg = config()
    ST = cfg["motors"]["axes"]["S-T"]["device"].lower()
    budget_tests()
    timing_tests()
    ui_tests()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
