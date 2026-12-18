# -*- coding: utf-8 -*-
"""
The ANTARES alarm notifier (owner, 2026-12-16): readable alarm emails in a fixed format, English and French, never a
stream of the same email. NOT STARTED: config/alarm_rules.json has "enabled": false and every rule "proposed" (the
limits are to be decided first; the proposals go out in the review email of tools/send_alarm_review.sh).

    python -m runtime.alarm_notifier                     refuses while not enabled (says so)
    python -m runtime.alarm_notifier --dry-run --once --include-proposed [--html out.html]
                                                         reads once and prints the email it would send; sends nothing
    python -m runtime.alarm_notifier --dry-run --simulate readings.json --include-proposed   the same on given values

What it watches: the rules of config/alarm_rules.json, read directly on Tango from srv11 / srv12 (not PyAlarm's
formulas: every rule has a normal value, a warning and an alarm limit). Each rule is one CATEGORY:

  - an episode starts when a reading of the rule is bad for confirm_polls readings in a row (30 s): ONE email;
  - while it lasts, nothing more, except ONE email if it gets worse (yellow -> red) and, if reminder_min > 0, a
    reminder after that time;
  - it ends after clear_polls readings in a row back to normal (5 min): ONE "back to normal" email with how long it
    lasted, the worst reading and how many returns across the limit were not sent;
  - a new problem within reopen_within_min after the end continues the same episode (no email unless worse);
  - at most max_emails_per_day_per_rule emails per rule and day, whatever happens.
  Several rules in the same reading: one email.

The fixed format, per abnormal reading: chamber | device | reading now (bold, RED beyond the alarm limit, YELLOW
beyond the warning limit or no value, with how far it is from normal) | normal (GREEN). HTML with colours when it can
be sent as HTML (send.method "smtp", once IT allows srv11 / srv12 to send through the mail server); through PyAlarm
(send.method "pyalarm", the only sender accepted now) plain text with the same columns and markers *** RED ***,
* YELLOW *, [OK].
"""
import argparse
import datetime
import html
import json
import logging
import math
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from runtime import alarms                                               # noqa: E402

RULES_FILE = os.path.join(ROOT, "config", "alarm_rules.json")
STATE_FILE = os.environ.get("ANTARES_ALARM_STATE") or os.path.join(os.path.expanduser("~"),
                                                                    ".antares_alarm_notifier.json")
RANK = {"ok": 0, "no_value": 1, "warning": 1, "alarm": 2}
COLOURS = {"alarm": ("#b00020", "#fde2e1"), "warning": ("#8a5a00", "#fff3cd"), "no_value": ("#8a5a00", "#fff3cd"),
           "ok": ("#1e7e34", "#e6f4ea")}
log = logging.getLogger("antares.alarm_notifier")
WORDS = {
    "en": {"chamber": "Chamber", "device": "Device", "now": "Reading now", "normal": "Normal",
           "start": "ALARM", "start_warning": "WARNING", "worse": "WORSE", "recovered": "BACK TO NORMAL", "reminder": "STILL ACTIVE",
           "red": "RED", "yellow": "YELLOW", "no_value": "no value", "unreadable": "cannot be read",
           "times": "x%s the normal", "below_normal": "below %s", "above_normal": "above %s",
           "limits": "warning %s, alarm %s", "limits_label": "Limits", "since": "since %s", "lasted": "Back to normal after %s; worst reading "
           "%s; %d return(s) across the limit were not sent.", "others": "Other readings of this rule: all normal.",
           "next": "No other email for this rule unless it gets worse or is back to normal.",
           "cap": "Daily limit reached for this rule: no more email today.",
           "state_now": "state %s", "state_normal": "state %s"},
    "fr": {"chamber": "Enceinte", "device": "Appareil", "now": "Lecture actuelle", "normal": "Normal",
           "start": "ALARME", "start_warning": "AVERTISSEMENT", "worse": "AGGRAVATION", "recovered": "RETOUR À LA NORMALE", "reminder": "TOUJOURS ACTIVE",
           "red": "ROUGE", "yellow": "JAUNE", "no_value": "aucune valeur", "unreadable": "illisible",
           "times": "x%s la normale", "below_normal": "en dessous de %s", "above_normal": "au-dessus de %s",
           "limits": "avertissement %s, alarme %s", "limits_label": "Limites", "since": "depuis %s", "lasted": "Retour à la normale après %s ; "
           "pire lecture %s ; %d retour(s) au-delà de la limite non envoyé(s).",
           "others": "Autres lectures de cette règle : toutes normales.",
           "next": "Plus aucun courriel pour cette règle, sauf aggravation ou retour à la normale.",
           "cap": "Limite quotidienne atteinte pour cette règle : plus de courriel aujourd'hui.",
           "state_now": "état %s", "state_normal": "état %s"},
}


