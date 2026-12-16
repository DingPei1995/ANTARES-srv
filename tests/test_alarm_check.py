"""tools/alarm_check.py (the double-click tools/test_alarms.sh, 2026-12-16) on a fake Tango built from the srv12
Tango library snapshot of 2026-12-07: what is read, what is found, the one test email, the masking.
python -m pytest tests"""
import gzip
import json
import math
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))             # once the test is done and archived

import alarm_check                                                       # noqa: E402

SNAPSHOT = os.path.join(REPO, "programs", "python_control", "data", "tango_lib",
                        "tango_lib_all_srv12_2026-12-07_160019.json.gz")
BOOK = ["%DING:ding.test@example.org", "%STEPHANE:s.test@example.org", "%TEAM:%DING,%STEPHANE"]


class Attr(object):
    def __init__(self, value):
        self.value = value


class Info(object):
    ds_full_name, host = "PyAlarm/PressureControl", "srv10"


class FakeTango(object):
    """tango.Database / tango.DeviceProxy over the snapshot; records the commands sent."""

    def __init__(self, sendmail_desc="Arguments: [message, receivers]"):
        with gzip.open(SNAPSHOT) as fh:
            snapshot = json.load(fh)
        self.devices = {n: d for n, d in snapshot["devices"].items() if d.get("class") == "PyAlarm"}
        self.klass = snapshot["classes"]["PyAlarm"]["properties"]
        self.values = {"i12-m-cx1/vi/jpen.2/pressure": 1.3e-7, "i12-m-cx1/vi/jaull.4/pressure": float("nan"),
                       "i12-m-c02/op/lt19/level": 40.0}
        self.sent, self.sendmail_desc, self.emails = [], sendmail_desc, []
        fake = self

        class Database(object):
            def get_device_exported_for_class(self, name):
                return list(fake.devices)

            def get_class_property(self, name, keys):
                return {k: fake.klass.get(k, []) for k in keys}

            def get_property(self, obj, keys):
                return {"PhoneBook": BOOK}

            def get_device_info(self, name):
                return Info()

        class DeviceProxy(object):
            def __init__(self, name):
                self.name = name
                self.dev = next((d for n, d in fake.devices.items() if n.lower() == name.lower()), None)

            def ping(self):
                return 100

            def set_timeout_millis(self, ms):
                pass

            def state(self):
                return self.dev["state"]

            def status(self):
                return self.dev["status"]

            def get_property(self, keys):
                return {k: self.dev["properties"].get(k, []) for k in keys}

            def read_attribute(self, name):
                if self.dev is None:                    # an attribute of a formula
                    key = "%s/%s" % (self.name, name)
                    if key not in fake.values:
                        if "tangotest" in key:
                            return Attr(1.0)
                        return Attr(1e-9)
                    return Attr(fake.values[key])
                if name == "PhoneBook":
                    return Attr(BOOK)
                if name == "SentEmails":
                    return Attr(list(fake.emails))
                if name in ("ActiveAlarms", "FailedAlarms", "DisabledAlarms", "AcknowledgedAlarms", "LastAlarm"):
                    return Attr([])
                return Attr(False)

            def command_query(self, name):
                return type("Cmd", (), {"in_type_desc": fake.sendmail_desc})()

            def command_inout(self, name, argin=None):
                fake.sent.append((self.name, name, argin))
                if name == "SendMail":
                    fake.emails.append(["now", argin[-1]])
                    return True
                return "evaluated"

        self.Database, self.DeviceProxy = Database, DeviceProxy


def test_read_only_part_sends_no_command_but_evaluate(capsys):
    fake = FakeTango()
    names, book, findings = alarm_check.check(fake, "%DING")
    out = capsys.readouterr().out
    assert len(names) == 6 and alarm_check.resolve("%DING", book) == "ding.test@example.org"
    assert {c[1] for c in fake.sent} == {"EvaluateFormula"}
    assert "jaull.4/pressure" in out and "NaN: a comparison with it is always false" in out
    assert any("has no alarm defined" in f and "mainchpressure" in f.lower() for f in findings)
    assert any("'Thrue'" in f for f in findings)
    assert "ding.test@" not in out and "d***@example.org" in out           # addresses masked
    assert "x.x.x.x" in out and not alarm_check.IP.search(out.replace("x.x.x.x", ""))


