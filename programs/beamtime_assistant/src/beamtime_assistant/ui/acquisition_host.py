"""Data acquisition inside the Beamtime Assistant: Python Control's own program, opened in this
process, so that the data connection set at the top of the main panel (Data storage) is the one its scans use.

Python Control is not copied: its Data acquisition launcher (`ui/acquisition.py` AcquisitionWindow) and its Data
storage card (`DataConnectionCard`, the connection to the project folder on Ruche, `acquisition/ruche_link.py`) are
used as they are, on one context of their own (`AppContext` with its gateway, poller and scan engine), apart from the
read-only context of Motor positions (ui/chamber.py):

* the gateway is made as Python Control's program makes it (`config.settings.load` with the options its launcher
  gets: `--tango`, read only unless the Assistant may write, i.e. the access switch on the servers; `--simulate`
  with the digital twin), so the scans can move motors exactly as in Python Control's own program;
* the connection (`ruche_link.current()`, one per process) is made in the main panel's Data storage card; the Data
  acquisition launcher shows its state and sends the person back here (`ctx.data_storage_host`);
* the digital twin (backend "twin"): the gateway's backend is the twin's (`twin/world.py` TwinBackend, the same
  world as the Assistant's own control), so a scan started here moves the twin's stage and its analyser (patched
  into Python Control's engine by control/beamline.py) measures the twin's samples; every scan is stepped by the
  engine itself (the twin has no ScanServer), as for the Assistant's own scans;
* one Data acquisition per server: the single-instance key "acquisition" is claimed while its window is open (a
  Data acquisition started alone elsewhere, e.g. by a scan test, is brought to the front instead).

The scans keep Python Control's own checks (limits, anti-collision with the global optic in use, the scan lock
between servers).

The AI agent and Data acquisition (owner, 2026-12-17: "the AI must be able to use Data acquisition"): the agent's
tools (agent/tools.py) read the scans of this Data acquisition (their fields, the parameters last used in their
windows) and its state, and PROPOSE a scan. Like every move and scan of the agent, the proposal waits for the
person's approval in the window (loop/experiment.py _propose, always: whatever the autonomy); once approved, the
scan runs HERE (agent_start): with the data connection of the main panel, shown in its window and the Data viewer,
with every check of Python Control. Only the scans of the cards that are not staff only (config/acquisition_window.json).
The agent's STOP stops it too.
"""
from __future__ import annotations


def launch_args(settings: dict) -> list:
    """The options Python Control's program would get from the Assistant (python_control.launch)."""
    if settings.get("backend") == "tango":
        args = ["--tango"]
        if (settings.get("tango") or {}).get("read_only", True):
            args.append("--read-only")
        return args
    return ["--simulate"]


def on_twin(gateway, scans, world) -> None:
    """Data acquisition on the digital twin: the twin's motors and photon energy (every other device stays Python
    Control's simulation, as in the Assistant's own control), every scan stepped by the engine."""
    from ..twin.world import TwinBackend
    gateway.backend = TwinBackend(world, scans.config)
    ss = scans.config.setdefault("scanserver", {})
    ss["points_by"] = "python"
    for spec in (ss.get("scans") or {}).values():
        if isinstance(spec, dict):
            spec["points_by"] = "python"


def _opener():
    """A QObject whose signal opens the window of a scan in the window thread (the agent's calls come from
    another thread)."""
    from ._qt import QtCore, Signal

    class Opener(QtCore.QObject):
        show_scan = Signal(str)
    return Opener()


