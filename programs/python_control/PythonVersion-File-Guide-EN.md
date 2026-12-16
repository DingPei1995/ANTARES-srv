# The PythonVersion folder: what each file is, and how much it matters

This guide describes every file of `D:\AntaresSupervision\PythonVersion`, the Python
interface that replaces the COOX project (`..\COOXVersion`). Read it with
`README.md` (how to use the program), the technical document in `docs/technical/` at the top of ANTARES-srv (PDF, Python Control and the Beamtime Assistant) and the `README.md` of each folder. Developer notes are in `_internal/`, which is not part of the delivery.

**How to read it**

- **Importance** — **Critical**: the program does not work, or is not safe, without it.
  **Important**: carries one feature. **Supporting**: helpers, launchers, documentation.
  **Generated**: produced by a command; do not edit by hand.
- **Tested** says what was checked. The interface was checked in **simulation**, without a
  screen (off-screen rendering). The Tango access code was checked with **real PyTango and
  local test devices**, and **read-only on the ANTARES control system** (2026-11-12). Nothing has
  been written or sent to the beamline yet.

About 15,000 lines of Python in 73 files (launchers and empty `__init__.py` included).

---

## 1. The short version

- **One door to the hardware**: `tango_access/gateway.py` (read-only switch, HU60 / HU256 lock).
- **One file decides what each panel shows**: `config/layout.json` (panels, groups, the
  STOP of each group, names, removed devices). The result is in `docs/python_control/UI_TREE.md` (top of ANTARES-srv).
- **One data file**: `data/interface.json`, generated from the COOX project by `extract/`.
- **One start-up**: `ui/app.py`. Every launcher ends there.
- **One window, pages on the left** (since 2026-12-14, `ui/shell.py`; `"ui_layout": "windows"` gives one window per
  function): a page reads its devices only while it is shown; closing a parent closes its children (`ui/windows.py`).
- **Three programs**: the main panel (`ANTARES.pyw`), Data acquisition
  (`Data_Acquisition.pyw`, with the scan engine `acquisition/`) and the Data viewer
  (`Data_Viewer.pyw`, files only). They share no memory.
- **Agents** use `api/service.py` through HTTP or MCP. **Every new function must be added
  to `api/service.py`, `api/http_server.py` and `mcp_server/server.py` (its words to `mcp_server/intent.py`), then regenerate
  `mcp_server/API.md` (`python -m mcp_server.catalog --write`).** ARPES viewer is the reference for the
  agent interface (protocol, readOnlyHint, generated reference, token file of the HTTP API).

---

## 2. Top level