class FakeSMTP(object):
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def sendmail(self, sender, to, message):
        FakeSMTP.sent.append((sender, to, message))
        return {}

    def quit(self):
        pass


def test_test_email_to_ding_by_two_paths(capsys, monkeypatch):
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent = []
    fake = FakeTango(sendmail_desc="message,subject,receivers")
    names, book, _ = alarm_check.check(fake, "%DING")
    result = alarm_check.send(fake, names, book, "%DING")
    mails = [c for c in fake.sent if c[1] == "SendMail"]
    assert len(mails) == 1 and mails[0][0].lower() == alarm_check.TEST_DEVICE
    message, subject, receivers = mails[0][2]                  # PyAlarm's order: message, subject, receivers
    assert subject.startswith("ANTARES alarm test A") and "path A" in message and receivers == "ding.test@example.org"
    assert len(FakeSMTP.sent) == 1 and FakeSMTP.sent[0][1] == ["ding.test@example.org"]
    assert FakeSMTP.sent[0][0].endswith("@synchrotron-soleil.fr") and "ANTARES alarm test B" in FakeSMTP.sent[0][2]
    assert result["B"] == "ACCEPTED by the mail server" and "answer" in result["A"]
    assert "ding.test@" not in capsys.readouterr().out


def test_sendmail_argument_is_message_subject_receivers():
    assert alarm_check.sendmail_argin("S", "T", "a@b.c") == ["T", "S", "a@b.c"]


def test_unknown_receiver_sends_nothing():
    fake = FakeTango()
    names, book, findings = alarm_check.check(fake, "%NOBODY")
    assert any("not in the PhoneBook" in f for f in findings)
    assert alarm_check.send(fake, names, book, "%NOBODY") == {"A": "not sent", "B": "not sent"}
    assert not [c for c in fake.sent if c[1] == "SendMail"]


def test_aliases_of_aliases_and_masking():
    book = alarm_check.phonebook(BOOK)
    assert alarm_check.resolve("%team", book) == "ding.test@example.org,s.test@example.org"
    assert alarm_check.mask("to jose.x@synchrotron-soleil.fr via 10.1.2.3") == "to j***@synchrotron-soleil.fr via x.x.x.x"
    assert math.isnan(alarm_check.value_of(FakeTango(), "i12-m-cx1/vi/jaull.4/pressure")[0])


def test_why_the_same_email_comes_several_times(capsys):
    """PRESSURECONTROL (AlarmThreshold 1, PollingPeriod 10, AlertOnRecovery True, no cap): one reading sends an
    ALARM, every return below the limit a RECOVERED; the proposal is printed, nothing written."""
    fake = FakeTango()
    _, _, findings = alarm_check.check(fake, "%DING")
    out = capsys.readouterr().out
    pressure = [f for f in findings if "PRESSURECONTROL" in f.upper()]
    assert any("AlarmThreshold 1" in f for f in pressure) and any("RECOVERED email at every return" in f
                                                                  for f in pressure)
    assert any("MaxMessagesPerAlarm 0" in f for f in pressure)
    assert not any("MAINCHPRESSURE" in f.upper() and "AlarmThreshold" in f for f in findings)   # no alarm there
    assert "ALARM after 1 poll(s) in a row = 10 s" in out
    assert {c[1] for c in fake.sent} == {"EvaluateFormula"}


def test_proposed_settings_stop_the_bursts():
    lines, problems = alarm_check.email_behaviour(dict(alarm_check.DEFAULTS, PollingPeriod="10",
                                                       AlertOnRecovery="True", **alarm_check.PROPOSED))
    assert not problems and "30 s over the limit" in lines[0] and "3 messages per alarm" in lines[-1]
    lines, problems = alarm_check.email_behaviour({"PollingPeriod": "10", "AlarmThreshold": "1",
                                                   "AlertOnRecovery": "True"})
    assert len(problems) == 3
