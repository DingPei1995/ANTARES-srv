# The PythonVersion folder: what each file is, and how much it matters

This guide describes every file of `D:\AntaresSupervision\PythonVersion`, the Python
interface that replaces the COOX project (`..\COOXVersion`). Read it with
`会话交接文档.md` (handover) and `README.md` (how to use the program).

**How to read it**

- **Importance** — **Critical**: the program does not work, or is not safe, without it.
  **Important**: carries one feature. **Supporting**: helpers, launchers, documentation.
  **Generated**: produced by a command; do not edit by hand.
- **Tested** says what was checked. The interface was checked in **simulation**, without a
  screen (off-screen rendering). The Tango access code was checked with **real PyTango and
  local test devices**. Nothing here has yet talked to the ANTARES control system.

About 11,000 lines of Python in 68 files (launchers and empty `__init__.py` included).

---

## 1. The short version

- **One door to the hardware**: `tango_access/gateway.py` (read-only switch, HU60 / HU256 lock).
- **One file decides what each panel shows**: `config/layout.json` (panels, groups, the
  STOP of each group, names, removed devices). The result is in `docs/UI_TREE.md`.
- **One data file**: `data/interface.json`, generated from the COOX project by `extract/`.
- **One start-up**: `ui/app.py`. Every launcher ends there.
- **Windows, not tabs**: every function is a window opened by a push button; a window
  reads its devices only while it is open; closing a parent closes its children (`ui/windows.py`).
- **Two programs**: the main panel (`ANTARES.pyw`) and Data acquisition
  (`Data_Acquisition.pyw`, with the scan engine `acquisition/`). They share no memory.
- **Agents** use `api/service.py` through HTTP or MCP. **Every new function must be added
  to `api/service.py`, `api/http_server.py` and `mcp_server/server.py`.**

---

## 2. Top level

| File | Function | Importance | Tested |
|---|---|---|---|
| `ANTARES.pyw` | Double-click launcher of the main panel, no console | Supporting | Simulation |
| `Data_Acquisition.pyw` | Double-click launcher of the Data acquisition program (own process) | Supporting | Simulation (window built in the tests; not started with pythonw on Windows) |
| `Data_Viewer.pyw` | Double-click launcher of the Data viewer (own process, files only, no Tango) | Supporting | Not run |
| `runtime/single_instance.py`, `runtime/programs.py` | One copy of each program (a second start brings the first to the front); starting another program of the interface | Important | Not run (needs PyQt5) |
| `ui/viewer.py`, `ui/plot.py` | The Data viewer window and its plot widget (moved out of the scan windows) | Important | Not run (needs PyQt5) |
| `main.py` | Same as `ANTARES.pyw` from a terminal; `--module <panel>`, `--simulate`, `--tango`, `--tango-host`, `--read-only` | Supporting | Yes |
| `ANTARES_Tango_ReadOnly.pyw` | Main panel on the **real Tango system, read-only forced** | Important | Not on the beamline |
| `Run_Tango_ReadOnly_Test.bat` | Runs `tools/readonly_test.py` in a console and waits | Supporting | Not run on Windows |
| `Run_Acquisition_ReadOnly_Test.bat` | Same tool with `--acquisition`: only the devices of Data acquisition, every attribute of each; reports in `logs/acquisition_test/` | Supporting | Simulation only |
| `Setup_Python.bat` | Run once where `python` is not on the PATH: finds python.exe (or asks), writes `python_path.txt`, checks PyQt5 / PyTango / numpy, creates `Shortcuts\*.lnk`, optional per-user `.pyw` association | Supporting | Not run on Windows |
| `tools/find_python.bat` | Sets `ANTARES_PY` / `ANTARES_PYW`; used by every `Run_*.bat` | Supporting | Not run on Windows |
| `Run_Encoding_Probe.bat`, `tools/encoding_probe.py` | Read-only probe: which PyTango call fails on the latin-1 units, with and without `ORBnativeCharCodeSet=UTF-8` | Supporting | Not run on Windows |
| `Run_ATK_Test.bat` | Runs `tools/atk_test.py` (ATK / Jive / Astor connection test, read-only) in a console and waits | Supporting | Not run on Windows |
| `README.md`, `会话交接文档.md`, `PythonVersion-File-Guide-EN.md` | User documentation, handover, this file | Supporting | – |
| `requirements.txt` | `PyQt5`, and `pytango` for the real connection | Supporting | – |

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
| `data/interface.json` | Sections, equipment (with valve `connects` / `role`), devices, modules, screens, pictures. About 0.8 MB | **Critical**, Generated |
| `assets/images/*` | 25 pictures copied from the COOX project: chamber drawings `c01_schema.png` … `c08_schema.png`, `cx1_schema.png`, and equipment symbols `icon_*.jpg` | Important, Generated |

