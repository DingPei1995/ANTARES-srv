"""
Fewer typed inputs in Data acquisition (owner, 2026-12-16):

1. a rectangle drawn on the Data viewer's SPEM image fills a scan window (nothing moves): the SPEM of the same image
   type (fine: PI X x PI Y; rough: S-T x S-Z) over it, or a Focus scan along its longer side (the other piezo axis
   fixed at its middle); the image widget's drag (a short click stays a click);
5. the polarisation of "Add photon energy / polarisation..." is a drop-down of the undulator in use, the
   polarisations without flux at the energy typed greyed out;
and the Photon Energy scan: its energy window follows hv (moved by hv - hv initial, the default), or with the gold
Fermi-edge calibration by E_F(hv) - E_F(hv initial) (refused while not measured); each NeXus frame records
Energy_shift_eV and, with the calibration, Fermi_level_KE; not following hv: the same window at every hv.

    QT_QPA_PLATFORM=offscreen python tests/test_scan_inputs.py
"""
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_inputs_")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
os.environ["ANTARES_LIVE_DIR"] = os.path.join(TMP, "_live")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import h5py                                                             # noqa: E402

from acquisition import engine, modes                                   # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.backend_sim import SimBackend                         # noqa: E402

CHECKS = []
REGION = {"enabled": True, "mode": "Swept", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "low_energy": 90.0,
          "high_energy": 92.0, "energy_step": 0.5, "fix_energy": 91.0, "step_time_ms": 10, "n_scans": 1}


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def config(points=None):
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["local_storage"]["folder"] = os.path.join(TMP, "local_data")
    cfg["a1soft"]["folder"] = os.path.join(TMP, "A1Soft")
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    cfg["photon_energy_calibration"] = {"points": points or []}
    return modes.apply_mode(cfg)


class Backend(SimBackend):
    def write_attribute(self, device, attribute, value):
        SimBackend.write_attribute(self, device, attribute, value)
        with self._lock:
            self._moving.pop(device.lower(), None)


def run_phd(params, points=None):
    """A Photon Energy scan in simulation; (status, manager, the regions sent to the analyser)."""
    backend = Backend(None, snapshot=False)
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    manager = engine.ScanManager(gw, config(points))
    engine.LIVE_DIR = os.path.join(TMP, "_live")
    engine.RESULTS = os.path.join(TMP, "results")
    from acquisition import analyser
    sent = []
    original = analyser.SimulatedAnalyser.configure

    def configure(self, region, detector=None):
        sent.append(dict(region))
        return original(self, region, detector)
    analyser.SimulatedAnalyser.configure = configure
    try:
        manager.start("photon_energy", dict({"hv_start": 100.0, "hv_end": 104.0, "hv_step": 2.0, "optic": "None",
                                             "regions": [dict(REGION)]}, **params))
        end = time.time() + 120
        while manager.is_busy() and time.time() < end:
            time.sleep(0.05)
    finally:
        analyser.SimulatedAnalyser.configure = original
    return manager.status(), manager, sent


def newest_nexus():
    folder = os.environ["ANTARES_NEXUS_DIR"]
    files = sorted(os.listdir(folder), key=lambda n: os.path.getmtime(os.path.join(folder, n)))
    return os.path.join(folder, files[-1])


def frames(path):
    out = []
    with h5py.File(path, "r") as fh:
        for name in fh:
            mbs = fh[name].get("MBS_0_0")
            if mbs is not None:
                out.append({k: float(mbs[k][()]) for k in ("hv", "Escale_Min_1", "Energy_shift_eV", "Fermi_level_KE")
                            if k in mbs})
    return sorted(out, key=lambda f: f["hv"])


