#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks of the tab layout (ui/shell.py, settings "ui_layout": "tabs"), in simulation, without a screen:

- the main panel is one window: Overview first, one entry per panel; a panel opens as a page, not as a window;
- only the page shown reads: switching pages pauses the readings of the page left, the page shown reads again;
- a window opened from a page (a vacuum chamber) is an entry below its page; x closes it (readings released) and
  the page it came from is shown again;
- the emergency buttons of the program are hidden on a page that moves no motor (Vacuum), shown on a motor page;
- staff mode shows the staff entries; closing the program closes every page and every reading;
- Data acquisition: entries follow the cards (staff only, locked during a scan of another program); only one analyser
  measurement page at a time; STOP SCAN and Data storage stay on every page.

    QT_QPA_PLATFORM=offscreen python tests/test_tab_layout.py            add --shots DIR to save screenshots
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(tempfile.mkdtemp(prefix="antares_params_"), "p.json")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(tempfile.gettempdir(), "antares_optics_unset_%d.json" % os.getpid())
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtCore import QEvent, Qt as _Qt                               # noqa: E402
from PyQt5.QtTest import QTest                                           # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox                     # noqa: E402

from acquisition.engine import ScanManager                               # noqa: E402
from config import settings as settings_module                           # noqa: E402
from tango_access import gateway as gateway_module, interlock            # noqa: E402
from tango_access.poller import Poller                                   # noqa: E402
from ui import app as app_module                                         # noqa: E402
from widgets import style                                                # noqa: E402

