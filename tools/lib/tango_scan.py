"""Server test (2026-12-07): scan the Tango database as Jive and Astor show it, into the Tango library - READ ONLY.

Run by tools/archive/tango_scan.sh (double-click). For every device of the patterns (default: the beamline i12-*, its front end
tdl-i12-*, the machine status ans/ca/*): its class, server, host, exported or not, its device properties (Jive), and
for a device that runs: state, status, every attribute's configuration (type, format, writable, unit, label,
description, min / max) with its value read now (large arrays: shape, min, max, sum and the first values), every
command with its argument types and descriptions. Also the class properties, the servers (host, start level) and
every host's Starter (tango/admin/<host>: running and stopped servers, as Astor). Nothing is written to any device.

Output: <out>.json.gz (the library; tools/lib/tango_lib.py reads it) and the report printed (summary, then Python
Control's configs checked against the library). A time limit (--max-seconds) stops the scan cleanly (the library
says INCOMPLETE).
"""
import argparse
import fnmatch
import json
import os
import socket
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tango_lib                                                # noqa: E402

PATTERNS = ("i12-*/*/*", "tdl-i12-*/*/*", "ans/ca/*")
MAX_LIST = 64                                                   # arrays longer than this: a summary


def plain(value, depth=0):
    """A value from PyTango as JSON: numbers, strings, short lists; long arrays summed up."""
    if value is None or isinstance(value, (bool, int, float)):
        return value if not isinstance(value, float) or value == value else "nan"
    if isinstance(value, bytes):
        return value[:200].decode("latin-1")
    if isinstance(value, str):
        return value if len(value) <= 2000 else value[:2000] + " ..."
    shape = getattr(value, "shape", None)
    if shape is not None and hasattr(value, "ravel"):          # numpy
        size = int(getattr(value, "size", 0))
        if size > MAX_LIST:
            flat = value.ravel()
            out = {"shape": list(shape), "dtype": str(value.dtype), "first": [plain(v) for v in flat[:10].tolist()]}
            try:
                out.update(min=float(flat.min()), max=float(flat.max()), sum=float(flat.sum()))
            except Exception:                                   # noqa: BLE001 (strings ...)
                pass
            return out
        return plain(value.tolist(), depth)
    if isinstance(value, (list, tuple)):
        if len(value) > MAX_LIST:
            return {"length": len(value), "first": [plain(v, depth + 1) for v in value[:10]]}
        return [plain(v, depth + 1) for v in value]
    if hasattr(value, "item") and callable(value.item):         # numpy scalar
        try:
            return plain(value.item())
        except Exception:                                       # noqa: BLE001
            pass
    return str(value)


def _err(exc):
    text = " ".join(str(exc).split())
    for marker in ("desc = ", "DESC = "):                       # PyTango: keep the description
        if marker in text:
            text = text.split(marker, 1)[1]
    return text[:300]


def device_names(db, patterns):
    """{name: {"class", "server"}} of every device of the database matching a pattern (exported or not)."""
    out = {}
    for pattern in patterns:
        try:
            names = list(db.command_inout("DbGetDeviceWideList", pattern))
        except Exception:                                       # noqa: BLE001 (older database: exported only)
            names = list(db.get_device_exported(pattern))
        for name in names:
            out.setdefault(name, {})
    return out