def photon_energy_tests():
    status, manager, sent = run_phd({})
    lows = [r["low_energy"] for r in sent]
    check("Photon Energy, default: the window follows hv (low 90, 92, 94 at hv 100, 102, 104)",
          status["state"] == "finished" and lows == [90.0, 92.0, 94.0], (status, lows))
    check("the scan log says how the window moves", "moved at each hv by hv - hv initial" in
          "\n".join(manager._status["log"]))
    got = frames(newest_nexus())
    check("NeXus: each frame records Energy_shift_eV (0, 2, 4), no Fermi_level_KE without the calibration",
          [f.get("Energy_shift_eV") for f in got] == [0.0, 2.0, 4.0] and not any("Fermi_level_KE" in f for f in got),
          got)
    status, manager, sent = run_phd({"follow_hv": False})
    check("not following hv: the same window at every hv (as before)", status["state"] == "finished"
          and {r["low_energy"] for r in sent} == {90.0}, [r["low_energy"] for r in sent])
    try:
        run_phd({"fermi_calibration": True})
        refused = ""
    except engine.ScanError as exc:
        refused = str(exc)
    check("the gold calibration ticked but not measured: refused, saying to measure it", "not measured yet" in refused
          and "Measure it first" in refused, refused)
    # the gold Fermi edge: E_F(hv) = hv - 4.3 at 100 eV, a monochromator 2 % off (+0.02 per eV)
    points = [[90.0, 85.5], [110.0, 106.1]]
    status, manager, sent = run_phd({"fermi_calibration": True}, points)
    expect = [90.0 + (85.5 + 1.03 * (hv - 90.0)) - (85.5 + 1.03 * 10.0) for hv in (100.0, 102.0, 104.0)]
    lows = [r["low_energy"] for r in sent]
    check("with the calibration: the window moves by E_F(hv) - E_F(hv initial) (2.06 per 2 eV)",
          status["state"] == "finished" and all(abs(a - b) < 1e-6 for a, b in zip(lows, expect)), (lows, expect))
    got = frames(newest_nexus())
    check("NeXus: each frame records Fermi_level_KE (the calibration at its hv)",
          all(abs(f["Fermi_level_KE"] - (85.5 + 1.03 * (f["hv"] - 90.0))) < 1e-6 for f in got), got)
    # ARPES viewer's reader (the copy of the Beamtime Assistant): the frames referred to the measured Fermi level
    sys.path.insert(0, os.path.join(ROOT, "..", "beamtime_assistant", "src"))
    try:
        from beamtime_assistant._vendor.arpes_viewer.loader.beamlines import antares as reader
    except ImportError as exc:
        check("ARPES viewer's reader importable", False, exc)
        return
    scan = reader.load_soleil_nxs(newest_nexus(), "Phd_*")
    check("ARPES viewer reads the new file as a kz map", scan.kind == "kz_map" and scan.value.shape[0] == 3,
          (scan.kind, getattr(scan.value, "shape", None)))
    if hasattr(reader, "_phd_fermi_level"):
        check("ARPES viewer: referred to the measured Fermi level", "measured Fermi level" in
              scan.info.get("antares.energy_reference", ""), scan.info.get("antares.energy_reference"))


