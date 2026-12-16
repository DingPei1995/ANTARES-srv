# -*- coding: utf-8 -*-
"""
The alarm notifier (runtime/alarm_notifier.py, 2026-12-16), with readings given and the time given:

- it does not start while config/alarm_rules.json is not enabled, and only "active" rules are used;
- one email per category: an episode starts after confirm_polls bad readings in a row, nothing while it lasts (a
  value going back and forth across the limit included), one email if it gets worse, one when back to normal after
  clear_polls, a new problem soon after the end continues the same episode, a daily cap;
- the fixed format: chamber, device, reading (RED / YELLOW, how far from normal), normal (green), English and French;
  plain text with markers for PyAlarm, HTML with colours;
- sending through PyAlarm's SendMail with the PhoneBook's addresses.

    python tests/test_alarm_notifier.py
"""
import copy
import io
import json
import os
import sys
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from runtime import alarm_notifier as an, alarms                       # noqa: E402

CHECKS = []
CONFIG = an.load_config()
OK = {"i12-m-cx1/vi/jpen.2/pressure": 1.8e-9, "i12-m-cx1/vi/pi.2/pressure": 8e-11}
HIGH = dict(OK, **{"i12-m-cx1/vi/jpen.2/pressure": 1.3e-7})
YELLOW = dict(OK, **{"i12-m-cx1/vi/jpen.2/pressure": 2e-8})


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def notifier(rule_ids=("main_chamber_vacuum",), **timing):
    config = copy.deepcopy(CONFIG)
    config["timing"].update(timing)
    rules = [r for r in an.rules_of(config, include_proposed=True) if r.id in rule_ids]
    return an.Notifier(config, rules, {})


def run(n, readings, count, t, step=10.0):
    """n readings from time t; the events, and the time after."""
    events = []
    for _ in range(count):
        events += n.step(readings, t)
        t += step
    return events, t


