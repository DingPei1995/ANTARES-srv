"""tools/heason_check.py (the double-click tools/test_heason.sh, 2026-12-16) on a fake Tango built from the srv12
Tango library of 2026-12-07: the HEASON anticollision read (OFF then, its limits 0 / 0, its positions not the motors'),
the 11 axes side by side with Python Control's limits; nothing written. python -m pytest tests"""
import gzip
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))             # once the test is done and archived

import heason_check                                                      # noqa: E402

SNAPSHOT = os.path.join(REPO, "programs", "python_control", "data", "tango_lib",
                        "tango_lib_all_srv12_2026-12-07_160019.json.gz")


class FakeTango(object):
    def __init__(self):
        with gzip.open(SNAPSHOT) as fh:
            devices = {k.lower(): v for k, v in json.load(fh)["devices"].items()}
        self.writes = []
        fake = self

        class Conf(object):
            def __init__(self, c):
                self.min_value, self.max_value = c.get("min_value", "Not specified"), c.get("max_value", "Not specified")

        class DeviceProxy(object):
            def __init__(self, name):
                self.dev = devices[name.lower()]

            def state(self):
                return self.dev.get("state")

            def status(self):
                return self.dev.get("status", "")

            def read_attribute(self, name):
                value = self.dev["attributes"][name]["value"]
                return type("A", (), {"value": value})()

            def get_attribute_config(self, name):
                return Conf(self.dev["attributes"][name])

            def write_attribute(self, *a):
                fake.writes.append(a)

            def command_inout(self, *a):
                fake.writes.append(a)

        self.DeviceProxy = DeviceProxy


def test_heason_read_only(capsys):
    fake = FakeTango()
    assert heason_check.main(fake) == 0
    out = capsys.readouterr().out
    assert fake.writes == []
    assert "anticollision_RUNNING: False" in out and "the HEASON anticollision is OFF" in out
    assert "heason: anticollision OFF" in out
    sn = [l for l in out.splitlines() if l.strip().startswith("SN ")][0]
    assert "64.63" in sn and "-12 .. 65" in sn                       # the motor's position, Python Control's limits
    srz = [l for l in out.splitlines() if l.strip().startswith("SRz ")][0]
    assert "-63.5 .. 47" in srz                                       # the controller's software limits of S-Rz
    assert "SN: the HEASON viewer says 0, the motor 64.63" in out and "SN: HEASON limits 0 / 0" in out