def scan(db, make_proxy, patterns=PATTERNS, max_seconds=1500.0, timeout_ms=1500, log=print, values=True):
    """The library (a dict, see tango_lib). db: tango.Database(); make_proxy(name): tango.DeviceProxy."""
    start = time.time()
    lib = {"meta": {"server": socket.gethostname().split(".")[0], "date": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "tango_host": os.environ.get("TANGO_HOST"), "patterns": list(patterns), "complete": True,
                    "values_read": bool(values)},
           "devices": {}, "classes": {}, "servers": {}, "starters": {}}
    names = device_names(db, patterns)
    log("%d devices match %s" % (len(names), ", ".join(patterns)))
    classes = set()
    for i, name in enumerate(sorted(names)):
        if time.time() - start > max_seconds:
            lib["meta"]["complete"] = False
            log("TIME LIMIT (%g s): stopped after %d of %d devices" % (max_seconds, i, len(names)))
            break
        info = lib["devices"][name] = {}
        try:
            full = db.get_device_info(name)
            info.update({"class": getattr(full, "class_name", None), "server": getattr(full, "ds_full_name", None),
                         "exported": bool(getattr(full, "exported", False)), "pid": getattr(full, "pid", None),
                         "started": getattr(full, "started_date", None), "stopped": getattr(full, "stopped_date", None),
                         "host": getattr(full, "host", None)})
        except Exception as exc:                                # noqa: BLE001
            info["error"] = "device info: %s" % _err(exc)
        if info.get("class"):
            classes.add(info["class"])
        try:
            props = list(db.get_device_property_list(name, "*"))
            values_of = db.get_device_property(name, props) if props else {}
            info["properties"] = {p: [str(v) for v in values_of.get(p, [])] for p in props}
        except Exception as exc:                                # noqa: BLE001
            info["properties_error"] = _err(exc)
        if info.get("exported") is False:
            continue
        read_device(info, name, make_proxy, timeout_ms, values)
        if (i + 1) % 50 == 0:
            log("  %d of %d devices (%.0f s)" % (i + 1, len(names), time.time() - start))
    for cls in sorted(classes):
        try:
            props = list(db.get_class_property_list(cls))
            values_of = db.get_class_property(cls, props) if props else {}
            lib["classes"][cls] = {"properties": {p: [str(v) for v in values_of.get(p, [])] for p in props}}
        except Exception as exc:                                # noqa: BLE001
            lib["classes"][cls] = {"error": _err(exc)}
    hosts = set()
    for server in sorted({d.get("server") for d in lib["devices"].values() if d.get("server")}):
        entry = lib["servers"][server] = {"devices": sorted(n for n, d in lib["devices"].items()
                                                            if d.get("server") == server)}
        try:
            srv = db.get_server_info(server)
            entry.update(host=getattr(srv, "host", None), mode=getattr(srv, "mode", None),
                         level=getattr(srv, "level", None))
            if entry["host"]:
                hosts.add(str(entry["host"]).split(".")[0])
        except Exception as exc:                                # noqa: BLE001
            entry["error"] = _err(exc)
    for host in sorted(hosts):                                  # Astor: the Starter of each host
        starter = {}
        try:
            proxy = make_proxy("tango/admin/%s" % host)
            proxy.set_timeout_millis(timeout_ms)
            for attr in ("HostState", "RunningServers", "StoppedServers"):
                try:
                    starter[attr] = plain(proxy.read_attribute(attr).value)
                except Exception as exc:                        # noqa: BLE001
                    starter[attr + "_error"] = _err(exc)
        except Exception as exc:                                # noqa: BLE001
            starter["error"] = _err(exc)
        lib["starters"][host] = starter
    lib["meta"]["seconds"] = round(time.time() - start, 1)
    return lib


def _config(conf):
    return {"type": str(getattr(conf, "data_type", "")), "format": str(getattr(conf, "data_format", "")),
            "writable": str(getattr(conf, "writable", "")), "unit": getattr(conf, "unit", ""),
            "label": getattr(conf, "label", ""), "description": getattr(conf, "description", ""),
            "min_value": getattr(conf, "min_value", ""), "max_value": getattr(conf, "max_value", ""),
            "display_unit": getattr(conf, "display_unit", ""), "format_str": getattr(conf, "format", ""),
            "max_dim": [getattr(conf, "max_dim_x", None), getattr(conf, "max_dim_y", None)]}


def read_device(info, name, make_proxy, timeout_ms, values=True):
    """State, status, attributes (configuration + value) and commands of a running device, into info."""
    try:
        proxy = make_proxy(name)
        proxy.set_timeout_millis(timeout_ms)
    except Exception as exc:                                    # noqa: BLE001
        info["error"] = _err(exc)
        return
    try:
        info["state"] = str(proxy.state())
        info["status"] = plain(proxy.status())
    except Exception as exc:                                    # noqa: BLE001 (exported but not answering)
        info["error"] = _err(exc)
        return
    attrs = info["attributes"] = {}
    try:                                                        # names first: one bad configuration (a unit in
        names = list(proxy.get_attribute_list())                # Latin-1, e.g. a degree sign, srv12 2026-12-07)
    except Exception as exc:                                    # noqa: BLE001  must not lose the whole list
        info["attributes_error"] = _err(exc)
        names = []
    for attr in names:
        entry = attrs[attr] = {}
        try:
            entry.update(_config(proxy.get_attribute_config(attr)))
        except Exception as exc:                                # noqa: BLE001
            entry["config_error"] = _err(exc)
    for attr, entry in attrs.items():
        if not values or attr.lower() in ("state", "status"):
            continue
        try:
            read = proxy.read_attribute(attr)
            entry["value"] = plain(read.value)
            entry["quality"] = str(getattr(read, "quality", ""))
            if getattr(read, "w_value", None) is not None and "WRITE" in entry.get("writable", "").upper():
                entry["w_value"] = plain(read.w_value)
        except Exception as exc:                                # noqa: BLE001
            entry["error"] = _err(exc)
    cmds = info["commands"] = {}
    try:
        for cmd in proxy.command_list_query():
            cmds[cmd.cmd_name] = {"in_type": str(cmd.in_type), "in_desc": cmd.in_type_desc,
                                  "out_type": str(cmd.out_type), "out_desc": cmd.out_type_desc}
    except Exception as exc:                                    # noqa: BLE001
        info["commands_error"] = _err(exc)


