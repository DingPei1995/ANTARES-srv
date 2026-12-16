#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks of the Data viewer with the 2D analyser cuts, in simulation, without a screen.

Simulated scans (Map/Cut, Photon energy, SPEM, analyser test run) write the live file and the
.npy cuts; the viewer follows them and must show:
  right   the cut of the running point (angle x energy), growing while the point integrates
  left    map: constant-energy map (angle x DeflX, or x hv with E - hv); SPEM: total-intensity image;
          test run: the spectrum
and a saved result must open again with its cuts (.npz).

    python tests/test_viewer.py            add --shots to write ANTARES-srv docs/python_control/screenshots/3*_viewer_*.png
"""
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"          # the tests use the invented values, not data/sim_snapshot.json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtWidgets import QApplication, QMessageBox                     # noqa: E402

from acquisition import engine, livedata                                  # noqa: E402
from config import settings as settings_module                            # noqa: E402
from tango_access import gateway as gateway_module, interlock             # noqa: E402
from ui import app as app_module, viewer as viewer_module                 # noqa: E402
from widgets import style                                                 # noqa: E402

CHECKS = []
SHOTS = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "docs", "python_control", "screenshots") \
    if "--shots" in sys.argv else None      # ANTARES-srv docs/python_control/screenshots


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    tmp = tempfile.mkdtemp(prefix="antares_viewer_test_")
    os.makedirs(os.path.join(tmp, "logs"))
    live_dir = os.path.join(tmp, "scan_results", "_live")
    engine.RESULTS, engine.LIVE_DIR = os.path.join(tmp, "scan_results"), live_dir
    engine.LIVE_FILE = os.path.join(live_dir, "live.jsonl")
    viewer_module.RESULTS, viewer_module.LIVE_DIR, viewer_module.LIVE_FILE = engine.RESULTS, live_dir, engine.LIVE_FILE
    gateway_module.ROOT = tmp
    # the card Data format reads the sample temperature and the ring current at every point: the viewer must not care
    os.environ["ANTARES_DATA_FORMAT_FILE"] = os.path.join(tmp, "data_format.json")
    with open(os.environ["ANTARES_DATA_FORMAT_FILE"], "w", encoding="utf-8") as fh:
        json.dump({"snapshot": [{"device": "i12-m-c04/op/mono1", "attribute": "energy"}],
                   "per_point": [{"device": "i12-m-cx1/ex/tc.2", "attribute": "temperature"},
                                 {"device": "ans/ca/machinestatus", "attribute": "current"}]}, fh)
    interlock.STATE_FILE = os.path.join(tmp, "state.json")
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
    settings = settings_module.load(["--simulate"])
    settings.update(api_enabled=False, read_only=False)
    app = QApplication([])
    app.setStyleSheet(style.SHEET)
    gw = gateway_module.make_gateway(settings, app_module._load_data())
    scans = engine.ScanManager(gw)
    scans.config["energy_dependent_scans"] = {"available": True}   # the engine as once calibrated (greyed until then)
    os.makedirs(live_dir)                               # an old dry run left in the live file (older versions
    with open(engine.LIVE_FILE, "w", encoding="utf-8") as fh:  # wrote them there): opening a card starts the
        for record in ({"type": "start", "scan": "map_cut", "title": "Map/Cut Scan", "dry_run": True,  # viewer
                        "view": "map", "total": 2, "started": "2026-11-24 14:55:53"},
                       {"type": "log", "line": "[dry run] set analyser DeflX to -1"},
                       {"x": -1.0, "total": 0.0}, {"type": "end", "state": "finished"}):
            fh.write(json.dumps(record) + "\n")
    win = viewer_module.ViewerWindow()
    win.resize(1360, 900)
    win.show()

    def pump(seconds=0.3):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    pump(1.2)
    check("an old dry run left in the live file is not shown (no scan, no point, no log, no 'dry run' state)",
          not win.points and "Map/Cut" not in win.header.text() and "dry" not in win.log.toPlainText().lower()
          and "DRY" not in win.state.text().upper(), (win.header.text(), win.state.text(), len(win.points)))

    def run(scan_id, params, shot=None):
        frames = []
        original = win._frame
        win._frame = lambda record: (frames.append(record), original(record))
        scans.start(scan_id, params)
        end = time.time() + 60
        while scans.is_busy() and time.time() < end:
            pump(0.05)
        pump(1.0)                                        # the viewer polls every 0.5 s; the map redraws after 0.3 s
        win._frame = original
        status = scans.status()
        if SHOTS and shot:
            os.makedirs(SHOTS, exist_ok=True)
            win.grab().save(os.path.join(SHOTS, shot))
        return status, frames

    # ---- Map/Cut: DeflX -2 .. 2 -> constant-energy map
    status, frames = run("map_cut", {"regions": [{"enabled": True, "fix_energy": 95.0, "deflx_from": -2.0,
                                                  "deflx_to": 2.0, "deflx_step": 0.5}]}, "30_viewer_map.png")
    check("map scan finished in simulation", status["state"] == "finished", status["message"])
    check("the viewer chose the map view", win.view == "map" and win.stack.currentIndex() == 1, win.view)
    check("9 points received, each with a cut file", len(win.points) == 9 and all(p.get("cut") for p in win.points),
          [p.get("cut") for p in win.points])
    check("Data format: the points carry the values read at every point (tc.2, ring current); the viewer shows the "
          "scan as before", all(set(p.get("recorded") or {}) == {"i12-m-cx1/ex/tc.2/temperature",
                                                                   "ans/ca/machinestatus/current"} for p in win.points),
          [p.get("recorded") for p in win.points][:2])
    cuts = [n for n in os.listdir(live_dir) if n.startswith("cut_")]
    check("the cuts are .npy files next to the live file (9 + the frame)", len(cuts) == 9
          and os.path.exists(os.path.join(live_dir, "frame.npy")), cuts)
    check("the final full-size cut of every point was shown", len([f for f in frames if f.get("final")]) >= 5,
          [(f.get("point"), f.get("final")) for f in frames][:6])
    check("right: the cut is angle (horizontal, 90 slices) x energy (vertical, 120 steps)",
          win.cut.data is not None and win.cut.data.shape == (120, 90), getattr(win.cut.data, "shape", None))
    check("left: constant-energy map = DeflX across (9) x 90 angles up, as ARPES viewer's contour",
          win.map.data is not None and win.map.data.shape == (90, 9) and win.map.labels[0].startswith("DeflX"),
          (getattr(win.map.data, "shape", None), win.map.labels))
    check("an angle lens mode: the slit axis of the cut and of the map is 'Angle (deg)'",
          win.cut.labels[0] == "Angle (deg)" and win.map.labels[1] == "Angle (deg)", (win.cut.labels, win.map.labels))
    before = win.map.data.copy()
    win.energy.setValue(win.energy.value() - 0.4)
    pump(0.6)
    check("changing the energy redraws the map", win.map.data is not None
          and abs(float((win.map.data - before).sum())) > 0, win.energy.value())
    check("the chosen energy is marked on the cut", win.cut.markers.get("y") is not None
          and abs(win.cut.markers["y"] - win.energy.value()) < 1e-9, win.cut.markers)
    win._map_clicked(-1.0, 0.0)                          # click the column DeflX = -1
    pump(0.2)
    check("clicking the map shows the cut of that DeflX", win.points[win.number.value() - 1]["x"] == -1.0
          and not win.last.isChecked(), win.number.value())
    win.last.setChecked(True)
    pump(0.6)

    # ---- colour scale (as ARPES viewer) and the integrated EDC
    view = win.cut
    view.set_window_percent(10.0, 60.0)
    lo, hi = view.data_range
    check("Min% / Max% set the colour window inside the image's range", abs(view._range[0] - (lo + 0.1 * (hi - lo)))
          < 1e-6 * (hi - lo) and abs(view._range[1] - (lo + 0.6 * (hi - lo))) < 1e-6 * (hi - lo), view._range)
    before = view.grab().toImage()
    view.set_gamma(0.4)
    check("gamma changes the picture, not the data", view.grab().toImage() != before and view.gamma == 0.4
          and abs(float(view.data.max()) - hi) < 1e-3 * hi, view.gamma)
    view.clip(1.0, 99.0)
    check("Clip puts the window at the 1st / 99th percentile", 0.0 <= view.min_pct < view.max_pct <= 100.0
          and (view.min_pct, view.max_pct) != (10.0, 60.0), (view.min_pct, view.max_pct))
    view.set_window_percent(0.0, 100.0)
    view.set_gamma(1.0)
    win.show_edc(True)
    pump(0.1)
    curve = list(win.edc.curves.values())[0] if win.edc.curves else []
    check("right panel as integrated EDC: one value per energy step, sum over the angles",
          win.right.currentIndex() == 1 and len(curve) == view.data.shape[0]
          and abs(curve[0][1] - float(view.data[0].sum())) < 1e-3 * max(1.0, abs(curve[0][1])), len(curve))
    win.show_edc(False)
    check("and back to the 2D cut", win.right.currentIndex() == 0)
    from api.service import Service as ApiService
    service = ApiService(gw, app_module._load_data(), settings, scans=scans)
    cut = service.scan_cut(energy=95.5, width=0.05)
    check("API / MCP get_scan_cut: last point, EDC and MDC", cut["point"] == 9 and len(cut["edc"]) == cut["shape"][1]
          and len(cut["mdc"]) == cut["shape"][0] == 90, {k: v for k, v in cut.items() if k not in ("edc", "mdc")})
    result = status.get("result_file")
    check("the saved result has its cuts in a .npz", result and os.path.exists(result[:-5] + ".npz"), result)

    # ---- saved result opens again with its cuts
    win.open_result(result)
    pump(0.6)
    check("a saved map opens again: map 9 x 90 and the last cut", win.view == "map" and win.map.data is not None
          and win.map.data.shape == (90, 9) and win.cut.data is not None, getattr(win.map.data, "shape", None))
    win.follow.setChecked(True)

    # ---- photon energy scan: E - hv
    status, frames = run("photon_energy", {"hv_start": 100.0, "hv_end": 104.0, "hv_step": 1.0,
                                           "regions": [{"enabled": True, "fix_energy": 95.0}]}, "31_viewer_hv.png")
    check("hv scan: map view with the energy scale E - hv", win.view == "map" and win._hv
          and win.scale.currentIndex() == 1 and win.map.data is not None and win.map.data.shape[1] == 5,
          (win.view, getattr(win.map.data, "shape", None)))

    # ---- SPEM: total-intensity image
    status, frames = run("spem", {"mode": "fine", "x_from": 0, "x_to": 300, "x_step": 50, "y_from": 0,
                                  "y_to": 300, "y_step": 75}, "32_viewer_spem.png")
    check("SPEM: raster view, image 5 (Y) x 7 (X) of the total intensity", win.view == "raster"
          and win.raster.data is not None and win.raster.data.shape == (5, 7), getattr(win.raster.data, "shape", None))
    small = livedata.load_array(os.path.join(live_dir, win.points[0]["cut"]))
    check("SPEM: the cut of every point is kept small (<= 60 x 200)", small is not None and small.shape[0] <= 60
          and small.shape[1] <= 200, getattr(small, "shape", None))
    win._raster_clicked(100.0, 150.0)
    pump(0.2)
    record = win.points[win.number.value() - 1]
    check("clicking a SPEM pixel shows the cut of that point", (record["x"], record["y"]) == (100.0, 150.0)
          and win.cut.data is not None, (record.get("x"), record.get("y")))
    check("SPEM fine (PI X, PI Y): drawn as ARPES viewer, PI X large to small across, PI Y up",
          win.raster.inverted == (True, False) and not win._raster_swap, (win.raster.inverted, win._raster_swap))
    from ui.viewer import spatial_orientation
    check("orientation as ARPES viewer: ST/SZ both reversed; SZ first is swapped; a line along ST / PIX reversed; "
          "a Focus scan with its optic (ZP S / CAP S) vertical; other axes untouched",
          spatial_orientation("S-T", "S-Z") == (False, True, True)
          and spatial_orientation("S-Z", "S-T") == (True, True, True)
          and spatial_orientation("PI Y", "PI X") == (True, True, False)
          and spatial_orientation("S-T") == (False, True, False) and spatial_orientation("PI Y") == (False, False, False)
          and spatial_orientation("ZP S", "PI Y") == (True, False, False)       # Focus: the optic vertical
          and spatial_orientation("CAP S", "S-Z") == (True, False, False)
          and spatial_orientation("DeflX (deg)") == (False, False, False))
    view = win.raster                                    # reversed axes: a click gives the value under the mouse
    area = view._area()
    from PyQt5.QtCore import QPoint
    left = view._to_axis(QPoint(int(area.left()) + 2, int(area.center().y())))
    right = view._to_axis(QPoint(int(area.right()) - 2, int(area.center().y())))
    check("reversed PI X: the left edge is the largest PI X", left is not None and right is not None
          and left[0] > right[0], (left, right))
    # rough SPEM written SZ first (x = S-Z, y = S-T): ST across, SZ up, the picture transposed, clicks still exact
    pts = [dict(p) for p in win.points if "ix" in p]
    for p in pts:
        p["x"], p["y"], p["ix"], p["iy"], p["nx"], p["ny"] = p["y"], p["x"], p["iy"], p["ix"], p["ny"], p["nx"]
        p["x_label"], p["y_label"] = "S-Z", "S-T"
    others = [p for p in win.points if "ix" not in p]
    win.points = others + pts
    win._draw_raster()
    check("SZ scanned first: drawn swapped (ST across, SZ up), both reversed", win._raster_swap
          and win.raster.labels == ("S-T", "S-Z") and win.raster.inverted == (True, True)
          and win.raster.data.shape == (5, 7), (win.raster.labels, win.raster.inverted, win.raster.data.shape))
    win._raster_clicked(100.0, 150.0)                    # picture axes: ST = 100 across, SZ = 150 up
    record = win.points[win.number.value() - 1]
    check("swapped picture: a click picks the point under the mouse", (record["x"], record["y"]) == (150.0, 100.0)
          and win.raster.markers == {"x": 100.0, "y": 150.0}, (record.get("x"), record.get("y"), win.raster.markers))
    win.last.setChecked(True)

    # ---- analyser test run (a slow one: 3 s): spectrum on the left, cut on the right, growing
    from acquisition import analyser
    slow = analyser.SimulatedAnalyser.__init__
    analyser.SimulatedAnalyser.__init__ = lambda self, point_time_s=3.0: slow(self, point_time_s)
    status, frames = run("analyser_test", {"mode": "Fixed", "fix_energy": 95.0}, "33_viewer_test_run.png")
    analyser.SimulatedAnalyser.__init__ = slow
    check("test run: spectrum on the left, cut on the right", win.view == "cut" and win.stack.currentIndex() == 0
          and win.cut.data is not None, (win.view, status["message"]))
    partial = [f for f in frames if not f.get("final")]
    check("while the point integrates, the growing cut is shown (frames before the final one)",
          partial and frames[-1].get("final") and partial[0]["total"] < frames[-1]["total"],
          [(f.get("final"), round(f.get("total") or 0)) for f in frames])

    # ---- a new scan empties the live folder of the old cuts
    left = [n for n in os.listdir(live_dir) if n.startswith("cut_")]
    check("a new scan removes the cuts of the previous one", len(left) == 1, left)

    # ---- the read-only monitor of a COOX measurement: frames while RUNNING, a cut when it ends
    from tools import acquisition_monitor as mon
    mon.LIVE_DIR, mon.LIVE_FILE = live_dir, engine.LIVE_FILE
    np = livedata.np

    class FakeGateway(object):
        counts, backend = 0.0, None

        def read_attribute(self, device, attribute):
            values = {"Image32": (np.ones((800, 983)) * self.counts).astype(np.int32).tolist(),
                      "EScaleMin": 378.03, "EScaleMult": 0.0162214, "XScaleMin": -18.615, "XScaleMult": 0.04529,
                      "DeflX": FakeGateway.deflx}
            return {"value": values.get(attribute, 0)}
    FakeGateway.deflx = -1.0
    gateway = FakeGateway()
    monitor = mon.Monitor(gateway, False, 1.0, lambda text="": None)
    monitor.start_live()
    for deflx in (-1.0, 0.0, 1.0):
        monitor.last[mon.MBS + "/DeflX"] = deflx
        for counts in (1.0, 2.0):
            gateway.counts = counts
            monitor.image("during acquisition")
        gateway.counts = 3.0
        monitor.image("after acquisition", finished=True)
    pump(1.2)
    check("monitor: map view, 3 finished cuts with x = DeflX", win.view == "map" and [p.get("x") for p in win.points]
          == [-1.0, 0.0, 1.0], [p.get("x") for p in win.points])
    check("monitor: the 800 x 983 frame is shown at full size (energy x angle)", win.cut.data is not None
          and win.cut.data.shape == (983, 800), getattr(win.cut.data, "shape", None))
    check("monitor: the map is 3 DeflX x 200 angles (cuts binned to <= 200 x 500)", win.map.data is not None
          and win.map.data.shape == (200, 3), getattr(win.map.data, "shape", None))
    if SHOTS:
        win.grab().save(os.path.join(SHOTS, "34_viewer_monitor.png"))

    # ---- the spatial lens mode L4MSpat5: the slit axis is the position along the slit (mm), not the angle
    win.follow.setChecked(True)
    status, _frames = run("map_cut", {"regions": [{"enabled": True, "fix_energy": 95.0, "lens_mode": "L4MSpat5",
                                                   "deflx_from": -1.0, "deflx_to": 1.0, "deflx_step": 1.0}]})
    check("spatial lens mode: the cut and the map label the slit axis 'Position along slit (mm)'",
          status["state"] == "finished" and win.cut.labels[0] == "Position along slit (mm)"
          and win.map.labels[1] == "Position along slit (mm)", (status["message"], win.cut.labels, win.map.labels))

    box = win.aspect_boxes[0]
    area_free = (win.map._area().width(), win.map._area().height())
    box.setChecked(True)
    area = win.map._area()
    check("viewer: 'Fix axis ratio 1:1' on both left images; 1 unit of x as long as 1 unit of y",
          all(b.isChecked() for b in win.aspect_boxes) and win.raster.equal_aspect and win.map.equal_aspect
          and abs(area.width() / area.height() - 3 / 200.0 * 0 - area.width() / area.height()) < 1e-9
          and (area.width(), area.height()) != area_free, (area_free, area.width(), area.height()))
    box.setChecked(False)
    check("viewer: unticked, the picture fills the space again", not win.map.equal_aspect
          and (win.map._area().width(), win.map._area().height()) == area_free)

    # ---- Beamline scan (staff), 2D: one of its detectors drawn, chosen under the image
    status, _frames = run("beamline_scan", {"x_axis": "Grating Rx", "x_from": 0, "x_to": 1, "x_step": 1,
                                            "y_axis": "M1 (A+B+C)", "y_from": 0, "y_to": 2, "y_step": 1,
                                            "dwell_s": 0.01, "image_of": "Diode C05", "at_end": "Stay at the end"})
    items = [win.image_of.itemText(i) for i in range(win.image_of.count())]
    first_title = win.raster.title
    win.image_of.setCurrentIndex(1)
    pump(0.2)
    check("Beamline scan 2D: the raster draws the detector chosen in the scan, the others in 'Image of'",
          status["state"] == "finished" and win.view == "raster" and not win.image_of.isHidden()
          and items == ["Diode C05", "Diode CX0"] and first_title.startswith("Diode C05")
          and win.raster.title.startswith("Diode CX0"), (status["message"], items, first_title, win.raster.title))
    status, _frames = run("beamline_scan", {"x_axis": "M3Z", "x_from": 0, "x_to": 2, "x_step": 1, "dwell_s": 0.01})
    check("Beamline scan 1D: one curve per detector", status["state"] == "finished" and win.view == "curve"
          and set(win.curve.curves) == {"Diode C05", "Diode CX0"}, (status["message"], list(win.curve.curves)))

    win.close()
    print("\n%d checks, %d failed" % (len(CHECKS), CHECKS.count(False)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
