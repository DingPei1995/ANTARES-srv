"""Server test (2026-12-16): the beamline's alarm system (PANIC / PyAlarm), and ONE test email to %DING.
Run by tools/archive/test_alarms.sh (done on srv12 2026-12-16 13:14, archived).

The alarm emails (e.g. "TAG: BeamLine_Pressure_Control ... Alarm receivers are: %STEPHANE,%PAVEL,%JOSE,%DING") are
sent by Tango devices of class PyAlarm (I12-M/CA/ALARM.*, device servers PyAlarm/* on srv10), not by COOX and not by
Python Control. Each device evaluates its formulas every PollingPeriod seconds; an alarm true for AlarmThreshold
cycles is sent to its receivers (%NAME = an entry of the PhoneBook) by the MailMethod of the class (smtp:<host>:25,
from FromAddress). All of it is configuration in the Tango database (device and class properties): it can be
edited with Jive or the PANIC GUI, then Init of the device.

1. READ ONLY: every PyAlarm device of the beamline: state, status, its alarms (formula, receivers, severity,
   description), the settings (PollingPeriod, AlarmThreshold, AlertOnRecovery...), active / failed / disabled
   alarms, the last emails sent; the class's mail settings; the PhoneBook (addresses masked); every attribute of
   every formula read now (a value that is NaN or cannot be read makes a comparison false: that alarm cannot fire);
   the formula evaluated by the device itself (EvaluateFormula: evaluates, changes nothing).
2. Only with --send yes (the box of test_alarms.sh): ONE email to the receiver (%DING) through the PyAlarm command
   SendMail of the test device (ALARM.1, the one with the TangoTest alarms), the same path as a real alarm: device on
   srv10 -> SMTP -> inbox. No alarm, property or receiver is changed. Then SentEmails is read again.
3. Why the same email comes several times in a few minutes (owner, 2026-12-16): each device's cycle settings with
   PyAlarm's defaults, what they send per alarm (email_behaviour), how often each alarm fired (PastAlarms), the
   emails per address; and the settings PROPOSED against it (printed, never written).

The report goes to the public repository: email addresses and IP addresses are masked.
"""
import argparse
import math
import re
import socket
import time

ATTRIBUTE = re.compile(r"\b[\w.\-]+/[\w.\-]+/[\w.\-]+/[\w.\-]+\b")
EMAIL = re.compile(r"\b([\w.+\-])[\w.+\-]*@([\w\-]+(?:\.[\w\-]+)+)\b")
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
PATTERN = "i12-m/ca/alarm*"
TEST_DEVICE = "i12-m/ca/alarm.1-antares-60"        # the test alarms on tango/tangotest/* (TP_EX2, TP_EX3)
SETTINGS = ("PollingPeriod", "AlarmThreshold", "AlertOnRecovery", "Reminder", "AutoReset", "RethrowAttribute",
            "Enabled", "StartupDelay", "EvalTimeout", "UseProcess", "MaxMessagesPerAlarm", "MailMethod",
            "FromAddress")
#: PyAlarm's own defaults (panic/properties.py, ALARM_CYCLE and ALARM_LOGS), used when neither the device nor the
#: class sets the property
DEFAULTS = {"PollingPeriod": "15", "AlarmThreshold": "3", "AlertOnRecovery": "false", "Reminder": "0",
            "AutoReset": "3600", "MaxMessagesPerAlarm": "0", "RethrowAttribute": "False"}
#: what would stop the bursts of the same email (see email_behaviour); proposed, never written by this test
PROPOSED = {"AlarmThreshold": "3", "MaxMessagesPerAlarm": "3", "AutoReset": "3600", "Reminder": "0"}
LISTS = ("ActiveAlarms", "FailedAlarms", "DisabledAlarms", "AcknowledgedAlarms", "LastAlarm")


def mask(text):
    """Email and IP addresses masked (the report is public)."""
    text = EMAIL.sub(lambda m: "%s***@%s" % (m.group(1), m.group(2)), str(text))
    return IP.sub("x.x.x.x", text)


def show(text):
    print(mask(text))


def section(title):
    print("\n=== %s" % title)


