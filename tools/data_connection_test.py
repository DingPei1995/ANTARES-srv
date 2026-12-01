"""Server test of the data connection (tests/scan_tests/Test_Data_connection.sh -> tools/data_connection_test.sh), after
the scan tests. READ ONLY: nothing is written, moved or deleted, nothing is sent to Tango.

The data are kept only on Ruche (programs/python_control/acquisition/ruche_link.py): a proposal's .nxs is written in
<spool>/<proposal>/.antares/writing and moved to antares-users/<proposal>/<sample> after the scan; com-antares is
written straight into antares-soleil/com-antares/<sample>. This test looks at what that left:

    1. the data connection of Data acquisition (~/.antares_ruche_link.json): project, folder, sample folder, by which
       program (host, pid: still running?)
    2. the work folders on the srv5 spool (<spool>/<project>/.antares, one per project used): files NOT yet on Ruche
       (staging), the file list (time, count, newest files), requests of ARPES viewers not answered, fetched copies
       (older than a day: left by an ARPES viewer that did not close normally)
    3. Ruche: com-antares (readable here): the newest .nxs of this program, checked (state, points, data); a proposal
       folder is not readable by this account: its files are seen in the file list only
    4. the scan lock (~/.antares_scan_lock.json): free, held (who), or left by a crash
    5. the old way (before the data connection): test_data/ (the local fallback) and ~/.antares_data_paths.json
ANTARES_SPOOL_ROOT, ANTARES_SOLEIL_ROOT: other places (tests of this repository).
"""
import datetime
import json
import os
import sys
import time

sys.path.insert(0, os.getcwd())                     # run in programs/python_control


def section(title):
    print("\n=== %s" % title, flush=True)


def age(seconds):
    if seconds < 120:
        return "%.0f s" % seconds
    if seconds < 7200:
        return "%.0f min" % (seconds / 60)
    if seconds < 172800:
        return "%.1f h" % (seconds / 3600)
    return "%.1f days" % (seconds / 86400)


def files_in(folder):
    out = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            out.append((st.st_mtime, st.st_size, os.path.relpath(path, folder)))
    return sorted(out, reverse=True)


def stamp(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def main():
    from acquisition import nexus_file, ruche_link, scan_lock
    spool = os.environ.get("ANTARES_SPOOL_ROOT") or ruche_link.SPOOL_ROOT
    soleil = os.environ.get("ANTARES_SOLEIL_ROOT") or ruche_link.SOLEIL_ROOT
    now = time.time()

    section("1. The data connection of Data acquisition (%s)" % ruche_link.STATE_FILE)
    state = ruche_link.viewer_state()
    if not state:
        print("  none: no Data acquisition program is connected now (or it was closed: the file is removed then)")
    else:
        alive = scan_lock._alive_here({"host": state.get("host", "").split(".")[0], "pid": state.get("pid")})
        print("  project %s, folder %s, sample folder %s" % (state.get("project"), state.get("root"),
                                                              state.get("sample") or "(none)"))
        print("  by Data acquisition on %s (pid %s, %s), since %s%s" % (
            state.get("host"), state.get("pid"), "running" if alive else "NOT running: left by a crash",
            state.get("time"), "; com-antares: written straight to Ruche" if state.get("direct") else ""))

    section("2. Work folders on the srv5 spool (%s/<project>/.antares)" % spool)
    try:
        projects = sorted(n for n in os.listdir(spool) if os.path.isdir(os.path.join(spool, n, ".antares")))
    except OSError as exc:
        projects = []
        print("  spool not readable: %s" % exc)
    if not projects:
        print("  no project used the data connection yet")
    for project in projects:
        work = os.path.join(spool, project, ".antares")
        print("\n  -- project %s (%s)" % (project, work))
        staging = [f for f in files_in(os.path.join(work, "writing"))]
        if staging:
            print("  NOT on Ruche yet (staging; saved at the next scan or connection of that project):")
            for t, size, name in staging:
                print("     %s  %9.1f MB  %s  (%s ago)" % (stamp(t), size / 1e6, name, age(now - t)))
        else:
            print("  staging: empty (every scan of this project is on Ruche)")
        try:
            with open(os.path.join(work, "file_list.json"), "r", encoding="utf-8") as fh:
                listing = json.load(fh)
            files = listing.get("files") or []
            print("  file list of %s: %d file(s), %d folder(s): %s" % (listing.get("time"), len(files),
                                                                    len(listing.get("dirs") or []),
                                                                    ", ".join(listing.get("dirs") or [])[:300]))
            for f in files[:10]:
                print("     %s  %9.1f MB  %s" % (stamp(f["mtime"]), f["size"] / 1e6, f["path"]))
        except (OSError, ValueError) as exc:
            print("  file list: not read (%s)" % exc)
        waiting = [n for n in (os.listdir(os.path.join(work, "requests"))
                               if os.path.isdir(os.path.join(work, "requests")) else [])]
        print("  ARPES viewer requests waiting: %s" % (", ".join(waiting) if waiting else "none"))
        cache = files_in(os.path.join(work, "viewer_cache"))
        old = [c for c in cache if now - c[0] > ruche_link.CACHE_HOURS * 3600]
        print("  fetched copies for ARPES viewers: %d (%.1f MB)%s" % (
            len(cache), sum(c[1] for c in cache) / 1e6, "; %d older than a day (an ARPES viewer that did not close "
                                                         "normally; removed at the next connection)" % len(old)
            if old else ""))

    section("3. Ruche")
    commissioning = os.path.join(soleil, "com-antares")
    newest = [f for f in files_in(commissioning) if f[2].endswith(".nxs")][:40] if os.path.isdir(commissioning) else []
    print("  com-antares (%s): %d .nxs among the newest files; the 5 newest checked:" % (commissioning, len(newest)))
    for t, size, name in newest[:5]:
        print("   %s  %.1f MB  %s" % (stamp(t), size / 1e6, name))
        print("\n".join("      " + line for line in nexus_file.summary(os.path.join(commissioning, name))[:6]))
    for project in [p for p in projects if p != "com-antares"]:
        folder = os.path.join(ruche_link.USERS_ROOT, project)
        print("  %s: %s" % (folder, "readable here" if os.access(folder, os.R_OK | os.X_OK) else
                            "not readable by this account (only the proposal account): see its file list above"))

    section("4. The scan lock (%s)" % scan_lock.lock_path())
    owner = scan_lock.holder()
    raw = scan_lock._read(scan_lock.lock_path())
    if owner:
        print("  HELD: %s" % scan_lock.describe(owner))
    elif raw:
        print("  left by a crashed program (taken over at the next scan): %s" % scan_lock.describe(raw))
    else:
        print("  free")

    section("5. The old way (before the data connection)")
    from acquisition import data_sync
    print("  last paths read from the RecordingManager (%s): %s" % (data_sync.PATHS_FILE,
                                                                     data_sync.remembered() or "none"))
    local = os.environ.get("ANTARES_NEXUS_FALLBACK", "")
    old = [f for f in files_in(local) if f[2].endswith(".nxs")] if local and os.path.isdir(local) else []
    print("  local fallback folder %s: %d .nxs%s" % (local or "(not set)", len(old),
                                                    (", newest %s" % stamp(old[0][0])) if old else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
