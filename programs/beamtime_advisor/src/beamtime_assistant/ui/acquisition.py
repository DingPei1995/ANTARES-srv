"""Data acquisition: ANTARES Python Control's Data acquisition program, its own windows, in this process.

Python Control's launcher (`ui/acquisition.py` of _apps/antares_control, unchanged) with its cards: Analyser
(GenAcqTE.vi), Map/Cut, Photon Energy, SPEM, Focus, Beamline Alignment, Custom scan, Data storage and Data viewer.
Each scan window starts Python Control's Data viewer (`Data_Viewer.pyw`, a program of its own). Opening a card
sends nothing and runs nothing.

It has its own Python Control context (gateway, poller, scan engine), apart from Motor positions:

* backend "tango": the beamline through PyTango, **read only whatever the settings say** (reading, dry runs and
  the Data viewer work; Start, Set and every command are refused). A path to the beamline that writes must go
  through control/safety.py and the approval queue, so there is none here.
* any other backend (the twin): Python Control's simulated devices (nothing leaves this PC), writable, so that
  the scans can be tried and followed in the Data viewer.

Python Control's own settings (config/settings.json of the copy) give the rest, e.g. "show_dry_run".
"""
from __future__ import annotations

import json
import os
import sys

from .chamber import control_path, styled

TITLE = "Data acquisition"


def acquisition_backend(settings: dict) -> str:
    """"tango" (read only) when the assistant runs on the beamline, else "simulation"."""
    return "tango" if settings.get("backend") == "tango" else "simulation"


class Acquisition:
    """Python Control's Data acquisition, built when its card is first opened."""

    def __init__(self, assistant):
        self.a = assistant
        self.ctx = None
        self.window = None
        self.note = ""
        self.backend = acquisition_backend(assistant.settings)
        self.bind_viewer = True                         # scan windows start the Data viewer (False in tests)

    @property
    def read_only(self) -> bool:
        return self.backend == "tango" or (self.ctx is not None and self.ctx.gateway.read_only)

    def _context(self):
        path = control_path(self.a.settings)
        if path not in sys.path:
            sys.path.append(path)                       # Python Control's own top-level modules
        from config import settings as pc_settings
        from tango_access.gateway import make_gateway
        from tango_access.poller import Poller
        from acquisition.engine import ScanManager
        from runtime import atk
        from ui.app import AppContext, _load_data
        settings = pc_settings.DEFAULTS.copy()
        with open(os.path.join(path, "config", "settings.json"), "r", encoding="utf-8") as fh:
            settings.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
        settings.update(backend=self.backend, api_enabled=False, agent_control_enabled=False, confirm_on_close=False)
        if self.backend == "tango":
            t = self.a.settings.get("tango") or {}
            settings.update(read_only=True, allow_unlock_in_ui=False, tango_host=t.get("tango_host") or "",
                            timeout_ms=int(t.get("timeout_ms", settings.get("timeout_ms", 3000))))
        else:                                           # simulated devices: nothing reaches the beamline
            settings.update(read_only=False, allow_unlock_in_ui=True)
        data = _load_data()
        gateway = make_gateway(settings, data)
        if self.backend == "tango" and not (gateway.read_only and not gateway.allow_unlock):
            raise RuntimeError("Data acquisition on Tango must be read only")
        poller = Poller(gateway, settings["poll_period_s"], settings["max_workers"],
                        settings["retry_failed_after_s"], settings.get("release_connections_after_s", 60))
        ctx = styled(AppContext(settings, data, gateway, poller, ScanManager(gateway)))
        atk.SETTINGS = settings
        return ctx

    def open(self):
        """The launcher of Data acquisition, raised if open, else opened (its context built the first time)."""
        if self.window is not None:
            try:
                w = self.window
                w.showNormal() if w.isMinimized() else w.show()
                w.raise_()
                w.activateWindow()
                return w
            except RuntimeError:                        # deleted
                self.window = None
        if self.backend == "tango" and self.program_running():
            self.note = "Data acquisition is already open as its own program: it was brought to the front"
            self.a.journal.add("data_acquisition_shown", program="Data acquisition (Python Control)")
            return None
        if self.ctx is None:
            self.ctx = self._context()
        self.ctx.bind_viewer = self.bind_viewer
        from ui.acquisition import AcquisitionWindow
        from widgets import style
        w = AcquisitionWindow(self.ctx)
        w.setStyleSheet(style.SHEET)                    # Python Control's look (cards, red STOP), this window only
        w.setWindowTitle(f"{TITLE} — Python Control ({'Tango, read only' if self.read_only else 'simulation'})")
        self.ctx.main = w
        w.destroyed.connect(lambda *_: setattr(self, "window", None))
        self.window = w
        w.show()
        self.a.journal.add("data_acquisition_opened", backend=self.backend, read_only=self.read_only)
        return w

    def program_running(self) -> bool:
        """Python Control's Data acquisition program is open on this server (one program per server): asked to
        come to the front instead of opening a second Data acquisition here."""
        path = control_path(self.a.settings)
        if path not in sys.path:
            sys.path.append(path)
        try:
            from runtime import single_instance
            return single_instance.ask("acquisition", "show")
        except Exception:                               # noqa: BLE001 (no Qt network module: open it here)
            return False

    def is_open(self) -> bool:
        try:
            return self.window is not None and self.window.isVisible()
        except RuntimeError:
            return False

    def open_count(self) -> int:
        if self.ctx is None:
            return 0
        return sum(1 for w in self.ctx.windows.values() if w is not None) + (1 if self.is_open() else 0)

    def busy(self) -> bool:
        return self.ctx is not None and self.ctx.scans.is_busy()

    def close_all(self):
        """Stop the scan (if one runs), close the launcher and its windows, stop the readings."""
        if self.ctx is None:
            return
        self.ctx.scans.stop()
        for w in [*self.ctx.windows.values(), self.window]:
            if w is None:
                continue
            try:
                w.force_close = True
                w.close()
            except RuntimeError:
                pass
        self.window = None
        self.ctx.presets.abort()
        self.ctx.poller.stop()
