#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks of the windows, in simulation, without a screen (QT_QPA_PLATFORM=offscreen):

- every panel opens, and closing it ends ALL its readings (poller subscriptions,
  read-only listeners) - "read only while the window is open";
- closing a parent window closes its child windows;
- opening and closing every panel many times does not grow the memory;
- trend: two axes, unit rule, config file round trip, CSV data;
- Data acquisition: ten push buttons (Analyser page first), one window each, dry runs of the
  five scans and of a scan list, and a real (simulated) beamline alignment.

    python tests/test_ui_panels.py            add --shots to write ANTARES-srv docs/python_control/screenshots/*.png
"""
import gc
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"          # the tests use the invented values, not data/sim_snapshot.json
# the parameters remembered by the scan windows: a file of this test, never the user's ~/.antares_scan_parameters.json
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(tempfile.mkdtemp(prefix="antares_params_"), "p.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtCore import QEvent, Qt                                    # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QWidget  # noqa: E402

from acquisition.engine import ScanManager                               # noqa: E402
from config import settings as settings_module                           # noqa: E402
from tango_access import gateway as gateway_module, interlock            # noqa: E402
from tango_access.poller import Poller                                   # noqa: E402
from ui import app as app_module                                         # noqa: E402
from widgets import style                                                # noqa: E402

CHECKS = []
SHOTS = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "docs", "python_control", "screenshots") \
    if "--shots" in sys.argv else None      # ANTARES-srv docs/python_control/screenshots


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def rss_mb():
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6
    except (OSError, ValueError):
        return 0.0


def main():
    tmp = tempfile.mkdtemp(prefix="antares_ui_test_")
    os.makedirs(os.path.join(tmp, "logs"))
    gateway_module.ROOT = tmp
    interlock.STATE_FILE = os.path.join(tmp, "state.json")
    from acquisition import engine as engine_module      # the scans of this test never touch the real
    engine_module.RESULTS = os.path.join(tmp, "scan_results")    # scan_results/ (live file of the viewer)
    engine_module.LIVE_DIR = os.path.join(engine_module.RESULTS, "_live")
    real_live = os.path.join(ROOT, "scan_results", "_live", "live.jsonl")
    real_before = os.path.getmtime(real_live) if os.path.exists(real_live) else None
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)       # no box can wait for an answer
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
    settings = settings_module.load(["--simulate"])
    settings.update(confirm_on_close=False, api_enabled=False, read_only=False, allow_unlock_in_ui=True,
                    ui_layout="windows")        # the windows layout; the tab layout: tests/test_tab_layout.py
    app = QApplication([])
    app.setStyleSheet(style.SHEET)
    data = app_module._load_data()
    gw = gateway_module.make_gateway(settings, data)
    gw.interlock.state_file = interlock.STATE_FILE
    gw.interlock._selection = {"undulator": "HU60"}
    poller = Poller(gw, 0.25, 8, 20, 1)
    scans = ScanManager(gw)
    ctx = app_module.AppContext(settings, data, gw, poller, scans)
    import ui.trend_chooser as trend_chooser_module      # the Trend's "what to read?" window (tested in
    trend_chooser_module.choose = lambda parent=None: ("empty", None)   # tests/test_trend_library.py): "Empty trend"
    ctx.bind_viewer = False                              # the tests do not start the Data viewer program
    ctx.staff_ok = True
    from ui.windows import MainPanel

    def pump(seconds=0.5):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)   # app.exec_() does this by itself
            time.sleep(0.01)

    def shot(window, name):
        if SHOTS:                                   # the window at the size it opens with (fit to its page)
            pump(0.4)
            window.grab().save(os.path.join(SHOTS, name + ".png"))

    ctx.main = main_panel = MainPanel(ctx)
    main_panel.resize(1400, 760)
    main_panel.show()
    pump(0.6)
    base = poller.counts()
    base_listeners = len(gw._listeners)
    check("main panel reads only the valves of its beamline map", 0 < base[0] <= 12, base)
    shot(main_panel, "01_main_panel")

    # ---- every panel: opens, reads, releases ---------------------------------
    number = 2
    for panel in ctx.layout["panels"]:
        window = ctx.open_panel(panel["id"], main_panel)
        pump(0.7)
        opened = poller.counts()
        shot(window, "%02d_%s" % (number, panel["id"]))
        number += 1
        window.close()
        pump(0.15)
        check("panel %-9s opens (%3d values read) and releases everything when closed" % (
            panel["id"], opened[0] - base[0]), poller.counts() == base and len(gw._listeners) == base_listeners
            and not ctx.windows and (opened[0] > base[0] or panel["kind"] in ("trend", "homing")),
            (opened, poller.counts(), len(gw._listeners), base_listeners))

    chamber = ctx.open_panel("chamber", main_panel)
    pump(0.3)
    from PyQt5.QtWidgets import QPushButton
    button = next((b for b in chamber.header.findChildren(QPushButton) if b.text() == "Stage schematic"), None)
    check("Main Chamber Positions: no 'Stage schematic' button any more (removed 2026-12-01; the stage model "
          "stays for the anti-collision check of the scans)", button is None, button)
    shot(chamber, "06_chamber")
    chamber.close()
    pump(0.15)

    homing = ctx.open_panel("homing", main_panel)
    from PyQt5.QtWidgets import QPushButton
    next(b for b in homing.page.findChildren(QPushButton) if b.text() == "PREVAC manipulator").click()
    pump(0.5)
    check("homing: a push button opens the procedure in its own window", len(homing.child_windows) == 1
          and poller.counts()[0] > base[0])
    shot(homing.child_windows[0], "09b_homing_prevac")
    texts = [b.text() for b in homing.child_windows[0].page.findChildren(QPushButton)]
    check("homing PREVAC: one-key 'Start homing' and its 'Edit' (follows the written procedure)",
          texts.count("Start homing") == 1 and "Edit" in texts, texts)
    next(b for b in homing.page.findChildren(QPushButton) if b.text() == "Wolter M3 M4").click()
    pump(0.5)
    texts = [b.text() for w in homing.child_windows for b in w.page.findChildren(QPushButton)]
    check("homing: Wolter (no written procedure) has no one-key homing (PREVAC's window still has its one)",
          texts.count("Start homing") == 1, texts)
    homing.close()
    pump(0.15)
    chamber = ctx.open_panel("chamber", main_panel)
    pump(0.3)
    from ui.panels import PresetPanel
    presets = chamber.page.findChildren(PresetPanel)
    texts = [b.text() for p in presets for b in p.findChildren(QPushButton)]
    check("Main Chamber Positions: one preset panel, 'Go To Remove Sample' with Go and Edit",
          len(presets) == 1 and texts.count("Go") == 1 and texts.count("Edit") == 1, texts)
    chamber.close()
    pump(0.15)

    # ---- 2026-11-12 requests -----------------------------------------------------------
    from widgets.controls import SetEntry
    from widgets.controls import AtkButton, CommandButton as _Cmd
    from widgets.indicators import ValueField as _VF
    for pid in ("vacuum", "source"):
        w = ctx.open_panel(pid, main_panel)
        pump(0.3)
        check("%s window has no STOP ALL MOTORS / CLOSE FRONT END" % pid,
              w.header.stop_all.isHidden() and w.header.front_end.isHidden())
        if pid == "vacuum":
            heights = {b.height() for b in w.page.boxes}
            check("vacuum: every chamber box has the same height", len(heights) == 1, heights)
            ch = w.open_chamber("C02")
            pump(0.3)
            check("vacuum chamber window has no emergency buttons", ch.header.stop_all.isHidden())
        w.close()
        pump(0.1)
    ch = main_panel.open_chamber("C04")                 # from the beamline map
    pump(0.3)
    check("beamline map > chamber window has no emergency buttons", ch.header.stop_all.isHidden())
    ch.close()
    pump(0.1)
    check("the Source panel is called Undulator",
          next(p for p in ctx.layout["panels"] if p["id"] == "source")["title"] == "Undulator")
    inits = []
    for pid in ("optics", "chamber", "prep", "source"):
        w = ctx.open_panel(pid, main_panel)
        pump(0.3)
        inits += ["%s:%s" % (pid, b.device) for b in w.page.findChildren(_Cmd) if b.command["name"].lower() == "init"]
        if pid in ("optics", "chamber", "source"):
            far = []
            for atk_button in w.page.findChildren(AtkButton):
                row = atk_button.parentWidget()
                left = [c for c in row.findChildren(QWidget) if c.isVisible() and c is not atk_button
                        and abs(c.mapTo(w, c.rect().center()).y() - atk_button.mapTo(w, atk_button.rect().center()).y()) < 6
                        and c.mapTo(w, c.rect().topRight()).x() < atk_button.mapTo(w, atk_button.rect().topLeft()).x()]
                gap = atk_button.mapTo(w, atk_button.rect().topLeft()).x() - max(
                    [c.mapTo(w, c.rect().topRight()).x() for c in left] or [0])
                if gap > 260:
                    far.append((atk_button.device, gap))
            check("%s: every ATK button sits next to the other controls of its line" % pid, not far, far[:3])
        if pid == "chamber":
            fields = {f.attribute: f for f in w.page.findChildren(_VF) if f.device == "i12-m-cx1/ex/pi"}
            sets = {e.field.attribute for e in w.page.findChildren(SetEntry) if e.field.device == "i12-m-cx1/ex/pi"}
            check("piezo stage: X/Y/Z with Set, no Xmao/Ymao/Zmao",
                  {"X", "Y", "Z"} <= set(fields) and not {"Xmao", "Ymao", "Zmao"} & set(fields)
                  and sets == {"X", "Y", "Z"}, (sorted(fields), sets))
        if pid in ("optics", "chamber", "source"):
            widths = {f.width() for f in w.page.findChildren(_VF) if f.isVisible()}
            aligned = all(f.alignment() & Qt.AlignRight for f in w.page.findChildren(_VF))
            check("%s: every read value box has the same width and is right-aligned" % pid,
                  len(widths) == 1 and aligned, widths)
        w.close()
        pump(0.1)
    check("no Init button outside Homing", not inits, inits[:5])
    homing = ctx.open_panel("homing", main_panel)
    pump(0.2)
    next(b for b in homing.page.findChildren(QPushButton) if b.text() == "PREVAC manipulator")
    from config import layout as _layout
    hp = _layout.panel_by_id(ctx.layout, "homing")
    check("Homing keeps Init", any(c["name"] == "Init" for g in _layout.walk(hp["groups"]) for e in g["devices"]
                                   for c in e["commands"]))
    homing.close()
    pump(0.1)
    titles = [b.parentWidget().findChildren(QLabel)[0].text() for b in main_panel.findChildren(QPushButton)
              if b.text() in ("Open", "Start") and b.parentWidget().objectName() == "card"]
    check("main panel: no Data acquisition card (opened from the Beamtime Assistant only); Jive and Astor last",
          "Data acquisition" not in titles and titles[-2:] == ["Jive", "Astor"], titles)

    # ---- set-points: read-only value + input field with Go (the typed value stays) -----
    from widgets.controls import SetEntry
    from widgets.indicators import ValueField
    prep = ctx.open_panel("prep", main_panel)
    pump(0.6)
    entries = prep.page.findChildren(SetEntry)
    entry = next(e for e in entries if e.field.device.endswith("prevac_mt_x"))
    entry.edit.setText("1.25")
    entry.send()                                    # the confirmation box is answered Yes by the test
    pump(0.6)
    check("motor position: read-only value and a separate input + Go (%d in the prep panel)" % len(entries),
          len(entries) == 4 and isinstance(entry.field, ValueField) and entry.button.text() == "Go"
          and gw.read_attribute("i12-m-cx1/prep/prevac_mt_x", "position")["value"] == 1.25)
    check("the value sent stays in the input field (the last value asked for)",
          entry.edit.text() == "1.25" and "Last value sent: 1.25" in entry.edit.toolTip())
    prep.close()
    pump(0.15)

    # ---- child windows close with their parent ----------------------------------
    vacuum = ctx.open_panel("vacuum", main_panel)
    chamber = vacuum.open_chamber("CX1")
    pump(0.5)
    shot(chamber, "10_vacuum_chamber_cx1")
    check("vacuum chamber window is a child of the vacuum panel", chamber in vacuum.child_windows
          and poller.counts()[0] > base[0])
    optics = ctx.open_panel("optics", main_panel)
    from config import layout as layout_config
    cooling = layout_config.find(layout_config.panel_by_id(ctx.layout, "optics")["groups"], "optics/m1/m1_cooling")
    check("M1 cooling is a push button (own window), not drawn in the panel", cooling["popup"])
    from ui.pages import GroupBox
    m1 = next(b for b in optics.page.findChildren(GroupBox) if b.group["id"] == "m1")
    before = poller.counts()[0]
    m1._popup(cooling)
    pump(0.5)
    check("M1 cooling is read only once its window is open", poller.counts()[0] > before and len(optics.child_windows) == 1)
    shot(optics.child_windows[0], "11_m1_cooling")
    vacuum.close()
    optics.close()
    pump(0.2)
    check("closing a panel closes its child windows and their readings", poller.counts() == base and not ctx.windows,
          (poller.counts(), list(ctx.windows)))
    from ui.vacuum import ValveDialog
    valve = next(e for e in data["equipment"].values() if e["device"].lower() == "i12-m-c02/vi/vs.2")
    dialog = ValveDialog(valve, ctx, main_panel)
    dialog.show()
    pump(0.4)
    if SHOTS:
        dialog.grab().save(os.path.join(SHOTS, "12_valve_dialog.png"))
    from widgets.controls import CommandButton
    names = [b.command["name"] for b in dialog.findChildren(CommandButton)]
    check("click on a valve: window with Open and Close", names == ["Open", "Close"], names)
    dialog.done(0)
    pump(0.1)

    # ---- staff mode: Homing, Jive and Astor only when "Staff mode" is ticked -----------------------------
    staff = [main_panel.buttons[k].parentWidget() for k in ("homing", "motor_limits", "jive", "astor")]
    hidden_before = not any(card.isVisible() for card in staff)
    main_panel.header.staff.click()                       # ctx.staff_ok: the staff question was answered
    pump(0.1)
    shown = all(card.isVisible() for card in staff) and ctx.staff_mode
    main_panel.header.staff.click()
    pump(0.1)
    check("Staff mode (the header's check box, no read-only switch any more): Homing, Jive, Astor shown only then; "
          "control enabled by default", hidden_before and shown and not any(card.isVisible() for card in staff)
          and not ctx.staff_mode and not hasattr(main_panel.header, "lock") and not gw.read_only)
    # ---- Motor limits (staff only): typed by hand, off by default; on, a write outside is refused ------------
    from config import motor_limits
    os.environ["ANTARES_MOTOR_LIMITS_FILE"] = os.path.join(tmp, "motor_limits.json")
    defaults = motor_limits.load()
    limits_window = ctx.open_motor_limits(main_panel)
    pump(0.2)
    from ui.motor_limits import MotorLimitsPage
    page = limits_window.findChildren(MotorLimitsPage)[0]
    st_device = engine_module.load_config()["motors"]["axes"]["S-T"]["device"]
    st = motor_limits.key(st_device, "position")
    m1 = "i12-m-c02/op/mir1-mt_rz.1/position"                 # beamline optics: M1 (A+B+C)
    off_ok = (not defaults["enabled"] and defaults["limits"][st]["min"] == -7.0
              and motor_limits.refusal(st_device, "position", 50.0) is None and not page.enabled.isChecked()
              and page.fields[st][0].text() == "-7" and page.fields[m1][1].text() == "90000"
              and len(page.fields) >= 40)
    page.enabled.setChecked(True)
    page.fields[st][0].setText("-3")
    page.fields[st][1].setText("3")
    page.save()
    from widgets.base import Scope
    sent = []
    real_write = gw.write_attribute
    gw.write_attribute = lambda *a: sent.append(a)
    probe = Scope(gw, poller, main_panel, main_panel)
    refused = probe.write(main_panel, st_device, "position", 4.0) is False
    probe.release()
    gw.write_attribute = real_write
    refused = refused and not sent and motor_limits.refusal("i12-m-c02/op/mir1-mt_rz.1", "position", 95000) \
        and motor_limits.refusal("i12-m-c02/op/mir1-mt_rz.1", "position", 1000) is None
    scan_limits = engine_module.load_config()["motors"]["axes"]["S-T"]["limits"]
    page.enabled.setChecked(False)
    page.save()
    check("Motor limits (staff only): every value typed in the panels (beamline optics included: M1 -55000 .. 90000), "
          "defaults written (S-T -7 .. 7), off by default; on, S-T = 4 typed in a panel is refused (nothing sent), "
          "M1 = 95000 too, and Data acquisition's form limits are -3 .. 3; off again, nothing refused", off_ok and refused
          and scan_limits == [-3.0, 3.0] and motor_limits.refusal(st_device, "position", 4.0) is None
          and any(l.text() == "staff only · off" for l in main_panel.buttons["motor_limits"].parentWidget()
                  .findChildren(QLabel)))
    limits_window.close()
    pump(0.1)
    check("settings: write by default; --read-only still locks", settings_module.DEFAULTS["read_only"] is False
          and settings_module.load(["--simulate", "--read-only"])["read_only"] is True)

    # ---- pressure colours ----------------------------------------------------------
    from config import vacuum as vacuum_config
    check("pressure colours as COOX (mode coox, default): green VALID, orange ALARM / WARNING (also a pressure below "
          "min_alarm), grey no value; the tooltip names the alarm limits of Tango", vacuum_config.mode() == "coox" and [
        vacuum_config.level(1e-5, "x/y/z", "Ion pump"), vacuum_config.level(2e-9, "x/y/z", "Ion pump", "ALARM"),
        vacuum_config.level(1e-10, "x/y/z", "Ion pump", "WARNING"), vacuum_config.level(float("nan"), "x/y/z"),
        vacuum_config.level(None, "x/y/z")] == ["good", "alarm", "alarm", "unknown", "unknown"]
          and "5.0e-09 .. 3.0e-08" in vacuum_config.describe("x/y/z", "", {"min_alarm": 5e-9, "max_alarm": 3e-8})
          and "always green" in vacuum_config.describe("x/y/z", "", {}))
    vacuum_config.load()["mode"] = "limits"                 # the limits of the file (green / yellow / red)
    try:
        check("pressure colours, mode limits: good / warning / bad, alarm quality wins", [
            vacuum_config.level(1e-10, "x/y/z", "Ion pump"), vacuum_config.level(5e-8, "x/y/z", "Ion pump"),
            vacuum_config.level(1e-5, "x/y/z", "Ion pump"), vacuum_config.level(1e-10, "x/y/z", "Ion pump", "ALARM"),
            vacuum_config.level(None, "x/y/z")] == ["good", "warning", "bad", "bad", "unknown"])
    finally:
        vacuum_config.load()["mode"] = "coox"

    # ---- memory: open and close every panel several times ----------------------------
    def cycle():
        for panel in ctx.layout["panels"]:
            window = ctx.open_panel(panel["id"], main_panel)
            pump(0.05)
            window.close()
        pump(0.1)
        gc.collect()

    for _ in range(3):
        cycle()
    widgets_before, memory_before = len(app.allWidgets()), rss_mb()
    for _ in range(12):
        cycle()
    widgets_after, memory_after = len(app.allWidgets()), rss_mb()
    check("12 x (open + close every panel): no widget left behind (%d -> %d)" % (widgets_before, widgets_after),
          widgets_after <= widgets_before + 5, (widgets_before, widgets_after))
    check("12 x (open + close every panel): memory %.0f MB -> %.0f MB" % (memory_before, memory_after),
          memory_after - memory_before < 12.0, (memory_before, memory_after))
    check("readings back to the main panel only", poller.counts() == base and len(gw._listeners) == base_listeners)

    # ---- trend ---------------------------------------------------------------------
    trend = ctx.open_panel("trend", main_panel)
    trend2 = ctx.open_panel("trend", main_panel)
    check("several trend windows can be open", trend is not trend2 and len(ctx.windows) == 2)
    check("no emergency buttons where no motor can move (trend); they are in the motor panels",
          trend.header.stop_all.isHidden() and trend.header.front_end.isHidden()
          and not main_panel.header.stop_all.isHidden())
    trend2.close()
    pressure = trend.add_curve("i12-m-cx1/vi/jba.2", "pressure", "y2", "Main chamber")
    temperature = trend.add_curve("i12-m-cx1/ex/tc.2", "temperature", "y1", "Sample T")
    check("temperature on Y1, pressure on Y2", pressure is not None and temperature is not None
          and (trend.axes["y1"]["unit"], trend.axes["y2"]["unit"]) == ("degC", "mbar"), trend.axes)
    check("another unit is refused on an axis", trend.add_curve("i12-m-c02/vi/pi.2", "pressure", "y1") is None
          and trend.add_curve("i12-m-c02/vi/pi.2", "pressure", "y2", "C02") is not None)
    trend.axes["y2"]["log"] = True
    trend.interval.setValue(0.2)
    trend.toggle()
    pump(1.5)
    trend.toggle()
    points = [len(c.times) for c in trend.curves]
    check("three curves recorded at the chosen interval", min(points) >= 4, points)
    shot(trend, "13_trend")
    config_file, data_file = os.path.join(tmp, "trend.json"), os.path.join(tmp, "trend.csv")
    trend.curves[0].color, trend.curves[0].width = "#ff00ff", 3.5
    trend._save(config_file)
    trend.write_data(data_file)
    with open(data_file) as fh:
        lines = fh.read().splitlines()
    check("data file: header with the settings, one line per sample", lines[1].startswith("# config:")
          and len(lines) >= 3 + min(points) and lines[2].count(",") == 4, lines[:3])
    trend.close()
    trend = ctx.open_panel("trend", main_panel)
    trend._load(config_file)
    check("config file brings back curves, axes, colours, widths and interval",
          [(c.device, c.axis, c.color, c.width) for c in trend.curves][0] == ("i12-m-cx1/vi/jba.2", "y2", "#ff00ff", 3.5)
          and len(trend.curves) == 3 and trend.axes["y2"]["log"] and abs(trend.interval.value() - 0.2) < 1e-9)

    # ---- the ATK Trend (runtime/atk_trend.py): the trend on Tango -----------------------
    from runtime import atk, atk_trend
    text = atk_trend.settings_text([c.to_dict() for c in trend.curves], trend.interval.value(), trend.axes, "t")
    check("ATK settings: the curves, their axis (Y2 = 3), colour, width, the interval and the log axis",
          "dv_number:3" in text and "dv0_name:'i12-m-cx1/vi/jba.2/pressure'" in text and "dv0_selected:3" in text
          and "dv0_linecolor:255,0,255" in text and "dv0_linewidth:4" in text and "dv1_selected:2" in text
          and "refresh_time:200" in text and "y2scale:1" in text and "y1scale:0" in text, text)
    fake_root = os.path.join(tmp, "TangoRoot")
    os.makedirs(os.path.join(fake_root, "bin", "linux"))
    script = os.path.join(fake_root, "bin", "linux", "atktrend")
    with open(script, "w") as fh:
        fh.write("#!/bin/sh\n")
    os.chmod(script, 0o755)
    check("ATK Trend command: TangoRoot's bin/linux/atktrend on Linux, else java with the Trend class",
          atk_trend.command_line(fake_root, "f.txt") == [script, "f.txt"] if sys.platform != "win32"
          else atk_trend.command_line(fake_root, "f.txt")[-2:] == [atk_trend.CLASS, "f.txt"])
    check("simulation: the Trend card opens this program's trend window",
          ctx._open_atk_trend(main_panel) is None and not trend.atk_button.isEnabled())
    trend.close()
    started, upstream_start = [], atk_trend.start
    ctx.gateway.backend.name = "tango"                  # as on the beamline (nothing reaches a real device)
    import ui.trend_chooser as trend_chooser           # the "what to read?" window (tests/test_trend_library.py):
    upstream_choose = trend_chooser.choose              # answered "Empty trend" here, as the Trend opened before
    trend_chooser.choose = lambda parent=None: ("empty", None)
    try:
        atk_trend.start = lambda gw, st, f=None, wait_s=2.0: started.append(f) or "ATK Trend started"
        before = len(ctx.windows)
        check("Tango: the Trend card starts the ATK Trend, no Python window",
              ctx.open_panel("trend", main_panel) is None and started == [None] and len(ctx.windows) == before)

        def refused(gw, st, f=None, wait_s=2.0):
            raise atk.AtkError("no Java")
        atk_trend.start = refused
        fallback = ctx.open_panel("trend", main_panel)
        check("Tango, ATK Trend not available: this program's trend window instead",
              fallback is not None and "ATK Trend not available" in fallback.statusBar().currentMessage())
        fallback.close()
    finally:
        atk_trend.start = upstream_start
        trend_chooser.choose = upstream_choose
        del ctx.gateway.backend.name
    pump(0.2)
    check("a closed trend stops its reader thread", trend.sampler._stop.is_set())

    # ---- emergency buttons in the title bar ---------------------------------------------
    results = []
    ctx.emergency.listen(results.append)
    ctx.bridge.emergency.disconnect()                    # no result box in the tests (the signal is bound
    ctx.bridge.emergency.connect(lambda result: None)    # to the method at start-up: replacing it is not enough)
    main_panel.header.front_end.click()
    main_panel.header.stop_all.click()
    for _ in range(40):
        pump(0.1)
        if len(results) >= 2:
            break
    check("title bar: CLOSE FRONT END and STOP ALL MOTORS are sent", len(results) == 2 and all(r["ok"] for r in results),
          [(r["kind"], r["failed"]) for r in results])
    main_panel.force_close = True
    main_panel.close()
    pump(0.2)
    check("closing the main panel ends every reading", poller.counts() == (0, 0, 0) and not gw._listeners,
          (poller.counts(), len(gw._listeners)))

    # ---- Data acquisition (normally its own process) ---------------------------------------
    from ui.acquisition import AcquisitionWindow
    closed = scans.config.get("energy_dependent_scans")
    scans.config["energy_dependent_scans"] = {"message": "Waiting for calibration", "reason": "x"}   # no optic open
    grey = AcquisitionWindow(ctx)
    button = grey.buttons["photon_energy"]
    grey.open_key("photon_energy")
    check("Photon Energy Scan card greyed 'Waiting for calibration' when no optic is open, does not open",
          not button.isEnabled() and button.text() == "Waiting for calibration"
          and "acq:photon_energy" not in ctx.windows and "calibration" in grey.statusBar().currentMessage(),
          (button.isEnabled(), button.text()))
    scans.config["energy_dependent_scans"] = closed
    opened = AcquisitionWindow(ctx)
    check("Photon Energy Scan card open as delivered (Capillary and macro mirror calibrated)",
          opened.buttons["photon_energy"].isEnabled())
    opened.close()
    grey.close()
    pump(0.2)
    scans.config["energy_dependent_scans"] = {"available": True}    # the rest: the windows as once calibrated
    acq = AcquisitionWindow(ctx)
    acq.show()
    pump(0.5)
    titles = [acq.titles_by_key[k] for k in acq.keys]
    check("windows in order: Analyser, SPEM, Focus, Map/Cut, Photon energy, Scan sequence, Beamline alignment "
          "(then the Data viewer), Data format; Motor scan, SigRay and Beamline scan (staff); Data storage (no card) last", titles == [
              "Analyser (GenAcqTE.vi)", "SPEM", "Focus Scan", "Map/Cut Scan", "Photon Energy Scan",
              "Scan sequence (combine scans)", "Beamline Alignment", "Data format", "Motor scan",
              "SigRay vs MCP (capillary alignment)", "Beamline scan (staff)", "Data storage"], titles)
    order = [e[0] for e in acq.entries]
    check("no Data storage card (set in the Beamtime Assistant); the Data viewer card before the staff cards; "
          "started alone, the data line has 'Connect the data ...'",
          "@viewer" in acq.buttons and "@viewer" not in acq.keys and "@recording" not in acq.cards
          and "@recording" not in order and order.index("@viewer") < order.index("motor_scan")
          and acq.data_button.text().startswith("Connect the data"), order)
    staff_cards = [acq.cards[k] for k in ("motor_scan", "sigray_mcp", "beamline_scan")]
    hidden_before = not any(c.isVisible() for c in staff_cards)
    acq.header.staff.click()                            # ctx.staff_ok: the staff question was answered
    pump(0.1)
    shown = all(c.isVisible() for c in staff_cards)
    acq.header.staff.click()
    pump(0.1)
    check("Motor scan, SigRay vs MCP and Beamline scan: shown only in staff mode", hidden_before and shown
          and not any(c.isVisible() for c in staff_cards))
    from config import current_optics as co
    check("'Current optics' as the Beamtime Assistant's: Zone plate + OSA / Capillary / Macro mirror; Zone plate when "
          "never set; the scan setup normal", [acq.setup.itemText(i) for i in range(acq.setup.count())]
          == [co.TITLES[n] for n in co.OPTICS] and acq.setup.currentData() == co.ZONE_PLATE and scans.setup == "normal")
    acq.setup.setCurrentIndex(acq.setup.findData(co.MACRO_MIRROR))
    acq._setup_chosen(acq.setup.currentIndex())
    macro = scans.setup == "beam_no_optic" and co.read() == co.MACRO_MIRROR and "parked" in acq.setup_note.text()
    acq.setup.setCurrentIndex(acq.setup.findData(co.ZONE_PLATE))
    acq._setup_chosen(acq.setup.currentIndex())
    check("an optic chosen: written for every program, the scan setup follows (Macro mirror -> beam, no optic)",
          macro and scans.setup == "normal" and co.read() == co.ZONE_PLATE)
    scans.set_setup("no_beam_no_optic")                 # --setup no_beam_no_optic (the server scan tests)
    acq.follow_optic()
    test_on = scans.no_beam() and "TEST SETUP" in acq.setup_note.text()
    acq._setup_chosen(acq.setup.currentIndex())
    check("the test setup without beam (from the start) is shown, and left by choosing an optic",
          test_on and scans.setup == "normal")
    os.remove(co.path())                                # the optic of the other tests stays unset
    parsed = settings_module.load(["--simulate", "--module", "acquisition", "--open", "spem", "--setup",
                                   "no_beam_no_optic"])
    opened_spem = acq.open_start("sequence") is not None and "acq:@custom" in ctx.windows
    unknown = acq.open_start("nothing") is None and "unknown window" in acq.statusBar().currentMessage()
    for key in [k for k in list(ctx.windows) if k.startswith("acq:")]:
        ctx.windows[key].close()
    pump(0.2)
    check("--open <window> / --setup (the scan tests of the servers): parsed, the window opened, unknown refused",
          parsed["open"] == "spem" and parsed["setup"] == "no_beam_no_optic" and opened_spem and unknown)
    check("the launcher reads nothing by itself", poller.counts()[0] == 0 and not ctx.windows, poller.counts())
    if SHOTS:
        acq.grab().save(os.path.join(SHOTS, "20_acquisition.png"))
    for index, key in enumerate(acq.keys):
        (acq.data_button if key == "@recording" else acq.buttons[key]).click()
        pump(0.5)
        window = ctx.windows["acq:" + key]
        reading = poller.counts()[0]
        if SHOTS:
            pump(0.2)
            window.grab().save(os.path.join(SHOTS, "2%d_acquisition_%s.png" % (index + 1, key.strip("@"))))
        window.close()
        pump(0.15)
        check("window %-22s opens from its button, reads %2d values, releases them when closed" % (
            key.strip("@"), reading), window in [] or (poller.counts()[0] == 0 and "acq:" + key not in ctx.windows
                                                       and (reading > 0 or key == "@custom"
                                                            or (key in ("@recording", "sigray_mcp", "@format") and reading == 0))),
              (reading, poller.counts()))       # Data storage: nothing of Tango read until the SOLEIL part is asked;
    #                                             SigRay: its only reading was the RecordingManager's file name;
    #                                             Data format: reads only when "Read now" is pressed
    spem_page = acq.ensure_page("spem")
    spem_page.form.set_field("x_from", "-3")
    ctx.windows["acq:spem"].close()
    pump(0.1)
    check("the parameters of a closed scan window come back when it is reopened",
          acq.ensure_page("spem").values()["x_from"] == "-3")

    def run_and_wait(start, timeout=40):
        start()
        end = time.time() + timeout
        while scans.is_busy() and time.time() < end:
            pump(0.05)
        pump(0.1)
        return scans.status()

    # the simulated stage starts at random positions: the anti-collision check (tested with fixed positions in
    # test_acquisition_modes.py) would refuse the default SPEM range on some of them; here only the windows count
    scans.config.setdefault("collision_check", {})["enabled"] = False
    for scan_id in ("map_cut", "photon_energy", "spem", "focus"):
        page = acq.ensure_page(scan_id)
        pump(0.1)
        status = run_and_wait(lambda: scans.start(scan_id, page.values(), dry_run=True))
        check("dry run of %s" % scan_id, status["state"] == "finished" and "nothing sent" in status["message"], status["message"])
    spem = acq.ensure_page("spem")
    spem.form.inputs["mode"][1].setCurrentText("fine")
    values = spem.values()
    check("SPEM fine image: the ranges become the limits of PI X / PI Y (0 .. 300)",
          (values["x_from"], values["x_to"], values["y_from"], values["y_to"]) == ("0", "300", "0", "300"), values)
    status = run_and_wait(lambda: scans.start("spem", dict(values, x_step=150, y_step=150), dry_run=True))
    log = [l for l in status["log"] if "move" in l]
    check("SPEM fine image: X = PI X (slow), Y = PI Y (fast)", "PI X" in log[0] and "PI Y" in log[1]
          and "PI Y" in log[2], log[:3])
    spem.form.inputs["mode"][1].setCurrentText("rough")
    values = spem.values()
    check("SPEM rough image: the ranges become the limits of S-T (-7 .. 7) and S-Z (34 .. 46)",
          (values["x_from"], values["x_to"], values["y_from"], values["y_to"]) == ("-7", "7", "34", "46"), values)
    status = run_and_wait(lambda: scans.start("spem", dict(values, x_step=7, y_step=6), dry_run=True))
    log = [l for l in status["log"] if "move" in l]
    check("SPEM rough image: PI X and PI Y first go to 150", "PI X to 150" in log[0] and "PI Y to 150" in log[1],
          log[:2])
    check("SPEM: X is the slow axis (moved once per line), Y the fast one", "S-T" in log[2] and "S-Z" in log[3]
          and "S-Z" in log[4], log[2:5])
    try:
        scans.start("spem", dict(values, x_to=7.5), dry_run=True)
        refused = ""
    except Exception as exc:
        refused = str(exc)
    check("SPEM: a range outside the motor limits is refused", "outside the limits" in refused, refused)
    map_page = acq.ensure_page("map_cut")
    table = map_page.form.tables["regions"][1]
    columns = [c["key"] for c in map_page.form.tables["regions"][0]["columns"]]
    mode = table.cellWidget(0, columns.index("mode"))
    mode.setCurrentText("Swept")
    grey_fixed = not (table.item(0, columns.index("fix_energy")).flags() & Qt.ItemIsEnabled)
    white_swept = bool(table.item(0, columns.index("low_energy")).flags() & Qt.ItemIsEditable)
    mode.setCurrentText("Fixed")
    grey_swept = not (table.item(0, columns.index("low_energy")).flags() & Qt.ItemIsEnabled)
    check("Map/Cut: the cells the mode does not use are grey and locked; modes are Fixed and Swept only",
          grey_fixed and white_swept and grey_swept and [mode.itemText(i) for i in range(mode.count())] ==
          ["Fixed", "Swept"])
    check("Map/Cut: lens mode is a drop-down with the five lens modes, default L4Ang0d8",
          table.cellWidget(0, columns.index("lens_mode")).currentText() == "L4Ang0d8"
          and table.cellWidget(0, columns.index("lens_mode")).count() == 5)
    from widgets.controls import SetEntry as _SetEntry
    strips = []                                         # each checked while its window is open (one at a time)
    for key in ("map_cut", "photon_energy", "spem", "focus"):
        strip = acq.ensure_page(key).analyser_panel
        strips.append(strip is not None and not strip.findChildren(_SetEntry))
    check("every analyser scan window starts with the same read-only analyser line (no Set: on the Analyser page)",
          all(strips) and acq.ensure_page("beamline_alignment").analyser_panel is None, strips)
    acq.ensure_page("map_cut").analyser_panel.open_button.click()
    end = time.time() + 5
    while time.time() < end and not ("acq:@analyser" in ctx.windows
                                     and ctx.windows["acq:@analyser"].page.image.data is not None):
        pump(0.1)
    opened = ctx.windows.get("acq:@analyser")
    check("the button of the analyser line opens the Analyser page (image shown, simulated)",
          opened is not None and opened.page.image.data is not None,
          (list(ctx.windows), opened is not None and opened.page.image_info.text()))
    page_before = opened.page
    opened.showMinimized()
    pump(0.2)
    again = [acq.open_key("@analyser"), acq.ensure_page("spem") and None,
             acq.ensure_page("spem").analyser_panel.open_button.click() or ctx.windows.get("acq:@analyser"),
             acq.open_key("@analyser")]
    pump(0.3)
    analyser_windows = [k for k in ctx.windows if k.startswith("acq:@analyser")]
    check("the Analyser page opens only once: every second open (card, scan-window button) points to it",
          again[0] is opened and again[2] is opened and again[3] is opened and opened.page is page_before
          and analyser_windows == ["acq:@analyser"] and not opened.isMinimized(),
          (analyser_windows, opened.isMinimized()))
    ctx.windows["acq:@analyser"].close()
    pump(0.1)
    status = run_and_wait(lambda: scans.start("analyser_test", {"fix_energy": 95}))
    check("analyser test run: one acquisition, nothing saved", status["state"] == "finished"
          and not status["result_file"] and len(scans.points) == 1, status["message"])
    focus = acq.ensure_page("focus")
    focus.form.inputs["optic"][1].setCurrentText("Capillary")
    status = run_and_wait(lambda: scans.start("focus", focus.values(), dry_run=True))
    check("focus scan with the capillary: X = CAP-MT-TS", any("cap-mt-ts" in l for l in status["log"]), status["log"][:4])
    align = acq.ensure_page("beamline_alignment")
    status = run_and_wait(lambda: scans.start("beamline_alignment", dict(align.values(), m1a_from=14000, m1a_to=15000,
                                                                        n_steps=4, integration_s=0.01)))
    point = scans.points[-1] if scans.points else {}
    check("beamline alignment (simulated): M1A scanned, both diodes read and drawn",
          status["state"] == "finished" and len(scans.points) == 5 and set(point.get("series", {})) ==
          {"Diode C05", "Diode CX0"} and not hasattr(align.run, "plot"), status["message"])
    if SHOTS:
        ctx.windows["acq:beamline_alignment"].grab().save(os.path.join(SHOTS, "28_acquisition_alignment_done.png"))
    from ui.acquisition import EXCLUSIVE
    acq.open_key("map_cut")
    acq.open_key("spem")
    pump(0.2)
    check("only one of the four analyser measurements can be open at a time",
          [k for k in EXCLUSIVE if "acq:" + k in ctx.windows] == ["spem"])
    queue = acq.ensure_page("@custom")
    from PyQt5.QtWidgets import QPushButton as _Button
    next(b for b in queue.findChildren(_Button) if b.text() == "Add Map/Cut Scan...").click()
    pump(0.3)
    page = ctx.windows["acq:map_cut"].page
    check("custom scan: 'Add ...' opens the measurement window (and closes the other one)",
          "acq:spem" not in ctx.windows and page is not None)
    next(b for b in page.findChildren(_Button) if b.text().startswith("Add these settings")).click()
    acq.queue_items.append({"scan": "set_beam", "parameters": {"energy": "120", "polarisation": ""}})
    spem_page = acq.ensure_page("spem")
    next(b for b in spem_page.findChildren(_Button) if b.text().startswith("Add these settings")).click()
    pump(0.2)
    queue = acq.ensure_page("@custom")
    queue._fill()
    check("the measurement window records its settings in the list", [i["scan"] for i in queue.items] ==
          ["map_cut", "set_beam", "spem"] and queue.table.rowCount() == 3, [i["scan"] for i in queue.items])
    if SHOTS:
        ctx.windows["acq:@custom"].grab().save(os.path.join(SHOTS, "26_acquisition_custom.png"))
    status = run_and_wait(lambda: scans.start_queue(queue.items, dry_run=True))
    check("custom scan list: three steps in order (dry run)", status["state"] == "finished"
          and status["queue"]["index"] == 3 and "3 steps done" in status["message"], status["message"])

    # a scan runs: only its window and the settings can be opened; the other measurement cards are grey
    for key in [k for k in list(ctx.windows) if k.startswith("acq:")]:
        ctx.windows[key].close()
    pump(0.2)
    long_map = {"regions": [{"enabled": True, "mode": "Fixed", "fix_energy": 95.0, "step_time_ms": 100, "n_scans": 1,
                             "position": "All", "deflx_from": -10.0, "deflx_to": 10.0, "deflx_step": 0.01}],
                "positions": [{"enabled": True}]}
    scans.start("map_cut", long_map)
    pump(0.4)
    locked = sorted(k for k, card in acq.cards.items() if not card.isEnabled())
    open_ = sorted(k for k, card in acq.cards.items() if card.isEnabled())
    check("scan running: only Map/Cut, the Analyser page and the Data viewer can be opened (not Data format: "
          "owner, 2026-12-14)",
          open_ == sorted(["map_cut", "@analyser", "@viewer"])
          and locked == sorted(["@format", "motor_scan", "photon_energy", "spem", "focus", "beamline_alignment",
                                "sigray_mcp", "beamline_scan", "@custom"]), (open_, locked))
    refused_window = acq.open_key("spem")
    allowed_window = acq.open_key("@analyser")
    pump(0.3)
    check("scan running: opening a locked card (also from code) is refused with a message; settings still open",
          refused_window is None and "acq:spem" not in ctx.windows and allowed_window is not None
          and "cannot be opened now" in acq.statusBar().currentMessage(), acq.statusBar().currentMessage())
    if SHOTS:
        acq.grab().save(os.path.join(SHOTS, "29_acquisition_locked.png"))
    scans.stop()
    end = time.time() + 10
    while scans.is_busy() and time.time() < end:
        pump(0.05)
    pump(0.2)
    check("scan ended: every card can be opened again", all(card.isEnabled() for card in acq.cards.values()))
    # the Data viewer opens when the scan has its first data, not when the scan window opens
    import ui.scan_page as scan_page_module
    opened, upstream_open = [], scan_page_module.open_viewer
    scan_page_module.open_viewer = lambda parent, c, bind=None: opened.append(bind)
    ctx.bind_viewer = True
    try:
        for key in [k for k in list(ctx.windows) if k.startswith("acq:")]:
            ctx.windows[key].close()
        pump(0.2)
        acq.open_key("map_cut")
        pump(0.3)
        on_open = list(opened)
        short_map = {"regions": [dict(long_map["regions"][0], deflx_from=-1.0, deflx_to=1.0, deflx_step=1.0)],
                     "positions": [{"enabled": True}]}
        run_and_wait(lambda: scans.start("map_cut", short_map))
        pump(0.3)
    finally:
        scan_page_module.open_viewer = upstream_open
        ctx.bind_viewer = False
        close_page = ctx.windows.get("acq:map_cut")
        if close_page is not None:
            close_page.close()
        pump(0.1)
    check("Data viewer: not opened with the Map/Cut window, opened once when its scan had the first data",
          on_open == [] and opened == [("map_cut", "Map/Cut Scan")], (on_open, opened))
    # ---- the data connection (acquisition/ruche_link.py): the scans locked until connected (forced here) ----
    from acquisition import ruche_link
    from ui.acquisition import DataConnectionCard
    end = time.time() + 30
    while scans.is_busy() and time.time() < end:
        pump(0.1)
    roots = os.path.join(tmp, "ruche")
    for sub in ("users", os.path.join("soleil", "com-antares"), "spool"):
        os.makedirs(os.path.join(roots, sub))
    ruche_link._LINK = ruche_link.RucheLink(os.path.join(roots, "users"), os.path.join(roots, "soleil"),
                                            os.path.join(roots, "spool"), state_file=os.path.join(tmp, "link.json"))
    real_required = ruche_link.required
    ruche_link.required = lambda config, backend, users_root=None: True      # as on the beamline servers
    acq._other_state()
    pump(0.1)
    locked = sorted(k for k, card in acq.cards.items() if not card.isEnabled())
    check("data not connected: every measurement card locked, the settings open, the launcher says why",
          set(locked) >= {"spem", "focus", "map_cut", "photon_energy", "beamline_alignment", "@custom"}
          and acq.cards["@analyser"].isEnabled() and "NOT connected" in acq.state.text()
          and "NOT connected" in acq.data_text.text(), (locked, acq.state.text()))
    acq.ctx.windows.get("acq:map_cut") and acq.ctx.windows["acq:map_cut"].close()
    pump(0.1)
    storage = acq.open_start("map_cut")                 # the scan tests: --open map_cut before the data are connected
    pump(0.3)
    check("--open before the data connection: Data storage opens, the scan window waits", storage is not None
          and "acq:@recording" in ctx.windows and "acq:map_cut" not in ctx.windows
          and getattr(acq, "_pending_open", None) == "map_cut", sorted(ctx.windows))
    card = storage.findChild(DataConnectionCard) if storage is not None else None
    page = storage.page if storage is not None else None
    check("Data storage: the Data connection card first; the SOLEIL data recorder hidden and NOT read until asked",
          card is not None and card.connect_button.isEnabled() and not card.folder_button.isEnabled()
          and page is not None and page.soleil is None and not page.show_soleil.isChecked())
    if card is not None:
        from ui.acquisition import FolderDialog
        asked = []

        os.makedirs(os.path.join(roots, "soleil", "com-antares", "2026", "Run5"))
        os.makedirs(os.path.join(roots, "soleil", "com-antares", "2014"))

        class Chooser(FolderDialog):                    # the folder window, answered as a person would
            def exec_(self):
                top = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
                item = next((t for t in top if t.text(0) == "2026"), None)
                closed = item is not None and item.child(0).text(0) == "..."
                if item is not None:
                    item.setExpanded(True)              # the next level is read now
                opened = [item.child(i).text(0) for i in range(item.childCount())] if item is not None else []
                asked.append((self.link.root, sorted(t.text(0) for t in top), closed, opened))
                self.folder.setText(asked_folder[0])
                return True
        asked_folder = ["2026/Run5/UI_sample"]
        card.chooser = Chooser
        card.project.setText("com-antares")
        card._connect()
        pump(0.2)
        acq._other_state()
        pump(0.1)
        check("Connect opens the folder window of the project: its first level only, a level read when opened",
              asked and asked[0][0].endswith(os.path.join("soleil", "com-antares"))
              and asked[0][1] == ["2014", "2026"] and asked[0][2] and asked[0][3] == ["Run5"], asked)
        check("connected: the scan window asked by --open opens by itself", "acq:map_cut" in ctx.windows,
              sorted(ctx.windows))
        check("connected (com-antares, no password): folder made, prefix from it, cards open again, the card says "
              "where", ruche_link.current().connected and os.path.isdir(os.path.join(
                  roots, "soleil", "com-antares", "2026", "Run5", "UI_sample")) and ruche_link.current().prefix ==
              "UI_sample" and acq.cards["spem"].isEnabled() and "CONNECTED" in card.state.text()
              and "2026/Run5/UI_sample/UI_sample_<YYYY" in card.state.text()
              and not card.connect_button.isEnabled() and card.password.text() == "", card.state.text())
        link = ruche_link.current()
        colours = []
        card._light()
        colours.append(card.light_colour)               # connected, idle
        link.busy("saving", "moving S1.nxs to Ruche (3.0 MB)")
        card._light()
        colours.append((card.light_colour, "Moving S1.nxs" in card.light_text.text()))
        link.idle("saving")
        link.failed("saving", "S1.nxs NOT moved to Ruche: disk full")
        card._light()
        colours.append((card.light_colour, card.clear_button.isVisibleTo(card)))
        card._clear_error()
        card._scanserver = {"busy": True, "device": "i12-m-c00/ex/scan.1", "run_name": "COOX map"}
        card._light()
        colours.append((card.light_colour, "COOX map" in card.light_text.text()))
        card._scanserver = None
        real_other = scans.other_scan
        scans.other_scan = lambda: {"scan": "SPEM", "program": "Data acquisition", "host": "srv12", "pid": 1,
                                    "started": "2026-12-01 10:00:00"}
        card._light()
        colours.append((card.light_colour, "srv12" in card.light_text.text()))
        scans.other_scan = real_other
        card._light()
        check("status light: green idle; blue moving to Ruche; red error (Clear shown, clears it); orange ScanServer "
              "busy (COOX) and another program scanning", colours == [
                  "green", ("blue", True), ("red", True), ("orange", True), ("orange", True)]
              and card.light_colour == "green", colours)
        page.show_soleil.setChecked(True)
        pump(0.2)
        check("ticked: the SOLEIL data recorder part is built and shown", page.soleil is not None
              and page.soleil.isVisible())
        page.show_soleil.setChecked(False)
        link.disconnect()                               # the program ends (closed, kept connected; or a crash)
        card._show(force=True)
        shown = card.state.text()
        windows_asked = len(asked)
        resumed = card.resume_last()
        check("the next start goes back to the last project and its folder (com-antares at once, no folder window)",
              "Last project com-antares" in shown and resumed and link.connected
              and link.sample == "2026/Run5/UI_sample" and len(asked) == windows_asked, (shown, link.sample))
        link.disconnect()
        card._connect()                                 # the same project typed: straight back to its folder
        check("Connect to the last project: straight into its folder", link.connected and len(asked) == windows_asked
              and link.sample == "2026/Run5/UI_sample")
        card._disconnect()
        check("the Disconnect button forgets the last project", link.last() == {} and not card.resume_last())

        class Cancel(FolderDialog):
            def exec_(self):
                return False
        card.chooser = Cancel
        card._connect()
        pump(0.1)
        check("no folder chosen (Cancel): not connected", not ruche_link.current().connected)
        card._light()
        check("status light: grey when not connected", card.light_colour == "grey", card.light_text.text())
        pump(0.1)
    ruche_link.required = real_required
    ruche_link.current().disconnect()
    ruche_link._LINK = None
    acq._other_state()
    if storage is not None:
        storage.close()
    pump(0.1)
    acq.open_key("@analyser")                           # windows open for the closing check below
    acq.open_key("@custom")
    pump(0.2)
    gw.set_read_only(True)
    from tango_access.gateway import ReadOnlyError
    try:
        scans.start_queue(queue.items)
        refused = False
    except ReadOnlyError:
        refused = True
    check("read-only: a real scan list is refused", refused)
    children = len(acq.child_windows)
    acq.force_close = True
    acq.close()
    pump(0.2)
    check("closing Data acquisition closes its %d windows and ends every reading" % children,
          children >= 2 and poller.counts() == (0, 0, 0) and not ctx.windows, (children, poller.counts()))
    poller.stop()
    real_after = os.path.getmtime(real_live) if os.path.exists(real_live) else None
    check("the scans and dry runs of this test did not touch the real live file of the Data viewer",
          real_after == real_before, (real_before, real_after))
    dry = os.path.join(engine_module.RESULTS, "_dry_run")
    live = os.path.join(engine_module.LIVE_DIR, "live.jsonl")
    live_text = open(live, encoding="utf-8").read() if os.path.exists(live) else ""
    check("dry runs write their own file (with the list of actions); the viewer's live file never shows a dry run",
          os.path.isfile(os.path.join(dry, "actions.txt")) and '"dry_run": true' not in live_text,
          (os.listdir(dry) if os.path.isdir(dry) else None, live_text[:200]))
    failed = CHECKS.count(False)
    print("\n%s" % ("ALL %d CHECKS PASSED" % len(CHECKS) if not failed else "%d of %d CHECKS FAILED" % (failed, len(CHECKS))))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