def load_config(path=None):
    with open(path or RULES_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ---- one rule ------------------------------------------------------------------------------------------------------
class Rule(object):
    def __init__(self, spec):
        self.spec = spec
        self.id = spec["id"]
        self.status = spec.get("status", "proposed")
        self.title = spec.get("title") or {"en": self.id, "fr": self.id}
        self.kind = "state" if spec.get("quantity") == "state" else "value"
        self.unit = spec.get("unit", "")
        self.direction = spec.get("direction", "above")
        self.keys = list(spec.get("devices") if self.kind == "state" else spec.get("attributes") or [])
        self.no_value = spec.get("no_value", "warning")

    def level(self, value):
        """ok / warning / alarm / no_value of one reading."""
        if self.kind == "state":
            if value is None or str(value).startswith("ERROR"):
                return "ok" if self.no_value == "ignore" else "no_value"
            state = str(value).upper()
            for level in ("alarm", "warning"):
                if state in [s.upper() for s in (self.spec.get("states") or {}).get(level, [])]:
                    return level
            return "ok"
        try:
            x = float(value)
        except (TypeError, ValueError):
            x = float("nan")
        if math.isnan(x):
            return "ok" if self.no_value == "ignore" else "no_value"
        bad = (lambda limit: x >= limit) if self.direction == "above" else (lambda limit: x <= limit)
        if self.spec.get("alarm") is not None and bad(float(self.spec["alarm"])):
            return "alarm"
        if self.spec.get("warning") is not None and bad(float(self.spec["warning"])):
            return "warning"
        return "ok"

    def levels(self, readings):
        return {k: self.level(readings.get(k)) for k in self.keys}

    def normal_text(self, lang):
        w = WORDS[lang]
        if self.kind == "state":
            return w["state_normal"] % self.spec.get("normal_state", "ON")
        normal = self.spec.get("normal")
        if normal is None:
            return "-"
        side = "below_normal" if self.direction == "above" else "above_normal"
        return w[side] % alarms.fmt(normal, self.unit)

    def deviation(self, value, lang):
        """How far from normal: "x26 the normal" (value rules), or ""."""
        normal = self.spec.get("normal")
        try:
            x = float(value)
        except (TypeError, ValueError):
            return ""
        if self.kind == "state" or not normal or math.isnan(x) or x <= 0:
            return ""
        factor = x / float(normal) if self.direction == "above" else float(normal) / x
        return WORDS[lang]["times"] % ("%.2g" % factor) if factor >= 1.5 else ""


def rules_of(config, include_proposed=False):
    return [Rule(r) for r in config.get("rules") or [] if include_proposed or r.get("status") == "active"]


# ---- the episodes --------------------------------------------------------------------------------------------------
class Notifier(object):
    """The state machine of the episodes, one per rule; step() gives the events of one reading."""

    def __init__(self, config, rules, state=None):
        self.timing = dict({"confirm_polls": 3, "clear_polls": 30, "reopen_within_min": 30, "reminder_min": 0,
                            "max_emails_per_day_per_rule": 6}, **(config.get("timing") or {}))
        self.rules = rules
        self.state = state if state is not None else {}

    def _rule_state(self, rule):
        return self.state.setdefault(rule.id, {"bad": 0, "ok": 0, "episode": None, "day": "", "emails": 0})

    def _allowed(self, st, now):
        day = datetime.date.fromtimestamp(now).isoformat()
        if st["day"] != day:
            st["day"], st["emails"] = day, 0
        return st["emails"] < int(self.timing["max_emails_per_day_per_rule"])

    def step(self, readings, now=None):
        """[event] for this reading; event: {"rule", "kind": start / worse / reminder / recovered, "levels",
        "episode", "cap_reached"}."""
        now = time.time() if now is None else now
        events = []
        for rule in self.rules:
            st = self._rule_state(rule)
            levels = rule.levels(readings)
            worst = max(levels.values(), key=lambda l: RANK[l]) if levels else "ok"
            if worst == "ok":
                st["ok"], st["bad"] = st["ok"] + 1, 0
            else:
                st["bad"], st["ok"] = st["bad"] + 1, 0
            ep = st["episode"]
            kind = None
            if ep and not ep.get("ended"):
                if worst == "ok":
                    if st["ok"] == 1:
                        ep["crossings"] = ep.get("crossings", 0) + 1
                    if st["ok"] >= int(self.timing["clear_polls"]):
                        ep["ended"] = now
                        kind = "recovered"
                else:
                    self._track(rule, ep, readings, levels)
                    if RANK[worst] > RANK[ep["level"]] and st["bad"] >= int(self.timing["confirm_polls"]):
                        ep["level"] = worst
                        kind = "worse"
                    elif float(self.timing["reminder_min"]) > 0 and \
                            now - ep.get("last_sent", ep["since"]) >= 60 * float(self.timing["reminder_min"]):
                        kind = "reminder"
            elif worst != "ok" and st["bad"] >= int(self.timing["confirm_polls"]):
                if ep and ep.get("ended") and now - ep["ended"] < 60 * float(self.timing["reopen_within_min"]):
                    ep["ended"] = None                  # the same episode goes on: an email only if worse
                    ep["crossings"] = ep.get("crossings", 0) + 1
                    self._track(rule, ep, readings, levels)
                    if RANK[worst] > RANK[ep["level"]]:
                        ep["level"] = worst
                        kind = "worse"
                else:
                    ep = st["episode"] = {"since": now, "level": worst, "crossings": 0, "worst": {}}
                    self._track(rule, ep, readings, levels)
                    kind = "start"
            if kind:
                if not self._allowed(st, now):
                    ep["suppressed"] = ep.get("suppressed", 0) + 1
                    continue
                st["emails"] += 1
                ep["last_sent"] = now
                events.append({"rule": rule, "kind": kind, "levels": levels, "episode": dict(ep),
                               "cap_reached": st["emails"] >= int(self.timing["max_emails_per_day_per_rule"])})
        return events

    @staticmethod
    def _track(rule, ep, readings, levels):
        """The worst reading of the episode, per key."""
        for key, level in levels.items():
            if level == "ok":
                continue
            value = readings.get(key)
            old = ep["worst"].get(key)
            try:
                if old is None or (rule.kind == "value" and not math.isnan(float(value)) and (
                        float(value) > float(old) if rule.direction == "above" else float(value) < float(old))):
                    ep["worst"][key] = value
            except (TypeError, ValueError):
                ep["worst"].setdefault(key, value)


# ---- the email -----------------------------------------------------------------------------------------------------
def _value_text(rule, value, lang):
    w = WORDS[lang]
    if rule.kind == "state":
        return w["unreadable"] if value is None or str(value).startswith("ERROR") else w["state_now"] % value
    try:
        x = float(value)
    except (TypeError, ValueError):
        return w["unreadable"]
    return w["no_value"] + " (NaN)" if math.isnan(x) else alarms.fmt(x, rule.unit)


def rows_of(event, readings, namer, lang):
    """[(level, chamber, device, reading, deviation, normal)]: the abnormal readings first, worst first."""
    rule, rows = event["rule"], []
    for key, level in sorted(event["levels"].items(), key=lambda kv: -RANK[kv[1]]):
        if level == "ok" and event["kind"] != "recovered":
            continue
        device = key if rule.kind == "state" else key.rsplit("/", 1)[0]
        name = namer.device(device, lang) if rule.kind == "state" else namer.attribute(key, lang)
        name = re.sub(r"\s*\([^()]*\)$", "", name)        # "(CX1)", "(C04: monochromator)": the chamber column says it
        value = readings.get(key)
        member = device.split("/")[-1]
        rows.append((level, namer.chamber(device, lang), name if name.endswith(member) else "%s [%s]" % (name, member),
                     _value_text(rule, value, lang), rule.deviation(value, lang), rule.normal_text(lang)))
    return rows


def subject_of(events, readings, namer):
    worst = max(events, key=lambda e: (RANK[max(e["levels"].values(), key=lambda l: RANK[l])]
                                       if e["kind"] != "recovered" else -1))
    kind = worst["kind"]
    level = max(worst["levels"].values(), key=lambda l: RANK[l])
    colour = "BACK TO NORMAL" if kind == "recovered" else ("RED" if level == "alarm" else "YELLOW")
    first = rows_of(worst, readings, namer, "en")
    where = ("%s: %s %s" % (first[0][1], first[0][2].split(" [")[0], first[0][3])) if first and kind != "recovered" \
        else ""
    more = " (+%d)" % (len(events) - 1) if len(events) > 1 else ""
    return "[ANTARES] %s | %s / %s%s%s" % (colour, worst["rule"].title["en"], worst["rule"].title["fr"],
                                          (" | " + where) if where else "", more)


def text_of(events, readings, namer=None, langs=("en", "fr"), banner=True):
    """The plain-text email (PyAlarm): English, then French; markers for the colours."""
    namer = namer or alarms.Namer()
    out = []
    for lang in langs:
        w = WORDS[lang]
        c = " : " if lang == "fr" else ": "              # French puts a space before the colon
        if banner:
            out += ["=" * 78, "ENGLISH" if lang == "en" else "FRANCAIS", "=" * 78]
        for event in events:
            rule, ep = event["rule"], event["episode"]
            out.append("")
            out.append("%s - %s (%s)" % (_heading(event, lang), rule.title[lang],
                                         w["since"] % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ep["since"]))))
            for level, chamber, device, reading, deviation, normal in rows_of(event, readings, namer, lang):
                # one field per line, the label first (owner, 2026-12-16): PyAlarm sends plain text, shown in a
                # proportional font, where columns made of spaces never line up
                tag = {"alarm": w["red"], "warning": w["yellow"], "no_value": w["yellow"]}.get(level, "OK")
                mark = ("*** %s ***" if level == "alarm" else "* %s *" if level != "ok" else "%s") % reading
                out.append("")
                out.append("  [%s]" % tag)
                out.append("    %s%s%s" % (w["chamber"], c, chamber))
                out.append("    %s%s%s" % (w["device"], c, device))
                out.append("    %s%s%s%s" % (w["now"], c, mark, ("   (%s)" % deviation) if deviation else ""))
                out.append("    %s%s%s" % (w["normal"], c, normal))
            out.append("")
            if rule.kind == "value":
                out.append("  %s%s%s" % (w["limits_label"], c, w["limits"] % (alarms.fmt(rule.spec.get("warning"), rule.unit),
                                                                          alarms.fmt(rule.spec.get("alarm"), rule.unit))))
            if event["kind"] == "recovered":
                out.append("  " + _lasted(event, lang))
            else:
                if any(l == "ok" for l in event["levels"].values()):
                    out.append("  " + w["others"])
                out.append("  " + w["next"])
            if event.get("cap_reached"):
                out.append("  " + w["cap"])
        out.append("")
    return "\n".join(out)


