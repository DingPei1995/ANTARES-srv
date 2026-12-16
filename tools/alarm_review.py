"""The review of the alarm system (PANIC), sent THROUGH PANIC to the receivers of the vacuum alarm, in English and
French (owner, 2026-12-16). Run by tools/send_alarm_review.sh (double-click).

    --write FILE   read the alarm devices now (read only) and write the email: "Subject:", "To:" (aliases), then the
                   text (English, then French). The .sh shows it before anything is sent.
    --send FILE    send that file once through PyAlarm's SendMail of the test device ALARM.1 (the only path the mail
                   server accepts: srv12 was refused, "Relay access denied"); the aliases are resolved with the
                   PANIC PhoneBook. Accents are written as plain letters (PyAlarm 7 sends us-ascii mail).

The receivers are those of the alarm BeamLine_Pressure_Control (the original alarm email: %STEPHANE, %PAVEL, %JOSE,
%DING), read from its AlarmReceivers. Nothing in the alarm configuration is changed. The output is masked (emails,
IP addresses): the report goes to the public repository.
"""
import argparse
import os
import re
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE) if os.path.basename(HERE) == "tools" else os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "programs", "python_control"))

from runtime import alarms                                               # noqa: E402

DEVICE = "i12-m/ca/alarm.1-antares-60"                                   # the test device: sends, watches nothing real
SOURCE_TAG = "BeamLine_Pressure_Control"                                 # its receivers = the original email's
DEFAULT_TO = "%STEPHANE,%PAVEL,%JOSE,%DING"
DEFAULTS = {"AlarmThreshold": "3", "AlertOnRecovery": "false", "MaxMessagesPerAlarm": "0", "PollingPeriod": "15"}
EMAIL = re.compile(r"\b([\w.+\-])[\w.+\-]*@([\w\-]+(?:\.[\w\-]+)+)\b")
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def mask(text):
    return IP.sub("x.x.x.x", EMAIL.sub(lambda m: "%s***@%s" % (m.group(1), m.group(2)), str(text)))


def short(name):
    return name.split("/")[-1].upper()


def truthy(value):
    return str(value).strip().lower() not in ("", "0", "false", "no", "none")


# ---- what is read --------------------------------------------------------------------------------------------------
def read_devices(tango):
    """[{"name", "alarms", "threshold", "recovery", "cap", "period", "typos", "past"}] of the PyAlarm devices."""
    db = tango.Database()
    names = [n for n in db.get_device_exported_for_class("PyAlarm") if n.lower().startswith("i12-m/ca/alarm")]
    klass = db.get_class_property("PyAlarm", list(DEFAULTS))
    out = []
    for name in sorted(set(names), key=str.lower):
        proxy = tango.DeviceProxy(name)
        props = proxy.get_property(["AlarmList", "AlertOnRecovery", "RethrowAttribute"] + list(DEFAULTS))

        def value(key):
            return (list(props.get(key, [])) or list(klass.get(key, [])) or [DEFAULTS.get(key, "")])[0]

        typos = [k for k in ("AlertOnRecovery", "RethrowAttribute") if list(props.get(k, []))
                 and str(list(props[k])[0]).strip().lower() not in ("true", "false", "1", "0", "yes", "no")]
        try:
            past = [str(p).split(":", 1) for p in (proxy.read_attribute("PastAlarms").value or [])]
        except Exception:                               # noqa: BLE001
            past = []
        out.append({"name": name, "alarms": len(alarms.tagged(props.get("AlarmList"))),
                    "threshold": int(float(value("AlarmThreshold"))), "recovery": truthy(value("AlertOnRecovery")),
                    "cap": int(float(value("MaxMessagesPerAlarm") or 0)), "period": value("PollingPeriod"),
                    "typos": typos, "past": [(p[0], alarms.plain_time(p[1].rsplit(":", 1)[0]) if len(p) > 1 else "")
                                             for p in past]})
    return out


