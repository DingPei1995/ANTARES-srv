"""Copy the parts of the two upstream programs that the Beamtime Assistant uses.

    python devtools/sync_upstream.py [--stage DIR] [--viewer DIR] [--only KEY ...] [--check]

The upstream repositories default to folders next to this one:
    ../ANTARES-stage-alignment   (QuickAlignment: stage model, alignment computations, calibration configs)
    ../ARPES-viewer              (the ANTARES NeXus reader, the MCP protocol)
ANTARES Python Control is NOT copied (since 2026-12-01, owner: "srv first"): the assistant uses it where it is,
programs/python_control of ANTARES-srv (src/beamtime_assistant/python_control.py).

Files are copied unchanged (a copied configuration whose upstream file is gone is removed), except for one
mechanical rewrite of absolute imports so that they live under
`beamtime_assistant._vendor` (listed in REWRITES). Small stub files replace the upstream modules that are not
copied (STUBS). The commit of each upstream repository is written to UPSTREAM.md.

`--check` copies nothing: it says which vendored files differ from upstream (exit code 1 if any).
`--only stage` (or viewer) copies one upstream program only; the others' lines of UPSTREAM.md are kept.
Never edit a file under src/beamtime_assistant/_vendor by hand: change it upstream and sync again; adapt it in
the assistant's own modules (control/beamline.py, stage/service.py, data/...) instead.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "src" / "beamtime_assistant" / "_vendor"
PKG = "beamtime_assistant._vendor"

# (upstream key, source path relative to the upstream root, destination relative to ROOT)
FILES = [
    # QuickAlignment (ANTARES-stage-alignment): relative imports, copied as they are
    *[("stage", f"src/quickalignment/core/{n}.py", f"src/beamtime_assistant/_vendor/quickalignment/core/{n}.py")
      for n in ("calibration", "collision", "fileio", "geometry", "motors", "photon_energy", "session", "stage")],
    *[("stage", f"src/quickalignment/alignment/{n}.py",
       f"src/beamtime_assistant/_vendor/quickalignment/alignment/{n}.py")
      for n in ("bz_target", "photo", "riser_edges", "rotation")],
    *[("stage", f"src/quickalignment/agent/{n}.py", f"src/beamtime_assistant/_vendor/quickalignment/agent/{n}.py")
      for n in ("alignment", "common", "photos")],
    *[("stage", f"src/quickalignment/realsample/{n}.py",
       f"src/beamtime_assistant/_vendor/quickalignment/realsample/{n}.py") for n in ("spem_nxs", "fit")],
    ("stage", "src/quickalignment/core/schematic.py", "src/beamtime_assistant/_vendor/quickalignment/core/schematic.py"),
    # QuickAlignment's own windows (plate and optic choice, Samples, Stage & Optics, Rotate sample): the
    # workbench opens with them, unchanged
    *[("stage", f"src/quickalignment/ui/{n}.py", f"src/beamtime_assistant/_vendor/quickalignment/ui/{n}.py")
      for n in ("__init__", "_qt", "calibration_dialog", "device_match", "main_window",
                "focus_pull_box", "photo_cache", "photo_dialog", "photo_widgets", "piezo_box", "plate_choice", "plate_editor", "wafer_presets",
                "quick_rotation_panel", "riser_finder", "rotation_panel", "stage_panel")],
    # ARPES viewer: the ANTARES reader and what it needs
    *[("viewer", f"arpes_viewer/loader/{n}.py", f"src/beamtime_assistant/_vendor/arpes_viewer/loader/{n}.py")
      for n in ("scan", "native", "incomplete")],
    ("viewer", "arpes_viewer/loader/beamlines/antares.py",
     "src/beamtime_assistant/_vendor/arpes_viewer/loader/beamlines/antares.py"),
    ("viewer", "arpes_viewer/agent/protocol.py", "src/beamtime_assistant/agent/protocol.py"),
    # the client of ARPES viewer's agent bridge: the workbench talks to the ARPES viewer open on screen
    ("viewer", "arpes_viewer/agent/bridge.py", "src/beamtime_assistant/_vendor/arpes_viewer/bridge.py"),
]

# folders copied whole (upstream key, source folder, destination folder, pattern)
FOLDERS = [("stage", "configs", "configs/stage_alignment", "calibration_*.json"),
           ("stage", "configs", "configs/stage_alignment", "optics_vs_hv.json")]

# whole programs copied unchanged (no rewrite): run as they are, with their folder first on the Python path
APPS = "src/beamtime_assistant/_apps"
TREES = [("viewer", "arpes_viewer", f"{APPS}/arpes_viewer")]
SKIP = ("__pycache__", ".pyc", "agent_bridge.json")
ROOT_FILES = []

# ARPES viewer's modules left out of the experimental version (viewer_app.py): only the tools it does not offer use
# them (crystal, calculated bands, tight binding, Fermi pocket, ridge detection, cut arithmetic, detector
# corrections) and the readers of other beamlines (ANTARES files only; cassiopee.py stays, the SES text reader
# needs it). They are only imported inside the functions that open those tools.
VIEWER_LEFT_OUT = tuple(f"{APPS}/arpes_viewer/{p}" for p in (
    *(f"ui/panels/{n}.py" for n in ("bandfinder", "bands", "bz3d", "crystal", "cutops", "detector", "fsview",
                                    "pocket", "ridge", "tightbinding")),
    *(f"tools/crystal/{n}.py" for n in ("bandfiles", "bands", "compare", "fermisurface", "planecut", "tightbinding")),
    "tools/spectra/pocket.py", "tools/processing/ridge.py", "tools/processing/detector.py",
    # ARPES viewer's own MCP server: the AI app talks to the Beamtime Assistant's server only
    "agent/server.py", "agent/__main__.py",
    *(f"loader/beamlines/{n}.py" for n in ("alba", "ape", "bessy", "cassiopee_spin", "diamond", "i09", "maestro",
                                           "maxiv", "sgm4", "solaris"))))

REWRITES = [
    (re.compile(r"\barpes_viewer\.loader\b"), f"{PKG}.arpes_viewer.loader"),
]

STUBS = {
    "src/beamtime_assistant/_vendor/__init__.py":
        '"""Copies of the upstream programs (devtools/sync_upstream.py). Do not edit: sync again."""\n',
    "src/beamtime_assistant/_vendor/quickalignment/__init__.py":
        '"""QuickAlignment (ANTARES-stage-alignment), the Qt-free part. Copied by devtools/sync_upstream.py."""\n',
    "src/beamtime_assistant/_vendor/quickalignment/core/__init__.py": "",
    "src/beamtime_assistant/_vendor/quickalignment/alignment/__init__.py": "",
    "src/beamtime_assistant/_vendor/quickalignment/realsample/__init__.py": "",
    "src/beamtime_assistant/_vendor/quickalignment/agent/__init__.py":
        '"""Only AlignmentSession of QuickAlignment\'s agent API (the MCP server and the calibration are not copied)."""\n'
        "from .alignment import AlignmentSession\nfrom .common import APIError\n\n"
        '__all__ = ["AlignmentSession", "APIError"]\n',
    "src/beamtime_assistant/_vendor/arpes_viewer/__init__.py":
        '"""ARPES viewer: only the ANTARES reader. Copied by devtools/sync_upstream.py."""\n',
    "src/beamtime_assistant/_vendor/arpes_viewer/loader/__init__.py": "",
    "src/beamtime_assistant/_vendor/arpes_viewer/loader/beamlines/__init__.py": "",
    "src/beamtime_assistant/_vendor/arpes_viewer/loader/registry.py":
        '"""Stub of ARPES viewer\'s reader registry: the assistant reads ANTARES files only and calls the reader\n'
        'directly (data/folder.py), so registering does nothing."""\n\n\n'
        "class Loader:\n    name = \"\"\n    description = \"\"\n    patterns = ()\n    priority = 0\n\n\n"
        "LOADERS = []\n\n\ndef register(loader):\n    LOADERS.append(loader)\n    return loader\n",
}

