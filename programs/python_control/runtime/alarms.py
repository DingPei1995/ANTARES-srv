# -*- coding: utf-8 -*-
"""
Readable, bilingual (English / French) alarm messages from the beamline's PANIC alarms (owner, 2026-12-16: "a more
readable alarm system, not a row of numbers, in English and French").

The alarms themselves are PyAlarm devices on srv10 (I12-M/CA/ALARM.*): a formula per alarm tag, evaluated every
PollingPeriod seconds, sent by email to receivers (%NAME of the PhoneBook). Their own emails are PyAlarm's report:
the formula and the raw values. This module reads the same configuration and values and writes what a person needs:

    Beamline vacuum: pressure too high / Vide de la ligne : pression trop élevée
    Rule: alarm when one of 12 gauges reads above 1.0e-07 mbar (checked every 10 s)
    OVER THE LIMIT:  Penning gauge of the main chamber (CX1): 1.3e-07 mbar (limit 1.0e-07)
    NO VALUE:        Pirani gauge jaull.4, carousel (CX1): NaN: this gauge cannot raise the alarm
    The 10 others are below the limit (6.3e-10 .. 7.8e-09 mbar).

Names: config/alarm_names.json (alarm titles, devices), else data/interface.json (type, section) and the Tango label;
units from Tango. Formulas understood: "<attr> > <limit>" (also <, >=, <=) and
"any([x > <limit> for x in [<attr>, <attr>, ...]])"; any other formula is shown as it is with its values.

Sending: the mail server accepts mail only from srv10 (srv12 2026-12-16: "554 Relay access denied" from srv12), so a
message goes through PyAlarm's SendMail command ([message, subject, receivers], receivers as addresses: the
PhoneBook aliases are resolved here). PyAlarm 7's smtp mail is plain us-ascii: send(..., ascii_only=True) (default)
writes the French accents as plain letters so that they are not garbled.

Nothing here writes to a device or to the Tango database except send(), which only sends one email.
"""
import json
import math
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NAMES_FILE = os.path.join(ROOT, "config", "alarm_names.json")
ATTRIBUTE = re.compile(r"\b[\w.\-]+/[\w.\-]+/[\w.\-]+/[\w.\-]+\b")
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
ANY = re.compile(r"^\s*any\(\s*\[\s*(\w+)\s*(>=|<=|>|<)\s*(%s)\s+for\s+\1\s+in\s+\[([^\]]*)\]\s*\]\s*\)\s*$" % NUMBER)
SIMPLE = re.compile(r"^\s*(%s)\s*(>=|<=|>|<)\s*(%s)\s*$" % (ATTRIBUTE.pattern, NUMBER))
ACTIVE = re.compile(r"^([^:]+):(\w{3} \w{3} +\d+ \d\d:\d\d:\d\d \d{4})")
OPS = {">": lambda v, l: v > l, ">=": lambda v, l: v >= l, "<": lambda v, l: v < l, "<=": lambda v, l: v <= l}
WORDS = {
    "en": {"rule_any": "alarm when one of %d values goes %s %s", "rule_one": "alarm when the value goes %s %s",
           "every": "checked every %s s", "over": "OVER THE LIMIT", "no_value": "NO VALUE",
           "nan": "no value (NaN), it cannot raise this alarm", "unreadable": "cannot be read (%s)",
           "others": "The %d others are on the safe side (%s).", "other_one": "The other one is on the safe side (%s).",
           "all_ok": "All %d values are on the safe side (%s).", "value_ok": "Value now: %s (safe).",
           "limit": "limit", "above": "above", "below": "below", "now": "now", "active": "ACTIVE since %s",
           "quiet": "not active", "receivers": "Sent to", "formula": "Formula (as configured)",
           "values": "Values now", "rule": "Rule", "state": "State"},
    "fr": {"rule_any": "alarme quand l'une des %d valeurs passe %s %s", "rule_one": "alarme quand la valeur passe %s %s",
           "every": "vérifié toutes les %s s", "over": "AU-DELÀ DE LA LIMITE", "no_value": "SANS VALEUR",
           "nan": "pas de valeur (NaN), elle ne peut pas déclencher cette alarme",
           "unreadable": "illisible (%s)", "others": "Les %d autres sont du bon côté (%s).",
           "other_one": "L'autre est du bon côté (%s).", "all_ok": "Les %d valeurs sont du bon côté (%s).",
           "value_ok": "Valeur actuelle : %s (normale).", "limit": "limite", "above": "au-dessus de",
           "below": "en dessous de", "now": "maintenant", "active": "ACTIVE depuis %s", "quiet": "inactive",
           "receivers": "Envoyé à", "formula": "Formule (telle que configurée)", "values": "Valeurs actuelles",
           "rule": "Règle", "state": "État"},
}


