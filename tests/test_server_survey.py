"""tools/lib/server_survey.py (the double-click tools/archive/test_servers.sh, 2026-12-16) on a fake Tango built from the srv12
Tango library of 2026-12-07: hosts and what runs there, the Starters, the backup (full, private) and the masked copy,
the offline --show. python -m pytest tests"""
import gzip
import json
import os
import stat
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "lib"))

import server_survey                                                     # noqa: E402

SNAPSHOT = os.path.join(REPO, "programs", "python_control", "data", "tango_lib",
                        "tango_lib_all_srv12_2026-12-07_160019.json.gz")


class FakeTango(object):
    def __init__(self):
        with gzip.open(SNAPSHOT) as fh:
            lib = json.load(fh)
        self.writes = []
        servers, devices, starters = lib["servers"], lib["devices"], lib["starters"]
        fake = self

        class Info(object):
            def __init__(self, name):
                self.ds_full_name, self.host = devices[name]["server"], devices[name]["host"]

        class Database(object):
            def get_host_list(self, pattern):
                return sorted({s["host"] for s in servers.values() if s.get("host")})

            def get_host_server_list(self, host):
                return sorted(n for n, s in servers.items() if s.get("host") == host)

            def get_server_class_list(self, server):
                return ["DServer"] + sorted({devices[d]["class"] for d in servers[server]["devices"] if d in devices})

            def get_device_exported_for_class(self, klass):
                return [n for n, d in devices.items() if d.get("class") == klass]

            def get_server_list(self, pattern):
                return sorted(n for n in servers if n.startswith(pattern.rstrip("*")))

            def get_device_class_list(self, server):
                return [x for d in servers[server]["devices"] if d in devices for x in (d, devices[d]["class"])]

            def get_device_name(self, server, klass):
                return []

            def get_device_property_list(self, name, pattern):
                return list(devices[name].get("properties", {}))

            def get_device_property(self, name, keys):
                return {k: devices[name]["properties"][k] for k in keys}

            def get_device_info(self, name):
                return Info(name)

            def get_class_property_list(self, klass):
                return list(lib["classes"][klass]["properties"])

            def get_class_property(self, klass, keys):
                return {k: lib["classes"][klass]["properties"][k] for k in keys}

            def get_object_property_list(self, obj, pattern):
                return ["PhoneBook"]

            def get_property(self, obj, keys):
                return {"PhoneBook": ["%DING:ding.test@example.org"]}

            def __getattr__(self, name):                # put_property, delete_property...: recorded, never expected
                return lambda *a, **k: fake.writes.append(name)

        class DeviceProxy(object):
            def __init__(self, name):
                self.host = name.split("/")[-1]
                if self.host not in starters:
                    raise RuntimeError("device %s not defined in the database" % name)

            def set_timeout_millis(self, ms):
                pass

            def state(self):
                return "ON" if starters[self.host].get("HostState") == 0 else "UNKNOWN"

            def read_attribute(self, name):
                value = starters[self.host].get(name)
                if value is None:
                    raise RuntimeError(starters[self.host].get(name + "_error", "not read"))
                return type("A", (), {"value": value})()

        self.Database, self.DeviceProxy = Database, DeviceProxy


def test_survey_backup_and_masked_copy(tmp_path, monkeypatch, capsys):
    fake = FakeTango()
    monkeypatch.setitem(sys.modules, "tango", fake)
    monkeypatch.setattr(server_survey, "BACKUPS", str(tmp_path / "backups"))
    monkeypatch.setattr(server_survey, "run", lambda args, timeout=10: (0, "Linux 3.10\n up 3 days, load 0.1"))
    monkeypatch.setattr(server_survey, "port_open", lambda host, port, timeout=2.0: host == "srv10")
    assert server_survey.main(["--reports", str(tmp_path / "reports"), "--no-ssh"]) == 0
    out = capsys.readouterr().out
    assert "--- srv10" in out and "PyAlarm" in out and "--- srv7" in out and "--- srv11" in out
    assert "6 PyAlarm devices" in out and fake.writes == []
    backups = sorted(os.listdir(tmp_path / "backups"))
    full = [b for b in backups if b.startswith("server_survey_")][0]
    alarms = [b for b in backups if b.startswith("alarm_config_")][0]
    assert stat.S_IMODE(os.stat(tmp_path / "backups" / full).st_mode) == 0o600
    with open(tmp_path / "backups" / alarms) as fh:
        config = json.load(fh)
    assert config["panic"]["PhoneBook"] == ["%DING:ding.test@example.org"]              # full in the backup
    assert any("BeamLine_Pressure_Control" in "".join(p.get("AlarmList", [])) for p in config["devices"].values())
    public = list((tmp_path / "reports").glob("server_survey_*.json.gz"))[0]
    text = gzip.open(public, "rt").read()
    assert "ding.test@" not in text and "d***@example.org" in text and "x.x.x.x" in text  # masked for upload
    assert not server_survey.IP.search(out) and "ding.test@" not in out
    assert server_survey.show(str(public), "srv10") == 0
    assert "PyAlarm/PressureControl" in capsys.readouterr().out


def test_without_pytango_it_says_so(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "tango", None)
    assert server_survey.main(["--no-ssh"]) == 0
    assert "PyTango is not available" in capsys.readouterr().out


def test_remote_output_is_read():
    text = "Linux 3.10.0\n 10:00 up 3 days\nMem: 31 5\n/dev/x 100G 50G 50G 50% /home\ntool java /usr/bin/java\n" \
           "tool git /usr/bin/git\nenv /home/x/miniforge3/envs/antares"
    out = server_survey.parse_remote(text)
    assert out["tools"] == {"java": "/usr/bin/java", "git": "/usr/bin/git"} and len(out["system"]) == 4
    assert out["envs"] == ["/home/x/miniforge3/envs/antares"]
