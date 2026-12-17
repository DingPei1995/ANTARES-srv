#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks of config/acquisition_window.json (the cards of the Data acquisition window and the sections of its list on
the left, owner 2026-12-17: changed without touching the code), in simulation, without a screen:

- the file of the repository: every card is a scan of the program or one of its pages, the staff and analyser
  flags as before, every section names cards that exist;
- a broken file: the default cards are shown and the window says why (the program keeps running);
- an edited file: a card moved, renamed, given another text, removed, made staff only, a new section, an unknown
  scan left out - the window follows it.

    QT_QPA_PLATFORM=offscreen python tests/test_acquisition_window.py
"""
import json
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

from PyQt5.QtCore import QEvent                                          # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel, QMessageBox            # noqa: E402

from acquisition import scans as scans_module                            # noqa: E402
from acquisition.engine import ScanManager                               # noqa: E402
from config import acquisition_window as window_config                   # noqa: E402
from config import settings as settings_module                           # noqa: E402
from tango_access import gateway as gateway_module, interlock            # noqa: E402
from tango_access.poller import Poller                                   # noqa: E402
from ui import app as app_module                                         # noqa: E402
from widgets import style                                                # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def use(window):
    """Data acquisition with these cards (as if config/acquisition_window.json said so at the start)."""
    import ui.acquisition as acq_module
    acq_module.WINDOW = window
    acq_module.STAFF_ONLY = window_config.staff_only(window)
    acq_module.EXCLUSIVE = window_config.analyser_cards(window)
    return acq_module


def main():
    # ---- the file of the repository --------------------------------------------------------------------------
    window = window_config.load()
    scan_ids = {s.id for s in scans_module.ALL if not s.queue_only}
    keys = [c["key"] for c in window["cards"]]
    check("the file is read (no problem)", window["problem"] is None, window["problem"])
    check("every card is a scan of the program or one of its pages",
          all(k in scan_ids or k in window_config.SPECIAL for k in keys), [k for k in keys if k not in scan_ids])
    check("staff only: Motor scan, SigRay vs MCP, Beamline scan (as before)",
          window_config.staff_only(window) == ["motor_scan", "sigray_mcp", "beamline_scan"],
          window_config.staff_only(window))
    check("analyser measurements, one window at a time: SPEM, Focus, Map/Cut, Photon energy, Motor scan (as before)",
          window_config.analyser_cards(window) == ["spem", "focus", "map_cut", "photon_energy", "motor_scan"],
          window_config.analyser_cards(window))
    named = [k for s in window["sections"] for k in s["keys"]]
    check("every section names cards that exist; every card is in a section",
          set(named) <= set(keys) and set(keys) - {"@recording"} <= set(named), (set(named) ^ set(keys)))
    check("the fallback has the same cards and flags as the file",
          [(c["key"], c["staff"], c["analyser"]) for c in window_config.parse(window_config.FALLBACK)["cards"]]
          == [(c["key"], c["staff"], c["analyser"]) for c in window["cards"]])

    # ---- a broken file ------------------------------------------------------------------------------------------
    tmp = tempfile.mkdtemp(prefix="antares_acq_window_")
    broken = os.path.join(tmp, "broken.json")
    with open(broken, "w", encoding="utf-8") as fh:
        fh.write('{"cards": [ {"key": "spem"} ')          # a bracket missing
    fallback = window_config.load(broken)
    check("a broken file: the default cards, and the reason", fallback["problem"] and "broken.json" in
          fallback["problem"] and [c["key"] for c in fallback["cards"]] == keys, fallback["problem"])
    twice = os.path.join(tmp, "twice.json")
    with open(twice, "w", encoding="utf-8") as fh:
        json.dump({"cards": [{"key": "spem"}, {"key": "spem"}]}, fh)
    check("a card named twice: refused, the default cards", "twice" in (window_config.load(twice)["problem"] or ""))

    # ---- the window ------------------------------------------------------------------------------------------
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
    scans = ScanManager(gw)

    def pump(seconds=0.4):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            time.sleep(0.01)

    def open_window(window):
        acq_module = use(window)
        ctx = app_module.AppContext(settings, data, gw, poller, scans)
        ctx.bind_viewer = False
        ctx.staff_ok = True
        ctx.main = acq = acq_module.AcquisitionWindow(ctx)
        acq.resize(1600, 1000)
        acq.show()
        pump(0.6)
        return ctx, acq

    def sections(acq):
        nav = acq.shell.nav                             # the list on the left, in its order
        items = [nav.itemAt(i).widget() for i in range(nav.count())]
        return [w.text() for w in items if isinstance(w, QLabel) and w.objectName() == "navSection"]

    def close(ctx, acq):
        acq.force_close = True
        acq.close()
        pump(0.8)

    ctx, acq = open_window(fallback)
    check("a broken file: the window opens with the default cards and says why in its status bar",
          [e[0] for e in acq.entries] == keys and "broken.json" in acq.statusBar().currentMessage(),
          acq.statusBar().currentMessage())
    close(ctx, acq)

    with open(window_config.PATH, "r", encoding="utf-8") as fh:
        edited = json.load(fh)
    cards = {c["key"]: c for c in edited["cards"]}
    order = ["beamline_alignment", "spem", "focus", "map_cut", "photon_energy", "@custom", "@analyser", "@viewer",
             "no_such_scan", "motor_scan", "sigray_mcp", "beamline_scan"]       # moved; Data format removed
    cards["no_such_scan"] = {"key": "no_such_scan"}
    cards["spem"] = dict(cards["spem"], title="SPEM image", text="A test text.", nav="SPEM (image)")
    cards["map_cut"] = dict(cards["map_cut"], staff=True)
    edited["cards"] = [cards[k] for k in order]
    edited["sections"] = [{"title": "Alignment", "keys": ["beamline_alignment"]},
                          {"title": "Measurements", "keys": ["spem", "focus", "photon_energy", "@custom"]},
                          {"title": "Other pages", "keys": ["@analyser", "@viewer"]},
                          {"title": "Staff only", "staff": True, "keys": ["map_cut", "motor_scan", "sigray_mcp",
                                                                          "beamline_scan"]}]
    path = os.path.join(tmp, "edited.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(edited, fh)
    ctx, acq = open_window(window_config.load(path))
    entries = [e[0] for e in acq.entries]
    check("an edited file: the cards in its order, the unknown scan and the removed card left out",
          entries == [k for k in order if k != "no_such_scan"] and "@format" not in acq.cards, entries)
    check("a card's own title and text", dict((e[0], e[1:]) for e in acq.entries)["spem"] == ("SPEM image",
                                                                                              "A test text."))
    check("the sections on the left, in the file's order", sections(acq) ==
          ["ALIGNMENT", "MEASUREMENTS", "OTHER PAGES", "STAFF ONLY"], sections(acq))
    check("the name on the left ('nav')", acq.shell.fixed["acq:spem"].text().strip() == "SPEM (image)",
          acq.shell.fixed["acq:spem"].text())
    check("a card made staff only: hidden outside staff mode, shown in staff mode",
          acq.cards["map_cut"].isHidden() and not acq.cards["spem"].isHidden())
    acq._staff_mode(True)
    pump(0.2)
    check("... and shown in staff mode", not acq.cards["map_cut"].isHidden())
    close(ctx, acq)
    use(window)                                         # back to the file of the repository
    poller.stop()
    scans.stop()
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
