"""tools/alarm_review.py (the double-click tools/send_alarm_review.sh, 2026-12-16) and the readable bilingual alarm
text of programs/python_control/runtime/alarms.py, on the fake Tango of test_alarm_check (the srv12 library).
python -m pytest tests"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))             # once the step is done and archived
sys.path.insert(0, os.path.join(REPO, "programs", "python_control"))

import alarm_review                                                      # noqa: E402
import test_alarm_check                                                  # noqa: E402
from runtime import alarms                                               # noqa: E402

BOOK = ["%DING:ding.test@example.org", "%STEPHANE:s.test@example.org", "%PAVEL:p.test@example.org",
        "%JOSE:j.test@example.org"]


def fake(monkeypatch):
    monkeypatch.setattr(test_alarm_check, "BOOK", BOOK)
    tango = test_alarm_check.FakeTango(sendmail_desc="message,subject,receivers")
    monkeypatch.setitem(sys.modules, "tango", tango)
    return tango


def test_review_is_written_in_english_and_french_and_sent_once(tmp_path, monkeypatch, capsys):
    tango = fake(monkeypatch)
    mail = str(tmp_path / "mail.txt")
    assert alarm_review.main(["--write", mail, "--html", str(tmp_path / "example.html")]) == 0
    page = (tmp_path / "example.html").read_text()
    assert '<b style="color:#b00020">1.3e-07 mbar</b>' in page and "Enceinte" in page
    subject, to, text = alarm_review.read_file(mail)
    assert to == "%STEPHANE,%PAVEL,%JOSE,%DING"                       # the receivers of the original alarm email
    assert "ENGLISH" in text and "FRANCAIS" in text and "Bonjour," in text and "Hello," in text
    assert "ALARM.MAINCHPRESSURE.1-ANTARES-10, ALARM.TEMPCONTROL.1-ANTARES-60, ALARM.TEMPCONTROL.2-ANTARES-5" in text
    assert "AlertOnRecovery / RethrowAttribute written \"Thrue\"" in text
    assert "Pirani gauge jaull.4, carousel (CX1): no value (NaN), so it can never raise its alarm" in text
    assert "Jauge Pirani jaull.4, carrousel (CX1) : aucune valeur (NaN), elle ne peut donc jamais" in text
    assert "OVER THE LIMIT: Penning gauge of the main chamber (CX1) = 1.3e-07" in text
    assert "AU-DELÀ DE LA LIMITE : Jauge Penning de la chambre principale (CX1) = 1.3e-07" in text
    assert "4 of the 4 devices that hold alarms use AlarmThreshold = 1" not in text          # ALARM.1 counted too
    assert "of the 3 devices that hold alarms use AlarmThreshold = 1" in text
    assert subject.startswith("[TEST - not a real alarm / pas une vraie alarme]")              # owner: say it is a test
    assert text.startswith("#" * 78 + "\nTHIS IS A TEST, NOT A REAL ALARM.") and "CECI EST UN TEST" in text[:600]
    assert "+--- EXAMPLE - SIMULATED, NOT REAL" in text and "+--- EXEMPLE - SIMULE, PAS REEL" in text
    assert "  | ALARM - Main chamber vacuum" in text and "  | ALARME - Vide de la chambre principale" in text
    assert "*** 1.3e-07 mbar ***   (x26 the normal)" in text and "WARNING - Beamline vacuum" not in text
    assert "5. Alarms to add or change: proposals to discuss" in text and "is ready but NOT running" in text
    assert "Mirror M1 temperature [m1_temperature] - C02 mirror M1; 2 device(s)" in text
    assert "normal 82 K, warning 85 K, alarm 90 K (bad above); now: 1e-09" not in text
    assert "6. How often an email is sent: discussion" in text and "after 3 readings in a row out of limits (30 s)" in text
    assert "6. Fréquence des courriels : discussion" in text and "au plus 6 courriels par catégorie et par jour" in text
    assert "7. The fixed format of the future alarm emails" in text and "8. Next" in text and "8. Suite" in text
    assert not [c for c in tango.sent if c[1] == "SendMail"]                                 # nothing sent yet
    capsys.readouterr()
    assert alarm_review.main(["--send", mail]) == 0
    sends = [c for c in tango.sent if c[1] == "SendMail"]
    assert len(sends) == 4 and all(s[0].lower() == alarm_review.DEVICE for s in sends)        # one email each
    message, sent_subject, receivers = sends[0][2]
    assert [s[2][2] for s in sends] == ["s.test@example.org", "p.test@example.org", "j.test@example.org",
                                        "ding.test@example.org"]
    assert message.isascii() and sent_subject.isascii() and "AU-DELA DE LA LIMITE" in message
    assert message.startswith("Sent to / Envoye a : %STEPHANE, %PAVEL, %JOSE, %DING\n")   # PyAlarm's To: first only
    out = capsys.readouterr().out
    assert "4 address(es)" in out and "test@example" not in out


def test_unknown_alias_is_said_and_the_others_still_receive(tmp_path, monkeypatch, capsys):
    tango = fake(monkeypatch)
    monkeypatch.setattr(test_alarm_check, "BOOK", BOOK[:2])
    mail = str(tmp_path / "mail.txt")
    alarm_review.write_file(mail, "S", "%STEPHANE,%PAVEL,%JOSE,%DING", "text")
    assert alarm_review.main(["--send", mail]) == 0
    assert "NOT in the PhoneBook: %PAVEL, %JOSE" in capsys.readouterr().out
    assert sorted(c[2][2] for c in tango.sent if c[1] == "SendMail") == ["ding.test@example.org",
                                                                         "s.test@example.org"]


def test_readable_text_of_one_alarm():
    formula = "any([p>1e-7 for p in [i12-m-c01/vi/pi.1/pressure,i12-m-cx1/vi/jpen.2/pressure]])"
    values = {"i12-m-c01/vi/pi.1/pressure": 7.9e-10, "i12-m-cx1/vi/jpen.2/pressure": 2e-9}
    units = {k: "mbar" for k in values}
    en = alarms.describe("BeamLine_Pressure_Control", formula, values, "en", units=units, period="10")
    fr = alarms.describe("BeamLine_Pressure_Control", formula, values, "fr", units=units, period="10")
    assert en[0] == "Beamline vacuum: pressure too high" and fr[0] == "Vide de la ligne : pression trop élevée"
    assert "  All 2 values are on the safe side (7.9e-10 .. 2.0e-09 mbar)." in en
    assert "  Règle : alarme quand l'une des 2 valeurs passe au-dessus de 1.0e-07 mbar (vérifié toutes les 10 s)" in fr
    unknown = alarms.describe("X", "i12-m-c01/vi/pi.1/pressure*2 > 1", values, "en")
    assert "Formula (as configured): i12-m-c01/vi/pi.1/pressure*2 > 1" in unknown[2]
    assert "Ion pump pi.1 (C01: DiagOn)" in unknown[3]
    assert alarms.plain_time("Mon Dec  7 13:58:37 2026") == "2026-12-07 13:58:37"
    assert alarms.resolve("%A,%B,x@y.z,%A", alarms.phonebook(["%A:a@b.c", "%B:%A"])) == ["a@b.c", "x@y.z"]
