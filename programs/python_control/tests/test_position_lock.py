"""
Automatic corrections during long measurements (owner, 2026-12-16; acquisition/position_lock.py):

- register(): the shift between two images (normalised cross-correlation), sub-pixel, and when it is NOT reliable;
- m1a_target(): M1A back to the REFERENCE intensity (not the maximum), on the side of the peak of the start;
- the reference SPEM: read back from the NeXus file of a fine SPEM of this program; plan_region() finds a small check
  area on an image with contrast, and refuses a flat one (with the reason);
- a Map/Cut with both boxes ticked: the M1A reference and the drift baseline before the first point; the diode
  falls by 10 % (mirror heating) -> M1A corrected after a saved point; the sample drifts by (+2, -1.5) um -> PI X / PI Y
  follow it; each correction noted "between points N and N+1" in the log, the next point's record, the NeXus file
  (corrections, corrections_text) and the result .json; the scan's own analyser settings set again after a check;
- a change below 5 % is not corrected; not ticked: nothing checked; a dry run: nothing checked;
- the Data acquisition window: the two check boxes next to "Restart the scan after a beam loss", NOT ticked at the
  start; the Start of a scan longer than 4 h asks about them.

    QT_QPA_PLATFORM=offscreen python tests/test_position_lock.py
"""
import json
import math
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_position_lock_")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import h5py                                                             # noqa: E402
import numpy as np                                                      # noqa: E402

from acquisition import engine, modes, position_lock                    # noqa: E402
from acquisition.analyser import Analyser                               # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.backend_sim import SimBackend                         # noqa: E402

CHECKS = []
PI = "i12-m-cx1/ex/pi"
M1A = "i12-m-c02/op/mir1-mt_rz.2"
DIODE = "i12-m-c08/dt/dtc_diode.1"
RING = "ans/ca/machinestatus"
TDL = "tdl-i12-m/vi/tdl.1"
STATE = {"drift": [0.0, 0.0], "heat": 0.0}       # the sample's drift (um) and the mirror's thermal offset (UU)
BLOBS = [(146.0, 152.0, 2.0, 1.0), (153.0, 147.0, 1.5, 0.8), (151.0, 156.0, 2.5, 0.6), (142.0, 143.0, 2.0, 0.7),
         (157.0, 158.0, 1.8, 0.9), (149.0, 144.5, 1.2, 0.5)]
MAP = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                    "fix_energy": 95.0, "step_time_ms": 10, "n_scans": 1, "position": "All",
                    "deflx_from": -2.0, "deflx_to": 2.0, "deflx_step": 0.5}],
       "positions": [{"enabled": True}]}


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def sample(px, py):
    """The analyser counts with the beam at the piezo position (px, py): features that move with the drift."""
    x, y = px - STATE["drift"][0], py - STATE["drift"][1]
    return 100.0 + sum(1000.0 * a * math.exp(-((x - bx) ** 2 + (y - by) ** 2) / (2 * w * w)) for bx, by, w, a in BLOBS)


def diode_of(m1a):
    """The diode against M1A: a peak at 0 (+ the thermal offset), 2e-9 A at its top; per mA of ring current."""
    return 2e-9 * math.exp(-((m1a - STATE["heat"]) / 150.0) ** 2) * 450.0


class FakeAnalyser(Analyser):
    name = "fake"

    def __init__(self):
        self.regions, self.deflx = [], []

    def describe(self):
        return "fake analyser (test)"

    def configure(self, region, detector=None):
        self.regions.append(dict(region))

    def set_deflector_x(self, value):
        self.deflx.append(float(value))

    def abort(self):
        pass

    def acquire(self, dwell_s=None, context=None):
        positions = (context or {}).get("positions") or {}
        total = sample(positions.get("PI X", 150.0), positions.get("PI Y", 150.0))
        image = [[total / 20.0] * 5 for _ in range(4)]
        return {"total": total, "spectrum": [total / 5.0] * 5, "axis": [94.0, 94.5, 95.0, 95.5, 96.0],
                "image": image, "energies": [94.0, 0.5, 5], "angles": [-1.0, 0.5, 4], "angle_name": "Y Angle(Degrees)"}


