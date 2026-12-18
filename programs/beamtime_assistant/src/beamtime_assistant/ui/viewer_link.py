"""ARPES viewer (experimental version, viewer_app.py) beside the workbench: started as its own program with its agent
bridge (`--agent-bridge`); the workbench lists the data folder in it and opens the twin's new files there. The
bridge client is ARPES viewer's own (agent/bridge.py, copied).

The other way, ARPES viewer's buttons (Cursor -> Targets & positions, Line -> SRn, Cursor -> lens axis, the AI assistant)
ask the workbench through workbench_link.py; its address goes to ARPES viewer in the environment.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from .._vendor.arpes_viewer import bridge

class ViewerLink:
    def __init__(self, settings: dict):
        from ..viewer_app import CONFIG_DIR
        cfg = settings.get("arpes_viewer") or {}
        self.path = cfg.get("path") or ""                   # another ARPES viewer than the bundled one
        self.tools = cfg.get("tools")
        self.python = cfg.get("python") or sys.executable
        self.proc: subprocess.Popen | None = None
        # the experimental version keeps its own settings (and bridge file), apart from a normal ARPES viewer
        os.environ.setdefault("ARPES_VIEWER_CONFIG_DIR", CONFIG_DIR)

    # ------------------------------------------------------------------ the program
    def running(self) -> bool:
        try:
            bridge.request("status", timeout=3)
            return True
        except Exception:                                       # noqa: BLE001
            return False

    def start(self, wait_s: float = 60.0) -> str:
        """Start ARPES viewer with its bridge (unless it already answers)."""
        if self.running():
            return "ARPES viewer is already open (with its agent bridge)."
        env = dict(os.environ)
        src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
        if self.path:
            env["BTA_ARPES_VIEWER_PATH"] = self.path
        if self.tools is not None:
            env["BTA_VIEWER_TOOLS"] = json.dumps(self.tools)
        stale = True
        try:
            old = bridge.read_config()
            pid = int(old.get("pid") or 0)
            if pid > 0:
                os.kill(pid, 0)
                stale = False
        except Exception:                                       # noqa: BLE001 (missing or dead process)
            pass
        if stale:
            try:
                os.remove(bridge.config_path())                 # the old port / token of a closed viewer
            except OSError:
                pass
        self.proc = subprocess.Popen([self.python, "-m", "beamtime_assistant.viewer_app"], env=env)
        end = time.time() + wait_s
        while time.time() < end:
            if self.proc.poll() is not None:
                if self.running():                              # handed off to an already-open ARPES viewer
                    return "ARPES viewer is already open (with its agent bridge)."
                raise RuntimeError("ARPES viewer stopped at once: is it installed (pip install arpes-viewer), or "
                                   "is 'arpes_viewer.path' in configs/assistant.json its folder?")
            if self.running():
                return "ARPES viewer started."
            time.sleep(0.5)
        raise RuntimeError("ARPES viewer did not answer within %.0f s." % wait_s)

    def add(self, paths) -> dict:
        paths = [paths] if isinstance(paths, str) else list(paths)
        return bridge.request("add_files", paths=paths)

    def python_code(self, code: str) -> str:
        return bridge.request("python", code=code).get("output", "")

    def open_newest(self, path: str) -> None:
        """Add a file and open it in its viewer window (as a double-click on its row)."""
        self.add([path])
        name = os.path.basename(path)
        self.python_code(
            "rows = L.rows()\n"
            f"hits = [r for r in rows if os.path.basename(str(r.get('path') or '')) == {name!r}]\n"
            "if hits: L.open(hits[-1]['row'])\n")

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