DEFAULTS = {"stage": "ANTARES-stage-alignment", "viewer": "ARPES-viewer"}
NAMES = {"stage": "DingPei1995/ANTARES-stage-alignment", "viewer": "DingPei1995/ARPES-viewer"}


def default_folder(key: str) -> Path:
    """Where an upstream program is by default."""
    return ROOT.parent / DEFAULTS[key]


def rewrite(text: str) -> str:
    for pattern, replacement in REWRITES:
        text = pattern.sub(replacement, text)
    return text


def commit(folder: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(folder), "log", "-1", "--format=%h %cs %s", "--", "."],
                             capture_output=True, text=True, check=True).stdout.strip()
        return out or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return "unknown (not a git checkout)"


def kept(key: str) -> str:
    """The commit UPSTREAM.md gives for an upstream program not synced this time (--only)."""
    try:
        for line in (ROOT / "UPSTREAM.md").read_text(encoding="utf-8").splitlines():
            if line.startswith(f"| {DEFAULTS[key]} |"):
                return line.rstrip(" |").split(" | ")[-1]
    except OSError:
        pass
    return "unknown"


def plan(roots: dict) -> list[tuple[Path, Path, bool]]:
    """(source, destination, rewrite?) for every file to copy (of the upstream programs in `roots`)."""
    out = []
    for key, src, dst in FILES:
        if key in roots:
            out.append((roots[key] / src, ROOT / dst, src.endswith(".py")))
    for key, src, dst, pattern in FOLDERS:
        if key not in roots:
            continue
        for path in sorted((roots[key] / src).glob(pattern)):
            out.append((path, ROOT / dst / path.name, False))
    for key, src, dst in ROOT_FILES:
        if key in roots:
            out.append((roots[key] / src, ROOT / dst, None))
    for key, src, dst in TREES:
        if key not in roots:
            continue
        for path in sorted((roots[key] / src).rglob("*")):
            target = ROOT / dst / path.relative_to(roots[key] / src)
            if (path.is_file() and not any(x in str(path) for x in SKIP)
                    and target.relative_to(ROOT).as_posix() not in VIEWER_LEFT_OUT):
                out.append((path, target, None))
    return out