def config():
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["local_storage"]["folder"] = os.path.join(TMP, "local_data")
    cfg["a1soft"]["folder"] = os.path.join(TMP, "A1Soft")
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    for axis in ("PI X", "PI Y"):
        cfg["motors"]["axes"][axis]["settle"] = {"base_s": 0.0, "per_um_s": 0.0, "max_s": 0.0}
    lock = cfg.setdefault("position_lock", {})
    lock["m1a"] = dict(lock.get("m1a") or {}, check_every_s=0.0, settle_s=0.0, reads=2, read_interval_s=0.0,
                       after_beam_back_s=0.0)
    lock["drift"] = dict(lock.get("drift") or {}, check_every_s=0.0, max_drift_um=6.0,
                         offered=True)          # hidden in the program (2026-12-17); its code is still tested
    return modes.apply_mode(cfg)


class Backend(SimBackend):
    """Moves end at once; the diode follows M1A; the ring current is 450 mA."""

    def write_attribute(self, device, attribute, value):
        SimBackend.write_attribute(self, device, attribute, value)
        with self._lock:
            self._moving.pop(device.lower(), None)

    def read_attribute(self, device, attribute):
        if device.lower() == DIODE and attribute.lower() == "value":
            m1a = float(self._written.get((M1A, "position"), 0.0))
            beam = self._state.get(TDL) == "OPEN" and float(self._written.get((TDL, "current"), 0.0)) > 200.0
            return {"value": diode_of(m1a) if beam else 1e-13, "quality": "VALID", "unit": "A"}
        return SimBackend.read_attribute(self, device, attribute)


def setup():
    backend = Backend(None, snapshot=False)
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    manager = engine.ScanManager(gw, config())
    backend._written[(RING, "current")] = 450.0
    backend._state[TDL] = "OPEN"                        # the front end open, 450 mA: beam
    backend._written[(TDL, "current")] = 450.0
    backend._written[(M1A, "position")] = 60.0       # on the rising... falling side of the peak (peak at 0)
    backend._written[(PI, "x")] = backend._written[(PI, "xmao")] = 150.0
    backend._written[(PI, "y")] = backend._written[(PI, "ymao")] = 150.0
    engine.LIVE_DIR = os.path.join(TMP, "live")
    engine.RESULTS = os.path.join(TMP, "results")
    fake = FakeAnalyser()
    engine.make_analyser = lambda gateway, cfg: fake
    return backend, gw, manager, fake


def wait_scan(manager, timeout=180):
    end = time.time() + timeout
    while manager.is_busy() and time.time() < end:
        time.sleep(0.05)
    return manager.status()


def newest_nexus():
    folder = os.environ["ANTARES_NEXUS_DIR"]
    files = sorted(os.listdir(folder), key=lambda n: os.path.getmtime(os.path.join(folder, n)))
    return os.path.join(folder, files[-1])


def log_text(manager):
    return "\n".join(manager._status["log"])


def at_point(manager, point, action):
    original = manager._point

    def hooked(record, done, total):
        original(record, done, total)
        if done == point:
            action()
    manager._point = hooked


def unit_tests():
    spec = position_lock.config_of({})["drift"]
    xs = np.arange(130.0, 170.01, 0.5)
    base = np.array([[sample(x, y) for y in xs] for x in xs])
    window = base[30:51, 30:51]
    moved = base[34:55, 27:48]                      # image(u) = base(u + e), e = (4, -3) pixels
    res = position_lock.register(window, moved, 6)
    check("register: a known shift (4, -3) px is found, reliably", abs(res["shift"][0] - 4) < 0.3 and
          abs(res["shift"][1] + 3) < 0.3 and position_lock.reliable(res, spec), res)
    flat = np.ones((21, 21)) + np.random.RandomState(0).normal(0, 0.05, (21, 21))
    res = position_lock.register(flat, np.ones((21, 21)) + np.random.RandomState(1).normal(0, 0.05, (21, 21)), 6)
    check("register: two noise images are NOT a reliable match", not position_lock.reliable(res, spec), res)

    positions = [0, 20, 40, 60, 80, 100, 120]
    values = [diode_of(p) for p in positions]       # falling with M1A beyond the peak at 0
    target, how = position_lock.m1a_target(positions, values, diode_of(70.0), -1, 60.0)
    check("M1A target: the position where the reference intensity is (not the maximum)",
          abs(target - 70.0) < 2.0 and how == "reference", (target, how))
    positions = [-60, -40, -20, 0, 20, 40, 60]
    values = [diode_of(p) for p in positions]
    target, how = position_lock.m1a_target(positions, values, diode_of(40.0), -1, -10.0)
    check("M1A target: on the side of the peak of the start (falling side), not the nearer crossing on the other",
          abs(target - 40.0) < 3.0, (target, how))
    target, how = position_lock.m1a_target(positions, values, 1.0, -1, 0.0)
    check("M1A target: a reference above every reading -> the top of the short scan", how == "maximum" and
          abs(target) < 10.0, (target, how))