# ---- the email -----------------------------------------------------------------------------------------------------
TEXT = {
    "en": {
        "hello": "Hello,",
        "intro": "This message is sent through the beamline's alarm system itself (PyAlarm on srv10), to the receivers "
                 "of the vacuum alarm \"BeamLine_Pressure_Control\": %s. Nothing in the alarm configuration has been "
                 "changed.",
        "h1": "1. How the alarm emails work",
        "how": ["The alarms are %d PyAlarm devices on srv10 (I12-M/CA/ALARM.*). Each one checks its formulas every "
                "PollingPeriod seconds and emails the receivers of an alarm (the aliases %%NAME of the PANIC "
                "PhoneBook).",
                "The mail server accepts mail only from srv10: on 2026-12-16 a test sent directly from srv12 was "
                "refused (\"554 Relay access denied\"), the test sent through PyAlarm arrived."],
        "h2": "2. Why the same email often arrives several times within a few minutes",
        "why": ["%d of the %d devices that hold alarms use AlarmThreshold = 1: a single reading over the limit sends "
                "an ALARM email.",
                "AlertOnRecovery is on: a RECOVERED email is sent at EVERY return below the limit. When a value goes "
                "back and forth across the limit (a valve or a pump switching, a gauge starting), one email follows "
                "each crossing, with no time limit.",
                "MaxMessagesPerAlarm is not set: there is no cap on the number of emails."],
        "proposal": "Proposal (to decide together, then to set in Jive, followed by Init of each device):",
        "props": ["AlarmThreshold = 3: the condition must hold for 3 checks in a row (30 s at a 10 s check), and so "
                  "must the recovery;",
                  "MaxMessagesPerAlarm = 3: at most 3 emails per alarm until it is reset;",
                  "AutoReset = 3600 s and Reminder = 0: unchanged;",
                  "AlertOnRecovery: keep it (one \"recovered\" email per episode) or switch it off (the alarm email "
                  "only)."],
        "h3": "3. Other findings",
        "empty": "No alarm is defined on %s: %s are not watched.",
        "empty_what": "the main chamber pressure and the temperatures",
        "typo": "%s: %s written \"Thrue\" (typing error: it should be True).",
        "bad": "%s: %s, so it can never raise its alarm (%s).",
        "nan": "no value (NaN)", "unread": "cannot be read",
        "test": "The test alarms of ALARM.1 (%s) read tango/tangotest/1-3, whose device servers are stopped on srv5: "
                "they have been active since %s.",
        "past": "The alarm \"%s\" fired %d times since the device started, the last on %s.",
        "h4": "4. The alarms now, in the readable form proposed for the alarm emails",
        "h5": "5. Next",
        "next": ["The alarm configuration was saved on 2026-12-16 before any change (srv12, ~/.antares_backups/).",
                 "ANTARES-srv can send the alarms in this readable, bilingual form (through PyAlarm, the only "
                 "allowed sender). The raw PyAlarm emails could then go to one receiver only. To be discussed."],
        "sign": "Sent from %s by ANTARES-srv (tools/send_alarm_review.sh), at the request of %s, %s.",
        "ascii": "(The accents of the French text are omitted: the alarm server sends plain-text mail.)",
    },
    "fr": {
        "hello": "Bonjour,",
        "intro": "Ce message est envoyé par le système d'alarme de la ligne lui-même (PyAlarm sur srv10), aux "
                 "destinataires de l'alarme de vide « BeamLine_Pressure_Control » : %s. Rien n'a été modifié dans la "
                 "configuration des alarmes.",
        "h1": "1. Fonctionnement des courriels d'alarme",
        "how": ["Les alarmes sont %d devices PyAlarm sur srv10 (I12-M/CA/ALARM.*). Chacun vérifie ses formules toutes "
                "les PollingPeriod secondes et envoie un courriel aux destinataires d'une alarme (les alias %%NOM du "
                "PhoneBook de PANIC).",
                "Le serveur de messagerie n'accepte que les courriels venant de srv10 : le 2026-12-16, un test envoyé "
                "directement depuis srv12 a été refusé (« 554 Relay access denied »), le test envoyé par PyAlarm est "
                "arrivé."],
        "h2": "2. Pourquoi le même courriel arrive souvent plusieurs fois en quelques minutes",
        "why": ["%d des %d devices qui contiennent des alarmes utilisent AlarmThreshold = 1 : une seule lecture "
                "au-delà de la limite envoie un courriel ALARM.",
                "AlertOnRecovery est activé : un courriel RECOVERED est envoyé à CHAQUE retour sous la limite. Quand "
                "une valeur oscille autour de la limite (vanne ou pompe qui commute, jauge qui démarre), un courriel "
                "suit chaque passage, sans limite de temps.",
                "MaxMessagesPerAlarm n'est pas défini : le nombre de courriels n'est pas plafonné."],
        "proposal": "Proposition (à décider ensemble, puis à régler dans Jive, suivi d'un Init de chaque device) :",
        "props": ["AlarmThreshold = 3 : la condition doit être vraie 3 vérifications de suite (30 s avec une "
                  "vérification toutes les 10 s), de même pour le retour à la normale ;",
                  "MaxMessagesPerAlarm = 3 : au plus 3 courriels par alarme jusqu'à sa remise à zéro ;",
                  "AutoReset = 3600 s et Reminder = 0 : inchangés ;",
                  "AlertOnRecovery : le garder (un courriel « recovered » par épisode) ou le désactiver (le courriel "
                  "d'alarme seulement)."],
        "h3": "3. Autres constats",
        "empty": "Aucune alarme n'est définie sur %s : %s ne sont pas surveillées.",
        "empty_what": "la pression de la chambre principale et les températures",
        "typo": "%s : %s écrit « Thrue » (faute de frappe : il faut True).",
        "bad": "%s : %s, elle ne peut donc jamais déclencher son alarme (%s).",
        "nan": "aucune valeur (NaN)", "unread": "illisible",
        "test": "Les alarmes de test d'ALARM.1 (%s) lisent tango/tangotest/1-3, dont les device servers sont arrêtés "
                "sur srv5 : elles sont actives depuis le %s.",
        "past": "L'alarme « %s » s'est déclenchée %d fois depuis le démarrage du device, la dernière le %s.",
        "h4": "4. Les alarmes maintenant, sous la forme lisible proposée pour les courriels d'alarme",
        "h5": "5. Suite",
        "next": ["La configuration des alarmes a été sauvegardée le 2026-12-16 avant toute modification (srv12, "
                 "~/.antares_backups/).",
                 "ANTARES-srv peut envoyer les alarmes sous cette forme lisible et bilingue (par PyAlarm, le seul "
                 "expéditeur autorisé). Les courriels bruts de PyAlarm pourraient alors n'aller qu'à un seul "
                 "destinataire. À discuter."],
        "sign": "Envoyé depuis %s par ANTARES-srv (tools/send_alarm_review.sh), à la demande de %s, le %s.",
        "ascii": "",
    },
}


