"""
Restart a scan after a beam loss (owner, 2026-12-03; acquisition/beam_watch.py):

- the check box "Restart the scan after a beam loss" of the Data acquisition window, off at every start; not ticked:
  nothing is watched (as before);
- ticked: the front end (TDL) going to DISABLE closes VS.10 and pauses the scan; when the beam is back the front end
  and VS.10 are opened, the scan goes back 2 points (measured again: they replace the points in the NeXus file, the
  result and the Data viewer) and goes on; a front end closed by hand (CLOSE) is not a beam loss; Resume by hand
  during a beam loss goes back too; a SPEM (2D) goes back across its lines.

    QT_QPA_PLATFORM=offscreen python tests/test_beam_loss.py
"""
import json
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_beam_loss_")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import h5py                                                             # noqa: E402

from acquisition import engine, modes                                   # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.backend_sim import SimBackend                         # noqa: E402

CHECKS = []
TDL, VS10 = "tdl-i12-m/vi/tdl.1", "i12-m-cx0/vi/vs.10"
MAP = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                    "fix_energy": 95.0, "step_time_ms": 10, "n_scans": 1, "position": "All",
                    "deflx_from": -2.0, "deflx_to": 2.0, "deflx_step": 0.5}],
       "positions": [{"enabled": True}]}
DEFLX = [-2.0 + 0.5 * k for k in range(9)]


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def config():
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["local_storage"]["folder"] = os.path.join(TMP, "local_data")
    cfg["a1soft"]["folder"] = os.path.join(TMP, "A1Soft")
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    cfg["beam_loss"].update(poll_s=0.1, back_settle_s=0.3, open_wait_s=5.0, open_retry_s=0.5)
    cfg["beam_shutter"]["wait_s"] = 5.0
    return modes.apply_mode(cfg)


def setup(tick=True):
    backend = SimBackend(None, snapshot=False)
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    manager = engine.ScanManager(gw, config())
    manager.beam_restart = tick
    backend._state[TDL], backend._state[VS10] = "OPEN", "OPEN"
    backend._written[(TDL, "current")] = 450.0          # the ring current read on the front end (mA)
    engine.LIVE_DIR = os.path.join(TMP, "live")
    engine.RESULTS = os.path.join(TMP, "results")
    return backend, gw, manager


def lose_beam_at(manager, backend, point, state="DISABLE", current=None):
    """When point `point` is recorded, the front end goes to `state` (or, with `current`, only the ring current
    changes), and the scan waits a little for the watch."""
    original = manager._point
    fired = []

    def hooked(record, done, total):
        original(record, done, total)
        if done == point and not fired:
            fired.append(True)
            if current is not None:
                backend._written[(TDL, "current")] = current
            else:
                backend._state[TDL] = state
            time.sleep(0.6)
    manager._point = hooked
    return fired


def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def wait_scan(manager, timeout=60):
    end = time.time() + timeout
    while manager.is_busy() and time.time() < end:
        time.sleep(0.05)
    return manager.status()


def newest_nexus():
    folder = os.environ["ANTARES_NEXUS_DIR"]
    files = sorted(os.listdir(folder))
    return os.path.join(folder, files[-1])


def log_text(manager):
    return "\n".join(manager._status["log"])


