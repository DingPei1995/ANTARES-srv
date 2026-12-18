#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
MCP server (Model Context Protocol, stdio transport) for AI agents.

An MCP client (Claude Desktop, Claude Code...) starts this script and talks
to it over stdin/stdout with JSON-RPC messages, one per line. No extra
package is needed: the protocol is mcp_server/protocol.py, the same file as in
ARPES viewer (arpes_viewer/agent/protocol.py), which is the reference for the
MCP servers of Ding's programs: protocol versions, capabilities, readOnlyHint
on every tool, a tool error (isError) for anything that goes wrong in a tool,
a protocol error only for a bad request, batches.

    python mcp_server/server.py          or      python -m mcp_server
    python -m mcp_server --help          python -m mcp_server --list-tools

The agent's reference, generated from this file, the HTTP routes and
api/service.py: mcp_server/API.md (python -m mcp_server.catalog --write).

It is a separate process from the window. It reads the same
config/settings.json, so it uses the same backend and the same read-only
switch; the switch cannot be turned off from here. Acting also needs
agent_control_enabled = true (see api/service.py).

Client configuration example:
    {"mcpServers": {"antares": {"command": "python",
                                 "args": ["D:\\\\AntaresSupervision\\\\PythonVersion\\\\mcp_server\\\\server.py"]}}}

