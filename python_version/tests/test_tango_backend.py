#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checks tango_access/backend_tango.py, the Gateway locks and the read-only test
against REAL PyTango, with two small device servers started locally (no Tango
database, no beamline, nothing outside this computer).

    python tests/test_tango_backend.py

Needs only pytango. Prints one line per check and ends with "ALL n CHECKS PASSED".
It does not replace the test on the real system: it proves that reading,
type conversion, writing, commands, error classification and both read-only
locks work with a genuine Tango device.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tango                                                        # noqa: E402
from tango import AttrQuality, AttrWriteType, DevState               # noqa: E402
from tango.server import Device, attribute, command                 # noqa: E402
from tango.test_context import MultiDeviceTestContext               # noqa: E402

from tango_access import errors, gateway as gateway_module          # noqa: E402
from tango_access.backend_tango import TangoBackend                 # noqa: E402
from tango_access.errors import ReadOnlyError, TangoAccessError      # noqa: E402
from tools import readonly_test                                     # noqa: E402


class Motor(Device):
    def init_device(self):
        super().init_device()
        self._position, self._enabled, self._name, self._steps = 1.5, False, "sample", 3
        self._mode, self._table, self._calls = 0, [1.0, 2.0], []
        self.set_state(DevState.STANDBY)
        self.set_status("ready")

    position = attribute(dtype=float, access=AttrWriteType.READ_WRITE, unit="mm", format="%8.4f")
    pressure = attribute(dtype=float, unit="mbar", format="%.2e")
    enabled = attribute(dtype=bool, access=AttrWriteType.READ_WRITE)
    label = attribute(dtype=str, access=AttrWriteType.READ_WRITE)
    steps = attribute(dtype=int, access=AttrWriteType.READ_WRITE)
    lensMode = attribute(dtype="DevEnum", enum_labels=["Spatial", "Angular"], access=AttrWriteType.READ_WRITE)
    table = attribute(dtype=(float,), max_dim_x=16, access=AttrWriteType.READ_WRITE)
    broken = attribute(dtype=float)
    novalue = attribute(dtype=float)
    calls = attribute(dtype=(str,), max_dim_x=64)

    def read_position(self): return self._position
    def write_position(self, v): self._position = v
    def read_pressure(self): return 3.2e-10
    def read_enabled(self): return self._enabled
    def write_enabled(self, v): self._enabled = v
    def read_label(self): return self._name
    def write_label(self, v): self._name = v
    def read_steps(self): return self._steps
    def write_steps(self, v): self._steps = v
    def read_lensMode(self): return self._mode
    def write_lensMode(self, v): self._mode = v
    def read_table(self): return self._table
    def write_table(self, v): self._table = list(v)
    def read_broken(self): raise RuntimeError("hardware not answering")
    def read_novalue(self): return 0.0, 0.0, AttrQuality.ATTR_INVALID
    def read_calls(self): return self._calls or [""]

    @command
    def Open(self):
        self._calls.append("Open")
        self.set_state(DevState.OPEN)

    @command(dtype_in=float, dtype_out=float)
    def Double(self, x):
        self._calls.append("Double")
        return 2 * x

    @command(dtype_in=(float,), dtype_out=float)
    def Sum(self, values):
        self._calls.append("Sum")
        return float(sum(values))

    @command(dtype_in=str, dtype_out=str)
    def Echo(self, text):
        self._calls.append("Echo")
        return text


class LocalBackend(TangoBackend):
    """Same code as the real backend; only the name lookup differs (no database here)."""

    def __init__(self, context):
        super().__init__("127.0.0.1:1", 3000)          # the database address is never used
        self.context = context

    def _resolve(self, device):
        if device.startswith("test/"):
            return self.context.get_device_access(device)
        return "tango://127.0.0.1:1/%s#dbase=no" % device   # nothing listens there

    def device_db_info(self, device):
        if not device.startswith("test/"):
            raise TangoAccessError("NOT_IN_DATABASE", "device %s not defined in the database" % device)
        return {"exported": True, "ds_full_name": "Motor/test", "class_name": "Motor"}


CHECKS = []


def check(name, condition, detail=""):
    CHECKS.append(bool(condition))
    print("%-4s %s%s" % ("ok" if condition else "FAIL", name, "" if condition else "   -> %r" % (detail,)))


def raises(kind, call):
    try:
        call()
    except kind as exc:
        return exc
    except Exception as exc:
        return None if kind is not Exception else exc
    return None