class AcquisitionHost:
    """Python Control's Data acquisition context in this process (made when first needed) and its window."""

    def __init__(self, assistant, show_data_storage=None):
        self.a = assistant
        self.show_data_storage = show_data_storage      # brings the main panel's Data storage to the front
        self.ctx = None
        self.window = None
        self.guard = None
        self.note = ""
        self.opener = _opener()                          # made in the window thread: a queued call from the agent
        self.opener.show_scan.connect(self._show_scan)

    # ------------------------------------------------------------------ the context
    def context(self):
        if self.ctx is not None:
            return self.ctx
        from .. import python_control
        python_control.ensure(self.a.settings)
        from config import settings as pc_settings
        from tango_access.gateway import make_gateway
        from tango_access.poller import Poller
        from ui.app import AppContext, _load_data
        from acquisition.engine import ScanManager
        from .chamber import styled
        settings = pc_settings.load(launch_args(self.a.settings))
        settings["api_enabled"] = False                 # the Assistant has its own agent interface
        data = _load_data()
        gateway = make_gateway(settings, data)
        poller = Poller(gateway, settings["poll_period_s"], settings["max_workers"], settings["retry_failed_after_s"],
                        settings.get("release_connections_after_s", 60))
        scans = ScanManager(gateway)
        world = getattr(self.a, "world", None)
        if world is not None:                           # the digital twin: its world, not Python Control's simulation
            on_twin(gateway, scans, world)
        if settings.get("setup"):
            scans.set_setup(settings["setup"])
        ctx = styled(AppContext(settings, data, gateway, poller, scans))
        ctx.data_storage_host = self.show_data_storage
        # Data acquisition's "Current optics" box changes the Assistant's own (main_panel.set_optic), set by the panel
        ctx.optic_host = getattr(self, "optic_host", None)
        self.ctx = ctx
        self.follow_optic()
        from runtime import atk
        atk.SETTINGS = settings
        return ctx

    def follow_optic(self):
        """Data acquisition's setup follows the global optic: macro mirror (no optic: ZP, OSA, capillary parked) ->
        "Beam, no optic"; zone plate or capillary -> "Normal". The test setup without beam is left as chosen, and
        nothing changes while a scan runs."""
        ctx = self.ctx
        if ctx is None or ctx.scans.is_busy() or ctx.scans.setup == "no_beam_no_optic":
            return
        from config import current_optics
        optic = current_optics.read()
        if optic is None:
            return
        want = "beam_no_optic" if optic == current_optics.MACRO_MIRROR else "normal"
        if ctx.scans.setup != want:
            ctx.scans.set_setup(want)
        window = self.window if self.is_open() else None
        if window is not None and hasattr(window, "follow_optic"):     # its "Current optics" box shows it
            window.follow_optic()

    def link(self):
        """The data connection of this process (Python Control's ruche_link)."""
        self.context()
        from acquisition import ruche_link
        return ruche_link.current()

    def required(self) -> bool:
        """True when the data must be connected before measuring (on the beamline servers)."""
        ctx = self.context()
        from acquisition import ruche_link
        try:
            return bool(ruche_link.required(ctx.scans.config, ctx.gateway.backend.name))
        except Exception:                               # noqa: BLE001
            return False

    def connected(self) -> bool:
        try:
            return bool(self.link().connected)
        except Exception:                               # noqa: BLE001
            return False

    def connection_card(self):
        """Python Control's Data storage card (the data connection), for the top of the main panel."""
        ctx = self.context()
        from ui.acquisition import DataConnectionCard
        card = DataConnectionCard(ctx, None)
        # here the folder of the new files is changed with the main panel's "Change folder / prefix…", and the file
        # lists are read when they are needed (Quick add, Samples & devices): the card's own two buttons are hidden
        # (they stay in Data acquisition's Data storage page when it is started alone)
        card.folder_button.hide()
        card.refresh_button.hide()
        return card

    # ------------------------------------------------------------------ the window
    def is_open(self) -> bool:
        try:
            return self.window is not None and self.window.isVisible()
        except RuntimeError:                            # deleted
            return False

    def open(self, open_key=None):
        """Data acquisition's launcher window (raised when open). None when another Data acquisition program of this
        server is running (it was brought to the front)."""
        if self.is_open():
            w = self.window
            w.showNormal() if w.isMinimized() else w.show()
            w.raise_()
            w.activateWindow()
            return w
        ctx = self.context()
        from runtime import single_instance
        if self.guard is None:
            guard = single_instance.claim("acquisition")
            if guard is None:
                self.note = ("Another Data acquisition program is running on this server (started alone, e.g. by a "
                             "scan test): it was brought to the front. Close it to use Data acquisition here.")
                return None
            self.guard = guard
        from ui.acquisition import AcquisitionWindow
        window = AcquisitionWindow(ctx)
        from widgets import style
        window.setStyleSheet(style.SHEET)               # Python Control's look (its cards), as in its own program
        ctx.main = window
        self.guard.on_message = lambda text, w=window: self._message(w, text)   # "goto:" from the Data viewer
        window.destroyed.connect(lambda *_: self._closed(window))
        self.window = window
        window.show()
        if open_key:
            window.open_start(open_key)
        self.note = ""
        return window

    @classmethod
    def _message(cls, window, text):
        """A message to Data acquisition: its own handling ("goto:" of the Data viewer's cursor), else raised."""
        try:
            if hasattr(window, "message"):
                window.message(text)
                return
        except RuntimeError:                            # the window was closed meanwhile
            return
        cls._raise(window)

    @staticmethod
    def _raise(window):
        try:
            from runtime import single_instance
            single_instance.bring_to_front(window)
        except RuntimeError:
            pass

    def _closed(self, window):
        """The launcher was closed (it asked first): its windows are closed, the scan loop stopped."""
        if self.window is window:
            self.window = None
        if self.ctx is not None:
            if self.ctx.main is window:
                self.ctx.main = None
            if self.ctx.scans.is_busy():
                self.ctx.scans.stop()
        if self.guard is not None:
            self.guard.close()
            self.guard = None

    # ------------------------------------------------------------------ the AI agent (agent/tools.py)
    def agent_scan_ids(self) -> list:
        """The scans the agent may propose: the scan cards of Data acquisition that are not staff only."""
        from config import acquisition_window
        manager = self.context().scans
        window = acquisition_window.load()
        return [c["key"] for c in window["cards"] if not c["key"].startswith("@") and not c["staff"]
                and c["key"] in manager.scans and not manager.scans[c["key"]].queue_only]

    def agent_scans(self, scan: str | None = None) -> list:
        """The scans with their fields (key, label, type, default, choices), their tables (columns) and the
        parameters last used in their windows. Pass `scan` to return only that scan's full schema."""
        from ui.scan_page import remembered
        manager = self.context().scans
        allowed = self.agent_scan_ids()
        if scan is not None and scan not in allowed:
            raise ValueError(f"No scan {scan!r} for the agent. Scans: {', '.join(allowed)}")
        last = remembered()
        out = []
        for schema in manager.describe(include_queue_only=False):
            if schema["id"] not in allowed:
                continue
            if scan is not None and schema["id"] != scan:
                continue
            fields = [{k: f[k] for k in ("key", "label", "type", "default", "choices", "group") if k in f}
                      for f in schema["fields"]]
            tables = [{"key": t["key"], "label": t.get("label", t["key"]),
                       "columns": [c["key"] for c in t.get("columns", [])]} for t in schema.get("tables", [])]
            out.append({"scan": schema["id"], "title": schema["title"], "description": schema["description"],
                        "waiting": schema.get("waiting"), "fields": fields, "tables": tables,
                        "last_parameters": last.get(schema["id"])})
        return out

    def agent_state(self) -> dict:
        """The state of this Data acquisition: the scan running or the last one, its window, the data connection."""
        if self.ctx is None:
            return {"opened": False, "scan": None, "state": "idle", "data_connected": self.connected(),
                    "data_required": self.required()}
        status = self.ctx.scans.status()
        out = {k: status.get(k) for k in ("state", "scan", "dry_run", "done", "total", "message", "result_file")}
        out.update(opened=self.is_open(), data_connected=self.connected(), data_required=self.required(),
                   log=list(status.get("log") or [])[-8:])
        return out

    def agent_wait(self, timeout_s: float = 300.0, poll_s: float = 0.5) -> dict:
        """Wait until the running Data acquisition scan finishes (or timeout_s expires) and return its state."""
        import time as _time
        deadline = _time.monotonic() + max(0.0, float(timeout_s))
        while self.ctx is not None and self.ctx.scans.is_busy():
            if _time.monotonic() >= deadline:
                return dict(self.agent_state(), timed_out=True)
            _time.sleep(max(0.05, float(poll_s)))
        return dict(self.agent_state(), timed_out=False)

    def agent_check(self, scan_id: str, parameters: dict | None) -> dict:
        """The parameters of a proposed scan: those given, the others as last used in its window (else the
        defaults); checked as Python Control checks them before a start (form, limits, anti-collision, size). Raises
        ValueError with the reason when refused."""
        if scan_id not in self.agent_scan_ids():
            raise ValueError(f"No scan {scan_id!r} for the agent. Scans: {', '.join(self.agent_scan_ids())}")
        if self.required() and not self.connected():
            raise ValueError("The data are not connected (Data storage at the top of the main panel): the person "
                             "connects the project first.")
        from ui.scan_page import remembered
        manager = self.context().scans
        scan = manager.scans[scan_id]
        if scan.waiting(manager.config):
            raise ValueError(f"{scan.title}: {scan.waiting(manager.config)}")
        params = dict(remembered().get(scan_id) or {})
        params.update(parameters or {})
        try:
            clean = scan.clean(params, manager.config)
            notes = scan.preflight(manager.gateway, manager.config, clean)
        except Exception as exc:                        # noqa: BLE001 (ScanError, PreflightError: the reason)
            raise ValueError(f"{scan.title} refused: {exc}")
        seconds = scan.acquisition_seconds(clean, manager.config)
        return {"scan": scan_id, "title": scan.title, "parameters": clean, "points": scan.count(clean),
                "measuring_minutes": None if seconds is None else round(seconds / 60.0, 1), "checks": notes}

    def agent_start(self, scan_id: str, parameters: dict) -> dict:
        """Start an APPROVED scan here (the proposal's run); its window and the Data viewer are shown."""
        manager = self.context().scans
        if manager.is_busy():
            raise RuntimeError("Data acquisition is measuring: not started.")
        out = manager.start(scan_id, parameters)
        self.opener.show_scan.emit(scan_id)
        return {"state": "done", "started": scan_id, "total": out.get("total") if isinstance(out, dict) else None,
                "note": "The scan runs in Data acquisition: follow it with wait_acquisition_scan or acquisition_state."}

    def agent_stop(self) -> dict:
        if self.ctx is not None and self.ctx.scans.is_busy():
            self.ctx.scans.stop()
            return {"acquisition": "stop sent"}
        return {"acquisition": "no scan running"}

    def _show_scan(self, scan_id):
        """Window thread: Data acquisition, the page of the scan the agent started, and the Data viewer."""
        try:
            window = self.open()
            if window is not None:
                window.open_key(scan_id)
                if getattr(self.ctx, "bind_viewer", True):  # (tests: no viewer program)
                    from ui.scan_page import open_viewer
                    open_viewer(window, self.ctx)
        except Exception:                               # noqa: BLE001 (the scan runs; the window is the person's)
            pass

    def facts(self) -> str:
        if self.ctx is None:
            return "in this program"
        status = self.ctx.scans.status()
        if status["state"] in ("running", "paused", "stopping"):
            return "scan %s" % status["state"]
        return "open" if self.is_open() else "in this program"

    def shutdown(self, forget=False):
        """The main panel closes: Data acquisition's windows, the scan loop, the readings, the data connection (the
        helper ends with the program; the last project is kept for the next start unless `forget`)."""
        if self.window is not None:
            try:
                self.window.force_close = True
                self.window.close()
            except RuntimeError:
                pass
        self.window = None
        if self.ctx is None:
            return
        for w in list(self.ctx.windows.values()):
            try:
                w.force_close = True
                w.close()
            except RuntimeError:
                pass
        self.ctx.scans.stop()
        self.ctx.presets.abort()
        self.ctx.poller.stop()
        if self.guard is not None:
            self.guard.close()
            self.guard = None
        try:
            from acquisition import ruche_link
            ruche_link.current().disconnect(forget=forget)   # the helper (the proposal account) ends with the program
        except Exception:                               # noqa: BLE001
            pass


def scan_busy(host: AcquisitionHost) -> bool:
    return host.ctx is not None and host.ctx.scans.is_busy()