class _Sim(object):
    """ANTARES_TEST_SIMULATE=1 (cloud tests): a database and proxies over Python Control's simulation backend and
    data/interface.json (run in programs/python_control)."""

    class Info(object):
        def __init__(self, **kw):
            self.__dict__.update(kw)

    def __init__(self):
        sys.path.insert(0, os.getcwd())
        from config import settings as settings_module
        from tango_access import gateway as gateway_module
        with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
            self.data = json.load(fh)
        settings = settings_module.load(["--simulate"])
        settings.update(read_only=True)
        self.gw = gateway_module.make_gateway(settings, self.data)
        self.gw.set_read_only(True)

    # the database
    def command_inout(self, command, pattern):
        return [d for d in self.data["devices"] if fnmatch.fnmatch(d.lower(), pattern.lower())]

    def get_device_info(self, name):
        return self.Info(class_name="Sim%s" % name.split("/")[1].upper(), ds_full_name="Sim/%s" % name.split("/")[0],
                         exported=True, pid=0, started_date="", stopped_date="", host="simhost")

    def get_device_property_list(self, name, pattern):
        return []

    def get_device_property(self, name, props):
        return {}

    get_class_property_list = lambda self, cls: []             # noqa: E731
    get_class_property = lambda self, cls, props: {}           # noqa: E731

    def get_server_info(self, server):
        return self.Info(host="simhost", mode=1, level=1)

    # the proxies
    def proxy(self, name):
        sim = self

        class Proxy(object):
            def set_timeout_millis(self, ms):
                pass

            def state(self):
                return sim.gw.read_state(name)[0]

            def status(self):
                return sim.gw.read_state(name)[1]

            def attribute_list_query(self):
                if name.startswith("tango/admin/"):
                    return []
                return [sim.Info(name=a["name"], data_type=a.get("kind"), data_format="SCALAR",
                                 writable="READ_WRITE" if a.get("editable") else "READ", unit="", label=a["name"],
                                 description="", min_value="", max_value="", display_unit="", format="",
                                 max_dim_x=1, max_dim_y=0) for a in sim.data["devices"][name]["attrs"]]

            def get_attribute_list(self):
                return [c.name for c in self.attribute_list_query()]

            def get_attribute_config(self, attr):
                return [c for c in self.attribute_list_query() if c.name == attr][0]

            def read_attribute(self, attr):
                if name.startswith("tango/admin/"):
                    return sim.Info(value={"RunningServers": ["Sim/i12-m-cx1"], "StoppedServers": []}.get(attr, "ON"),
                                    quality="ATTR_VALID", w_value=None)
                return sim.Info(value=sim.gw.read_attribute(name, attr)["value"], quality="ATTR_VALID", w_value=None)

            def command_list_query(self):
                try:
                    infos = sim.gw.backend.command_infos(name)
                except Exception:                               # noqa: BLE001
                    return []
                return [sim.Info(cmd_name=i["name"], in_type=i["in_type"], in_type_desc=i.get("in_desc", ""),
                                 out_type=i["out_type"], out_type_desc="") for i in infos.values()]
        return Proxy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, help="the library: <path>.json.gz")
    parser.add_argument("--pattern", action="append", help="device pattern (several allowed); default %s"
                        % ", ".join(PATTERNS))
    parser.add_argument("--max-seconds", type=float, default=1500.0)
    parser.add_argument("--timeout-ms", type=int, default=1500)
    parser.add_argument("--no-values", action="store_true", help="configurations only, no value read")
    args = parser.parse_args(argv)
    if os.environ.get("ANTARES_TEST_SIMULATE") == "1":
        sim = _Sim()
        db, make_proxy = sim, sim.proxy
    else:
        import tango
        db, make_proxy = tango.Database(), tango.DeviceProxy
    lib = scan(db, make_proxy, args.pattern or PATTERNS, args.max_seconds, args.timeout_ms, values=not args.no_values)
    if os.environ.get("ANTARES_TEST_SIMULATE") == "1":
        lib["meta"]["simulated"] = True
    tango_lib.save(lib, args.out)
    lib["meta"]["file"] = args.out
    print("\nWRITTEN: %s (%.1f MB)\n" % (args.out, os.path.getsize(args.out) / 1e6))
    print("\n".join(tango_lib.summary(lib)))
    print("\n=== Python Control's configs against the library (devices, attributes and commands they name)")
    print("\n".join(tango_lib.check(lib)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001 (the report says why)
        traceback.print_exc()
        sys.exit(1)
