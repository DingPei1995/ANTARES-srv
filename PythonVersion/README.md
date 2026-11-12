# ANTARES interface — Python version

A Python (PyQt5) interface for the ANTARES beamline: a main panel whose push buttons open
one panel each, and a separate Data acquisition program with the scans.

**Status (2026-11-12)**

- Run and checked in **simulation** only (fake devices). Three test scripts pass:
  `tests/test_ui_panels.py` (68 checks, windows), `tests/test_presets_interlock.py`
  (43 checks), `tests/test_tango_backend.py` (49 checks, needs PyTango).
- **Tango access (read, write, commands) is written and checked against real PyTango**
  with local test devices. **First read-only test on the ANTARES control system: 2026-11-12**
  (three runs; reading works: 177 of 206 devices fully OK, the rest are not used by the interface
  or are recording devices to be renamed; corrections in `config/tango_corrections.json`). ATK,
  Jive, Astor checked. Nothing has been written or sent to the beamline yet.
- **The scans were written without the Passerelle sequence files** (`.moml`), and the
  analyser link is untested. See "Data acquisition" before any real use.

## Start

Install once: `pip install PyQt5` (and `pip install pytango` for the real system).
The operation PC already has Python 3.14.7, PyQt5 and PyTango (installed from an offline kit, 2026-11-12),
but `python` is **not on the PATH** there. Run **`Setup_Python.bat`** once: it finds python.exe (or asks
for its path), writes it to `python_path.txt` (used by every `Run_*.bat` through `tools\find_python.bat`),
checks PyQt5 / PyTango / numpy, creates shortcuts in `Shortcuts\` that start the `.pyw` files with
pythonw.exe, and only if you answer Y associates `.pyw` with that pythonw.exe for your user (HKCU).
This program was developed and tested with Python 3.10; nothing in it is known to fail on 3.14,
but it has not run there yet.

| Double-click | Opens |
|---|---|
| `ANTARES.pyw` | Main panel |
| `Data_Acquisition.pyw` | Data acquisition: a program of its own (own process and memory) |
| `Data_Viewer.pyw` | Data viewer: a program of its own; reads result files only, never Tango |
| `ANTARES_Tango_ReadOnly.pyw` | Main panel on the real Tango system, read-only forced |
| `apps/Vacuum.pyw`, `Prep_chamber_sample_stage.pyw`, `Undulator.pyw`, `Beamline_optics.pyw`, `Main_chamber_positions.pyw`, `Trend.pyw`, `Homing.pyw` | One panel alone, as its own process |

`.pyw` files open no console window. Messages go to `logs/`. From a terminal:
`python main.py`, `python main.py --module vacuum`, `python main.py --simulate`.

## What you see

**Title bar of every window**: title, data source, the READ-ONLY switch and, at the right,
two emergency buttons (see "Emergency buttons"). They are only in windows that move motors:
**not** in Vacuum, Undulator, the vacuum chamber windows (opened from Vacuum or from the
beamline map), Trend, M1 temperature, M1 cooling, data recording (`"motors": false` in
`config/layout.json`).

**Main panel**: the beamline map (chambers upstream to downstream; a click on a sector
valve opens a small window with Open and Close; a click on a chamber opens its vacuum
details), then one card per panel with its Open button, in this order:

| Card | Panel |
|---|---|
| Vacuum | Synoptic laid out after the COOX "Vacuum Synoptic", in three rows (FE..C05, C06..CX0, CX1), every chamber box the same height: the valves between them, ion pumps and gauges with **coloured pressures**. "Details" opens one chamber with every valve, pump and gauge |
| Prep chamber sample stage | PREVAC manipulator on one page: drawing with the axes X, Y, R1, Z, the drawing of positions 1 / 2 / 3, the one-key positions |
| Undulator (id `source`) | Machine (read only), beamline energy with the monochromator energy beside it, undulator in use (only the selected undulator is shown) |
| Beamline optics | Mirror M1 (buttons "Temperature" and "Cooling" open their own windows), slits, Wolter mirrors, monochromator |
| Main Chamber Positions | Left: optics (zone plate, OSA, capillary, pinhole). Right: sample stage, piezo stage, sample temperature |
| Trend | A new trend window at each click |
| Homing (staff only) | One push button per equipment; each opens the COOX instructions and the motors in its own window |
| Data acquisition | Starts the separate Data acquisition program |
| Jive | Starts Jive (Tango database browser) |
| Astor | Starts Astor (device servers of each host) |

Jive and Astor are the Java tools of the TangoRoot folder (same folder as ATKPanel). They are
opened **read-only** (`jive -r`, `astor -db_ro`) while this program is read-only; with control
enabled, a box asks "Read-only" or "Write access". What is done in them does not pass through
this program. Code: `runtime/tango_tools.py`.
The panels have no menu: everything of a panel is on one page. A window opened from the
main panel (or from a panel) is its child: **closing the parent closes its children**.
The whole tree is in `docs/UI_TREE.md`; it is decided by `config/layout.json`.

**A window reads its devices only while it is open.** Closing it ends its readings; a
minute later the Tango connections nobody uses are dropped
(`release_connections_after_s`). The status bar of the main panel shows how many values
are being read. There are no tabs anywhere: a function is a window opened by a push button.

**One line per device** (`widgets/device_table.py`, a grid: every column lines up across the
rows of a group, and a device with several values takes one row per value): name, state,
the read-only value, and for a set-point a second field where the new value is typed, with
`Set` (asks for confirmation, shows the current and the new value), commands, `ATK` (opens
the standard Tango panel). Every read value box has the same width (120 px) and is
right-aligned, numbers and texts alike. **ATK sits right after the other buttons of its line**
(the free space is after it), so it stays visible when the window is narrowed. The `Init`
command is not a button anywhere except in Homing (`hide_commands_everywhere` in
`config/layout.json`; Init stays available in ATK). Piezo stage: X, Y, Z with Set; Xmao,
Ymao, Zmao read only. Names are
those of the COOX screens where they exist ("V slits gap", "M1A", "M3 / M3Z"); the Tango
name is in the tooltip. State composers and attribute-list writers are not displayed.

**One red STOP per group**, larger than the other buttons. It is sent at once, without
confirmation, to the stop command of that group (`StopAll` of the motor group and the
`Stop` of its devices) and ends a running one-key position.

### Emergency buttons

`STOP ALL MOTORS` and `CLOSE FRONT END`, at the right of the title bar of every window that
moves motors (`config/emergency.json`).

- Priority: **CLOSE FRONT END** is sent before **STOP ALL MOTORS**, and both before
  anything else of the program; a running one-key position or scan of the program is
  ended first. STOP ALL MOTORS is sent at the first click; CLOSE FRONT END asks once
  (`"confirm"` in the file, per action).
- They ignore the HU60 / HU256 lock. **They do not pass the read-only switch**: while
  read-only is on nothing is sent and the result box says so.
- STOP ALL MOTORS sends 18 stop commands in parallel (the list is in the file). Whether
  every device has the `Stop` command is checked by the read-only test; the list is
  marked `"verified": false` until used on the beamline.

### Pressure colours

`config/vacuum.json`: green below `good_below`, yellow below `warn_below`, red above;
limits per device, per equipment type, or default. The Tango alarm quality also counts
(this is all COOX had: its fields used the Tango alarm, without limits of their own).
**The numbers in the file are starting values chosen for this program**; adjust them.

## One-key positions

`config/presets.json`. A preset moves **one axis at a time**, in the order of the file,
and waits for the end of each move; an axis already in place is skipped. Go → a box lists
every move (current → target) → Yes starts.

- PREVAC: SAS Transfer, Carroussel, Load 1 / 2 / 3, LEED. Order X, Y, R1, Z (fixed by the
  beamline scientist). **Go to Carroussel first asks to confirm that the manual valve is
  open.** Targets are the texts of the COOX screen, not yet checked (`"verified": false`).
- Only the PREVAC positions exist. The sample and ZP/OSA one-key positions were removed
  (their values are kept in `会话交接文档.md`, section 7.0).

## Trend

Each click on "Trend" opens a new window. Curves are added from the list of devices or
by typing a device and an attribute. Two value axes: Y1 (left) and Y2 (right); a curve
can only join an axis that has its unit (the first curve fixes the unit), so e.g.
temperatures on Y1 and pressures on Y2. Per axis: linear or log, automatic or fixed range.
Per curve: colour, width, on/off. Interval from 0.2 s; shown time span.

- **Save config / Load config**: curves and all settings, JSON, in `config/trends/`.
- **Save data**: CSV in `trend_data/` (one line per sample time; the settings are in the header).
- Each window has its own reader thread, stopped when the window closes.

## Homing

Staff only: the panel asks before opening (`staff_password` in `settings.json` sets a
password). One push button per equipment opens the instructions copied from the COOX screens
(`config/homing.json`) and the motors. **The one-button automatic homing of COOX is not
available** (Passerelle sequences, files not in the project). The button "Motion controllers
(BAI)" holds the controllers of the COOX "List of devices to init".

## HU60 / HU256

The undulator is not controlled by the beamline: changing it is done by the control room.
In the Undulator panel, select the undulator in use: only its functions are shown and this program
refuses commands and set-points for the other one (`config/state.json` keeps the choice).

## Data acquisition

`Data_Acquisition.pyw`, a separate program (the button of the main panel only starts it).
Its window has seven cards; each Open button opens its own window (closing the launcher closes
them; the parameters typed in a scan window are kept while the program runs).
**Only one of the four analyser measurements (Map/Cut, Photon Energy, SPEM, Focus) can be
open at a time**, so that two forms never send different settings to the analyser: opening
another one closes the first, and is refused while the first one is scanning.

| Button | Content |
|---|---|
| Map/Cut Scan | For each sample position and energy region: step DeflX (from = to: one cut; a range: a map). Live sample position with "Add the current position to the table"; current DeflX |
| Photon Energy Scan | Steps the beamline energy (same device as the Undulator panel); shows the current beamline and mono energy; "hv initial = current energy" |
| SPEM | Image with the analyser in fixed mode. Rough: X (slow) = S-T, Y (fast) = S-Z. Fine: X = PI X, Y = PI Y |
| Focus Scan | Zone plate: X (slow) = ZP S. Capillary: X = CAP-MT-TS. Y (fast): S-Z, PI X or PI Y |
| Beamline Alignment | M1 motors and photodiodes (readings, positions, Set, ATK); scan: M1A to the start, then both diodes read at each M1A position and drawn. Tango only, no analyser |
| Custom scan (user) | A list of measurements run in order. "Add …" opens the window of one of the four measurements; set it up there and press **Add these settings to the custom scan list**: it is recorded as the next step. Also a step "photon energy / polarisation". Move, remove, save / load the list |
| Scan server and data recording | Project login, project directory, sample comment, recording on/off, scan server and recording manager |

The four analyser scan windows have the same layout, from top to bottom:

0. The **control bar**: Start, Pause, Resume, STOP and one line of state. **Start first opens a
   window that lists all the settings of the scan and asks whether they are complete.** "Dry run"
   belongs to the test phase: always present with the simulation backend, otherwise only when
   `config/settings.json` has `"show_dry_run": true` (set it to `false` for normal use).

1. **Analyser now** (the same panel in all four): state, mode (`Acquisition`), lens mode, pass
   energy, Frames, NoScans... read live; **Deflector** (DeflX, DeflY) and **Detector** (X min /
   max, Y min / max, Slices), each with the read value above and new value + Set below. The
   detector accepts whole numbers only. The scans do not change the detector window.
2. **Analyser Setting**, filled by the user and sent by the scan: Mode (Fixed / Swept), Lens mode
   and Pass energy are drop-downs (lists read from the analyser: `LMList`, `PEList`). The cells the
   chosen mode does not use are grey and locked. In Map/Cut every region names its **Sample
   position** (`All`, or the row number of the table "Sample positions"). Then **Test run without
   saving**: Start test / Stop test, as Start / Stop of the COOX screen View_MBS: the selected
   region is sent and one acquisition is made; no motion, no recording, no result file.
3. The stage as it is now, then the positions / ranges filled by the user.

**No data, progress or log in the control windows.** Every scan window opens its own **Data
viewer** (`Data_Viewer.pyw`) when it opens and closes it when it closes. The viewer is a separate
program with its own memory that never talks to Tango: plots of the running scan or test run,
and below them the progress, the state and the log of the scan (it follows
`scan_results/_live/live.jsonl`); it can also open a saved result.

**SPEM**: the axes are fixed. Rough: X = S-T (-7 .. 7 mm), Y = S-Z (34 .. 46 mm), and PI X / PI Y
are first sent to 150. Fine: X = PI X, Y = PI Y (0 .. 300 um). These ranges are the motor limits
(`config/acquisition.json`, `motors.axes.<axis>.limits`); a value outside is refused.

**Data storage** (was "Scan server and data recording"): the RecordingManager
`storage/management/recordingmanager.1`, as the Data Storage window of the COOX main screen.

**One copy of each program**: starting the main panel, Data acquisition, the Data viewer or a
panel of the `apps` folder a second time only brings the running one to the front (Trend excepted).

The Scienta analyser, cameras and fluorescence detector were removed.

- **Dry run** lists every action and sends nothing; it works in read-only mode.
- The scans are Python step scans. Their parameters are those of the COOX screens; their
  order of operations was **not compared with the Passerelle sequences**.
- Every name used is in `config/acquisition.json`, each block marked `"verified": false`:
  MBS attributes and start command, motor attributes (the piezo is written through
  `X / Y / Z` of `i12-m-cx1/ex/pi`), diodes, photon energy, polarisation command.
- Results: one JSON file per scan in `scan_results/`. With the recording switched on,
  the SOLEIL RecordingManager commands are also sent so that the DataRecorder writes the
  NeXus file in the project directory (not verified).

### Analyser interface (the LabVIEW program is a Tango device)

The scans only call the five methods of `Analyser` in `acquisition/analyser.py`:
`configure`, `set_deflector_x`, `acquire`, `abort`, `describe`. Three implementations:

| `"analyser": {"type": ...}` | Meaning |
|---|---|
| `tango_mbs` | The MBS analyser through its Tango device `i12-m-cx1/ex/mbs` (default). Interface definition: `..\POGO\MBSAcquisition.xmi`. **This is the LabVIEW program**: `C:\A1Soft\GenAcqTE.vi` is a Tango device server (`MBSAcquisition/I12-M`, built with the SOLEIL Tango binding for LabVIEW 2015) and the device exists only while that VI runs. Names checked read-only on 2026-11-12; writing, `Start` and the end-of-acquisition test are not verified. See section 2.4f of `会话交接文档.md` |
| `labview` | Not needed (kept as a spare): a TCP / JSON client for a protocol that was only a proposal. The real LabVIEW program speaks Tango, see `tango_mbs` |
| `simulated` | Fake spectra; used automatically with the simulation backend |

MBS settings sent by a scan (`config/acquisition.json`, block `analyser`): `Acquisition`
(Swept / Fixed), `LensMode`, `PASSENERGY`, `StartKE / EndKE / StepSize` or `CenterKE`,
**`Frames` = Step time in ms** (how long one cut is exposed), **`NoScans` = Nb scans**
(repeats of the cut; one cut lasts Frames x NoScans ms), `DeflX`. A lens
mode or pass energy that is not in the analyser's `LMList` / `PEList` is refused before
anything is written, and nothing is sent while the analyser is RUNNING. Not verified on the
beamline: the text of the fixed mode (`"Fixed"`), the state sequence of an acquisition. The
interface changes of 2026-11-12 (analyser panel, Data viewer, Data storage page, single instance,
SPEM axes) were not run with PyQt5: open every window once in simulation and run
`tests/test_ui_panels.py`.


## Safety

| Setting (`config/settings.json`) | Default | Meaning |
|---|---|---|
| `read_only` | `true` | No command, no write, no real scan, no emergency command |
| `allow_unlock_in_ui` | `false` | The "Read-only" box cannot be unticked in the window |
| `agent_control_enabled` | `false` | The API and the MCP server can read and dry-run, never act |

- `tango_access/gateway.py` is the only path to Tango and refuses actions in read-only mode.
  `backend_tango.py` checks a second time on its own.
- Every command and write asks for confirmation ("No" is the default), except the red
  STOP buttons and STOP ALL MOTORS, which are sent at once (CLOSE FRONT END asks once).
- Every attempt is written to `logs/actions.log`: `REFUSED`, or `SENT` followed by `OK` /
  `FAILED`; emergency actions are marked `EMERGENCY`.
- Every read that fails is written to `logs/tango_read_errors.log`.
- **ATK buttons open ATKPanel, a separate program that talks to the device directly**: no
  confirmation box here, no line in `logs/actions.log`, no HU60/HU256 lock. While this
  program is read-only, or the device is locked, the panel is opened with ATKPanel's
  read-only option (`-ro`). Not yet tried on the operation PC: run the ATK test (step 1b).
- **Jive and Astor** (main panel) also act outside this program; read-only while this program is.
- **Closing or crashing does not affect the hardware**: the program sends nothing when it stops.
- This protects against this program only. For an independent guarantee ask the control
  group (ICA) about Tango access control.

## API and MCP for agents

Rules on top of the read-only switch (`api/service.py`): only devices of the interface;
acting needs `read_only: false` **and** `agent_control_enabled: true`; only the commands
and set-points the interface offers.

**HTTP API**: `http://127.0.0.1:8765` for the main panel (or a panel started alone),
`http://127.0.0.1:8766` for the Data acquisition program. This computer only.

