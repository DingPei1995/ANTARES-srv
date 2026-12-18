# ANTARES interface (Python Control) -- the agent's reference

*Generated from the program by `python -m mcp_server.catalog --write`; do not edit by hand. A test
fails when it is out of date.*

Read this before anything else: it is everything an agent can do, by name.

## How to use it

Three routes, the same rules (api/service.py): reading is always allowed; acting needs
`read_only: false` **and** `agent_control_enabled: true` in config/settings.json, and only the
commands and set-points the interface offers can be used.

1. **MCP** (no window needed): `python -m mcp_server` (or `python mcp_server/server.py`), stdio,
   protocol of ARPES viewer (`mcp_server/protocol.py`). Tools in section 1; `readOnlyHint` is true
   for every tool that only reads.
2. **HTTP API of a running program** (127.0.0.1): the main panel on port 8765, Data acquisition on
   8766. Every request carries `X-API-Token`; port and token are in
   `~/.antares_supervision/agent_bridge_<main|acquisition>.json`, written at each start
   (`api/bridge.py`; from Python: `bridge.request("scans/status")`). Routes in section 2.
3. **Python**, in this folder: `api.service.Service` (section 3).

Working rules: call `get_status` first; run `scan_dry_run` before `start_scan`; an error says what
was wrong -- read it rather than retrying; never go around the read-only switch.

## 1. MCP tools (57)

`*` = required. **acts**: changes something (beamline, interface state, a scan); the others only read.