def _heading(event, lang):
    """ALARM (red) or WARNING (yellow) for a start; WORSE, STILL ACTIVE, BACK TO NORMAL otherwise."""
    level = max(event["levels"].values(), key=lambda l: RANK[l])
    if event["kind"] == "start" and level != "alarm":
        return WORDS[lang]["start_warning"]
    return WORDS[lang][event["kind"]]


def _lasted(event, lang):
    ep, rule = event["episode"], event["rule"]
    minutes = max(0, (ep.get("ended") or time.time()) - ep["since"]) / 60.0
    span = "%.0f min" % minutes if minutes < 120 else "%.1f h" % (minutes / 60)
    worst = ", ".join(_value_text(rule, v, lang) for v in ep.get("worst", {}).values()) or "-"
    return WORDS[lang]["lasted"] % (span, worst, max(0, ep.get("crossings", 0) - 1))


def html_of(events, readings, namer=None):
    """The HTML email: the same columns, the reading bold in red / yellow, the normal in green."""
    namer = namer or alarms.Namer()
    e = html.escape
    parts = ["<html><body style=\"font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222\">"]
    for lang in ("en", "fr"):
        w = WORDS[lang]
        parts.append("<h3 style=\"margin:18px 0 6px\">%s</h3>" % ("English" if lang == "en" else "Français"))
        for event in events:
            rule, ep = event["rule"], event["episode"]
            level = max(event["levels"].values(), key=lambda l: RANK[l])
            head = COLOURS["ok" if event["kind"] == "recovered" else level][0]
            parts.append("<p style=\"margin:10px 0 4px\"><b style=\"color:%s\">%s</b> &mdash; <b>%s</b> "
                         "<span style=\"color:#666\">(%s)</span></p>" % (
                             head, e(_heading(event, lang)), e(rule.title[lang]),
                             e(w["since"] % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ep["since"])))))
            parts.append("<table style=\"border-collapse:collapse\" cellpadding=\"6\">")
            parts.append("<tr style=\"background:#f2f2f2;text-align:left\">%s</tr>" % "".join(
                "<th style=\"border:1px solid #ddd\">%s</th>" % e(w[k]) for k in ("chamber", "device", "now", "normal")))
            for lvl, chamber, device, reading, deviation, normal in rows_of(event, readings, namer, lang):
                fg, bg = COLOURS[lvl]
                now_cell = "<b style=\"color:%s\">%s</b>%s" % (fg, e(reading), (
                    " <span style=\"color:%s\">(%s)</span>" % (fg, e(deviation))) if deviation else "")
                parts.append("<tr><td style=\"border:1px solid #ddd\">%s</td><td style=\"border:1px solid #ddd\">%s"
                             "</td><td style=\"border:1px solid #ddd;background:%s\">%s</td><td style=\"border:1px solid "
                             "#ddd;color:#1e7e34;font-weight:bold\">%s</td></tr>"
                             % (e(chamber), e(device), bg, now_cell, e(normal)))
            parts.append("</table>")
            notes = []
            if rule.kind == "value":
                notes.append(w["limits"] % (alarms.fmt(rule.spec.get("warning"), rule.unit),
                                            alarms.fmt(rule.spec.get("alarm"), rule.unit)))
            notes.append(_lasted(event, lang) if event["kind"] == "recovered" else w["next"])
            if event.get("cap_reached"):
                notes.append(w["cap"])
            parts.append("<p style=\"color:#666;margin:4px 0 12px\">%s</p>" % "<br>".join(e(n) for n in notes))
    parts.append("</body></html>")
    return "\n".join(parts)