| Path | Result |
|---|---|
| `GET /api/status` | Backend, switch, panels, scans |
| `GET /api/panels`, `/api/panels/<id>`, `/api/layout?panel=source` | Panels; groups, devices, set-points, commands |
| `GET /api/unclassified` | Devices in no panel, and devices removed with the reason |
| `GET /api/emergency`; `POST /api/emergency/close_front_end`, `/stop_all_motors` | Emergency actions; the POSTs **act** |
| `GET /api/homing`, `/api/homing/<procedure>` | Homing instructions copied from COOX |
| `GET /api/exclusive`; `POST /api/exclusive/undulator` `{"option": "HU60"}` | Undulator in use |
| `GET /api/presets`, `/api/presets/<group>/<preset>/plan`, `/api/presets/status` | One-key positions |
| `POST /api/presets/<group>/<preset>/go`, `/api/presets/stop` | **Acts** (go) |
| `GET /api/read_errors`, `/api/connection_test` | Failing reads; last read-only test |
| `GET /api/tango_tools` | TangoRoot folder, Java, jars for ATK / Jive / Astor; last ATK test. Starts nothing |
| `GET /api/sections`, `/api/equipment`, `/api/equipment/<name>`, `/api/vacuum?section=CX1` | Equipment; vacuum with `pressure_level` (good / warning / bad) |
| `GET /api/devices/<d>/<f>/<m>/state`, `…/attributes/<attr>` | One state or value |
| `GET /api/scans`, `/api/scans/status`, `/api/scans/points` | Scan parameters, progress, last points |
| `POST /api/scans/<id>/dry_run`, `/api/scans/list/dry_run` | Lists the actions, sends nothing. Body `{"parameters": {...}}` or `{"steps": [...]}` |
| `POST /api/scans/<id>/start`, `/api/scans/list/start`, `/api/scans/pause|resume|stop` | **Acts** (start) |
| `POST /api/devices/…/commands/<cmd>`, `…/attributes/<attr>` | **Acts** |

