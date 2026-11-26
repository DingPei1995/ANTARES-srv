# -*- coding: utf-8 -*-
"""
Start-up shared by every launcher (srv12 version: Tk).

run("main")          the main panel (push buttons open the panels)
run("vacuum")...     one panel alone (ids of config/layout.json)
run("acquisition")   the Data acquisition program (Data_Acquisition.pyw): its own
                     process, nothing shared with the main panel
(no Trend window: the beamline servers have their own trend tool)
run("viewer")        the Data viewer (reads result files only)

One process holds: one Gateway (with the read-only switch), one poller, one
preset manager, one emergency manager and - if the port is free - the local
HTTP API. The windows opened from the main panel live in that same process;
closing the main panel closes them all.

Tk is single-threaded: worker threads (poller, scans, emergency, one-key positions)
never touch a widget. They hand their results over with ctx.post(function, *args);
one timer of the hidden Tk root runs what was posted, delivers the poller's readings
and the messages of a second start.
"""
import json
import logging
import os
import queue
import sys
import tkinter as tk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = logging.getLogger("antares")
PUMP_MS = 50


class AppContext(object):
    def __init__(self, settings, data, gateway, poller, scans=None, root=None):
        from acquisition.presets import PresetManager
        from config import layout as layout_config
        from runtime.emergency import EmergencyManager
        self.settings, self.data, self.gateway, self.poller, self.scans = settings, data, gateway, poller, scans
        self.root = root
        self._posted = queue.Queue()
        self.event_listeners = []                 # scan events, in the window thread: f(event, payload)
        if scans is not None:
            scans.listen(lambda event, payload: self.post(self._scan_event, event, payload))
        self.layout_file = layout_config.load_layout_file()
        self.layout = layout_config.resolve(data, self.layout_file)
        # No Trend window here: the beamline servers (srv12, srv11) have their own trend tool.
        self.layout["panels"] = [p for p in self.layout["panels"] if p["kind"] != "trend"]
        self.presets = PresetManager(gateway)
        self.emergency = EmergencyManager(gateway, self.presets, scans)
        self.emergency.listen(lambda result: self.post(self._emergency_done, result))
        with open(os.path.join(ROOT, "config", "homing.json"), "r", encoding="utf-8") as fh:
            self.homing = json.load(fh)["procedures"]
        self.windows = {}                       # key -> window (child windows of any level)
        self.main = None
        self._serial = 0
        self._emergency_parent = None
        self._last_emergency = None
        self.staff_ok = False
        self.guard = None

    # ---- from any thread to the window thread ---------------------------------
    def post(self, function, *args):
        """Run function(*args) in the window thread (soon). Safe from any thread."""
        self._posted.put((function, args))

    def pump(self):
        """Window thread: run what was posted, deliver the readings and the second-start messages."""
        for _ in range(500):
            try:
                function, args = self._posted.get_nowait()
            except queue.Empty:
                break
            try:
                function(*args)
            except tk.TclError:
                pass                             # its window was closed meanwhile
            except Exception:
                log.exception("posted call failed")
        self.poller.pump()
        from widgets import tkutil
        tkutil.flush_variables()
        if self.guard is not None:
            self.guard.pump()

    def _scan_event(self, event, payload):
        for listener in list(self.event_listeners):
            try:
                listener(event, payload)
            except tk.TclError:
                self.event_listeners.remove(listener)

    # ---- windows -----------------------------------------------------------
    def open_window(self, key, factory, parent_window=None, unique=True):
        """Open a child window, or raise it when it is already open (unique)."""
        from widgets import tkutil
        if unique and key in self.windows:
            window = self.windows[key]
        else:
            if not unique:
                self._serial += 1
                key = "%s#%d" % (key, self._serial)
            try:
                window = factory(parent_window)
            except Exception:                   # a bad page must not close the program
                log.exception("Cannot build window %s", key)
                tkutil.warning(parent_window, "Window error",
                               "This window could not be built.\nDetails are in logs/app.log.")
                return None
            window.key = key
            self.windows[key] = window
        try:
            window.deiconify()                  # a second open brings the existing window back
            window.lift()
        except tk.TclError:
            pass
        return window

    def open_panel(self, panel_id, parent_window=None, standalone=False):
        from . import pages
        from config import layout as layout_config
        if panel_id == "@unclassified":
            return self.open_window("panel:@unclassified", lambda parent: pages.make_window(
                self, "Not classified yet", lambda w, holder: pages.UnclassifiedPage(holder, self, w), parent),
                parent_window)
        panel = layout_config.panel_by_id(self.layout, panel_id)
        if panel is None:
            raise KeyError(panel_id)
        if panel["staff"] and not self._staff_gate(parent_window, panel["title"]):
            return None
        if not standalone and panel["kind"] != "trend":
            from runtime import single_instance
            if single_instance.ask(panel_id, "show"):           # this panel runs alone (apps folder): show that one
                _status(self, "%s is already open as a separate program: it was brought to the front"
                        % panel["title"])
                return None
        return self.open_window("panel:" + panel_id, lambda parent: pages.panel_window(
            self, panel, parent, standalone), parent_window)

    def _staff_gate(self, parent, title):
        from widgets import tkutil
        if self.staff_ok:
            return True
        password = self.settings.get("staff_password") or ""
        if password:
            text = tkutil.ask_text(parent, title, "This panel is for beamline staff only.\nStaff password:",
                                   password=True)
            if text is None:
                return False
            if text != password:
                tkutil.warning(parent, title, "Wrong password.")
                return False
        elif not tkutil.ask_yes_no(parent, title, "%s\n\nThis panel is for beamline STAFF ONLY: homing changes the "
                                   "reference position of the motors.\n\nAre you beamline staff?" % title):
            return False
        self.staff_ok = True
        return True

    def window_closed(self, window):
        for key, value in list(self.windows.items()):
            if value is window:
                del self.windows[key]
        if window is self.main and self.root is not None:
            for other in list(self.windows.values()):        # closing the main window closes them all
                try:
                    other.force_close = True
                    other.close()
                except Exception:
                    pass
            self.root.quit()

    # ---- emergency buttons ---------------------------------------------------
    def emergency_click(self, kind, window):
        from runtime import emergency
        from widgets import tkutil
        if self.emergency.needs_confirmation(kind):
            target = self.emergency.targets(kind)[0]
            text = "%s now?" % emergency.TITLE[kind]
            if kind == emergency.FRONT_END:
                text = "Close the front end now?\n\nThe beam is cut for the whole beamline.\n(%s / %s)" % (
                    target["device"], target["command"])
            if not tkutil.ask_yes_no(window, emergency.TITLE[kind], text):
                return
        self._emergency_parent = window
        self.emergency.request(kind)            # returns at once: the worker thread sends

    def _emergency_done(self, result):
        from runtime import emergency
        from widgets import tkutil
        parent = self._emergency_parent
        try:
            if parent is None or not parent.winfo_exists():
                parent = self.main
        except tk.TclError:
            parent = self.main
        self.poller.refresh_now()
        self._last_emergency = result
        bad = result["read_only"] or result["failed"]
        (tkutil.warning if bad else tkutil.info)(parent, result["title"], emergency.summary(result))