def bullet(text):
    return "  - " + text


def section(lang, devices, alarm_list, receivers, by, host, stamp):
    t, namer = TEXT[lang], alarms.Namer()
    holding = [d for d in devices if d["alarms"]]
    lines = [t["hello"], "", t["intro"] % receivers.replace(",", ", "), "", t["h1"]]
    lines += [bullet(t["how"][0] % len(devices)), bullet(t["how"][1]), "", t["h2"]]
    lines += [bullet(t["why"][0] % (len([d for d in holding if d["threshold"] == 1]), len(holding)))]
    if any(d["recovery"] for d in holding):
        lines.append(bullet(t["why"][1]))
    if any(not d["cap"] for d in holding):
        lines.append(bullet(t["why"][2]))
    lines += ["", t["proposal"]] + ["      " + p for p in t["props"]] + ["", t["h3"]]
    empty = [short(d["name"]) for d in devices if not d["alarms"]]
    if empty:
        lines.append(bullet(t["empty"] % (", ".join(empty), t["empty_what"])))
    for d in devices:
        if d["typos"]:
            lines.append(bullet(t["typo"] % (short(d["name"]), " / ".join(d["typos"]))))
    for alarm in alarm_list:
        if alarm["device"].lower() == alarms_test_device():
            continue
        for attribute, value, state in alarms.evaluate(alarm["formula"], alarm["values"])[0]:
            if state in ("nan", "unreadable"):
                lines.append(bullet(t["bad"] % (namer.attribute(attribute, lang, alarm["labels"].get(attribute)),
                                                t["nan"] if state == "nan" else t["unread"], attribute)))
    tests = [a for a in alarm_list if a["device"].lower() == alarms_test_device() and a["active"]]
    if tests:
        lines.append(bullet(t["test"] % (", ".join(a["tag"] for a in tests),
                                         min(alarms.plain_time(a["active"]) for a in tests)[:10])))
    for d in devices:
        tags = [p for p in d["past"] if p[0] == SOURCE_TAG]
        if tags:
            lines.append(bullet(t["past"] % (namer.alarm(SOURCE_TAG, lang), len(tags), tags[0][1])))
    lines += ["", t["h4"], ""]
    for alarm in alarm_list:
        if alarm["device"].lower() == alarms_test_device():
            continue
        lines += alarms.describe(alarm["tag"], alarm["formula"], alarm["values"], lang, namer, alarm["units"],
                                 alarm["labels"], alarm["period"], alarm["active"], alarm["description"],
                                 alarm["receivers"]) + [""]
    lines += [t["h5"]] + [bullet(n) for n in t["next"]] + ["", t["sign"] % (host, by, stamp)]
    return lines