CHECKS = []
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    tmp = tempfile.mkdtemp(prefix="antares_tabs_test_")
    os.makedirs(os.path.join(tmp, "logs"))
    gateway_module.ROOT = tmp
    interlock.STATE_FILE = os.path.join(tmp, "state.json")
    from acquisition import engine as engine_module
    engine_module.RESULTS = os.path.join(tmp, "scan_results")
    engine_module.LIVE_DIR = os.path.join(engine_module.RESULTS, "_live")
    for name in ("question", "information", "warning"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Yes))
    settings = settings_module.load(["--simulate"])
    settings.update(confirm_on_close=False, api_enabled=False, read_only=False, allow_unlock_in_ui=True,
                    ui_layout="tabs")
    app = QApplication([])
    app.setStyleSheet(style.SHEET)
    data = app_module._load_data()
    gw = gateway_module.make_gateway(settings, data)
    gw.interlock.state_file = interlock.STATE_FILE
    poller = Poller(gw, 0.25, 8, 20, 1)

    def pump(seconds=0.4):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            time.sleep(0.01)

    def shot(window, name):
        if SHOTS:
            pump(0.6)
            os.makedirs(SHOTS, exist_ok=True)
            window.grab().save(os.path.join(SHOTS, name + ".png"))

    # ---- main panel -------------------------------------------------------------------------------------
    ctx = app_module.AppContext(settings, data, gw, poller, None)
    import ui.trend_chooser as trend_chooser_module      # the Trend's "what to read?" window (tested in
    trend_chooser_module.choose = lambda parent=None: ("empty", None)   # tests/test_trend_library.py): "Empty trend"
    ctx.bind_viewer = False
    ctx.staff_ok = True
    from ui.windows import MainPanel
    ctx.main = main_panel = MainPanel(ctx)
    main_panel.resize(1880, 1030)
    main_panel.show()
    pump(0.6)
    shell = main_panel.shell
    check("tab layout: the main panel has the list of pages, Overview shown", shell is not None
          and ctx.shell is shell and shell.current is None and shell.home_entry.isChecked())
    panels = [p["id"] for p in ctx.layout["panels"] if p["kind"] != "trend"]
    check("one entry per panel card", all("panel:" + pid in shell.fixed for pid in panels if pid != "homing"),
          sorted(shell.fixed))
    base = poller.counts()[0]
    main_cards = main_panel.cards_holder._scaler.cards()
    check("main panel overview: its 6 cards in 3 x 2 (owner)", len(main_cards) == 6
          and len({c.geometry().top() for c in main_cards}) == 2
          and len({c.geometry().left() for c in main_cards}) == 3)
    scaler = main_panel.cards_holder._scaler
    card = next(c for c, b in scaler.opens.items() if b is main_panel.buttons["vacuum"])
    check("the cards have no visible Open button; their height is proportional to their width",
          all(b.isHidden() for b in scaler.opens.values()) and abs(card.height() - card.width() * 0.36) < 3,
          (card.width(), card.height()))
    QTest.mouseClick(card, _Qt.LeftButton)
    pump(0.6)
    check("a click on the Vacuum card opens its page", shell.current is ctx.windows.get("panel:vacuum"))
    shell.show_home()
    pump(0.3)
    shell.fixed["panel:vacuum"].click()
    pump(0.6)
    vacuum = ctx.windows.get("panel:vacuum")
    check("the Vacuum entry shows its page in the program's window (not a window of its own)",
          vacuum is not None and not vacuum.isWindow() and shell.current is vacuum and vacuum.isVisible()
          and shell.fixed["panel:vacuum"].isChecked())
    reading_vacuum = poller.counts()[0]
    check("the Vacuum page reads its devices", reading_vacuum > base, (base, reading_vacuum))
    check("Vacuum moves no motor: the program's emergency buttons are hidden on its page",
          main_panel.header.stop_all.isHidden() and main_panel.header.front_end.isHidden())
    shot(main_panel, "tabs_01_vacuum")
    main_panel.buttons["chamber"].click()          # the card's Open button: the same page
    pump(0.6)
    chamber = ctx.windows.get("panel:chamber")
    check("the Open button of a card shows its page too", chamber is not None and shell.current is chamber)
    check("Main Chamber Positions moves motors: the emergency buttons are shown",
          not main_panel.header.stop_all.isHidden() and not main_panel.header.front_end.isHidden())
    check("the Vacuum page left reads nothing any more (its scopes paused), the page kept",
          "panel:vacuum" in ctx.windows and all(not s.active for s in __import__("widgets.base", fromlist=["x"])
                                                .scopes_in(vacuum)), poller.counts())
    from ui.panels import PresetPanel
    presets = [p for p in chamber.findChildren(PresetPanel) if p.group_id == "chamber"]
    plan = ctx.presets.plan("chamber", "remove_sample")
    piezo = {st["axis"]: st["target"] for st in plan["steps"] if st["axis"] in ("PIX", "PIY")}
    check("pre-defined positions: PIX / PIY not shown (no column, no read box), still moved to 150 / 150",
          presets and not any(a in presets[0].fields for a in ("PIX", "PIY"))
          and not any(k[1] in ("PIX", "PIY") for k in presets[0].cells) and piezo == {"PIX": 150.0, "PIY": 150.0},
          (piezo, presets and list(presets[0].fields)))
    shell.fixed["panel:vacuum"].click()
    pump(0.6)
    check("back on Vacuum: the same page, reading again", ctx.windows["panel:vacuum"] is vacuum
          and poller.counts()[0] == reading_vacuum, (poller.counts()[0], reading_vacuum))

    child = vacuum.open_chamber("CX1")
    pump(0.6)
    rows = shell.child_rows.get(id(child))
    check("a chamber opened from Vacuum is a page with its entry below Vacuum (x to close)",
          child is not None and shell.current is child and rows is not None
          and rows[1].objectName() == "navChild"
          and shell.nav.indexOf(rows[0]) == shell.nav.indexOf(shell.fixed["panel:vacuum"]) + 1)
    shot(main_panel, "tabs_02_child_page")
    backs = [b.text() for b in getattr(child, "back_buttons", [])]
    header = child.header
    x = child.back_buttons[0].mapTo(header, child.back_buttons[0].rect().topLeft()).x()
    check("a standard push button at the top right: 'Back' on a page, '<- Vacuum' on a page opened from Vacuum",
          [b.text() for b in vacuum.back_buttons] == ["Back"] and [b.text() for b in child.back_buttons]
          == ["\u2190 Vacuum"] and x > header.width() * 0.7 and child.back_buttons[0].height() >= 34
          and child.back_buttons[0].mapTo(child, child.back_buttons[0].rect().topLeft()).y() >= 10,
          ([b.text() for b in child.back_buttons], x, header.width()))
    child.back_buttons[0].click()
    pump(0.3)
    check("'<- Vacuum' shows the Vacuum page again (the chamber page stays open)",
          shell.current is vacuum and child in shell.windows)
    vacuum.back_buttons[0].click()
    pump(0.3)
    check("'Back' shows the overview", shell.current is None and shell.home_entry.isChecked())
    shell.show_window(child)
    pump(0.3)
    shell.close_window(child)
    pump(0.6)
    check("x closes the chamber page: forgotten, Vacuum shown again",
          child not in shell.windows and id(child) not in shell.child_rows and shell.current is vacuum
          and not any(k.startswith("chamber") and v is child for k, v in ctx.windows.items()))

    ctx.set_staff_mode(True, main_panel)
    pump(0.2)
    homing = shell.fixed.get("panel:homing")
    check("staff mode shows the staff entries (Homing, Motor limits, Jive, Astor)",
          homing is not None and not homing.isHidden() and not shell.fixed["motor_limits"].isHidden()
          and all(not t.isHidden() for t in main_panel.staff_nav))
    ctx.set_staff_mode(False, main_panel)
    pump(0.2)
    check("staff mode off: the staff entries are hidden again", homing.isHidden()
          and all(t.isHidden() for t in main_panel.staff_nav))
    trend = ctx.open_panel("trend", main_panel)
    pump(0.4)
    check("a trend (simulation) is a page with its own entry", trend is not None and trend in shell.windows
          and id(trend) in shell.child_rows)
    from PyQt5.QtWidgets import QPushButton
    external = [e for e in shell.findChildren(QPushButton, "navItem")
                if e is not shell.home_entry and e not in shell.fixed.values()
                and all(e is not r[1] for r in shell.child_rows.values())]
    for entry in external:
        entry.click()
        pump(0.1)
    check("Trend, Jive, Astor entries (another window or program) never stay blue: not checkable, not checked",
          len(external) >= 3 and all(not e.isCheckable() and not e.isChecked() for e in external),
          [e.text() for e in external])
    shell.show_home()
    pump(0.4)
    check("Overview: only the beamline map reads", poller.counts()[0] == base, (poller.counts()[0], base))
    main_panel.force_close = True
    main_panel.close()
    pump(1.5)
    check("closing the program closes every page and every reading",
          not ctx.windows and poller.counts()[0] == 0 and ctx.shell is None, (list(ctx.windows), poller.counts()))

    # ---- Data acquisition ---------------------------------------------------------------------------
    scans = ScanManager(gw)
    ctx2 = app_module.AppContext(settings, data, gw, poller, scans)
    ctx2.bind_viewer = False
    ctx2.staff_ok = True
    from ui.acquisition import AcquisitionWindow
    ctx2.main = acq = AcquisitionWindow(ctx2)
    acq.resize(1880, 1030)
    acq.show()
    pump(0.6)
    shell = acq.shell
    check("Data acquisition: the list of pages, Overview first", shell is not None and shell.current is None)
    pump(0.4)
    cards = acq.cards_holder._scaler.cards()
    right = max(c.geometry().right() for c in cards)
    rows = sorted({c.geometry().top() for c in cards})
    check("the overview cards fill the width, 3 x 3 (owner): no blank space at the right",
          acq.cards_holder.width() - right < 16 and len(cards) == 9 and len(rows) == 3,
          (acq.cards_holder.width(), right, len(cards), len(rows)))
    check("staff-only measurement entries hidden outside staff mode",
          all(shell.fixed["acq:" + k].isHidden() for k in ("motor_scan", "sigray_mcp") if "acq:" + k in shell.fixed))
    shell.fixed["acq:spem"].click()
    pump(0.6)
    spem = ctx2.windows.get("acq:spem")
    check("the SPEM entry shows its page", spem is not None and shell.current is spem and not spem.isWindow())
    check("STOP SCAN and Data storage stay shown on a measurement page",
          acq.stop.isVisible() and acq.data_row_frame.isVisible())
    from PyQt5.QtWidgets import QPushButton
    check("no 'Test run without saving' in the scan pages (made from the Analyser page)",
          not [w for w in spem.findChildren(QPushButton) if w.text() in ("Test scan", "Stop test")])
    analyser = acq.open_key("@analyser")
    pump(0.6)
    check("the Analyser page opens as a window of its own (beside a scan page), SPEM still the page shown",
          analyser is not None and analyser.isWindow() and analyser not in shell.windows and shell.current is spem)
    analyser.close()
    pump(0.4)
    acq.open_key("focus")
    pump(0.6)
    check("one analyser measurement at a time: Focus replaces SPEM (its settings kept)",
          "acq:spem" not in ctx2.windows and shell.current is ctx2.windows.get("acq:focus")
          and "spem" in acq.saved)
    shot(acq, "tabs_03_acq_focus")
    focus = ctx2.windows["acq:focus"].page.form
    pix, piy = (focus.inputs.get(k, (None, None))[1] for k in ("pix_fixed", "piy_fixed"))
    check("Focus, Scan limits: PI X fixed and PI Y fixed on one row",
          pix is not None and piy is not None and abs(pix.mapTo(focus, pix.rect().topLeft()).y()
                                                      - piy.mapTo(focus, piy.rect().topLeft()).y()) < 3)
    acq.other_scan = "SPEM on srv12"
    acq._show(scans.status())
    pump(0.2)
    check("another program scans: the measurement entries are greyed as their cards, Overview and Analyser not",
          not shell.fixed["acq:spem"].isEnabled() and shell.fixed["acq:@analyser"].isEnabled()
          and shell.home_entry.isEnabled(), shell.fixed["acq:spem"].toolTip()[:80])
    acq.other_scan = None
    acq._show(scans.status())
    pump(0.2)
    check("scan ended: the entries are enabled again", shell.fixed["acq:spem"].isEnabled())

    # ---- a scan of this program (state forced): Data format, the data connection, the inputs (owner, 2026-12-14) --
    recording = acq.open_key("@recording")
    pump(0.4)
    card = recording.page.card if hasattr(recording.page, "card") else None
    if card is None:
        from ui.acquisition import DataConnectionCard
        card = next(iter(recording.page.findChildren(DataConnectionCard)), None)
    focus_page = ctx2.windows["acq:focus"]
    acq.shell.show_window(focus_page)
    real_status = scans.status

    def running():
        state = dict(real_status())
        state.update(state="running", scan="focus")
        return state
    scans.status = running
    scans.is_busy = lambda: True
    acq._show(running())
    pump(1.2)                                           # the input lock (0.3 s) and the card (1 s) see the scan
    check("during a scan: the Data format entry and card are greyed out (the file cannot change)",
          not shell.fixed["acq:@format"].isEnabled() and not acq.cards["@format"].isEnabled())
    check("during a scan: project, password, Connect, Disconnect and the folder of the new files are greyed out",
          card is not None and not any(w.isEnabled() for w in (card.project, card.password, card.connect_button,
                                                                card.disconnect_button, card.folder_button)))
    from PyQt5.QtWidgets import QComboBox
    from PyQt5.QtGui import QWheelEvent
    from PyQt5.QtCore import QPoint, QPointF
    combo = next(c for c in focus_page.findChildren(QComboBox) if c.count() > 1)
    before = combo.currentIndex()
    combo.setEnabled(True)                              # a page that enables it again between two looks of the lock
    for delta in (-120, 120, -120):
        app.sendEvent(combo, QWheelEvent(QPointF(5, 5), QPointF(combo.mapToGlobal(QPoint(5, 5))), QPoint(0, 0),
                                         QPoint(0, delta), _Qt.NoButton, _Qt.NoModifier, _Qt.ScrollUpdate, False))
    QTest.mouseClick(combo, _Qt.LeftButton)
    check("during a scan: a drop-down enabled again by its page still does not change (wheel and click swallowed)",
          combo.currentIndex() == before and not combo.view().isVisible(), (before, combo.currentIndex()))
    pump(0.5)
    check("during a scan: the drop-down is greyed out again", not combo.isEnabled())
    scans.status = real_status
    del scans.is_busy
    acq._show(scans.status())
    pump(1.2)
    check("after the scan: Data format, the data connection and the drop-downs are usable again",
          shell.fixed["acq:@format"].isEnabled() and card.project.isEnabled() and card.folder_button.isEnabled()
          and combo.isEnabled())

    # ---- a scan on the OTHER server (the shared scan lock): this program is locked the same way --------------------
    other = {"scan": "SPEM", "program": "Data acquisition", "host": "srv11", "pid": 1, "started": "2026-12-14 10:00:00"}
    real_other = scans.other_scan
    scans.other_scan = lambda: other
    acq._other_state()
    pump(2.6)                                           # the input lock reads the shared lock every 2 s
    check("a scan on the other server: the measurement entries, Data format, the inputs and the data connection "
          "are greyed out; STOP SCAN stays usable",
          not shell.fixed["acq:focus"].isEnabled() and not shell.fixed["acq:@format"].isEnabled()
          and not combo.isEnabled() and not card.folder_button.isEnabled() and acq.stop.isEnabled()
          and "srv11" in acq.state.text(), acq.state.text()[:120])
    scans.other_scan = real_other
    acq._other_state()
    pump(2.6)
    check("the other server's scan ended: everything usable again", shell.fixed["acq:focus"].isEnabled()
          and combo.isEnabled() and card.folder_button.isEnabled())
    acq.force_close = True
    acq.close()
    pump(1.0)
    check("closing Data acquisition closes its pages", not ctx2.windows and ctx2.shell is None, list(ctx2.windows))
    # ---- two reading speeds: the vacuum gauges and pumps slowly, the motors and valves fast ----------
    slow = app_module.slow_devices(data)
    gauge = next(d for d in sorted(slow) if "/vi/" in d)
    valve = next(e["device"] for e in data["equipment"].values() if e.get("type") == "Valve")
    check("slow devices: the vacuum gauges and pumps, not the valves", slow and valve.lower() not in slow, (len(slow), valve))
    check("main and prep chamber gauges every 3 s, the beamline's every 10 s",
          slow.get("i12-m-cx1/vi/jba.2") == 3.0 and slow.get("i12-m-cx1/vi/jaull.5") == 3.0
          and slow.get("i12-m-cx1/vi/jaull.1") == 10.0 and slow.get(gauge) in (3.0, 10.0)
          and sum(1 for p in slow.values() if p == 3.0) == 6, sorted(d for d, p in slow.items() if p == 3.0))
    counted = {}
    real = gw.backend.read_state

    def counting(device):
        counted[device.lower()] = counted.get(device.lower(), 0) + 1
        return real(device)
    gw.backend.read_state = counting
    speeds = Poller(gw, 0.2, 4, 20, 60, slow_devices={d: 30.0 for d in slow})
    from tango_access.poller import state_key
    seen = []
    speeds.subscribe(state_key(gauge), seen.append)
    speeds.subscribe(state_key(valve), seen.append)
    pump(2.0)
    gauge_reads, valve_reads = counted.get(gauge, 0), counted.get(valve.lower(), 0)
    check("a gauge is read once when subscribed, then every 30 s; a valve every 0.2 s",
          gauge_reads == 1 and valve_reads >= 5, (gauge_reads, valve_reads))
    speeds.refresh_now()
    pump(0.6)
    check("refresh_now (after a command) reads the slow devices at once", counted.get(gauge, 0) == 2, counted.get(gauge))
    speeds.stop()
    gw.backend.read_state = real
    motors = app_module.main_chamber_motors(data)
    check("the 19 motors of the main chamber every 1 s (not its temperatures)",
          len(motors) == 19 and all(slow.get(m) == 1.0 for m in motors) and "i12-m-cx1/ex/sample-mt_sn" in motors
          and "i12-m-cx1/ex/pi" in motors and "i12-m-cx1/ex/tc.2" not in slow, sorted(motors))
    fast = sorted(motors)[0]
    counted.clear()
    gw.backend.read_state = counting
    mixed = Poller(gw, 0.6, 4, 20, 60, slow_devices={fast: 0.2, gauge: 30.0})
    mixed.subscribe(state_key(fast), seen.append)
    mixed.subscribe(state_key(valve), seen.append)
    mixed.subscribe(state_key(gauge), seen.append)
    pump(2.0)
    mixed.stop()
    gw.backend.read_state = real
    check("three speeds together: a main chamber motor read more often than a valve, a gauge once",
          counted.get(fast, 0) > counted.get(valve.lower(), 0) >= 2 and counted.get(gauge, 0) == 1,
          (counted.get(fast), counted.get(valve.lower()), counted.get(gauge)))
    check("settings: motors and valves every 2 s, vacuum 10 s, main / prep chambers 3 s",
          settings["poll_period_s"] == 2.0 and settings["poll_slow_period_s"] == 10.0
          and settings["poll_chamber_period_s"] == 3.0 and settings["poll_fast_period_s"] == 1.0,
          (settings["poll_period_s"], settings.get("poll_slow_period_s")))
    poller.stop()
    scans.stop()
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
