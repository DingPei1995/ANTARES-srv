#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The changes after the scan tests of srv12 (2026-12-01, reports scan_test_spem / focus / map_cut):

- a motor in DISABLE (PowerPMAC cooling after a move) is waited for until it is ready again, the scan goes on;
  one that went OFF (white in ATK) is switched ON (its On command) and the scan goes on (2026-12-02);
- the points carry the positions read back after the moves (x_read / y_read) and, for 1D scans, the whole grid
  of the scanned value (x_grid: the Data viewer's map has its final size from the first cut);
- the time left of a running scan (status eta_s / ends_at) and the measuring time before the start;
- Map/Cut: the option not to move S-N / S-Z / S-T, an axis already in place is not written, one cut per region
  gives the view "single_cut" (no map on the left of the viewer);
- SPEM / Focus: the step time is an analyser setting (no "Integration time"), old parameters with dwell_s still
  work; the form lines are named after the motors; the settings of the Start box name the motors;
- the parameters of a window are remembered in a file (between sessions).

    QT_QPA_PLATFORM=offscreen python tests/test_scan_window_fixes.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)
TMP = tempfile.mkdtemp(prefix="antares_scan_fixes_")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "parameters.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")

from acquisition import engine, modes, scans                         # noqa: E402
from tango_access import gateway as gateway_module                    # noqa: E402
from tango_access.backend_sim import SimBackend                       # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


class CoolingBackend(SimBackend):
    """A simulated beamline whose motor `device` is DISABLE for `cool_s` after each move (as the PowerPMAC axes
    of srv12): a position written then is refused with the PowerPMAC message."""

    def __init__(self, device, cool_s=0.6, state_lies=False):
        super(CoolingBackend, self).__init__(None, snapshot=False)
        self.cool_device, self.cool_s, self.until = device, cool_s, 0.0
        self.state_lies = state_lies                    # the state says STANDBY while the write is still refused
        self.refused = 0

    def read_state(self, device):
        if device == self.cool_device and time.time() < self.until and not self.state_lies:
            return "DISABLE", "cooling"
        return super(CoolingBackend, self).read_state(device)

    def write_attribute(self, device, attribute, value):
        if device == self.cool_device and time.time() < self.until:
            self.refused += 1
            if self.state_lies:
                self.state_lies = False                 # once: then the state tells the truth
            raise RuntimeError("DevFailed[ DevError[ desc = Axis position is not writable in DISABLE state! "
                               "origin = PowerPMACAxis::write_position reason = OPERATION_NOT_ALLOWED ] ]")
        result = super(CoolingBackend, self).write_attribute(device, attribute, value)
        if device == self.cool_device:
            self.until = time.time() + self.cool_s
        return result


class OffBackend(CoolingBackend):
    """The motor `device` is DISABLE after each move, then goes OFF (it stayed disabled too long) until its On
    command (as in its ATK panel): back to STANDBY."""

    def __init__(self, device, cool_s=0.3, stay_off=False):
        super(OffBackend, self).__init__(device, cool_s)
        self.off, self.on_commands, self.stay_off = False, [], stay_off

    def read_state(self, device):
        if device == self.cool_device:
            if self.off:
                return "OFF", "off"
            if self.until and time.time() >= self.until and self.until > 0:
                self.off, self.until = True, 0.0                # cooled down: OFF (white in ATK)
                return "OFF", "off"
        return super(OffBackend, self).read_state(device)

    def write_attribute(self, device, attribute, value):
        if device == self.cool_device and self.off:
            raise RuntimeError("DevFailed[ DevError[ desc = Axis position is not writable in OFF state! ] ]")
        return super(OffBackend, self).write_attribute(device, attribute, value)

    def command(self, device, name, argument=None):
        if device == self.cool_device and name == "On":
            self.on_commands.append(device)
            self.off = self.stay_off
            return None
        return super(OffBackend, self).command(device, name, argument)


def config():
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    cfg.setdefault("collision_check", {})["enabled"] = False
    cfg["motors"]["disable_poll_s"] = 0.05
    return modes.apply_mode(cfg)


def manager_on(backend):
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    return engine.ScanManager(gw, config()), gw


def wait(manager, timeout=60):
    end = time.time() + timeout
    while manager.is_busy() and time.time() < end:
        time.sleep(0.05)
    return manager.status()


REGION = [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0,
           "step_time_ms": 10, "n_scans": 1, "position": "All", "deflx_from": -1.0, "deflx_to": 1.0,
           "deflx_step": 1.0}]