def _load_data():
    path = os.path.join(ROOT, "data", "interface.json")
    if not os.path.exists(path):
        raise SystemExit("data/interface.json is missing. Create it with:\n"
                         "    python -m extract.build_model <path to the AntaresSupervision folder>")
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    from config import corrections                 # what the real Tango system showed (config/tango_corrections.json)
    corrections.apply(data)
    return data


def make_root():
    """The hidden Tk root of the process, with the fonts and colours set."""
    from widgets import style, uiscale
    root = tk.Tk()
    root.withdraw()
    root.title("ANTARES")
    uiscale.apply(root)                         # ~/.antares_ui_scale: sharp and big on a remote display
    style.setup(root)
    uiscale.rows(root)
    from widgets import tkutil
    tkutil.install_variable_guard()
    return root


def _start_pump(root, ctx):
    def tick():
        try:
            ctx.pump()
        finally:
            try:
                root.after(PUMP_MS, tick)
            except tk.TclError:
                pass
    root.after(PUMP_MS, tick)


#: The options of the launchers on srv12 / srv11 (see tango_settings).
OPERATE = "--operate"
PASSED_ON = (OPERATE,)


def tango_settings(settings_module, argv):
    """The settings of a program on the beamline servers: always the real Tango system (no simulated devices
    on the servers, whatever config/settings.json says). Reading only by default: read_only on and locked.
    With ``--operate`` or ``ANTARES_OPERATE=1`` (the *_Operate launchers): read_only off, and the read-only switch of the title bar
    can lock it again. ``--simulate``, ``--tango`` and ``--read-only`` are ignored."""
    operate = OPERATE in argv or os.environ.get("ANTARES_OPERATE") == "1"
    argv = [a for a in argv if a not in (OPERATE, "--simulate", "--tango", "--read-only")]
    settings = settings_module.load(argv + ["--tango"] + ([] if operate else ["--read-only"]))
    if operate:
        settings["read_only"] = False
        settings["allow_unlock_in_ui"] = True
    settings["_operate"] = operate
    settings["_argv"] = argv + ([OPERATE] if operate else [])
    return settings