# ---- reading and sending -------------------------------------------------------------------------------------------
def read_all(tango, rules, timeout_ms=3000, proxies=None):
    """{attribute or device: value / state, or "ERROR ..."} of every rule, read now."""
    out = {}
    if proxies is None:
        proxies = {}
    for rule in rules:
        for key in rule.keys:
            device, attribute = (key, None) if rule.kind == "state" else key.rsplit("/", 1)
            try:
                proxy = proxies.get(device)
                if proxy is None:
                    proxy = proxies[device] = tango.DeviceProxy(device)
                    try:
                        proxy.set_timeout_millis(timeout_ms)
                    except AttributeError:              # a test double
                        pass
                out[key] = str(proxy.state()) if attribute is None else proxy.read_attribute(attribute).value
            except Exception as exc:                    # noqa: BLE001
                proxies.pop(device, None)               # reconnect cleanly on the next poll
                out[key] = "ERROR %s" % alarms.first_line(exc)
    return out


SENDMAIL = "/usr/sbin/sendmail"


def mime_message(subject, text, body_html, to, sender=None):
    """An email with the plain text and the HTML (the mail program shows the HTML: the colours)."""
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    message = MIMEMultipart("alternative")
    message["Subject"], message["To"] = subject, ", ".join(to)
    if sender:
        message["From"] = sender
    message.attach(MIMEText(text, "plain", "utf-8"))
    message.attach(MIMEText(body_html, "html", "utf-8"))
    return message