def alarms_test_device():
    """The test device ALARM.1 (its alarms read TangoTest devices): left out of the readable list."""
    return DEVICE


def build(devices, alarm_list, receivers, by="%DING", host=None, stamp=None):
    """(subject, text) of the review: English, then French."""
    host = host or socket.gethostname().split(".")[0]
    stamp = stamp or time.strftime("%Y-%m-%d %H:%M")
    subject = ("ANTARES alarm system (PANIC): review and proposals / Systeme d'alarme ANTARES (PANIC) : bilan et "
               "propositions")
    rule = "=" * 78
    text = ["(English first, French below / Version francaise plus bas)", TEXT["en"]["ascii"], "", rule, "ENGLISH",
            rule, ""]
    text += section("en", devices, alarm_list, receivers, by, host, stamp)
    text += ["", rule, "FRANCAIS", rule, ""]
    text += section("fr", devices, alarm_list, receivers, by, host, stamp)
    return subject, "\n".join(text) + "\n"


def write_file(path, subject, receivers, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("Subject: %s\nTo: %s\n\n%s" % (subject, receivers, text))


def read_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        head, _, text = fh.read().partition("\n\n")
    fields = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return fields["Subject"], fields["To"], text


def receivers_of(alarm_list):
    found = next((a["receivers"] for a in alarm_list if a["tag"] == SOURCE_TAG and a["receivers"]), "")
    return found or DEFAULT_TO


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write")
    parser.add_argument("--send")
    parser.add_argument("--by", default="%DING", help="who asked for it (an alias)")
    parser.add_argument("--accents", action="store_true", help="keep the French accents (PyAlarm on Python 3)")
    args = parser.parse_args(argv)
    try:
        import tango
    except ImportError as exc:
        print("PyTango is not available here (%s): run this on srv11 / srv12 (tools/send_alarm_review.sh)." % exc)
        return 0
    if args.write:
        alarm_list, _ = alarms.read_alarms(tango)
        devices = read_devices(tango)
        receivers = receivers_of(alarm_list)
        subject, text = build(devices, alarm_list, receivers, args.by)
        write_file(args.write, subject, receivers, text)
        print(mask("Subject: %s\nTo: %s\n\n%s" % (subject, receivers, text)))
        return 0
    if args.send:
        subject, receivers, text = read_file(args.send)
        _, book = alarms.read_alarms(tango)
        addresses = alarms.resolve(receivers, book)
        missing = [r for r in receivers.split(",") if r.strip().startswith("%") and not alarms.resolve(r, book)]
        print("receivers: %s -> %d address(es)%s" % (receivers, len(addresses),
                                                     ("; NOT in the PhoneBook: %s" % ", ".join(missing)) if missing
                                                     else ""))
        if not addresses:
            print("NOT SENT: no address")
            return 1
        try:
            reply = alarms.send(tango, DEVICE, subject, text, addresses, ascii_only=not args.accents)
            print("sent through %s (SendMail), answer %r (PyAlarm 7 answers FAILED with smtp even when the mail went "
                  "out: the inboxes tell)" % (DEVICE, reply))
        except Exception as exc:                        # noqa: BLE001
            print("NOT SENT: %s" % mask(alarms.first_line(exc)))
            return 1
        print("mail sent: %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
