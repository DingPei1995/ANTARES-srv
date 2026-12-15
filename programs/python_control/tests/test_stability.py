"""
Stability under sudden failures (stability check, 2026-12-15):

- a one-key position: a motor reading UNKNOWN is not taken as arrived (the next axis waits);
- a motor that does not answer for a while (timeouts) or reads UNKNOWN during a move: the scan waits
  (communication.grace_s) and goes on; longer than that: the scan stops with a clear message; a move that never
  ends: the axis is stopped; a position write that timed out: written again only when it did not arrive;
- the analyser that does not answer for a while during an acquisition, or whose image read fails: waited for;
  before the first acquisition: said at once (as before);
- the data disk (the project folder) lost during a scan: the NeXus file goes on in a rescue file on this computer,
  the scan finishes, the log says where each part is; a disk that hangs inside a write: the scan stops within
  stall_s and the points in memory are saved apart (no h5py);
- the devices of one controller (PREVAC) are read one after the other, never in parallel;
- the Analyser page's Live image pauses while a scan runs;
- the overview cards (tab layout) do not flip for ever between two widths when a scroll bar comes and goes (Qt
  crashed, Data acquisition opened from the Beamtime Assistant).

    QT_QPA_PLATFORM=offscreen python tests/test_stability.py
"""
import json
import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
TMP = tempfile.mkdtemp(prefix="antares_stability_")
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(TMP, "optics_unset.json")
os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")
os.environ["ANTARES_SCAN_PARAMETERS_FILE"] = os.path.join(TMP, "p.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import h5py                                                             # noqa: E402

from acquisition import analyser, comm, engine, modes, nexus_file       # noqa: E402
from tango_access import gateway as gateway_module                      # noqa: E402
from tango_access.backend_sim import SimBackend                         # noqa: E402
from tango_access.errors import TangoAccessError                        # noqa: E402

CHECKS = []
APP = []
SN = "i12-m-cx1/ex/sample-mt_sn"
MAP = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                    "fix_energy": 95.0, "step_time_ms": 10, "n_scans": 1, "position": "All",
                    "deflx_from": -2.0, "deflx_to": 2.0, "deflx_step": 0.5}],
       "positions": [{"enabled": True}]}


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def timeout_error():
    return TangoAccessError("TIMEOUT", "API_DeviceTimedOut: device did not reply within 3000 ms")


