# -*- coding: utf-8 -*-
"""
The focusing optic in use at the end station: ONE global setting for every program (owner, 2026-12-02).

The Beamtime Assistant's "Current optics" card sets it; every program that needs the optic reads it here:
Data acquisition (the anti-collision model of preflight.py, the default optic of the scan forms), the Beamtime
Assistant (Samples & devices, Targets & positions, Motor positions). Three choices:

    "zone plate + OSA"   ZP S is the optic axis; anti-collision with the zone plate and OSA bodies
    "capillary"          CAP S is the optic axis; anti-collision with the capillary body
    "macro mirror"       NO optic at the sample: ZP, OSA and capillary all in their parking positions: no optic
                         body in the anti-collision model, Data acquisition's setup "Beam, no optic" (owner,
                         2026-12-02)

Kept in ~/.antares_current_optics.json (the home folder is shared by srv11 and srv12), or the file named by
ANTARES_OPTICS_FILE. No file: not set (each program keeps its own default).
"""
import json
import os
import time

ZONE_PLATE, CAPILLARY, MACRO_MIRROR = "zone plate + OSA", "capillary", "macro mirror"
OPTICS = (ZONE_PLATE, CAPILLARY, MACRO_MIRROR)
TITLES = {ZONE_PLATE: "Zone plate + OSA", CAPILLARY: "Capillary", MACRO_MIRROR: "Macro mirror"}
# the optic of Data acquisition's anti-collision model (acquisition/preflight.py OPTICS) and the axis of the optic
COLLISION = {ZONE_PLATE: "ZP", CAPILLARY: "Capillary", MACRO_MIRROR: "None"}
AXIS = {ZONE_PLATE: "ZP S", CAPILLARY: "CAP S", MACRO_MIRROR: None}


def path():
    return os.environ.get("ANTARES_OPTICS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                 ".antares_current_optics.json")


def normalise(name):
    """'ZP', 'zone plate', 'Capillary', 'CAP S', 'macro mirror' ... -> one of OPTICS (ValueError otherwise)."""
    text = str(name or "").strip().lower()
    if text in ("zone plate + osa", "zone plate", "zp", "zp s", "zps", "zone plate+osa"):
        return ZONE_PLATE
    if text in ("capillary", "cap", "cap s", "cps"):
        return CAPILLARY
    if text in ("macro mirror", "macro-mirror", "macromirror", "marco mirror", "mirror"):
        return MACRO_MIRROR
    raise ValueError("unknown optic %r (known: %s)" % (name, ", ".join(OPTICS)))


def read(default=None):
    """The optic in use (one of OPTICS), or `default` when it was never set (or the file is unreadable)."""
    try:
        with open(path(), "r", encoding="utf-8") as fh:
            return normalise(json.load(fh).get("optic"))
    except (OSError, ValueError, AttributeError, TypeError):
        return default


def write(name, by=""):
    """Set the optic in use for every program. Returns its normalised name."""
    name = normalise(name)
    target = path()
    folder = os.path.dirname(target)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(target + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"optic": name, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by}, fh, indent=1)
    os.replace(target + ".tmp", target)
    return name


def collision_optic(default="ZP"):
    """The optic of the anti-collision model (ZP / Capillary / None) for the optic in use, else `default`."""
    name = read()
    return COLLISION[name] if name else default
