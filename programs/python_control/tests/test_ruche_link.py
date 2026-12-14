#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The data connection (acquisition/ruche_link.py), with a fake `su` (the same account) and folders in a temporary
place: connect (wrong project, missing folder, missing password), the helper as "the proposal account", sample
subfolders, the file list, save with checksum, the pending files, fetch through a request of the ARPES viewer,
paths outside the project refused, the cache cleaned, disconnect; the commissioning project without password.

    python tests/test_ruche_link.py
"""
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def raises(function, text):
    from acquisition.ruche_link import LinkError
    try:
        function()
    except LinkError as exc:
        return text in str(exc), str(exc)
    return False, "no error"


def main():
    from acquisition import ruche_link
    base = tempfile.mkdtemp(prefix="ruche_link_test_")
    fake = os.path.join(base, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "su"), "w") as fh:     # asks the password; "wrong" is refused like su does
        fh.write('#!/bin/sh\nprintf "Password: "\nread -r pw\n[ "$pw" = "wrong" ] && { echo "su: Authentication '
                 'failure"; exit 1; }\nexec sh -c "$3"\n')
    os.chmod(os.path.join(fake, "su"), 0o755)
    os.environ["PATH"] = fake + os.pathsep + os.environ["PATH"]
    ruche_link.HELPER_PYTHONS = (sys.executable,)
    users, soleil, spool = [os.path.join(base, n) for n in ("users", "soleil", "spool")]
    for folder in (os.path.join(users, "20260700"), os.path.join(soleil, "com-antares"), spool):
        os.makedirs(folder)
    with open(os.path.join(users, "20260700", "old.nxs"), "wb") as fh:
        fh.write(b"old data")
    link = ruche_link.RucheLink(users, soleil, spool, state_file=os.path.join(base, "state.json"), poll_s=0.1)
    seen = []
    link.listeners.append(lambda l: seen.append(l.connected))

    ok, why = raises(lambda: link.connect("../etc"), "proposal number")
    check("a project name that is not a number is refused", ok, why)
    ok, why = raises(lambda: link.connect("20269999", "pw"), "not on Ruche")
    check("a project folder missing on Ruche: refused, nothing made", ok and not os.path.exists(
        os.path.join(users, "20269999")), why)
    ok, why = raises(lambda: link.connect("20260700"), "password")
    check("a proposal needs its password", ok, why)
    ok, why = raises(lambda: link.connect("20260700", "wrong"), "refused")
    check("a wrong password: refused, not connected", ok and not link.connected, why)
    ok, why = raises(lambda: link.staging_dir(), "connect the data first")
    check("not connected: no staging folder (the scans are refused)", ok, why)

    text = link.connect("20260700", "pw", sample="sampleA")
    state = ruche_link.viewer_state(link.state_file)
    check("connected as the proposal account (helper), sample folder made", link.connected and
          os.path.isdir(os.path.join(users, "20260700", "sampleA")) and "sampleA" in text, text)
    check("listeners told", seen and seen[-1] is True, seen)
    work = os.path.join(spool, "20260700", ".antares")
    check("private work folders on the spool (0700)", all(
        oct(os.stat(os.path.join(work, n)).st_mode & 0o777) == "0o700" for n in ("", "writing", "requests",
                                                                                 "viewer_cache")))
    listing = json.load(open(os.path.join(work, "file_list.json")))
    check("file list written: the chosen folder only (sampleA, empty), not the whole project (old.nxs at its top); "
          "the first level of folders", listing["files"] == [] and "sampleA" in listing["dirs"], listing)
    check("state for the ARPES viewer (0600)", state.get("project") == "20260700" and oct(
        os.stat(link.state_file).st_mode & 0o777) == "0o600", state)

    staged = os.path.join(link.staging_dir(), "S1_2026-12-01_12-00-00.nxs")
    with open(staged, "wb") as fh:
        fh.write(os.urandom(300000))
    digest = ruche_link.sha256_of(staged)
    where = link.save(staged)
    check("save: the file is on Ruche in the sample folder, same checksum, staging copy gone",
          where.endswith("20260700/sampleA/S1_2026-12-01_12-00-00.nxs") and ruche_link.sha256_of(where) == digest
          and not os.path.exists(staged), where)
    check("the list knows the new file", any(p == "sampleA/S1_2026-12-01_12-00-00.nxs" for p, _s, _m in link.files))
    os.makedirs(os.path.join(users, "20260700", "Configs", "2026"))
    for rel in ("Configs/2026/plate_A.json", "sampleA/plate_B.JSON", "Configs/notes.txt"):
        with open(os.path.join(users, "20260700", rel), "w") as fh:
            fh.write("{}")
    found = [p for p, _s, _m in link.find_files((".json",))]
    check("find_files: the .json of the WHOLE project (any subfolder), as the proposal account; nothing else",
          sorted(found) == ["Configs/2026/plate_A.json", "sampleA/plate_B.JSON"], found)
    with open(staged, "wb") as fh:
        fh.write(b"again")
    ok, why = raises(lambda: link.save(staged), "already there")
    check("a file of the same name is never overwritten (staging copy kept)", ok and os.path.exists(staged), why)
    check("status: the failed move is the ERROR of the light, the file is counted as waiting on srv5",
          link.error and link.error[0] == "saving" and "NOT moved to Ruche" in link.error[1]
          and link.pending() == [os.path.basename(staged)] and link.activity is None, (link.error, link.pending()))
    os.remove(staged)
    pending = os.path.join(link.staging_dir(), "S2.nxs")
    with open(pending, "wb") as fh:
        fh.write(b"left by a crash")
    os.utime(pending, (time.time() - 60, time.time() - 60))
    result = link.save_pending()
    check("files left in the staging folder are saved at the next chance", result and "saved to" in result[0][1]
          and os.path.exists(os.path.join(users, "20260700", "sampleA", "S2.nxs")), result)

    got = ruche_link.ask_fetch(state, "sampleA/S1_2026-12-01_12-00-00.nxs", timeout=20)
    check("the ARPES viewer's request: the file fetched into the private cache, same checksum",
          got.startswith(os.path.join(work, "viewer_cache")) and ruche_link.sha256_of(got) == digest, got)
    for bad in ("../../etc/passwd", "/etc/passwd", ""):
        ok, why = raises(lambda: ruche_link.ask_fetch(state, bad, timeout=5), "")
        check("a request outside the project folder is refused: %r" % bad, ok, why)
    ok, why = raises(lambda: link._access().mkdir("../elsewhere"), "outside the project folder")
    check("the helper itself refuses paths outside the project folder", ok and not os.path.exists(
        os.path.join(users, "elsewhere")), why)
    old = os.path.join(work, "viewer_cache", "stale.nxs")
    with open(old, "w") as fh:
        fh.write("x")
    os.utime(old, (time.time() - 2 * 86400, time.time() - 2 * 86400))
    link.clean_cache()
    check("fetched copies older than a day are removed", not os.path.exists(old) and os.path.exists(got))
    ruche_link.ask_fetch(state, "", timeout=20, op="refresh")
    check("the ARPES viewer can ask for a fresh list", True)
    ruche_link.ask_fetch(state, "", timeout=20, op="refresh", folder="sampleA")
    one = json.load(open(os.path.join(work, "file_list.json")))
    check("... of one folder (Quick add): only the files of sampleA, the folder named in the list",
          one.get("folder") == "sampleA" and one["files"] and all(f["path"].startswith("sampleA/") for f in one["files"]),
          one)
    ok, why = raises(lambda: ruche_link.ask_fetch(state, "", timeout=5, op="refresh", folder="../x"), "not a folder")
    check("a folder outside the project is refused", ok, why)

    staged = os.path.join(link.staging_dir(), "S3.nxs")
    with open(staged, "wb") as fh:
        fh.write(b"next")
    link.failed("saving", "an earlier move failed")
    link.save(staged)
    check("status: a move that succeeds clears the error of the moves", link.error is None, link.error)
    try:
        link.fetch("sampleA/nothing_like_this.nxs")
    except Exception:                                   # noqa: BLE001
        pass
    check("status: a failed fetch for the ARPES viewer is an error", link.error and link.error[0] == "fetching")
    link.clear_error()
    link.busy("writing", "scan running: writing x.nxs")
    check("status: the work now (writing / moving / fetching / listing) is shown, then cleared",
          link.activity[0] == "writing" and (link.idle("writing") or link.activity is None))
    helper = link.access
    os.kill(helper.pid, 9)                              # the helper killed: the connection is lost
    time.sleep(0.3)
    alive = link.check_alive()
    check("status: a helper that stopped is an error (connection lost) and the link is disconnected",
          not alive and not link.connected and link.error and link.error[0] == "connection", link.error)
    link.clear_error()
    link.connect("20260700", "pw", sample="sampleA")
    helper = link.access
    os.makedirs(os.path.join(link.root, "sampleA", "sub", "deep"), exist_ok=True)   # the ARPES viewer's folder window
    for rel in ("sampleA/x_browse.nxs", "sampleA/sub/y_browse.nxs"):
        with open(os.path.join(link.root, rel), "w") as fh:
            fh.write("x")
    seen_b = link.browse("sampleA")
    files_b = [f[0] for f in seen_b["files"]]
    check("helper (as the proposal account): ONE folder read, its subfolders and its own files only",
          "sampleA/sub" in seen_b["dirs"] and "sampleA/x_browse.nxs" in files_b
          and "sampleA/sub/y_browse.nxs" not in files_b and seen_b["folder"] == "sampleA", seen_b)
    check("helper: every folder of the project (the path line), several levels deep",
          {"sampleA", "sampleA/sub", "sampleA/sub/deep"} <= set(link.all_folders()))
    ok, why = raises(lambda: link.browse("../elsewhere"), "not a folder of the project")
    check("browse: a folder outside the project is refused", ok, why)
    link.disconnect()
    time.sleep(0.2)
    check("disconnect: helper stopped, state removed, listeners told", not link.connected and not helper.alive()
          and not os.path.exists(link.state_file) and seen[-1] is False)
    copies_checks(link, ruche_link, users, soleil, spool, base)

    old_run = os.path.join(soleil, "com-antares", "2014", "Run1", "Pinhole")
    os.makedirs(old_run)
    for n in range(300):                                # years of commissioning data: many folders, many files
        deep = os.path.join(soleil, "com-antares", "2015", "Run%d" % (n % 30), "S%d" % n)
        os.makedirs(deep)
        with open(os.path.join(deep, "f.nxs"), "w") as fh:
            fh.write("x")
    walked = []
    real_walk, real_scandir = os.walk, os.scandir
    os.walk = lambda *a, **k: (walked.append(a[0]), real_walk(*a, **k))[1]
    os.scandir = lambda *a, **k: (walked.append(a[0]), real_scandir(*a, **k))[1]
    try:
        link.connect("com-antares")
    finally:
        os.walk, os.scandir = real_walk, real_scandir
    check("project com-antares: connected without password (direct)", link.connected and isinstance(
        link.access, ruche_link.Direct))
    check("connecting com-antares reads ONE directory (its first level), no file: fast with years of data",
          len([w for w in walked if str(w).startswith(soleil)]) == 1 and link.files == []
          and sorted(link.dirs) == ["2014", "2015"], (walked, link.dirs))
    check("a level is read when asked (the folder window opens it)", link.folders("2014") == ["2014/Run1"]
          and len(link.folders("2015")) == 30 and link.folders("2014/Run1") == ["2014/Run1/Pinhole"])
    os.symlink(os.path.join(old_run, "gone.nxs"), os.path.join(old_run, "Pinhole_2014-02-11.nxs"))   # broken
    for n in range(3):
        with open(os.path.join(old_run, "old_%d.nxs" % n), "w") as fh:
            fh.write("old")
    link.set_sample(os.path.join(soleil, "com-antares", "2026", "Run5"))        # a full path: made relative
    check("a full path inside the project is taken as the relative folder; prefix = its last part",
          link.sample == "2026/Run5" and link.prefix == "Run5", (link.sample, link.prefix))
    check("com-antares: the file list holds the chosen folder only (not years of data); a broken file is skipped",
          link.files == [] and "2014" in link.dirs and "2026" in link.dirs, (link.files[:3], link.dirs))
    link.set_sample("BLStartUp1", "BLS")
    check("a prefix given is kept", link.prefix == "BLS")
    link.set_sample("BLStartUp1")
    folder = link.staging_dir()
    check("commissioning: the scan writes STRAIGHT into antares-soleil/com-antares/<sample> (no srv5 staging)",
          folder == os.path.join(soleil, "com-antares", "BLStartUp1") and link.direct, folder)
    with open(os.path.join(folder, "BLS_1.nxs"), "wb") as fh:
        fh.write(b"commissioning")
    link.after_scan(os.path.join(folder, "BLS_1.nxs"), lambda text: None).join(10)
    state = ruche_link.viewer_state(link.state_file)
    got = ruche_link.ask_fetch(state, "BLStartUp1/BLS_1.nxs", timeout=20)
    check("commissioning: the list knows it; the ARPES viewer gets the file itself (no copy in the cache)",
          any(p == "BLStartUp1/BLS_1.nxs" for p, _s, _m in link.files) and got == os.path.join(folder, "BLS_1.nxs")
          and state.get("direct") is True and not os.listdir(link.work_dir("viewer_cache")), got)
    ok, why = raises(lambda: link.set_sample("a/../../x"), "INSIDE the project")
    check("a sample folder name with .. is refused", ok, why)
    link.disconnect()
    resume_checks(link, ruche_link, users)
    real_refresh = ruche_link.RucheLink.refresh
    ruche_link.RucheLink.refresh = lambda self: (_ for _ in ()).throw(OSError("listing failed"))
    try:
        link.connect("com-antares")
        half = link.connected
    except OSError:
        half = link.connected
    ruche_link.RucheLink.refresh = real_refresh
    check("a connection that fails half way is not left connected", not half and not os.path.exists(link.state_file))
    check("required on the beamline servers only (Ruche mounted), not in simulation", ruche_link.required(
        {}, "tango", users) and not ruche_link.required({}, "simulation", users) and not ruche_link.required(
        {"ruche_link": {"required": False}}, "tango", users) and not ruche_link.required(
        {}, "tango", os.path.join(base, "not_mounted")))
    engine_checks(base, soleil, spool)
    print("\n%d checks, %d failed" % (len(CHECKS), CHECKS.count(False)))
    return 0 if all(CHECKS) else 1


def resume_checks(link, ruche_link, users):
    """The last project (owner, 2026-12-07): kept when the program ends, forgotten by the person's Disconnect."""
    last = link.last()
    check("the last project and its folder are kept when the program ends (disconnect without forget)",
          last.get("project") == "com-antares" and last.get("sample") == "BLStartUp1" and last.get("prefix") == "BLStartUp1"
          and oct(os.stat(link.last_file).st_mode & 0o777) == "0o600", last)
    link.resume()
    check("resume: com-antares connected again, straight into the same folder and prefix (no folder window)",
          link.connected and link.sample == "BLStartUp1" and link.prefix == "BLStartUp1", (link.sample, link.prefix))
    link.disconnect(forget=True)
    check("the person's Disconnect forgets it: nothing to resume", link.last() == {} and raises(
        link.resume, "no last project")[0])
    link.connect("20260700", "pw")
    link.set_sample("sampleB")
    link.disconnect()
    ok, why = raises(link.resume, "password")
    check("resume of a proposal: its password is needed (never stored); the last project is kept",
          ok and link.last().get("project") == "20260700", why)
    link.resume("pw")
    check("resume of a proposal with its password: the same folder", link.connected and link.sample == "sampleB"
          and link.access.alive())
    link.disconnect(forget=True)


