# -*- coding: utf-8 -*-
"""
The saved trends (runtime/trend_library.py, ui/trend_chooser.py, 2026-12-16): every file of config/trends/library/
is read (the ATK Trend's files with their axes and colours, the attribute lists), an ATK settings file is made of a
list, the chooser filters and opens, this program's trend window takes a saved trend, and on Tango the chooser
comes first (Cancel opens nothing).

    QT_QPA_PLATFORM=offscreen python tests/test_trend_library.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_trend_lib_")
os.environ["ANTARES_TREND_CHOICE_FILE"] = os.path.join(TMP, "choice")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtWidgets import QApplication, QDialog                       # noqa: E402

from runtime import atk_trend, trend_library                            # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    app = QApplication.instance() or QApplication([])
    known = trend_library.known_attributes()
    entries = trend_library.catalogue(known=known)
    atk = [e for e in entries if e["kind"] == "atk"]
    lists = [e for e in entries if e["kind"] == "list"]
    check("the library, cleaned (2026-12-16): 6 ATK trends and 9 attribute lists, no two alike, named by what they "
          "measure", len(atk) == 6 and len(lists) == 9 and len({tuple(sorted((c["device"], c["attribute"].lower())
                                                                          for c in e["curves"])) for e in entries})
          == 15, [e["title"] for e in entries])
    check("every curve is in the Tango library (nothing that cannot be read)",
          known is None or not any(e["unknown"] for e in entries), {e["title"]: e["unknown"] for e in entries})
    degas = [e for e in atk if e["title"].startswith("CX1 degas")][0]
    check("an ATK file: its curves, axes (left log 5e-11 .. 1e-4, right 0 .. 600), colours and refresh",
          len(degas["curves"]) == 7 and degas["curves"][0] == {"device": "i12-m-cx1/vi/jaull.5",
                                                               "attribute": "pressure", "axis": "y1",
                                                               "color": "#009933", "width": 2.0}
          and degas["axes"]["y1"] == {"log": True, "auto": False, "min": 5e-11, "max": 1e-4}
          and degas["curves"][1]["axis"] == "y2" and degas["refresh_s"] == 1.0, (degas["curves"][:3], degas["axes"]))
    cx1 = [e for e in lists if e["title"].startswith("CX1 sample thermocouples")][0]
    check("a list: pressures on the left (log), the other values on the right, the comments as labels",
          all((c["axis"] == "y1") == (c["attribute"].lower() == "pressure") for c in cx1["curves"])
          and cx1["axes"]["y1"]["log"] and any(c["label"] for c in cx1["curves"]), cx1["curves"][:3])
    import subprocess
    ignored = subprocess.run(["git", "check-ignore", "-q", degas["path"]], cwd=ROOT).returncode == 0
    check("the library is delivered (not ignored by git, as the trends people save are)", not ignored)
    flagged = {e["title"]: e["unknown"] for e in entries if e["unknown"]}
    check("a curve not in the Tango library is flagged", trend_library.catalogue(known={"x/y/z/a"})[0]["unknown"])
    atk_trend.FOLDER = os.path.join(TMP, "atk")
    path = trend_library.settings_file(cx1)
    text = open(path, encoding="utf-8").read()
    check("an ATK settings file is made of a list (the ATK Trend opens it)",
          os.path.dirname(path) == atk_trend.FOLDER and "dv_number:%d" % len(cx1["curves"]) in text
          and "y1scale:1" in text, text[:300])
    check("an ATK file is opened as it is", trend_library.settings_file(degas) == degas["path"])
    config = trend_library.trend_config(degas)
    check("this program's trend window configuration of a saved trend",
          config["type"] == "antares-trend" and len(config["curves"]) == 7 and config["axes"]["y1"]["log"])

    from ui.trend_chooser import TrendChooser
    dialog = TrendChooser(None, entries)
    groups = [dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount())]
    check("the chooser: the two groups, the first trend chosen, its curves shown",
          groups == ["Saved trends (ATK)", "Attribute lists"] and dialog.entry is not None
          and dialog.curves.count() == len(dialog.entry["curves"]), (groups, dialog.curves.count()))
    dialog.filter.setText("pi.2 pressure")
    shown = [dialog.tree.topLevelItem(i).child(j).text(0) for i in range(dialog.tree.topLevelItemCount())
             for j in range(dialog.tree.topLevelItem(i).childCount())]
    check("the filter: by device and attribute", shown and all(
        any("pi.2" in c["device"] for c in e["curves"]) for e in entries if e["title"] in shown), shown)
    dialog.filter.setText("degas")
    dialog._open()
    check("Open trend: the trend chosen, remembered for next time",
          dialog.result() == QDialog.Accepted and dialog.choice == "open" and dialog.entry["id"] == degas["id"]
          and open(os.environ["ANTARES_TREND_CHOICE_FILE"]).read() == degas["id"])
    again = TrendChooser(None, entries)
    check("next time the last choice is chosen again", again.entry and again.entry["id"] == degas["id"])

    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from ui import app as app_module
    settings = settings_module.load(["--simulate"])
    data = app_module._load_data()
    gw = make_gateway(settings, data)
    from tango_access.poller import Poller
    ctx = app_module.AppContext(settings, data, gw, Poller(gw, 2.0, 2, 20, 60), None)
    from ui.trend import TrendWindow
    window = TrendWindow(ctx, None, entry=degas)
    check("this program's trend window opens with a saved trend: its 7 curves, the drop-down shows it",
          len(window.curves) == 7 and window.saved.currentData() == degas["id"], len(window.curves))
    index = window.saved.findData(cx1["id"])
    window.saved.setCurrentIndex(index)
    window._saved_chosen(index)
    check("choosing another saved trend in its drop-down replaces the curves", len(window.curves) == len(cx1["curves"]))
    window.release() if hasattr(window, "release") else None
    window.close()

    import ui.trend_chooser as chooser_module
    started = []
    real_start = atk_trend.start
    atk_trend.start = lambda gateway, settings, settings_file=None, wait_s=2.0: started.append(settings_file) or "ok"
    chooser_module.choose = lambda parent=None: (None, None)
    before = len(ctx.windows)
    check("simulation, Cancel in the chooser: nothing opens", ctx.open_panel("trend") is None
          and len(ctx.windows) == before and started == [])
    chooser_module.choose = lambda parent=None: ("open", cx1)
    window = ctx.open_panel("trend")
    check("simulation (this program's trend window): the saved trend chosen is shown",
          window is not None and len(window.curves) == len(cx1["curves"]) and window.saved.currentData() == cx1["id"],
          window and len(window.curves))
    window.close()
    chooser_module.choose = lambda parent=None: ("empty", None)
    window = ctx.open_panel("trend")
    check("simulation, Empty trend: the trend window without curves", window is not None and not window.curves)
    window.close()
    gw.backend.name = "tango"                            # as on the beamline: the ATK Trend
    chooser_module.choose = lambda parent=None: (None, None)
    check("on Tango, Cancel in the chooser: nothing opens", ctx.open_panel("trend") is None and started == [])
    chooser_module.choose = lambda parent=None: ("open", degas)
    check("on Tango, a saved trend chosen: the ATK Trend starts with its file",
          ctx.open_panel("trend") is None and started == [degas["path"]], started)
    chooser_module.choose = lambda parent=None: ("empty", None)
    started.clear()
    ctx.open_panel("trend")
    check("Empty trend: the ATK Trend starts without a saved trend", len(started) == 1 and (
        started[0] is None or started[0].endswith("default.txt")), started)
    atk_trend.start = real_start
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
