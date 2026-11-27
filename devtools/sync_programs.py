"""Copy the ANTARES programs, unchanged, into programs/ of this repository (run on a development machine).

    python devtools/sync_programs.py [--control DIR] [--advisor DIR] [--only control|advisor] [--check]

The upstream checkouts default to folders next to this repository:
    ../ANTARES-Python-Control      -> programs/python_control   (main panel, panels, Data acquisition, Data viewer)
    ../ANTARES-beamtime-advisor    -> programs/beamtime_advisor (Beamtime Assistant, ARPES viewer, QuickAlignment)

The files git tracks upstream are copied byte for byte, except the folders listed in LEFT_OUT (documentation,
tests, logs, Windows set-up); a file of programs/<name> that is no longer upstream is removed. Nothing in
programs/ is edited here: what the beamline servers need on top (Linux start of the Tango Java tools, the
Operate launchers) is done at start-up by site/sitecustomize.py. UPSTREAM.md records the commits.

--check copies nothing: it names the files that differ from upstream (exit code 1 if any).
"""
import argparse
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAMS = {
    "control": ("ANTARES-Python-Control", "programs/python_control"),
    "advisor": ("ANTARES-beamtime-advisor", "programs/beamtime_advisor"),
}
LEFT_OUT = {
    "control": ("docs/", "logs/", "tests/", "Tests_done/", "Shortcuts/", "_internal/", "Setup_Python.bat",
                "python_path.txt", ".gitignore"),
    "advisor": ("docs/", "logs/", "tests/", "devtools/", "CLAUDE.md", ".gitignore"),
}


def tracked(src):
    out = subprocess.check_output(["git", "-C", src, "ls-files", "-z"])
    return [p for p in out.decode("utf-8").split("\0") if p]


def head(src):
    try:
        return subprocess.check_output(["git", "-C", src, "log", "-1", "--date=short", "--format=%h %ad %s"],
                                       universal_newlines=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return "?"


def sync(key, src, check):
    name, dest = PROGRAMS[key]
    dest = os.path.join(REPO, dest)
    files = [p for p in tracked(src) if not p.startswith(LEFT_OUT[key])]
    differ = []
    for rel in files:
        with open(os.path.join(src, rel), "rb") as fh:
            data = fh.read()
        target = os.path.join(dest, rel)
        same = False
        if os.path.exists(target):
            with open(target, "rb") as fh:
                same = fh.read() == data
        if same:
            continue
        differ.append(rel)
        if not check:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(data)
            os.chmod(target, os.stat(os.path.join(src, rel)).st_mode & 0o777)
    keep = set(files)
    if os.path.isdir(dest):
        for rel in tracked_here(dest):
            if rel not in keep:
                differ.append(rel + " (no longer upstream)")
                if not check:
                    os.remove(os.path.join(dest, rel))
    return name, files, differ


def tracked_here(dest):
    """The files of programs/<name> in this repository (git), or on disk if git does not know them yet."""
    try:
        out = subprocess.check_output(["git", "-C", REPO, "ls-files", "-z", "--", dest])
        known = [os.path.relpath(os.path.join(REPO, p), dest) for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        known = []
    return [p for p in known if os.path.exists(os.path.join(dest, p))]


def write_upstream(rows):
    path = os.path.join(REPO, "UPSTREAM.md")
    old = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("| `programs/"):
                    old[line.split("|")[1].strip()] = line.rstrip("\n")
    for dest, line in rows:
        old[dest] = line
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Upstream versions\n\n*Written by `python devtools/sync_programs.py`; do not edit by hand.*\n\n"
                 "The folders under `programs/` are copies, unchanged, of these commits (documentation, tests, logs "
                 "and the Windows set-up left out):\n\n| Folder | Repository | Commit |\n|---|---|---|\n")
        for key in sorted(old):
            fh.write(old[key] + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key, (name, _) in PROGRAMS.items():
        ap.add_argument("--" + key, default=os.path.join(os.path.dirname(REPO), name), help="checkout of " + name)
    ap.add_argument("--only", choices=sorted(PROGRAMS))
    ap.add_argument("--check", action="store_true", help="compare only, copy nothing")
    args = ap.parse_args(argv)
    keys = [args.only] if args.only else list(PROGRAMS)
    failed, rows = False, []
    for key in keys:
        src = os.path.abspath(getattr(args, key))
        if not os.path.isdir(os.path.join(src, ".git")):
            print("missing checkout of %s: %s" % (PROGRAMS[key][0], src), file=sys.stderr)
            return 2
        name, files, differ = sync(key, src, args.check)
        if args.check:
            for rel in differ:
                print("differs from upstream: %s/%s" % (PROGRAMS[key][1], rel))
            failed = failed or bool(differ)
        else:
            print("%s: %d files, %d changed (%s)" % (name, len(files), len(differ), head(src)))
            rows.append(("`%s/`" % PROGRAMS[key][1], "| `%s/` | DingPei1995/%s | %s |" % (PROGRAMS[key][1], name,
                                                                                    head(src))))
    if rows:
        write_upstream(rows)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