def removed_upstream(roots: dict) -> list[Path]:
    """Copied files whose upstream file is gone: of FOLDERS (e.g. a configuration retired upstream) and of the
    whole programs of TREES (e.g. Python Control's retired stage calibrations)."""
    out = []
    for key, src, dst, pattern in FOLDERS:
        if key in roots:
            kept = {path.name for path in (roots[key] / src).glob(pattern)}
            out += [path for path in sorted((ROOT / dst).glob(pattern)) if path.name not in kept]
    for key, src, dst in TREES:
        if key in roots:
            out += [path for path in sorted((ROOT / dst).rglob("*"))
                    if path.is_file() and not any(x in str(path) for x in SKIP)
                    and not (roots[key] / src / path.relative_to(ROOT / dst)).exists()]
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key, name in DEFAULTS.items():
        parser.add_argument(f"--{key}", default=str(default_folder(key)), help=f"folder of {NAMES[key]}")
    parser.add_argument("--check", action="store_true", help="only compare, copy nothing")
    parser.add_argument("--only", nargs="+", choices=sorted(DEFAULTS), help="sync these upstream programs only")
    args = parser.parse_args(argv)
    roots = {key: Path(getattr(args, key)) for key in DEFAULTS if not args.only or key in args.only}
    for key, folder in roots.items():
        if not folder.is_dir():
            print(f"missing upstream folder for {key}: {folder}", file=sys.stderr)
            return 2
    differ = []
    for src, dst, is_code in plan(roots):
        if is_code is None:                               # a whole program's file: bytes as they are
            raw = src.read_bytes()
            if args.check:
                if not dst.exists() or dst.read_bytes() != raw:
                    differ.append(dst.relative_to(ROOT))
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
            continue
        text = src.read_text(encoding="utf-8")
        if is_code:
            text = rewrite(text)
        if args.check:
            if not dst.exists() or dst.read_text(encoding="utf-8") != text:
                differ.append(dst.relative_to(ROOT))
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8", newline="\n")
    left_out = [rel for rel in VIEWER_LEFT_OUT if (ROOT / rel).exists()] if "viewer" in roots else []
    gone = removed_upstream(roots)
    if args.check:
        differ += [f"{rel} (left out of the experimental version)" for rel in left_out]
        differ += [f"{path.relative_to(ROOT)} (removed upstream)" for path in gone]
        for path in differ:
            print(f"differs from upstream: {path}")
        return 1 if differ else 0
    for rel in left_out:
        (ROOT / rel).unlink()
    for path in gone:
        path.unlink()
    for rel, text in STUBS.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    lines = ["# Upstream versions", "",
             "*Written by `python devtools/sync_upstream.py`; do not edit by hand.*", "",
             "The files under `src/beamtime_assistant/_vendor/`, `src/beamtime_assistant/agent/protocol.py` and",
             "`configs/stage_alignment/` are copies of these commits; `src/beamtime_assistant/_apps/` holds ARPES",
             "viewer (the package), copied unchanged. ANTARES Python Control is not copied: it is used where it is,",
             "programs/python_control of ANTARES-srv (`src/beamtime_assistant/python_control.py`):", "",
             "| Program | Repository | Commit |", "|---|---|---|"]
    for key, name in NAMES.items():
        lines.append(f"| {DEFAULTS[key]} | {name} | {commit(roots[key]) if key in roots else kept(key)} |")
    lines += ["", "Changes made while copying: absolute imports rewritten to `beamtime_assistant._vendor.*`;",
              "stubs for the modules not copied (`arpes_viewer/loader/registry.py`, package `__init__` files);",
              "ARPES viewer's modules that only its tools left out of the experimental version use (VIEWER_LEFT_OUT:",
              "crystal, bands, tight binding, pocket, ridge, cut arithmetic, detector corrections, other beamlines,",
              "its own MCP server) are not copied.", ""]
    (ROOT / "UPSTREAM.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"copied {len(plan(roots))} files; UPSTREAM.md written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
