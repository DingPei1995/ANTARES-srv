"""ANTARES Python Control, used where it is: programs/python_control of ANTARES-srv (no copy inside the assistant
since 2026-12-01; owner: "srv first").

    path()      the folder of Python Control: configs/assistant.json "python_control": {"path": ...}, else
                $BTA_PYTHON_CONTROL, else ../python_control beside this program (ANTARES-srv's programs/)
    ensure()    that folder on sys.path, so that its top-level packages import as in Python Control itself
                (tango_access, acquisition, config, ui, widgets, runtime, stage_model)
    config_file(name)   a file of its config/ folder (acquisition.json, layout.json, ...)
    launch(settings, module)   the command that starts Python Control's own program for `module` (Data acquisition,
                a panel): the servers give it (site/sitecustomize.py: run.sh control --tango); elsewhere this
                Python with its main.py, --tango (read only unless the assistant may write) or --simulate
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[3] / "python_control"


def path(settings: dict | None = None) -> str:
    given = ((settings or {}).get("python_control") or {}).get("path") or os.environ.get("BTA_PYTHON_CONTROL")
    return str(Path(given).expanduser()) if given else str(DEFAULT)


def ensure(settings: dict | None = None) -> str:
    folder = path(settings)
    if not os.path.isdir(folder):
        raise RuntimeError(f"ANTARES Python Control is not at {folder} (set python_control.path in "
                           "configs/assistant.json, or BTA_PYTHON_CONTROL)")
    if folder not in sys.path:
        sys.path.append(folder)
    return folder


def config_file(name: str, settings: dict | None = None) -> str:
    return os.path.join(path(settings), "config", name)


def launch(settings: dict, module: str) -> list:
    """The command that starts Python Control's own program for `module` (its single-instance rule brings an open
    one to the front)."""
    given = list((settings.get("python_control") or {}).get("launch") or [])
    if given:
        return given + ["--module", module]
    command = [sys.executable, os.path.join(path(settings), "main.py"), "--module", module]
    if settings.get("backend") == "tango":
        command.append("--tango")
        if (settings.get("tango") or {}).get("read_only", True):
            command.append("--read-only")
    else:
        command.append("--simulate")
    return command
