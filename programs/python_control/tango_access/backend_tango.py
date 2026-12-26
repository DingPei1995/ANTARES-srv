# -*- coding: utf-8 -*-
"""
Real backend: PyTango.

This is the ONLY file that imports tango, and `command` / `write_attribute`
below are the ONLY two places that can change something on the beamline.

Two independent locks protect them:
1. Gateway (gateway.py) checks the read-only switch before calling them.
2. This backend refuses on its own unless `writes_allowed()` says yes. The
   Gateway installs that function; a backend used without a Gateway (a test
   script, an interactive session) is therefore read-only.

Everything else only reads. Reading never changes the state of a device.

Status: checked against real PyTango (10.x) with local test devices
(tests/test_tango_backend.py). NOT yet run against the ANTARES control system.
"""
import math
import os
import threading
import time

from .errors import ReadOnlyError, TangoAccessError
from .units import clean_unit

_NO_UNIT = ("No unit", "Not specified", "No display unit", "")
ENCODING_FIX = "2026-11-12b"        # printed by the read-only test: shows which version runs on the PC

# omniORB code-set negotiation: the SOLEIL C++ servers send their strings in latin-1. With a UTF-8
# native code set on this side, omniORB converts them to UTF-8 before PyTango decodes them, so the
# units "°", "µm" arrive intact (PyTango issue #565 reports this works for get_attribute_config).
# Must be set before tango is imported; a value already set on the PC is respected.
os.environ.setdefault("ORBnativeCharCodeSet", "UTF-8")


class _FallbackConfig(object):
    """Stand-in for an AttributeInfoEx that PyTango could not decode.

    PyTango 10.3 decodes the strings of an attribute configuration as strict UTF-8,
    but the SOLEIL C++ device servers send them in latin-1 (unit "°", "°C", "µm", "mm/s²").
    get_attribute_config() then raises UnicodeDecodeError (found on the operation PC,
    2026-11-12, PyTango 10.3.2). read_attribute() is not affected. This object is built from
    one read of the attribute: type and format from the DeviceAttribute, writable from its
    write part, and the unit recovered from the undecodable bytes when they look like a unit.
    """
    partial = True

    def __init__(self, name, data, tango, raw_text):
        self.name = name
        self.data_type = data.type
        self.data_format = data.data_format
        writable = getattr(data, "w_dim_x", 0) or getattr(data, "nb_written", 0)
        self.writable = tango.AttrWriteType.READ_WRITE if writable else tango.AttrWriteType.READ
        self.unit = raw_text if raw_text and len(raw_text) <= 8 and " " not in raw_text.strip() else ""
        self.format = ""
        self.label = name
        self.min_value = self.max_value = "Not specified"
        self.enum_labels = []
        self.encoding_note = ("attribute configuration not decodable by PyTango (latin-1 text%s); "
                              "unit %s" % (": %r" % raw_text if raw_text else "",
                                           "recovered: %r" % self.unit if self.unit else "unknown"))


def _latin1_text(exc):
    """The text PyTango could not decode, read as latin-1 (what the C++ servers send)."""
    raw = getattr(exc, "object", None)
    if isinstance(raw, (bytes, bytearray)):
        try:
            return bytes(raw).decode("latin-1").strip()
        except Exception:
            return ""
    return ""


def resolve_tango_host(setting=None):
    """-> (host, source). Order: explicit setting / command line, then the
    TANGO_HOST environment variable (defined on every SOLEIL control PC)."""
    if setting:
        return str(setting).strip(), "settings.json / command line"
    env = (os.environ.get("TANGO_HOST") or "").strip()
    if env:
        return env, "environment variable TANGO_HOST"
    return "", "not defined"