def main():
    out = io.StringIO()
    with redirect_stdout(out):
        code = an.main([])
    check("not enabled: nothing starts, it says so (and imports no Tango)",
          code == 0 and "NOT enabled" in out.getvalue() and not CONFIG["enabled"], out.getvalue())
    check("every rule is 'proposed': none is used even once enabled, until decided",
          an.rules_of(CONFIG) == [] and len(an.rules_of(CONFIG, include_proposed=True)) == 7)

    n, t = notifier(), 1.8e9
    events, t = run(n, HIGH, 2, t)
    check("two bad readings: no email yet (confirm_polls 3)", events == [])
    events, t = run(n, HIGH, 1, t)
    check("the third: ONE email, red", len(events) == 1 and events[0]["kind"] == "start"
          and events[0]["levels"]["i12-m-cx1/vi/jpen.2/pressure"] == "alarm", events)
    quiet = []
    for _ in range(20):                                  # back and forth across the limit for ~7 min
        e1, t = run(n, OK, 1, t)
        e2, t = run(n, HIGH, 1, t)
        quiet += e1 + e2
    more, t = run(n, HIGH, 100, t)
    check("while it lasts, back and forth across the limit included: no more email", quiet + more == [], quiet + more)
    events, t = run(n, OK, 30, t)
    check("30 readings back to normal (5 min): ONE 'back to normal' email",
          [e["kind"] for e in events] == ["recovered"] and events[0]["episode"]["crossings"] >= 20, events)
    text = an.text_of(events, OK)
    check("its text: how long, the worst reading, how many returns were not sent",
          "Back to normal after" in text and "1.3e-07 mbar" in text and "were not sent" in text, text[:600])
    events, t = run(n, HIGH, 3, t)
    check("a new problem within 30 min of the end: the same episode, no email", events == [], events)
    events, t = run(n, OK, 30, t)
    t += 31 * 60
    events, t = run(n, HIGH, 3, t)
    check("after 30 min: a new episode, one email", [e["kind"] for e in events] == ["start"], events)

    n, t = notifier(), 1.8e9
    events, t = run(n, YELLOW, 3, t)
    check("yellow (above the warning, below the alarm): one email, 'WARNING'",
          len(events) == 1 and an._heading(events[0], "en") == "WARNING"
          and an._heading(events[0], "fr") == "AVERTISSEMENT", events)
    events, t = run(n, HIGH, 3, t)
    check("then red: ONE 'worse' email", [e["kind"] for e in events] == ["worse"], events)
    events, t = run(n, HIGH, 50, t)
    check("still red: nothing more", events == [])

    n, t = notifier(max_emails_per_day_per_rule=2, reopen_within_min=0, clear_polls=1), 1.8e9
    sent = []
    for _ in range(10):
        e1, t = run(n, HIGH, 3, t)
        e2, t = run(n, OK, 1, t)
        sent += e1 + e2
    check("a daily cap per rule (here 2), the last email says so",
          len(sent) == 2 and sent[-1]["cap_reached"], [e["kind"] for e in sent])
    events, t = run(n, HIGH, 3, t + 86400)
    check("the next day: emails again", len(events) == 1, events)

    n, t = notifier(("main_chamber_vacuum", "chamber_pumps_state")), 1.8e9
    readings = dict(HIGH, **{"i12-m-cx1/vi/pi.2": "FAULT", "i12-m-cx1/vi/ptur.2": "ON", "i12-m-cx1/vi/ptur.3": "OFF"})
    events, t = run(n, readings, 3, t)
    check("two rules in the same reading: one event each (one email)", len(events) == 2, events)
    state = [e for e in events if e["rule"].id == "chamber_pumps_state"][0]
    check("a state rule: FAULT is red, OFF yellow", state["levels"]["i12-m-cx1/vi/pi.2"] == "alarm"
          and state["levels"]["i12-m-cx1/vi/ptur.3"] == "warning", state["levels"])
    text, page = an.text_of(events, readings), an.html_of(events, readings)
    check("plain text, one field per line (PyAlarm: no colours, proportional font): chamber, device, the reading "
          "marked RED with how far from normal, the normal",
          "  [RED]\n    Chamber: CX1 main chamber\n    Device: Penning gauge of the main chamber [jpen.2]\n"
          "    Reading now: *** 1.3e-07 mbar ***   (x26 the normal)\n    Normal: below 5.0e-09 mbar" in text, text)
    check("French too: ROUGE, Enceinte : chambre principale, la normale",
          "  [ROUGE]\n    Enceinte : CX1 chambre principale\n    Appareil : Jauge Penning de la chambre principale "
          "[jpen.2]" in text and "(x26 la normale)" in text and "  Limites : avertissement" in text, text)
    check("HTML: the reading bold red on pink, the normal bold green, yellow for OFF",
          '<b style="color:#b00020">1.3e-07 mbar</b>' in page and "color:#1e7e34;font-weight:bold" in page
          and '<b style="color:#8a5a00">state OFF</b>' in page and "Enceinte" in page, page[:400])
    check("plain text for PyAlarm 7: ascii once sent", alarms.ascii_text(text).isascii())
    subject = an.subject_of(events, readings, alarms.Namer())
    check("subject: [ANTARES] RED | the rule in English / French | where and what",
          subject.startswith("[ANTARES] RED | ") and "Vide de la chambre principale" in subject
          and "1.3e-07 mbar" in subject and subject.endswith("(+1)"), subject)

    n, t = notifier(("beamline_vacuum",)), 1.8e9
    readings = {k: 1e-9 for k in n.rules[0].keys}
    readings["i12-m-cx0/vi/pi.2/pressure"] = float("nan")
    events, t = run(n, readings, 3, t)
    check("a gauge without value (NaN): yellow 'no value', the others summed up as normal",
          len(events) == 1 and events[0]["levels"]["i12-m-cx0/vi/pi.2/pressure"] == "no_value"
          and "no value (NaN)" in an.text_of(events, readings) and "all normal" in an.text_of(events, readings))
    n, t = notifier(("turbo_backing",)), 1.8e9
    events, t = run(n, {"i12-m-cx1/vi/jaull.2/pressure": "ERROR gone", "i12-m-cx1/vi/jaull.3/pressure": 1e-3}, 5, t)
    check("no_value 'ignore': an unreadable gauge raises nothing", events == [])

    class FakeTango(object):
        sent = []

        class Database(object):
            def get_device_exported_for_class(self, name):
                return []

            def get_device_exported(self, pattern):
                return []

            def get_property(self, obj, keys):
                return {"PhoneBook": ["%STEPHANE:s@x.org", "%PAVEL:p@x.org", "%JOSE:j@x.org", "%DING:d@x.org"]}

        class DeviceProxy(object):
            def __init__(self, name):
                self.name = name

            def command_inout(self, command, argin):
                FakeTango.sent.append((self.name, command, argin))
                return "FAILED"

    done = an.send(CONFIG, "[ANTARES] RED | Vide élevé", "Lecture : élevée", "<b>x</b>", FakeTango())
    mail = FakeTango.sent[0]
    check("sending: PyAlarm SendMail [message, subject, receiver], ONE EMAIL PER RECEIVER (PyAlarm's 'To' shows "
          "only the first), ascii",
          [m[2][2] for m in FakeTango.sent] == ["s@x.org", "p@x.org", "j@x.org", "d@x.org"]
          and all(m[1] == "SendMail" and m[2][:2] == mail[2][:2] for m in FakeTango.sent)
          and mail[2][1].isascii() and mail[2][0].endswith("Lecture : elevee") and "4 address" in done,
          (FakeTango.sent, done))
    check("each email starts with all the receivers (the aliases)",
          mail[2][0].startswith("Sent to / Envoye a : %STEPHANE, %PAVEL, %JOSE, %DING\n"), mail[2][0][:120])
    import tempfile
    folder = tempfile.mkdtemp(prefix="antares_sendmail_")
    program = os.path.join(folder, "sendmail")
    with open(program, "w") as fh:                       # a stand-in for /usr/sbin/sendmail: keeps what it gets
        fh.write("#!/bin/sh\necho \"$@\" > %s/args\ncat > %s/mail\n" % (folder, folder))
    os.chmod(program, 0o755)
    config = dict(CONFIG, send=dict(CONFIG["send"], method="sendmail", sendmail=program, receivers="%DING"))
    done = an.send(config, "[ANTARES] RED | Vide", "texte", "<b style=\"color:#b00020\">1.3e-07 mbar</b>",
                   FakeTango())
    with open(os.path.join(folder, "mail"), encoding="utf-8") as fh:
        mail = fh.read()
    with open(os.path.join(folder, "args")) as fh:
        args = fh.read()
    check("sending with this computer's mail program: an HTML email (with its plain text), to %DING only",
          "handed to" in done and "text/html" in mail and "text/plain" in mail and args.strip().endswith("-- d@x.org"),
          (done, args, mail[:300]))
    path = os.path.join(os.path.dirname(an.RULES_FILE), "alarm_rules.json")
    with open(path, encoding="utf-8") as fh:
        content = json.load(fh)
    check("every rule has English and French titles and questions, numbers in the standard format",
          all(r["title"].get("en") and r["title"].get("fr") and r["question"].get("fr") for r in content["rules"]))
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
