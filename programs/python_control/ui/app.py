# -*- coding: utf-8 -*-
"""
Start-up shared by every launcher.

run("main")          the main panel (push buttons open the panels)
run("vacuum")...     one panel alone (ids of config/layout.json)
run("acquisition")   the Data acquisition program (Data_Acquisition.pyw): its own
                     process, nothing shared with the main panel
run("trend")         one trend window alone

One process holds: one Gateway (with the read-only switch), one poller, one
preset manager, one emergency manager and - if the port is free - the local
HTTP API. The windows opened from the main panel live in that same process;
closing the main panel closes them all.
"""
import json
import logging
import os
import sys

from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtWidgets import QApplication, QInputDialog, QLineEdit, QMessageBox

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = logging.getLogger("antares")


class Bridge(QObject):
    """Carries events from the worker threads (scan, emergency) to the window thread."""
    event = pyqtSignal(str, object)
    emergency = pyqtSignal(object)


class AppContext(object):
    def __init__(self, settings, data, gateway, poller, scans=None):
        from acquisition.homing import HomingManager
        from acquisition.presets import PresetManager
        from config import layout as layout_config
        from runtime.emergency import EmergencyManager
        self.settings, self.data, self.gateway, self.poller, self.scans = settings, data, gateway, poller, scans
        self.bridge = Bridge()
        if scans is not None:
            scans.listen(lambda event, payload: self.bridge.event.emit(event, payload))
        self.layout_file = layout_config.load_layout_file()
        self.layout = layout_config.resolve(data, self.layout_file)
        self.presets = PresetManager(gateway)
        self.homing_runner = HomingManager(gateway)     # one-key homing (config/homing.json "auto")
        self.emergency = EmergencyManager(gateway, self.presets, scans, homing=self.homing_runner)
        self.emergency.listen(self.bridge.emergency.emit)
        self.bridge.emergency.connect(self._emergency_done)
        self.homing = self.homing_runner.procedures()   # the texts (read by the API)
        self.windows = {}                       # key -> window (child windows of any level)
        self.main = None
        self.shell = None                       # tab layout: the left list + page of the program window (ui/shell.py)
        self._serial = 0
        self._emergency_parent = None
        self.staff_ok = False              # the person said "beamline staff" (or gave the password) once
        self.staff_mode = False            # "Staff mode" ticked: Homing, Jive and Astor are shown
        self._staff_listeners = []

    # ---- windows -----------------------------------------------------------
    def open_window(self, key, factory, parent_window=None, unique=True):
        """Open a child window, or raise it when it is already open (unique)."""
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
                QMessageBox.warning(parent_window, "Window error",
                                    "This window could not be built.\nDetails are in logs/app.log.")
                return None
            window.key = key
            self.windows[key] = window
            shell = getattr(self, "shell", None)
            if shell is not None and shell.takes(window):   # tab layout: a page of the program's window
                shell.embed(window)
                shell.show_window(window)
                return window
            if parent_window is not None:               # on the desktop of the window that opened it
                from runtime import desktop
                desktop.place(window, desktop.of(parent_window))
        shell = getattr(self, "shell", None)
        if shell is not None and window in shell.windows:
            shell.show_window(window)
            return window
        if window.isMinimized():                # a second open brings the existing window back, minimised or not
            window.showNormal()
        window.show()
        window.raise_()
        window.activateWindow()
        return window

    def open_panel(self, panel_id, parent_window=None, standalone=False):
        from . import pages
        from config import layout as layout_config
        if panel_id == "@unclassified":
            return self.open_window("panel:@unclassified", lambda parent: pages.make_window(
                self, "Not classified yet", lambda w: pages.UnclassifiedPage(self, w), parent), parent_window)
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
        if panel["kind"] == "trend":
            from .trend import TrendWindow
            note = self._open_atk_trend(parent_window)
            if note is True:
                return None                                     # the ATK Trend is open (or Cancel): nothing more here
            entry, self._trend_entry = getattr(self, "_trend_entry", None), None
            window = self.open_window("trend", lambda parent: TrendWindow(self, parent, standalone=standalone,
                                                                          entry=entry),
                                      parent_window, unique=False)
            if window is not None and note:
                window.statusBar().showMessage(note, 15000)
            return window
        return self.open_window("panel:" + panel_id, lambda parent: pages.panel_window(
            self, panel, parent, standalone), parent_window)

    def open_motor_limits(self, parent_window=None):
        """Motor limits (staff only): the limits of the motors typed by hand (config/motor_limits.py)."""
        if not self._staff_gate(parent_window, "Motor limits"):
            return None
        from . import pages
        from .motor_limits import MotorLimitsPage
        return self.open_window("motor_limits", lambda parent: pages.make_window(
            self, "Motor limits (staff only)", lambda w: MotorLimitsPage(self, w), parent, emergency=False),
            parent_window)

    def _open_atk_trend(self, parent_window):
        """The Trend on Tango is the ATK Trend (settings "trend_tool": "atk", runtime/atk_trend.py).
        True: it started. Otherwise the Python trend opens: None, or the reason why ATK could not start."""
        if self.settings.get("trend_tool", "atk") != "atk" or self.gateway.backend.name != "tango":
            return None
        from runtime import atk, atk_trend, trend_library
        default = os.path.join(atk_trend.FOLDER, "default.txt")
        settings_file = default if os.path.isfile(default) else None
        self._trend_entry = None
        if self.settings.get("trend_chooser", True):     # owner 2026-12-16: choose what to read, no folder to find
            from .trend_chooser import choose
            choice, entry = choose(parent_window)
            if choice is None:
                return True                                     # Cancel: nothing opens
            if choice == "open":
                self._trend_entry = entry                       # for this program's trend if ATK cannot start
                settings_file = trend_library.settings_file(entry)
        try:
            text = atk_trend.start(self.gateway, self.settings, settings_file)
        except (atk.AtkError, OSError) as exc:
            log.warning("ATK Trend not started: %s", exc)
            QMessageBox.warning(parent_window, "ATK Trend",
                                "The ATK Trend could not be started:\n%s\n\nThis program's trend window opens "
                                "instead." % exc)
            return "ATK Trend not available: this program's trend window instead"
        _status(self, text)
        return True

    def abort_one_key(self):
        """Ends the one-key lists (positions, homing) WITHOUT sending anything (the STOP of a group sends its stop)."""
        self.presets.abort()
        self.homing_runner.abort()

    # ---- staff mode: Homing, Jive, Astor (beamline staff only) ----------------------------------------------
    def on_staff_mode(self, callback):
        self._staff_listeners.append(callback)

    def off_staff_mode(self, callback):
        if callback in self._staff_listeners:
            self._staff_listeners.remove(callback)

    def set_staff_mode(self, flag, parent=None):
        """Tick / untick "Staff mode" (every window's header). Ticking asks the staff question (or the password)
        once. Returns the mode now."""
        if flag and not self._staff_gate(parent, "Staff mode", "Staff mode shows Homing, Jive and Astor: they "
                                         "change motor references, the Tango database and the device servers."):
            flag = False
        self.staff_mode = bool(flag)
        for callback in list(self._staff_listeners):
            try:
                callback(self.staff_mode)
            except RuntimeError:                        # a window already deleted
                self.off_staff_mode(callback)
        return self.staff_mode

    def _staff_gate(self, parent, title, reason=None):
        if self.staff_ok:
            return True
        password = self.settings.get("staff_password") or ""
        if password:
            text, ok = QInputDialog.getText(parent, title, "This panel is for beamline staff only.\nStaff password:",
                                            QLineEdit.Password)
            if not ok:
                return False
            if text != password:
                QMessageBox.warning(parent, title, "Wrong password.")
                return False
        elif QMessageBox.warning(parent, title, "%s\n\nThis is for beamline STAFF ONLY: %s\n\nAre you beamline staff?"
                                 % (title, reason or "homing changes the reference position of the motors."),
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        self.staff_ok = True
        return True

    def window_closed(self, window):
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.forget(window)
        for key, value in list(self.windows.items()):
            if value is window:
                del self.windows[key]

    # ---- emergency buttons ---------------------------------------------------
    def emergency_click(self, kind, window):
        from runtime import emergency
        if self.emergency.needs_confirmation(kind):
            target = self.emergency.targets(kind)[0]
            text = "%s now?" % emergency.TITLE[kind]
            if kind == emergency.FRONT_END:
                text = "Close the front end now?\n\nThe beam is cut for the whole beamline.\n(%s / %s)" % (
                    target["device"], target["command"])
            if QMessageBox.warning(window, emergency.TITLE[kind], text,
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self._emergency_parent = window
        self.emergency.request(kind)            # returns at once: the worker thread sends

    def _emergency_done(self, result):
        from runtime import emergency
        parent = self._emergency_parent
        try:
            if parent is not None:
                parent.isVisible()
        except RuntimeError:                    # that window was closed meanwhile
            parent = None
        self.poller.refresh_now()
        bad = result["read_only"] or result["failed"]
        box = QMessageBox(QMessageBox.Warning if bad else QMessageBox.Information, result["title"],
                          emergency.summary(result), QMessageBox.Ok, parent or self.main)
        box.setStyleSheet('QLabel { font-family: "Consolas", "Courier New"; }')
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.setModal(False)
        box.show()
        self._last_emergency_box = box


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


SLOW_TYPES = ("Ion pump", "BA gauge", "Pirani gauge", "Penning gauge", "Turbo pump", "Ti sublimator")


def main_chamber_motors(data):
    """The motors of Main Chamber Positions (zone plate, OSA, capillary, pinhole, sample stage, piezo): the devices of
    the groups of the panel "chamber" (config/layout.json) with a value that can be set. Not the temperatures."""
    from config import layout as layout_config
    try:
        panel = layout_config.panel_by_id(layout_config.resolve(data, layout_config.load_layout_file()), "chamber")
    except Exception:                               # noqa: BLE001 (no layout: no fast device)
        return set()
    found = set()

    def walk(group):
        for entry in group["devices"]:
            if not entry.get("readonly") and any(a["editable"] for a in entry["attrs"]):
                found.add(entry["device"].lower())
        for child in group["children"]:
            walk(child)
    for group in (panel or {}).get("groups", []):
        walk(group)
    return found


def slow_devices(data, settings=None):
    """{device: reading period} of the devices not read at poll_period_s (owner, 2026-12-14): the motors of the main
    chamber every poll_fast_period_s (1 s); the vacuum gauges and pumps of the beamline every poll_slow_period_s
    (10 s), those of the main and preparation chambers every poll_chamber_period_s (3 s; the devices of ui/vacuum.py
    CX1_AREAS "Main chamber" and "Prep. chamber"). The valves read as the other motors (an opening is followed)."""
    settings = settings or {}
    slow = settings.get("poll_slow_period_s", 10.0)
    chamber = settings.get("poll_chamber_period_s", 3.0)
    from .vacuum import CX1_AREAS
    chambers = {d.lower() for name, devices in CX1_AREAS if name in ("Main chamber", "Prep. chamber") for d in devices}
    found = {}
    for equipment in (data or {}).get("equipment", {}).values():
        if equipment.get("vacuum") and equipment.get("type") in SLOW_TYPES:
            names = {equipment["device"].lower()} | {d["device"].lower() for d in equipment.get("devices", [])
                                                     if d.get("type") in SLOW_TYPES}
            for name in names:
                period = chamber if name in chambers else slow
                if period:
                    found[name] = float(period)
    fast = settings.get("poll_fast_period_s", 1.0)
    if fast:
        for name in main_chamber_motors(data):
            found[name] = float(fast)
    return found


def run(kind="main", argv=None):
    from runtime import crash_guard
    crash_guard.setup_logging("app" if kind == "main" else "app_" + kind)
    crash_guard.install()

    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from tango_access.poller import Poller
    from widgets import style

    bind = [a[7:] for a in (argv or []) if a.startswith("--bind=")]    # Data viewer: the scan window it belongs to
    if argv is not None:
        argv = [a for a in argv if not a.startswith("--bind=")]
    settings = settings_module.load(argv)
    settings["_argv"] = list(argv) if argv is not None else sys.argv[1:]
    kind = settings.get("module") or kind
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv[:1])
    style.install_dialog_order(app)             # Yes / OK left, No / Cancel right, on every desktop
    app.setStyleSheet(style.SHEET)

    # one copy of each program: a second start brings the first one to the front and exits
    from runtime import desktop, single_instance
    if kind not in ("main", "acquisition", "viewer", "trend") and single_instance.ask("main", "open:" + kind):
        log.info("%s: the main panel is running and opened this panel; nothing started", kind)
        return 0
    if kind == "viewer" and bind and single_instance.ask("viewer", "bind:" + bind[-1]):
        log.info("the Data viewer is already running: bound to %s and brought to the front", bind[-1])
        return 0
    guard = None
    if kind == "acquisition" and os.environ.get("ANTARES_SCAN_SESSION") and single_instance.ask("acquisition", "show"):
        QMessageBox.warning(None, "ANTARES scan test", "The Data acquisition program is already open (brought to the "
                            "front). Close it, then start the scan test again: the test records only a program it "
                            "started itself.")
        try:
            with open(os.environ["ANTARES_SCAN_SESSION"], "a", encoding="utf-8") as fh:
                fh.write("NOT STARTED: the Data acquisition program was already open (close it, then test again)\n")
        except OSError:
            pass
        return 0
    if kind != "trend":                         # several trend windows are allowed
        guard = single_instance.claim(kind)
        if guard is None:
            log.info("%s is already running: it was brought to the front; nothing started", kind)
            return 0
    if kind == "viewer":                        # reads files only: no Tango, no poller
        from .viewer import ViewerWindow
        window = ViewerWindow()
        guard.on_message = window.message
        if bind:
            window.message("bind:" + bind[-1])
        window.show()
        desktop.place(window)                   # ANTARES_DESKTOP: the desktop of the window that started it
        code = app.exec_()
        log.info("stop viewer (exit code %s)", code)
        return code
    try:
        data = _load_data()
        from config import layout as layout_config
        known = [p["id"] for p in layout_config.load_layout_file().get("panels", [])] + ["acquisition"]
        if kind != "main" and kind not in known:
            raise SystemExit("Unknown panel '%s'. Known: %s" % (kind, ", ".join(known)))
        gateway = make_gateway(settings, data)
    except ImportError as exc:
        QMessageBox.critical(None, "PyTango is missing",
                             "The backend is 'tango' but PyTango cannot be imported:\n%s\n\n"
                             "Install it (pip install pytango) or set \"backend\": \"simulation\"." % exc)
        return 1
    except SystemExit as exc:
        QMessageBox.critical(None, "Cannot start", str(exc))
        return 1
    except Exception as exc:        # e.g. no TANGO_HOST: say it in a box instead of dying silently
        log.exception("start-up failed")
        QMessageBox.critical(None, "Cannot start", "%s\n\nDetails: logs/app.log" % exc)
        return 1
    log.info("start %s: backend=%s host=%s (%s) read_only=%s", kind, settings["backend"], gateway.backend.host,
             getattr(gateway.backend, "host_source", ""), gateway.read_only)

    poller = Poller(gateway, settings["poll_period_s"], settings["max_workers"], settings["retry_failed_after_s"],
                    settings.get("release_connections_after_s", 60), settings.get("poll_slow_period_s"),
                    slow_devices(data, settings), settings.get("poll_serial_groups") or ())
    scans = None
    if kind == "acquisition":                   # the scan engine lives only in the Data acquisition program
        from acquisition.engine import ScanManager
        scans = ScanManager(gateway)
        if settings.get("setup"):
            scans.set_setup(settings["setup"])
        else:                                   # the global optic: macro mirror = no optic (ZP, OSA, capillary parked)
            from config import current_optics
            if current_optics.read() == current_optics.MACRO_MIRROR and scans.setup == "normal":
                scans.set_setup("beam_no_optic")
    ctx = AppContext(settings, data, gateway, poller, scans)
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
        window.show()
    elif kind == "acquisition":
        from .acquisition import AcquisitionWindow
        ctx.main = window = AcquisitionWindow(ctx)
        window.show()
        if settings.get("open"):                # e.g. the scan tests of the servers: --open spem
            window.open_start(settings["open"])
        window.statusBar().showMessage(api_text, 10000)
    else:
        window = ctx.open_panel(kind, None, standalone=True)
        if window is None:
            return 0
        ctx.main = window
        window.statusBar().showMessage(api_text, 10000)
    desktop.place(window)                       # ANTARES_DESKTOP: the desktop of the window that started it
    crash_guard.on_error(lambda text: _status(ctx, "An internal error was logged (logs/): %s" % text))
    if guard is not None:
        def second_start(text):
            if text.startswith("open:") and kind == "main":     # a panel started alone while this panel runs
                try:
                    opened = ctx.open_panel(text[5:], ctx.main)
                    if guard.desktop is not None:       # on the desktop of the program that asked
                        desktop.place(opened, guard.desktop)
                    return
                except Exception:
                    log.exception("cannot open panel %s", text[5:])
            if kind == "acquisition" and hasattr(ctx.main, "message"):     # e.g. "goto:" from the Data viewer
                ctx.main.message(text)
                return
            single_instance.bring_to_front(ctx.main)
        guard.on_message = second_start

    code = app.exec_()
    if scans is not None:
        scans.stop()
    ctx.abort_one_key()                 # stops the lists of moves (one-key positions, homing) only: sends nothing
    poller.stop()
    if api is not None:
        api.shutdown()
    log.info("stop %s (exit code %s)", kind, code)
    return code


def _status(ctx, text):
    try:
        if ctx.main is not None:
            ctx.main.statusBar().showMessage(text, 15000)
    except RuntimeError:
        pass
