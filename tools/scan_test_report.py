"""The report of a scan test (tools/scan_test.sh), written after the Data acquisition program was closed.

    --session <file>   the session record: every line of every scan of this test (ANTARES_SCAN_SESSION)
    --data <folder>    the NeXus folder (test_data/): the .nxs files written since --since are checked
    --since "<date>"   start of the test (YYYY-MM-DD HH:MM:SS)
    --repo <folder>    this repository (for the error logs)

Run in programs/python_control (its acquisition.nexus_file reads the files). Read only: nothing is sent.
"""
import argparse
import datetime
import glob
import os
import sys

sys.path.insert(0, os.getcwd())


def section(title):
    print("\n=== %s" % title)


def tail_since(path, since, prefix_len=19, limit=80):
    """The lines of a log file written since `since` (lines starting with a 'YYYY-MM-DD HH:MM:SS' time)."""
    if not os.path.isfile(path):
        return []
    out, keep = [], False
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            stamp = line[:prefix_len]
            if len(stamp) == prefix_len and stamp[4] == "-" and stamp[10] == " ":
                keep = stamp >= since
            if keep:
                out.append(line.rstrip("\n"))
    return out[-limit:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--since", required=True)
    parser.add_argument("--repo", default="")
    args = parser.parse_args()
    since = datetime.datetime.strptime(args.since, "%Y-%m-%d %H:%M:%S")

    section("Session record (every line of the scans of this test)")
    lines = open(args.session, encoding="utf-8", errors="replace").read().splitlines() \
        if os.path.isfile(args.session) else []
    print("\n".join(lines) if lines else "(empty: no scan was started, or the program did not start)")
    ends = [line for line in lines if any(" %s: " % s in line for s in ("FINISHED", "STOPPED", "FAILED"))]
    real = [line for line in ends if "[dry run]" not in line]
    print("\n%d scan(s) ended: %d real, %d dry run(s)" % (len(ends), len(real), len(ends) - len(real)))

    section("NeXus files of this test (named in the scan log; local fallback folder %s)" % args.data)
    from acquisition import nexus_file
    named = [line.split("): ", 1)[1].split("   [", 1)[0].strip() for line in lines
             if "NeXus file (written point by point" in line and "): " in line]
    local = [p for p in glob.glob(os.path.join(args.data, "*.nxs"))
             if datetime.datetime.fromtimestamp(os.path.getmtime(p)) >= since]
    files = sorted(set(p for p in named if os.path.isfile(p)) | set(local))
    for path in named:
        if not os.path.isfile(path):
            print("MISSING: %s (named in the scan log)" % path)
    for path in files:
        print("\n".join(nexus_file.summary(path)))
        print("   size %.1f MB" % (os.path.getsize(path) / 1e6))
    print("%d file(s)%s" % (len(files), "" if len(files) == len(real) else
                            "   <- NOT one per real scan (%d real scans ended)" % len(real)))

    section("Errors and warnings of the program during the test")
    log = os.path.join(os.getcwd(), "logs", "app_acquisition.log")
    shown = [line for line in tail_since(log, args.since, limit=2000)
             if any(w in line for w in ("ERROR", "WARNING", "Traceback", "Exception"))]
    print("\n".join(shown[-60:]) if shown else "(none in logs/app_acquisition.log)")
    if args.repo:
        errors = os.path.join(args.repo, "error_logs", "write_errors_%s.log" % args.since[:10])
        lines = tail_since(errors, args.since, limit=60)
        print("\nerror_logs (failed or refused commands / writes):")
        print("\n".join(lines) if lines else "(none)")
        launcher = tail_since(os.path.join(args.repo, "logs", "launcher_errors.log"), args.since, limit=40)
        if launcher:
            print("\nlogs/launcher_errors.log:")
            print("\n".join(launcher))
    return 0


if __name__ == "__main__":
    sys.exit(main())