def ui_tests():
    from PyQt5.QtCore import QPoint, Qt
    from PyQt5.QtWidgets import QApplication, QDialog
    from config import settings as settings_module
    from tango_access import interlock
    from tango_access.poller import Poller
    from ui import acquisition as acquisition_module
    from ui import app as app_module
    from ui import viewer as viewer_module
    from ui.imageview import ImageView
    app = QApplication.instance() or QApplication([])
    import numpy as np

    # ---- the image widget: no tool -> a click is the cursor (a drag draws nothing); a tool -> it draws, no cursor
    view = ImageView()
    view.resize(400, 300)
    view.set_data(np.arange(100.0).reshape(10, 10), [0.0, 1.0, 10], [0.0, 1.0, 10], "PI X", "PI Y")
    view.show()
    got, clicks = [], []
    view.dragged.connect(lambda *a: got.append(a))
    view.clicked.connect(lambda x, y: clicks.append((x, y)))
    area = view._area()

    def at(fx, fy):
        return QPoint(int(area.left() + fx * area.width()), int(area.bottom() - fy * area.height()))
    from PyQt5.QtCore import QEvent
    from PyQt5.QtGui import QMouseEvent

    def send(kind, pos, buttons):
        QApplication.sendEvent(view, QMouseEvent(kind, pos, Qt.LeftButton, buttons, Qt.NoModifier))

    def drag(p, q):
        send(QEvent.MouseButtonPress, p, Qt.LeftButton)
        send(QEvent.MouseMove, q, Qt.LeftButton)
        send(QEvent.MouseButtonRelease, q, Qt.NoButton)
    drag(at(0.2, 0.2), at(0.7, 0.6))
    check("image without a tool: the press is the cursor, a drag draws nothing", len(clicks) == 1 and not got,
          (clicks, got))
    view.set_draw("box")
    drag(at(0.2, 0.2), at(0.7, 0.6))
    # the picture spans -0.5 .. 9.5 (half a pixel beyond the centres): 20 % -> 1.5, 70 % -> 6.5, 60 % -> 5.5
    check("box tool: the box's corners in axis units, and the cursor NOT moved", len(got) == 1 and len(clicks) == 1
          and abs(got[0][0] - 1.5) < 0.1 and abs(got[0][2] - 6.5) < 0.1 and abs(got[0][1] - 1.5) < 0.1
          and abs(got[0][3] - 5.5) < 0.1, (got, clicks))
    view.set_draw("line")
    drag(at(0.2, 0.3), at(0.8, 0.4))                    # mostly horizontal: made horizontal
    drag(at(0.5, 0.1), at(0.55, 0.9))                   # mostly vertical: made vertical
    check("line tool: forced horizontal / vertical (the other coordinate of both ends the same)", len(got) == 3
          and got[1][1] == got[1][3] and abs(got[1][2] - got[1][0]) > 4 and got[2][0] == got[2][2]
          and abs(got[2][3] - got[2][1]) > 6, got[1:])
    view.close()

    # ---- the requests: a box (the next region, SPEM and Focus alike) and a line (a Focus scan)
    box = viewer_module.box_request("spem", "PI X", "PI Y", (150.0, 154.0), (140.0, 160.0))
    check("box on a fine SPEM: the next fine SPEM over it", box == {"kind": "spem", "values": {
        "mode": "fine", "x_from": 140.0, "x_to": 150.0, "y_from": 154.0, "y_to": 160.0}}, box)
    box = viewer_module.box_request("focus", "ZP S", "S-Z", (2.0, 0.1), (1.0, -0.1))
    check("box on a Focus image: the next Focus scan (optic range, the range across the beam)", box == {
        "kind": "focus", "values": {"x_from": 1.0, "x_to": 2.0, "y_from": -0.1, "y_to": 0.1, "y_axis": "S-Z"}}, box)
    line = viewer_module.line_request("PI X", "PI Y", (150.0, 157.0), (140.0, 157.0))
    check("line on a fine SPEM (horizontal): a Focus scan along PI X from the first point to the second, PI Y fixed",
          line == {"kind": "focus", "values": {"y_axis": "PI X", "y_from": 150.0, "y_to": 140.0, "piy_fixed": 157.0}},
          line)

    # ---- the Data viewer: one button per tool; draw -> "Send parameters to scan" -> sent; cancel
    viewer = viewer_module.ViewerWindow()
    viewer.follow.setChecked(False)
    viewer._handle("start", {"view": "raster", "scan": "spem", "title": "SPEM", "total": 9})
    for k in range(9):
        viewer._handle("point", {"ix": k // 3, "iy": k % 3, "nx": 3, "ny": 3, "x": 140.0 + k // 3, "y": 150.0 + k % 3,
                                 "x_label": "PI X", "y_label": "PI Y", "total": float(k)})
    viewer._raster_tick()
    sent = []
    viewer.send_range = lambda request: sent.append(request)
    shown = not viewer.box_button.isHidden() and not viewer.line_button.isHidden()
    viewer.box_button.click()
    armed = viewer.raster.drag_mode == "box" and viewer.box_button.text() == "Cancel (box)" \
        and not viewer.line_button.isEnabled()
    viewer._drawn(140.0, 150.0, 141.0, 152.0)
    ready = viewer.box_button.text() == "Send parameters to scan"
    viewer.box_button.click()
    check("viewer, SPEM: 'Next region (box)' -> draw -> 'Send parameters to scan' -> sent; then back to the cursor",
          shown and armed and ready and sent == [{"kind": "spem", "values": {"mode": "fine", "x_from": 140.0,
                                                                             "x_to": 141.0, "y_from": 150.0,
                                                                             "y_to": 152.0}}]
          and viewer.raster.drag_mode is None and viewer.box_button.text() == "Next region (box)", (sent,))
    viewer.line_button.click()
    viewer.line_button.click()
    check("viewer: a tool clicked again before drawing is cancelled", viewer.raster.drag_mode is None
          and viewer.line_button.text() == "Focus line" and len(sent) == 1)
    viewer._handle("start", {"view": "raster", "scan": "focus", "title": "Focus", "total": 4})
    for k in range(4):
        viewer._handle("point", {"ix": k // 2, "iy": k % 2, "nx": 2, "ny": 2, "x": 1.0 + k // 2, "y": 0.1 * (k % 2),
                                 "x_label": "ZP S", "y_label": "S-Z", "total": float(k)})
    viewer._raster_tick()
    check("viewer, Focus image: 'Next region (box)' offered, no 'Focus line'", not viewer.box_button.isHidden()
          and viewer.line_button.isHidden())
    viewer.close()

    # ---- the coordinates sent back are the motors': real mouse events on the drawn image (swapped / reversed)
    def press_drag(widget, p, q):
        for kind, pos, buttons in ((QEvent.MouseButtonPress, p, Qt.LeftButton), (QEvent.MouseMove, q, Qt.LeftButton),
                                   (QEvent.MouseButtonRelease, q, Qt.NoButton)):
            QApplication.sendEvent(widget, QMouseEvent(kind, pos, Qt.LeftButton, buttons, Qt.NoModifier))

    def screen(raster, h, v):
        """The screen point of the picture's axis values (h across, v up), whatever the inversions."""
        area = raster._area()
        x0, x1 = raster._extent(raster.x_axis)
        y0, y1 = raster._extent(raster.y_axis)
        return QPoint(int(round(raster._px(area, h, x0, x1))), int(round(raster._py(area, v, y0, y1))))

    def close(values, expected, tolerance):
        return all(abs(float(values[k]) - v) <= tolerance for k, v in expected.items())
    viewer = viewer_module.ViewerWindow()
    viewer.follow.setChecked(False)
    viewer.resize(1300, 900)
    viewer.show()
    viewer._handle("start", {"view": "raster", "scan": "focus", "title": "Focus", "total": 21 * 21})
    for ix in range(21):
        for iy in range(21):
            viewer._handle("point", {"ix": ix, "iy": iy, "nx": 21, "ny": 21, "x": 1.0 + 0.1 * ix, "y": -0.1 + 0.01 * iy,
                                     "x_label": "ZP S", "y_label": "S-Z", "total": float(ix + iy)})
    viewer._raster_tick()
    app.processEvents()
    swapped = viewer._raster_swap and viewer.raster.labels[0] == "S-Z" and viewer.raster.labels[1] == "ZP S"
    viewer.send_range = lambda request: None
    viewer.box_button.click()
    press_drag(viewer.raster, screen(viewer.raster, -0.05, 1.5), screen(viewer.raster, 0.05, 2.5))
    focus_box = (viewer._pending or {}).get("values") or {}
    check("Focus image: the optic (ZP S) drawn vertical; a box drawn on it gives ZP S 1.5 .. 2.5 and S-Z -0.05 .. "
          "0.05 (the motors, not the screen)", swapped and close(focus_box, {"x_from": 1.5, "x_to": 2.5, "y_from": -0.05,
                                                                             "y_to": 0.05}, 0.03),
          (viewer.raster.labels, focus_box))
    viewer.box_button.click()                           # sent (to nothing here)
    viewer._handle("start", {"view": "raster", "scan": "spem", "title": "SPEM", "total": 441})
    for ix in range(21):
        for iy in range(21):
            viewer._handle("point", {"ix": ix, "iy": iy, "nx": 21, "ny": 21, "x": 140.0 + 0.5 * ix,
                                     "y": 150.0 + 0.25 * iy, "x_label": "PI X", "y_label": "PI Y", "total": float(ix)})
    viewer._raster_tick()
    app.processEvents()
    reversed_x = viewer.raster.inverted[0]
    viewer.box_button.click()
    press_drag(viewer.raster, screen(viewer.raster, 141.0, 151.0), screen(viewer.raster, 143.0, 152.5))
    spem_box = (viewer._pending or {}).get("values") or {}
    check("fine SPEM (PI X drawn reversed): a box gives PI X 141 .. 143, PI Y 151 .. 152.5",
          reversed_x and close(spem_box, {"x_from": 141.0, "x_to": 143.0, "y_from": 151.0, "y_to": 152.5}, 0.06),
          (reversed_x, spem_box))
    viewer.box_button.click()

    # ---- scans stopped part-way: nothing fails
    viewer._handle("start", {"view": "raster", "scan": "focus", "title": "Focus", "total": 21 * 41})
    sys.argv = ["x"]
    import tests.test_focus_finder as F
    half = [p for p in F.focus_scan() if p["ix"] < 10]
    for record in half:
        viewer._handle("point", dict(record))
    try:
        viewer._handle("end", {"scan": "focus", "state": "stopped", "message": "Stopped by the user"})
        stopped_ok = bool(viewer.focus_note.text())
    except Exception as exc:                            # noqa: BLE001
        stopped_ok = exc
    check("a Focus scan stopped after 10 of 21 optic steps: the recommendation (or its reason) given, no error",
          stopped_ok is True, (stopped_ok, viewer.focus_note.text()))
    viewer._handle("start", {"view": "raster", "scan": "spem", "title": "SPEM", "total": 441})
    for k in range(200):                                # stopped in the middle of a line
        viewer._handle("point", {"ix": k // 21, "iy": k % 21, "nx": 21, "ny": 21, "x": 140.0 + 0.5 * (k // 21),
                                 "y": 150.0 + 0.25 * (k % 21), "x_label": "PI X", "y_label": "PI Y",
                                 "total": float(k)})
    viewer._handle("end", {"scan": "spem", "state": "stopped", "message": ""})
    viewer._raster_tick()
    app.processEvents()
    viewer.box_button.click()
    try:
        press_drag(viewer.raster, screen(viewer.raster, 141.0, 151.0), screen(viewer.raster, 142.0, 152.0))
        partial = (viewer._pending or {}).get("kind") == "spem"
    except Exception as exc:                            # noqa: BLE001
        partial = exc
    check("a SPEM stopped half-way: the box still works", partial is True, partial)
    viewer.close()

    # ---- what a rectangle gives
    fine = viewer_module.drag_requests("PI X", "PI Y", (140.0, 160.0), (150.0, 154.0))
    check("fine SPEM rectangle: a fine SPEM over it, and a Focus scan along PI X (the longer side), PI Y fixed at 157",
          fine[0][1] == {"kind": "spem", "values": {"mode": "fine", "x_from": 140.0, "x_to": 150.0, "y_from": 154.0,
                                                    "y_to": 160.0}}
          and fine[1][1] == {"kind": "focus", "values": {"y_axis": "PI X", "y_from": 140.0, "y_to": 150.0,
                                                         "piy_fixed": 157.0}}, fine)
    rough = viewer_module.drag_requests("S-T", "S-Z", (1.0, -0.5), (1.2, 0.5))
    check("rough SPEM rectangle: a rough SPEM over it; Focus along S-Z (S-T stays)",
          rough[0][1]["values"] == {"mode": "rough", "x_from": 1.0, "x_to": 1.2, "y_from": -0.5, "y_to": 0.5}
          and rough[1][1]["values"] == {"y_axis": "S-Z", "y_from": -0.5, "y_to": 0.5} and "S-T stays" in rough[1][0],
          rough)

    # ---- Data acquisition fills the window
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
    win = acquisition_module.AcquisitionWindow(ctx)
    ctx.main = win
    def number(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return value
    page = win.range_request(fine[0][1])
    values = {k: number(v) for k, v in (page.form.values() if page is not None else {}).items()}
    check("Data acquisition: the SPEM window filled (fine, 140..150 x 154..160)", values.get("mode") == "fine"
          and values.get("x_from") == 140.0 and values.get("x_to") == 150.0 and values.get("y_from") == 154.0
          and values.get("y_to") == 160.0, {k: values.get(k) for k in ("mode", "x_from", "x_to", "y_from", "y_to")})
    page = win.range_request(fine[1][1])
    values = {k: number(v) for k, v in (page.form.values() if page is not None else {}).items()}
    check("Data acquisition: the Focus window filled (fast axis PI X 140..150, PI Y fixed 157)",
          values.get("y_axis") == "PI X" and values.get("y_from") == 140.0 and values.get("y_to") == 150.0
          and values.get("piy_fixed") == 157.0, {k: values.get(k) for k in ("y_axis", "y_from", "y_to", "piy_fixed")})

    # ---- Beamline Alignment: M1A from / to = M1A now -+ 500, 50 steps
    gw.backend._written[("i12-m-c02/op/mir1-mt_rz.2", "position")] = 1234.5
    align = win.ensure_page("beamline_alignment")
    end = time.time() + 15
    while time.time() < end and not getattr(align, "_m1a_filled", False):
        app.processEvents()
        time.sleep(0.05)
    values = {k: number(v) for k, v in align.form.values().items()} if align is not None else {}
    check("Beamline Alignment opens with M1A now -+ 500 (734.5 .. 1734.5) and 50 steps",
          values.get("m1a_from") == 734.5 and values.get("m1a_to") == 1734.5 and values.get("n_steps") == 50,
          {k: values.get(k) for k in ("m1a_from", "m1a_to", "n_steps")})
    align.form.set_values({"m1a_from": "0", "m1a_to": "1"})
    align.m1a_around(2000.0)
    values = {k: number(v) for k, v in align.form.values().items()}
    check("its button: around the M1A given (2000 -> 1500 .. 2500)", values.get("m1a_from") == 1500.0
          and values.get("m1a_to") == 2500.0, values)

    # ---- the polarisation drop-down
    queue = win.ensure_page("@custom")
    interlock_obj = getattr(gw, "interlock", None)
    seen = {}

    def exec_(dialog):
        _dialog, energy, combo = queue.beam_dialog
        seen["names"] = [combo.itemData(i) for i in range(combo.count())]
        seen["texts"] = [combo.itemText(i) for i in range(combo.count())]
        energy.setText("50")
        seen["enabled"] = {combo.itemData(i): combo.model().item(i).isEnabled() for i in range(combo.count())}
        combo.setCurrentIndex(combo.findData("CR"))
        return QDialog.Accepted
    original = acquisition_module.QDialog.exec_
    acquisition_module.QDialog.exec_ = exec_
    warning = acquisition_module.QMessageBox.warning
    acquisition_module.QMessageBox.warning = staticmethod(lambda *a, **k: acquisition_module.QMessageBox.Yes)
    try:
        if interlock_obj is not None:                   # HU60 in use, without writing the state file
            interlock_obj.selected = lambda group: "HU60" if group == "undulator" else None
        queue.manager.current_polarisation = lambda undulator=None: "LH"     # read from the undulator now
        queue.add_beam()
    finally:
        acquisition_module.QDialog.exec_ = original
        acquisition_module.QMessageBox.warning = warning
    chosen = interlock_obj.selected("undulator") if interlock_obj is not None else None
    check("polarisation: the one now first ('LH (now)': nothing changed), then the others of the undulator in use; "
          "no TILT0", seen.get("names") and seen["names"][0] == "" and seen["texts"][0] == "LH (now)"
          and seen["names"][1:] == ["LV", "CL", "CR"], (chosen, seen.get("texts")))
    if chosen == "HU60":
        check("polarisation: no flux at 50 eV on HU60 -> greyed out", seen["enabled"].get("LV") is False
              and seen["enabled"].get("CR") is False and seen["enabled"].get("") is True, seen.get("enabled"))
    added = queue.items[-1]["parameters"] if queue.items else {}
    check("polarisation: the chosen one goes into the step (CR at 50 eV, or unchanged when greyed)",
          added.get("energy") == "50" and added.get("polarisation") in ("CR", ""), added)
    win.force_close = True
    win.close()
    poller.stop()
    app.processEvents()


def main():
    photon_energy_tests()
    ui_tests()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