def config(**nexus):
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["acquisition_mode"] = "tango"
    cfg["local_storage"]["folder"] = os.path.join(TMP, "local_data")
    cfg["a1soft"]["folder"] = os.path.join(TMP, "A1Soft")
    cfg["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                           start_grace_s=0.5)
    cfg["communication"]["grace_s"] = 3.0
    cfg["nexus_file"].update(nexus)
    return modes.apply_mode(cfg)


def setup(**nexus):
    backend = SimBackend(None, snapshot=False)
    gw = gateway_module.Gateway(backend, read_only=False, allow_unlock=True, log_read_errors=False)
    manager = engine.ScanManager(gw, config(**nexus))
    engine.LIVE_DIR = os.path.join(TMP, "live")
    engine.RESULTS = os.path.join(TMP, "results")
    return backend, gw, manager


def log_text(manager):
    return "\n".join(manager._status["log"])


def wait_scan(manager, timeout=60):
    end = time.time() + timeout
    while manager.is_busy() and time.time() < end:
        time.sleep(0.05)
    return manager.status()


class Flaky(object):
    """Wraps a backend method: fails (or answers `value`) while `until` is in the future."""

    def __init__(self, backend, name, seconds, error=timeout_error, value=None, device=None):
        self.backend, self.name, self.original = backend, name, getattr(backend, name)
        self.until, self.error, self.value, self.device = time.time() + seconds, error, value, device
        self.calls = 0
        setattr(backend, name, self)

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if time.time() < self.until and (self.device is None or args[0].lower() == self.device):
            if self.value is not None:
                return self.value
            raise self.error()
        return self.original(*args, **kwargs)

    def restore(self):
        setattr(self.backend, self.name, self.original)


# ---------------------------------------------------------------------------------------------------------------
def comm_checks():
    calls = []

    def flaky():
        calls.append(time.time())
        if len(calls) < 3:
            raise timeout_error()
        return 42
    said = []
    check("comm: a read that times out twice is tried again and answers",
          comm.patient(flaky, "test", 5.0, say=said.append, pause_s=0.05) == 42 and len(calls) == 3
          and said[0].startswith("CONTACT LOST") and said[-1].startswith("contact back"), said)
    try:
        comm.patient(lambda: (_ for _ in ()).throw(ValueError("bad value")), "test", 5.0, pause_s=0.05)
        check("comm: a refused value is not tried again", False)
    except ValueError:
        check("comm: a refused value is not tried again (raised at once)", True)
    start = time.time()
    try:
        comm.patient(lambda: (_ for _ in ()).throw(timeout_error()), "test", 0.4, pause_s=0.05)
        check("comm: a contact lost longer than grace_s -> ContactLost", False)
    except comm.ContactLost as exc:
        check("comm: a contact lost longer than grace_s -> ContactLost (after about grace_s)",
              0.35 < time.time() - start < 2.0 and "no answer" in str(exc), str(exc))


def motor_checks():
    # a motor whose state times out for 1.2 s during its move: waited for, the move ends, the log says so
    backend, gw, manager = setup()
    ctx = engine.ScanContext(manager, gw, manager.config, None, False)
    manager._status["log"] = []
    flaky = Flaky(backend, "read_state", 1.2, device=SN)
    start = time.time()
    ctx.move("S-N", 1.5)
    text = log_text(manager)
    check("motor: state timing out for 1.2 s during a move -> waited for, the move ends (before: the scan failed)",
          backend._written.get((SN, "position")) == 1.5 and "CONTACT LOST" in text and "contact back" in text
          and time.time() - start >= 1.2, text[-400:])
    flaky.restore()

    # UNKNOWN for 0.6 s is not the end of the move
    backend, gw, manager = setup()
    ctx = engine.ScanContext(manager, gw, manager.config, None, False)
    flaky = Flaky(backend, "read_state", 0.6, value=("UNKNOWN", "lost the controller"), device=SN)
    start = time.time()
    ctx.move("S-N", 2.0)
    check("motor: UNKNOWN during a move is not taken as arrived (waited until a real state)",
          time.time() - start >= 0.6 and "CONTACT LOST" in log_text(manager), time.time() - start)
    flaky.restore()

    # UNKNOWN longer than grace_s: the scan stops with a message
    backend, gw, manager = setup()
    manager.config["communication"]["grace_s"] = 0.8
    ctx = engine.ScanContext(manager, gw, manager.config, None, False)
    flaky = Flaky(backend, "read_state", 30, value=("UNKNOWN", "lost"), device=SN)
    try:
        ctx.move("S-N", 2.5)
        check("motor: UNKNOWN longer than grace_s -> ScanError", False)
    except engine.ScanError as exc:
        check("motor: UNKNOWN longer than grace_s -> the scan stops with a clear message",
              "no valid state" in str(exc) and "points measured before are saved" in str(exc), str(exc))
    flaky.restore()

    # a move that never ends: the axis is stopped before the scan ends
    backend, gw, manager = setup()
    manager.config["motors"]["move_timeout_s"] = 0.4
    ctx = engine.ScanContext(manager, gw, manager.config, None, False)
    sent = []
    original = backend.command
    backend.command = lambda device, name, argument=None: (sent.append((device, name)), original(device, name, argument))[1]
    backend.write_attribute(SN, "position", 3.0)
    backend._moving[SN] = (time.time() + 30, "STANDBY")
    try:
        ctx._wait_idle(SN, {"MOVING"}, 0.4)
        check("motor: a move that never ends -> Stop sent, scan stopped", False)
    except engine.ScanError:
        check("motor: a move that never ends -> its Stop is sent before the scan stops",
              (SN, "Stop") in sent and "Stop sent" in log_text(manager), sent)

    # a position write that timed out and did NOT arrive: written again; that DID arrive: not written again
    backend, gw, manager = setup()
    ctx = engine.ScanContext(manager, gw, manager.config, None, False)
    writes = []
    real_write = backend.write_attribute
    state = {"fail": 1, "arrive": False}

    def write(device, attribute, value):
        writes.append(value)
        if state["fail"] > 0:
            state["fail"] -= 1
            if state["arrive"]:
                real_write(device, attribute, value)
            raise timeout_error()
        return real_write(device, attribute, value)
    backend.write_attribute = write
    ctx.move("S-N", 4.0)
    check("motor: a position write that timed out (not arrived) is written again, the move done",
          writes == [4.0, 4.0] and backend._written.get((SN, "position")) == 4.0, writes)
    writes[:] = []
    state.update(fail=1, arrive=True)
    ctx.move("S-N", 5.0)
    check("motor: a position write that timed out but arrived (motor moving) is NOT written again",
          writes == [5.0] and backend._written.get((SN, "position")) == 5.0 and "the position arrived"
          in log_text(manager), (writes, log_text(manager)[-300:]))


def one_key_checks():
    from acquisition import motion
    backend, gw, manager = setup()
    said = []
    mover = motion.Motion(gw, {"poll_s": 0.05, "start_delay_s": 0.0, "unknown_wait_s": 0.6}, said.append,
                          lambda: False)
    flaky = Flaky(backend, "read_state", 0.4, value=("UNKNOWN", "lost"), device=SN)
    start = time.time()
    end = mover.wait_end("S-N", SN)
    check("one-key position: UNKNOWN for 0.4 s is not the end of the move (before: the next axis started at once)",
          end in ("ON", "STANDBY") and time.time() - start >= 0.4, (end, time.time() - start))
    flaky.restore()
    flaky = Flaky(backend, "read_state", 30, value=("UNKNOWN", "lost"), device=SN)
    try:
        mover.wait_end("S-N", SN)
        check("one-key position: UNKNOWN longer than unknown_wait_s -> stopped", False)
    except motion.MotionError as exc:
        check("one-key position: UNKNOWN longer than unknown_wait_s -> the list stops, the next axes NOT moved",
              "NOT moved" in str(exc), str(exc))
    flaky.restore()


class FakeAnalyserGateway(object):
    """A Tango MBS analyser: RUNNING for `run_s` after Start; reads fail as told."""

    def __init__(self, run_s=0.6):
        self.run_s, self.started, self.fail_state_between, self.fail_image = run_s, None, None, 0
        self.state_unreadable = False
        self.commands = []

    def read_state(self, device):
        now = time.time()
        if self.state_unreadable or (self.fail_state_between and self.fail_state_between[0] <= now
                                     < self.fail_state_between[1]):
            raise timeout_error()
        if self.started is not None and now - self.started < self.run_s:
            return "RUNNING", "acquiring"
        return "STANDBY", "idle"

    def read_attribute(self, device, attribute):
        if attribute == "Image32":
            if self.fail_image > 0:
                self.fail_image -= 1
                raise timeout_error()
            return {"value": [[1, 2, 3], [4, 5, 6]]}
        return {"value": {"EScaleMin": 10.0, "EScaleMult": 0.1, "NoSteps": 3, "NoSlices": 2, "XScaleMin": -1.0,
                          "XScaleMult": 1.0}.get(attribute, 0)}

    def command(self, device, name, argument=None):
        self.commands.append(name)
        if name == "Start":
            self.started = time.time()


def analyser_checks():
    cfg = config()["analyser"]
    cfg.update(comm_grace_s=3.0, start_grace_s=0.2, poll_s=0.02)
    fake = FakeAnalyserGateway()
    mbs = analyser.TangoMbsAnalyser(fake, cfg)
    said = []
    fake.fail_state_between = (time.time() + 0.15, time.time() + 1.2)
    result = mbs.acquire(None, {"log": said.append})
    check("analyser: its state timing out for 1 s during an acquisition -> waited for, the cut read (before: the "
          "scan failed)", result.get("total") == 21.0 and any("CONTACT LOST" in s for s in said)
          and any("contact back" in s for s in said), (result.get("total"), said))
    fake.fail_image = 2
    said[:] = []
    result = mbs.acquire(None, {"log": said.append})
    check("analyser: the image read failing twice at the end -> read again, the point kept",
          result.get("total") == 21.0 and any("analyser image" in s for s in said), said)
    fresh = analyser.TangoMbsAnalyser(FakeAnalyserGateway(), cfg)
    fresh.gateway.state_unreadable = True
    start = time.time()
    try:
        fresh.acquire(None, {})
        check("analyser: not answering before the first acquisition -> said at once", False)
    except analyser.AnalyserError as exc:
        check("analyser: not answering before the first acquisition -> said at once (GenAcqTE.vi not running)",
              time.time() - start < 1.0 and "does not answer" in str(exc), (time.time() - start, str(exc)))
    fake.fail_state_between = (time.time(), time.time() + 60)
    fake.started = None
    cfg["comm_grace_s"] = 0.6
    start = time.time()
    try:
        mbs.acquire(None, {"log": said.append})
        check("analyser: lost longer than comm_grace_s -> AnalyserError", False)
    except analyser.AnalyserError as exc:
        check("analyser: lost longer than comm_grace_s -> the scan stops (AnalyserError) after about that time",
              0.5 < time.time() - start < 3.0 and "did not answer" in str(exc), (time.time() - start, str(exc)))


def nexus_checks():
    # the data disk lost after point 4 of a 9-point Map/Cut: the rest goes into a rescue file, the scan finishes
    target = os.path.join(TMP, "disk", "nexus")
    rescue = os.path.join(TMP, "rescue")
    os.environ["ANTARES_NEXUS_DIR"] = target
    backend, gw, manager = setup(rescue_folders=[rescue], probe_timeout_s=2)
    original = manager._point
    moved = os.path.join(TMP, "disk_gone")

    def hooked(record, done, total):
        original(record, done, total)
        if done == 4:
            os.rename(os.path.join(TMP, "disk"), moved)          # the network disk disappears
    manager._point = hooked
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    text = log_text(manager)
    files = sorted(os.listdir(rescue)) if os.path.isdir(rescue) else []
    first = os.path.join(moved, "nexus", sorted(os.listdir(os.path.join(moved, "nexus")))[0]) \
        if os.path.isdir(os.path.join(moved, "nexus")) else None
    rescued = os.path.join(rescue, files[0]) if files else None
    check("data disk lost after point 4: the scan FINISHES (before: it stopped), the log names both files",
          status["state"] == "finished" and len(manager.points) == 9 and "DATA DISK LOST" in text
          and "DATA IN TWO FILES" in text, (status["state"], len(manager.points), text[-600:]))
    if first and rescued:
        with h5py.File(first, "r") as fh:
            done_first = int(fh.attrs["points_done"])
        with h5py.File(rescued, "r") as fh:
            done_rescue, of, start = int(fh.attrs["points_done"]), fh.attrs.get("rescue_of"), \
                int(fh.attrs.get("rescue_from_point", 0))
            state = fh.attrs.get("state")
        check("data disk lost: points 1-4 in the first file, 5-9 in the rescue file (rescue_of, rescue_from_point)",
              done_first == 4 and done_rescue == 5 and start == 5 and str(of).endswith(os.path.basename(first))
              and state == "finished", (done_first, done_rescue, start, of, state))
    else:
        check("data disk lost: both files exist", False, (first, files))

    # rescue switched off: the scan stops at the loss (as before)
    target2 = os.path.join(TMP, "disk2", "nexus")
    os.environ["ANTARES_NEXUS_DIR"] = target2
    backend, gw, manager = setup(rescue=False, probe_timeout_s=2)
    original2 = manager._point

    def hooked2(record, done, total):
        original2(record, done, total)
        if done == 3:
            os.rename(os.path.join(TMP, "disk2"), os.path.join(TMP, "disk2_gone"))
    manager._point = hooked2
    manager.start("map_cut", MAP)
    status = wait_scan(manager)
    check("data disk lost, nexus_file.rescue false: the scan stops with an error (as before)",
          status["state"] == "failed" and "NeXus file" in status["message"], (status["state"], status["message"]))

    # a disk that hangs inside a write: the scan thread does not wait longer than stall_s; points saved apart
    folder = os.path.join(TMP, "hang")
    nx = nexus_file.NexusFile(config(queue_points=2, stall_s=0.8, rescue_folders=[os.path.join(TMP, "rescue_hang")]),
                              folder)

    class Scan(object):
        id, title = "map_cut", "Map/Cut"
    nx.begin(Scan(), {}, {})
    release = threading.Event()
    nx._point = lambda *a: release.wait(30)              # the write hangs (as h5py on a dead NFS server)
    start, error = time.time(), None
    try:
        for i in range(1, 8):
            nx.point(i, {"x": float(i), "spectrum": [1.0, 2.0], "axis": [0.0, 1.0]})
    except Exception as exc:                            # noqa: BLE001
        error = exc
    waited = time.time() - start
    dumped = os.path.join(TMP, "rescue_hang")
    jsonl = [f for f in os.listdir(dumped) if f.endswith(".jsonl")] if os.path.isdir(dumped) else []
    lines = open(os.path.join(dumped, jsonl[0]), encoding="utf-8").read().splitlines() if jsonl else []
    check("disk hanging inside a write: the scan is told within stall_s (not stuck), the points in memory saved "
          "apart as JSON", error is not None and waited < 5.0 and len(lines) >= 3 and "saved apart" in str(error),
          (waited, error, len(lines)))
    start = time.time()
    try:
        nx.end("failed", "x")
        check("disk hanging: end() does not wait for h5py", False)
    except OSError:
        check("disk hanging: closing does not wait for the stuck h5py call", time.time() - start < 2.0,
              time.time() - start)
    release.set()
    os.environ["ANTARES_NEXUS_DIR"] = os.path.join(TMP, "nexus")


def poller_checks():
    from PyQt5.QtCore import QCoreApplication
    from tango_access.poller import Poller
    QCoreApplication.instance() or QCoreApplication([])
    backend = SimBackend(None, snapshot=False)
    original = backend.read_state

    def slow(device):
        time.sleep(0.05)
        return original(device)
    backend.read_state = slow
    gw = gateway_module.Gateway(backend, read_only=True, allow_unlock=True, log_read_errors=False)
    prevac = ["i12-m-cx1/prep/prevac_mt_%s" % a for a in ("x", "y", "z", "r1")] + ["i12-m-cx1/prep/prevac-statecomposer"]
    others = ["i12-m-cx1/ex/sample-mt_%s" % a for a in ("sn", "st", "sz", "srn", "srz")]
    poller = Poller(gw, 0.2, 8, 20, 0, serial_groups=["i12-m-cx1/prep/prevac*"])
    group = poller.group_of(prevac[0])
    seen = {}
    lock = threading.Lock()
    now = {"n": 0, "most": 0}
    plain = backend.read_state

    def counting(device):
        if device in others:
            with lock:
                now["n"] += 1
                now["most"] = max(now["most"], now["n"])
            try:
                return plain(device)
            finally:
                with lock:
                    now["n"] -= 1
        return plain(device)
    backend.read_state = counting
    for device in prevac + others:
        poller.subscribe("state|%s" % device, lambda payload, d=device: seen.setdefault(d, payload))
    time.sleep(1.5)
    poller.stop()
    check("poller: the PREVAC devices (one controller) are read one after the other, never at the same time",
          group == "i12-m-cx1/prep/prevac*" and poller.max_parallel.get(group) == 1, poller.max_parallel)
    check("poller: the other devices are still read in parallel", now["most"] >= 2, now["most"])


def analyser_page_checks():
    from types import SimpleNamespace
    from PyQt5.QtWidgets import QApplication
    from tango_access.poller import Poller
    from ui import analyser_page
    app = QApplication.instance() or QApplication([])
    backend, gw, manager = setup()
    poller = Poller(gw, 0.5, 2, 20, 0)
    page = analyser_page.AnalyserPage(SimpleNamespace(scans=manager, gateway=gw, poller=poller), None)
    page.show()
    app.processEvents()
    reads = []
    page.reader.read = lambda: reads.append(1)
    page._tick()
    idle = len(reads)
    manager.is_busy = lambda: True
    page._tick()
    check("Analyser page: Live reads the image when no scan runs, and pauses while a scan runs",
          idle == 1 and len(reads) == 1 and "paused" in page.live.text(), (idle, len(reads), page.live.text()))
    manager.is_busy = lambda: False
    page._tick()
    check("Analyser page: Live goes on after the scan", len(reads) == 2 and "paused" not in page.live.text())
    page.release()
    poller.stop()


def card_scaler_checks():
    from PyQt5.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget
    from ui import shell
    APP.append(QApplication.instance() or QApplication([]))     # kept: a collected QApplication ends the process
    holder = QWidget()
    for i in range(3):
        card = QFrame(holder)
        QVBoxLayout(card).addWidget(QLabel("card %d" % i))
    scaler = shell._CardScaler(holder, 3, 12, 0.36)
    widths = []
    for width in (866, 852, 866, 852):                  # a scroll bar that comes and goes
        holder.resize(width, 400)
        scaler.busy = True                              # as in eventFilter: one call per width
        scaler.scale()
        scaler.busy = False
        widths.append(holder.findChildren(QFrame)[0].width())
    narrow = (852 - 12 * 2) // 3 - 1
    check("tab layout: a width flipping by a scroll bar keeps the narrower cards (no endless resizing, no crash)",
          widths[2:] == [narrow, narrow], widths)


def main():
    card_scaler_checks()
    comm_checks()
    motor_checks()
    one_key_checks()
    analyser_checks()
    nexus_checks()
    poller_checks()
    analyser_page_checks()
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
