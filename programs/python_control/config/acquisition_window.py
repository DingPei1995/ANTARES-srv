# -*- coding: utf-8 -*-
"""
Reads config/acquisition_window.json: the cards of the Data acquisition window and the sections of its list on the
left (owner, 2026-12-17: changed without touching the code; ui/acquisition.py uses it). No Qt here.

    load(path=None) -> {"cards": [card, ...], "sections": [{"title", "staff", "keys"}], "problem": text or None}
    card = {"key", "title", "text", "nav", "facts", "staff", "analyser"}   (missing keys: None / False)

A file that cannot be read gives the FALLBACK below (the same cards, without their texts: the scans' own titles and
descriptions are shown) and "problem" says why; the window shows it in its log line and the program keeps running.
"""
import json
import logging
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "acquisition_window.json")
SPECIAL = ("@analyser", "@custom", "@viewer", "@format")     # the cards that are not scans

# Only used when the file is broken: which cards, which are staff only, which drive the analyser.
FALLBACK = {
    "cards": [{"key": "@analyser", "title": "Analyser (GenAcqTE.vi)"},
              {"key": "spem", "analyser": True}, {"key": "focus", "analyser": True},
              {"key": "map_cut", "analyser": True}, {"key": "photon_energy", "analyser": True},
              {"key": "@custom", "title": "Scan sequence (combine scans)"},
              {"key": "beamline_alignment"},
              {"key": "@viewer", "title": "Data viewer"}, {"key": "@format", "title": "Data format"},
              {"key": "motor_scan", "staff": True, "analyser": True},
              {"key": "sigray_mcp", "staff": True}, {"key": "beamline_scan", "staff": True}],
    "sections": [{"title": "Measurements", "keys": ["spem", "focus", "map_cut", "photon_energy", "@custom"]},
                 {"title": "Beamline and analyser", "keys": ["beamline_alignment", "@analyser"]},
                 {"title": "Data", "keys": ["@format", "@viewer"]},
                 {"title": "Staff only", "staff": True, "keys": ["motor_scan", "sigray_mcp", "beamline_scan"]}],
}


def _card(raw):
    if not isinstance(raw, dict) or not str(raw.get("key") or "").strip():
        raise ValueError("every card needs a 'key': %r" % (raw,))
    card = {"key": str(raw["key"]).strip()}
    for name in ("title", "text", "nav", "facts"):
        value = raw.get(name)
        card[name] = str(value) if value not in (None, "") else None
    card["staff"] = bool(raw.get("staff"))
    card["analyser"] = bool(raw.get("analyser"))
    return card


def _section(raw):
    if not isinstance(raw, dict) or not raw.get("title"):
        raise ValueError("every section needs a 'title': %r" % (raw,))
    return {"title": str(raw["title"]), "staff": bool(raw.get("staff")),
            "keys": [str(k) for k in (raw.get("keys") or [])]}


def parse(content):
    """The cards and sections of the content of the file (a dict); ValueError when it is not right."""
    if not isinstance(content, dict) or not isinstance(content.get("cards"), list):
        raise ValueError("the file needs a list 'cards'")
    cards = [_card(c) for c in content["cards"]]
    keys = [c["key"] for c in cards]
    twice = sorted({k for k in keys if keys.count(k) > 1})
    if twice:
        raise ValueError("cards named twice: %s" % ", ".join(twice))
    sections = [_section(s) for s in (content.get("sections") or [])]
    return {"cards": cards, "sections": sections}


def load(path=None):
    path = path or PATH
    try:
        with open(path, "r", encoding="utf-8") as fh:
            out = parse(json.load(fh))
        out["problem"] = None
    except (OSError, ValueError) as exc:
        logging.getLogger(__name__).warning("config/acquisition_window.json not used: %s", exc)
        out = parse(FALLBACK)
        out["problem"] = "%s could not be read (%s): the default cards are shown" % (os.path.basename(path), exc)
    return out


def staff_only(window):
    return [c["key"] for c in window["cards"] if c["staff"]]


def analyser_cards(window):
    """The measurements that drive the analyser (one window at a time), in the order of the cards."""
    return [c["key"] for c in window["cards"] if c["analyser"]]
