# -*- coding: utf-8 -*-
"""Code excerpts shown in the technical document. They are taken from the PythonVersion sources and
shortened ("..." marks removed lines). The same excerpts are used in the English and French documents."""

S = {}

S["settings_json"] = '''{
  "backend": "simulation",          // "tango" = the real control system
  "tango_host": "",                 // empty = TANGO_HOST of the PC (tangodb:20001,tangodb:20002)
  "read_only": true,                // THE switch: no command, no write, no real scan
  "allow_unlock_in_ui": false,      // the "Read-only" box cannot be unticked in the window
  "agent_control_enabled": false,   // HTTP API and MCP may read and dry-run, never act
  "api_host": "127.0.0.1", "api_port": 8765,
  "poll_period_s": 2.0, "timeout_ms": 3000, "max_workers": 8,
  "retry_failed_after_s": 20,
  "release_connections_after_s": 60
}'''

S["settings_cli"] = '''# config/settings.py
if args.read_only:
    # The command line can only make the program safer, never less safe.
    settings["read_only"] = True
    settings["allow_unlock_in_ui"] = False'''

S["layout_json"] = '''{
  "id": "optics", "title": "Beamline optics", "columns": 2,
  "description": "Mirror M1, monochromator, slits and Wolter mirrors.",
  "groups": [
    { "id": "m1", "title": "Mirror M1 (C02)",
      "stop": { "device": "i12-m-c02/op/mir1-statecomposer",
                "command": "StopAll", "label": "STOP M1" },
      "devices": [ "i12-m-c02/op/mir1-mt_rz.2", "i12-m-c02/op/mir1-mt_rz.1" ],
      "children": [
        { "id": "m1_temperatures", "title": "Temperature", "popup": true,
          "devices": [ "i12-m-c02/op/mir1-pt100.*" ] },
        { "id": "m1_cooling", "title": "Cooling", "popup": true,
          "devices": [ "i12-m-c02/op/cryocooler", "i12-m-c02/op/ln2", ... ] } ] },
    ...
  ]
},
"exclude": [
  { "pattern": "*statecomposer*",
    "reason": "state composers are not displayed (used by the STOP buttons)" },
  { "pattern": "i12-m-cx1/dt/vg.*", "reason": "cameras and images removed" }, ...
]'''

S["panel_card"] = '''# ui/windows.py - MainPanel: one card per panel of config/layout.json
for panel in ctx.layout["panels"]:
    devices = sum(layout_config.count(g) for g in panel["groups"])
    facts = "%d devices in %d groups" % (devices, len(panel["groups"]))
    card, button = panel_card(panel["title"], panel["description"], facts)
    button.clicked.connect(lambda _=False, pid=panel["id"]: ctx.open_panel(pid, self))
    flow.addWidget(card)            # FlowLayout: cards wrap with the window width'''

S["scope_subscribe"] = '''# widgets/base.py
class Scope(object):
    """What a page gives to its widgets: the gateway, subscriptions that end with the page."""

    def watch_attribute(self, device, attribute, callback):
        self._add(attr_key(device, attribute), callback)

    def _add(self, key, callback):
        self._subs.append((key, callback))
        if self.active:
            self.poller.subscribe(key, callback)

    def release(self):                    # called when the window closes
        if self.released:
            return
        self.released = True
        for key, callback in self._subs:
            self.poller.unsubscribe(key, callback)
        self._subs, self._controls = [], []
        self.gateway.off_read_only_changed(self._apply_read_only)'''

S["register_control"] = '''# widgets/base.py - every widget that can act registers itself
def register_control(self, widget, help_text="", device=None):
    """Disabled while read-only, and while an exclusive group (HU60 / HU256) locks its device."""
    self._controls.append((widget, device))
    self._refresh(widget, device)

def _refresh(self, widget, device):
    if self.gateway.read_only:
        widget.setEnabled(False)
        widget.setToolTip("Read-only mode: disabled.\\n" + help_text)
        return
    reason = self.gateway.blocked_reason(device) if device else None
    widget.setEnabled(not reason)'''

