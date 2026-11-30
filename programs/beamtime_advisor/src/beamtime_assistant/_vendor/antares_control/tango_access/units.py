# -*- coding: utf-8 -*-
"""
Units as shown in the windows.

Some Tango devices have a broken unit stored in their configuration: the bytes of the Unicode
"replacement character" where a latin-1 sign was once meant (seen on the beamline 2026-11-24:
i12-m-c04/op/mono1 / mirrorDeviationAngle has the unit 'ï¿½', while alpha and beta of the same device
have a correct '°'). Such a unit is shown as '°' for an angle, otherwise as '?', instead of garbage.
The device configuration itself is not changed (that is for the beamline staff, in Jive).
"""

BROKEN = ("ï¿½", "�")          # 'ï¿½' (UTF-8 of U+FFFD read as latin-1), U+FFFD itself
ANGLE_WORDS = ("angle", "alpha", "beta", "theta", "phi", "rx", "ry", "rz", "rot")


def clean_unit(unit, attribute=""):
    """The unit to show: broken text replaced (see above); anything else unchanged."""
    if not unit or not any(b in str(unit) for b in BROKEN):
        return unit
    text = str(unit)
    sign = "°" if any(w in str(attribute).lower() for w in ANGLE_WORDS) else "?"
    for broken in BROKEN:
        text = text.replace(broken, sign)
    return text.replace("°°", "°")
