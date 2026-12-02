#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
One scan at a time across Data acquisition programs (acquisition/scan_lock.py): two scan managers stand for the
programs of srv11 and srv12 (a simulated beamline that is not called "simulation", so the lock is used): the second
cannot start while the first scans; the second's STOP SCAN stops the first; the lock is released at the end; a
dry run takes no lock; a lock left by a crashed program (old beat, or a process gone) is taken over.

    python tests/test_scan_lock.py
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    base = tempfile.mkdtemp(prefix="scan_lock_test_")
    os.environ["ANTARES_SCAN_LOCK_DIR"] = base
    os.environ.pop("ANTARES_NEXUS_DIR", None)
    from acquisition import engine, modes, scan_lock
    from tango_access import gateway as gateway_module
    from tango_access.backend_sim import SimBackend
    gateway_module.ROOT = base
    os.makedirs(os.path.join(base, "logs"))
    engine.RESULTS = os.path.join(base, "scan_results")
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    scan_lock.BEAT_S = 0.3
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        config = json.load(fh)
    config["acquisition_mode"] = "tango"
    config["nexus_file"]["enabled"] = False
    config["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                              start_grace_s=0.5)
    config = modes.apply_mode(config)
    slow = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                         "fix_energy": 95.0, "step_time_ms": 500, "n_scans": 3, "position": "All",
                         "deflx_from": -20.0, "deflx_to": 20.0, "deflx_step": 0.25}], "positions": [{"enabled": True}]}

    def manager():
        gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                    log_read_errors=False)
        made = engine.ScanManager(gw, config)
        check("simulation alone: no lock", not made.uses_lock())
        made.uses_lock = lambda: True                   # as on the beamline
        return made

    srv11, srv12 = manager(), manager()
    srv11.start("map_cut", slow)
    time.sleep(0.5)
    owner = scan_lock.holder()
    check("a scan takes the lock (host, pid, scan title)", owner and owner["pid"] == os.getpid() and
          owner["scan"] == "Map/Cut Scan", owner)
    try:
        srv12.start("map_cut", slow)
        refused = ""
    except engine.ScanError as exc:
        refused = str(exc)
    check("another program cannot start a scan meanwhile (it says who scans)", "Another Data acquisition program is "
          "scanning" in refused and "Map/Cut Scan" in refused, refused)
    check("the other program sees who scans", srv12.other_scan() is not None and srv11.other_scan() is None)
    dry = srv12.start("map_cut", slow, dry_run=True)
    check("a dry run is allowed meanwhile (nothing is sent, no lock)", dry["state"] == "running")
    while srv12.is_busy():
        time.sleep(0.05)
    beat = scan_lock.holder()["beat"]
    time.sleep(0.8)
    check("the scanning program refreshes the lock", scan_lock.holder()["beat"] > beat)
    srv12.stop()                                        # STOP SCAN of the OTHER program
    end = time.time() + 10
    while srv11.is_busy() and time.time() < end:
        time.sleep(0.05)
    status = srv11.status()
    check("STOP SCAN of the other program stops the scan", status["state"] == "stopped" and any(
        "STOP from another Data acquisition program" in line for line in status["log"]), status["state"])
    check("the lock is released at the end of the scan", scan_lock.holder() is None and not os.path.exists(
        scan_lock.lock_path()))
    check("the other program logs where its STOP went", any("STOP sent to the scan of another program" in line
                                                            for line in srv12.status()["log"]))

    with open(scan_lock.lock_path(), "w") as fh:        # a program that crashed: its beat is old
        json.dump({"token": "x", "host": "srv12", "pid": 1, "scan": "SPEM", "beat": time.time() - 120}, fh)
    token = scan_lock.acquire("Focus Scan")
    check("a lock with an old beat (crashed program) is taken over", scan_lock.holder()["token"] == token)
    scan_lock.release(token)
    with open(scan_lock.lock_path(), "w") as fh:        # a process of this host that is gone
        json.dump({"token": "y", "host": scan_lock.host(), "pid": 999999, "scan": "SPEM", "beat": time.time()}, fh)
    token = scan_lock.acquire("Focus Scan")
    check("a lock of a process that is gone (same host) is taken over", scan_lock.holder()["token"] == token)
    scan_lock.release(token)
    with open(scan_lock.lock_path(), "w") as fh:        # alive on the other server
        json.dump({"token": "z", "host": "srv-other", "pid": 1, "scan": "SPEM", "beat": time.time()}, fh)
    try:
        scan_lock.acquire("Focus Scan")
        held = False
    except scan_lock.LockHeld as exc:
        held = "SPEM" in str(exc) and "srv-other" in str(exc)
    check("a live lock of another server is respected", held)
    os.remove(scan_lock.lock_path())
    print("\n%d checks, %d failed" % (len(CHECKS), CHECKS.count(False)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
