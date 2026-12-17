# -*- coding: utf-8 -*-
"""
No hand moves of the main chamber motors during a scan (owner, 2026-12-17): while a scan runs - in this program or
in any other Data acquisition program (srv11, srv12, the Beamtime Assistant: the scan lock of the shared home,
acquisition/scan_lock.py) - a write or a command to a device of config/acquisition.json "scan_guard.devices" (the
sample stage, the piezo, the zone plate, OSA, capillary, pinhole) from a panel, a one-key position, a homing or the
API is refused before anything is sent. STOP is always allowed (commands starting with "scan_guard.allow_commands",
default Stop / Abort). The scan itself moves its motors through the engine, not through these paths.

    refusal(device, what, command=None, config=None) -> text (refused) or None (allowed)
    running() -> "<scan> in <program> on <host> ..." or None
    register(manager)  ScanManager registers itself: a scan of this process counts at once (a dry run does not;
                       in simulation there is no scan lock, so this is how a simulated scan counts)
"""
import fnmatch
import os
import weakref

_MANAGERS = weakref.WeakSet()
_LOADED = {}                                            # config/acquisition.json, read once per process
DEFAULT_ALLOW = ("stop", "abort")


def register(manager):
    _MANAGERS.add(manager)


def _config(config=None):
    if config is None:
        for manager in list(_MANAGERS):                 # the configuration this process scans with
            config = manager.config
            break
    if config is None:
        if "config" not in _LOADED:
            try:
                from .engine import load_config
                _LOADED["config"] = load_config()
            except Exception:                           # noqa: BLE001 (no config: nothing guarded)
                _LOADED["config"] = {}
        config = _LOADED["config"]
    return dict(config.get("scan_guard") or {})


def guarded(device, config=None):
    spec = _config(config)
    if not spec.get("enabled", True):
        return False
    key = str(device or "").lower()
    return any(fnmatch.fnmatch(key, str(p).lower()) for p in spec.get("devices") or [])


def allowed_command(name, config=None):
    words = tuple(str(w).lower() for w in (_config(config).get("allow_commands") or DEFAULT_ALLOW))
    return str(name or "").lower().startswith(words)


def running():
    """What scan runs now (here or in another program), or None. A dry run sends nothing: it does not count."""
    for manager in list(_MANAGERS):
        try:
            if manager.is_busy() and not manager.status().get("dry_run"):
                return "%s in this program" % (manager.status().get("scan") or "a scan")
        except Exception:                               # noqa: BLE001
            continue
    try:
        from . import scan_lock
        owner = scan_lock.holder()
    except Exception:                                   # noqa: BLE001 (the home folder not readable: not known)
        owner = None
    if owner:
        return scan_lock.describe(owner)
    return None


def refusal(device, what, command=None, config=None):
    """Why `what` (a write or a command to `device`) may not be sent now, or None."""
    if os.environ.get("ANTARES_SCAN_GUARD") == "off" or not guarded(device, config):
        return None
    if command is not None and allowed_command(command, config):
        return None
    scan = running()
    if not scan:
        return None
    return ("A scan is running (%s): the main chamber motors are not moved by hand during a scan. %s was NOT sent. "
            "Stop the scan first (STOP is always allowed)." % (scan, what))