**MCP server**: `mcp_server/server.py`, a separate process started by the MCP client; no
extra package. 33 tools (`list_panels`, `get_tango_tools`, `get_panel`, `get_layout`, `get_emergency`,
`emergency_action`, `scan_list`, `read_vacuum_overview`, `list_presets`, `go_preset`…).

```json
{"mcpServers": {"antares": {"command": "python",
  "args": ["D:\\AntaresSupervision\\PythonVersion\\mcp_server\\server.py"]}}}
```

**Rule for developers: every new function of the interface must also be added to
`api/service.py`, `api/http_server.py` and `mcp_server/server.py`.**

## Connecting to the real Tango system

Checked with real PyTango and local test devices; **not yet run on the ANTARES system.**

**Where the address comes from.** The `TangoSetting` folder (copy of
`\\deviceservers\tango-root`) holds the SOLEIL Java tools (Jive, Astor, ATK). It contains
no address: its scripts require the environment variable `TANGO_HOST`, which is defined
on the operation PC (there: `tangodb:20001,tangodb:20002`, two redundant databases; the tests go
on when at least one answers). This program uses the same variable when `"tango_host"` is empty in
`config/settings.json` (the default). To see it: `echo %TANGO_HOST%`.

**Needed on the PC:** Python 3 and `pip install pytango` (the test), plus `PyQt5` (the
interface) — already installed on the operation PC (Python 3.14.7) — and Java (`javaw`) for
ATK, Jive and Astor (`"java"` in `config/settings.json` if it is not in the PATH). The operation PC
has a 32-bit Java 8 on the PATH; every jar of TangoRoot 26.4.2 is built for Java 8 or older, so it works. The PC must resolve the host names of the device servers and reach their
ports, not only the database. Ask the control group (ICA) before connecting a PC that
is not a beamline PC.

