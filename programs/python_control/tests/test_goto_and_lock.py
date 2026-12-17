"""
Go to the cursor's position, and the inputs locked while a scan runs (owner, 2026-12-03):

- the Data viewer's "Go to ..." of the chosen point: SPEM both motors, Focus only the optic (ZP S / CAP S), only
  motors of config/acquisition.json; asked to the Data acquisition program, which asks, then runs the step "Go to
  position" (limits, anti-collision, read-only; nothing saved; the viewer's live file untouched);
- while a scan runs every input of the Data acquisition windows is greyed out and keeps its value; STOP (and Pause /
  Resume, the emergency buttons) stay usable; everything comes back at the end; the viewer's STOP and Go to.

    QT_QPA_PLATFORM=offscreen python tests/test_goto_and_lock.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="antares_goto_lock_")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
os.environ["ANTARES_LIVE_DIR"] = os.path.join(TMP, "live")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PyQt5.QtCore import QEvent                                         # noqa: E402
from PyQt5.QtWidgets import QApplication, QLineEdit, QMessageBox, QPushButton  # noqa: E402

from acquisition.engine import ScanManager                               # noqa: E402
from config import settings as settings_module                           # noqa: E402
from tango_access import gateway as gateway_module, interlock            # noqa: E402
from tango_access.poller import Poller                                   # noqa: E402
from ui import app as app_module                                         # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    os.makedirs(os.path.join(TMP, "logs"))
    gateway_module.ROOT = TMP
    interlock.STATE_FILE = os.path.join(TMP, "state.json")
    answers = []
    QMessageBox.question = staticmethod(lambda *a, **k: (answers.append(a[2]), QMessageBox.Yes)[1])
    QMessageBox.warning = staticmethod(lambda *a, **k: (answers.append(a[2]), QMessageBox.Ok)[1])
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    settings = settings_module.load(["--simulate"])
    settings.update(confirm_on_close=False, api_enabled=False, read_only=False)
    app = QApplication([])
    data = app_module._load_data()
    gw = gateway_module.make_gateway(settings, data)
    gw.interlock.state_file = interlock.STATE_FILE
    poller = Poller(gw, 0.25, 4, 20, 1)
    scans = ScanManager(gw)
    ctx = app_module.AppContext(settings, data, gw, poller, scans)
    ctx.bind_viewer = False
    ctx.staff_ok = True

    def pump(seconds=0.5):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            time.sleep(0.01)

    def wait_idle(limit=120):
        end = time.time() + limit
        while scans.is_busy() and time.time() < end:
            pump(0.1)
        pump(0.8)

    from ui.acquisition import AcquisitionWindow
    acq = AcquisitionWindow(ctx)
    ctx.main = acq
    acq.show()
    acq.open_key("spem")
    pump(0.8)
    spem = ctx.windows.get("acq:spem") or [w for k, w in ctx.windows.items() if "spem" in k][0]
    fields = [w for w in spem.findChildren(QLineEdit) if w.isEnabled() and not w.isReadOnly()]
    before = [f.text() for f in fields]
    stops = [b for b in spem.findChildren(QPushButton) if b.text() == "STOP"]

    # ---- the lock during a scan
    scans.start("spem", {"mode": "fine", "x_from": 0, "x_to": 100, "x_step": 50, "y_from": 0, "y_to": 100,
                         "y_step": 50})
    pump(1.0)
    check("a scan runs (simulation)", scans.is_busy(), scans.status()["state"])
    locked = [f for f in fields if f.isEnabled()]
    check("during the scan every field of the SPEM window is greyed out (%d fields)" % len(fields),
          fields and not locked, [f.text() for f in locked][:5])
    check("STOP stays usable", stops and all(b.isEnabled() for b in stops), [b.isEnabled() for b in stops])
    check("STOP SCAN and the emergency buttons of the launcher stay usable", acq.stop.isEnabled()
          and acq.header.stop_all.isEnabled(), (acq.stop.isEnabled(), acq.header.stop_all.isEnabled()))
    acq.open_key("@analyser")                           # a window opened during the scan is greyed out too
    pump(0.8)
    page = [w for k, w in ctx.windows.items() if "analyser" in k]
    sets = [b for b in page[0].findChildren(QPushButton) if b.text().startswith("Set")] if page else []
    open_fields = [w for w in page[0].findChildren(QLineEdit) if not w.isReadOnly()] if page else []
    check("the Analyser page opened during the scan: its fields and Set buttons greyed out too (%d, %d)"
          % (len(open_fields), len(sets)), (open_fields or sets) and not any(w.isEnabled() for w in open_fields + sets),
          [w.text() for w in open_fields + sets if w.isEnabled()][:5])
    answers.clear()
    acq.goto_request({"moves": [["PI X", 10.0]], "origin": "test"})
    check("Go to position during a scan: refused, nothing moved", answers and "scan is running" in answers[-1],
          answers[-1:])
    wait_idle()
    check("after the scan everything is usable again, the values unchanged",
          all(f.isEnabled() for f in fields) and [f.text() for f in fields] == before,
          ([f.isEnabled() for f in fields][:5], [f.text() for f in fields][:5], before[:5]))

    # ---- Go to position: asked, checked, moved; nothing saved; the viewer's live file untouched
    live = os.path.join(os.environ["ANTARES_LIVE_DIR"], "live.jsonl")
    stamp = os.path.getmtime(live) if os.path.exists(live) else None
    answers.clear()
    acq.message('goto:{"moves": [["PI X", 120.0], ["PI Y", 80.0]], "origin": "Data viewer: SPEM, point 7"}')
    pump(0.3)
    check("Go to: the question names the moves and where they come from", answers
          and "PI X" in answers[0] and "120" in answers[0] and "point 7" in answers[0], answers[:1])
    wait_idle()
    status = scans.status()
    cfg = scans.config["motors"]["axes"]
    pix = gw.read_attribute(cfg["PI X"]["device"], cfg["PI X"]["attribute"])["value"]
    piy = gw.read_attribute(cfg["PI Y"]["device"], cfg["PI Y"]["attribute"])["value"]
    check("Go to: PI X 120, PI Y 80 reached (step 'Go to position', finished)", status["state"] == "finished"
          and abs(pix - 120) < 0.01 and abs(piy - 80) < 0.01 and "moved to" in status["message"],
          (status["state"], status["message"], pix, piy))
    check("Go to: the Data viewer's live file is not touched (it keeps showing the SPEM)",
          (os.path.getmtime(live) if os.path.exists(live) else None) == stamp)
    answers.clear()
    acq.message('goto:{"moves": [["S-T", 99.0]]}')
    pump(0.3)
    check("Go to outside the limits: refused, nothing moved", any("outside the limits" in a for a in answers)
          and not scans.is_busy(), answers)

    # ---- the Data viewer: what Go to moves; STOP and Go to while a scan runs
    from ui import viewer as viewer_module
    win = viewer_module.ViewerWindow()
    win.follow.setChecked(False)
    win.scan_id = "spem"
    spem_point = {"x": 100.0, "y": 150.0, "x_label": "PI X", "y_label": "PI Y", "ix": 2, "iy": 3}
    check("viewer: SPEM point -> PI X and PI Y", win.goto_moves(spem_point) == [("PI X", 100.0), ("PI Y", 150.0)],
          win.goto_moves(spem_point))
    win.scan_id = "focus"
    focus_point = {"x": 1.234, "y": 50.0, "x_label": "ZP S", "y_label": "PI Y", "ix": 1, "iy": 0}
    check("viewer: Focus point -> only the optic (ZP S)", win.goto_moves(focus_point) == [("ZP S", 1.234)],
          win.goto_moves(focus_point))
    win.scan_id = "map_cut"
    check("viewer: DeflX is not a motor: nothing to go to",
          win.goto_moves({"x": -1.0, "x_label": "DeflX (deg)"}) == [])
    win.follow.setChecked(True)
    win.scan_id = "spem"
    win.points = [dict(spem_point, point=1)]
    win._set_state("running")
    check("viewer: during a scan STOP SCAN usable, Go to greyed out", win.stop_button.isEnabled()
          and not win.raster_goto.isEnabled(), (win.stop_button.isEnabled(), win.raster_goto.isEnabled()))
    win._set_state("finished")
    check("viewer: after the scan Go to the chosen point, STOP greyed out", not win.stop_button.isEnabled()
          and win.raster_goto.isEnabled() and "PI X 100" in win.raster_goto.text(),
          (win.stop_button.isEnabled(), win.raster_goto.text()))

    # ---- no hand moves of the main chamber motors during a scan (owner, 2026-12-17; acquisition/scan_guard.py)
    from acquisition import presets as presets_module, scan_guard, scan_lock
    from api.service import ApiError, Service
    from widgets.base import Scope
    os.environ["ANTARES_SCAN_LOCK_DIR"] = os.path.join(TMP, "lock")
    os.makedirs(os.environ["ANTARES_SCAN_LOCK_DIR"])
    told = []
    QMessageBox.information = staticmethod(lambda *a, **k: (told.append(a[2]), QMessageBox.Ok)[1])
    scope = Scope(gw, poller, acq, acq)
    st, slit = "i12-m-cx1/ex/sample-mt_st", "i12-m-c04/op/fent_v.1-mt_ec"
    service = Service(gw, data, dict(settings, agent_control_enabled=True), scans=scans, presets=ctx.presets)
    check("no scan: a main chamber motor can be set from a panel", scan_guard.running() is None
          and scope.write(acq, st, "position", 0.5), (scan_guard.running(), told[-1:]))
    token = scan_lock.acquire("Map/Cut Scan", program="Data acquisition (srv12)")
    check("a scan in ANOTHER program (the scan lock): seen", "Map/Cut Scan" in (scan_guard.running() or ""),
          scan_guard.running())
    del told[:]
    check("... a main chamber motor set from a panel: refused, said, nothing sent",
          not scope.write(acq, st, "position", 0.7) and told and "scan is running" in told[-1]
          and "NOT sent" in told[-1], told)
    check("... a command (Init) to a main chamber motor: refused",
          not scope.run_command(acq, st, "Init", ask=False))
    check("... STOP of a main chamber motor: sent", scope.run_command(acq, st, "Stop", ask=False))
    check("... a motor outside the main chamber (V slit gap): allowed", scope.write(acq, slit, "position", 0.1))
    try:
        ctx.presets.start("chamber", "remove_sample")
        refused = False
    except presets_module.PresetError as exc:
        refused = "scan is running" in str(exc)
    check("... the one-key position Go To Remove Sample: refused before anything moves",
          refused and not ctx.presets.is_busy())
    try:
        service.write_attribute(st, "position", 0.7)
        code = None
    except ApiError as exc:
        code = exc.status
    check("... the API / an agent writing a main chamber motor: refused (409)", code == 409, code)
    scan_lock.release(token)
    check("after the scan: the main chamber motor can be set again", scan_guard.running() is None
          and scope.write(acq, st, "position", 0.7))
    scans.start("spem", {"mode": "fine", "x_from": 0, "x_to": 100, "x_step": 50, "y_from": 0, "y_to": 100,
                         "y_step": 50})
    pump(0.3)
    busy = scans.is_busy()
    check("a scan of THIS program (simulation: no scan lock) also refuses a main chamber motor",
          not busy or ("in this program" in (scan_guard.running() or "")
                       and not scope.write(acq, st, "position", 0.9)), (busy, scan_guard.running()))
    scans.stop()
    wait_idle()
    os.environ.pop("ANTARES_SCAN_LOCK_DIR", None)

    for w in list(ctx.windows.values()):
        w.force_close = True
        w.close()
    acq.force_close = True
    acq.close()
    win.close()
    poller.stop()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