S["scope_write"] = '''# widgets/base.py
def write(self, parent, device, attribute, value, confirm=None, current=None, unit=""):
    """Write a set-point. ALWAYS asks for confirmation first (default answer: No)."""
    if self._refused(parent, "%s/%s" % (device, attribute)):     # read-only: say so, stop
        return False
    lines = ["Change this value on the beamline?", "", "%s / %s" % (device, attribute), "",
             "current value :  %s%s" % (current, unit), "new value       :  %s%s" % (value, unit),
             "", "Nothing is sent unless you answer Yes."]
    if QMessageBox.question(parent, "Confirm new value", "\\n".join(lines),
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
        return False
    try:
        self.gateway.write_attribute(device, attribute, value)
    except ReadOnlyError as exc:
        QMessageBox.information(parent, "Not sent", str(exc)); return False
    except Exception as exc:
        QMessageBox.warning(parent, "Write failed", "%s/%s\\n\\n%s" % (device, attribute, exc))
        return False
    self.poller.refresh_now()             # read the new value at once
    return True'''

S["poller"] = '''# tango_access/poller.py
class Poller(QObject):
    updated = pyqtSignal(str, object)          # key, payload  (delivered in the window thread)

    def __init__(self, gateway, period=2.0, workers=8, retry_after=20.0, release_after=60.0):
        ...
        self._pool = ThreadPoolExecutor(max_workers=workers)
        self.updated.connect(self._dispatch)   # queued connection: worker thread -> window thread
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            keys = list(self._subs)                       # only what open windows show
            by_device = group_by_device(keys)
            for device, device_keys in by_device.items():
                if recently_failed(device):               # a dead device is left alone 20 s
                    continue
                if device not in self._busy:              # never two reads of one device at once
                    self._pool.submit(self._read_device, device, device_keys)
            release = getattr(self.gateway.backend, "release_idle", None)
            if release is not None:
                release(self.release_after, keep=by_device.keys())
            self._wake.wait(self.period)'''

S["gateway_guard"] = '''# tango_access/gateway.py - the single door
class Gateway(object):
    def __init__(self, backend, read_only=True, allow_unlock=False, log_read_errors=True):
        self.backend = backend
        self._read_only = bool(read_only)
        ...
        # Second lock: the backend refuses to act unless this says yes.
        backend.writes_allowed = lambda: not self._read_only

    def set_read_only(self, flag):
        """Turning read-only ON is always possible. Turning it OFF needs allow_unlock_in_ui."""
        if not flag and not self.allow_unlock:
            raise ReadOnlyError("Unlocking is disabled (allow_unlock_in_ui is false)")
        ...

    def _guard(self, what, device=None):
        if self._read_only:
            self._audit.info("REFUSED (read-only) %s", what)
            raise ReadOnlyError("Read-only mode: '%s' was not sent" % what)
        reason = self.blocked_reason(device) if device else None      # HU60 / HU256 lock
        if reason:
            self._audit.info("REFUSED (interlock) %s | %s", what, reason)
            raise InterlockError("%s\\n'%s' was not sent." % (reason, what))
        self._audit.info("SENT %s", what)

    def write_attribute(self, device, attribute, value):
        return self._act("write %s/%s = %r" % (device, attribute, value),
                         lambda: self.backend.write_attribute(device, attribute, value), device)'''

S["backend_guard"] = '''# tango_access/backend_tango.py - the ONLY file that imports tango
class TangoBackend(object):
    def __init__(self, tango_host=None, timeout_ms=3000):
        ...
        self.writes_allowed = None          # installed by the Gateway; None = read-only

    def _guard(self, what):
        allowed = self.writes_allowed
        if allowed is None or not allowed():
            self.stats["refused"] += 1
            raise ReadOnlyError("Read-only mode (backend lock): '%s' was not sent" % what)

    def write_attribute(self, device, attribute, value):
        self._guard("write %s/%s" % (device, attribute))          # lock 2, independent of lock 1
        cfg = self._config(device, attribute)
        if cfg.writable == tango.AttrWriteType.READ:
            raise TangoAccessError("NOT_WRITABLE", "%s/%s is read-only in Tango" % (device, cfg.name))
        converted = self._convert(value, self._kind(type_name), data_format == "SPECTRUM", ...)
        self._proxy(device).write_attribute(cfg.name, converted)'''