### Step 1: read-only test (sends nothing)

For the Data acquisition program only (analyser with every attribute, scan axes, diodes, photon
energy, scan server, recording devices): `Run_Acquisition_ReadOnly_Test.bat`, results in
`logs/acquisition_test/`. `GenAcqTE.vi` must be running for the analyser part.

Double-click `Run_Tango_ReadOnly_Test.bat`, or:

```
python tools\readonly_test.py
```

```
python tools\readonly_test.py --tango-host host:port
```

For every device of the interface and of the scans: database entry, ping, state, the
attributes the interface shows, whether the attributes it sets are writable in Tango,
whether its commands exist. Options: `--module vacuum`, `--device "i12-m-cx1/ex/*"`,
`--all-attributes`, `--timeout-ms 10000`, `--simulate`.

| File in `logs/tango_test/` | Content |
|---|---|
| `error_log_<time>.log` | **Only what failed**, grouped by cause, with what to do |
| `readonly_test_<time>.log` | Every device and every value read |
| `readonly_test_<time>.json` | The same, for a program |
| `*_latest.*` | Copies of the last run |

Causes: `NOT_IN_DATABASE` (wrong name), `NOT_EXPORTED` (server stopped, see Astor),
`SERVER_UNREACHABLE` (name resolution, firewall), `TIMEOUT`, `ATTRIBUTE_NOT_FOUND`
(with similar names found on the device), `COMMAND_NOT_FOUND`, `NOT_WRITABLE`,
`READ_FAILED` (the device reports an error). Warnings: `INVALID_QUALITY`,
`ARGUMENT_MISMATCH`.