| Tool | | Arguments | What it does |
|---|---|---|---|
| `get_status` | reads | - | Backend (simulation or Tango), read-only switch, and whether agents may act. |
| `get_beamline_snapshot` | reads | - | Single-call compact health snapshot for small LLMs: status, current optics, exclusive groups, scan state, key stage/optic motors, photon energy, analyser, and vacuum alerts. Read-only. |
| `dry_run_write` | reads | `device*` (string), `attribute*` (string), `value*` | Check whether writing `value` to `device/attribute` would pass interlock, scan_guard, motor limits, and anti-collision WITHOUT sending anything to the beamline. Read-only. |
| `get_read_errors` | reads | - | Reads that fail right now (device, item, cause, hint). Same as logs/tango_read_errors.log. Sends nothing. |
| `get_connection_test` | reads | `all_devices` (boolean) | Result of the last read-only Tango test (tools/readonly_test.py): which devices, attributes and commands of the interface do not exist or cannot be read. Does not start the test. |
| `get_tango_tools` | reads | - | Java tools used by the interface (ATK buttons, Jive, Astor): TangoRoot folder, Java, jars found, and the result of the last ATK connection test (tools/atk_test.py). Starts nothing. |
| `get_layout` | reads | `panel` (string) | The interface tree: panels > groups > devices with their set-points and commands (config/layout.json). Includes the Homing panel. |
| `get_unclassified` | reads | - | Devices that are in no panel yet, and devices removed from the interface with the reason. |
| `get_emergency` | reads | - | The two emergency actions (close front end, stop all motors), their priority and targets. |
| `emergency_action` | **acts** | `action*` (close_front_end / stop_all_motors) | ACTS ON THE BEAMLINE: 'close_front_end' or 'stop_all_motors' (highest priority, sent at once). Refused in read-only mode or when agent control is disabled. |
| `get_homing_instructions` | reads | `procedure` (string) | Homing instructions copied from the COOX screens. Without argument: the list of procedures (m1, mono, wolter, pinhole, zp_osa, capillary, sample, prevac). |
| `get_exclusive_groups` | reads | - | Exclusive groups (undulator HU60 / HU256): options and which one is selected. |
| `select_exclusive` | **acts** | `group*` (string), `option` (string) | Choose which option of an exclusive group may be controlled (e.g. undulator = HU60). Sends nothing to the beamline but changes what is allowed: refused in read-only mode or when agent control is disabled. |
| `list_presets` | reads | - | One-key 'Go to' positions (PREVAC manipulator) with their target values. |
| `preset_plan` | reads | `group*` (string), `preset*` (string) | The moves a one-key position would do, in order, with the current positions. Reads only. |
| `go_preset` | **acts** | `group*` (string), `preset*` (string) | ACTS ON THE BEAMLINE: move the axes to a one-key position, one axis at a time. Refused in read-only mode or when agent control is disabled. Call preset_plan first. Targets and order are NOT verified on the beamline unless config/presets.json says so. |
| `get_preset_status` | reads | - | State, current step and log of the running or last one-key position. |
| `stop_preset` | **acts** | - | Stop the running one-key position (stops the list of moves and sends the stop command). |
| `list_sections` | reads | - | Beamline sections (front end, C01...C08, CX0, CX1) with their equipment count. |
| `list_equipment` | reads | `section` (string), `type` (string), `vacuum_only` (boolean) | Equipment of the beamline with device name, readable attributes, set-points and commands. |
| `read_vacuum_overview` | reads | `section` (string) | State and pressure of every valve, pump and gauge (optionally one section). Read-only. |
| `read_equipment` | reads | `name*` (string) | State, status and all displayed values of one equipment. Read-only. |
| `read_device_state` | reads | `device*` (string) | State and status of one Tango device. Read-only. |
| `read_attribute` | reads | `device*` (string), `attribute*` (string) | Value of one attribute of a device. Read-only. |
| `list_panels` | reads | - | The panels of the main panel, in order: vacuum, prep chamber sample stage, undulator (id source), beamline optics, main chamber positions (optics + sample stage), trend, homing (staff only). The main panel also has cards that start Data acquisition, Jive and Astor. |
| `get_panel` | reads | `panel*` (string) | One panel: its groups and devices with their attributes, set-points and commands. |
| `list_scans` | reads | - | The scans of the Data acquisition program (map_cut, photon_energy, spem, focus, beamline_alignment; set_beam for scan lists) and their parameters. |
| `scan_list` | **acts** | `steps*` (array), `dry_run` (boolean) | The scan sequence: run several scans in order (map_cut, photon_energy, spem, set_beam). dry_run=true (default) lists every action without sending anything; dry_run=false ACTS ON THE BEAMLINE and is refused in read-only mode or when agent control is disabled. |
| `scan_dry_run` | **acts** | `scan*` (string), `parameters` (object) | List every action a scan would do, WITHOUT sending anything. Always allowed. Read the result with get_scan_status. |
| `get_scan_status` | reads | - | State, progress, message and log of the current or last scan. |
| `get_dry_run_actions` | reads | `last` (integer) | Every action listed by the last dry run (scan_dry_run, scan_list with dry_run), newest last. Read only. |
| `get_beamline_scan` | reads | - | Is a scan running on the beamline that this program did not start (ScanServer busy, e.g. a COOX Map or SPEM)? While it runs, start_scan is refused. Read only. |
| `read_analyser` | reads | `image` (boolean) | Every value of the analyser program GenAcqTE.vi, as on its front panel and on the Analyser page: acquisition state, region parameters, deflectors, detector window and parameters, scales, lens mode / pass energy lists. image=true adds the current image (shape, axes, total, EDC). Read only. |
| `get_acquisition_mode` | reads | - | How the analyser program GenAcqTE.vi is driven and where the scan data go: 'tango' (as COOX: Tango device i12-m-cx1/ex/mbs, NeXus on the server through the RecordingManager) or 'direct' (TCP server of GenAcqTE.vi, files on this PC), with the recording settings and what the A1Soft files say GenAcqTE.vi starts with. Read only; the mode is set in config/acquisition.json. |
| `get_scan_points` | reads | `last` (integer) | Last points of the current or last scan. |
| `get_scan_cut` | reads | `point` (integer), `energy` (number), `width` (number) | 2D analyser cut (angle x kinetic energy) of one point of the current or last scan (default: the last one): shape, axes, spectrum summed over the angles (EDC) and, with an energy, the angular profile there (MDC). Read only. |
| `start_scan` | **acts** | `scan*` (string), `parameters` (object) | ACTS ON THE BEAMLINE: start a scan (moves axes, drives the analyser). Refused in read-only mode or when agent control is disabled. Run scan_dry_run first. |
| `control_scan` | **acts** | `action*` (pause / resume / stop) | Pause, resume or stop the running scan. Stopping does not move axes back. |
| `send_command` | **acts** | `device*` (string), `command*` (string), `argument` | ACTS ON THE BEAMLINE: send a command (e.g. Open, Close) to a device. Refused in read-only mode or when agent control is disabled. Only commands offered by the interface are accepted. |
| `write_attribute` | **acts** | `device*` (string), `attribute*` (string), `value*` | ACTS ON THE BEAMLINE: write a set-point. Refused in read-only mode or when agent control is disabled. Only set-points of the interface are accepted. Checked first as in the windows: the staff's motor limits, the limits of a scan axis and, for the sample stage, piezo, ZP S and CAP S, the anti-collision model on the positions read now; a refusal sends nothing. |
| `save_panel_pdf` | reads | `panel*` (string), `path` (string) | The readings of a panel (state and every readable attribute of its devices, read now) as a PDF, as its Print / PDF button prints them. Writes the PDF file only (default ~/Prints/); nothing is sent to the beamline. |
| `list_saved_trends` | reads | - | The saved trends offered when the Trend opens (the ATK Trend's own files and attribute lists of config/trends/library/): their curves, and those not in the Tango library. Reads only. |
| `interpret_request` | reads | `text*` (string) | Turn the person's request (in English words) into the tool to call. Answer 'clear': call its next_call. 'unclear': show the person the numbered options and ask which one is meant; never pick one yourself. Reads only. |
| `get_acquisition_state` | reads | - | Data acquisition now: setup (normal / beam_no_optic / no_beam_no_optic), restart after a beam loss on or off, the data connection, the data format, the scan running and whether the inputs are locked by a scan. Reads only. |
| `set_acquisition_setup` | **acts** | `setup*` (normal / beam_no_optic / no_beam_no_optic) | Data acquisition's Setup: 'normal' (beam, ZP or capillary in place), 'beam_no_optic' (ZP and capillary parked), 'no_beam_no_optic' (test without beam). Not during a scan. |
| `set_beam_loss_restart` | **acts** | `on*` (boolean) | Data acquisition's check box 'Restart the scan after a beam loss': on = a beam loss closes VS.10 and pauses the scan, beam back = it opens again and goes on. Not during a scan. |
| `get_data_connection` | reads | - | The data connection (Data storage): connected or not, project, folder of the new files, file name prefix, whether the scans need it here, the last project. Reads only. |
| `connect_data` | **acts** | `project*` (string), `folder` (string), `prefix` (string) | Connect the data to a project. Only 'com-antares' (commissioning, no password): a proposal needs its password, which the person types in Data storage (never through an agent). |
| `set_data_folder` | **acts** | `folder*` (string), `prefix` (string) | The folder of the new files inside the connected project (made if new) and the start of their names. Not during a scan. |
| `disconnect_data` | **acts** | - | Disconnect the data (Data storage's Disconnect). Not during a scan. |
| `browse_data_folder` | reads | `folder` (string) | One folder of the connected project: its subfolders and files. Reads only. |
| `get_data_format` | reads | - | The Data format card: what the NeXus file records about the beamline, 'snapshot' (read once per scan step) and 'per_point' (read at every point), defaults and suggestions. Reads only. |
| `set_data_format` | **acts** | `snapshot` (array), `per_point` (array), `add` (object), `remove` (object) | Change the Data format lists for the next scans. Items are 'domain/family/member/attribute'. snapshot / per_point replace a list; add / remove change it item by item, e.g. add={"per_point": ["i12-m-cx1/ex/tc.2/temperature"]}. Not during a scan. |
| `reset_data_format` | **acts** | - | The Data format lists back to the configuration's (the Default button). Not during a scan. |
| `check_scan_list` | reads | `steps*` (array) | Check a scan sequence without starting it: the points of each step, what is refused and the warnings (lens mode, polarisation). Sends nothing. |
| `load_scan_list` | reads | `path*` (string) | Read a scan list file saved by Data acquisition (Save of the scan sequence). Reads only. |
| `save_scan_list` | **acts** | `path*` (string), `steps*` (array) | Save a scan sequence to a .json file (as the window's Save), after checking it. |

## 2. HTTP routes

```
GET  /api/status
GET  /api/sections
GET  /api/equipment?section=C01&type=valve&vacuum=1
GET  /api/equipment/<name>                      state and values of one equipment
GET  /api/vacuum?section=CX1                    state and pressure of valves, pumps, gauges
GET  /api/screens            GET /api/screens/<name>
GET  /api/modules            GET /api/modules/<id>      functional modules and their devices
GET  /api/scans                                         the scans and their parameters
GET  /api/scans/status       GET /api/scans/points?last=50
GET  /api/scans/mode                                    acquisition mode (tango / direct), where the data go
GET  /api/analyser?image=1                              every value of the Analyser page (+ image summary)
GET  /api/scans/dry_run_actions?last=200                the actions listed by the last dry run
GET  /api/scans/beamline                                ScanServer busy with a COOX scan?
GET  /api/scans/cut?point=12&energy=95.6&width=0.05     2D cut of a point: axes, EDC, MDC at an energy
POST /api/scans/<id>/dry_run    body: {"parameters": {...}}   lists the actions, sends nothing
POST /api/scans/<id>/start      body: {"parameters": {...}}   ACTS
POST /api/scans/pause | resume | stop
GET  /api/acquisition                               Data acquisition: setup, beam-loss restart, data, format, scan
POST /api/acquisition/setup         body: {"setup": "normal" | "beam_no_optic" | "no_beam_no_optic"}   ACTS
POST /api/acquisition/beam_restart  body: {"on": true}                ACTS (restart the scan after a beam loss)
GET  /api/acquisition/data                          the data connection (Data storage)
GET  /api/acquisition/data/browse?folder=2026/Run5  one folder of the connected project
POST /api/acquisition/data/connect  body: {"project": "com-antares", "folder": ..., "prefix": ...}   ACTS
POST /api/acquisition/data/folder   body: {"folder": "2026/Run5/Sample_A", "prefix": ...}           ACTS
POST /api/acquisition/data/disconnect                                                                ACTS
GET  /api/acquisition/format                        the Data format card (snapshot, per_point)
POST /api/acquisition/format        body: {"snapshot": [...], "per_point": [...], "add": {}, "remove": {}}   ACTS
POST /api/acquisition/format/reset                                                                   ACTS
POST /api/scans/list/check          body: {"steps": [...]}    points and warnings of a scan list, sends nothing
POST /api/interpret                 body: {"text": "..."}     a request in words -> the tool, or options to ask
POST /api/panels/<id>/pdf        body: {"path": ...}     the panel's readings as a PDF (writes the file only)
GET  /api/trends                                        the saved trends offered when the Trend opens
GET  /api/tools                                         every MCP tool (name, acts, arguments)
POST /api/tools/<tool>              body: {"arguments": {...}}   any MCP tool, same rules (the MCP server uses it)
GET  /api/devices/<domain>/<family>/<member>/state
GET  /api/devices/<domain>/<family>/<member>/attributes/<attribute>
POST /api/devices/<domain>/<family>/<member>/commands/<command>      body: {"argument": ...}
POST /api/devices/<domain>/<family>/<member>/attributes/<attribute>  body: {"value": ...}
```

## 3. api.service.Service

| Method | What it does |
|---|---|
| `acquisition_mode()` | How the analyser is driven and where the data go: mode 'tango' (GenAcqTE.vi as the Tango device, NeXus on the server through the RecordingManager) or 'direct' (TCP server of GenAcqTE.vi, files on this PC), the recording settings, and what the A1Soft files say GenAcqTE.vi starts with. Read only; the mode is changed in config/acquisition.json (acquisition_mode) and needs a restart. |
| `acquisition_state()` | What the Data acquisition window shows above its cards: setup, beam-loss restart, data connection, data format, the scan running (here or in another program), the acquisition mode. Read only. |
| `analyser_readings(image=False)` | Everything the Analyser page shows, read now (reading only), grouped as on the front panel of GenAcqTE.vi: acquisition, region parameters, deflectors, detector window and parameters, scales, lists. image=True adds the image now: shape (slices x energy steps), axes, total, EDC. |
| `axis_of(device, attribute)` | The axis of config/acquisition.json (motors.axes) on device/attribute, or None. |
| `beamline_scan()` | What runs on the beamline: the ScanServer state (busy = a scan this program did not start, e.g. from COOX; scans of this program are then refused). Read only. |
| `beamline_snapshot()` | Compact single-call snapshot of the beamline for small local LLMs: status, optics, exclusive groups, scan state, key stage/optic motors, photon energy, analyser state, and vacuum health summary. |
| `command(device, name, argument=None)` | - |
| `connection_test_report(errors_only=True)` | Result of the last run of tools/readonly_test.py (it is not started from here). |
| `data_browse(folder='')` | One folder of the connected project: its subfolders and its files (newest first). Read only. |
| `data_connect(project, folder='', prefix=None)` | Connect the data to a project. Only the commissioning project (no password) here: the password of a proposal is typed by the person in Data storage, never sent through an agent. |
| `data_connection()` | The data connection of this program: connected, project, folder of the new files, file name prefix, whether the scans need it here, the last project (to go back to), the activity and the last error. |
| `data_disconnect()` | Disconnect the data (as the person's Disconnect: the last project is forgotten). |
| `data_format(brief=False)` | The two lists of the Data format card: snapshot (read once per scan step) and per_point (read at every point), the configuration's defaults, and whether the person's choice differs from them. |
| `data_format_reset()` | Back to the configuration's lists (the Default button). |
| `data_format_set(snapshot=None, per_point=None, add=None, remove=None)` | Change the lists for the next scans: snapshot / per_point replace a list (["device/attribute", ...]); add / remove: {"per_point": [...], "snapshot": [...]} change it item by item. Only attributes that exist are kept (checked by reading them once). Not during a scan (the file of a scan cannot change). |
| `data_set_folder(folder, prefix=None)` | The folder of the new files inside the project (made if new, e.g. 2026/Run5/Sample_A) and the start of their names (default: the last part of the folder). |
| `dry_run_actions(last=200)` | Every action of the last dry run (scan_dry_run / scan_list with dry_run), newest last. Dry runs no longer go to the Data viewer: this is where their list is. |
| `dry_run_write(device, attribute, value)` | Check whether writing `value` to `device/attribute` would pass interlock, scan_guard, motor limits, and anti-collision WITHOUT sending anything to the beamline. |
| `emergency()` | The two emergency actions (priority: close front end, then stop all motors) and their targets. |
| `emergency_do(kind)` | ACTS: "close_front_end" or "stop_all_motors". Needs the same permission as any command. |
| `equipment(section=None, type=None, vacuum_only=False)` | - |
| `exclusive()` | - |
| `exclusive_select(group, option)` | Choose which option may be controlled. Sends nothing, but changes what is allowed, so it needs the same permission as acting. |
| `homing(procedure=None)` | Homing instructions copied from the COOX screens (config/homing.json). |
| `layout(panel=None)` | The tree of the interface: panels > groups > devices (config/layout.json). |
| `motion_checks(device, attribute, value)` | Check a value before it is written; the list of the checks passed, or ApiError 403 (nothing sent). |
| `panel(panel_id)` | One panel: its groups with the devices, what can be read, set and commanded. |
| `panels()` | The panels of the main panel, in the order of their push buttons. |
| `preset_go(group, preset)` | - |
| `preset_plan(group, preset)` | The moves a preset would do, with the current positions. Reads only. |
| `preset_status()` | - |
| `preset_stop()` | - |
| `presets()` | - |
| `read_attribute(device, attribute)` | - |
| `read_equipment(name)` | State and every attribute the interface shows for one equipment (by name or device). |
| `read_errors()` | Reads that fail right now in this process (same content as logs/tango_read_errors.log). |
| `read_state(device)` | - |
| `save_panel_pdf(panel, path=None)` | The readings of a panel as a PDF, as its "Print / PDF..." prints them: the state and every readable attribute of its devices, read now, with the date, server, user, Tango and access on each page. Nothing is sent to the beamline; only the PDF file is written (default ~/Prints/<panel>_<date>_<time>.pdf). |
| `saved_trends()` | The saved trends offered when the Trend opens: the ATK Trend's own files and the attribute lists, with their curves and the curves not in the Tango library. Read only (a trend only reads). |
| `scan_control(action)` | - |
| `scan_cut(point=None, energy=None, width=0.05)` | The 2D analyser cut of one point of the current or last scan (default: the last point with a cut), reduced to numbers an agent can use: shape, axes, the spectrum summed over the angles (EDC) and, if `energy` (kinetic, eV) is given, the angular profile there, integrated over `width` (MDC). The cut itself is the binned copy that the Data viewer shows (scan_results/_live/cut_<n>.npy). |
| `scan_list_check(steps)` | Check a scan sequence without starting it: each step's points (or why it is refused) and the warnings (lens mode, polarisation) of the window's Add / Start. Sends nothing. |
| `scan_list_file(path, steps=None)` | Read a scan list saved by the window's Save (steps not given), or save `steps` there (.json). |
| `scan_list_start(steps, dry_run=True)` | The scan sequence: steps = [{"scan": id, "parameters": {...}}, ...], run in order. |
| `scan_points(last=50)` | The last points of the current or last scan (spectra shortened). |
| `scan_start(scan_id, parameters=None, dry_run=True)` | dry_run=True lists the actions and sends nothing (always allowed). |
| `scan_status()` | - |
| `scans()` | The scans with their parameters (types, defaults). |
| `sections()` | - |
| `set_beam_restart(on)` | The check box "Restart the scan after a beam loss" (off at every start of the program). |
| `set_setup(setup)` | The Setup row: normal / beam_no_optic / no_beam_no_optic (test without beam). Changes how the scans are checked (anti-collision without optic bodies, VS.10 not asked without beam): acting. |
| `status()` | - |
| `tango_tools()` | Java tools of the main panel and of the ATK buttons: TangoRoot folder, Java, jars found, and the result of the last tools/atk_test.py run. Starts nothing. |
| `unclassified()` | Devices in no panel yet, and the devices removed from the interface (with the reason). |
| `vacuum(section=None)` | State and first numeric value (pressure) of every valve, pump and gauge. |
| `write_attribute(device, attribute, value)` | - |