### 3.4 `data/` and `assets/`

| File | Function | Importance |
|---|---|---|
| `data/interface.json` | Sections, equipment (valves with `connects` / `role`), devices, screens, pictures. Generated by `python -m extract.build_model <COOX folder>` | Generated, Critical |
| `assets/images/*` | Pictures of the COOX project: chamber drawings, equipment symbols, and `prevac_axes.jpg`, `prevac_positions.jpg`, `cx1_main.jpg`, `cx1_prep.jpg` (copied by hand from `COOXVersion/res/image`: `21.jpg`, `Diapositive1.JPG`, `CX1.jpg`, `Prep_Ch_SPEM.jpg`) | Generated / Supporting |

### 3.5 `tango_access/` — the only code that talks to the control system

| File | Function | Importance | Tested |
|---|---|---|---|
| `gateway.py` | **The single door.** Reading always allowed; `command()`, `write_attribute()` and `emergency_command()` refuse in read-only mode; exclusive groups; `actions.log`; failed reads log | Critical | Yes |
| `backend_tango.py` | Real backend (PyTango). Type conversion, second read-only lock, `release_idle()` (drops the connections of devices not used for a while) | Critical | Real PyTango, local devices |
| `backend_sim.py` | Fake devices | Important | Yes |
| `poller.py` | Background reading of what the open windows subscribed to; failed devices are retried later; asks the backend to release idle connections | Critical | Yes |
| `interlock.py` | Exclusive groups (HU60 / HU256) | Important | Yes |
| `errors.py` | Sorts Tango errors into causes with a hint | Important | Yes |

### 3.6 `acquisition/` — scans and one-key positions

| File | Function | Importance | Tested |
|---|---|---|---|
| `scans.py` | The scans: `map_cut`, `photon_energy`, `spem`, `focus`, `beamline_alignment`, and `set_beam` (step of a scan list). Parameters (schema), validation, loop | Important | Simulation, dry runs |
| `engine.py` | `ScanManager`: one scan or one **list of scans** at a time (start, pause, resume, stop, log, result files); `ScanContext`: what a scan may do | Important | Simulation |
| `presets.py` | `PresetManager`: plan and run of a one-key position, one axis at a time | Important | Simulation |
| `analyser.py` | `Analyser` interface: `TangoMbsAnalyser` (the real link: the LabVIEW program `GenAcqTE.vi` is the Tango device `i12-m-cx1/ex/mbs`; names checked read-only, acquisition unverified), `LabviewAnalyser` (unused spare, proposed TCP protocol), `SimulatedAnalyser` | Important | Simulated only |

### 3.7 `widgets/` — building blocks

| File | Function | Importance |
|---|---|---|
| `base.py` | `Scope`: subscriptions that end with the page (`release`, `set_active`), read-only and lock handling, **confirmation before every write and command** | Critical |
| `indicators.py` | `StateChip`, `StatusText`, `ValueField` (always right-aligned; long texts elided, full value in the tooltip), `PressureField` (coloured pressure) | Important |
| `controls.py` | `CommandButton`, `SetEntry` (input field + Set beside the read-only value), `SetButton` (booleans), `AtkButton`, `StopButton` (the one red STOP of a group, no confirmation) | Important |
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
| `acquisition.py` | `AcquisitionWindow` (seven cards; only one of the four analyser measurements open at a time; holds the custom scan list), `QueuePage`, `RecordingPage` | Important |
| `scan_page.py` | `ScanPage`, `ScanForm` (built from the scan schema), `RunPanel`, `Monitor` (live read-backs), `PlotWidget` | Important |

### 3.9 `api/`, `mcp_server/`, `runtime/`, `tools/`, `tests/`, `docs/`