S["actions_log"] = '''# logs/actions.log (real lines; the SENT / OK pair comes from a simulation test run)
2026-11-11 20:26:27,478 START backend=simulation host=simulation read_only=True allow_unlock=False
2026-11-12 16:14:05,143 REFUSED (read-only) write i12-m-c00/ex/beamlineenergy/__lock_self_check__ = 0
2026-11-12 15:24:32,143 SENT write i12-m-cx1/ex/sample-mt_sz/position = 2.0
2026-11-12 15:24:32,145 OK write i12-m-cx1/ex/sample-mt_sz/position = 2.0'''

S["backend_proxy"] = '''# tango_access/backend_tango.py
os.environ.setdefault("ORBnativeCharCodeSet", "UTF-8")   # before "import tango" (latin-1 units)

def resolve_tango_host(setting=None):
    """Order: settings.json / command line, then the TANGO_HOST variable of the PC."""
    if setting:
        return str(setting).strip(), "settings.json / command line"
    env = (os.environ.get("TANGO_HOST") or "").strip()
    return (env, "environment variable TANGO_HOST") if env else ("", "not defined")

def _proxy(self, device):
    key = device.lower()
    with self._lock:
        proxy = self._proxies.get(key)
        self._last_use[key] = time.time()
    if proxy is None:
        proxy = self.tango.DeviceProxy(self._resolve(device))
        proxy.set_timeout_millis(self.timeout_ms)          # 3 s: a dead device cannot hang a read
        with self._lock:
            self._proxies[key] = proxy
    return proxy

def release_idle(self, max_idle_s=60.0, keep=()):
    """Drop the proxies (network connections) of devices nobody has used for max_idle_s."""
    keep = {str(k).lower() for k in keep}
    limit = time.time() - float(max_idle_s)
    with self._lock:
        idle = [k for k in self._proxies if k not in keep and self._last_use.get(k, 0) < limit]
        for key in idle:
            self._proxies.pop(key, None); self._last_use.pop(key, None); ...
    return len(idle)'''

S["read_attribute"] = '''# tango_access/backend_tango.py - one read gives a plain, JSON-friendly dict
def read_attribute(self, device, attribute):
    cfg = self._config(device, attribute)                 # cached AttributeInfoEx
    data = self._proxy(device).read_attribute(attribute)
    quality = str(data.quality).split(".")[-1].replace("ATTR_", "")
    value = None if quality == "INVALID" else data.value
    return {"value": self._plain(value), "w_value": ..., "quality": quality,
            "unit": cfg.unit, "format": cfg.format, "label": cfg.label,
            "writable": cfg.writable != tango.AttrWriteType.READ,
            "type": self._type_name(cfg.data_type), "data_format": ...}'''

S["convert"] = '''# tango_access/backend_tango.py - text typed by the operator -> Tango type
def _convert(self, value, kind, is_array, what, enum_labels=()):
    if is_array:                                          # "1, 2.5, 4" -> [1.0, 2.5, 4.0]
        if isinstance(value, str):
            value = [v for v in value.replace(";", ",").split(",") if v.strip() != ""]
        return [self._convert(v, kind, False, what, enum_labels) for v in value]
    if kind == "int":
        if isinstance(value, str):
            value = float(value.strip())
        if isinstance(value, float) and value != int(value):          # 7.5 is refused
            raise TangoAccessError("BAD_VALUE", "%s needs an integer, got %r" % (what, value))
        return int(value)
    if kind == "enum":                                    # an enum can be written by its label
        matches = [i for i, l in enumerate(enum_labels) if l.lower() == value.strip().lower()]
        ...'''

S["errors_categories"] = '''NOT_IN_DATABASE     wrong device name                 -> check the name in Jive
NOT_EXPORTED        device server stopped              -> start it in Astor
SERVER_UNREACHABLE  name resolution / firewall         -> ask ICA
TIMEOUT             device too slow (timeout_ms)       -> retry, increase timeout_ms
ATTRIBUTE_NOT_FOUND attribute renamed (similar names listed from the device)
COMMAND_NOT_FOUND   command renamed or missing
NOT_WRITABLE        attribute is read-only in Tango
READ_FAILED         the device reports an error (DevFailed)'''