def main():
    logs = tempfile.mkdtemp(prefix="antares_test_logs_")
    gateway_module.ROOT = logs                           # the test must not write into the real logs/
    os.makedirs(os.path.join(logs, "logs"))
    devices = [{"class": Motor, "devices": [{"name": "test/motor/1"}, {"name": "test/motor/2"}]}]
    with MultiDeviceTestContext(devices, process=True) as context:
        backend = LocalBackend(context)
        d = "test/motor/1"

        # ---- a backend without Gateway is read-only -------------------------
        check("backend alone refuses a write", raises(ReadOnlyError, lambda: backend.write_attribute(d, "position", 9)))
        check("backend alone refuses a command", raises(ReadOnlyError, lambda: backend.command(d, "Open")))

        gw = gateway_module.Gateway(backend, read_only=True, allow_unlock=False)

        # ---- reading ---------------------------------------------------------
        state, status = gw.read_state(d)
        check("state", state == "STANDBY" and status == "ready", (state, status))
        p = gw.read_attribute(d, "position")
        check("double: value, unit, format, writable", p["value"] == 1.5 and p["unit"] == "mm" and
              p["format"] == "%8.4f" and p["writable"] is True and p["quality"] == "VALID", p)
        p = gw.read_attribute(d, "PRESSURE")
        check("attribute names are case-insensitive; read-only attribute", abs(p["value"] - 3.2e-10) < 1e-15 and
              p["writable"] is False, p)
        check("bool", gw.read_attribute(d, "enabled")["value"] is False)
        check("string", gw.read_attribute(d, "label")["value"] == "sample")
        p = gw.read_attribute(d, "steps")
        check("integer is a Python int", p["value"] == 3 and type(p["value"]) is int, p)
        p = gw.read_attribute(d, "lensMode")
        check("enum: number and label", p["value"] == 0 and p.get("enum_label") == "Spatial", p)
        p = gw.read_attribute(d, "table")
        check("spectrum is a list", p["value"] == [1.0, 2.0] and p["data_format"] == "SPECTRUM", p)
        p = gw.read_attribute(d, "novalue")
        check("INVALID quality gives no value", p["value"] is None and p["quality"] == "INVALID", p)
        check("attribute list", "position" in gw.list_attributes(d))
        check("command list with input types", ("Open", "DevVoid") in gw.list_commands(d) and
              ("Double", "DevDouble") in gw.list_commands(d), gw.list_commands(d))
        check("ping", backend.ping(d) >= 0)
        infos = backend.attribute_infos(d)
        check("attribute infos", infos["position"]["writable"] and not infos["pressure"]["writable"] and
              infos["steps"]["type"].startswith("DevLong"), infos["steps"])

        # ---- errors ----------------------------------------------------------
        exc = raises(Exception, lambda: gw.read_attribute(d, "doesnotexist"))
        check("missing attribute -> ATTRIBUTE_NOT_FOUND", exc and errors.describe(exc)[0] == "ATTRIBUTE_NOT_FOUND",
              exc and errors.describe(exc))
        exc = raises(Exception, lambda: gw.read_attribute(d, "broken"))
        check("device-side error -> READ_FAILED", exc and errors.describe(exc)[0] == "READ_FAILED",
              exc and errors.describe(exc))
        exc = raises(Exception, lambda: gw.read_state("i12-m-cx1/ex/absent"))
        check("unreachable device is a connection error", exc and errors.is_connection_error(exc),
              exc and errors.describe(exc))
        failing = {(r["device"], r["what"]) for r in gw.read_errors()}
        check("failed reads are remembered", (d, "attribute broken") in failing and
              ("i12-m-cx1/ex/absent", "State") in failing, failing)
        raises(Exception, lambda: gw.read_attribute(d, "broken"))
        with open(os.path.join(logs, "logs", "tango_read_errors.log"), encoding="utf-8") as fh:
            text = fh.read()
        check("tango_read_errors.log: one line per failing item, not one per attempt",
              text.count("test/motor/1 attribute broken |") == 1 and "ATTRIBUTE_NOT_FOUND" in text, text)

        # ---- read-only: nothing reaches the device ---------------------------
        check("gateway refuses a write", raises(ReadOnlyError, lambda: gw.write_attribute(d, "position", 7.0)))
        check("gateway refuses a command", raises(ReadOnlyError, lambda: gw.command(d, "Open")))
        check("gateway cannot be unlocked when allow_unlock is false", raises(ReadOnlyError, lambda: gw.set_read_only(False)))
        check("device untouched", gw.read_attribute(d, "position")["value"] == 1.5 and gw.read_state(d)[0] == "STANDBY"
              and gw.read_attribute(d, "calls")["value"] in ([""], []))
        check("counters: nothing sent", backend.stats["commands_sent"] == 0 and backend.stats["writes_sent"] == 0,
              backend.stats)

        # ---- the read-only test tool on real Tango devices -------------------
        item = {"device": d, "module": "test",
                "attrs": {"position": {"name": "position", "write": True, "used_by": {"t"}},
                          "pressure": {"name": "pressure", "write": True, "used_by": {"t"}},     # not writable
                          "posittion": {"name": "posittion", "write": False, "used_by": {"t"}},  # misspelt
                          "broken": {"name": "broken", "write": False, "used_by": {"t"}},
                          "novalue": {"name": "novalue", "write": False, "used_by": {"t"}}},
                "commands": {"open": {"name": "Open", "argument": False, "used_by": {"t"}},
                             "close": {"name": "Close", "argument": False, "used_by": {"t"}},      # missing
                             "double": {"name": "Double", "argument": False, "used_by": {"t"}}}}   # needs an argument
        result = readonly_test.test_device(gw, item, all_attributes=True)
        found = {(p["category"], p["what"]) for p in result["problems"]}
        wanted = {("NOT_WRITABLE", "attribute pressure"), ("ATTRIBUTE_NOT_FOUND", "attribute posittion"),
                  ("READ_FAILED", "attribute broken"), ("INVALID_QUALITY", "attribute novalue"),
                  ("COMMAND_NOT_FOUND", "command Close"), ("ARGUMENT_MISMATCH", "command Double")}
        check("read-only test finds every planted problem", wanted <= found, wanted - found)
        similar = [p.get("similar") for p in result["problems"] if p["what"] == "attribute posittion"][0]
        check("read-only test suggests the right spelling", similar and similar[0] == "position", similar)
        absent = readonly_test.test_device(gw, {"device": "i12-m-cx1/ex/absent", "module": "", "attrs": {}, "commands": {}})
        check("read-only test reports a device missing from the database",
              [p["category"] for p in absent["problems"]] == ["NOT_IN_DATABASE"], absent["problems"])
        check("read-only test sent nothing", backend.stats["commands_sent"] == 0 and backend.stats["writes_sent"] == 0 and
              gw.read_state(d)[0] == "STANDBY")
        check("lock self-check", readonly_test.lock_self_check(gw, d) == {"gateway": "refused", "backend": "refused"})

        # ---- unlocked: writing and commands ----------------------------------
        gw2 = gateway_module.Gateway(backend, read_only=True, allow_unlock=True)
        gw2.set_read_only(False)
        d2 = "test/motor/2"
        gw2.write_attribute(d2, "position", "12.25")                    # text from an input box
        check("write double from text", gw2.read_attribute(d2, "position")["value"] == 12.25)
        check("w_value follows", gw2.read_attribute(d2, "position")["w_value"] == 12.25)
        gw2.write_attribute(d2, "steps", 7.0)                           # the interface gives floats
        check("write integer from float", gw2.read_attribute(d2, "steps")["value"] == 7)
        check("integer refuses 7.5", raises(TangoAccessError, lambda: gw2.write_attribute(d2, "steps", 7.5)))
        gw2.write_attribute(d2, "enabled", "true")
        check("write bool from text", gw2.read_attribute(d2, "enabled")["value"] is True)
        gw2.write_attribute(d2, "label", "Au(111)")
        check("write string", gw2.read_attribute(d2, "label")["value"] == "Au(111)")
        gw2.write_attribute(d2, "lensMode", "Angular")
        check("write enum by label", gw2.read_attribute(d2, "lensMode")["value"] == 1)
        gw2.write_attribute(d2, "table", "1, 2.5, 4")
        check("write spectrum from text", gw2.read_attribute(d2, "table")["value"] == [1.0, 2.5, 4.0])
        exc = raises(TangoAccessError, lambda: gw2.write_attribute(d2, "pressure", 1.0))
        check("write to a read-only attribute is refused before sending", exc and exc.category == "NOT_WRITABLE")
        check("bad number is refused before sending", raises(TangoAccessError, lambda: gw2.write_attribute(d2, "position", "abc")))
        gw2.command(d2, "Open")
        check("command without argument", gw2.read_state(d2)[0] == "OPEN")
        check("command with number (text)", gw2.command(d2, "Double", "2.5") == 5.0)
        check("command with array", gw2.command(d2, "Sum", [1, 2, 3.5]) == 6.5)
        check("command with string", gw2.command(d2, "Echo", "hello") == "hello")
        check("missing argument is refused", raises(TangoAccessError, lambda: gw2.command(d2, "Double")))
        check("unknown command is refused", raises(TangoAccessError, lambda: gw2.command(d2, "Explode")))
        check("the other device was never touched", gw2.read_attribute(d, "position")["value"] == 1.5 and
              gw2.read_state(d)[0] == "STANDBY")
        gw2.set_read_only(True)
        check("locking again stops writes", raises(ReadOnlyError, lambda: gw2.write_attribute(d2, "position", 0.0)) and
              gw2.read_attribute(d2, "position")["value"] == 12.25)
        with open(os.path.join(logs, "logs", "actions.log"), encoding="utf-8") as fh:
            actions = fh.read()
        check("actions.log has REFUSED, SENT, OK and FAILED lines", all(w in actions for w in
              ("REFUSED (read-only) write test/motor/1/position", "SENT write test/motor/2/position",
               "OK write test/motor/2/position", "FAILED write test/motor/2/pressure")), actions[-600:])

    failed = CHECKS.count(False)
    print("\n%s" % ("ALL %d CHECKS PASSED" % len(CHECKS) if not failed else "%d of %d CHECKS FAILED" % (failed, len(CHECKS))))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