def engine_checks():
    cfg = config()
    st = cfg["motors"]["axes"]["S-T"]["device"]
    # ---- 1. DISABLE: waited for, the scan finishes
    for lies in (False, True):
        backend = CoolingBackend(st, 1.5, state_lies=lies)
        manager, gw = manager_on(backend)
        manager.start("motor_scan", {"x_axis": "S-T", "x_from": 0.0, "x_to": 0.4, "x_step": 0.2, "regions": REGION})
        status = wait(manager)
        log = "\n".join(status["log"])
        check("motor DISABLE after each move (%s): the scan waits until it is ready and finishes" % (
            "write refused although the state reads STANDBY" if lies else "state DISABLE read before the write"),
            status["state"] == "finished" and len(manager.points) == 3 and "waiting until it is ready" in log
            and (backend.refused > 0) == lies, (status["state"], status["message"], backend.refused, log[-600:]))
        check("... the points carry the position read back after the move (x_read)",
              all(isinstance(p.get("x_read"), float) for p in manager.points)
              and abs(manager.points[-1]["x_read"] - 0.4) < 1e-6, [p.get("x_read") for p in manager.points])
        check("... 1D scan: every point knows the whole grid of S-T (x_grid = first, step, n)",
              manager.points[0].get("x_grid") == [0.0, 0.2, 3], manager.points[0].get("x_grid"))
        check("... the time left is known during the scan and 0 at the end",
              status.get("eta_s") == 0 and status.get("ends_at"), (status.get("eta_s"), status.get("ends_at")))
    # ---- 1b. a motor that stays DISABLE: stops with a clear message after motors.disable_wait_s
    backend = CoolingBackend(st, 30.0)
    manager, gw = manager_on(backend)
    manager.config["motors"]["disable_wait_s"] = 0.5
    manager.start("motor_scan", {"x_axis": "S-T", "x_from": 0.0, "x_to": 0.2, "x_step": 0.2, "regions": REGION})
    status = wait(manager)
    check("a motor that stays DISABLE longer than motors.disable_wait_s: the scan fails, the message says why",
          status["state"] == "failed" and "stayed DISABLE" in status["message"], status["message"])
    # ---- 1c. a motor that went OFF after cooling (white in ATK): switched ON (its On command) and the scan goes on
    backend = OffBackend(st, 0.3)
    manager, gw = manager_on(backend)
    manager.start("motor_scan", {"x_axis": "S-T", "x_from": 0.0, "x_to": 0.4, "x_step": 0.2, "regions": REGION})
    status = wait(manager)
    log = "\n".join(status["log"])
    check("a motor OFF before a move: the scan sends it On (as in ATK), waits for STANDBY and finishes",
          status["state"] == "finished" and len(manager.points) == 3 and len(backend.on_commands) >= 1
          and "is OFF" in log and "the scan goes on" in log, (status["state"], status["message"],
                                                               backend.on_commands, log[-500:]))
    backend = OffBackend(st, 0.3, stay_off=True)
    manager, gw = manager_on(backend)
    manager.config["motors"]["on_wait_s"] = 0.3
    manager.start("motor_scan", {"x_axis": "S-T", "x_from": 0.0, "x_to": 0.4, "x_step": 0.2, "regions": REGION})
    status = wait(manager)
    check("a motor that stays OFF after On: the scan stops, the message says to check it in ATK",
          status["state"] == "failed" and "stayed OFF" in status["message"], status["message"])
    backend = OffBackend(st, 0.3)
    manager, gw = manager_on(backend)
    manager.config["motors"]["switch_on_when_off"] = False
    manager.start("motor_scan", {"x_axis": "S-T", "x_from": 0.0, "x_to": 0.4, "x_step": 0.2, "regions": REGION})
    status = wait(manager)
    check("switch_on_when_off false: nothing sent, the scan stops and says to switch it ON",
          status["state"] == "failed" and "is OFF" in status["message"] and not backend.on_commands,
          status["message"])
    # ---- 2. Map/Cut: the rough motors not moved; an axis already in place not written
    manager, gw = manager_on(SimBackend(None, snapshot=False))
    axes = manager.config["motors"]["axes"]
    gw.write_attribute(axes["PI X"]["device"], axes["PI X"]["attribute"], 120.0)
    params = {"regions": REGION,
              "positions": [{"rough": False, "S-N": 1.0, "S-Z": 40.0, "S-T": 2.0, "PI X": 120.0, "PI Y": 130.0}]}
    manager.start("map_cut", params, dry_run=False)
    status = wait(manager)
    log = "\n".join(status["log"])
    check("Map/Cut, a position with its switch 'Rough' off: S-N, S-Z, S-T are not moved, PI X already there is not "
          "written, PI Y moves", status["state"] == "finished" and "move S-N" not in log and "NOT moved" in log
          and "PI X is already at 120" in log, (status["message"], log[-800:]))
    scan = manager.scans["map_cut"]
    clean = scan.clean(params, manager.config)
    check("Map/Cut: DeflX -1 .. 1 gives the map view; from = to everywhere: the view single_cut (no map on the left)",
          scan.view_for(clean) == "map" and scan.view_for(scan.clean(dict(params, regions=[
              dict(REGION[0], deflx_from=0.0, deflx_to=0.0)]), manager.config)) == "single_cut")
    # ---- 3. SPEM: the step time from the analyser settings; dwell_s of old parameters still works
    spem = manager.scans["spem"]
    fields = [f["key"] for f in spem.schema(manager.config)["fields"]]
    check("SPEM: no 'Integration time' field any more, a step time (ms) in the analyser settings",
          "dwell_s" not in fields and "step_time_ms" in fields, fields)
    old = spem.clean({"mode": "fine", "x_from": 140, "x_to": 150, "x_step": 10, "y_from": 140, "y_to": 150,
                      "y_step": 10, "dwell_s": 0.02, "fix_energy": 95.0, "n_scans": 2, "step_time_ms": None},
                     manager.config)
    check("SPEM parameters saved before (dwell_s 0.02 s) become a step time of 20 ms",
          abs(old["step_time_ms"] - 20.0) < 1e-9, old.get("step_time_ms"))
    seconds = spem.acquisition_seconds(old, manager.config)
    check("SPEM 2 x 2 points, 20 ms x 2 scans: measuring time 0.16 s", seconds is not None
          and abs(seconds - 0.16) < 1e-9, seconds)
    names = spem.schema(manager.config)["axis_names"]
    check("SPEM names its axes after the motors (rough: S-T / S-Z, fine: PI X / PI Y)",
          names["x"]["map"]["fine"] == "PI X" and names["y"]["map"]["rough"] == "S-Z", names)