| File | Function | Importance | Tested |
|---|---|---|---|
| `api/service.py` | Everything an agent may ask, with the agent rules | Important | Yes |
| `api/http_server.py` | Local JSON API (`127.0.0.1:8765` main panel, `8766` Data acquisition) | Important | Yes (simulation) |
| `mcp_server/server.py` | MCP server over stdio, 32 tools | Important | stdio only |
| `runtime/emergency.py` | `EmergencyManager`: priority queue (front end first), parallel stop commands, result summary | Critical | Simulation |
| `config/tango_corrections.json`, `config/corrections.py` | What the real Tango system showed (missing attributes, read-only attributes, renamed commands, commands needing an argument); applied to `data/interface.json` when it is loaded | Important | From the read-only test of 2026-11-12 |
| `runtime/atk.py` | Starts ATKPanel for a device; finds TangoRoot and Java (`tango_root`, `java` settings) | Important | Not on the operation PC |
| `runtime/tango_tools.py` | Starts Jive / Astor (cards of the main panel), read-only while the program is; `availability()` for the API and the ATK test | Important | Not on the operation PC |
| `runtime/crash_guard.py`, `runtime/launcher.py` | Logs and hooks that keep the program alive; used by the `.pyw` files | Critical / Supporting | Yes |
| `tools/readonly_test.py` | **Read-only test of the Tango connection**; also checks that the commands of the STOP and emergency buttons exist | Critical | Simulation, local Tango devices |
| `tools/atk_test.py` | **ATK connection test**: TANGO_HOST, TangoRoot jars, Java version, database TCP port, PyTango check of a test device, then ATKPanel `-ro`, Jive `-r`, Astor `-db_ro` started with the interface's own command lines, Java output captured | Important | Run in a Linux VM without display (Java starts, classes load, headless error detected); not on Windows |
| `tools/print_tree.py`, `tools/check_connection.py` | Writes `docs/UI_TREE.md`; old name of the read-only test | Supporting | Yes |
| `tests/test_ui_panels.py` | 68 checks of the windows (incl. the 2026-11-12 requests: no emergency buttons in Vacuum / Undulator / chamber windows, no Init outside Homing, same value-box width and right alignment, ATK beside its line, piezo Xmao read-only, Jive / Astor cards) (off-screen): release of readings, parent/child, memory, trend, Data acquisition. `--shots` writes `docs/screenshots/` | Important | Passes |
| `tests/test_presets_interlock.py` | 43 checks: layout, lock, one-key positions, emergency, agent rules | Important | Passes |
| `tests/test_tango_backend.py` | 49 checks with real PyTango and local devices | Important | Passes |
| `docs/UI_TREE.md`, `docs/screenshots/*.png` | The interface tree; 23 off-screen screenshots from simulation | Generated | – |

### 3.10 Created at run time

`logs/` (`app.log`, `app_<panel>.log`, `app_acquisition.log`, `mcp.log`, `actions.log`,
`tango_read_errors.log`, `fatal.log`, `tango_test/`), `scan_results/` (one JSON per scan),
`trend_data/` (CSV saved from a trend).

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
| Connect the analyser's LabVIEW program | It is the Tango device `i12-m-cx1/ex/mbs`: `acquisition/analyser.py` (`TangoMbsAnalyser`), `config/acquisition.json` (`analyser` block); handover doc section 2.4f |
| Fix how Tango is called | `tango_access/backend_tango.py`, then `tests/test_tango_backend.py` |
| Fix a name reported by the read-only test | `extract/` rules then rebuild, or `config/*.json` |
| Add something agents can do | `api/service.py`, then `api/http_server.py` **and** `mcp_server/server.py` |
| Change the safety defaults | `config/settings.json` |

---

## 5. COOX functions not ported

The full list is in `会话交接文档.md`, section 6. In short:

| Not ported | Size | Likely needed later |
|---|---|---|
| Passerelle sequence screens other than the five scans | 35 screens | **Automatic homing** (text and motors are in the Homing module; the sequences are not), LineScan. Pre-defined positions are now one-key positions |
| Relative moves and other script-driven input fields | 332 widgets | Yes (motor step buttons) |
| Scan viewers and charts | 186 widgets | Maybe |
| Camera images and spectrum tables | 20 widgets | Yes (camera screens show values only) |
| Buttons that start workstation programs (Jive, Astor, ATK Trend, screenshot, DataStorage) | 9 | Maybe |
| User access levels, script-driven interlock and security indicators | – | To decide |
| NeXus recording | off, unverified | Yes |
| XIA preset and ROI settings in the image scans | – | If fluorescence is used |
| Help screens without device (27), equipment instances without device (15) | – | The help texts hold useful operating values |
| Widgets whose device is set at run time by COOX | 161 | Case by case |

---

## 6. Open points

1. **No test on the ANTARES Tango system yet.** Run `tools/readonly_test.py`, then `tools/atk_test.py` on the operation PC.
2. **Windows were only rendered off-screen** (Linux, simulation): sizes and fonts on the Windows PC are to be looked at.
3. **Scans were not compared with the `.moml` sequences**; all of `config/acquisition.json` is unverified (MBS start, piezo `X/Y/Z`, M1A = `mir1-mt_rz.2`, polarisation command, recording).
4. **Emergency list and group STOP commands**: the `Stop` of single motors is assumed; the read-only test reports which exist.
5. **Pressure limits** are starting values. What was removed from the interface on request, and how to bring it back, is listed in `会话交接文档.md`, section 7.0.
6. **The MBS analyser** (LabVIEW = Tango device `i12-m-cx1/ex/mbs`) was only read, never written or started; `n_scans` is probably mapped to the wrong attribute (`Frames` instead of `NoScans`). **MCP** was not tried with a real MCP client.