def main():
    unit_tests()

    # ---- a fine SPEM measured here becomes the reference
    backend, gw, manager, fake = setup()
    manager.start("spem", {"mode": "fine", "x_from": 130.0, "x_to": 170.0, "x_step": 1.0, "y_from": 130.0,
                           "y_to": 170.0, "y_step": 1.0, "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                           "fix_energy": 95.0, "step_time_ms": 10.0, "n_scans": 1, "deflx": 1.5})
    status = wait_scan(manager, 300)
    check("a fine SPEM (PI X x PI Y) measured", status["state"] == "finished", status["message"])
    path = newest_nexus()
    ref = position_lock.load_reference(path)
    check("reference: read back from the NeXus file of the SPEM (41 x 41, PI X x PI Y, its analyser settings)",
          ref.z.shape == (41, 41) and abs(ref.step - 1.0) < 1e-9 and ref.params.get("fix_energy") == 95.0
          and abs(ref.z[ref.index_of(146.0, 152.0)] - sample(146.0, 152.0)) < 1e-6, (ref.z.shape, ref.params))
    spec = position_lock.config_of(manager.config)["drift"]
    started = time.time()
    area = position_lock.plan_region(ref, (150.0, 150.0), spec)
    check("plan_region: a small area found on the image with contrast (fewest points)", area["ok"] and
          area["points"] <= 21 * 21 and area["half_width_um"] >= 3.0, area)
    print("     area +-%s um, step %s um, %s points, %d tests, %.1f s" % (
        area["half_width_um"], area["step_um"], area["points"], area["tests"], time.time() - started))
    flat_ref = position_lock.Reference(np.ones((41, 41)) * 100 + np.random.RandomState(2).normal(0, 1, (41, 41)),
                                       ref.a, ref.b)
    flat = position_lock.plan_region(flat_ref, (150.0, 150.0), spec)
    check("plan_region: a SPEM without contrast is refused, with the reason", not flat["ok"] and
          "contrast" in flat["why"], flat)
    edge = position_lock.plan_region(ref, (131.0, 131.0), spec)
    check("plan_region: a point at the edge of the reference is refused, with the reason", not edge["ok"] and
          "cover" in edge["why"], edge)

    # ---- not ticked: nothing checked
    backend, gw, manager, fake = setup()
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    check("not ticked: nothing checked (as before)", status["state"] == "finished" and "M1A" not in log_text(manager)
          and "drift" not in log_text(manager), log_text(manager)[-400:])

    # ---- dry run: nothing checked
    backend, gw, manager, fake = setup()
    manager.m1a_lock = True
    manager.drift_lock = position_lock.drift_settings(ref, (150.0, 150.0), area, spec)
    manager.start("map_cut", MAP, dry_run=True)
    status = wait_scan(manager)
    check("dry run: said, nothing checked", "[dry run] ticked" in log_text(manager) and
          "reference diode" not in log_text(manager), log_text(manager)[-400:])

    # ---- the drift correction hidden (config position_lock.drift.offered false, owner 2026-12-17): never used
    backend, gw, manager, fake = setup()
    manager.config["position_lock"]["drift"]["offered"] = False
    manager.drift_lock = position_lock.drift_settings(ref, (150.0, 150.0), area, spec)
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    check("drift correction hidden: a drift setting left in the manager is not used", status["state"] == "finished"
          and "drift" not in log_text(manager) and not position_lock.drift_offered(manager.config),
          log_text(manager)[-400:])
    check("drift correction hidden in the program's own config", not position_lock.drift_offered(
        json.load(open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8"))))

    # ---- both ticked: the mirror heats (diode -10 %) after point 3, the sample drifts after point 5
    backend, gw, manager, fake = setup()
    STATE.update(drift=[0.0, 0.0], heat=0.0)
    manager.m1a_lock = True
    manager.drift_lock = position_lock.drift_settings(ref, (150.0, 150.0), area, spec)
    at_point(manager, 3, lambda: STATE.update(heat=-(150.0 * math.sqrt((60.0 / 150.0) ** 2 + math.log(1 / 0.9))
                                                     - 60.0)))
    original = manager._point

    def drift_at_5(record, done, total):
        original(record, done, total)
        if done == 5:
            STATE["drift"] = [2.0, -1.5]
    manager._point = drift_at_5
    manager.start("map_cut", MAP)
    status = wait_scan(manager, 300)
    text = log_text(manager)
    check("both ticked: the scan finishes with its 9 points", status["state"] == "finished" and
          len(manager.points) == 9, (status["state"], status["message"], text[-600:]))
    check("M1A reference and the drift baseline before the first point", "reference diode C05" in text and
          "drift baseline before the first point" in text, text[:1500])
    m1a_line = [l for l in text.splitlines() if "M1A correction between points" in l]
    check("the diode fell 10 %: M1A corrected between points 3 and 4", m1a_line and "between points 3 and 4" in m1a_line[0],
          text[-1500:])
    final = float(backend._written[(M1A, "position")])
    reference = 2e-9 * math.exp(-(60.0 / 150.0) ** 2) * 450.0       # the diode at the start (no heat)
    left = diode_of(final) / reference - 1.0
    check("after the M1A correction the diode is back at the reference (within 2 %); M1A lower (the peak moved down "
          "with the heat, the same side of it)", abs(left) < 0.02 and 40.0 < final < 60.0, (final, left, m1a_line))
    drift_line = [l for l in text.splitlines() if "drift correction between points" in l]
    px, py = float(backend._written[(PI, "x")]), float(backend._written[(PI, "y")])
    check("the sample drifted (+2, -1.5) um after point 5: corrected between points 5 and 6, PI X / PI Y follow it",
          drift_line and "between points 5 and 6" in drift_line[0] and abs(px - 152.0) < 0.3 and abs(py - 148.5) < 0.3,
          (px, py, drift_line, text[-1500:]))
    check("small changes are not corrected (no other correction)", len(m1a_line) == 1 and len(drift_line) == 1,
          (m1a_line, drift_line))
    check("the next point's record carries the note", "between points 3 and 4" in (manager.points[3].get("correction") or "")
          and "between points 5 and 6" in (manager.points[5].get("correction") or "")
          and not manager.points[4].get("correction"), [p.get("correction") for p in manager.points])
    check("after a check the scan's own analyser settings are set again (95 eV, DeflX of the scan)",
          fake.regions[-1].get("fix_energy") == 95.0 and fake.regions[-1].get("step_time_ms") == 10
          and 1.5 in fake.deflx, (fake.regions[-3:], fake.deflx[-5:]))
    with h5py.File(newest_nexus(), "r") as fh:
        notes = json.loads(fh.attrs.get("corrections") or "[]")
        notes_text = fh.attrs.get("corrections_text") or ""
        notes_text = notes_text.decode() if isinstance(notes_text, bytes) else notes_text
        rows = [json.loads(r) for r in fh[[k for k in fh if k.startswith("MapCut")][0]]["pythoncontrol/record_json"][()]]
    check("NeXus file: the corrections with the two points (attributes corrections, corrections_text)",
          any(n["kind"] == "M1A correction" and n["after_point"] == 3 and n["before_point"] == 4 for n in notes)
          and "M1A correction between points 3 and 4" in notes_text
          and "drift correction between points 5 and 6" in notes_text, notes_text)
    check("NeXus file: the note in the record of the point after the correction",
          "between points 3 and 4" in (rows[3].get("correction") or ""), rows[3])
    results = sorted(f for f in os.listdir(engine.RESULTS) if f.endswith("map_cut.json"))
    with open(os.path.join(engine.RESULTS, results[-1]), encoding="utf-8") as fh:
        saved = json.load(fh)
    check("result .json: the corrections", any(c["kind"] == "drift correction" for c in saved.get("corrections", [])),
          saved.get("corrections"))

    # ---- below 5 %: nothing
    backend, gw, manager, fake = setup()
    STATE.update(drift=[0.0, 0.0], heat=0.0)
    manager.m1a_lock = True
    at_point(manager, 3, lambda: STATE.update(heat=-(150.0 * math.sqrt((60.0 / 150.0) ** 2 + math.log(1 / 0.97))
                                                     - 60.0)))
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    text = log_text(manager)
    check("a diode change of 3 % (below 5 %): M1A not corrected", status["state"] == "finished" and
          "M1A correction between" not in text and "nothing changed" in text, text[-800:])

    # ---- beam down (the beam loss box NOT ticked): the diode falls, nothing moves; beam back: corrected then
    backend, gw, manager, fake = setup()
    STATE.update(drift=[0.0, 0.0], heat=0.0)
    manager.m1a_lock = True
    check("beam down test: the box 'Restart the scan after a beam loss' is NOT ticked", manager.beam_restart is False)

    def beam_down():
        backend._state[TDL] = "DISABLE"
        backend._written[(TDL, "current")] = 0.0
        STATE["heat"] = -(150.0 * math.sqrt((60.0 / 150.0) ** 2 + math.log(1 / 0.9)) - 60.0)   # and the mirror moved

    def beam_back():
        backend._state[TDL] = "OPEN"
        backend._written[(TDL, "current")] = 450.0
    original = manager._point

    def events(record, done, total):
        original(record, done, total)
        if done == 3:
            beam_down()
        elif done == 6:
            beam_back()
    manager._point = events
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    text = log_text(manager)
    moves = [l for l in text.splitlines() if "M1A correction between" in l]
    check("beam down (not ticked): said once, M1A NOT moved while there is no beam",
          status["state"] == "finished" and text.count("NO BEAM") == 1 and "Front end (TDL) DISABLE" in text
          and not any("between points %d and" % k in l for l in moves for k in (3, 4, 5)), text[-1500:])
    check("beam back: the M1A correction then (between points 6 and 7)", len(moves) == 1
          and "between points 6 and 7" in moves[0] and "beam back" in text, moves)
    STATE.update(heat=0.0)

    # ---- a diode fall of more than half at once is not the mirror: nothing moves
    backend, gw, manager, fake = setup()
    manager.m1a_lock = True
    at_point(manager, 3, lambda: STATE.update(heat=-400.0))
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    text = log_text(manager)
    check("a diode fall beyond 50 % at once (beam still there): M1A NOT moved, said",
          status["state"] == "finished" and "more than the mirror does" in text and "M1A correction between" not in text
          and abs(float(backend._written[(M1A, "position")]) - 60.0) < 1e-6, text[-800:])
    STATE.update(heat=0.0)

    # ---- one correction moves M1A at most m1a.max_change (300 UU on the beamline; 10 here): beyond, nothing moves
    backend, gw, manager, fake = setup()
    manager.config["position_lock"]["m1a"]["max_change"] = 10.0
    STATE.update(drift=[0.0, 0.0], heat=0.0)
    manager.m1a_lock = True
    at_point(manager, 3, lambda: STATE.update(heat=-(150.0 * math.sqrt((60.0 / 150.0) ** 2 + math.log(1 / 0.9))
                                                     - 60.0)))
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    text = log_text(manager)
    check("a correction needing more than max_change per correction: M1A NOT moved, said with the two points",
          status["state"] == "finished" and "M1A NOT corrected between points 3 and 4" in text
          and "in one correction" in text and abs(float(backend._written[(M1A, "position")]) - 60.0) < 1e-6, text[-800:])
    STATE.update(heat=0.0)

    ui_tests()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


def ui_tests():
    from PyQt5.QtWidgets import QApplication, QCheckBox
    from config import settings as settings_module
    from tango_access import interlock
    from tango_access.poller import Poller
    from ui import app as app_module
    from ui import position_lock_dialog, scan_page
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
    from widgets.base import Scope
    scope = Scope(ctx.gateway, ctx.poller, win, win)
    boxes = {b.text(): b for b in win.findChildren(QCheckBox)}
    restart = boxes.get("Restart after beam loss")
    m1a, drift = boxes.get(position_lock.M1A_LABEL), boxes.get(position_lock.DRIFT_LABEL)
    check("Data acquisition: the M1A box next to 'Restart after beam loss' (same card), NOT ticked",
          restart is not None and m1a is not None and drift is not None and not m1a.isChecked()
          and not drift.isChecked() and m1a.parentWidget() is restart.parentWidget()
          and scans.m1a_lock is False and scans.drift_lock is None, list(boxes))
    check("Data acquisition: the drift box and its 'Reference ...' button hidden (owner, 2026-12-17)",
          drift.isHidden() and win.drift_change.isHidden() and not m1a.isHidden())
    m1a.setChecked(True)
    check("ticking the M1A box: the scans use it", scans.m1a_lock is True)
    position_lock_dialog.choose_reference = lambda parent, manager: None
    drift.setChecked(True)
    check("ticking the drift box, reference dialog cancelled: not ticked", not drift.isChecked()
          and scans.drift_lock is None)
    # the dialog itself: a reference with contrast, the point, the area found
    dialog = position_lock_dialog.DriftReferenceDialog(win, scans)
    results = sorted(f for f in os.listdir(engine.RESULTS) if f.endswith("_spem.json"))
    loaded = dialog.load(os.path.join(engine.RESULTS, results[-1]), (150.0, 150.0)) if results else False
    dialog.max_drift.setValue(6.0)
    dialog._find()
    ok = dialog.buttons.button(dialog.buttons.Ok).isEnabled()
    check("reference dialog: the last SPEM loaded, the point marked, the check area found -> OK possible",
          loaded and ok and "OK:" in dialog.answer.text(), (loaded, dialog.answer.text()))
    dialog._accept()
    check("reference dialog: the settings for the scans (point, area, analyser settings of the SPEM)",
          dialog.result and dialog.result["point"] == [150.0, 150.0] and dialog.result["params"].get("fix_energy") == 95.0,
          dialog.result and {k: v for k, v in dialog.result.items() if k != "_reference"})
    dialog.close()
    check("Start: a scan of 5 h asks about the corrections, one of 1 h does not",
          scan_page.long_scan(scans, 5 * 3600.0) and not scan_page.long_scan(scans, 3600.0))
    long_map = json.loads(json.dumps(MAP))
    long_map["regions"][0].update(step_time_ms=60000.0, n_scans=40, deflx_step=0.5)   # 9 x 40 min = 6 h
    asked = []
    scans.m1a_lock = False                              # ticked above; ticked, no question (the drift one is hidden)
    scan_page.ask_corrections = lambda parent, manager, seconds: asked.append(seconds) or False
    panel = scan_page.RunPanel("map_cut", "Map", ctx, scope, lambda dry: asked.append("started"),
                               items=lambda: [{"scan": "map_cut", "parameters": long_map}])
    check("Start of a 6 h scan: the question is asked (Go back: not started)",
          not panel.check_long_scan() and asked and asked[0] > 5 * 3600.0, asked)
    short = scan_page.RunPanel("map_cut", "Map", ctx, scope, lambda dry: None,
                               items=lambda: [{"scan": "map_cut", "parameters": MAP}])
    asked[:] = []
    check("Start of a short scan: no question", short.check_long_scan() and not asked, asked)
    scans.m1a_lock, scans.drift_lock = True, None
    asked[:] = []
    check("Start of a 6 h scan with the M1A box ticked: no question (the drift one is hidden)",
          panel.check_long_scan() and not asked, asked)
    scans.m1a_lock = False
    from PyQt5.QtWidgets import QMessageBox
    seen = []

    def shown(box):
        seen.append(([b.text() for b in box.findChildren(QCheckBox) if b.parentWidget() and b.parentWidget().isVisibleTo(box)
                      and not b.isHidden() and b.parentWidget().layout() and b.parentWidget().layout().indexOf(b) >= 0],
                     box.windowTitle()))
        return 0
    real_exec = QMessageBox.exec_
    QMessageBox.exec_ = shown
    try:
        position_lock_dialog.ask_corrections(win, scans, 6 * 3600.0)
    finally:
        QMessageBox.exec_ = real_exec
    check("the long-scan question offers only the M1A correction", seen and seen[0][0] == [position_lock.M1A_LABEL]
          and seen[0][1] == "Long scan: automatic correction?", seen)
    # ---- Map/Cut: a sample position from the Data viewer's cursor on a SPEM (owner, 2026-12-16)
    from acquisition import livedata
    from ui import viewer as viewer_module
    viewer_module.LIVE_DIR = engine.LIVE_DIR
    view = viewer_module.ViewerWindow()
    view.follow.setChecked(False)
    view._handle("start", {"view": "raster", "scan": "spem", "title": "SPEM", "total": 4})
    for k, (x, y) in enumerate(((140.0, 150.0), (140.0, 151.0), (141.0, 150.0), (141.5, 151.25))):
        view._handle("point", {"x": x, "y": y, "ix": k // 2, "iy": k % 2, "nx": 2, "ny": 2, "x_label": "PI X",
                               "y_label": "PI Y", "total": float(k)})
    view._select(4)
    info = livedata.read_cursor(engine.LIVE_DIR)
    check("Data viewer: its cursor written for the scan windows (SPEM, point 4, PI X / PI Y)",
          info and info["view"] == "raster" and info["scan"] == "spem" and info["point"] == 4
          and info["moves"] == [["PI X", 141.5], ["PI Y", 151.25]], info)

    class Page(object):
        manager = scans
    now = {"S-N": 1.5, "S-Z": -0.25, "S-T": 2.0, "PI X": 100.0, "PI Y": 120.0}
    row, why = scan_page.ScanPage.cursor_row(Page(), info, now)
    check("Map/Cut row from a fine SPEM cursor: Rough off, PI X / PI Y of the cursor, the stage as now",
          row == {"rough": False, "S-N": "1.5", "S-Z": "-0.25", "S-T": "2", "PI X": "141.5", "PI Y": "151.25"},
          (row, why))
    rough = dict(info, moves=[["S-T", 3.5], ["S-Z", -1.0]])
    row, why = scan_page.ScanPage.cursor_row(Page(), rough, now)
    check("Map/Cut row from a rough SPEM cursor: Rough on, S-T / S-Z of the cursor, S-N now, PI where the rough SPEM "
          "puts it (150)", row == {"rough": True, "S-N": "1.5", "S-T": "3.5", "S-Z": "-1", "PI X": "150", "PI Y": "150"},
          (row, why))
    row, why = scan_page.ScanPage.cursor_row(Page(), dict(info, view="map", scan="map_cut", title="Map"), now)
    check("the viewer shows a Map, not a SPEM: no row, said", row is None and "not a SPEM" in why, why)
    view.close()
    livedata.write_cursor(engine.LIVE_DIR, dict(info))
    with open(livedata.cursor_path(engine.LIVE_DIR)) as fh:
        stale = json.load(fh)
    stale["pid"] = 999999
    with open(livedata.cursor_path(engine.LIVE_DIR), "w") as fh:
        json.dump(stale, fh)
    row, why = scan_page.ScanPage.cursor_row(Page(), livedata.read_cursor(engine.LIVE_DIR), now)
    check("the viewer closed (its process gone): no row, said", row is None and "not open" in why, why)
    window = win.open_key("map_cut")
    from PyQt5.QtWidgets import QPushButton
    texts = [b.text() for b in window.findChildren(QPushButton)] if window is not None else []
    check("Map/Cut window: 'Add viewer cursor' next to 'Add current position'",
          "Add viewer cursor" in texts and "Add current position" in texts, texts)
    if window is not None:
        window.force_close = True
        window.close()

    scans.m1a_lock = False
    win.force_close = True
    win.close()
    poller.stop()
    app.processEvents()


if __name__ == "__main__":
    sys.exit(main())