S["emergency"] = '''# runtime/emergency.py
FRONT_END, STOP_MOTORS = "close_front_end", "stop_all_motors"
PRIORITY = {FRONT_END: 0, STOP_MOTORS: 1}           # 1. front end  2. motors  3. everything else

def request(self, kind):
    """Queue the action. Returns at once; one worker thread serves a priority queue."""
    self._count += 1
    self._queue.put((PRIORITY[kind], self._count, kind))

def _execute(self, kind):
    if kind == STOP_MOTORS:
        result["aborted"] = self._abort_local()       # end running preset / scan loops first
    if self.gateway.read_only:                        # read-only: NOTHING is sent, ever
        self.gateway.log_action("REFUSED (read-only) EMERGENCY %s" % TITLE[kind])
        return result
    with ThreadPoolExecutor(max_workers=min(16, len(targets))) as pool:   # 18 stops in parallel
        answers = list(pool.map(send, targets))'''

S["window_close"] = '''# ui/windows.py
class BaseWindow(QMainWindow):
    def __init__(self, ctx, title, key=None, parent_window=None, standalone=False, emergency=True):
        ...
        self.setAttribute(Qt.WA_DeleteOnClose)          # the C++ widgets are freed on close
        if parent_window is not None:
            parent_window.child_windows.append(self)

    def closeEvent(self, event):
        ...
        for child in list(self.child_windows):          # children first: they close with their parent
            child.force_close = True
            child.close()
        self.release()                                  # page.release() -> Scope.release()
        self.ctx.window_closed(self)
        super(BaseWindow, self).closeEvent(event)'''

S["livedata"] = '''# acquisition/livedata.py - 800 x 983 analyser images never go through JSON
def reduce_cut(image, angles=None, energies=None, max_angles=200, max_energies=500):
    """Bin a cut to at most max_angles x max_energies (mean of neighbours)."""
    arr = as_image(image)                                     # float32 [slices][energies]
    fa = max(1, -(-arr.shape[0] // max_angles))               # ceil division
    fe = max(1, -(-arr.shape[1] // max_energies))
    out = _bin_axis(_bin_axis(arr, 0, fa), 1, fe).astype(np.float32)
    ...

def save_array(path, arr):
    """Write atomically (temporary file, then rename): the viewer never reads half a file."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        np.save(fh, np.asarray(arr, dtype=np.float32))
    os.replace(tmp, path)'''

S["crash_guard"] = '''# runtime/crash_guard.py
def install():
    def main_hook(exc_type, exc, tb):
        _report("window thread", exc_type, exc, tb)      # logged + shown in the status bar

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            _report("thread %s" % args.thread.name, args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = main_hook        # without this hook PyQt5 terminates the process
    threading.excepthook = thread_hook

# setup_logging(): rotating logs/app.log; faulthandler -> logs/fatal.log;
# with pythonw (no console) stdout / stderr are redirected to the log.'''

S["single_instance"] = '''# runtime/single_instance.py - one copy of each program (named pipe, nothing on the network)
def claim(kind):
    """The guard of this program, or None when another copy is already running."""
    if ask(kind, "show"):              # a copy answers on the local server: bring it to the front
        return None
    return Guard(kind)                 # QLocalServer named "antares-python-<user>-<kind>"'''

S["app_run"] = '''# ui/app.py - start-up shared by every launcher
def run(kind="main", argv=None):
    crash_guard.setup_logging("app" if kind == "main" else "app_" + kind)
    crash_guard.install()
    settings = settings_module.load(argv)
    app = QApplication(sys.argv[:1])
    guard = single_instance.claim(kind)                       # one copy of each program
    data = _load_data()                                       # data/interface.json + corrections
    gateway = make_gateway(settings, data)                    # backend + read-only switch
    poller = Poller(gateway, settings["poll_period_s"], settings["max_workers"],
                    settings["retry_failed_after_s"], settings["release_connections_after_s"])
    scans = ScanManager(gateway) if kind == "acquisition" else None
    ctx = AppContext(settings, data, gateway, poller, scans)
    api = start_api(Service(gateway, data, settings, scans, ctx.presets, ctx.emergency), ...)
    ctx.main = MainPanel(ctx); ctx.main.show()
    code = app.exec_()
    ctx.presets.abort()                # stops the list of moves only: sends nothing
    poller.stop()                      # closing never sends anything to the beamline
    return code'''