### Step 1b: ATK connection test (sends nothing)

Double-click `Run_ATK_Test.bat`, or `python tools\atk_test.py` (`--device <name>`,
`--tango-host host:port`, `--no-tools` for ATKPanel only, `--no-launch` for checks only,
`--wait 20`). It checks TANGO_HOST, the TangoRoot folder and its jars, the Java version, the
TCP port of the Tango database, then (with PyTango) the database and the test device
(default `i12-m-c00/ex/beamlineenergy`), and starts **ATKPanel `-ro`, Jive `-r` and Astor
`-db_ro` with exactly the command lines of the interface**, Java output captured. A program
still running after `--wait` seconds counts as started; one that exits is a failure with its
Java error and a hint. At the end it asks whether each window shows live values.
Result: `logs\atk_test\atk_test_latest.log` (+ `.json`, + `java_<tool>_<time>.out`).

### Step 2: the interface, read-only

Double-click `ANTARES_Tango_ReadOnly.pyw`. Failed reads go to `logs/tango_read_errors.log`.

### Step 3: allow writing

1. `config/settings.json`: `"backend": "tango"`, `"allow_unlock_in_ui": true`; keep
   `"read_only": true` so that every start is locked.
2. Start `ANTARES.pyw`, untick "Read-only" in the header and confirm.
3. Each command and each write still asks for confirmation. Check `logs/actions.log`.