class TangoBackend(object):
    name = "tango"

    def __init__(self, tango_host=None, timeout_ms=3000):
        host, source = resolve_tango_host(tango_host)
        if not host:
            raise TangoAccessError(
                "DATABASE_UNREACHABLE",
                "No Tango database address. Define the TANGO_HOST environment variable "
                "(on the operation PC:  echo %TANGO_HOST%  shows it) or set \"tango_host\" "
                "in config/settings.json, e.g. \"tangodb:20001\".")
        os.environ["TANGO_HOST"] = host                 # must be set before the first proxy
        import tango                                    # PyTango >= 9.3
        self.tango = tango
        self.version = getattr(tango, "__version__", "?")
        self.timeout_ms = int(timeout_ms)
        self.host, self.host_source = host, source
        self.writes_allowed = None                      # installed by Gateway; None = read-only
        self.stats = {"reads": 0, "commands_sent": 0, "writes_sent": 0, "refused": 0}
        self._proxies = {}
        self._last_use = {}                             # device -> time of the last use of its proxy
        self._configs = {}                              # (device, attr.lower()) -> AttributeInfoEx
        self._commands = {}                             # device -> {name.lower(): CommandInfo}
        self._db = None
        self._lock = threading.Lock()

    # ---- helpers ---------------------------------------------------------
    def _resolve(self, device):
        """Name given to DeviceProxy. Overridden by the tests (devices without database)."""
        return device

    def _proxy(self, device):
        key = device.lower()
        with self._lock:
            proxy = self._proxies.get(key)
            self._last_use[key] = time.time()
        if proxy is None:
            proxy = self.tango.DeviceProxy(self._resolve(device))
            proxy.set_timeout_millis(self.timeout_ms)
            with self._lock:
                self._proxies[key] = proxy
        return proxy

    def forget(self, device=None):
        """Drop cached proxies and configurations (after a device server restart)."""
        with self._lock:
            if device is None:
                self._proxies.clear(), self._configs.clear(), self._commands.clear()
            else:
                key = device.lower()
                self._proxies.pop(key, None)
                self._commands.pop(key, None)
                for k in [k for k in self._configs if k[0] == key]:
                    del self._configs[k]

    def release_idle(self, max_idle_s=60.0, keep=()):
        """Drop the proxies (network connections) of devices nobody has used for max_idle_s.
        Called by the poller: when a panel is closed its devices are not read any more and, a
        minute later, their connections are released. `keep`: devices still displayed."""
        keep = {str(k).lower() for k in keep}
        limit = time.time() - float(max_idle_s)
        with self._lock:
            idle = [k for k in self._proxies if k not in keep and self._last_use.get(k, 0) < limit]
            for key in idle:
                self._proxies.pop(key, None)
                self._last_use.pop(key, None)
                self._commands.pop(key, None)
                for k in [k for k in self._configs if k[0] == key]:
                    del self._configs[k]
        return len(idle)

    def open_connections(self):
        with self._lock:
            return len(self._proxies)

    def _config(self, device, attribute):
        key = (device.lower(), attribute.lower())
        with self._lock:
            cfg = self._configs.get(key)
        if cfg is None:
            proxy = self._proxy(device)
            try:
                cfg = proxy.get_attribute_config(attribute)
            except UnicodeDecodeError as exc:          # PyTango 10.3 + latin-1 unit: see _FallbackConfig
                try:
                    data = proxy.read_attribute(attribute)
                except UnicodeDecodeError as again:
                    raise TangoAccessError("OTHER", "PyTango cannot decode a latin-1 text of %s/%s, neither in its "
                                           "configuration nor when reading it (%s). Run tools/encoding_probe.py."
                                           % (device, attribute, again))
                cfg = _FallbackConfig(data.name or attribute, data, self.tango, _latin1_text(exc))
            with self._lock:
                self._configs[key] = cfg
        return cfg

    def _command_table(self, device):
        key = device.lower()
        with self._lock:
            table = self._commands.get(key)
        if table is None:
            table = {c.cmd_name.lower(): c for c in self._proxy(device).command_list_query()}
            with self._lock:
                self._commands[key] = table
        return table

    def _command_info(self, device, name):
        return self._command_table(device).get(name.lower())

    def _type_name(self, data_type):
        """'DevDouble', 'DevVarLongArray', ... for a CmdArgType or its number."""
        tango = self.tango
        try:
            data_type = tango.CmdArgType.values[int(data_type)]
        except Exception:
            try:
                data_type = tango.CmdArgType(int(data_type))
            except Exception:
                pass
        return str(data_type).split(".")[-1]

    @staticmethod
    def _kind(type_name):
        n = type_name.lower()
        if "void" in n:
            return "void"
        if "boolean" in n:
            return "bool"
        if "longstring" in n or "doublestring" in n or "encoded" in n or "pipe" in n:
            return "other"
        if "string" in n:
            return "str"
        if "float" in n or "double" in n:
            return "float"
        if "state" in n:
            return "state"
        if "enum" in n:
            return "enum"
        if any(s in n for s in ("short", "long", "char", "int")):
            return "int"
        return "other"

    def _plain(self, value):
        """numpy / tango values -> plain Python scalars/1D lists, keeping 2D+ image arrays as numpy.ndarray."""
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, self.tango.DevState):
            return str(value)
        if hasattr(value, "ndim"):                      # numpy scalar or array
            if value.ndim == 0:
                return value.item()
            if value.ndim == 1:
                return value.tolist()
            return value                                # 2D+ image (Image32, camera): zero-copy ndarray
        if hasattr(value, "tolist"):
            return value.tolist()
        if isinstance(value, bytes):
            return "<%d bytes>" % len(value)
        if isinstance(value, (list, tuple)):
            return [self._plain(v) for v in value]
        return str(value)

    @staticmethod
    def _to_bool(value):
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("1", "true", "yes", "on"):
                return True
            if text in ("0", "false", "no", "off"):
                return False
            raise TangoAccessError("BAD_VALUE", "'%s' is not a boolean (use true/false)" % value)
        return bool(value)

    def _convert(self, value, kind, is_array, what, enum_labels=()):
        """Convert what the interface gives (often text or float) to what Tango expects."""
        if is_array:
            if isinstance(value, str):
                value = [v for v in value.replace(";", ",").split(",") if v.strip() != ""]
            elif not isinstance(value, (list, tuple)):
                value = [value]
            return [self._convert(v, kind, False, what, enum_labels) for v in value]
        try:
            if kind == "bool":
                return self._to_bool(value)
            if kind == "int":
                if isinstance(value, str):
                    value = float(value.strip())
                if isinstance(value, float) and (not math.isfinite(value) or value != int(value)):
                    raise TangoAccessError("BAD_VALUE", "%s needs an integer, got %r" % (what, value))
                return int(value)
            if kind == "float":
                return float(value.strip() if isinstance(value, str) else value)
            if kind == "str":
                return str(value)
            if kind == "enum":
                labels = [str(l) for l in (enum_labels or ())]
                if isinstance(value, str) and not value.strip().lstrip("-").isdigit():
                    matches = [i for i, l in enumerate(labels) if l.lower() == value.strip().lower()]
                    if not matches:
                        raise TangoAccessError("BAD_VALUE", "%s: '%s' is not one of %s" % (what, value, labels))
                    return matches[0]
                return int(float(value))
        except (TypeError, ValueError) as exc:
            raise TangoAccessError("BAD_VALUE", "%s: cannot convert %r (%s)" % (what, value, exc))
        return value                                    # state, encoded...: left to PyTango

    def _guard(self, what):
        allowed = self.writes_allowed
        if allowed is None or not allowed():
            self.stats["refused"] += 1
            raise ReadOnlyError("Read-only mode (backend lock): '%s' was not sent" % what)

    # ---- reading ---------------------------------------------------------
    def read_state(self, device):
        proxy = self._proxy(device)
        self.stats["reads"] += 1
        state = str(proxy.state())
        key = device.lower()
        now = time.time()
        with self._lock:
            cache = getattr(self, "_status_cache", None)
            if cache is None:
                cache = self._status_cache = {}
            cached = cache.get(key)
        if cached is not None and cached[0] == state and now - cached[2] < 10.0:
            return state, cached[1]
        status = proxy.status()
        with self._lock:
            self._status_cache[key] = (state, status, now)
        return state, status

    def read_attribute(self, device, attribute):
        tango = self.tango
        cfg = self._config(device, attribute)
        data = self._proxy(device).read_attribute(attribute)
        self.stats["reads"] += 1
        quality = str(data.quality).split(".")[-1].replace("ATTR_", "")
        type_name = self._type_name(cfg.data_type)
        value = None if quality == "INVALID" else data.value
        if "encoded" in type_name.lower() and value is not None:
            value = "<encoded %s, %d bytes>" % (value[0], len(value[1]))
        value = self._plain(value)
        w_value = getattr(data, "w_value", None)
        w_value = None if hasattr(w_value, "__len__") and not isinstance(w_value, str) else self._plain(w_value)
        unit = "" if cfg.unit in _NO_UNIT else clean_unit(cfg.unit, attribute)
        fmt = cfg.format if "%" in (cfg.format or "") else ""
        out = {
            "value": value,
            "w_value": w_value,
            "config_note": getattr(cfg, "encoding_note", ""),
            "quality": quality,
            "unit": unit,
            "format": fmt,
            "label": cfg.label,
            "writable": cfg.writable != tango.AttrWriteType.READ,
            "type": type_name,
            "data_format": str(cfg.data_format).split(".")[-1],
        }
        alarms = _alarm_range(cfg)
        if alarms:                                      # the alarm limits of the attribute (the colour of COOX)
            out["alarms"] = alarms
        labels = list(getattr(cfg, "enum_labels", None) or [])
        if labels and isinstance(value, int) and 0 <= value < len(labels):
            out["enum_label"] = labels[value]
            out["enum_labels"] = labels
        return out

    def list_attributes(self, device):
        return list(self._proxy(device).get_attribute_list())

    def list_commands(self, device):
        return [(c.cmd_name, self._type_name(c.in_type)) for c in self._command_table(device).values()]

    def read_property(self, device, name):
        values = self._proxy(device).get_property(name).get(name, [])
        return "\n".join(str(v) for v in values)

    # ---- reading, used by the read-only test -----------------------------
    def ping(self, device):
        """Round trip in microseconds."""
        return self._proxy(device).ping()

    def database(self):
        if self._db is None:
            self._db = self.tango.Database()
        return self._db

    def database_info(self):
        db = self.database()
        return {"host": db.get_db_host(), "port": db.get_db_port()}

    def find_devices(self, pattern):
        """Exported device names of the database matching a wildcard pattern (read-only test hints)."""
        return sorted(str(d) for d in self.database().get_device_exported(pattern))

    def device_db_info(self, device):
        """What the database knows about a device, without contacting the device."""
        info = self.database().get_device_info(device)
        out = {}
        for key in ("name", "exported", "class_name", "ds_full_name", "host", "pid",
                    "started_date", "stopped_date", "version"):
            if hasattr(info, key):
                value = getattr(info, key)
                out[key] = bool(value) if key == "exported" else self._plain(value)
        return out

    def attribute_infos(self, device):
        """{name.lower(): {...}} for every attribute, in one network call."""
        tango = self.tango
        out = {}
        try:
            configs = list(self._proxy(device).attribute_list_query_ex())
            with self._lock:
                for cfg in configs:
                    self._configs[(device.lower(), cfg.name.lower())] = cfg
        except UnicodeDecodeError:
            # one attribute of the device has a latin-1 text: take them one by one (see _FallbackConfig)
            configs = []
            try:
                names = list(self._proxy(device).get_attribute_list())
            except UnicodeDecodeError:
                names = []
            for name in names:
                try:
                    configs.append(self._config(device, name))
                except Exception:
                    continue
        for cfg in configs:
            out[cfg.name.lower()] = {
                "name": cfg.name,
                "type": self._type_name(cfg.data_type),
                "data_format": str(cfg.data_format).split(".")[-1],
                "writable": cfg.writable != tango.AttrWriteType.READ,
                "unit": "" if cfg.unit in _NO_UNIT else clean_unit(cfg.unit, cfg.name),
                "min_value": cfg.min_value, "max_value": cfg.max_value,
                "config_note": getattr(cfg, "encoding_note", ""),
            }
        return out

    def command_infos(self, device):
        return {key: {"name": c.cmd_name, "in_type": self._type_name(c.in_type),
                      "out_type": self._type_name(c.out_type), "in_desc": str(c.in_type_desc or "")}
                for key, c in self._command_table(device).items()}

    # ---- acting (two locks: Gateway, then _guard here) -------------------
    def command(self, device, name, argument=None):
        self._guard("command %s/%s" % (device, name))
        info = self._command_info(device, name)
        if info is None:
            raise TangoAccessError("COMMAND_NOT_FOUND", "%s has no command '%s'" % (device, name))
        type_name = self._type_name(info.in_type)
        kind = self._kind(type_name)
        proxy = self._proxy(device)
        if kind == "void":
            if argument not in (None, ""):
                raise TangoAccessError("BAD_VALUE", "Command %s/%s takes no argument (got %r)" % (
                    device, info.cmd_name, argument))
            self.stats["commands_sent"] += 1
            return self._plain(proxy.command_inout(info.cmd_name))
        if argument is None or argument == "":
            raise TangoAccessError("BAD_VALUE", "Command %s/%s needs an argument of type %s" % (
                device, info.cmd_name, type_name))
        argument = self._convert(argument, kind, "array" in type_name.lower(),
                                 "command %s/%s (%s)" % (device, info.cmd_name, type_name))
        self.stats["commands_sent"] += 1
        return self._plain(proxy.command_inout(info.cmd_name, argument))

    def write_attribute(self, device, attribute, value):
        self._guard("write %s/%s" % (device, attribute))
        tango = self.tango
        cfg = self._config(device, attribute)
        if cfg.writable == tango.AttrWriteType.READ:
            raise TangoAccessError("NOT_WRITABLE", "%s/%s is read-only in Tango" % (device, cfg.name))
        type_name = self._type_name(cfg.data_type)
        data_format = str(cfg.data_format).split(".")[-1].upper()
        if data_format == "IMAGE":
            converted = value                           # 2-D: left to PyTango
        else:
            converted = self._convert(value, self._kind(type_name), data_format == "SPECTRUM",
                                      "%s/%s (%s)" % (device, cfg.name, type_name),
                                      getattr(cfg, "enum_labels", ()))
        self.stats["writes_sent"] += 1
        self._proxy(device).write_attribute(cfg.name, converted)
        return converted


def _alarm_range(cfg):
    """{"min_alarm", "max_alarm", "min_warning", "max_warning"} of the attribute configuration, the numbers only
    (Tango writes "Not specified" for a limit not set). The Tango quality of a reading is ALARM / WARNING outside
    them: what COOX coloured orange (srv11, 2026-11-30)."""
    alarms = getattr(cfg, "alarms", None)
    out = {}
    for key in ("min_alarm", "max_alarm", "min_warning", "max_warning"):
        try:
            out[key] = float(str(getattr(alarms, key, "")).strip())
        except (TypeError, ValueError):
            continue
    return out