def copies_checks(link, ruche_link, users, soleil, spool, base):
    """The copies fetched for the ARPES viewer: deleted when the connection ends; after a crash, when another
    project is connected next; never a file of com-antares."""
    cache = os.path.join(spool, "20260700", ".antares", "viewer_cache")
    ours = os.path.join(soleil, "com-antares", "keep_me.nxs")
    with open(ours, "wb") as fh:
        fh.write(b"commissioning data")

    link.connect("20260700", "pw")
    check("connect without a folder: nothing listed yet (fast), the folder window gets the first level",
          link.files == [] and "sampleA" in link.dirs and not link.folder_chosen, (link.files[:3], link.dirs))
    link.set_sample("sampleA")
    check("... the folder chosen (no reconnection): its files listed", link.folder_chosen
          and all(p.startswith("sampleA/") for p, _s, _m in link.files) and link.files, link.files[:3])
    link.disconnect()

    def fetch_one():
        link.connect("20260700", "pw", sample="sampleA")
        return ruche_link.ask_fetch(ruche_link.viewer_state(link.state_file), "old.nxs", timeout=20)

    got = fetch_one()
    link.disconnect()
    check("closing the connection (the Beamtime Assistant closes): the fetched copies of the proposal deleted, the "
          "file on Ruche kept", got.startswith(cache) and not os.listdir(cache)
          and os.path.exists(os.path.join(users, "20260700", "old.nxs")), (got, os.listdir(cache)))

    def crash():                                        # the program stopped without closing: state file left
        state = ruche_link.viewer_state(link.state_file)
        access, link.access = link.access, None
        link._stop.set()
        access.close()
        return state

    def left(state, **changes):
        with open(link.state_file, "w") as fh:
            json.dump(dict(state, **changes), fh)

    got = fetch_one()
    state = crash()
    left(state, pid=999999)                             # its process is gone
    link.connect("20260700", "pw", sample="sampleA")
    check("after a crash, the same project again: its copies kept", os.path.exists(got), os.listdir(cache))
    link.disconnect()
    got = fetch_one()
    state = crash()
    left(state, host="another-server")
    link.connect("com-antares")
    check("after a crash on another server: its copies kept (it may still run there)", os.path.exists(got))
    link.disconnect()
    left(state, pid=999999)
    link.connect("com-antares")
    check("after a crash here, another project connected (com-antares): the former proposal's copies deleted, "
          "nothing of com-antares touched", not os.path.exists(got) and os.path.exists(ours), os.listdir(cache))
    link.disconnect()
    check("disconnecting com-antares deletes nothing", os.path.exists(ours))
    os.makedirs(os.path.join(spool, "com-antares", ".antares", "viewer_cache"), exist_ok=True)
    check("never a folder of com-antares or outside the spool",
          link.clear_copies(os.path.join(soleil, "com-antares"), "com-antares") == 0
          and link.clear_copies(os.path.join(soleil, "com-antares"), "20260700") == 0
          and link.clear_copies(os.path.join(spool, "com-antares", ".antares", "viewer_cache"), "com-antares") == 0
          and os.path.exists(ours))


