"""Server test (2026-12-16): can an alarm email in COLOUR (HTML) reach the inbox from srv12? Only %DING receives it.
Run by tools/archive/test_html_mail.sh (done on srv12 2026-12-16 14:09: nothing arrived; archived).

Why: the review email of 2026-12-16 went through PyAlarm's SendMail (srv10), which sends plain text only: no colours
(owner: "the email does not show the colours"). Sending directly from srv12 to the mail server was refused ("554 Relay
access denied"). Left to try: srv12's OWN mail program (/usr/sbin/sendmail: postfix or sendmail), which may forward
through another relay set up by IT.

1. READ ONLY: which mail program srv12 has, where it forwards mail (postfix relayhost, sendmail's smart host, ssmtp's
   mailhub; host names and addresses masked), and its queue now.
2. Only with --send yes: TWO emails in colour to %DING only (resolved with the PANIC PhoneBook), both with a TEST
   banner and the simulated example of the future alarm emails (runtime/alarm_notifier.py):
     A  sender = PyAlarm's FromAddress (the address of the real alarm emails)
     B  sender = this account's own address (the mail program's default)
   Then, 30 s later, the queue again: a mail still queued or bounced says why (masked).
3. What to ask IT if neither arrives in colour.
Nothing is sent to anybody else; nothing in the alarm configuration is changed. Output masked (public repository).
"""
import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE) if os.path.basename(HERE) == "tools" else os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "programs", "python_control"))

from runtime import alarm_notifier as an, alarms                         # noqa: E402

EMAIL = re.compile(r"\b([\w.+\-])[\w.+\-]*@([\w\-]+(?:\.[\w\-]+)+)\b")
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
SENDMAILS = ("/usr/sbin/sendmail", "/usr/lib/sendmail", "/usr/bin/sendmail")


def mask(text):
    return IP.sub("x.x.x.x", EMAIL.sub(lambda m: "%s***@%s" % (m.group(1), m.group(2)), str(text)))


def show(text=""):
    print(mask(text), flush=True)


def run(args, timeout=10):
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def mail_program():
    """(path, what it really is) of this computer's sendmail, or (None, why)."""
    path = next((p for p in SENDMAILS if os.path.exists(p)), None) or shutil.which("sendmail")
    if not path:
        return None, "no sendmail program on this computer"
    real = os.path.realpath(path)
    kind = "postfix" if "postfix" in real or shutil.which("postconf") else \
        "ssmtp" if "ssmtp" in real else "exim" if "exim" in real else "sendmail"
    if os.path.basename(real) == "consolehelper" or "alternatives" in real:
        _, text = run(["alternatives", "--display", "mta"])
        kind += " (%s)" % (text.splitlines()[0] if text else "alternatives")
    return path, "%s -> %s" % (real, kind)


def forwarding():
    """Where the mail program forwards: [(setting, value)]."""
    out = []
    if shutil.which("postconf"):
        for key in ("relayhost", "myhostname", "mydomain", "inet_interfaces", "smtp_sasl_auth_enable",
                    "default_transport"):
            _, text = run(["postconf", "-h", key])
            out.append(("postfix " + key, text or "(empty)"))
    for path, pattern in (("/etc/mail/sendmail.cf", r"^DS(.*)"), ("/etc/ssmtp/ssmtp.conf", r"^mailhub=(.*)"),
                          ("/etc/mail.rc", r"set smtp=(.*)")):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    found = re.match(pattern, line.strip())
                    if found:
                        out.append((path, found.group(1) or "(empty)"))
        except OSError:
            pass
    return out


def queue():
    for args in (["mailq"], ["postqueue", "-p"], ["sendmail", "-bp"]):
        if shutil.which(args[0]):
            return run(args, timeout=20)[1]
    return "(no queue command)"


