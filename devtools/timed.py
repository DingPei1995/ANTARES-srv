#!/usr/bin/env python3
"""Run a test suite and keep how long it takes when it PASSES (owner, 2026-12-07: a test running for 5 min or more
should say whether that is normal or stuck).

    python devtools/timed.py <name> [--cwd DIR] -- <command ...>
    python devtools/timed.py --list

At the start it prints the usual time of <name> (median of the last successful runs, and the slowest), so whoever
waits knows when to worry ("over 2x the usual: probably stuck"). On success (exit code 0) the duration is added to
devtools/test_times.json (committed: every session, cloud or server, inherits it; the last 10 runs per name).
A failed or interrupted run is not recorded. The exit code is the command's.

Names in use: see `--list`, or the table in CLAUDE.md.
"""
import json
import os
import socket
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TIMES = os.environ.get("ANTARES_TEST_TIMES") or os.path.join(HERE, "test_times.json")
KEEP = 10


def load():
    try:
        with open(TIMES, "r", encoding="utf-8") as fh:
            content = json.load(fh)
        return content if isinstance(content, dict) else {}
    except (OSError, ValueError):
        return {}


def save(content):
    with open(TIMES + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(content, fh, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(TIMES + ".tmp", TIMES)


def mmss(seconds):
    seconds = int(round(seconds))
    return "%d:%02d" % (seconds // 60, seconds % 60)


def usual(runs):
    """(text, median seconds) of the successful runs, or ("no successful run recorded yet", None)."""
    if not runs:
        return "no successful run recorded yet", None
    seconds = [r["seconds"] for r in runs]
    median = statistics.median(seconds)
    return ("usually %s (%d run%s: %s .. %s)" % (mmss(median), len(seconds), "" if len(seconds) == 1 else "s",
                                                  mmss(min(seconds)), mmss(max(seconds))), median)


def main(argv):
    if argv[:1] == ["--list"]:
        content = load()
        for name in sorted(content):
            print("%-40s %s" % (name, usual(content[name])[0]))
        return 0
    if "--" not in argv or argv.index("--") < 1:
        print(__doc__)
        return 2
    head, command = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    name, cwd = head[0], None
    if "--cwd" in head:
        cwd = head[head.index("--cwd") + 1]
    text, median = usual(load().get(name, []))
    print("[timed] %s: %s; started %s%s" % (name, text, time.strftime("%H:%M:%S"),
                                            "; over %s: probably stuck" % mmss(2 * median + 30) if median else ""),
          flush=True)
    start = time.time()
    try:
        code = subprocess.call(command, cwd=cwd)
    except KeyboardInterrupt:
        print("[timed] %s: interrupted after %s (not recorded)" % (name, mmss(time.time() - start)), flush=True)
        return 130
    took = time.time() - start
    if code == 0:
        content = load()
        runs = content.setdefault(name, [])
        runs.append({"seconds": round(took, 1), "date": time.strftime("%Y-%m-%d %H:%M"),
                     "host": socket.gethostname()[:40]})
        content[name] = runs[-KEEP:]
        save(content)
        print("[timed] %s: PASSED in %s (%s before this run)" % (name, mmss(took), text), flush=True)
    else:
        print("[timed] %s: FAILED (exit %d) after %s; not recorded" % (name, code, mmss(took)), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