def main():
    # ---- not ticked: nothing watched
    backend, gw, manager = setup(tick=False)
    lose_beam_at(manager, backend, 4)
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    check("not ticked: a beam loss is not watched, the scan goes on (as before), VS.10 untouched",
          status["state"] == "finished" and len(manager.points) == 9 and backend._state.get(VS10) == "OPEN"
          and "BEAM" not in log_text(manager), (status["state"], len(manager.points), log_text(manager)[-300:]))

    # ---- ticked: closed, paused, opened again, back 2 points, finished
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 4)
    manager.start("map_cut", MAP)
    paused = wait(lambda: manager.status()["state"] == "paused", 10)
    check("beam loss (front end DISABLE): the scan is paused", paused, manager.status()["state"])
    closed = wait(lambda: backend.read_state(VS10)[0] == "CLOSE", 5)
    check("beam loss: VS.10 closed at once", closed, backend.read_state(VS10))
    time.sleep(1.0)
    check("beam loss: the scan waits (no point while the beam is down)", len(manager.points) == 4
          and manager.status()["state"] == "paused", len(manager.points))
    backend._state[TDL] = "CLOSE"                       # the machine gives the beam back: the front end can open
    resumed = wait(lambda: manager.status()["state"] != "paused", 20)
    check("beam back: front end opened (OPEN), then VS.10 opened, then the scan goes on",
          resumed and backend.read_state(TDL)[0] == "OPEN" and backend.read_state(VS10)[0] == "OPEN",
          (manager.status()["state"], backend.read_state(TDL), backend.read_state(VS10)))
    status = wait_scan(manager)
    xs = [p.get("x") for p in manager.points]
    check("beam back: 2 points back (points 3 and 4 measured again), 9 points in the result, in order",
          status["state"] == "finished" and xs == DEFLX, (status["state"], xs, status["message"]))
    text = log_text(manager)
    check("the scan log tells: BEAM DOWN, VS.10 closed, going back, beam back",
          "BEAM DOWN" in text and "Close sent" in text and "going back 2 point(s): measured again from point 3"
          in text and "beam back: the scan goes on" in text, text[-800:])
    with h5py.File(newest_nexus(), "r") as fh:
        sd = fh["MapCut_0001/scan_data"]
        got = (int(fh.attrs["points_done"]), list(sd["actuator_1_1"][()]), sd["data_11"].shape[0],
               sd["data_04"].shape[0], fh["MapCut_0001/pythoncontrol/record_json"].shape[0])
    check("NeXus: the points measured again replace the old ones (9 rows, DeflX in order)",
          got == (9, DEFLX, 9, 9, 9), got)
    records = [json.loads(l) for l in open(os.path.join(engine.LIVE_DIR, "live.jsonl"))]
    rewinds = [r for r in records if r.get("type") == "rewind"]
    check("Data viewer: told to drop the 2 points measured again", len(rewinds) == 1 and rewinds[0]["drop"] == 2,
          rewinds)

    # ---- the ring current falls to 0 (the front end still OPEN): a beam loss too; back above 200 mA: goes on
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 4, current=0.0)
    commands = []
    original_command = backend.command
    backend.command = lambda d, n, a=None: (commands.append((d, n)), original_command(d, n, a))[1]
    manager.start("map_cut", MAP)
    paused = wait(lambda: manager.status()["state"] == "paused", 10)
    closed = wait(lambda: backend.read_state(VS10)[0] == "CLOSE", 5)
    check("ring current 0 mA (front end still OPEN): a beam loss, VS.10 closed, scan paused", paused and closed,
          (manager.status()["state"], backend.read_state(VS10)))
    backend._written[(TDL, "current")] = 150.0
    time.sleep(1.0)
    check("current back to 150 mA only (below 200): still waiting", manager.status()["state"] == "paused",
          manager.status()["state"])
    backend._written[(TDL, "current")] = 450.0
    status = wait_scan(manager)
    xs = [p.get("x") for p in manager.points]
    check("current above 200 mA: the front end already OPEN is not commanded, VS.10 opened, back 2 points, finished",
          status["state"] == "finished" and xs == DEFLX and (TDL, "Open") not in commands
          and (VS10, "Open") in commands and "already OPEN" in log_text(manager), (status["state"], xs, commands))

    # ---- closed by hand (CLOSE) is not a beam loss
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 3, state="CLOSE")
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    check("front end closed by hand (CLOSE, not DISABLE): not a beam loss, nothing opened again",
          status["state"] == "finished" and backend._state.get(TDL) == "CLOSE" and "BEAM DOWN" not in
          log_text(manager), (status["state"], backend._state.get(TDL)))

    # ---- Resume by hand during the beam loss
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 5)
    manager.start("map_cut", MAP)
    wait(lambda: manager.status()["state"] == "paused", 10)
    time.sleep(0.3)
    manager.resume()
    status = wait_scan(manager)
    xs = [p.get("x") for p in manager.points]
    check("Resume by hand during the beam loss: back 2 points too, the scan finishes (front end left as it is)",
          status["state"] == "finished" and xs == DEFLX and backend._state.get(TDL) == "DISABLE"
          and "Resume by hand during the beam loss" in log_text(manager), (status["state"], xs))

    # ---- STOP during the beam loss
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 2)
    manager.start("map_cut", MAP)
    wait(lambda: manager.status()["state"] == "paused", 10)
    manager.stop()
    status = wait_scan(manager)
    check("STOP during the beam loss stops the scan", status["state"] == "stopped", status["state"])

    # ---- a SPEM: back across a line of the grid
    backend, gw, manager = setup()
    lose_beam_at(manager, backend, 4)
    manager.start("spem", {"mode": "fine", "x_from": 0, "x_to": 100, "x_step": 50, "y_from": 0, "y_to": 100,
                           "y_step": 50})
    wait(lambda: manager.status()["state"] == "paused", 10)
    backend._state[TDL] = "CLOSE"
    status = wait_scan(manager, 90)
    cells = [(p.get("ix"), p.get("iy")) for p in manager.points]
    check("SPEM: back 2 points across a line (the slow axis set again), the 9 pixels once each, in order",
          status["state"] == "finished" and cells == [(i, j) for i in range(3) for j in range(3)],
          (status["state"], cells))
    moves = [l for l in manager._status["log"] if "measured again from point 3" in l]
    check("SPEM: measured again from point 3", len(moves) == 1, log_text(manager)[-600:])

    # ---- the Data acquisition window: the check box, off at the start; the viewer drops the points
    from PyQt5.QtWidgets import QApplication
    from config import settings as settings_module
    from tango_access import interlock
    from tango_access.poller import Poller
    from ui import app as app_module
    from ui.acquisition import AcquisitionWindow
    app = QApplication([])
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
    win = AcquisitionWindow(ctx)
    ctx.main = win
    check("Data acquisition: the check box 'Restart the scan after a beam loss' is there, NOT ticked at the start",
          hasattr(win, "beam_restart") and not win.beam_restart.isChecked() and scans.beam_restart is False)
    win.beam_restart.setChecked(True)
    check("ticked: the scans watch the beam", scans.beam_restart is True and "goes back 2 points" in win.beam_note.text(),
          win.beam_note.text())
    from ui import viewer as viewer_module
    view = viewer_module.ViewerWindow()
    view.follow.setChecked(False)
    view._handle("start", {"view": "curve", "title": "test", "total": 5})
    for k in range(5):
        view._handle("point", {"x": float(k), "x_label": "DeflX", "total": float(k)})
    view._handle("rewind", {"drop": 2, "_done": 3})
    check("Data viewer: a 'rewind' drops the last points (they are measured again)",
          [p["x"] for p in view.points] == [0.0, 1.0, 2.0] and view.progress.value() == 3,
          [p["x"] for p in view.points])
    view.close()
    win.force_close = True
    win.close()
    poller.stop()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
