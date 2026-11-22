"""ARPES viewer, as it is, beside the workbench: started as its own program with its agent bridge
(`--agent-bridge`), and asked -- only when the person presses a button of the ANTARES panel -- which SPEM and map
windows are open, where their cursors are, and what the k conversion of a map says (Γ, "Sample rotation").

Nothing of ARPES viewer is changed: the questions go through its bridge (`python` request, the same one its AI
assistant uses; each request appears in its agent steps). The bridge client is ARPES viewer's own
(agent/bridge.py, copied).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from .._vendor.arpes_viewer import bridge

# run inside ARPES viewer: the visible SPEM and map windows, with their file, cursor and k conversion
_WINDOWS = r'''
from arpes_viewer.ui.viewers.windows import SpatialScanWindow, ContourWindow
out = []
for w in QtWidgets.QApplication.topLevelWidgets():
    if not isinstance(w, (SpatialScanWindow, ContourWindow)) or not w.isVisible():
        continue
    d = w.data
    s = d.scan
    item = {"title": w.windowTitle(), "kind": d.kind, "path": getattr(d, "path", None),
            "entry": getattr(d, "entry", None)}
    if isinstance(w, SpatialScanWindow):
        row, col = w._pixel
        item.update(window="spem", pixel=[int(row), int(col)], x=float(s.x[col]), y=float(s.y[row]))
    else:
        pos = w.view.readout_position()
        item.update(window="map", cursor=None if pos is None else [float(pos[0]), float(pos[1])])
        k = getattr(w, "_kconv_dialog", None)
        if k is not None:
            item.update(gamma=[float(k.theta_box.value()), float(k.phi_box.value())],
                        rotation=float(k.azimuth_box.value()))
    out.append(item)
print("@@" + json.dumps(out))
'''


class ViewerLink:
    def __init__(self, settings: dict):
        from ..viewer_app import CONFIG_DIR
        cfg = settings.get("arpes_viewer") or {}
        self.path = cfg.get("path") or ""                   # another ARPES viewer than the bundled one
        self.tools = cfg.get("tools")
        self.python = cfg.get("python") or sys.executable
        self.proc: subprocess.Popen | None = None
        # the experiment version keeps its own settings (and bridge file), apart from a normal ARPES viewer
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
        try:
            os.remove(bridge.config_path())                     # the old port / token of a closed viewer
        except OSError:
            pass
        self.proc = subprocess.Popen([self.python, "-m", "beamtime_assistant.viewer_app"], env=env)
        end = time.time() + wait_s
        while time.time() < end:
            if self.proc.poll() is not None:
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

    def windows(self) -> list[dict]:
        """The visible SPEM and map windows of ARPES viewer."""
        out = self.python_code(_WINDOWS)
        line = next((ln for ln in out.splitlines() if ln.startswith("@@")), None)
        if line is None:
            raise RuntimeError("ARPES viewer did not answer as expected:\n" + out[-800:])
        return json.loads(line[2:])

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