def ui_checks():
    from PyQt5.QtWidgets import QApplication
    from ui import scan_page
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = config()
    focus = scans.FocusScan().schema(cfg)
    form = scan_page.ScanForm(focus)
    form.inputs["optic"][1].setCurrentText("Capillary")
    form.inputs["y_axis"][1].setCurrentText("PI X")
    titles = {a: r["title"].text() for a, r in form.axis_rows.items()}
    check("Focus form: one line per motor, named after the motor chosen (CAP S slow, PI X fast)",
          titles["x"].startswith("CAP S") and titles["y"].startswith("PI X")
          and len(form.axis_rows["x"]["edits"]) == 3, titles)
    text = scan_page.settings_text(focus, form.values(), names=form.axis_names())
    check("the Start box names the motors with their from / to / step on one line",
          "CAP S (X, slow axis): from" in text and "PI X (Y, fast axis): from" in text
          and "X (slow) from" not in text, text)
    motor = scans.MotorScan().schema(cfg)
    form = scan_page.ScanForm(motor)
    form.inputs["x_axis"][1].setCurrentText("PI Y")
    check("Motor scan: Y none = a 1D scan, its line is greyed; X named PI Y",
          form.axis_rows["x"]["title"].text().startswith("PI Y")
          and not form.axis_rows["y"]["edits"][0][1].isEnabled(), form.axis_rows["y"]["title"].text())
    scan_page.remember("spem", {"x_from": "1.5"})
    scan_page.remember("focus", {"x_from": "2"})
    check("the parameters of the windows are remembered in a file (between sessions)",
          scan_page.remembered() == {"spem": {"x_from": "1.5"}, "focus": {"x_from": "2"}}, scan_page.remembered())
    check("durations: 3 min 20 s, 1 h 05 min, 45 s", (scan_page.hms(200), scan_page.hms(3900), scan_page.hms(45))
          == ("3 min 20 s", "1 h 05 min", "45 s"))
    check("the line of the point being measured shows the positions read back",
          scan_page.RunPanel.point_text({"x": 150.0, "x_label": "PI X", "x_read": 150.012, "y": 140.0,
                                         "y_label": "PI Y"}) == "PI X 150 (read 150.012),  PI Y 140")
    # ---- "From the last scan": the analyser settings and the ranges of the same motor, into the form only
    old = {"scan": "focus", "parameters": {"x_axis": "CAP S", "y_axis": "PI X", "x_from": "54.1", "x_to": "54.5",
                                           "y_from": "100", "y_to": "200", "lens_mode": "L4Ang0d8",
                                           "pass_energy": "PE050", "n_scans": "3", "_x_axis": "CAP S"}}
    folder = os.path.join(TMP, "last_results")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "20261204_101010_focus.json"), "w") as fh:
        json.dump(old, fh)
    with open(os.path.join(folder, "20261204_111111_spem.json"), "w") as fh:
        json.dump({"scan": "spem", "parameters": {"x_from": "1"}}, fh)
    cands = scan_page.previous_scans("focus", folder)
    params = cands[0]["parameters"] if cands else {}
    check("previous scans: only those of the same kind (focus, not spem) are offered, with a readable line",
          len(cands) == 1 and cands[0]["name"] == "20261204_101010_focus.json" and "CAP S / PI X" in cands[0]["title"]
          and params["x_from"] == "54.1", cands)
    form = scan_page.ScanForm(focus)
    form.inputs["optic"][1].setCurrentText("Capillary")
    form.inputs["y_axis"][1].setCurrentText("PI Y")
    filled, left = form.apply_last_scan(params)
    got = form.values()
    check("From a previous scan: the slow axis (same motor) takes its range, the fast one (PI Y, was PI X) does not",
          got["x_from"] == "54.1" and got["x_to"] == "54.5" and got["y_from"] != "100"
          and got["y_axis"] == "PI Y" and left and "x_from" in filled and "y_from" not in filled, (got, left))
    check("previous scans: no result folder, no candidate", scan_page.previous_scans("focus", os.path.join(TMP, "none"))
          == [])
    # ---- Map/Cut: the sample position of a region offers only the rows that exist
    form = scan_page.ScanForm(scans.MapCutScan().schema(cfg))
    regions = form.tables["regions"][1]
    col = [c["key"] for c in form.tables["regions"][0]["columns"]].index("position")
    items = lambda: [regions.cellWidget(0, col).itemText(i) for i in range(regions.cellWidget(0, col).count())]
    first = items()
    form.add_row("positions", {"rough": False})
    second = items()
    form.remove_last_row("positions")
    check("Map/Cut: 'Sample position' of a region offers All + the rows of 'Sample positions' (1, then 1, 2, then 1)",
          first == ["All", "1"] and second == ["All", "1", "2"] and items() == ["All", "1"], (first, second, items()))
    columns = [c["key"] for c in form.tables["positions"][0]["columns"]]
    check("Map/Cut: the first column of 'Sample positions' is the switch 'Rough' (S-N, S-Z, S-T), not 'On'",
          columns[0] == "rough" and "enabled" not in columns, columns)
    # ---- the scan range around the position now
    centred = centre_check(cfg)
    check("Focus: ZP S read 54.3 -> from 54.1 to 54.5 (+- scan_half_range 0.2), step 0.04",
          centred == ("54.1", "54.5", "0.04"), centred)
    check("the analyser's DeflX now fills the DeflX field (it was empty)", scans.FROM_ANALYSER.get("deflx") == "defl_x")
    piezo_checks(cfg)
    image = analyser_mode_check(cfg)
    check("SPEM: the analyser's acquisition mode (Fixed) does not go into the image field (rough / fine)",
          image in ("rough", "fine"), image)
    # ---- the curve of the beamline alignment: cursor read-out, peaks
    from ui.plot import PlotWidget
    plot = PlotWidget()
    for x, a, b in ((-1000, -2.0e-8, 1.0), (-900, -2.161e-8, 3.0), (-800, -1.0e-8, 2.0)):
        plot.add({"x": x, "x_label": "M1A", "series": {"Diode CX0": a, "Diode C05": b}})
    plot.resize(600, 300)
    text = plot.readout(plot.nearest_x(plot._area().left() + plot._area().width() * 0.52))
    check("M1A plot: the cursor reads every series at the nearest measured point",
          text == "M1A -900   Diode CX0 -2.161e-08   Diode C05 3", text)
    check("M1A plot: max / min of each series and where", plot.peaks()["Diode C05"][:2] == (-900, 3.0)
          and plot.peaks()["Diode CX0"][2:] == (-900, -2.161e-08), plot.peaks())
    viewer_checks()
    del app