S["pyw"] = '''# ANTARES.pyw - double-click, no console window (pythonw.exe)
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch
launch("main")              # or launch("vacuum"), launch("acquisition"), ...

# runtime/launcher.py - if even the start fails there is no console: log + message box
try:
    from ui.app import run
    sys.exit(run(kind, list(argv or [])))
except BaseException as exc:
    open("logs/startup_error.log", "a").write(traceback.format_exc())
    ctypes.windll.user32.MessageBoxW(None, "The ANTARES interface could not start ...", ...)'''

S["coox_binary"] = '''# extract/coox_binary.py - the COOX format is not documented; it was decoded from the bytes
#   S <u16 len> <bytes>            string
#   R <u16> R <u16> 01 <i32 n> ... multilingual string ({lang: text})
#   [ <i32>   W <u8>   V <argb>    int, boolean, colour
#   node record:  <i32 id> 00000000 S name <u16 gx> <u16 gy> 0000 <type> <kind>
#                 followed, for graphical nodes, by 4 doubles: x, y, w, h
def read_value(b, p):
    t = b[p]
    if t == 0x50: return None, p + 1                          # P  null
    if t == 0x53: return read_str(b, p)                       # S  string
    if t == 0x5B: return _i32(b, p + 1), p + 5                # [  int
    if t == 0x57: return bool(b[p + 1]), p + 2                # W  boolean
    if t == 0x56: return "#%02x%02x%02x" % (b[p + 2], b[p + 3], b[p + 4]), p + 5   # V colour
    ...'''

S["build_model"] = '''# extract/build_model.py - how a COOX widget gets its Tango device
#   engine/*.eng   instance  C01_Valve_Vu0, model res_met_BL_Valve, DeviceName=i12-m-c01/vi/vs.1
#   view/*.view    places the visual res_met_BL_Valve_visu_bouton.cbvi for that instance
#   *.cbvi         links model property DeviceName -> bean property deviceName
#   bean           tangowidget.device.DeviceStateButton(deviceName=...)
#
# Command (only this step needs the COOX project):
#   python -m extract.build_model D:\\AntaresSupervision\\COOXVersion'''

S["analyser"] = '''# acquisition/analyser.py - the scans only use these methods
class Analyser(object):
    def configure(self, region, detector=None):   # send a region (lens mode, PE, energies, Frames...)
    def set_deflector_x(self, value):
    def acquire(self, dwell_s=None, context=None): # one acquisition; context["on_frame"] gets the
                                                   # growing 2D image about once a second
    def abort(self):                               # must not raise
    def describe(self):

# config/acquisition.json  "analyser": {"type": "tango_mbs" | "labview" | "simulated"}
# tango_mbs: the LabVIEW program GenAcqTE.vi IS the Tango device i12-m-cx1/ex/mbs
#            (SOLEIL Tango binding for LabVIEW 2015, server MBSAcquisition/I12-M)'''

S["service_rules"] = '''# api/service.py - rules for agents, on top of the Gateway's read-only switch
# 1. Only devices that appear in the interface can be addressed.
# 2. Acting needs BOTH  read_only = false  AND  agent_control_enabled = true.
# 3. Only a command the interface offers for that device, only a set-point it shows.
def write_attribute(self, device, attribute, value):
    device = self._device(device)                              # 404 if not in the interface
    allowed = self.setpoints.get(device.lower(), {})
    if str(attribute).lower() not in allowed:
        raise ApiError("Attribute '%s' is not a set-point of %s in the interface" % ..., 403)
    self._require_control("Write %s/%s" % (device, attribute))  # read_only / agent_control
    self.gateway.write_attribute(device, allowed[attribute.lower()], value)   # Gateway still guards'''