| File | Function | Importance | Tested |
|---|---|---|---|
| `ANTARES.pyw` | Double-click launcher of the main panel, no console | Supporting | Simulation |
| `Data_Acquisition.pyw` | Double-click launcher of the Data acquisition program (own process) | Supporting | Simulation (window built in the tests; not started with pythonw on Windows) |
| `Data_Viewer.pyw` | Double-click launcher of the Data viewer (own process, files only, no Tango) | Supporting | Operation PC (monitor test 2026-11-12, old 1D version) |
| `runtime/single_instance.py`, `runtime/programs.py` | One copy of each program (a second start brings the first to the front); starting another program of the interface | Important | Operation PC |
| `ui/viewer.py` | The Data viewer: right = analyser cut (angle x energy) of a point, growing while it integrates; left = constant-energy map (Map / hv scan), total-intensity image (SPEM / focus), spectrum (test run) or curves; progress and log below | Important | Simulation, `tests/test_viewer.py` |
| `ui/imageview.py` | `ImageView`: 2D array as a colour image with real axes, colour tables, marker lines, click in axis units; `LevelBar`: Min% / Max% / Gamma / Clip as ARPES viewer (numpy, no plotting library) | Important | Simulation |
| `stage_model/` | Copy of the core of ANTARES-stage-alignment (stage, geometry, collision, calibration, schematic); only `DEFAULT_FOLDER` changed (`tools/sync_stage_model.py`). Used by the anti-collision check before every scan (`acquisition/preflight.py`). Configurations in `config/stage_alignment/` | Important | Simulation |
| `ui/plot.py` | `PlotWidget`: curves (beamline alignment, test-run spectrum) | Supporting | Simulation |
| `main.py` | Same as `ANTARES.pyw` from a terminal; `--module <panel>`, `--simulate`, `--tango`, `--tango-host`, `--read-only` | Supporting | Yes |
| `ANTARES_Tango_ReadOnly.pyw` | Main panel on the **real Tango system, read-only forced** | Important | Not on the beamline |
| `Tests_done\Run_Tango_ReadOnly_Test.bat` | Runs `tools/readonly_test.py` in a console and waits | Supporting | Operation PC, 2026-11-12 |
| `Tests_done\Run_Acquisition_ReadOnly_Test.bat` | Same tool with `--acquisition`: only the devices of Data acquisition, every attribute of each; reports in `logs/acquisition_test/` | Supporting | Operation PC, 2026-11-12 |
| `Tests_done\Run_Acquisition_Monitor.bat` | Runs `tools/acquisition_monitor.py`: read-only monitor of a running COOX measurement; its cuts and map go to the Data viewer | Supporting | Operation PC, 2026-11-12 (1D version) |
| `Tests_done\Run_ATK_Test.bat` | Runs `tools/atk_test.py` (ATK / Jive / Astor connection test, read-only) | Supporting | Operation PC, 2026-11-12 |
| `Tests_done\Run_Encoding_Probe.bat`, `tools/encoding_probe.py` | Read-only probe: which PyTango call fails on the latin-1 units, with and without `ORBnativeCharCodeSet=UTF-8` | Supporting | Operation PC, 2026-11-12 |
| `Setup_Python.bat` | Run once where `python` is not on the PATH: finds python.exe (or asks), writes `python_path.txt`, checks PyQt5 / PyTango / numpy, creates `Shortcuts\*.lnk`, optional per-user `.pyw` association | Supporting | Operation PC |
| `tools/find_python.bat` | Sets `ANTARES_PY` / `ANTARES_PYW`; used by the `Run_*.bat` of `Tests_done\` | Supporting | Operation PC |
| `README.md`, `PythonVersion-File-Guide-EN.md`, `FOLDERS_AND_UPLOAD.md` | User documentation, this file, folder map and what to upload | Supporting | – |
| (`docs/`) | Moved to the top of ANTARES-srv (2026-12-02): `docs/technical/` (technical document), `docs/python_control/` | Supporting | – |
| `_internal/` | Developer notes (a README only; the handover is ANTARES-srv `HANDOFF.md`, the tools of the technical document `docs/technical/tools/`). **Not delivered** | – | – |
| `requirements.txt` | `PyQt5`, `numpy` (Data viewer), and `pytango` for the real connection | Supporting | – |

---

## 3. Folders

### 3.1 `apps/` — one launcher per panel

`Vacuum.pyw` (`vacuum`), `Prep_chamber_sample_stage.pyw` (`prep`), `Undulator.pyw` (`source`),
`Beamline_optics.pyw` (`optics`), `Main_chamber_positions.pyw` (`chamber`), `Trend.pyw` (`trend`), `Homing.pyw` (`homing`).
Each opens that panel alone, as its own process. Supporting.

### 3.2 `config/` — settings

| File | Function | Importance | Tested |
|---|---|---|---|
| `settings.json`, `settings.py` | Backend, Tango host, **`read_only`**, unlock, agent control, API, poll period, `release_connections_after_s`, `staff_password`, `tango_root`. The command line can only add safety | Critical | Yes |
| `layout.json` | **The panels** (order of the push buttons) and, per panel, the groups: devices, the group STOP, `popup` (own window), `readonly`, `attrs`, `presets`, pictures, `exclusive`; `labels` (COOX names); `exclude` (devices not shown, with the reason) | Important | Yes |
| `layout.py` | Reads `layout.json`, places each device, builds the one STOP of each group, prints the tree. No Qt | Important | Yes |
| `emergency.json` | The two emergency buttons: front-end close command, the list of stop commands, `confirm` per action (front end asks, stop motors does not) | Critical | Simulation; list not verified on the beamline |
| `vacuum.json`, `vacuum.py` | Pressure limits → colour (green / yellow / red), per device, per type, default | Important | Yes; **the numbers are starting values** |
| `presets.json` | One-key positions (PREVAC only): axes, targets (COOX texts), order, stop command, `ask` (question before starting) | Important | Simulation |
| `homing.json` | Homing instructions copied word for word from the COOX screens | Important | – |
| `acquisition.json` | Names used by the scans: analyser, motors, photon energy, polarisation, diodes, recording, SPEM and focus axes, read-backs. Every block `"verified": false` | Important | Simulation only |
| `state.json` | Written by the program: which undulator is in use | Generated | Yes |
| `trends/` | Trend configuration files saved by the user | Generated | Yes |

### 3.3 `extract/` — from the COOX project to data

Needed only to rebuild the data: `python -m extract.build_model D:\AntaresSupervision`.

| File | Function | Importance | Tested |
|---|---|---|---|
| `coox_binary.py` | Scanner for COOX binary files (`.view`, `.cbvi`, `.cview`, `.cbus`, `.lay`, `.eng`): nodes, geometry, bean properties, parameter links, actions. The format is undocumented; this was built by studying bytes | Important | On all 620 project files |
| `build_model.py` | (`_write_target`: the COOX "input + Go" components become set-points.) Loads the project, follows the chain instance → visual → bean to give every widget its Tango device, then builds `interface.json` | Important | Yes |
| `functions.py` | Turns the widgets of a screen into "functions per device" (state, attributes, set-points, commands), and matches the text written beside a device | Important | Yes |
| `modules.py` | **Which device and which screen belong to which module** (`MODULES`, `SCREEN_OVERRIDES`); chamber pictures and type symbols; **valve connections** read from the vacuum synoptic | Important | Yes |

### 3.4 `data/` and `assets/`

| File | Function | Importance |
|---|---|---|
| `data/interface.json` | Sections, equipment (valves with `connects` / `role`), devices, screens, pictures. Generated by `python -m extract.build_model <COOX folder>` | Generated, Critical |
| `assets/images/*` | Pictures of the COOX project: chamber drawings, equipment symbols, and `prevac_axes.jpg`, `prevac_positions.jpg`, `cx1_main.jpg`, `cx1_prep.jpg` (copied by hand from `COOXVersion/res/image`: `21.jpg`, `Diapositive1.JPG`, `CX1.jpg`, `Prep_Ch_SPEM.jpg`) | Generated / Supporting |

### 3.5 `tango_access/` — the only code that talks to the control system

| File | Function | Importance | Tested |
|---|---|---|---|
| `gateway.py` | **The single door.** Reading always allowed; `command()`, `write_attribute()` and `emergency_command()` refuse in read-only mode; exclusive groups; `actions.log`; `logs/operations/` (one file per day, a week kept); failed reads log | Critical | Yes |
| `backend_tango.py` | Real backend (PyTango). Type conversion, second read-only lock, `release_idle()` (drops the connections of devices not used for a while) | Critical | Real PyTango, local devices |
| `backend_sim.py` | Fake devices | Important | Yes |
| `poller.py` | Background reading of what the open windows subscribed to; failed devices are retried later; asks the backend to release idle connections | Critical | Yes |
| `interlock.py` | Exclusive groups (HU60 / HU256) | Important | Yes |
| `errors.py` | Sorts Tango errors into causes with a hint | Important | Yes |

### 3.6 `acquisition/` — scans and one-key positions

| File | Function | Importance | Tested |
|---|---|---|---|
| `scans.py` | The scans: `map_cut`, `photon_energy`, `spem`, `focus`, `beamline_alignment`, and `set_beam` (step of a scan list). Parameters (schema), validation, loop; `view` = what the Data viewer draws; recording order of the COOX `.moml` | Important | Simulation, dry runs |
| `generic.py` | The generic scan of Data acquisition (as the ScanServer): every scan window fills a Plan (axes, sensor, regions, outer loop), `execute` runs it, `check` makes the checks before the start | Critical | Simulation |
| `preflight.py` | Checks before every scan on the positions read now: anti-collision with the QuickAlignment model, the same sample point kept during S-Rn / S-Rz scans, size limit of 2D scans (with the slices saved in the file) | Critical | Simulation |
| `engine.py` | `ScanManager`: one scan or one **list of scans** at a time (start, pause, resume, stop, log, result files + `.npz` of the cuts); writes the live file and the cuts for the Data viewer; `ScanContext`: what a scan may do | Important | Simulation |
| `livedata.py` | The 2D cuts between the programs: Image32 -> float32 array, binning, axes `[first, step, n]`, atomic `.npy` writes in `scan_results/_live/` | Important | Simulation |
| `presets.py` | `PresetManager`: plan and run of a one-key position, one axis at a time | Important | Simulation |
| `analyser.py` | `Analyser` interface: `TangoMbsAnalyser` (the real link: the LabVIEW program `GenAcqTE.vi` is the Tango device `i12-m-cx1/ex/mbs`; names checked read-only, acquisition never sent; returns the 2D image and its axes, sends the growing image during the acquisition), `DirectMbsAnalyser` (direct mode: the same through the TCP server of `GenAcqTE.vi`), `SimulatedAnalyser` (fake ARPES cuts) | Important | Simulated only |
| `analyser_readout.py` | The items of the Analyser page, grouped as the front panel of `GenAcqTE.vi`; `read_all` for the API / MCP; image summary | Important | Fake server only |
| `modes.py` | The acquisition mode `tango` / `direct` (`acquisition_mode` in `config/acquisition.json`): analyser device, storage, check of the A1Soft `HardwareDefinitions.txt` | Important | Simulated + fake server |
| `mbs_tcp.py` | Client of the TCP server inside `GenAcqTE.vi` (command / data / live sockets, JSON GET / SET / ACTION, binary image header) and the pseudo device with Tango names | Important | Fake server only |
| `storage.py` | Where the data go: `ServerStorage` (RecordingManager commands, per region or per cut) and `LocalStorage` (files on this PC: `.npy` per cut or `.h5`) | Important | Fake server only |
| `scanserver.py` | Optional: Map/Cut points made by the ScanServer `scan.1` as COOX (`scanserver.points_by`) | Optional | Dry run only |

### 3.7 `widgets/` — building blocks

| File | Function | Importance |
|---|---|---|
| `base.py` | `Scope`: subscriptions that end with the page (`release`, `set_active`), read-only and lock handling, **confirmation before every write and command** | Critical |
| `indicators.py` | `StateChip`, `StatusText`, `ValueField` (always right-aligned; long texts elided, full value in the tooltip), `PressureField` (coloured pressure) | Important |
| `controls.py` | `CommandButton`, `SetEntry` (input field + Go beside the read-only value; the typed value stays), `SetButton` (booleans, "Go"), `AtkButton`, `StopButton` (the one red STOP of a group, no confirmation) | Important |
| `device_table.py` | Several devices in one box as one grid (columns line up; one row per value; ATK right after the buttons, free space after it). `VALUE_WIDTH` = width of every read value box | Important |
| `device_card.py` | One device with many values | Important |
| `flow_layout.py`, `style.py` | Wrapping layout; colours and style sheet (STOP and emergency button looks are here) | Supporting |

### 3.8 `ui/` — windows and pages

| File | Function | Importance |
|---|---|---|
| `app.py` | Start-up: logging, settings, Gateway, Poller, emergency manager, API; `AppContext` opens windows (one per key), staff question, emergency result box | Critical |
| `windows.py` | `Header` (read-only switch, the two emergency buttons), `BaseWindow` (child windows close with their parent, release of readings), `MainPanel`, `PanelWindow` | Critical |
| `pages.py` | `GroupsPage` / `GroupBox` (a panel from `layout.json`), `HomingPage`, `HomingProcedurePage`, `UnclassifiedPage` | Important |
| `vacuum.py` | `VacuumPage` (synoptic as in COOX), `ChamberPage` (one chamber), `ValveDialog` (Open / Close window of a valve) | Important |
| `synoptic.py` | `BeamlineMap` of the main panel, `ValveMark` (clickable valve); `picture_label(..., same_height=True)` trims the white margins of a chamber drawing and scales it to a fixed height (all chamber drawings the same height) | Important |
| `panels.py` | `ExclusiveBar` (undulator in use), `PresetPanel`, `InstructionPanel` | Important |
| `trend.py` | `TrendWindow`, `TrendPlot`, `TrendSampler` (reader thread), add-curve dialog, config and CSV files | Important |
| `acquisition.py` | `AcquisitionWindow` (cards in the order of the launcher, Motor scan and SigRay in staff mode only; only one of the analyser measurements open at a time; holds the scan sequence), `QueuePage`, `RecordingPage` | Important |
| `scan_page.py` | `ScanPage`, `ScanForm` (built from the scan schema), `RunPanel`, `AnalyserStrip` (one read-only analyser line + button to the Analyser page), `Monitor` (live read-backs), `PlotWidget` | Important |
| `analyser_page.py` | The Analyser page: GenAcqTE.vi as on its front panel (values in full, Set, Start / Stop), image E vs K, Save readings | Important |

### 3.9 `api/`, `mcp_server/`, `runtime/`, `tools/`, `tests/`, `docs/`

| File | Function | Importance | Tested |
|---|---|---|---|
| `api/service.py` | Everything an agent may ask, with the agent rules | Important | Yes |
| `api/http_server.py` | Local JSON API (`127.0.0.1:8765` main panel, `8766` Data acquisition) | Important | Yes (simulation) |
| `mcp_server/server.py`, `mcp_server/__main__.py` | MCP server over stdio (`python -m mcp_server`), 55 tools (`get_scan_cut`: EDC / MDC of a cut; everything of Data acquisition, sent to the running Data acquisition program), `ACTING` = the 18 tools that act | Important | stdio, `tests/test_catalog.py`, `tests/test_agent_acquisition.py` |
| `mcp_server/intent.py` | `interpret_request`: the person's words (English) -> the call, or numbered options when not sure (for small local models) | Important | `tests/test_agent_acquisition.py` |
| `mcp_server/local_chat.py` | `python -m mcp_server.local_chat`: a local model (llama.cpp, OpenAI-compatible) in a terminal chat; two tools; the person says `[y/N]` before every call that acts | Optional | `tests/test_agent_acquisition.py` (fake model server) |
| `mcp_server/protocol.py` | The MCP protocol: the same file as ARPES viewer's `agent/protocol.py` (keep identical) | Critical | `tests/test_catalog.py` |
| `mcp_server/catalog.py`, `mcp_server/API.md` | The agent's reference, generated from the tools, the HTTP routes and `api/service.py` (`python -m mcp_server.catalog --write`) | Important, Generated | `tests/test_catalog.py` |
| `api/bridge.py` | Port + random token of the running program's HTTP API in `~/.antares_supervision/agent_bridge_<program>.json` (as ARPES viewer's agent bridge); `request()` client | Important | Simulation |
| `runtime/emergency.py` | `EmergencyManager`: priority queue (front end first), parallel stop commands, result summary | Critical | Simulation |
| `config/tango_corrections.json`, `config/corrections.py` | What the real Tango system showed (missing attributes, read-only attributes, renamed commands, commands needing an argument); applied to `data/interface.json` when it is loaded | Important | From the read-only test of 2026-11-12 |
| `runtime/alarms.py`, `config/alarm_names.json` | The PANIC alarms written readably in English and French (titles, device names, units, the rule in words); sending through PyAlarm's SendMail (the only sender the mail server accepts) | Important | `tests/test_alarm_notifier.py`, `tests/test_alarm_review.py` (top) |
| `runtime/alarm_notifier.py`, `config/alarm_rules.json` | The alarm notifier: rules with normal / warning / alarm limits, one email per category and episode, fixed format (chamber, device, reading in red / yellow, normal in green). NOT started: disabled, rules proposed | Important | `tests/test_alarm_notifier.py` |
| `runtime/atk.py` | Starts ATKPanel for a device; finds TangoRoot and Java (`tango_root`, `java` settings) | Important | Not on the operation PC |
| `runtime/trend_library.py`, `ui/trend_chooser.py`, `config/trends/library/` | The saved trends offered when the Trend opens (ATK files and attribute lists from the beamline's Config_Trends / ConfigTuning), the "what to read?" window | Important | `tests/test_trend_library.py` |
| `widgets/printing.py` | Print / PDF of a page: what it shows (picture, readings, tables, logs), A4 pages with a header line, printer or PDF, the dialog; `attach()` for windows that are not Python Control's | Important | `tests/test_printing.py` |
| `runtime/atk_trend.py` | The Trend on Tango: ATK's Trends window (TangoRoot `bin/linux/atktrend`, or java with the Trend class); writes ATK settings files from trend curves (`config/trends/atk/`) | Important | srv11 (2026-11-30) |
| `runtime/tango_tools.py` | Starts Jive / Astor (cards of the main panel), read-only while the program is; `availability()` for the API and the ATK test | Important | Not on the operation PC |
| `runtime/crash_guard.py`, `runtime/launcher.py` | Logs and hooks that keep the program alive; used by the `.pyw` files | Critical / Supporting | Yes |
| `tools/readonly_test.py` | **Read-only test of the Tango connection**; also checks that the commands of the STOP and emergency buttons exist | Critical | Simulation, local Tango devices |
| `tools/atk_test.py` | **ATK connection test**: TANGO_HOST, TangoRoot jars, Java version, database TCP port, PyTango check of a test device, then ATKPanel `-ro`, Jive `-r`, Astor `-db_ro` started with the interface's own command lines, Java output captured | Important | Run in a Linux VM without display (Java starts, classes load, headless error detected); not on Windows |
| `tools/beamline_check.py` (`Run_Beamline_Check.bat` in the root) | **One read-only check for the acquisition update**, safe during a measurement (no write, no command, no connection to GenAcqTE.vi's TCP server, image read once, spaced reads, 5 min passive watch) + a snapshot of the real readings of the whole interface; one zip `logs/beamline_check/beamline_check_<time>.zip` | Important | Simulation only |
| `Data_Acquisition_Tango_ReadOnly.pyw` | Data acquisition on the REAL Tango system, forced read-only (whatever settings.json says): to compare the Analyser page with LabVIEW | Supporting | Not yet opened |
| `tango_access/units.py` | Units as shown: a unit stored broken in a device configuration ('ï¿½') becomes '°' for an angle, else '?' | Supporting | Simulation (snapshot of 2026-11-24) |
| `tools/use_snapshot.py` | Installs the snapshot of a beamline check as `data/sim_snapshot.json`: the simulation then shows the real readings (`--remove` to undo) | Supporting | Simulation |
| `tools/mbs_tcp_probe.py`, `tools/scanserver_probe.py` | Detailed probes of the TCP server of GenAcqTE.vi (sends GET) and of the ScanServer / RecordingManager; for when nobody measures | Supporting | Simulation / fake server |
| `tools/acquisition_monitor.py` | Read-only monitor of the measurement running now (COOX or this program): changes of the analyser, ScanServer, RecordingManager, storage chain; the analyser image about once a second to the Data viewer (map against DeflX) | Important | Operation PC, 2026-11-12 (1D version); 2D part in simulation |
| `tools/print_tree.py` | Writes `docs/python_control/UI_TREE.md` (top of ANTARES-srv) | Supporting | Yes |
| `tools/sync_stage_model.py` | Development machine: copies the core of ANTARES-stage-alignment into `stage_model/` (only `DEFAULT_FOLDER` rewritten) and its `configs/calibration_*.json` into `config/stage_alignment/`, removes the calibrations gone upstream, records the commit in `stage_model/README.md`; `--check` | Supporting | Yes |
| `tests/test_catalog.py` | 10 checks: API.md up to date, protocol and answers as ARPES viewer | Important | Passes |
| `tests/test_viewer.py` | 28 checks (incl. Min% / Max% / Gamma / Clip and the integrated EDC) of the Data viewer with simulated Map, hv, SPEM scans, a test run and the monitor (real image size 800 x 983): cut growing, constant-energy map, SPEM image, clicks, saved `.npz`, API cut. `--shots` writes `docs/python_control/screenshots/3*_viewer_*.png` | Important | Passes |
| `tests/test_ui_panels.py` | 81 checks of the windows (incl. the 2026-11-12 requests: no emergency buttons in Vacuum / Undulator / chamber windows, no Init outside Homing, same value-box width and right alignment, ATK beside its line, piezo Xmao read-only, Jive / Astor cards) (off-screen): release of readings, parent/child, memory, trend, Data acquisition. `--shots` writes `docs/python_control/screenshots/` (top of ANTARES-srv) | Important | Passes |
| `tests/test_presets_interlock.py` | 43 checks: layout, lock, one-key positions, emergency, agent rules | Important | Passes |
| `tests/test_tango_backend.py` | 49 checks with real PyTango and local devices | Important | Passes |
| `docs/python_control/UI_TREE.md` (top of ANTARES-srv), `docs/python_control/screenshots/*.png` | The interface tree; off-screen screenshots from simulation (`3*_viewer_*` = Data viewer) | Generated | – |

### 3.10 Created at run time

`logs/` (`app.log`, `app_<panel>.log`, `app_acquisition.log`, `app_viewer.log`, `mcp.log`, `actions.log`, `operations/` (one file per day, a week kept),
`tango_read_errors.log`, `fatal.log`, `tango_test/`, `acquisition_test/`, `atk_test/`, `acquisition_monitor/`),
`scan_results/` (one JSON per scan, `.npz` with its binned cuts; `_live/` = scratch folder of the running
scan, emptied at each start), `trend_data/` (CSV saved from a trend).

---

## 4. Where to change what

| I want to… | Edit |
|---|---|
| Change what a panel shows, the order, a name, the STOP of a group, make a group a pop-up window, remove a device | `config/layout.json` (then `python tools/print_tree.py`) |
| Change the emergency stop list or make the buttons ask first | `config/emergency.json` |
| Change the pressure colours | `config/vacuum.json` |
| Change a one-key position or the question asked before it | `config/presets.json` |
| Change the homing text | `config/homing.json` |
| Change the vacuum synoptic (rows, what each chamber box shows) | `ui/vacuum.py` |
| Change colours, button looks | `widgets/style.py` |
| Add or change a scan, its axes, the analyser names | `acquisition/scans.py`; `config/acquisition.json` |
| Change what the Data viewer shows, the colour tables, the size of the kept cuts | `ui/viewer.py`, `ui/imageview.py`; `live_data` in `config/acquisition.json` |
| Connect the analyser's LabVIEW program | Two modes, `acquisition_mode` in `config/acquisition.json`: `tango` (Tango device `i12-m-cx1/ex/mbs`, NeXus on the server) or `direct` (TCP server of `GenAcqTE.vi`, files on this PC); `docs/python_control/ACQUISITION_MODES.md` |
| Fix how Tango is called | `tango_access/backend_tango.py`, then `tests/test_tango_backend.py` |
| Fix a name reported by the read-only test | `extract/` rules then rebuild, or `config/*.json` |
| Add something agents can do | `api/service.py`, then `api/http_server.py` **and** `mcp_server/server.py` (a tool that acts: add it to `ACTING`), then `python -m mcp_server.catalog --write` |
| Change the safety defaults | `config/settings.json` |

---

## 5. COOX functions not ported

The full list is in the technical document (`docs/technical/`). In short:

| Not ported | Size | Likely needed later |
|---|---|---|
| Passerelle sequence screens other than the five scans | 35 screens | LineScan and the sequences kept in Test-data `not_implemented/` (Pinhole, Pinhole_vs_WRz, SaveLeedToNexus, scanHU256). Homing is one-key, following the written texts (`acquisition/homing.py`); pre-defined positions are one-key positions |
| Relative moves and other script-driven input fields | 332 widgets | Yes (motor step buttons) |
| Scan viewers and charts | 186 widgets | Maybe |
| Camera images and spectrum tables | 20 widgets | Yes (camera screens show values only) |
| Buttons that start workstation programs (Jive, Astor, ATK Trend, screenshot, DataStorage) | 9 | Maybe |
| User access levels, script-driven interlock and security indicators | – | To decide |
| NeXus recording | off, unverified; order from the `.moml` | Yes |
| Scans driven by the ScanServer (as COOX: pre-configured scans `root/GS/FS/LineScan_FS_MBS_DeflX`, `root/GS/Microscopy/Img/Scan2D_MBS_vs_PIX_PIY`) | – | **Yes**, before recording |
| XIA preset and ROI settings in the image scans | – | If fluorescence is used |
| Help screens without device (27), equipment instances without device (15) | – | The help texts hold useful operating values |
| Widgets whose device is set at run time by COOX | 161 | Case by case |

---

## 6. Open points

1. **Nothing written or sent to the beamline yet.** Next: writes and commands step by step (technical document, section 14), then the first MBS acquisition started by this program.
2. **ScanServer**: COOX makes the points of Map and SPEM with the ScanServer and records them through it; this program steps the axes itself. Decide before switching the recording on (technical document, section 8).
3. **Windows were only rendered off-screen** in this folder's tests; on the operation PC the old version was opened. Look at the new Data viewer during a COOX measurement (`Tests_done\Run_Acquisition_Monitor.bat`).
4. **Emergency list and group STOP commands**: the commands exist (read-only test); never sent.
5. **Pressure limits** are starting values. Removed from the interface on request (the devices are only hidden: rules of `exclude` in `config/layout.json`, the data stay in `data/interface.json`; to bring one back, remove its rule and add the device to the `devices` of a panel): Diagnostics, DEB, state composers (their STOP still used), attributelistwriter, Keithley, XIA / DTC, cameras, interferometer, MAO, Scienta, Details windows, COOX screen pages, inline Stop, `Init` (outside Homing), PREVAC "Go to LEED 2".
6. **MCP** was not tried with a real MCP client.
