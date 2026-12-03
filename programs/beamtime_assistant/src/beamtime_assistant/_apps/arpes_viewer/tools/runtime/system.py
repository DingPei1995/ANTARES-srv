"""
tools/runtime/system.py
=======================
The program's small JSON settings files: :func:`load_config` reads one over
a set of defaults, :func:`dump_config` writes it back -- the stand-ins for
the lab-internal ``tools_packages`` YAML helpers of the original ``*.h5``
loader (the message boxes standing in for its ``Win10Notif`` toasts are in
``ui/common/notify.py``).
"""
from __future__ import annotations

import json
import os


# --------------------------------------------------------------------------
# Tiny config persistence (last-used folder, window prefs, ...)
# --------------------------------------------------------------------------
def load_config(path: str, defaults: dict) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            merged = dict(defaults)
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    return dict(defaults)


def dump_config(path: str, values: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(values, fh, indent=2)