def tagged(lines):
    """{"TAG": "value"} of a property such as AlarmList ["TAG:formula", ...]."""
    out = {}
    for line in lines or []:
        if ":" in line:
            tag, value = line.split(":", 1)
            out[tag.strip()] = value.strip()
    return out


def alarm_count(props):
    return len(tagged(props.get("AlarmList")))


def attributes_of(formula):
    return sorted(set(ATTRIBUTE.findall(formula or "")))


def phonebook(lines):
    """{"%NAME": "addresses"} of the PhoneBook (attribute or free property PANIC.PhoneBook)."""
    out = {}
    for line in lines or []:
        if ":" in str(line):
            name, value = str(line).split(":", 1)
            out[name.strip().upper()] = value.strip()
    return out


def resolve(receiver, book):
    """'%DING' -> its addresses (a receiver that is an address stays as it is); None when unknown."""
    receiver = receiver.strip()
    if not receiver.startswith("%"):
        return receiver
    value = book.get(receiver.upper())
    if value and "%" in value:                          # an alias of aliases
        value = ",".join(filter(None, (resolve(v, book) for v in value.split(","))))
    return value


def _true(value):
    return str(value).strip().lower() not in ("", "0", "false", "no", "none")


def email_behaviour(settings):
    """How many emails one alarm sends, from its cycle settings (PyAlarm 7, ds/PyAlarm.py process_alarm):

    - ALARM: when the formula is true for AlarmThreshold polls in a row; sent once until the alarm is reset.
    - RECOVERED (if AlertOnRecovery): when the formula has been false long enough for the counter to fall back to 0
      (it goes down by one per false poll). The flag is cleared as soon as the formula is true again, so a value
      going back and forth across the limit sends one RECOVERED at EVERY return below it, with no time limit.
    - AUTORESET (if AlertOnRecovery): AutoReset seconds after the recovery; the next true formula is a new ALARM.
    - REMINDER (if Reminder > 0): every Reminder seconds while active.
    - MaxMessagesPerAlarm > 0: at most that many messages per alarm until it is reset (the only hard cap).
    Returns (lines, problems)."""
    period = float(settings.get("PollingPeriod") or 15)
    threshold = max(1, int(float(settings.get("AlarmThreshold") or 3)))
    recovery = _true(settings.get("AlertOnRecovery"))
    reset = float(settings.get("AutoReset") or 0)
    reminder = float(settings.get("Reminder") or 0)
    cap = int(float(settings.get("MaxMessagesPerAlarm") or 0))
    lines = ["ALARM after %d poll(s) in a row = %g s over the limit" % (threshold, threshold * period),
             "RECOVERED: %s" % ("at every return below the limit (after %g s below)" % (threshold * period)
                                if recovery else "not sent"),
             "AUTORESET: %s" % (("sent %g s after the recovery" % reset if recovery else "silent, after %g s" % reset)
                                if reset else "never (reset by hand)"),
             "REMINDER: %s" % ("every %g s while active" % reminder if reminder else "none"),
             "cap: %s" % ("%d messages per alarm until reset" % cap if cap else "NONE")]
    problems = []
    if threshold == 1:
        problems.append("AlarmThreshold 1: ONE reading over the limit (%g s) sends an ALARM" % period)
    if recovery and threshold < 3:
        problems.append("AlertOnRecovery with %g s of confirmation: a value going back and forth across the limit "
                        "(valves, pumps, a gauge starting) sends one RECOVERED email at every return below it"
                        % (threshold * period))
    if not cap:
        problems.append("MaxMessagesPerAlarm 0: no limit on the number of emails per alarm")
    return lines, problems


def sendmail_argin(subject, text, receivers):
    """The argument of PyAlarm's SendMail: [message, subject, receivers] (its description "message,subject,receivers",
    PyAlarm 7 and 9; 2026-12-16: the first version of this test sent [subject, message, receivers])."""
    return [text, subject, receivers]