S["mcp_config"] = '''# MCP client configuration (stdio, no extra package)
{"mcpServers": {"antares": {"command": "python",
  "args": ["D:\\\\AntaresSupervision\\\\PythonVersion\\\\mcp_server\\\\server.py"]}}}

# HTTP: every request carries the random token written at start-up to
# ~/.antares_supervision/agent_bridge_main.json (readable by this user only)
curl -H "X-API-Token: <token>" http://127.0.0.1:8765/api/status'''

S["readonly_test"] = '''python tools\\readonly_test.py                        # every device of the interface
python tools\\readonly_test.py --module vacuum        # one panel
python tools\\readonly_test.py --device "i12-m-cx1/ex/*" --all-attributes
python tools\\atk_test.py                             # ATKPanel -ro, Jive -r, Astor -db_ro'''


# ---- version 2.0 (2 Dec 2026): the servers, the data connection, the Beamtime Assistant ---------------------------
S["run_sh"] = '''PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
export ANTARES_SITE=srv                 # Python Control's site switch (config/site.py)
export PYTHONPATH="$HERE/site"          # site/sitecustomize.py: the server specifics
unset LD_LIBRARY_PATH
# the access switch: "read" in ~/.antares_access = read only; write otherwise
if [ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ]; then
    export ANTARES_ACCESS=read
else
    export ANTARES_ACCESS=write
fi
case "$program" in
    control)   cd "$HERE/programs/python_control" && set -- main.py "$@" ;;
    viewer)    cd "$HERE/programs/python_control" && set -- Data_Viewer.pyw "$@" ;;
    assistant) cd "$HERE/programs/beamtime_assistant" && export PYTHONPATH="$PYTHONPATH:$PWD/src" \\
                   && set -- -m beamtime_assistant "$@" ;;
    arpes)     cd "$HERE/programs/beamtime_assistant" && export PYTHONPATH="$PYTHONPATH:$PWD/src" \\
                   && set -- -m beamtime_assistant.viewer_app "$@" ;;
esac
"$PY" "$@" 2>>"$LOGS/launcher_errors.log"'''

S["current_optics"] = '''# config/current_optics.py: ONE global setting (~/.antares_current_optics.json)
ZONE_PLATE, CAPILLARY, MACRO_MIRROR = "zone plate + OSA", "capillary", "macro mirror"
COLLISION = {ZONE_PLATE: "ZP", CAPILLARY: "Capillary", MACRO_MIRROR: "None"}   # macro mirror: no optic body

def collision_optic(default="ZP"):
    name = read()
    return COLLISION[name] if name else default

# acquisition/preflight.py
def settings(config):
    c = dict({"enabled": True, "optic": "ZP"}, **(config.get("collision_check") or {}))
    c["optic"] = current_optics.collision_optic(c["optic"])     # the optic in use wins
    ...'''

S["engine_ready"] = '''def _write_when_enabled(self, axis, spec, value):
    device = spec["device"]
    self._ready(axis, device, "motor cooling after the last move")
    ...                                  # write; a refusal "DISABLE" / OFF: _ready again, then retry

def _ready(self, axis, device, why):
    """Before a write: OFF -> switched ON; DISABLE -> waited for (and switched ON if it goes OFF meanwhile)."""
    for _ in range(int(self.config["motors"].get("on_retries", 2)) + 1):
        state = self._state_of(device)
        if state in self._off_states():
            state = self._switch_on(axis, device)      # gateway.command(device, "On"), wait until not OFF
        if state in self._disabled_states():
            state = self._wait_enabled(axis, device, why)
        if state not in self._off_states():
            return
    raise ScanError("%s keeps going OFF: the scan stopped here. Check the motor in its ATK panel." % axis)'''

