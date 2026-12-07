"""tools/lib/tango_scan.py (the Tango library, 2026-12-07) with a fake database, and tools/lib/tango_lib.py offline.
python -m pytest tests"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "lib"))

import numpy                                                            # noqa: E402

import tango_lib                                                        # noqa: E402
import tango_scan                                                       # noqa: E402


class O(object):
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeDb(object):
    devices = {"i12-m-cx1/ex/pi": ("PIController", "PI/cx1", True),
               "tdl-i12-m/vi/tdl.1": ("TDL", "TDL/1", True),
               "i12-m-c99/ex/off": ("Motor", "Motor/off", False),
               "other/dom/dev": ("X", "X/1", True)}

    def command_inout(self, command, pattern):
        import fnmatch
        return [d for d in self.devices if fnmatch.fnmatch(d, pattern)]

    def get_device_info(self, name):
        cls, server, exported = self.devices[name]
        return O(class_name=cls, ds_full_name=server, exported=exported, pid=1, started_date="", stopped_date="",
                 host="antares-srv12")

    def get_device_property_list(self, name, pattern):
        return ["Axis"] if name.endswith("/pi") else []

    def get_device_property(self, name, props):
        return {"Axis": ["X", "Y", "Z"]}

    def get_class_property_list(self, cls):
        return []

    def get_class_property(self, cls, props):
        return {}

    def get_server_info(self, server):
        return O(host="antares-srv12", mode=1, level=2)


class FakeProxy(object):
    attrs = {"i12-m-cx1/ex/pi": {"X": 150.0, "Y": 150.0, "image": numpy.arange(400.0).reshape(20, 20)},
             "tdl-i12-m/vi/tdl.1": {"current": 0.0, "broken": None}}
    cmds = {"tdl-i12-m/vi/tdl.1": ["Open", "Close"], "i12-m-cx1/ex/pi": ["Stop"]}

    def __init__(self, name):
        self.name = name

    def set_timeout_millis(self, ms):
        pass

    def state(self):
        return "DISABLE" if "tdl" in self.name else "ON"

    def status(self):
        return "fine"

    def get_attribute_list(self):
        return list(self.attrs.get(self.name, {}))

    def get_attribute_config(self, attr):
        if attr == "broken":                    # a unit in Latin-1 (srv12 2026-12-07): only this one is lost
            raise UnicodeDecodeError("utf-8", b"\xb0", 0, 1, "invalid start byte")
        return [c for c in self.attribute_list_query() if c.name == attr][0]

    def attribute_list_query(self):
        return [O(name=a, data_type="DevDouble", data_format="SCALAR", writable="READ_WRITE", unit="um",
                  label=a, description="", min_value="0", max_value="300", display_unit="", format="%6.2f",
                  max_dim_x=1, max_dim_y=0) for a in self.attrs.get(self.name, {})]

    def read_attribute(self, attr):
        if self.name.startswith("tango/admin/"):
            return O(value={"StoppedServers": ["Motor/off"]}.get(attr, ["PI/cx1"]), quality="VALID", w_value=None)
        value = self.attrs[self.name][attr]
        if value is None:
            raise RuntimeError("DevFailed[ desc = the hardware does not answer ]")
        return O(value=value, quality="ATTR_VALID", w_value=value)

    def command_list_query(self):
        return [O(cmd_name=c, in_type="DevVoid", in_type_desc="", out_type="DevVoid", out_type_desc="")
                for c in self.cmds.get(self.name, [])]


def test_scan_and_lookups(tmp_path):
    lib = tango_scan.scan(FakeDb(), FakeProxy, log=lambda *_: None)
    assert set(lib["devices"]) == {"i12-m-cx1/ex/pi", "tdl-i12-m/vi/tdl.1", "i12-m-c99/ex/off"}
    pi = lib["devices"]["i12-m-cx1/ex/pi"]
    assert pi["properties"] == {"Axis": ["X", "Y", "Z"]} and pi["attributes"]["X"]["value"] == 150.0
    assert pi["attributes"]["image"]["value"]["shape"] == [20, 20] and pi["attributes"]["image"]["value"]["max"] == 399
    tdl = lib["devices"]["tdl-i12-m/vi/tdl.1"]
    assert tdl["state"] == "DISABLE" and "hardware does not answer" in tdl["attributes"]["broken"]["error"]
    assert "config_error" in tdl["attributes"]["broken"] and tdl["attributes"]["current"]["unit"] == "um"
    assert "attributes" not in lib["devices"]["i12-m-c99/ex/off"]              # not exported: database only
    assert lib["starters"]["antares-srv12"]["StoppedServers"] == ["Motor/off"]
    path = str(tmp_path / "tango_lib_srv12_2026-12-07_120000.json.gz")
    tango_lib.save(lib, path)
    back = tango_lib.load(path)
    assert tango_lib.attribute(back, "I12-M-CX1/EX/PI", "x")["unit"] == "um"
    assert tango_lib.command(back, "tdl-i12-m/vi/tdl.1", "open") is not None
    assert any("current" in line for line in tango_lib.find(back, "current"))
    assert any("STOPPED" in line for line in tango_lib.summary(back))
    assert tango_lib.newest([path]) == path


def test_check_configs(tmp_path):
    lib = tango_scan.scan(FakeDb(), FakeProxy, log=lambda *_: None)
    lib["meta"]["file"] = "x.json.gz"
    config = {"beam_loss": {"verified": False, "front_end": {"device": "tdl-i12-m/vi/tdl.1", "open_command": "Open",
                                                             "current_attribute": "current"}},
              "motors": {"axes": {"PI X": {"device": "i12-m-cx1/ex/pi", "attribute": "X"},
                                  "PI W": {"device": "i12-m-cx1/ex/pi", "attribute": "W"}}},
              "gone": {"device": "i12-m-c77/ex/none", "attribute": "position"},
              "exclude": [{"pattern": "i12-m-c66/ex/left_out"}]}
    (tmp_path / "acquisition.json").write_text(json.dumps(config))
    text = "\n".join(tango_lib.check(lib, str(tmp_path)))
    assert "NOT VERIFIED section: beam_loss" in text
    assert "ok command tdl-i12-m/vi/tdl.1 Open" in text and "ok attribute tdl-i12-m/vi/tdl.1/current" in text
    assert "MISSING attribute i12-m-cx1/ex/pi/W" in text and "ok attribute i12-m-cx1/ex/pi/X" in text
    assert "MISSING device i12-m-c77/ex/none" in text and "2 missing" in text.splitlines()[0]
    assert "left_out" not in text
