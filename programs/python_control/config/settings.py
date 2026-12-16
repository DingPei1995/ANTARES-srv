# -*- coding: utf-8 -*-
"""Loads config/settings.json and applies command-line overrides."""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DEFAULTS = {
    "backend": "simulation",        # "simulation" or "tango"
    "tango_host": "",               # empty = use the TANGO_HOST variable of this PC ; or "host:port"
    "read_only": False,             # True: no command, no attribute write, ever (also --read-only)
    "allow_unlock_in_ui": True,     # the gateway may be unlocked (the access switch decides; no read-only switch in the window)
    "agent_control_enabled": False, # False: the API and the MCP server can read but never act
    "api_enabled": True,            # local HTTP API, started with the window
    "api_host": "127.0.0.1",        # keep 127.0.0.1: reachable from this computer only
    "api_port": 8765,
    "local_llm": {"base_url": "http://127.0.0.1:8080/v1", "model": "local", "temperature": 0.2,
                  "max_tokens": 1024, "api_key": ""},   # mcp_server/local_chat.py: an OpenAI-compatible server (llama.cpp)
    "api_token": "",                # empty: a new random token at each start (api/bridge.py); requests carry X-API-Token
    "confirm_on_close": True,       # ask before closing the window
    "poll_period_s": 2.0,           # motors, valves and everything else: every 2 s
    "poll_fast_period_s": 1.0,      # the motors of the main chamber (Main Chamber Positions): every second
    "poll_slow_period_s": 10.0,     # vacuum gauges and pumps of the beamline: every 10 s (ui/app.py slow_devices)
    "poll_chamber_period_s": 3.0,   # vacuum gauges and pumps of the main and preparation chambers: every 3 s
    "timeout_ms": 3000,
    "max_workers": 8,
    "retry_failed_after_s": 20,
    "poll_serial_groups": ["i12-m-cx1/prep/prevac*"],   # devices of one controller: read one after the other
    "tango_root": "",               # TangoRoot folder for the ATK buttons; empty = \\\\deviceservers\\tango-root, then ../TangoSetting
    "java": "",                     # full path of javaw.exe for ATK / Jive / Astor; empty = javaw found in the PATH
    "trend_chooser": True,          # Trend on Tango: first "what to read?" (ui/trend_chooser.py, the saved trends)
    "trend_tool": "atk",            # Trend on Tango: "atk" = the ATK Trend of TangoRoot (runtime/atk_trend.py), "python" = ui/trend.py
    "log_read_errors": True,        # failed reads go to logs/tango_read_errors.log
    "release_connections_after_s": 60,   # Tango connections of devices no open window shows are dropped after this
    "staff_password": "",
    "ui_layout": "tabs",            # "tabs": one window, the pages listed on the left (as COOX); "windows": one window per panel           # Homing (staff only): empty = a simple "are you staff?" question
}


def load(argv=None):
    settings = dict(DEFAULTS)
    path = os.path.join(HERE, "settings.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            settings.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
    from . import site                                  # the place (config/site.json): its settings over the file
    settings.update(site.overlay("settings"))
    settings["site"] = site.name()

    parser = argparse.ArgumentParser(description="ANTARES hardware interface (Python version)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--simulate", action="store_true", help="fake devices, no Tango needed")
    group.add_argument("--tango", action="store_true", help="connect to the real Tango system")
    parser.add_argument("--tango-host", help="host:port of the Tango database, e.g. tangodb:20001")
    parser.add_argument("--read-only", action="store_true",
                        help="force read-only mode, whatever settings.json says")
    parser.add_argument("--module", help="open one panel alone: vacuum, prep, source, optics, chamber, trend, homing, acquisition")
    parser.add_argument("--open", help="Data acquisition: the window opened at the start (analyser, spem, focus, "
                                       "map_cut, photon_energy, sequence, beamline_alignment, recording, motor_scan, "
                                       "sigray_mcp)")
    parser.add_argument("--setup", help="Data acquisition: the setup at the start (normal, beam_no_optic, "
                                        "no_beam_no_optic)")
    args = parser.parse_args(argv)

    if args.simulate:
        settings["backend"] = "simulation"
    if args.tango:
        settings["backend"] = "tango"
    if args.tango_host:
        settings["tango_host"] = args.tango_host
    if args.read_only:
        # The command line can only make the program safer, never less safe.
        settings["read_only"] = True
        settings["allow_unlock_in_ui"] = False
    settings["module"] = args.module
    settings["open"], settings["setup"] = args.open, args.setup
    return settings
