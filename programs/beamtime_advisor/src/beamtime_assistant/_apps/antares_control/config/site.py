# -*- coding: utf-8 -*-
"""Where this program runs, and what changes there: one switch, one file per place.

    config/site.json            {"site": "analyser_pc"}      <- the switch (edit it on a PC)
    environment ANTARES_SITE    wins over the file (the beamline servers' run.sh sets "srv")
    config/sites/<site>.json    {"settings": {...}, "acquisition": {...}}: put over config/settings.json and
                                config/acquisition.json (only the keys given; "_..." keys are comments)

Places: "analyser_pc" (the Windows PC of the analyser: double-click ANTARES.pyw, Data_Acquisition.pyw ...),
"srv" (the beamline servers srv11 / srv12, ANTARES-srv: run.sh, site/sitecustomize.py for the Linux specifics),
"development" (a PC without the beamline: the simulation). No switch, or an unknown place: the files as they are.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def name():
    env = (os.environ.get("ANTARES_SITE") or "").strip()
    if env:
        return env
    try:
        with open(os.path.join(HERE, "site.json"), "r", encoding="utf-8") as fh:
            return str(json.load(fh).get("site") or "").strip()
    except (OSError, ValueError):
        return ""


def profile(site=None):
    """The whole file config/sites/<site>.json ({} when there is none)."""
    site = name() if site is None else site
    if not site:
        return {}
    try:
        with open(os.path.join(HERE, "sites", "%s.json" % site), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if not str(k).startswith("_")}
    return value


def overlay(section, site=None):
    """The part `section` ("settings" or "acquisition") of the place's file, comments left out."""
    return _clean(profile(site).get(section) or {})


def merge(base, extra):
    """base with extra put over it (dictionaries merged key by key, the rest replaced)."""
    out = dict(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out