def value_of(tango, name):
    """(value, problem) of device/attribute read now."""
    device, attribute = name.rsplit("/", 1)
    try:
        value = tango.DeviceProxy(device).read_attribute(attribute).value
    except Exception as exc:                            # noqa: BLE001
        return None, "NOT READABLE (%s)" % first_line(exc)
    try:
        if value is None or math.isnan(float(value)):
            return value, "NaN: a comparison with it is always false"
    except (TypeError, ValueError):
        pass
    return value, None


def first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


def devices(tango, db):
    names = []
    try:
        names = [n for n in db.get_device_exported_for_class("PyAlarm")]
    except Exception:                                   # noqa: BLE001
        pass
    if not names:
        names = list(db.get_device_exported(PATTERN))
    return sorted({n for n in names if n.lower().startswith("i12-m/ca/alarm")}, key=str.lower)


def read(proxy, name, default=None):
    try:
        return proxy.read_attribute(name).value
    except Exception as exc:                            # noqa: BLE001
        return default if default is not None else "(not readable: %s)" % first_line(exc)


def check(tango, receiver="%DING"):
    """Part 1, read only. Returns (devices, phonebook, findings)."""
    db = tango.Database()
    findings = []
    section("1. The mail settings of the class PyAlarm (Tango database)")
    klass = db.get_class_property("PyAlarm", list(SETTINGS) + ["SMSMethod", "PhoneBook"])
    for key in sorted(klass):
        if list(klass[key]):
            show("  %s = %s" % (key, list(klass[key])))
    method = " ".join(klass.get("MailMethod", []) or [])
    section("2. The PhoneBook (free property PANIC.PhoneBook, and the devices' PhoneBook attribute)")
    book = {}
    try:
        book.update(phonebook(db.get_property("PANIC", ["PhoneBook"]).get("PhoneBook", [])))
    except Exception as exc:                            # noqa: BLE001
        print("  free property PANIC.PhoneBook not read: %s" % first_line(exc))
    names = devices(tango, db)
    for name in names[:1]:
        book.update(phonebook(read(tango.DeviceProxy(name), "PhoneBook", default=[]) or []))
    for alias in sorted(book):
        show("  %-16s %s" % (alias, book[alias]))
    target = resolve(receiver, book)
    show("  %s -> %s" % (receiver, target or "NOT IN THE PHONEBOOK"))
    if not target:
        findings.append("%s is not in the PhoneBook: alarms sent to it reach nobody" % receiver)
    section("3. The alarm devices (%d)" % len(names))
    for name in names:
        proxy = tango.DeviceProxy(name)
        print("\n--- %s" % name)
        try:
            proxy.ping()
            info = db.get_device_info(name) if hasattr(db, "get_device_info") else None
            print("  server %s on %s" % (getattr(info, "ds_full_name", "?"), getattr(info, "host", "?")))
            print("  state %s | %s" % (proxy.state(), " / ".join(str(proxy.status()).splitlines())))
        except Exception as exc:                        # noqa: BLE001
            print("  NOT RUNNING: %s" % first_line(exc))
            findings.append("%s does not answer: its alarms are not evaluated" % name)
            continue
        props = proxy.get_property(["AlarmList", "AlarmReceivers", "AlarmSeverities", "AlarmDescriptions"]
                                   + list(SETTINGS))
        settings = ", ".join("%s=%s" % (k, list(props[k])[0]) for k in SETTINGS if list(props.get(k, [])))
        print("  settings: %s" % (settings or "(defaults)"))
        effective = {}
        for key, default in DEFAULTS.items():           # the device's, else the class's, else PyAlarm's default
            effective[key] = (list(props.get(key, [])) or list(klass.get(key, [])) or [default])[0]
        print("  emails per alarm (%s):" % ", ".join("%s=%s" % kv for kv in sorted(effective.items())))
        lines, problems = email_behaviour(effective)
        for line in lines:
            print("     %s" % line)
        if alarm_count(props):
            findings += ["%s: %s" % (name, p) for p in problems]
        for key in ("AlertOnRecovery", "RethrowAttribute"):
            value = (list(props.get(key, [])) or [""])[0]
            if value and value.lower() not in ("true", "false", "1", "0", "yes", "no"):
                findings.append("%s: %s = %r is not true / false (typing error?)" % (name, key, value))
        alarms = tagged(props.get("AlarmList"))
        receivers, severities, texts = (tagged(props.get(k)) for k in
                                        ("AlarmReceivers", "AlarmSeverities", "AlarmDescriptions"))
        if not alarms:
            print("  NO ALARM DEFINED (AlarmList empty)")
            findings.append("%s has no alarm defined: it watches nothing" % name)
        for tag, formula in alarms.items():
            print("  [%s] %s, receivers %s" % (tag, severities.get(tag, "?"), receivers.get(tag, "(none)")))
            print("     description: %s" % texts.get(tag, "-"))
            print("     formula: %s" % formula)
            print("     now: %s" % read(proxy, tag))
            for attribute in attributes_of(formula):
                value, problem = value_of(tango, attribute)
                print("       %-45s %s%s" % (attribute, value, ("   <- " + problem) if problem else ""))
                if problem:
                    findings.append("[%s] %s: %s" % (tag, attribute, problem))
            try:
                print("     EvaluateFormula (by the device, changes nothing): %s"
                      % proxy.command_inout("EvaluateFormula", formula))
            except Exception as exc:                    # noqa: BLE001
                print("     EvaluateFormula: %s" % first_line(exc))
            if receiver.upper() not in receivers.get(tag, "").upper():
                findings.append("[%s] does not go to %s" % (tag, receiver))
        for item in LISTS:
            value = read(proxy, item, default=[])
            if value not in ([], (), None, ""):
                show("  %s: %s" % (item, list(value) if not isinstance(value, str) else value))
        past = list(read(proxy, "PastAlarms", default=[]) or [])
        if past:                                        # "TAG:date:formula", newest first: how often each fired
            print("  PastAlarms: %d episode(s) since the device started; newest: %s" % (
                len(past), "; ".join(":".join(str(p).split(":")[:4])[:60] for p in past[:5])))
        sent = read(proxy, "SentEmails", default=[])
        if sent not in ([], (), None, ""):              # [address, count] per receiver since the device started
            show("  SentEmails (per address, since the device started): %s"
                 % [list(s) if not isinstance(s, str) else s for s in list(sent)])
    section("4. Can THIS server reach the mail server (TCP connect only, nothing sent)?")
    found = re.search(r"smtp:([^:\s]+)(?::(\d+))?", method)
    if found:
        host, port = found.group(1), int(found.group(2) or 25)
        start = time.time()
        try:
            socket.create_connection((host, port), timeout=5).close()
            show("  %s:%d reachable from %s (%.0f ms); the mail server may still refuse to relay from here "
                 "(srv12 2026-12-16: '554 Relay access denied': only srv10's PyAlarm may send)"
                 % (host, port, socket.gethostname(), 1000 * (time.time() - start)))
        except OSError as exc:
            show("  %s:%d NOT reachable from %s (%s): only srv10's PyAlarm sends the emails"
                 % (host, port, socket.gethostname(), exc))
    else:
        show("  MailMethod %r: not an smtp:<host>:<port> method" % method)
    return names, book, findings


