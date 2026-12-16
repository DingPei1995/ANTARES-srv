"""tools/html_mail_check.py (the double-click tools/test_html_mail.sh, 2026-12-16): the colour (HTML) test email goes
to %DING ONLY, through this computer's mail program, with a TEST banner; nothing without --send yes.
python -m pytest tests"""
import email
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))             # once the test is done and archived
sys.path.insert(0, os.path.join(REPO, "programs", "python_control"))

import html_mail_check                                                   # noqa: E402
import test_alarm_check                                                  # noqa: E402
from runtime import alarm_notifier                                       # noqa: E402

BOOK = ["%DING:ding.test@example.org", "%STEPHANE:s.test@example.org", "%PAVEL:p.test@example.org",
        "%JOSE:j.test@example.org"]


def test_two_colour_emails_to_ding_only(monkeypatch, capsys):
    monkeypatch.setattr(test_alarm_check, "BOOK", BOOK)
    monkeypatch.setitem(sys.modules, "tango", test_alarm_check.FakeTango())
    sent = []
    monkeypatch.setattr(alarm_notifier, "sendmail", lambda message, to, sender=None, program=None, **k:
                        sent.append((message, to, sender)) or "handed to sendmail")
    monkeypatch.setattr(html_mail_check, "mail_program", lambda: ("/usr/sbin/sendmail", "postfix"))
    monkeypatch.setattr(html_mail_check, "queue", lambda: "Mail queue is empty")
    monkeypatch.setattr(html_mail_check.time, "sleep", lambda s: None)
    assert html_mail_check.main(["--send", "yes"]) == 0
    assert len(sent) == 2 and all(to == ["ding.test@example.org"] for _, to, _ in sent)      # %DING only
    assert sent[0][2] and sent[0][2].endswith("@synchrotron-soleil.fr") and sent[1][2] is None
    message = email.message_from_bytes(sent[0][0].as_bytes())
    parts = {p.get_content_type(): p.get_payload(decode=True).decode("utf-8") for p in message.walk()
             if not p.is_multipart()}
    assert set(parts) == {"text/plain", "text/html"} and message["Subject"].startswith("[TEST, %DING only]")
    html = parts["text/html"]
    assert "TEST" in html and "NOT A REAL ALARM" in html and "seul %DING le reçoit" in html
    assert '<b style="color:#b00020">1.3e-07 mbar</b>' in html and "color:#1e7e34;font-weight:bold" in html
    assert '<b style="color:#8a5a00">6.0e-08 mbar</b>' in html
    out = capsys.readouterr().out
    assert "ding.test@" not in out and "test email: A handed to sendmail | B handed to sendmail" in out


def test_nothing_sent_without_yes(monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(alarm_notifier, "sendmail", lambda *a, **k: sent.append(a))
    assert html_mail_check.main([]) == 0
    assert sent == [] and "test email: not asked" in capsys.readouterr().out