Protocol messages are the only thing written to stdout. Logs: logs/mcp.log.
"""
import json
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from api.service import ApiError, Service              # noqa: E402
from config import settings as settings_module         # noqa: E402
from runtime import crash_guard                         # noqa: E402
from tango_access.gateway import make_gateway           # noqa: E402

log = logging.getLogger("antares.mcp")
DEVICE = {"type": "string", "description": "Tango device name, e.g. i12-m-c01/vi/vs.1"}


def _tool(name, description, properties=None, required=()):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required)}}


TOOLS = [
    _tool("get_status", "Backend (simulation or Tango), read-only switch, and whether agents may act."),
    _tool("get_beamline_snapshot", "Single-call compact health snapshot for small LLMs: status, current optics, "
          "exclusive groups, scan state, key stage/optic motors, photon energy, analyser, and vacuum alerts. Read-only."),
    _tool("dry_run_write", "Check whether writing `value` to `device/attribute` would pass interlock, scan_guard, "
          "motor limits, and anti-collision WITHOUT sending anything to the beamline. Read-only.",
          {"device": DEVICE, "attribute": {"type": "string"}, "value": {}}, ["device", "attribute", "value"]),
    _tool("get_read_errors", "Reads that fail right now (device, item, cause, hint). Same as logs/tango_read_errors.log. "
          "Sends nothing."),
    _tool("get_connection_test", "Result of the last read-only Tango test (tools/readonly_test.py): which devices, "
          "attributes and commands of the interface do not exist or cannot be read. Does not start the test.",
          {"all_devices": {"type": "boolean", "description": "true: every device; default: only those with problems"}}),
    _tool("get_tango_tools", "Java tools used by the interface (ATK buttons, Jive, Astor): TangoRoot folder, Java, "
          "jars found, and the result of the last ATK connection test (tools/atk_test.py). Starts nothing."),
    _tool("get_layout", "The interface tree: panels > groups > devices with their set-points and commands "
          "(config/layout.json). Includes the Homing panel.",
          {"panel": {"type": "string", "description": "optional: vacuum, prep, source (= Undulator), optics, chamber, homing"}}),
    _tool("get_unclassified", "Devices that are in no panel yet, and devices removed from the interface with the reason."),
    _tool("get_emergency", "The two emergency actions (close front end, stop all motors), their priority and targets."),
    _tool("emergency_action", "ACTS ON THE BEAMLINE: 'close_front_end' or 'stop_all_motors' (highest priority, sent "
          "at once). Refused in read-only mode or when agent control is disabled.",
          {"action": {"type": "string", "enum": ["close_front_end", "stop_all_motors"]}}, ["action"]),
    _tool("get_homing_instructions", "Homing instructions copied from the COOX screens. Without argument: the list "
          "of procedures (m1, mono, wolter, pinhole, zp_osa, capillary, sample, prevac).",
          {"procedure": {"type": "string"}}),
    _tool("get_exclusive_groups", "Exclusive groups (undulator HU60 / HU256): options and which one is selected."),
    _tool("select_exclusive", "Choose which option of an exclusive group may be controlled (e.g. undulator = HU60). "
          "Sends nothing to the beamline but changes what is allowed: refused in read-only mode or when agent "
          "control is disabled.",
          {"group": {"type": "string"}, "option": {"type": "string", "description": "empty = none (all locked)"}},
          ["group"]),
    _tool("list_presets", "One-key 'Go to' positions (PREVAC manipulator) with their target values."),
    _tool("preset_plan", "The moves a one-key position would do, in order, with the current positions. Reads only.",
          {"group": {"type": "string"}, "preset": {"type": "string"}}, ["group", "preset"]),
    _tool("go_preset", "ACTS ON THE BEAMLINE: move the axes to a one-key position, one axis at a time. Refused in "
          "read-only mode or when agent control is disabled. Call preset_plan first. Targets and order are NOT "
          "verified on the beamline unless config/presets.json says so.",
          {"group": {"type": "string"}, "preset": {"type": "string"}}, ["group", "preset"]),
    _tool("get_preset_status", "State, current step and log of the running or last one-key position."),
    _tool("stop_preset", "Stop the running one-key position (stops the list of moves and sends the stop command)."),
    _tool("list_sections", "Beamline sections (front end, C01...C08, CX0, CX1) with their equipment count."),
    _tool("list_equipment", "Equipment of the beamline with device name, readable attributes, set-points and commands.",
          {"section": {"type": "string", "description": "Section id, e.g. C01 or CX1"},
           "type": {"type": "string", "description": "Part of the type, e.g. valve, pump, gauge"},
           "vacuum_only": {"type": "boolean"}}),
    _tool("read_vacuum_overview", "State and pressure of every valve, pump and gauge (optionally one section). Read-only.",
          {"section": {"type": "string"}}),
    _tool("read_equipment", "State, status and all displayed values of one equipment. Read-only.",
          {"name": {"type": "string", "description": "Equipment name (e.g. C01_Valve_Vu0) or device name"}}, ["name"]),
    _tool("read_device_state", "State and status of one Tango device. Read-only.", {"device": DEVICE}, ["device"]),
    _tool("read_attribute", "Value of one attribute of a device. Read-only.",
          {"device": DEVICE, "attribute": {"type": "string"}}, ["device", "attribute"]),
    _tool("list_panels", "The panels of the main panel, in order: vacuum, prep chamber sample stage, undulator (id source), "
          "beamline optics, main chamber positions (optics + sample stage), trend, homing (staff only). "
          "The main panel also has cards that start Data acquisition, Jive and Astor."),
    _tool("get_panel", "One panel: its groups and devices with their attributes, set-points and commands.",
          {"panel": {"type": "string", "description": "vacuum, prep, source (= Undulator), optics, chamber, homing"}},
          ["panel"]),
    _tool("list_scans", "The scans of the Data acquisition program (map_cut, photon_energy, spem, focus, "
          "beamline_alignment; set_beam for scan lists) and their parameters."),
    _tool("scan_list", "The scan sequence: run several scans in order (map_cut, photon_energy, spem, set_beam). "
          "dry_run=true (default) lists every action without sending anything; dry_run=false ACTS ON THE BEAMLINE "
          "and is refused in read-only mode or when agent control is disabled.",
          {"steps": {"type": "array", "items": {"type": "object"},
                     "description": '[{"scan": "map_cut", "parameters": {...}}, ...]'},
           "dry_run": {"type": "boolean"}}, ["steps"]),
    _tool("scan_dry_run", "List every action a scan would do, WITHOUT sending anything. Always allowed. "
          "Read the result with get_scan_status.",
          {"scan": {"type": "string"}, "parameters": {"type": "object"}}, ["scan"]),
    _tool("get_scan_status", "State, progress, message and log of the current or last scan."),
    _tool("get_dry_run_actions", "Every action listed by the last dry run (scan_dry_run, scan_list with dry_run), "
          "newest last. Read only.", {"last": {"type": "integer", "description": "only the last N lines (default 200)"}}),
    _tool("get_beamline_scan", "Is a scan running on the beamline that this program did not start (ScanServer busy, "
          "e.g. a COOX Map or SPEM)? While it runs, start_scan is refused. Read only."),
    _tool("read_analyser", "Every value of the analyser program GenAcqTE.vi, as on its front panel and on the "
          "Analyser page: acquisition state, region parameters, deflectors, detector window and parameters, "
          "scales, lens mode / pass energy lists. image=true adds the current image (shape, axes, total, EDC). "
          "Read only.", {"image": {"type": "boolean"}}),
    _tool("get_acquisition_mode", "How the analyser program GenAcqTE.vi is driven and where the scan data go: "
          "'tango' (as COOX: Tango device i12-m-cx1/ex/mbs, NeXus on the server through the RecordingManager) "
          "or 'direct' (TCP server of GenAcqTE.vi, files on this PC), with the recording settings and what the "
          "A1Soft files say GenAcqTE.vi starts with. Read only; the mode is set in config/acquisition.json."),
    _tool("get_scan_points", "Last points of the current or last scan.", {"last": {"type": "integer"}}),
    _tool("get_scan_cut", "2D analyser cut (angle x kinetic energy) of one point of the current or last scan "
          "(default: the last one): shape, axes, spectrum summed over the angles (EDC) and, with an energy, "
          "the angular profile there (MDC). Read only.",
          {"point": {"type": "integer"}, "energy": {"type": "number", "description": "kinetic energy, eV"},
           "width": {"type": "number", "description": "energy window, eV (default 0.05)"}}),
    _tool("start_scan", "ACTS ON THE BEAMLINE: start a scan (moves axes, drives the analyser). Refused in "
          "read-only mode or when agent control is disabled. Run scan_dry_run first.",
          {"scan": {"type": "string"}, "parameters": {"type": "object"}}, ["scan"]),
    _tool("control_scan", "Pause, resume or stop the running scan. Stopping does not move axes back.",
          {"action": {"type": "string", "enum": ["pause", "resume", "stop"]}}, ["action"]),
    _tool("send_command", "ACTS ON THE BEAMLINE: send a command (e.g. Open, Close) to a device. Refused in "
          "read-only mode or when agent control is disabled. Only commands offered by the interface are accepted.",
          {"device": DEVICE, "command": {"type": "string"}, "argument": {}}, ["device", "command"]),
    _tool("write_attribute", "ACTS ON THE BEAMLINE: write a set-point. Refused in read-only mode or when agent "
          "control is disabled. Only set-points of the interface are accepted. Checked first as in the windows: "
          "the staff's motor limits, the limits of a scan axis and, for the sample stage, piezo, ZP S and CAP S, "
          "the anti-collision model on the positions read now; a refusal sends nothing.",
          {"device": DEVICE, "attribute": {"type": "string"}, "value": {}}, ["device", "attribute", "value"]),
    _tool("save_panel_pdf", "The readings of a panel (state and every readable attribute of its devices, read now) "
          "as a PDF, as its Print / PDF button prints them. Writes the PDF file only (default ~/Prints/); nothing is "
          "sent to the beamline.",
          {"panel": {"type": "string", "description": "vacuum, prep, source, optics, chamber, homing"},
           "path": {"type": "string", "description": "the .pdf file (default ~/Prints/<panel>_<time>.pdf)"}}, ["panel"]),
    _tool("list_saved_trends", "The saved trends offered when the Trend opens (the ATK Trend's own files and "
          "attribute lists of config/trends/library/): their curves, and those not in the Tango library. Reads only."),
    # ---- Data acquisition, besides the scans (2026-12-16) ----
    _tool("interpret_request", "Turn the person's request (in English words) into the tool to call. Answer "
          "'clear': call its next_call. 'unclear': show the person the numbered options and ask which one is "
          "meant; never pick one yourself. Reads only.",
          {"text": {"type": "string", "description": "the person's request, translated to English if needed"}},
          ["text"]),
    _tool("get_acquisition_state", "Data acquisition now: setup (normal / beam_no_optic / no_beam_no_optic), "
          "restart after a beam loss on or off, the data connection, the data format, the scan running and "
          "whether the inputs are locked by a scan. Reads only."),
    _tool("set_acquisition_setup", "Data acquisition's Setup: 'normal' (beam, ZP or capillary in place), "
          "'beam_no_optic' (ZP and capillary parked), 'no_beam_no_optic' (test without beam). Not during a scan.",
          {"setup": {"type": "string", "enum": ["normal", "beam_no_optic", "no_beam_no_optic"]}}, ["setup"]),
    _tool("set_beam_loss_restart", "Data acquisition's check box 'Restart the scan after a beam loss': on = a beam "
          "loss closes VS.10 and pauses the scan, beam back = it opens again and goes on. Not during a scan.",
          {"on": {"type": "boolean"}}, ["on"]),
    _tool("get_data_connection", "The data connection (Data storage): connected or not, project, folder of the new "
          "files, file name prefix, whether the scans need it here, the last project. Reads only."),
    _tool("connect_data", "Connect the data to a project. Only 'com-antares' (commissioning, no password): a "
          "proposal needs its password, which the person types in Data storage (never through an agent).",
          {"project": {"type": "string"}, "folder": {"type": "string", "description": "e.g. 2026/Run5/Sample_A"},
           "prefix": {"type": "string", "description": "start of the file names"}}, ["project"]),
    _tool("set_data_folder", "The folder of the new files inside the connected project (made if new) and the start "
          "of their names. Not during a scan.",
          {"folder": {"type": "string", "description": "e.g. 2026/Run5/Sample_A"}, "prefix": {"type": "string"}},
          ["folder"]),
    _tool("disconnect_data", "Disconnect the data (Data storage's Disconnect). Not during a scan."),
    _tool("browse_data_folder", "One folder of the connected project: its subfolders and files. Reads only.",
          {"folder": {"type": "string", "description": "inside the project; empty = its top"}}),
    _tool("get_data_format", "The Data format card: what the NeXus file records about the beamline, 'snapshot' "
          "(read once per scan step) and 'per_point' (read at every point), defaults and suggestions. Reads only."),
    _tool("set_data_format", "Change the Data format lists for the next scans. Items are 'domain/family/member/"
          "attribute'. snapshot / per_point replace a list; add / remove change it item by item, e.g. "
          "add={\"per_point\": [\"i12-m-cx1/ex/tc.2/temperature\"]}. Not during a scan.",
          {"snapshot": {"type": "array", "items": {"type": "string"}},
           "per_point": {"type": "array", "items": {"type": "string"}},
           "add": {"type": "object"}, "remove": {"type": "object"}}),
    _tool("reset_data_format", "The Data format lists back to the configuration's (the Default button). "
          "Not during a scan."),
    _tool("check_scan_list", "Check a scan sequence without starting it: the points of each step, what is refused "
          "and the warnings (lens mode, polarisation). Sends nothing.",
          {"steps": {"type": "array", "items": {"type": "object"},
                     "description": '[{"scan": "spem", "parameters": {...}}, ...]'}}, ["steps"]),
    _tool("load_scan_list", "Read a scan list file saved by Data acquisition (Save of the scan sequence). Reads only.",
          {"path": {"type": "string"}}, ["path"]),
    _tool("save_scan_list", "Save a scan sequence to a .json file (as the window's Save), after checking it.",
          {"path": {"type": "string"}, "steps": {"type": "array", "items": {"type": "object"}}}, ["path", "steps"]),
]


#: the tools of Data acquisition: sent to the running Data acquisition program (its API, api/bridge.py) when it
#: runs, so that they act on that program (its scans, setup, data connection) and show in its window
ACQUISITION = {"list_scans", "scan_list", "scan_dry_run", "get_scan_status", "get_dry_run_actions", "get_scan_points",
               "get_scan_cut", "start_scan", "control_scan", "get_acquisition_state", "set_acquisition_setup",
               "set_beam_loss_restart", "get_data_connection", "connect_data", "set_data_folder", "disconnect_data",
               "browse_data_folder", "check_scan_list", "save_scan_list"}
#: of those, the ones about the program's own state: run here, they only concern this MCP server's process
PROCESS_STATE = {"get_acquisition_state", "set_acquisition_setup", "set_beam_loss_restart", "get_data_connection",
                 "connect_data", "set_data_folder", "disconnect_data", "browse_data_folder"}


def forwarded(name, a):
    """The reply of the running Data acquisition program for a tool of ACQUISITION, or None when it does not run."""
    import socket
    from api import bridge
    if name not in ACQUISITION:
        return None
    try:
        values = bridge.read_config("acquisition")
    except bridge.BridgeUnavailable:
        return None
    host = values.get("host")
    if host and host != socket.gethostname().split(".")[0]:
        return None
    if not _alive(values.get("pid")):
        return None
    try:
        reply = bridge.request("tools/" + name, {"arguments": a}, "acquisition", timeout=60.0)
    except bridge.BridgeUnavailable:
        return None
    except RuntimeError as exc:                         # the program refused: its own words
        raise ApiError(str(exc), 400)
    if isinstance(reply, dict):
        reply = dict(reply, _program="Data acquisition (pid %s)" % values.get("pid"))
    return reply


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (TypeError, ValueError, OSError):
        return False


def call_tool(service, name, a, forward=True):
    """Run a tool. forward=True (the MCP server): a tool of Data acquisition goes to the running Data acquisition
    program when there is one; the HTTP API of that program calls with forward=False (it is the program)."""
    if forward:
        reply = forwarded(name, a)
        if reply is not None:
            return reply
    result = _call(service, name, a)
    if forward and name in PROCESS_STATE and isinstance(result, dict) and \
            service.settings.get("_mcp_process"):
        result = dict(result, _program="this MCP server only: the Data acquisition program is not running (open "
                                       "it to act on its setup, data connection and scans)")
    return result


def _call(service, name, a):
    if name == "save_panel_pdf":
        return service.save_panel_pdf(a["panel"], a.get("path"))
    if name == "list_saved_trends":
        return service.saved_trends()
    if name == "interpret_request":
        from mcp_server import intent
        return intent.interpret(a["text"], service)
    if name == "get_acquisition_state":
        return service.acquisition_state()
    if name == "set_acquisition_setup":
        return service.set_setup(a["setup"])
    if name == "set_beam_loss_restart":
        return service.set_beam_restart(a["on"])
    if name == "get_data_connection":
        return service.data_connection()
    if name == "connect_data":
        return service.data_connect(a["project"], a.get("folder") or "", a.get("prefix"))
    if name == "set_data_folder":
        return service.data_set_folder(a["folder"], a.get("prefix"))
    if name == "disconnect_data":
        return service.data_disconnect()
    if name == "browse_data_folder":
        return service.data_browse(a.get("folder") or "")
    if name == "get_data_format":
        return service.data_format()
    if name == "set_data_format":
        return service.data_format_set(a.get("snapshot"), a.get("per_point"), a.get("add"), a.get("remove"))
    if name == "reset_data_format":
        return service.data_format_reset()
    if name == "check_scan_list":
        return service.scan_list_check(a["steps"])
    if name == "load_scan_list":
        return service.scan_list_file(a["path"])
    if name == "save_scan_list":
        return service.scan_list_file(a["path"], a["steps"])
    if name == "get_status":
        return service.status()
    if name == "get_beamline_snapshot":
        return service.beamline_snapshot()
    if name == "dry_run_write":
        return service.dry_run_write(a["device"], a["attribute"], a["value"])
    if name == "get_read_errors":
        return service.read_errors()
    if name == "get_connection_test":
        return service.connection_test_report(not a.get("all_devices"))
    if name == "get_tango_tools":
        return service.tango_tools()
    if name == "get_layout":
        return service.layout(a.get("panel") or a.get("module") or None)
    if name == "get_unclassified":
        return service.unclassified()
    if name == "get_emergency":
        return service.emergency()
    if name == "emergency_action":
        return service.emergency_do(a["action"])
    if name == "scan_list":
        return service.scan_list_start(a["steps"], dry_run=a.get("dry_run", True))
    if name == "get_homing_instructions":
        return service.homing(a.get("procedure") or None)
    if name == "get_exclusive_groups":
        return service.exclusive()
    if name == "select_exclusive":
        return service.exclusive_select(a["group"], a.get("option") or None)
    if name == "list_presets":
        return service.presets()
    if name == "preset_plan":
        return service.preset_plan(a["group"], a["preset"])
    if name == "go_preset":
        return service.preset_go(a["group"], a["preset"])
    if name == "get_preset_status":
        return service.preset_status()
    if name == "stop_preset":
        return service.preset_stop()
    if name == "list_sections":
        return service.sections()
    if name == "list_equipment":
        return service.equipment(a.get("section"), a.get("type"), bool(a.get("vacuum_only")))
    if name == "read_vacuum_overview":
        return service.vacuum(a.get("section"))
    if name == "read_equipment":
        return service.read_equipment(a["name"])
    if name == "read_device_state":
        return service.read_state(a["device"])
    if name == "read_attribute":
        return service.read_attribute(a["device"], a["attribute"])
    if name == "list_panels":
        return service.panels()
    if name == "get_panel":
        return service.panel(a["panel"])
    if name == "list_scans":
        return service.scans()
    if name == "scan_dry_run":
        return service.scan_start(a["scan"], a.get("parameters"), dry_run=True)
    if name == "get_scan_status":
        return service.scan_status()
    if name == "get_acquisition_mode":
        return service.acquisition_mode()
    if name == "get_dry_run_actions":
        return service.dry_run_actions(a.get("last", 200))
    if name == "get_beamline_scan":
        return service.beamline_scan()
    if name == "read_analyser":
        return service.analyser_readings(bool(a.get("image")))
    if name == "get_scan_points":
        return service.scan_points(a.get("last", 50))
    if name == "get_scan_cut":
        return service.scan_cut(a.get("point"), a.get("energy"), a.get("width", 0.05))
    if name == "start_scan":
        return service.scan_start(a["scan"], a.get("parameters"), dry_run=False)
    if name == "control_scan":
        return service.scan_control(a["action"])
    if name == "send_command":
        return service.command(a["device"], a["command"], a.get("argument"))
    if name == "write_attribute":
        return service.write_attribute(a["device"], a["attribute"], a["value"])
    raise ApiError("no tool called %r" % name, 404)


VERSION = "1.2"
INSTRUCTIONS = """\
ANTARES beamline hardware (Tango), through the same rules as the windows. Call get_status first: it
says the backend (simulation or tango), the read-only switch and whether agents may act. Reading is
always allowed. Tools marked ACTS ON THE BEAMLINE (emergency_action, go_preset, start_scan,
send_command, write_attribute...) are refused unless read-only is off AND agent_control_enabled is
true; run scan_dry_run before start_scan. Panels: list_panels / get_panel / get_layout; values:
read_vacuum_overview, read_equipment, read_attribute; scans: list_scans, get_scan_status,
get_acquisition_mode (tango / direct, where the data go), read_analyser (GenAcqTE.vi as on its front
panel), get_beamline_scan (a COOX scan running: then start_scan is refused), get_dry_run_actions,
get_scan_points, get_scan_cut (EDC / MDC
of an analyser cut). Data acquisition besides the scans: get_acquisition_state, setup, beam-loss
restart, data connection, data format, scan lists; they act on the running Data acquisition program.
When a request of the person is not clear, call interpret_request; if it answers "unclear", ask the
person which of its options is meant and never guess. The full reference with every tool,
HTTP route and service method is mcp_server/API.md."""

#: tools that change something (beamline, interface state, a running scan); every other tool only reads
ACTING = {"emergency_action", "select_exclusive", "go_preset", "stop_preset", "scan_list", "scan_dry_run",
          "start_scan", "control_scan", "send_command", "write_attribute", "set_acquisition_setup",
          "set_beam_loss_restart", "connect_data", "set_data_folder", "disconnect_data", "set_data_format",
          "reset_data_format", "save_scan_list"}


def build_server(service):
    """The MCP server: every tool of TOOLS, run by call_tool on `service`."""
    from mcp_server.protocol import Server, Tool

    def function(name, required):
        def run(**arguments):
            missing = [k for k in required if arguments.get(k) is None]
            if missing:
                raise TypeError("missing argument(s): %s" % ", ".join(missing))
            return call_tool(service, name, arguments)
        return run
    tools = [Tool(t["name"], t["description"], function(t["name"], t["inputSchema"]["required"]),
                  t["inputSchema"]["properties"], tuple(t["inputSchema"]["required"]),
                  read_only=t["name"] not in ACTING) for t in TOOLS]
    return Server("antares-hardware", VERSION, tools, INSTRUCTIONS)


def make_service(settings=None):
    """The Service of a process of its own (this server, mcp_server/local_chat.py): config/settings.json, the
    read-only switch fixed for the process, the interface data with its corrections."""
    settings = settings if settings is not None else settings_module.load([])
    settings["allow_unlock_in_ui"] = False              # the switch cannot be changed from this process
    settings["_mcp_process"] = True
    with open(os.path.join(ROOT, "data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    from config import corrections
    corrections.apply(data)       # config/tango_corrections.json
    return Service(make_gateway(settings, data), data, settings)


def main(argv=None):
    import io
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0
    if "--list-tools" in argv:
        for t in TOOLS:
            print("%-26s %s %s" % (t["name"], "   " if t["name"] not in ACTING else "ACT", t["description"]))
        return 0
    # the protocol is UTF-8 whatever the console is; stdout carries only the protocol
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8-sig", errors="replace")
    stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    sys.stdout = sys.stderr                             # anything printed by mistake goes to stderr
    crash_guard.setup_logging("mcp")
    service = make_service()
    settings = service.settings
    log.info("MCP server ready: backend=%s read_only=%s", settings["backend"], settings["read_only"])
    try:
        build_server(service).serve(stdin, stdout)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