S["ruche_link"] = '''def connect(self, project, password=None, sample=""):
    ...
    self.disconnect()
    self.clear_left_copies(project)       # copies left by a crash, if another project
    if commissioning:
        access = Direct(root)             # com-antares: this account writes there itself
    else:
        access = Helper(project, password, root)   # su <proposal>: the password goes once to su
    password = None
    ...

def _refresh(self, folder=None):
    if folder is not None:                # one folder (and its subfolders), asked for
        files = access.listing(folder_rel(folder) or ".")
    elif not self.folder_chosen or (self.direct and not self.sample):
        files = []                        # nothing before the folder of the new files is chosen
    else:
        files = access.listing(self.sample or ".")
    ...

def disconnect(self):
    ...
    access.close()
    if not isinstance(access, Direct):    # the copies fetched from the proposal (never com-antares)
        self.clear_copies(self.work_dir("viewer_cache"), self.project)'''

S["acq_host"] = '''def context(self):
    from config import settings as pc_settings
    settings = pc_settings.load(launch_args(self.a.settings))   # --tango [--read-only] | --simulate
    settings["api_enabled"] = False
    gateway = make_gateway(settings, data)                       # Python Control's own gateway
    poller = Poller(gateway, settings["poll_period_s"], ...)
    scans = ScanManager(gateway)
    ctx = styled(AppContext(settings, data, gateway, poller, scans))
    ctx.data_storage_host = self.show_data_storage               # its data line -> the main panel
    ...

def connection_card(self):
    card = DataConnectionCard(self.context(), None)   # the SAME ruche_link.current() as the scans
    card.folder_button.hide()                          # the main panel's "Change folder / prefix..."
    card.refresh_button.hide()                         # lists are read when needed
    return card'''

S["goto"] = '''def move(self, qa, then=None):
    target = positions_of(qa)                 # the "go to" row of the Go to panel
    ok, why = self.a.beamline.can_act()       # read only? agent control off?
    if not ok:
        ...                                   # "Not sent: <why>"
    pos, plan = self.plan(target)             # control/safety.plan_move
    if not plan.ok:
        ...                                   # "Refused before anything was sent: <problems>"
    steps = [(axis, value) for axis, value, _ in plan.steps]
    p = Proposal("move", "Go to the position of Targets & positions", details,
                 lambda: beamline.move(steps))
    self.a.proposals.add(p)                   # the agent window comes up: only there is it approved

    def wait():                               # in a thread: the window never waits
        if self.a.proposals.wait(p, APPROVAL_WAIT_S) == "approved":
            self.a.proposals.execute(p)
        self.bus.done.emit(...)               # back to the window thread
    threading.Thread(target=wait, daemon=True).start()'''

S["plan_move"] = '''def plan_move(current, target, stage, beamline, settings, tol=1e-4) -> MovePlan:
    """The steps from `current` to `target` (st, sz, sn, srn, srz, pix, piy, optic; missing = unchanged)."""
    ...
    if "sn" in changes:                       # away from the analyser first, towards it last
        (first if changes["sn"] > float(current.get("sn") or 0.0) else last).append("sn")
    if "optic" in changes:
        towards = (changes["optic"] - float(current.get("optic") or 0.0)) * optic_sign > 0
        (last if towards else first).append("optic")
    ordered = first + [k for k in ORDER if k in changes] + last   # ORDER: srz, srn, st, sz, pix, piy
    ...                                       # limits: Python Control's and QuickAlignment's
    for axis, value, key in plan.steps:       # anti-collision after EVERY step
        pos[key] = value
        check = stage.collision_check(pos, pos.get("optic"))   # no optic body with the macro mirror
        if check.get("collision"):
            plan.problems.append(f"after {axis} -> {value:.4f}: collision with ...")
            break
    ...                                       # envelope (autonomy L2)'''

S["quick_add"] = '''def quick_add(original, parent=None):
    """Quick add: a proposal -> the files of the connected folder on Ruche (ProjectFiles);
    com-antares, or not connected -> ARPES viewer's own file window, in the connected folder."""
    state = ruche_link().viewer_state()
    if not state or state.get("direct"):
        ...                                   # FilePathLE set to the connected folder
        return original()
    dialog = ProjectFiles(parent or APP.win, state, state.get("sample"))
    dialog.exec_()                            # refresh request of the folder, browse, fetch, add_files

# install(): ARPES viewer connects its Quick add button BY NAME when its window is set up
original_pick = getattr(app_module, "PickFiles", None)
if original_pick is not None:
    app_module.PickFiles = lambda *args: quick_add(original_pick)'''