def sendmail(message, to, sender=None, program=SENDMAIL, timeout=60):
    """Hand an email to this computer's own mail program (sendmail / postfix), which forwards it the way IT set it
    up (2026-12-16: whether that reaches the inboxes from srv12 is tested by tools/test_html_mail.sh)."""
    import subprocess
    args = [program, "-oi"] + (["-f", sender] if sender else []) + ["--"] + list(to)
    done = subprocess.run(args, input=message.as_bytes(), capture_output=True, timeout=timeout)
    if done.returncode != 0:
        raise RuntimeError("%s answered %s: %s" % (program, done.returncode,
                                                   (done.stderr or done.stdout).decode("utf-8", "replace").strip()))
    return "handed to %s" % program


def send(config, subject, text, body_html, tango=None):
    """Send one email the way config["send"] says. Returns a short text of what was done. Methods: "pyalarm" (plain
    text through PyAlarm's SendMail: works now), "sendmail" (HTML through this computer's mail program), "smtp"
    (HTML directly to smtp_host: refused from srv12 on 2026-12-16)."""
    spec = config.get("send") or {}
    method = spec.get("method", "pyalarm")
    if method in ("smtp", "sendmail"):
        to = alarms.resolve(spec.get("receivers", ""), alarms.read_alarms(tango)[1]) if tango is not None else \
            [a.strip() for a in spec.get("addresses", "").split(",") if a.strip()]
        if not to:
            raise ValueError("no receiver address")
        if method == "sendmail":
            message = mime_message(subject, text, body_html, to, spec.get("from") or None)
            return "%s (HTML) to %d address(es)" % (sendmail(message, to, spec.get("from") or None,
                                                             spec.get("sendmail") or SENDMAIL), len(to))
        import smtplib
        if not spec.get("smtp_host") or not spec.get("from"):
            raise ValueError("send.method smtp needs smtp_host and from")
        message = mime_message(subject, text, body_html, to, spec["from"])
        server = smtplib.SMTP(spec["smtp_host"], int(spec.get("smtp_port", 25)), timeout=20)
        try:
            server.sendmail(spec["from"], to, message.as_string())
        finally:
            server.quit()
        return "sent by smtp (HTML) to %d address(es)" % len(to)
    _, book = alarms.read_alarms(tango)
    addresses = alarms.resolve(spec.get("receivers", ""), book)
    reply = alarms.send(tango, spec.get("device", "i12-m/ca/alarm.1-antares-60"), subject, text, addresses,
                        receivers=spec.get("receivers"))
    return "sent through PyAlarm SendMail, one email to each of %d address(es), answers %r" % (len(addresses), reply)


