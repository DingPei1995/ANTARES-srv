# -*- coding: utf-8 -*-
"""
Print / PDF (widgets/printing.py, 2026-12-16): the button of the title bar prints the page shown (tab layout) with its
picture, the readings and valve states it shows, its tables and logs; pages split; the dialog writes a PDF; a printer
that does not exist is said; the trend adds its curves; the API writes a panel's readings as PDF.

    QT_QPA_PLATFORM=offscreen python tests/test_printing.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_print_test_")
os.environ["ANTARES_PRINT_FOLDER"] = os.path.join(TMP, "prints")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtCore import QEvent                                         # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget  # noqa: E402

from config import settings as settings_module                          # noqa: E402
from tango_access import gateway as gateway_module, interlock           # noqa: E402
from tango_access.poller import Poller                                  # noqa: E402
from ui import app as app_module                                        # noqa: E402
from widgets import style                                               # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    from widgets import printing
    os.makedirs(os.path.join(TMP, "logs"))
    gateway_module.ROOT = TMP
    interlock.STATE_FILE = os.path.join(TMP, "state.json")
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

    def pump(seconds=0.5):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            time.sleep(0.01)

    ctx = app_module.AppContext(settings, data, gw, poller, None)
    ctx.bind_viewer = False
    ctx.staff_ok = True
    from ui.windows import MainPanel
    ctx.main = main_panel = MainPanel(ctx)
    main_panel.resize(1600, 950)
    main_panel.show()
    pump(1.0)
    asked = []
    printing.ask = lambda window, job, ctx=None, program="": asked.append((job, program)) or "PDF x.pdf"
    check("the program's title bar has Print / PDF... (one button: the pages' own are hidden in the tab layout)",
          main_panel.header.print_button.isVisibleTo(main_panel))
    main_panel.header.print_page()
    job = asked[-1][0]
    check("on the overview: the overview's picture", job["title"].endswith("overview") and job["picture"] is not None
          and not job["picture"].isNull(), job["title"])
    vacuum = ctx.open_panel("vacuum", main_panel)
    pump(2.5)
    check("a page's own Print button is hidden (the title bar's prints it)",
          not vacuum.header.print_button.isVisibleTo(main_panel))
    main_panel.header.print_page()
    job = asked[-1][0]
    block = job["tables"][0] if job["tables"] else {"rows": []}
    pressures = [r for r in block["rows"] if r[2] == "pressure" and r[3] != "no value"]
    valves = [r for r in block["rows"] if r[2] == "valve state"]
    check("Vacuum: titled, its picture, the readings it shows: pressures (with where and the unit) and valve states",
          job["title"] == "Vacuum" and not job["picture"].isNull() and len(pressures) >= 15 and len(valves) >= 10
          and all(r[4] == "mbar" for r in pressures) and pressures[0][0], (job["title"], len(pressures), len(valves),
                                                                           block["rows"][:3]))
    check("each device once, with the colour of its level", len({(r[1], r[2]) for r in block["rows"]})
          == len(block["rows"]) and block.get("colours"))

    info = printing.header_line(ctx)
    check("the line under the title: date, server, user, simulation / Tango, access",
          "simulation" in info and "write access" in info and time.strftime("%Y-%m-%d") in info, info)
    path = printing.save_pdf(job, os.path.join(TMP, "vacuum.pdf"), info)
    check("a PDF written (picture and readings)", os.path.getsize(path) > 20000, os.path.getsize(path))
    long_job = {"title": "Long", "picture": job["picture"],
                "tables": [{"title": "T", "columns": ["A", "B"], "rows": [[str(i), "x"] for i in range(300)],
                            "colours": {}}]}
    layout = printing.Layout(long_job, info)
    rows = sum(last - first for page in layout.pages for _, first, last, _ in page["parts"])
    check("300 rows: on several pages, none lost, the picture on the first", len(layout.pages) >= 3 and rows == 300
          and layout.pages[0]["picture"] is not None and layout.pages[1]["picture"] is None, len(layout.pages))
    portrait = printing.Layout(long_job, info, "both", portrait=True)
    check("portrait: the picture above the table", portrait.pages[0]["picture"].width() < portrait.w
          and portrait.pages[0]["parts"][0][3].y() > portrait.pages[0]["picture"].bottom())
    check("readings only: no picture", printing.Layout(job, info, "readings").pages[0]["picture"] is None)
    image, pages = printing.preview(job, info)
    check("the preview of page 1", not image.isNull() and pages >= 1)

    dialog = printing.PrintDialog(job, info)
    dialog.to_pdf.setChecked(True)
    dialog.path.setText(os.path.join(TMP, "dialog.pdf"))
    dialog.run()
    check("the dialog: PDF only, written", os.path.exists(os.path.join(TMP, "dialog.pdf"))
          and "PDF" in dialog.done_text, dialog.done_text)
    try:
        printing.print_on(job, "no-such-printer", info)
        said = ""
    except OSError as exc:
        said = str(exc)
    check("a printer that does not exist is said", "no printer called no-such-printer" in said, said)
    names, first = printing.printers()
    check("the printer offered first: the default if it exists, else the only one", first in names or not names)

    page = QWidget()
    box = QVBoxLayout(page)
    log = QPlainTextEdit("\n".join("line %d" % i for i in range(100)))
    log.setReadOnly(True)
    box.addWidget(log)
    page.show()
    check("a page's log: its last 60 lines", printing.logs(page)[0]["rows"][-1] == ["line 99"]
          and len(printing.logs(page)[0]["rows"]) == 60)

    from ui.trend import TrendWindow
    trend = TrendWindow(ctx, None)
    trend.add_curve("i12-m-cx1/vi/jba.2", "pressure", "y1", "Main chamber")
    trend.curves[0].values[:] = [1e-9, 3e-9, 2e-9]
    extra = trend.print_extra()
    check("the trend adds its curves: last, lowest, highest", extra and extra[0]["rows"][0][3:6] == ["2e-09", "1e-09",
                                                                                                     "3e-09"],
          extra and extra[0]["rows"])
    trend.close()

    from api.service import Service
    service = Service(gw, data, settings)
    result = service.save_panel_pdf("vacuum", os.path.join(TMP, "api.pdf"))
    check("API / MCP: a panel's readings as PDF (Vacuum: its equipment)", result["readings"] > 30
          and os.path.getsize(result["path"]) > 5000, result)
    result = service.save_panel_pdf("chamber", os.path.join(TMP, "chamber.pdf"))
    check("API / MCP: Main Chamber Positions (its groups)", result["readings"] > 30, result)
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    poller.stop()
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