def centre_check(cfg):
    """ScanPage.request_centre / _centre on a stand-in page (no beamline): the Focus form, ZP S read 54.3."""
    from ui import scan_page

    class Scope(object):
        released = False

        def watch_attribute(self, device, attribute, callback):
            callback({"ok": True, "value": 54.3})

    class Manager(object):
        config = cfg

    page = type("Page", (), {})()
    page.form = scan_page.ScanForm(scans.FocusScan().schema(cfg))
    page.manager, page.scope = Manager(), Scope()
    page._now, page._watched, page._centre_pending = {}, set(), {}
    for name in ("half_range", "request_centre", "_position", "_centre"):
        setattr(page, name, getattr(scan_page.ScanPage, name).__get__(page))
    page.form.set_field("x_step", "0.2")
    page.request_centre("x", keep_width=False)
    v = page.form.values()
    return v["x_from"], v["x_to"], v["x_step"]


def piezo_checks(cfg):
    """Focus Scan (owner, 2026-12-03): the piezo axis NOT scanned keeps a fixed value (PI X fixed / PI Y fixed in
    Scan limits): the scan sets it before its first point, and "Set PI X / PI Y now..." sets it at once through the
    confirmed set-point write (stand-in page, no beamline)."""
    from ui import scan_page
    focus = scans.FocusScan()
    schema = focus.schema(cfg)
    keys = [f["key"] for f in schema["fields"]]
    check("Focus: fields PI X fixed / PI Y fixed, empty by default (the window fills them with the piezo read)",
          "pix_fixed" in keys and "piy_fixed" in keys
          and [f["default"] for f in schema["fields"] if f["key"] in ("pix_fixed", "piy_fixed")] == [None, None])
    targets = [scans.FocusScan.fixed_piezo({"y_axis": y, "pix_fixed": "120", "piy_fixed": "140"})
               for y in ("PI X", "PI Y", "S-Z")]
    check("Focus: scanning PI X sets PI Y, scanning PI Y sets PI X, scanning S-Z sets both",
          targets == [{"PI Y": 140.0}, {"PI X": 120.0}, {"PI X": 120.0, "PI Y": 140.0}], targets)
    params = focus.clean({"y_axis": "PI X", "y_from": 100, "y_to": 110, "piy_fixed": 140}, cfg)
    try:
        params["x_from"], params["x_to"] = 54.0, 54.2
        focus.check(params, cfg)
        plan = focus.plan_for(params, cfg, {}) if hasattr(focus, "plan_for") else focus.plan(params, cfg, {})
        before = dict(plan.before)
    except Exception as exc:                            # noqa: BLE001
        before = repr(exc)
    check("Focus: the scan itself never moves the piezo (it would leave the point found by the SPEM)", before == {},
          before)

    class Scope(object):
        def __init__(self):
            self.writes = []

        def write(self, parent, device, attribute, value, confirm=None, current=None, unit=""):
            self.writes.append((device, attribute, value, current))
            return True

    class Manager(object):
        config = cfg
        busy = False

        def is_busy(self):
            return self.busy

    class Gateway(object):
        @staticmethod
        def read_attribute(device, attribute):
            return {"value": 150.0}

    page = type("Page", (), {})()
    page.form = scan_page.ScanForm(schema)
    page.manager, page.scope = Manager(), Scope()
    page.ctx = type("Ctx", (), {"gateway": Gateway()})()
    page.set_fixed_piezo = scan_page.ScanPage.set_fixed_piezo.__get__(page)
    page._piezo_now = scan_page.ScanPage._piezo_now.__get__(page)
    page._piezo_now()
    v = page.form.values()
    check("Focus: PI X fixed / PI Y fixed start with the piezo as read (150 here)",
          (v["pix_fixed"], v["piy_fixed"]) == ("150", "150"), (v["pix_fixed"], v["piy_fixed"]))
    page.form.inputs["y_axis"][1].setCurrentText("PI Y")
    page.form.set_field("pix_fixed", "130")
    sent = page.set_fixed_piezo()
    from PyQt5.QtWidgets import QMessageBox
    axis = cfg["motors"]["axes"]["PI X"]
    page.form.set_field("piy_fixed", "99999")             # outside the limits: refused, nothing sent for PI Y
    warning, QMessageBox.warning = QMessageBox.warning, staticmethod(lambda *a, **k: None)
    page.form.inputs["y_axis"][1].setCurrentText("S-Z")
    sent_both = page.set_fixed_piezo()
    QMessageBox.warning = warning
    check("Focus: scanning S-Z, both are set; a value outside the limits is refused, nothing sent for it",
          sent_both == ["PI X"] and len(page.scope.writes) == 2, (sent_both, page.scope.writes))
    page.scope.writes = page.scope.writes[:1]
    page.form.set_field("piy_fixed", "150")
    check("Focus: 'Set PI X / PI Y now...' (fast axis PI Y) writes PI X = 130 through the confirmed set-point write",
          sent == ["PI X"] and page.scope.writes == [(axis["device"], axis["attribute"], 130.0, 150.0)],
          (sent, page.scope.writes))
    page.manager.busy, page.scope.writes = True, []
    from PyQt5.QtWidgets import QMessageBox
    information, QMessageBox.information = QMessageBox.information, staticmethod(lambda *a, **k: None)
    try:
        check("Focus: nothing is set while a scan runs", page.set_fixed_piezo() == [] and not page.scope.writes)
    finally:
        QMessageBox.information = information