Values are converted to the Tango type of the attribute or command argument (boolean,
integer, float, string, enum by label, arrays as `1, 2.5, 4`). A write to an attribute
Tango declares read-only, an unknown command or a missing argument is refused before
anything is sent.

## Rebuilding the data after a change in COOX

```
python -m extract.build_model D:\AntaresSupervision\COOXVersion
```

Only this step needs the COOX project.

## Known limits

- **PyTango 10.3 and latin-1 units**: the SOLEIL C++ servers send units such as `°`, `°C`, `µm` in
  latin-1; PyTango 10.3.2 cannot decode them and `get_attribute_config` fails. Fixed by setting
  `ORBnativeCharCodeSet=UTF-8` before tango is imported (`tango_access/backend_tango.py`; verified on
  the operation PC with `tools/encoding_probe.py`, 2026-11-12). `_FallbackConfig` remains as a backup
  (warning `CONFIG_ENCODING` in the read-only test).
- **Corrections from the real system** (attributes that do not exist, read-only attributes,
  renamed commands) are in `config/tango_corrections.json`, applied when `data/interface.json` is loaded.

- **Valve positions** come from the COOX vacuum synoptic. `C06_Valve_Vu7` (`vs.9`) is not
  in it (drawn inside C06), and four CX1 valves have no text in the COOX valve screen.
- **Not available**: the automatic homings and every Passerelle sequence other than the
  scans above; relative moves (step buttons); live analyser image; COOX user access levels.
- **Set-points**: the COOX "input + Go" fields are set-points here. Check that none of
  them should stay read-only.
- The COOX file format is undocumented; 161 widgets have no device name in the files.
