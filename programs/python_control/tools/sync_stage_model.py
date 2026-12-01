# -*- coding: utf-8 -*-
"""
Copy the core of ANTARES-stage-alignment into stage_model/, and its calibrations into config/stage_alignment/
(development machine; run it after every change of ANTARES-stage-alignment, then run tests/test_acquisition_modes.py:
the anti-collision check of the scans, acquisition/preflight.py, uses it).

    python tools/sync_stage_model.py [--stage DIR] [--check]

DIR: the ANTARES-stage-alignment checkout (default ../ANTARES-stage-alignment). The files of FILES are copied
unchanged except for REWRITES (where calibration.py looks for the calibrations: config/stage_alignment/ here);
every configs/calibration_*.json is copied, and a calibration of config/stage_alignment/ that is no longer upstream
is removed. The upstream commit is written in stage_model/README.md.
--check copies nothing: it names the files that differ (exit code 1 if any).
"""
import argparse
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = "src/quickalignment/core"
FILES = ("calibration", "collision", "fileio", "geometry", "schematic", "stage")    # the QuickAlignment core
REWRITES = {"calibration": [(r"REPO_ROOT = Path\(__file__\)\.resolve\(\)\.parents\[\d+\]",
                             "REPO_ROOT = Path(__file__).resolve().parents[1]"),
                            (r'DEFAULT_FOLDER = REPO_ROOT / "configs"',
                             'DEFAULT_FOLDER = REPO_ROOT / "config" / "stage_alignment"')]}
CONFIGS = os.path.join(ROOT, "config", "stage_alignment")
README = os.path.join(ROOT, "stage_model", "README.md")
MARK = "Upstream commit: "


def wanted(stage):
    """{destination path: bytes}"""
    out = {}
    for name in FILES:
        with open(os.path.join(stage, CORE, name + ".py"), "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
        for pattern, new in REWRITES.get(name, ()):
            text, n = re.subn(pattern, new, text)
            if n != 1:
                raise SystemExit("%s.py: '%s' found %d times upstream: update REWRITES" % (name, pattern, n))
        out[os.path.join(ROOT, "stage_model", name + ".py")] = text.encode("utf-8")
    for path in sorted(glob.glob(os.path.join(stage, "configs", "calibration_*.json"))):
        with open(path, "rb") as fh:
            out[os.path.join(CONFIGS, os.path.basename(path))] = fh.read()
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--stage", default=os.path.join(os.path.dirname(ROOT), "ANTARES-stage-alignment"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    files = wanted(args.stage)
    stale = [p for p in glob.glob(os.path.join(CONFIGS, "calibration_*.json")) if p not in files]
    changed = []
    for path, data in files.items():
        old = open(path, "rb").read() if os.path.exists(path) else None
        if old != data:
            changed.append(path)
            if not args.check:
                with open(path, "wb") as fh:
                    fh.write(data)
    if not args.check:
        for path in stale:
            os.remove(path)
    commit = subprocess.check_output(["git", "-C", args.stage, "log", "-1", "--date=short", "--format=%h %ad %s"],
                                     text=True).strip()
    for path in changed + stale:
        print(("differs  " if args.check else "copied   " if path in changed else "removed  ")
              + os.path.relpath(path, ROOT))
    if args.check:
        return 1 if changed or stale else 0
    with open(README, "r", encoding="utf-8") as fh:
        lines = [l for l in fh.read().splitlines() if not l.startswith(MARK)]
    lines.insert(2, MARK + "DingPei1995/ANTARES-stage-alignment " + commit)
    if lines[3].strip():
        lines.insert(3, "")
    with open(README, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("%d file(s) copied, %d removed; ANTARES-stage-alignment %s" % (len(changed), len(stale), commit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