def load_names(path=None):
    try:
        with open(path or NAMES_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def load_interface(path=None):
    try:
        with open(path or os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def tagged(lines):
    """{"TAG": "value"} of a PyAlarm property such as AlarmList ["TAG:formula", ...]."""
    out = {}
    for line in lines or []:
        if ":" in str(line):
            tag, value = str(line).split(":", 1)
            out[tag.strip()] = value.strip()
    return out


def conditions(formula):
    """(op, limit, [attributes], kind) of a formula this module understands ("any" or "one"), else None."""
    found = ANY.match(formula or "")
    if found:
        attributes = [a.strip() for a in found.group(4).split(",") if a.strip()]
        if attributes and all(ATTRIBUTE.fullmatch(a) for a in attributes):
            return found.group(2), float(found.group(3)), attributes, "any"
    found = SIMPLE.match(formula or "")
    if found:
        return found.group(2), float(found.group(3)), [found.group(1)], "one"
    return None


def fmt(value, unit=""):
    """A value in the standard format: 1.3e-07 for pressures and other very small or large numbers, else 4 digits."""
    if value is None:
        return "-"
    try:
        x = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(x):
        return "NaN"
    text = ("%.1e" % x) if x and (abs(x) < 1e-3 or abs(x) >= 1e5) else ("%.4g" % x)
    return text + (" " + unit if unit else "")


class Namer(object):
    """Readable names of alarms and of the attributes their formulas read."""

    def __init__(self, names=None, interface=None):
        self.names = load_names() if names is None else names
        interface = load_interface() if interface is None else interface
        self.equipment = {}                              # device (lower case) -> (type, section)
        for entry in (interface.get("equipment") or {}).values():
            for device in entry.get("devices") or []:
                self.equipment.setdefault(device["device"].lower(), (entry.get("type") or "",
                                                                     entry.get("section") or ""))

    def alarm(self, tag, lang, description=""):
        entry = (self.names.get("alarms") or {}).get(tag)
        if entry and entry.get(lang):
            return entry[lang]
        return (description or tag).replace("_", " ")

    def chamber(self, device, lang):
        """Where a device is: "CX1 main chamber", else its section ("C04 monochromator")."""
        device = device.lower()
        entry = (self.names.get("chambers") or {}).get(device)
        if entry and entry.get(lang):
            return entry[lang]
        section = self.equipment.get(device, ("", ""))[1]
        where = ((self.names.get("sections") or {}).get(section) or {}).get(lang)
        return ("%s %s" % (section, where) if where and where != section else section) or "-"

    def device(self, device, lang):
        """A device by itself (state rules): its name in config/alarm_names.json, else type and member."""
        entry = (self.names.get("devices") or {}).get(device.lower())
        if entry and entry.get(lang):
            return entry[lang]
        kind = self.equipment.get(device.lower(), ("", ""))[0]
        words = ((self.names.get("types") or {}).get(kind) or {}).get(lang) or kind
        return ("%s %s" % (words, device.split("/")[-1])) if words else device

    def attribute(self, name, lang, label=""):
        entry = (self.names.get("attributes") or {}).get(name.lower())
        if entry and entry.get(lang):
            return entry[lang]
        device, attribute = name.rsplit("/", 1)
        kind, section = self.equipment.get(device.lower(), ("", ""))
        words = ((self.names.get("types") or {}).get(kind) or {}).get(lang) or kind
        where = ((self.names.get("sections") or {}).get(section) or {}).get(lang) or section
        member = device.split("/")[-1]
        if words:
            text = "%s %s" % (words, member)
            if label and label.lower() not in (attribute.lower(), member.lower()):
                text += ", %s" % label
            return "%s (%s)" % (text, "%s: %s" % (section, where) if where and where != section else section) \
                if section else text
        return name


def evaluate(formula, values):
    """Each attribute of the formula with its state: [(attribute, value, "over" | "ok" | "nan" | "unreadable")],
    and the parsed condition (or None). values: {attribute: value or Exception text}."""
    parsed = conditions(formula)
    rows = []
    for attribute in (parsed[2] if parsed else sorted(set(ATTRIBUTE.findall(formula or "")))):
        value = values.get(attribute)
        if isinstance(value, BaseException) or (isinstance(value, str) and value.startswith("ERROR")):
            rows.append((attribute, value, "unreadable"))
            continue
        try:
            x = float(value)
        except (TypeError, ValueError):
            rows.append((attribute, value, "unreadable" if value is None else "ok"))
            continue
        if math.isnan(x):
            rows.append((attribute, x, "nan"))
        elif parsed and OPS[parsed[0]](x, parsed[1]):
            rows.append((attribute, x, "over"))
        else:
            rows.append((attribute, x, "ok"))
    return rows, parsed


def describe(tag, formula, values, lang="en", namer=None, units=None, labels=None, period=None, active=None,
             description="", receivers=""):
    """The readable text of one alarm in one language (a list of lines)."""
    w, namer = WORDS[lang], namer or Namer()
    c = " : " if lang == "fr" else ": "                  # French puts a space before the colon
    units, labels = units or {}, labels or {}
    rows, parsed = evaluate(formula, values)
    lines = [namer.alarm(tag, lang, description)]
    state = (w["active"] % plain_time(active)) if active else w["quiet"]
    lines.append("  %s%s%s   [%s]" % (w["state"], c, state, tag))
    if parsed:
        op, limit, attributes, kind = parsed
        unit = next((units.get(a) for a in attributes if units.get(a)), "")
        side = w["above"] if op in (">", ">=") else w["below"]
        rule = (w["rule_any"] % (len(attributes), side, fmt(limit, unit))) if kind == "any" \
            else (w["rule_one"] % (side, fmt(limit, unit)))
        if period:
            rule += " (%s)" % (w["every"] % fmt(period))
        lines.append("  %s%s%s" % (w["rule"], c, rule))
        over = [r for r in rows if r[2] == "over"]
        bad = [r for r in rows if r[2] in ("nan", "unreadable")]
        ok = [r for r in rows if r[2] == "ok"]
        for attribute, value, _ in over:
            lines.append("  %s%s%s = %s (%s %s)" % (w["over"], c, namer.attribute(attribute, lang, labels.get(attribute)),
                                                   fmt(value, units.get(attribute, "")), w["limit"],
                                                   fmt(limit, units.get(attribute, ""))))
        for attribute, value, kind_ in bad:
            why = w["nan"] if kind_ == "nan" else w["unreadable"] % str(value)[:80]
            lines.append("  %s%s%s%s%s" % (w["no_value"], c, namer.attribute(attribute, lang, labels.get(attribute)),
                                              c, why))
        if ok:
            xs = [float(r[1]) for r in ok if isinstance(r[1], (int, float))]
            span = ("%s .. %s" % (fmt(min(xs)), fmt(max(xs), unit))) if len(xs) > 1 else fmt(xs[0], unit) \
                if xs else "-"
            if kind == "one":
                lines.append("  " + w["value_ok"] % fmt(ok[0][1], units.get(ok[0][0], "")))
            elif not over and not bad:
                lines.append("  " + w["all_ok"] % (len(ok), span))
            elif len(ok) == 1:
                lines.append("  " + w["other_one"] % span)
            else:
                lines.append("  " + w["others"] % (len(ok), span))
    else:
        lines.append("  %s%s%s" % (w["formula"], c, formula))
        lines.append("  %s%s%s" % (w["values"], c, ", ".join("%s = %s" % (
            namer.attribute(a, lang, labels.get(a)), fmt(v, units.get(a, ""))) for a, v, _ in rows) or "-"))
    if receivers:
        lines.append("  %s%s%s" % (w["receivers"], c, receivers))
    return lines


def plain_time(text):
    """"Mon Dec  7 13:58:37 2026" (PyAlarm, time.ctime) -> "2026-12-07 13:58:37"; anything else as it is."""
    import time
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.strptime(" ".join(str(text).split()), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return str(text)


def ascii_text(text):
    """French accents as plain letters (PyAlarm 7's smtp mail is plain us-ascii): "élevée" -> "elevee"."""
    text = text.replace("œ", "oe").replace("Œ", "OE").replace("«", '"').replace("»", '"').replace("’", "'")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


# ---- reading the alarms on Tango (PyTango given as `tango`) ---------------------------------------------------------
def first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


def phonebook(lines):
    out = {}
    for line in lines or []:
        if ":" in str(line):
            name, value = str(line).split(":", 1)
            out[name.strip().upper()] = value.strip()
    return out


def resolve(receivers, book):
    """"%STEPHANE,%DING,a@b.c" -> ["s...@...", "d...@...", "a@b.c"]; unknown aliases and actions are left out."""
    out = []
    for item in str(receivers or "").split(","):
        item = item.strip()
        if not item:
            continue
        if item.startswith("%"):
            value = book.get(item.upper(), "")
            out += resolve(value, book) if value and "%" in value else \
                [v.strip() for v in value.split(",") if "@" in v]
        elif "@" in item:
            out.append(item)
    seen = set()
    return [a for a in out if not (a.lower() in seen or seen.add(a.lower()))]


def read_alarms(tango, pattern="i12-m/ca/alarm*"):
    """Every alarm of the PyAlarm devices: [{"device", "tag", "formula", "receivers", "severity", "description",
    "period", "active", "values": {attr: value or "ERROR ..."}, "units": {}, "labels": {}}], and the PhoneBook."""
    db = tango.Database()
    try:
        names = list(db.get_device_exported_for_class("PyAlarm"))
    except Exception:                                   # noqa: BLE001
        names = list(db.get_device_exported(pattern))
    book = {}
    try:
        book.update(phonebook(db.get_property("PANIC", ["PhoneBook"]).get("PhoneBook", [])))
    except Exception:                                   # noqa: BLE001
        pass
    out = []
    for name in sorted({n for n in names if n.lower().startswith(pattern.rstrip("*").lower())}, key=str.lower):
        try:
            proxy = tango.DeviceProxy(name)
            props = proxy.get_property(["AlarmList", "AlarmReceivers", "AlarmSeverities", "AlarmDescriptions",
                                        "PollingPeriod"])
            try:                                        # "TAG:Fri Oct 30 12:38:22 2026:formula"
                active = {}
                for line in proxy.read_attribute("ActiveAlarms").value or []:
                    found = ACTIVE.match(str(line))
                    if found:
                        active[found.group(1)] = found.group(2)
            except Exception:                           # noqa: BLE001
                active = {}
            if not book:
                try:
                    book.update(phonebook(proxy.read_attribute("PhoneBook").value or []))
                except Exception:                       # noqa: BLE001
                    pass
        except Exception:                               # noqa: BLE001
            continue
        period = (list(props.get("PollingPeriod", [])) or [None])[0]
        receivers, severities, texts = (tagged(props.get(k)) for k in
                                        ("AlarmReceivers", "AlarmSeverities", "AlarmDescriptions"))
        for tag, formula in tagged(props.get("AlarmList")).items():
            values, units, labels = {}, {}, {}
            for attribute in sorted(set(ATTRIBUTE.findall(formula))):
                device, attr = attribute.rsplit("/", 1)
                try:
                    dp = tango.DeviceProxy(device)
                    values[attribute] = dp.read_attribute(attr).value
                    try:
                        config = dp.get_attribute_config(attr)
                        units[attribute] = "" if str(config.unit) in ("No unit", "None") else str(config.unit)
                        labels[attribute] = str(config.label)
                    except Exception:                   # noqa: BLE001
                        pass
                except Exception as exc:                # noqa: BLE001
                    values[attribute] = "ERROR %s" % first_line(exc)
            out.append({"device": name, "tag": tag, "formula": formula, "receivers": receivers.get(tag, ""),
                        "severity": severities.get(tag, ""), "description": texts.get(tag, ""), "period": period,
                        "active": active.get(tag), "values": values, "units": units, "labels": labels})
    return out, book


def bilingual(alarm, namer=None):
    """English then French text of one alarm read by read_alarms."""
    namer = namer or Namer()
    blocks = []
    for lang in ("en", "fr"):
        blocks.append("\n".join(describe(alarm["tag"], alarm["formula"], alarm["values"], lang, namer,
                                         alarm.get("units"), alarm.get("labels"), alarm.get("period"),
                                         alarm.get("active"), alarm.get("description"), alarm.get("receivers"))))
    return blocks


SENT_TO = "Sent to / Envoye a : %s\n(one email each / un courriel chacun)\n\n"


def send(tango, device, subject, text, addresses, ascii_only=True, receivers=None):
    """The email through PyAlarm's SendMail of `device` ([message, subject, receivers]), ONE PER RECEIVER (owner,
    2026-12-16): PyAlarm writes only the first receiver in the "To" field (msg['To'] = receivers[0]), so with one
    email each every person sees their own address there. With several receivers the text starts with all of them
    ("Sent to / Envoye a"), as `receivers` (the aliases, e.g. "%STEPHANE,%PAVEL,%JOSE,%DING") or the addresses.
    Returns the device's answers, one per receiver (PyAlarm 7 answers 'FAILED' with smtp even when the mail went out:
    the inbox tells). A receiver refused by the device does not stop the others; the first error is raised after."""
    if not addresses:
        raise ValueError("no receiver address")
    if len(addresses) > 1:
        names = [r.strip() for r in str(receivers or "").split(",") if r.strip()] or list(addresses)
        text = SENT_TO % ", ".join(names) + text
    if ascii_only:
        subject, text = ascii_text(subject), ascii_text(text)
    proxy, replies, error = tango.DeviceProxy(device), [], None
    for address in addresses:
        try:
            replies.append(proxy.command_inout("SendMail", [text, subject, address]))
        except Exception as exc:                        # noqa: BLE001
            error = error or exc
            replies.append("ERROR %s" % first_line(exc))
    if error is not None and all(str(r).startswith("ERROR") for r in replies):
        raise error
    return replies