def example_html(stamp):
    """The simulated example of the future alarm emails, with a TEST banner, in HTML and plain text."""
    config = an.load_config()
    config = dict(config, timing=dict(config.get("timing") or {}, confirm_polls=1))
    rules = [r for r in an.rules_of(config, include_proposed=True) if r.id in ("main_chamber_vacuum", "beamline_vacuum")]
    readings = {k: 1e-9 for r in rules for k in r.keys}
    readings.update({"i12-m-cx1/vi/jpen.2/pressure": 1.3e-7, "i12-m-c04/vi/pi.5/pressure": 6e-8,
                     "i12-m-cx0/vi/pi.2/pressure": float("nan")})
    events = an.Notifier(config, rules, {}).step(readings, time.time())
    events = sorted(events, key=lambda ev: -max(an.RANK[l] for l in ev["levels"].values()))
    banner = ("<div style=\"border:2px solid #b00020;background:#fff4f4;padding:8px 12px;margin-bottom:12px\">"
              "<b>TEST %s - NOT A REAL ALARM</b>: only %%DING receives it. The values are SIMULATED.<br>"
              "<b>TEST %s - PAS UNE VRAIE ALARME</b> : seul %%DING le reçoit. Les valeurs sont SIMULÉES.</div>"
              % (stamp, stamp))
    body = an.html_of(events, readings).replace("<body style=", "<body data-test=\"1\" style=", 1)
    body = body.replace(">\n<h3", ">\n" + banner + "\n<h3", 1)
    text = "TEST %s - NOT A REAL ALARM / PAS UNE VRAIE ALARME (SIMULATED / SIMULE)\n\n%s" % (
        stamp, an.text_of(events, readings))
    return body, text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--send", default="no")
    parser.add_argument("--to", default="%DING")
    args = parser.parse_args(argv)
    print("=== 1. The mail program of %s" % socket.gethostname())
    path, what = mail_program()
    show("  %s" % what)
    for key, value in forwarding():
        show("  %-28s %s" % (key, value))
    show("  queue now: %s" % (queue().splitlines() or ["-"])[0])
    if args.send.strip().lower() != "yes":
        print("\ntest email: not asked")
        return 0
    print("\n=== 2. Two test emails in colour (HTML) to %s only" % args.to)
    if not path:
        print("  NOT SENT: no mail program")
        print("\ntest email: NOT sent (no mail program)")
        return 0
    try:
        import tango
        _, book = alarms.read_alarms(tango)
        klass = tango.Database().get_class_property("PyAlarm", ["FromAddress"])
        panic_from = (list(klass.get("FromAddress", [])) or [""])[0]
    except Exception as exc:                            # noqa: BLE001
        print("  the PhoneBook could not be read (%s): NOT SENT" % alarms.first_line(exc))
        print("\ntest email: NOT sent (no PhoneBook)")
        return 0
    to = alarms.resolve(args.to, book)
    if not to:
        print("  %s is not in the PhoneBook: NOT SENT" % args.to)
        print("\ntest email: NOT sent")
        return 0
    stamp = time.strftime("%H:%M:%S")
    body, text = example_html(stamp)
    results = {}
    for label, sender in (("A", panic_from), ("B", None)):
        subject = "[TEST, %s only] ANTARES alarm email in colour (HTML), path %s (%s sender) %s" % (
            args.to, label, "alarm system" if sender else "srv12 account", stamp)
        try:
            results[label] = an.sendmail(an.mime_message(subject, text, body, to, sender or None), to, sender or None,
                                         path)
        except Exception as exc:                        # noqa: BLE001
            results[label] = "REFUSED: %s" % exc
        show("  %s. %s: %s" % (label, subject, results[label]))
    time.sleep(30)
    print("\n=== 3. The queue 30 s later (a mail still there did not leave; the reason is beside it)")
    show("\n".join("  " + line for line in queue().splitlines()[:20]) or "  (empty)")
    print("\n  -> look in the inbox of %s (and the spam folder) for 'ANTARES alarm email in colour' A and B; say in the"
          " box which arrived, and whether the colours show (red / yellow readings, green normal values)." % args.to)
    print("  If neither arrives: IT is asked to let srv11 / srv12 (account com-antares) send through the mail server,"
          " or to give an SMTP account for the alarm emails (then send.method 'smtp' in config/alarm_rules.json).")
    show("\ntest email: A %s | B %s" % (results.get("A", "-")[:50], results.get("B", "-")[:50]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