def engine_checks(base, soleil, spool):
    """The scan engine (simulation): refused while not connected (as on the beamline); connected: the .nxs is
    written in the srv5 staging folder, then saved into <Ruche project>/<sample> after the scan."""
    from acquisition import engine, modes, ruche_link
    from tango_access import gateway as gateway_module
    from tango_access.backend_sim import SimBackend
    os.environ.pop("ANTARES_NEXUS_DIR", None)
    gateway_module.ROOT = base
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    engine.RESULTS = os.path.join(base, "scan_results")
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        config = json.load(fh)
    config["acquisition_mode"] = "tango"
    config["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                              start_grace_s=0.5)
    config = modes.apply_mode(config)
    params = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                           "fix_energy": 95.0, "step_time_ms": 10, "n_scans": 3, "position": "All",
                           "deflx_from": -1.0, "deflx_to": 1.0, "deflx_step": 1.0}], "positions": [{"enabled": True}]}
    link = ruche_link.RucheLink(os.path.join(base, "users"), soleil, spool, state_file=os.path.join(base, "s2.json"))
    ruche_link._LINK = link
    gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                log_read_errors=False)
    manager = engine.ScanManager(gw, config)
    real = ruche_link.required
    ruche_link.required = lambda config, backend: True        # as on the beamline
    try:
        try:
            manager.start("map_cut", params)
            refused = ""
        except engine.ScanError as exc:
            refused = str(exc)
        check("engine: a scan is refused while the data are not connected", "not connected" in refused, refused)
        dry = manager.start("map_cut", params, dry_run=True)
        check("engine: a dry run is still allowed", dry["state"] == "running")
        while manager.is_busy():
            time.sleep(0.05)
        link.connect("com-antares", sample="Engine_sample")
        manager.start("map_cut", params)
        end = time.time() + 60
        while manager.is_busy() and time.time() < end:
            time.sleep(0.05)
        thread = getattr(manager, "sync_thread", None)
        if thread is not None:
            thread.join(60)
        saved = os.listdir(os.path.join(soleil, "com-antares", "Engine_sample"))
        staging = os.listdir(link.work_dir("writing"))
        check("engine (com-antares): the scan's .nxs written straight into the Ruche sample folder, nothing on srv5",
              manager.status()["state"] == "finished" and len(saved) == 1 and saved[0].startswith("Engine_sample_")
              and saved[0].endswith(".nxs") and staging == [], (manager.status()["message"], saved, staging,
                                  [l for l in manager.status()["log"] if "Ruche" in l]))
        check("engine: the log says where the file went", any("Ruche project folder directly" in line
                                                              for line in manager.status()["log"]))
        link.disconnect()
        link.connect("20260700", "pw", sample="Engine_proposal")        # the helper as the proposal account
        manager.start("map_cut", params)
        end = time.time() + 60
        while manager.is_busy() and time.time() < end:
            time.sleep(0.05)
        manager.sync_thread.join(60)
        saved = os.listdir(os.path.join(base, "users", "20260700", "Engine_proposal"))
        check("engine (proposal): written in the srv5 staging folder, then SAVED by the helper into the Ruche sample "
              "folder; staging empty", len(saved) == 1 and saved[0].startswith("Engine_proposal_")
              and os.listdir(link.work_dir("writing")) == [] and any(
                  "SAVED on Ruche" in line for line in manager.status()["log"]), (saved, manager.status()["log"][-4:]))
    finally:
        ruche_link.required = real
        link.disconnect()
        ruche_link._LINK = None


if __name__ == "__main__":
    sys.exit(main())