def analyser_mode_check(cfg):
    """ScanPage._analyser_value with the analyser's mode 'Fixed' on the SPEM form (stand-in page, no beamline)."""
    from ui import scan_page

    class Manager(object):
        config = cfg

    page = type("Page", (), {})()
    page.form = scan_page.ScanForm(scans.SpemScan().schema(cfg))
    page.manager, page.fill_tables, page._from_analyser = Manager(), False, set()
    for name in ("_analyser_value", "_analyser_text"):
        setattr(page, name, getattr(scan_page.ScanPage, name).__get__(page))
    page._analyser_value("mode", {"ok": True, "value": "Fixed"})
    return page.form.values()["mode"]


def viewer_checks():
    import numpy as np
    from ui.viewer import ViewerWindow
    w = ViewerWindow()
    w.timer.stop()
    w._load_cut = lambda record: np.ones((4, 10), dtype=np.float32) * float(record["x"] + 2)
    w._handle("start", {"view": "map", "title": "Map/Cut", "total": 5})
    w._handle("point", {"x": -1.0, "x_label": "DeflX (deg)", "cut": "c1.npy", "energies": [90.0, 0.5, 10],
                        "angles": [-5.0, 2.5, 4], "x_grid": [-1.0, 0.5, 5], "_done": 1, "_eta_s": 200.0,
                        "_ends_at": "15:00:00"})
    w._draw_map()
    data = w.map.data
    check("viewer map: the image has its final size (5 DeflX values across) from the first cut, the others empty",
          data is not None and data.shape == (4, 5) and np.isfinite(data[:, 0]).all() and np.isnan(data[:, 1:]).all(),
          None if data is None else data.shape)
    check("viewer: the time left is in the progress bar", "3 min 20 s left" in w.progress.format(),
          w.progress.format())
    w._handle("start", {"view": "single_cut", "title": "Map/Cut", "total": 1})
    check("viewer: one cut per region (single_cut): no left panel", w.left_widget.isHidden())
    w._handle("start", {"view": "raster", "title": "SPEM", "total": 4})
    for ix in range(2):
        for iy in range(2):
            w._handle("point", {"ix": ix, "iy": iy, "nx": 2, "ny": 2, "x": 100.0 + 10 * ix, "y": 50.0 + 5 * iy,
                                "x_label": "PI X", "y_label": "PI Y", "x_read": 100.0 + 10 * ix + 0.004,
                                "total": 1.0 + ix + iy})
    w._raster_tick()                                    # the raster is redrawn by a timer (at most ~3 a second)
    text = w.raster.describe(1, 0)
    check("viewer raster: a pixel tells its exact point and the position read back (no interpolated value)",
          not w.left_widget.isHidden() and text.startswith("PI X 110 (read 110.004)   PI Y 50"), text)
    check("viewer raster: a click anywhere in a pixel chooses that point", w.raster.pixel_of(112.0, 51.0) == (1, 0))
    w.close()


def main():
    engine.RESULTS = os.path.join(TMP, "scan_results")
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    gateway_module.ROOT = TMP
    os.makedirs(os.path.join(TMP, "logs"), exist_ok=True)
    try:
        engine_checks()
        ui_checks()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