def run(kind="main", argv=None):
    import compat36
    compat36.boot()
    from runtime import crash_guard
    crash_guard.setup_logging("app" if kind == "main" else "app_" + kind)
    crash_guard.install()

    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from tango_access.poller import Poller
    from widgets import tkutil

    argv = list(sys.argv[1:] if argv is None else argv)
    bind = [a[7:] for a in argv if a.startswith("--bind=")]    # Data viewer: the scan window it belongs to
    argv = [a for a in argv if not a.startswith("--bind=")]
    settings = tango_settings(settings_module, argv)
    kind = settings.get("module") or kind

    # one copy of each program: a second start brings the first one to the front and exits
    from runtime import single_instance
    if kind not in ("main", "acquisition", "viewer", "trend") and single_instance.ask("main", "open:" + kind):
        log.info("%s: the main panel is running and opened this panel; nothing started", kind)
        return 0
    if kind == "viewer" and bind and single_instance.ask("viewer", "bind:" + bind[-1]):
        log.info("the Data viewer is already running: bound to %s and brought to the front", bind[-1])
        return 0
    guard = None
    if kind != "trend":                         # several trend windows are allowed
        guard = single_instance.claim(kind)
        if guard is None:
            log.info("%s is already running: it was brought to the front; nothing started", kind)
            return 0
    if kind == "viewer":                        # the live window alone (ui/viewer.py)
        if guard is not None:
            guard.close()                       # the live window answers the "viewer" messages itself
        from . import viewer
        viewer.launch(bind[-1] if bind else None)
        return 0
    root = make_root()
    try:
        data = _load_data()
        from config import layout as layout_config
        known = [p["id"] for p in layout_config.load_layout_file().get("panels", [])
                 if p.get("kind") != "trend"] + ["acquisition"]
        if kind != "main" and kind not in known:
            raise SystemExit("Unknown panel '%s'. Known: %s" % (kind, ", ".join(known)))
        gateway = make_gateway(settings, data)
    except ImportError as exc:
        tkutil.error(root, "PyTango is missing",
                     "PyTango cannot be imported:\n%s\n\n"
                     "On srv12 / srv11, start the program with /usr/Local/pyroot/PyTango3Root/bin/python3.6\n"
                     "(the .sh launchers do)." % exc)
        return 1
    except SystemExit as exc:
        tkutil.error(root, "Cannot start", str(exc))
        return 1
    except Exception as exc:        # e.g. no TANGO_HOST: say it in a box instead of dying silently
        log.exception("start-up failed")
        tkutil.error(root, "Cannot start", "%s\n\nDetails: logs/app.log" % exc)
        return 1
    if settings.get("_operate") and kind != "viewer" and not tkutil.ask_yes_no(
            root, "ANTARES: operate", "This window can act on the REAL beamline: commands, set-points, scans.\n\n"
                                      "(The read-only switch in its title bar locks it again at any time.)\n\n"
                                      "Continue?"):
        return 0
    log.info("start %s: backend=%s host=%s (%s) read_only=%s", kind, settings["backend"], gateway.backend.host,
             getattr(gateway.backend, "host_source", ""), gateway.read_only)

    poller = Poller(gateway, settings["poll_period_s"], settings["max_workers"], settings["retry_failed_after_s"],
                    settings.get("release_connections_after_s", 60))
    scans = None
    if kind == "acquisition":                   # the scan engine lives only in the Data acquisition program
        from acquisition.engine import ScanManager
        scans = ScanManager(gateway)
    ctx = AppContext(settings, data, gateway, poller, scans, root)
    ctx.guard = guard
    from runtime import atk
    atk.SETTINGS = settings

    api, api_text = None, "Local API: off (api_enabled = false)"
    port = int(settings["api_port"]) + (1 if kind == "acquisition" else 0)
    if settings.get("api_enabled"):
        from api.http_server import start_api
        from api.service import Service
        try:
            api = start_api(Service(gateway, data, settings, scans, ctx.presets, ctx.emergency),
                            dict(settings, api_port=port), "acquisition" if kind == "acquisition" else "main")
            api_text = "Local API: http://%s:%d/api/status" % (settings["api_host"], port)
        except OSError as exc:      # usually: another ANTARES window already serves the API on this port
            api_text = "Local API not started here (port %s busy: another ANTARES window probably serves it)" % port
            log.warning("API not started: %s", exc)

    if kind == "main":
        from .windows import MainPanel
        ctx.main = window = MainPanel(ctx)
        window.set_info("%s      MCP server for agents: mcp_server/server.py      Logs: logs/      "
                        "Settings: config/      Each panel can also be started alone from the apps folder."
                        % api_text)
    elif kind == "acquisition":
        from .acquisition import AcquisitionWindow
        ctx.main = window = AcquisitionWindow(ctx)
        window.statusBar().showMessage(api_text, 10000)
    else:
        window = ctx.open_panel(kind, None, standalone=True)
        if window is None:
            return 0
        ctx.main = window
        window.statusBar().showMessage(api_text, 10000)
    crash_guard.on_error(lambda text: ctx.post(_status, ctx, "An internal error was logged (logs/): %s" % text))
    if guard is not None:
        def second_start(text):
            if text.startswith("open:") and kind == "main":     # a panel started alone while this panel runs
                try:
                    ctx.open_panel(text[5:], ctx.main)
                    return
                except Exception:
                    log.exception("cannot open panel %s", text[5:])
            single_instance.bring_to_front(ctx.main)
        guard.on_message = second_start

    _start_pump(root, ctx)
    root.mainloop()
    if scans is not None:
        scans.stop()
    ctx.presets.abort()                 # stops the list of moves only: sends nothing
    poller.stop()
    if guard is not None:
        guard.close()
    if api is not None:
        api.shutdown()
    from widgets import images
    images.clear()
    try:
        root.destroy()
    except tk.TclError:
        pass
    log.info("stop %s", kind)
    return 0


def _status(ctx, text):
    try:
        if ctx.main is not None:
            ctx.main.statusBar().showMessage(text, 15000)
    except (tk.TclError, AttributeError):
        pass
