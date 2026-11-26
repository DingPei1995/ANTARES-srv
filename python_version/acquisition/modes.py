# -*- coding: utf-8 -*-
"""
The two ways the Data acquisition program drives the MBS analyser program GenAcqTE.vi.
Chosen in config/acquisition.json:  "acquisition_mode": "tango"  or  "direct".

    tango   (step 1, as COOX)  GenAcqTE.vi is the Tango device i12-m-cx1/ex/mbs. Settings, Start, the
            image: through Tango. The data go to the SOLEIL data storage on the server: the
            RecordingManager records the devices of its configuration (I12-M-CX1/EX/MBS is one of them)
            into the NeXus file of the project (spool -> ruche), one entry per cut.
    direct  (step 2)           Python talks to the TCP server inside GenAcqTE.vi (acquisition/mbs_tcp.py);
            the analyser is no longer a Tango device. The data are saved on this PC
            (acquisition/storage.py, LocalStorage). The motors and the photon energy are still Tango
            devices: only Map/Cut (DeflX is in the analyser) and the test run need no other device.

The mode is read when the program starts (load_config): change the file, then restart the
Data acquisition program. GenAcqTE.vi itself must be started in the matching interface (see
a1soft_interface and the test list in docs/ACQUISITION_MODES_CN.md).
"""
import os

MODES = ("tango", "direct")

DEFAULT_MODES = {
    "tango": {"analyser_device": "i12-m-cx1/ex/mbs", "analyser_type": "tango_mbs", "storage": "server",
              "a1soft_interface": "TANGO"},
    "direct": {"analyser_device": "direct/mbs/genacqte", "analyser_type": "direct_mbs", "storage": "local",
               "a1soft_interface": "EPICS"},
}


def mode_of(config):
    mode = str(config.get("acquisition_mode") or "tango").strip().lower()
    if mode not in MODES:
        raise ValueError("acquisition_mode '%s' in config/acquisition.json: must be one of %s" % (mode, ", ".join(MODES)))
    return mode


def spec_of(config, mode=None):
    mode = mode or mode_of(config)
    return dict(DEFAULT_MODES[mode], **((config.get("modes") or {}).get(mode) or {}))


def apply_mode(config):
    """Fill the parts of the configuration that depend on the mode (in place; returns config):
    analyser.device / analyser.type, the monitors that read the analyser, and the storage."""
    mode = mode_of(config)
    spec = spec_of(config, mode)
    tango_device = spec_of(config, "tango")["analyser_device"]
    analyser = config.setdefault("analyser", {})
    analyser["device"] = spec["analyser_device"]
    analyser["type"] = spec.get("analyser_type", analyser.get("type"))
    for monitor in (config.get("monitors") or {}).values():       # e.g. "DeflX now"
        if isinstance(monitor, dict) and str(monitor.get("device", "")).lower() == tango_device.lower():
            monitor["device"] = spec["analyser_device"]
    config["_mode"] = {"mode": mode, "storage": spec["storage"], "analyser_device": spec["analyser_device"],
                       "label": spec.get("label", mode)}
    if spec["storage"] != "server":                               # no RecordingManager in the direct mode
        config.setdefault("recording", {})["enabled"] = False
    return config


def direct_device(config):
    """The pseudo device of the direct link, or None in the Tango mode."""
    return spec_of(config)["analyser_device"] if mode_of(config) == "direct" else None


def describe(config):
    """For the window, the API and the MCP server."""
    mode = mode_of(config)
    spec = spec_of(config, mode)
    out = {"mode": mode, "label": spec.get("label", mode), "analyser_device": spec["analyser_device"],
           "storage": spec["storage"], "a1soft_interface_needed": spec.get("a1soft_interface"),
           "verified": bool(spec.get("verified"))}
    if spec["storage"] == "server":
        rec = config.get("recording", {})
        out["recording"] = {"enabled": bool(rec.get("enabled")), "device": rec.get("device"),
                            "per_point": (rec.get("per_point") or {}).get("enabled", False),
                            "points_by": "scanserver" if _scanserver_map(config) else "python"}
    else:
        local = config.get("local_storage", {})
        out["local_storage"] = {"folder": local_folder(config), "format": local.get("format", "npy")}
    if mode == "direct":
        d = config.get("direct", {})
        out["direct"] = {"host": d.get("host", "127.0.0.1"), "ports": d.get("ports", {}),
                         "command_key": d.get("command_key", "cmd")}
    out["a1soft"] = a1soft_interface(config)
    return out


def _scanserver_map(config):
    from . import scanserver
    return scanserver.uses_scanserver(config, "map_cut")


def local_folder(config):
    folder = (config.get("local_storage") or {}).get("folder") or "local_data"
    if not os.path.isabs(folder):
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), folder)
    return folder


def a1soft_interface(config):
    """Which remote interface GenAcqTE.vi will start with, read (never written) from the A1Soft files:
    <A1Soft>\\GeneralUse\\CalibFolder.txt names the calibration folder; its INSTR\\HardwareDefinitions.txt
    holds *TangoInstance: 'EPICS' -> the TCP server (direct mode), anything else (I12-M) -> the Tango
    device server MBSAcquisition/<instance>. Read from GenAcqTE.vi, NOT verified on the beamline."""
    root = (config.get("a1soft") or {}).get("folder") or r"C:\A1Soft"
    out = {"folder": root, "file": None, "tango_instance": None, "interface": None, "matches_mode": None}
    try:
        calib = "CALIB"
        path = os.path.join(root, "GeneralUse", "CalibFolder.txt")
        if os.path.isfile(path):
            for line in open(path, "r", encoding="latin-1"):
                parts = line.strip().split(None, 1)
                if len(parts) == 2 and parts[0].lower() == "*calibfolder":
                    calib = parts[1].strip()
        hw = os.path.join(root, calib, "INSTR", "HardwareDefinitions.txt")
        out["file"] = hw
        if not os.path.isfile(hw):
            out["note"] = "file not found (this program may run on another PC than GenAcqTE.vi)"
            return out
        for line in open(hw, "r", encoding="latin-1"):
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "*tangoinstance":
                out["tango_instance"] = parts[1].strip()
        if out["tango_instance"] is not None:
            out["interface"] = "EPICS" if out["tango_instance"].upper() == "EPICS" else "TANGO"
            out["matches_mode"] = out["interface"] == spec_of(config).get("a1soft_interface")
    except (OSError, ValueError) as exc:
        out["note"] = str(exc)
    return out