def send(tango, names, book, receiver="%DING"):
    """Part 2: the test email to `receiver` by two paths, to tell which link fails:
    A. PyAlarm's SendMail on the test device (srv10 -> mail server), the path of a real alarm. With the smtp method
       PyAlarm 7 answers 'FAILED' even when the mail went out (its smtp branch has no 'DONE'), and does not count it
       in SentEmails: its answer proves nothing, the inbox does.
    B. Directly from THIS server to the same mail server (MailMethod), with the same sender (FromAddress).
    Returns {"A": text, "B": text}."""
    section("5. The test email to %s: A through the alarm system (PyAlarm SendMail), B directly from %s"
            % (receiver, socket.gethostname()))
    result = {}
    device = next((n for n in names if n.lower() == TEST_DEVICE), names[0] if names else None)
    address = resolve(receiver, book)
    if device is None or not address:
        print("  NOT SENT: %s" % ("no alarm device" if device is None else "%s is not in the PhoneBook" % receiver))
        return {"A": "not sent", "B": "not sent"}
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")

    def body(path):
        return ("Test of the ANTARES alarm emails (tools/test_alarms.sh of ANTARES-srv), sent at %s, path %s. No alarm "
                "was changed. If you read this, that path works." % (stamp, path))

    proxy = tango.DeviceProxy(device)
    try:
        description = str(proxy.command_query("SendMail").in_type_desc)
    except Exception as exc:                            # noqa: BLE001
        description = "? (%s)" % first_line(exc)
    subject = "ANTARES alarm test A (PyAlarm) %s" % stamp
    print("  A. device %s, SendMail(%s)" % (device, description))
    try:
        reply = proxy.command_inout("SendMail", sendmail_argin(subject, body("A: PyAlarm %s on srv10" % device),
                                                               address))
        result["A"] = "sent to the device, answer %r (with smtp PyAlarm 7 answers FAILED even when sent)" % (reply,)
    except Exception as exc:                            # noqa: BLE001
        result["A"] = "REFUSED by the device: %s" % first_line(exc)
    show("     %s; subject '%s'" % (result["A"], subject))
    try:
        klass = tango.Database().get_class_property("PyAlarm", ["MailMethod", "FromAddress"])
        method = (list(klass.get("MailMethod", [])) or [""])[0]
        sender = (list(klass.get("FromAddress", [])) or [""])[0]
    except Exception as exc:                            # noqa: BLE001
        method, sender = "", ""
        print("  class properties not read: %s" % first_line(exc))
    found = re.search(r"smtp:([^:\s]+)(?::(\d+))?", method)
    subject_b = "ANTARES alarm test B (direct SMTP from %s) %s" % (socket.gethostname().split(".")[0], stamp)
    if not found or not sender:
        result["B"] = "not tried: MailMethod %r / FromAddress not an smtp method" % method
    else:
        import smtplib
        from email.mime.text import MIMEText
        message = MIMEText(body("B: directly from %s" % socket.gethostname()))
        message["Subject"], message["From"], message["To"] = subject_b, sender, address.split(",")[0]
        try:
            server = smtplib.SMTP(found.group(1), int(found.group(2) or 25), timeout=20)
            try:
                refused = server.sendmail(sender, address.split(","), message.as_string())
            finally:
                server.quit()
            result["B"] = "ACCEPTED by the mail server" if not refused else "refused for %s" % refused
        except (OSError, smtplib.SMTPException) as exc:
            result["B"] = "FAILED: %s" % exc
    show("  B. %s; subject '%s'" % (result["B"], subject_b))
    print("  -> look in the inbox of %s (and its spam folder) for the two emails 'ANTARES alarm test A' and 'B' "
          "within a few minutes; say in the box which arrived." % receiver)
    print("     A and B arrive: the alarm emails work. B only: PyAlarm's sending is the problem. Neither while B was "
          "accepted: the mail server or the inbox filters them.")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--send", default="no", help="yes: send ONE test email to the receiver")
    parser.add_argument("--to", default="%DING", help="the receiver (a PhoneBook alias), default %%DING")
    args = parser.parse_args(argv)
    try:
        import tango
    except ImportError as exc:
        print("PyTango is not available here (%s): run this on srv11 / srv12 (tools/test_alarms.sh)." % exc)
        return 0
    names, book, findings = check(tango, args.to)
    sent = send(tango, names, book, args.to) if args.send.strip().lower() == "yes" else None
    section("Proposed against the bursts of the same email (NOT written by this test)")
    print("  on each alarm device, with Jive (or the PANIC GUI), then Init of the device:")
    for key, value in PROPOSED.items():
        print("    %-20s %s" % (key, value))
    print("  AlertOnRecovery: keep True for one 'recovered' email per episode (with AlarmThreshold 3 it needs 3 polls "
          "below the limit), or False for the ALARM email only.")
    section("Findings")
    for line in findings or ["nothing wrong found"]:
        show("  - %s" % line)
    show("\ntest email: %s" % ("not asked" if sent is None else "A %s | B %s" % (sent["A"].split(";")[0][:60],
                                                                                 sent["B"][:60])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