def load_state(path=STATE_FILE):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(state, path=STATE_FILE):
    import socket
    tmp = "%s.%s.%d.tmp" % (path, socket.gethostname().split(".")[0], os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1)
    os.replace(tmp, path)


LOCK_FILE = os.path.join(os.path.expanduser("~"), ".antares_alarm_notifier.lock")


def _acquire_lock(path=LOCK_FILE, stale_s=120.0):
    """Cross-host single-instance lock on the shared home folder. Returns token or None if held by another live run."""
    import secrets
    import socket
    host = socket.gethostname().split(".")[0]
    token = secrets.token_hex(8)
    now = time.time()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            owner = json.load(fh)
    except (OSError, ValueError):
        owner = None
    if owner and now - float(owner.get("beat", 0)) < stale_s:
        if owner.get("host") != host:
            return None
        try:
            os.kill(int(owner.get("pid", 0)), 0)
            return None
        except (TypeError, ValueError, OSError):
            pass
    info = {"token": token, "host": host, "pid": os.getpid(), "beat": now}
    tmp = "%s.%s.%d.tmp" % (path, host, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    os.replace(tmp, path)
    return token


def _beat_lock(token, path=LOCK_FILE):
    import socket
    host = socket.gethostname().split(".")[0]
    try:
        with open(path, "r", encoding="utf-8") as fh:
            owner = json.load(fh)
        if owner.get("token") != token:
            return False
        owner["beat"] = time.time()
        tmp = "%s.%s.%d.tmp" % (path, host, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(owner, fh)
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):
        return False


def _release_lock(token, path=LOCK_FILE):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            owner = json.load(fh)
        if owner.get("token") == token:
            os.remove(path)
    except (OSError, ValueError):
        pass


def main(argv=None):
    import copy
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--rules", default=RULES_FILE)
    parser.add_argument("--dry-run", action="store_true", help="never send: print the email")
    parser.add_argument("--once", action="store_true", help="one reading, then stop")
    parser.add_argument("--include-proposed", action="store_true", help="also the rules not decided yet (previews)")
    parser.add_argument("--simulate", help="a JSON file {attribute or device: value} instead of Tango")
    parser.add_argument("--html", help="write the HTML email there too")
    parser.add_argument("--confirm-now", action="store_true", help="previews: an episode starts at the first reading")
    args = parser.parse_args(argv)
    config = load_config(args.rules)
    if not config.get("enabled") and not args.dry_run:
        print("The alarm notifier is NOT enabled (config/alarm_rules.json: \"enabled\": false; the limits are not "
              "decided yet). Nothing started, nothing sent. Previews: --dry-run --once --include-proposed.")
        return 0
    rules = rules_of(config, args.include_proposed)
    if not rules:
        print("No rule in use (status 'active') in %s: nothing to watch." % args.rules)
        return 0
    if args.confirm_now:
        config = dict(config, timing=dict(config.get("timing") or {}, confirm_polls=1))
    lock_token = None
    if not args.dry_run and not args.once:
        lock_token = _acquire_lock()
        if lock_token is None:
            print("Another alarm notifier instance is already running (lock: %s)." % LOCK_FILE)
            return 0
    notifier = Notifier(config, rules, {} if args.dry_run else load_state())
    tango = None
    if not args.simulate:
        import tango                                    # noqa: F811
    namer = alarms.Namer()
    proxies = {}
    try:
        while True:
            if lock_token is not None:
                _beat_lock(lock_token)
            if args.simulate:
                with open(args.simulate, "r", encoding="utf-8") as fh:
                    readings = json.load(fh)
            else:
                readings = read_all(tango, rules, proxies=proxies)
            prev_state = copy.deepcopy(notifier.state) if not args.dry_run else None
            events = sorted(notifier.step(readings), key=lambda ev: (ev["kind"] == "recovered", -max(
                RANK[l] for l in ev["levels"].values())))
            if events:
                subject, text, body = subject_of(events, readings, namer), text_of(events, readings, namer), \
                    html_of(events, readings, namer)
                if args.html:
                    with open(args.html, "w", encoding="utf-8") as fh:
                        fh.write(body)
                if args.dry_run:
                    print("Subject: %s\n\n%s" % (subject, text))
                else:
                    try:
                        log.info("%s: %s", subject, send(config, subject, text, body, tango))
                        save_state(notifier.state)
                    except Exception as exc:            # noqa: BLE001 (keep previous state so the next poll retries)
                        log.error("not sent: %s (%s)", subject, exc)
                        notifier.state = prev_state
            elif args.once and args.dry_run:
                print("No rule is outside its limits now: no email.")
            elif not args.dry_run:
                save_state(notifier.state)
            if args.once:
                return 0
            time.sleep(float(notifier.timing.get("poll_s", 10)))
    finally:
        if lock_token is not None:
            _release_lock(lock_token)


if __name__ == "__main__":
    sys.exit(main())
