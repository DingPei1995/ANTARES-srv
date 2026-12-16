"""
The recommended focus of a Focus scan (owner, 2026-12-16; acquisition/focus_finder.py, the Data viewer):

- a simulated Focus scan (ZP S x S-Z across an edge; the spot smallest at ZP S = 2.3, a beam that widens away from it,
  rows brighter away from the focus, noise): the recommendation is within 0.3 of 2.3 (between the steps of 1), at the
  edge; the brightness does not decide;
- a scan whose focus is beyond its range: recommended at the end, with a warning; no edge (noise only): no
  recommendation, with the reason;
- the Data viewer: at the end of a Focus scan the cursor is on the recommended point, the line under the image says it,
  'Go to' offers the optic at the fitted value (not the step); clicking another pixel gives that pixel's value again.

    QT_QPA_PLATFORM=offscreen python tests/test_focus_finder.py
"""
import math
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="antares_focus_")
os.environ["ANTARES_LIVE_DIR"] = os.path.join(TMP, "_live")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import numpy as np                                                      # noqa: E402

from acquisition import focus_finder                                    # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def focus_scan(best=2.3, xs=None, edge=0.05, seed=0, flat=False, ys=None):
    """The points of a Focus scan: X = ZP S (slow), Y = S-Z (fast, mm, steps of 4 um) across an edge at `edge`."""
    rng = np.random.RandomState(seed)
    xs = np.arange(-10.0, 10.01, 1.0) if xs is None else xs
    ys = np.arange(-0.2, 0.201, 0.004) if ys is None else ys
    points = []
    for ix, x in enumerate(xs):
        width = 0.01 * math.sqrt(1.0 + ((x - best) / 3.0) ** 2)            # mm: 10 um at the focus
        bright = 1.0 + 0.04 * abs(x - best)                              # brighter away from the focus
        for iy, y in enumerate(ys):
            level = 0.0 if flat else 0.5 * (1.0 + math.erf((y - edge) / (math.sqrt(2.0) * width)))
            value = bright * (200.0 + 2000.0 * level)
            value = rng.poisson(value) if not flat else 1000.0 + rng.normal(0, 30)
            points.append({"ix": ix, "iy": iy, "nx": len(xs), "ny": len(ys), "x": float(x), "y": float(y),
                           "x_label": "ZP S", "y_label": "S-Z", "total": float(value)})
    return points


def main():
    result = focus_finder.find_focus(focus_scan())
    check("the focus between the steps: within 0.3 of 2.3 (steps of 1), no warning",
          result["ok"] and abs(result["x"] - 2.3) < 0.3 and not result["warnings"], result)
    check("its point: the step nearest to it, at the edge (S-Z 0.05)", result["ix"] == 12 and abs(result["y"] - 0.05) < 0.005,
          (result.get("ix"), result.get("y")))
    fwhm = 2.3548 * 0.01 * math.sqrt(1.0 + (0.3 / 3.0) ** 2)
    check("the width there is the spot's FWHM at ZP S 2 (%.4f mm) within 15 %%" % fwhm,
          abs(result["width"] - fwhm) < 0.15 * fwhm, result["width"])
    coarse = focus_finder.find_focus(focus_scan(ys=np.arange(-0.2, 0.201, 0.02)))
    check("Y steps of 20 um (coarser than the 10 um spot): still within 0.5 of 2.3", coarse["ok"]
          and abs(coarse["x"] - 2.3) < 0.5, coarse.get("x"))
    print("     " + focus_finder.describe(result))

    check("the recommendation is rounded to 0.01 (the optic's precision)",
          abs(result["x"] * 100 - round(result["x"] * 100)) < 1e-6, result["x"])
    check("steps of 1 (coarser than 0.01): refine offered, +-2 steps around it at a fifth of the step",
          result["refine"] == {"x_from": round(result["x"] - 2, 2), "x_to": round(result["x"] + 2, 2), "x_step": 0.2},
          result["refine"])
    fine = focus_finder.find_focus(focus_scan(best=2.3, xs=np.arange(2.2, 2.401, 0.01)))
    check("steps of 0.01: no refine", fine["ok"] and fine["refine"] is None, fine.get("refine"))
    outside = focus_finder.find_focus(focus_scan(best=14.0))
    check("the focus beyond the range: the end recommended, with a warning to extend it", outside["ok"]
          and outside["x"] >= 9.0 and any("END" in w for w in outside["warnings"]), outside)
    flat = focus_finder.find_focus(focus_scan(flat=True))
    check("no edge (noise only): no recommendation, with the reason", not flat["ok"] and "noise" in flat["why"], flat)

    # ---- the Data viewer
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ui import viewer as viewer_module
    view = viewer_module.ViewerWindow()
    view.follow.setChecked(False)
    points = focus_scan()
    view._handle("start", {"view": "raster", "scan": "focus", "title": "Focus Scan", "total": len(points)})
    check("viewer: 'Find the focus' shown for a Focus scan", not view.find_focus.isHidden())
    for record in points:
        view._handle("point", dict(record))
    view._handle("end", {"scan": "focus", "state": "finished", "message": ""})
    chosen = view.points[view.number.value() - 1]
    moves = view.goto_moves()
    check("viewer, end of the Focus scan: the cursor on the recommended point (ZP S 2, at the edge)",
          chosen["x"] == 2.0 and abs(chosen["y"] - 0.05) < 0.005, (chosen["x"], chosen["y"]))
    check("viewer: the line under the image says it; 'Go to' offers ZP S at the fitted value",
          "Recommended focus: ZP S" in view.focus_note.text() and len(moves) == 1 and moves[0][0] == "ZP S"
          and abs(moves[0][1] - result["x"]) < 1e-3 and moves[0][1] != 2.0, (view.focus_note.text(), moves))
    check("viewer: the edge width of every step in the log", "edge width (S-Z) at each ZP S" in view.log.toPlainText())
    sent = []
    view.send_range = lambda request: sent.append(request)
    check("viewer: 'Refine around the focus' shown (steps of 1)", not view.refine_focus.isHidden())
    view.refine_focus.click()
    check("viewer: refine fills the Focus scan with the finer range", sent == [{"kind": "focus",
                                                                              "values": result["refine"]}], sent)
    other = next(p for p in view.points if p["x"] == -5.0 and p["iy"] == 3)
    view._select(view.points.index(other) + 1)
    check("viewer: another point chosen: 'Go to' gives that point's value", view.goto_moves() == [("ZP S", -5.0)],
          view.goto_moves())
    view._handle("start", {"view": "raster", "scan": "spem", "title": "SPEM", "total": 4})
    check("viewer: a SPEM: no 'Find the focus'", view.find_focus.isHidden() and not view.focus_note.text())
    view.close()
    app.processEvents()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
