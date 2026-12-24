# ANTARES interface — Python version

A Python (PyQt5) interface for the ANTARES beamline: a main panel whose push buttons open
one panel each, and a separate Data acquisition program with the scans (since 2026-12-02 opened from the Beamtime
Assistant, which shows its Data storage; see "Data acquisition").

**Status (2026-11-12)**

- Checked in **simulation** (fake devices, Qt offscreen). Test scripts: `tests/test_ui_panels.py`
  (78 checks, windows), `tests/test_viewer.py` (23 checks, Data viewer with 2D cuts),
  `tests/test_presets_interlock.py` (43 checks), `tests/test_tango_backend.py` (49 checks, needs PyTango).
- **Read-only on the ANTARES control system: done 2026-11-12** (reading works, ATK / Jive / Astor work,
  the read-only monitor followed a COOX map measurement). **Nothing has been written or sent to the
  beamline yet.**
- The two Passerelle sequences `SPEM.moml` and `Multi_ARPES_DeflX.moml` were read (2026-11-12): the
  recording order now follows them; the scans still step the axes themselves, COOX uses the ScanServer
  (see "Data acquisition").

## Start

Install once: `pip install PyQt5` (and `pip install pytango` for the real system).
The operation PC already has Python 3.14.7, PyQt5 and PyTango (installed from an offline kit, 2026-11-12),
but `python` is **not on the PATH** there. Run **`Setup_Python.bat`** once: it finds python.exe (or asks
for its path), writes it to `python_path.txt` (used by the `Run_*.bat` of `Tests_done\` through `tools\find_python.bat`),
checks PyQt5 / PyTango / numpy, creates shortcuts in `Shortcuts\` that start the `.pyw` files with
pythonw.exe, and only if you answer Y associates `.pyw` with that pythonw.exe for your user (HKCU).
It runs on the operation PC with Python 3.14.7 (2026-11-12). numpy is needed by the Data viewer.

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

**Title bar of every window**: title, data source, the mode (CONTROL ENABLED / READ-ONLY), the **Staff mode**
check box (ticked: Homing, Jive and Astor appear on the main panel; it asks once whether you are beamline staff,
or the staff password) and, at the right,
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
| Trend | On Tango: the ATK Trend (Tango Java tools); in simulation: a new trend window at each click |
| Homing (staff only) | Only in staff mode. One push button per equipment; each opens the COOX instructions and the motors in its own window |
| Jive (staff only) | Only in staff mode. Starts Jive (Tango database browser) with write access (read-only while this program is read-only) |
| Astor (staff only) | Only in staff mode. Starts Astor (device servers of each host) with write access (read-only while this program is read-only) |

Jive and Astor are the Java tools of the TangoRoot folder (same folder as ATKPanel). They are
opened **read-only** (`jive -r`, `astor -db_ro`) while this program is read-only; with control
enabled, a box asks "Read-only" or "Write access". What is done in them does not pass through
this program. Code: `runtime/tango_tools.py`.
The panels have no menu: everything of a panel is on one page. A window opened from the
main panel (or from a panel) is its child: **closing the parent closes its children**.
The whole tree is in `docs/python_control/UI_TREE.md` (top of ANTARES-srv); it is decided by `config/layout.json`.

**A window reads its devices only while it is open** (tab layout: only the page shown). Closing it ends its readings;
a minute later the Tango connections nobody uses are dropped (`release_connections_after_s`). The status bar of the
main panel shows how many values are being read. **Reading speeds** (owner, 2026-12-14, `config/settings.json`):
the motors of Main Chamber Positions (ZP, OSA, capillary, pinhole, sample stage, piezo) every
`poll_fast_period_s` = 1 s; motors, valves and everything else every `poll_period_s` = 2 s; the vacuum gauges and pumps
of the beamline
every `poll_slow_period_s` = 10 s; those of the main and preparation chambers every `poll_chamber_period_s` = 3 s. A
slower device is read at once when its page opens and after a command (`tango_access/poller.py`,
`ui/app.py` `slow_devices`). The vacuum page reads about 19 values a second instead of 29 (30 of its 58 devices are
valves and front-end devices, read as the motors); Main Chamber Positions about 47 instead of 27.

**Tab layout (`"ui_layout": "tabs"` in `config/settings.json`, the default since 2026-12-14).** The main panel and
Data acquisition are each one window, as in COOX: the list of pages on the left (the cards of the overview; a window
opened from a page is an entry below it, with x to close it), the page on the right. At the top right of every page a
push button goes back: **Back** to the overview, or on a page opened from another page **<- <that page>** (e.g.
"<- Vacuum" on a vacuum chamber page). Only the page shown reads its
devices; the others keep their widgets and what was typed. The Analyser page and Data format stay windows of their own (the
Analyser page beside a scan page); Data acquisition opens only as wide as its pages. The cards of the overview fill
its width, 3 a row (main panel 3 x 2, Data acquisition 3 x 3), as high as about a third of their width; a click on a
card opens its page (no Open button). `"windows"`: one window per panel, as described here (code: `ui/shell.py`). The explanations
of the pages are in this README and in their tooltips, not as texts on the pages (owner, 2026-12-14).

**One line per device** (`widgets/device_table.py`, a grid: every column lines up across the
rows of a group, and a device with several values takes one row per value): name, state,
the read-only value, and for a set-point a second field where the new value is typed, with
`Go` (asks for confirmation, shows the current and the new value; the typed value stays in the field
afterwards, so the last value asked for is always visible), commands, `ATK` (opens
the standard Tango panel). Every read value box has the same width (120 px) and is
right-aligned, numbers and texts alike. **ATK sits right after the other buttons of its line**
(the free space is after it), so it stays visible when the window is narrowed. The `Init`
command is not a button anywhere except in Homing (`hide_commands_everywhere` in
`config/layout.json`; Init stays available in ATK). Piezo stage: X, Y, Z with Go
(Xmao, Ymao, Zmao not shown). Names are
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

**As COOX** (`config/vacuum.json`, `"mode": "coox"`, the default): green when Tango reports the reading VALID,
**orange** when it reports ALARM or WARNING, grey without a value. The quality comes from the alarm limits of each
attribute in the Tango database (`min_alarm` / `max_alarm`): orange outside them, **also when the pressure is lower
than `min_alarm`** (C02 PI.2: 2e-9 < 5e-9). Found on srv11, 2026-11-30 (ANTARES-srv `tools/archive/check_vacuum_colours.py`):
13 of the 34 gauges and ion pumps have such limits, the others are always green; `alarmPressure` /
`prealarmPressure` of the devices are interlock thresholds, not colours. The tooltip of a reading gives its limits.
`"mode": "limits"`: the limits of the file instead (green below `good_below`, yellow below `warn_below`, red above).

## One-key positions

`config/presets.json`. A preset moves **one axis at a time**, in the order of the file,
and waits for the end of each move; an axis already in place is skipped; an axis in DISABLE (cooling) is waited for,
an OFF axis switched on (`acquisition/motion.py`). Go → a box lists every move (current → target) → Yes starts.
**Edit** beside it (staff question) changes the targets in the file (then "not verified"); nothing moves.

- PREVAC: SAS Transfer, Carroussel, Load 1 / 2 / 3, LEED. Order X, Y, R1, Z (fixed by the
  beamline scientist). **Go to Carroussel first asks to confirm that the manual valve is
  open.** Targets are the texts of the COOX screen, not yet checked (`"verified": false`).
- Main Chamber Positions, sample stage: **Go To Remove Sample** (SN 62, SRz 0, SRn 120, SZ 39, ST -1; SN first, as
  the COOX sequence GoToRemoveSample; then the piezo PI X / PI Y to 150 / 150 um, always: not shown in the table nor in
  Edit, `"hidden": true` in `config/presets.json`, listed in the confirmation), not yet verified. The other sample positions and the zone-plate positions
  were removed (outdated, owner 2026-12-02).
- One-key homing (Homing page, staff): the steps of the written COOX procedures (`config/homing.json`,
  `acquisition/homing.py`), the same DISABLE / OFF handling.

## Print / PDF

Every window has **Print / PDF...** (Ctrl+P) in its title bar (in the tab layout: the one of the program's title bar,
for the page shown, or the overview). It prints, or saves as PDF (`~/Prints/<page>_<date>_<time>.pdf`), the picture
of the page and what it shows: every value, state and valve (with where the device is, the unit, green / yellow /
red as on the page), its tables and its logs; the trend adds its curves (last, lowest, highest), a scan page its
parameters. Each sheet starts with the page's name, date and time, server, user, Tango or simulation and the access.
The dialog chooses picture and readings / picture only / readings only, a printer (srv12: `antares-printer1`, the HP
Color LaserJet M554, checked 2026-12-16) or a PDF file or both, the orientation (Automatic by default: the one where the picture is the largest; without a
picture the one with fewer pages; the picture is always scaled to fit the page) and black and white
(`widgets/printing.py`). The Data viewer and the Beamtime Assistant's main panel and Targets & positions have the same
button. API `POST /api/panels/<id>/pdf`, MCP `save_panel_pdf`: a panel's readings as PDF.

## Trend

**On the real Tango system the Trend is the ATK Trend**, the Trends window of the Tango Java tools
(`fr.esrf.tangoatk.widget.attribute.Trend`, the trend of ATKPanel and Jive; `runtime/atk_trend.py`): on Linux
TangoRoot's `bin/linux/atktrend`, on Windows `javaw -cp <tango_root>\share\java\* ...Trend`. It only reads.
It starts with `config/trends/atk/default.txt` when that file exists (save one from its "Save configuration");
its own buttons add attributes, choose Y1 / Y2, log scale, and load / save configurations. Checked on srv11
(2026-11-30). `"trend_tool": "python"` in `config/settings.json` keeps this program's trend window below; it also
opens in simulation and when the ATK Trend cannot start (a box says why).

**What to read is chosen first** (2026-12-16; `ui/trend_chooser.py`, `runtime/trend_library.py`): before the ATK Trend
and before this program's trend window, a window
lists the saved trends of `config/trends/library/` - the ATK Trend's own files (`atk/`, the beamline's Config_Trends:
pressures of CX1 / CX0, M1 PT100s and cooling, cryostat, Keithleys, beamline intensity, UHRx...) and the attribute
lists (`lists/`, the ATK Tuning files of ConfigTuning: a trend is made of them, pressures on the left in log scale) -
with a filter (a name, a device, an attribute), the curves of the one chosen, and the curves no longer in the Tango
library marked (!). Open trend / Empty trend / Cancel; the last choice comes first next time. This program's trend
window has the same list in its "Saved trend" drop-down. A new file dropped into those folders appears in the list.
`"trend_chooser": false` opens the ATK Trend directly as before. API `GET /api/trends`, MCP `list_saved_trends`.

This program's trend window: each click on "Trend" opens a new window. Curves are added from the list of devices or
by typing a device and an attribute. Two value axes: Y1 (left) and Y2 (right); a curve
can only join an axis that has its unit (the first curve fixes the unit), so e.g.
temperatures on Y1 and pressures on Y2. Per axis: linear or log, automatic or fixed range.
Per curve: colour, width, on/off. Interval from 0.2 s; shown time span.

- **Save config / Load config**: curves and all settings, JSON, in `config/trends/`.
- **Save data**: CSV in `trend_data/` (one line per sample time; the settings are in the header).
- Each window has its own reader thread, stopped when the window closes.
- **Open in ATK Trend**: the curves of the window (axis, colour, width, interval, log axes) written to
  `config/trends/atk/` in ATK's format and opened in the ATK Trend (Tango only).

## Homing

Staff only: the panel asks before opening (`staff_password` in `settings.json` sets a
password). One push button per equipment opens the instructions copied from the COOX screens
(`config/homing.json`) and the motors. **The one-button automatic homing of COOX is not
available** (Passerelle sequences, files not in the project). The button "Motion controllers
(BAI)" holds the controllers of the COOX "List of devices to init".

## Polarisation

Changed by a step "photon energy / polarisation" of the scan sequence (Data acquisition). It writes the
integer attribute `polarisation` of the energy device of the undulator selected in the Beamline window,
as its ATK panel does; give the name or the number. The two undulators number them differently
(`config/acquisition.json`, "polarisation"):

| Undulator | Device | Values |
|---|---|---|
| HU60 | `ans-c12/ei/m-hu60.1_energy` | LH 1, LV 2, CL 3, CR 4 (the ATK panel's 5 TILT0 is not offered) |
| HU256 | `ans-c12/ei/m-hu256.1_energy` | LV 0, LH 1, AV 2, AH 3, CR 4, CL 5 |

A polarisation gives flux only over a photon-energy range (ANTARES flux curves): HU256 LH, CL and CR 8-700 eV,
LV 15-700 eV; HU60 LH 95-1500 eV, CL / CR 120-1500 eV, LV 150-1500 eV (HU60 flux falls above about
900-1000 eV). AV and AH have no curve. On HU256 the beam intensity drops a lot above 100 eV. When a
step, a Photon Energy Scan or a scan list would use a polarisation outside its range (or one without a
range), or HU256 above 100 eV, the program WARNS: when the step is added, in the Start confirmation and in
the scan log. It does not refuse. Writing the polarisation has not yet been tried
on the beamline.

## HU60 / HU256

The undulator is not controlled by the beamline: changing it is done by the control room.
In the Undulator panel, select the undulator in use: only its functions are shown and this program
refuses commands and set-points for the other one (`config/state.json` keeps the choice).

## Where it runs: the site switch

`config/site.json` (`"site"`) chooses the place; `config/sites/<site>.json` holds what changes there, put over
`config/settings.json` (`"settings"`) and `config/acquisition.json` (`"acquisition"`); the environment variable
`ANTARES_SITE` wins over the file (`config/site.py`).

| Site | Where | What |
|---|---|---|
| `analyser_pc` (default) | the Windows PC of the analyser | Tango backend (TANGO_HOST of the PC, TangoRoot `\\deviceservers\tango-root`); double-click `ANTARES.pyw`, `Data_Acquisition.pyw`, `Data_Viewer.pyw` (`Setup_Python.bat` once). `"acquisition_mode": "direct"` in its file: the analyser's LabVIEW TCP server without Tango |
| `srv` | the beamline servers srv11 / srv12 | set by ANTARES-srv's `run.sh`; its `site/sitecustomize.py` adds the Linux specifics |
| `development` | a PC without the beamline | the simulated devices |

This program lives in **ANTARES-srv** (`programs/python_control/`) since 2026-11-30: one repository for the
servers and the Windows PC; on Windows, copy or clone ANTARES-srv and use this folder.

## Data acquisition

`Data_Acquisition.pyw`, a separate program. **Since 2026-12-02 (owner) it is opened from the Beamtime Assistant**
(`programs/beamtime_assistant`, card *Data acquisition*), which runs it in its own process and shows its **Data
storage** (the data connection, `DataConnectionCard`) at the top of its main panel; the main panel of this program has
no Data acquisition card any more, and the launcher no Data storage card: a **Data storage line** shows the
connection (*Show in the Beamtime Assistant*, or, started alone - the scan tests, `--open recording` -, *Connect
the data …*, which opens the same page). The focusing optic in use is the global one (`config/current_optics.py`,
the Assistant's *Current optics*): the anti-collision check and the default optic of the scan forms use it.
Its window has nine cards; each Open button opens its own window (closing the launcher closes
them; the parameters typed in a scan window are kept while the program runs). Opening a card sends
nothing and runs nothing: a scan or a dry run only starts from its own button.
**Every scan is the same generic scan** (`acquisition/generic.py`, as the SOLEIL ScanServer: 0-2 axes x a sensor -
the analyser, the MCP camera or Tango attributes - with an optional outer loop of sample positions or photon
energies): the Motor scan is the general form, the other windows are quick forms for the usual cases (each fills a
generic plan; one loop and one set of checks for all). **Only one of the analyser measurements (Motor, Map/Cut,
Photon Energy, SPEM, Focus) can be open at a time**, so that two forms never send different settings to the analyser: opening
another one closes the first, and is refused while the first one is scanning.

| Button | Content |
|---|---|
| Analyser (GenAcqTE.vi) | The MBS analyser as on the front panel of GenAcqTE.vi (see "Analyser page" below) |
| SPEM | Image with the analyser in fixed mode. Rough: X (slow) = S-T, Y (fast) = S-Z. Fine: X = PI X, Y = PI Y |
| Focus Scan | Zone plate: X (slow) = ZP S. Capillary: X = CAP-MT-TS. Y (fast): S-Z, PI X or PI Y. *Set PI X / PI Y now...* (confirmed) sets the piezo axis not scanned to *PI X fixed* / *PI Y fixed* (both with S-Z; the fields start with the piezo as read); the scan itself leaves the piezo where it is |
| Map/Cut Scan | For each sample position and energy region: step DeflX (from = to: one cut; a range: a map). Live sample position with "Add current position" and "Add viewer cursor" (a SPEM's point in the Data viewer); current DeflX |
| Photon Energy Scan | Steps the beamline energy (same device as the Undulator panel); shows the current beamline and mono energy; "hv initial = current energy" |
| Scan sequence (combine scans) | Combines the scans of the other windows into one sequence, run in order. "Add …" opens the window of one of the four measurements; set it up there and press **Add these settings to the scan sequence**: it is recorded as the next step. Also a step "photon energy / polarisation" (see "Polarisation" below). Move, remove, save / load the list |
| Beamline Alignment | M1 motors and photodiodes (readings, positions, Go, ATK); scan: M1A to the start, then both diodes read at each M1A position and drawn. Tango only, no analyser |
| Data viewer | Starts `Data_Viewer.pyw` (a separate program, see below); it also opens by itself when a scan has its first data |
| Motor scan (staff mode only) | The general scan, as the ScanServer: one or two axes x the analyser. An axis is any motor of `config/acquisition.json`, the deflector DeflX or the photon energy hv (X slow, Y fast; Y = none: 1D, several regions). Kept per point: the E vs K cut, the EDC or the total intensity. **An S-Rn or S-Rz axis (azimuth / rotation scan) keeps the sample point on the beam and in focus**: at every angle S-T, S-N, S-Z are recomputed with the QuickAlignment model (newest calibration of the optic in use; option "keep the same sample point", on by default); the optic does not move |
| SigRay vs MCP (capillary alignment) (staff mode only) | As `SigRay_hv_MCP.moml`: raster two axes (default PI X slow, PI Z fast) and read the **MCP intensity on the CX0 camera** at every point (sum of its image or of a ROI): the image of the MCP intensity on the 2D plane. Optional photon energies: the raster is repeated at each energy, the exposure time going linearly from "first" to "last". No analyser. Camera and attributes: `mcp` in `config/acquisition.json` (not verified on the beamline) |

**NeXus file of every scan** (`acquisition/nexus_file.py`, config `nexus_file`): every real scan step (not dry runs,
not analyser test runs) writes one `<YYYYmmdd_HHMMSS>_<scan>.nxs` (HDF5) in the ANTARES (COOX) layout that ARPES
viewer's loader reads (2D scans: `scan_data/data_12` [y][x][angle][energy] with `scan_config/trajectory`; 1D:
`actuator_1_1`, `data_04..09`, `data_11`; photon energy: one `Phd_NNNN` entry per hv; scans without a cut: one
number per point and sensor, the motors' read-backs not among them; scans that keep the EDC without the cut: the
EDCs in `pythoncontrol/edc`, [point][energy] for one axis, [x][y][energy] for two (an EDC-based SPEM), opened by
ARPES viewer as `<entry>#edc`: a cut motor x energy, or a map x, y, energy, both refused by its k conversion). Every entry also has the beamline's state at the start of the step as COOX writes
it (`nexus_file.snapshot`): every motor (`ANTARES/<device>/position`, the piezo stage `i12-m-cx1-ex-pi/x, y, z`; a
position the scan sets replaces the one read), the photon energy, the sample temperature, the ring current, the
polarisation of the undulator in use, and `center_ke` with the region settings; so ARPES viewer's experiment log
has PIX / PIY, S-Z, S-T... of every scan, scanned or not. **Card Data format** (`acquisition/data_format.py`,
`ui/data_format_page.py`): the person edits the attributes read at the start (besides the motors, always written)
and adds attributes read at EVERY point (as the SOLEIL ScanServer recorded its sensors; e.g. the sample temperature):
one value per point as `scan_data/data_NN` (from `data_13` in the entries with a cut, after the sensors otherwise;
`long_name` = the Tango attribute; SPEM on the grid [y][x]), also in the point records; a photon-energy entry has it
in its ANTARES group. Default: `nexus_file.snapshot` / `nexus_file.per_point` (empty: as before); the choice is
kept in `~/.antares_data_format.json` (shared by srv11 / srv12), *Default* removes it; the file attribute
`data_format` records what applied. The first value read at every point also goes into the ANTARES group when the
start list lacks it (Experiment info and the experiment log of ARPES viewer keep one value; its 1.4.0 shows the whole
series in *Per-point values*). *Browse...* opens every Tango device as a tree domain / family / member (the
database live, else the Tango library `data/tango_lib/`), the attributes of a device read only when it is opened;
*COOX's list* (a button of each table) adds what the SOLEIL recording chain of COOX records:
`data/coox_recording.json`, from RecordingManager.1's lists (`recordingDevices`: 39 devices at the start;
`postRecordingDevices`: 7 at the end) and the TangoRecorder's schemas (per device, else per Tango class), read on
srv12 2026-12-07 (`tools/archive/test_recording_config.sh`, then `tools/lib/coox_recording.py`): at the start about
80 values (undulators, machine, mirrors, monochromator, slits, every motor with its offset, thermocouples,
project); with every analyser frame the photon energy, PI X / Y / Z, Phi and Theta (COOX's context `mbsdata`).
The end-of-scan values (`post_acq`) have no table here. Written point by point: the file is opened, one point written and closed at every point, so
a scan stopped, failed or cut by a crash keeps every point measured (file attribute `state`). The points are written
from a background thread (the scan never waits for the disk). WITHOUT the SOLEIL recording chain (nothing is read from or sent to the RecordingManager): the file goes to the
folder of the data connection (page Data storage, `acquisition/ruche_link.py`): `<project folder on
Ruche>/<folder>/<prefix>_<YYYY-MM-DD_HH-MM-SS>.nxs`, the time of the server at the start of the scan (a proposal's
file is written on srv5 first and moved to Ruche after the scan). Without the data connection (development,
simulation): `ANTARES_NEXUS_DIR`, else the local folder (`ANTARES_NEXUS_FALLBACK`, `nexus_file.fallback_folder`,
`scan_results/nexus/`), named `<YYYYmmdd_HHMMSS>_<scan>.nxs`. The scan is refused when the file cannot be created
(`nexus_file.required`, needs h5py). Start options for tests: `--open <window>` and `--setup <setup>`.

**Current optics** (line under the mode banner; the same choice as the Beamtime Assistant's card, one setting for
every program, `config/current_optics.py`): *Zone plate + OSA*, *Capillary* or *Macro mirror* (no optic: ZP, OSA and
capillary parked). It sets the scan setup: Macro mirror -> *Beam, no optic*, otherwise *Normal*. The test setup
*no beam, no ZP / capillary* is chosen only at the start (`--setup no_beam_no_optic`, the server scan tests); the
line says so, and choosing an optic leaves it. Without optic the anti-collision model has no optic body (the plate against the analyser only) and an
S-Rn / S-Rz scan turns without keeping a sample point (no focus); without beam VS.10 is not asked. The setup is shown
in the Start box and written in the scan log and the result file.

**Checked before every scan starts (dry runs too), on the positions read at that moment; nothing moves
when a check fails** (`acquisition/preflight.py`):

- **Anti-collision** with the QuickAlignment model (`stage_model/`, the newest calibration of the focusing optic
  in `config/stage_alignment/`; "Focusing optic in use" of the Motor / Rotation scan, else `collision_check.optic`):
  for translations the extremes (the ends of a 1D range, the corners of a 2D one, the rows of a position table,
  the moves from the positions now to the first point); for a rotation (S-Rn, S-Rz) every angle and every move
  between two angles (the plate turns on an arc, and S-T / S-N / S-Z follow the angle when the sample point is
  kept, so the closest approach can lie between the ends). The message names
  the point and the body (analyser, OSA, zone plate, capillary ...). The model knows the standard plate WITHOUT
  samples: keep a margin for tall samples. `collision_check.enabled: false` switches it off.
- **Beam shutter VS.10 (CX0)** (`beam_shutter`): before a scan measuring with the analyser or the MCP (not the
  photodiodes of the beamline alignment), Start reads its state; when it is not open a box asks: open it (Open,
  through the gateway, then waits until OPEN), start with it closed, or cancel. The scan log notes it too.
- **Restart the scan after a beam loss** (box "Restart after beam loss", `beam_loss`, `acquisition/beam_watch.py`): a check box of the Data
  acquisition window, **off at every start** (not ticked: nothing is watched, as before). Ticked, a real scan
  measuring the beam reads the front end (TDL) every second. It goes to DISABLE (closed by the machine; closed by hand
  is not a beam loss) or the ring current (its attribute `current`) falls below 200 mA (0 at a beam loss): VS.10 is
  closed at once and the scan pauses. Beam back (not DISABLE and the current above 200 mA for 5 s): the front end is
  opened if it is not open, then VS.10, the scan goes back 2 points (the point being measured and the two before it are
  measured again; they replace the old ones in the NeXus file, the local data, the result and the Data viewer) and
  goes on. Something does not open: the scan stays paused (open by hand, Resume: it goes back too). A scan paused by
  hand before stays paused. NOT VERIFIED on the beamline: the state of the front end at a beam loss.
- **Automatic corrections during long scans** (`position_lock`, `acquisition/position_lock.py`): check boxes in the
  *During scans* bar of the Data acquisition window, **off at every start**; the Start of a scan measuring longer
  than 4 h asks about them. Both act between two points, after the point is measured and written to the file, and
  every correction (including beam-damage neighbor hops) is noted with the two points it falls between (scan log;
  the next point's record `correction`; NeXus file attributes `corrections`, `corrections_text`; result `.json`).
  - *Keep intensity (M1A)* (keep the beam intensity constant, M1A corrected from the photodiode): the diode upstream of the main chamber
    (`C05`, read without moving it, divided by the ring current) at the first point is the reference; every 5 min it
    is read again; a change of more than 5 % (up or down) moves M1A, after a short M1A scan (7 x 20 UU), to where the
    diode gives the REFERENCE again (a constant intensity, not the maximum), on the same side of the peak as at the
    start; one correction moves M1A by at most 300 UU (never more than 1000 UU from the M1A of the start). Not in scans that move M1A or the photon energy.
  - *Keep sample point (drift)* + **Reference SPEM ...** (grouped together inside a bordered box in *During scans*,
    visually separated from the M1A tick box; controlled by `position_lock.drift.offered`, default `true`): ticking
    it (or pressing *Reference SPEM ...*) opens `ui/position_lock_dialog.py` to choose a fine SPEM WITH CONTRAST (a
    file or the last SPEM), mark the measurement point, and select one of three mutually exclusive beam-effect modes:
    - *Normal*: stay on the same point.
    - *Beam clean*: photoemission intensity rises at the irradiated spot — masks the bright spot and uses two-stage
      robust correlation so drift detection is unbiased, keeping the beam on the cleaned point.
    - *Beam damage*: intensity drops at the irradiated spot — masks damaged spot(s) and, when flux-compensated local
      intensity drops past `damage_threshold` (default 15 %) and `min_effect_sigma`, records the damaged point and
      automatically hops `PI X / PI Y` to the nearest undamaged neighboring point on the same sample region
      (`avoid_distance_um`, `max_hop_radius_um`, `intensity_tolerance`).
    Supports two tracking methods:
    1. **Reference boundary lines** *(recommended)*: drag 2+ short strokes across at least two **nearly perpendicular
       edges (`60°–120°`, `cond <= 3.5`)** of a reference feature (e.g., two adjacent edges of a gold pad). Strokes
       indicate position and direction only — *Find / verify check* automatically extends them to cover `±max_drift_um`
       (and rotates `90°` if traced along an edge). Each check performs fast 1D line scans away from the sample spot
       and solves 2D drift via weighted least squares with multi-line residual consistency gating.
    2. **2D small SPEM**: if no reference boundary lines are used, *Find / verify check* chooses the smallest 2D area
       and coarsest step that reliably finds drifts up to `max_drift_um` using two-stage masked + robust normalised
       cross-correlation.
    At the first point the baseline is recorded; every 10 min (set in the dialog) the check repeats: a reliable shift
    above `0.3 um` moves `PI X / PI Y` back onto target; an unreliable check moves nothing (logged; >=3 consecutive
    misses logs a warning). Only in scans that stay on one point with the analyser (Map/Cut, Photon energy...); stops
    when the sample stage moves. See `docs/beamtime_assistant/USER_GUIDE.md` (section 8b) for an illustrated
    step-by-step walkthrough.
  **No beam, nothing moves**: before every check the front end is read (as the beam loss watch, ticked or not);
  no beam (not OPEN, ring current below 200 mA, or not read): no check and nothing moved, 5 min after the beam is
  back before the next M1A check; a diode fall of more than 50 % at once is not corrected; the beam lost during the
  short M1A scan: M1A goes back. Server test: `tools/test_m1a_lock.sh`.
  NOT VERIFIED on the beamline (`position_lock.m1a.verified`, `drift.verified`).
- **Recommended focus** (Data viewer, Focus scans; `acquisition/focus_finder.py`): at the end of a Focus scan (or
  on opening its result, or the button "Find the focus") each optic step's profile across the beam is fitted (an
  edge: error function; a feature: Gaussian) for the spot width; the beam's width^2 against the optic position is
  fitted by a parabola, whose minimum is the focus, between the steps. The cursor goes there (the nearest point, at
  the edge), a line under the image says it (warnings: at an end of the range, the width hardly changing), and
  "Go to" moves the optic to the fitted value.
- **Time budget** (Map/Cut, PI SPEM; the rough SPEM later; no other scan: `acquisition/time_budget.py`): the time a scan may take (minutes) -> "Fit"
  sets Nb scans (the number of frames; the step time stays) or, for a SPEM, the number of points; Map/Cut asks its
  DeflX range and step first. Estimate = measuring + points x the per-point time of the moves and readout (learned
  from `scan_timing`, else `time_budget.overhead_s`). Other scans: closed until their conversion is learned.
- **Swept regions** are timed as sweeps: energy steps (|High - Low| / Step + 1) x step time x Nb scans
  (`generic.region_seconds`); the real analyser's TotSteps is used for its expected time.
- **Scan timing records** (`acquisition/scan_timing.py`): every real scan step -> `~/.antares_supervision/
  scan_timing.jsonl` (start in the file name, end when the file is closed, measuring time, rough axes' distances and
  move times, DISABLE / OFF waits); `python -m acquisition.scan_timing` prints the conversion.
- **Focus precision and refine**: the recommended focus is rounded to `focus_precision` (0.01 for ZP S / CAP S);
  a scan with a coarser optic step offers "Refine around the focus" (+-2 steps around it, a fifth of the step).
- **Beamline Alignment** opens with M1A from / to = M1A now -+ 500 (`scan_half_range.M1A`), 50 steps; the button
  "M1A scan: around M1A now" sets them again.
- **Scan ranges from the Data viewer**: the buttons "Next region (box)" (SPEM / Focus images: the next scan of the
  same kind over the box) and "Focus line" (SPEM: a horizontal or vertical line, a Focus scan along it); after the
  drawing the button reads "Send parameters to scan": that window of Data acquisition is filled and shown; nothing
  moves. Without a tool a click on the image is only the cursor. A Focus scan is drawn with ZP S / CAP S vertical.
- **Photon Energy scan: the energy window follows hv** (box, on by default: the regions are set for hv initial and
  move by hv - hv initial; with the box "Use the gold Fermi-edge calibration", by E_F(hv) - E_F(hv initial) from
  `photon_energy_calibration.points`, refused while not measured). The NeXus frames record `Energy_shift_eV` and,
  with the calibration, `Fermi_level_KE` (ARPES viewer refers each frame to it).
- **Sample position from the Data viewer's cursor** (Map/Cut, button "Add viewer cursor" by "Add current
  position"): the viewer writes the point its cursor is on (`scan_results/viewer_cursor.json`,
  `livedata.write_cursor`); a fine SPEM gives PI X / PI Y (Rough off), a rough SPEM S-T / S-Z (Rough on, PI at 150).
- **Keep the same sample point**: refused when the focus of the optic is not on the sample plate (bring the sample
  into the beam and focus it first).
- **Limits** of every axis the scan moves to (rotation: also the S-T / S-N / S-Z computed for each angle).
- **Size of 2D scans** keeping the cut of every point (SPEM, Focus, a 2D Motor scan with E vs K): points x slices
  x energy channels x 4 bytes (the slices saved, see below); above `max_2d_file_mb` (2000 MB) the scan is refused
  with the advice to **save 20 slices** (field *Slices saved in the file* = 20), or to keep only the EDC / total.
- **Slices saved in the file** (SPEM, Focus, Motor scan): the angle slices of each cut are combined (summed) to
  this number when a point is saved; the analyser measures as it is set, nothing of its detector is changed for
  it. *All*: as measured. Default 20 for SPEM and Focus (thousands of points), All for the Motor scan. The angle scale in the file follows (the centre of each group).
- **Every analyser scan sets the whole detector first** (`detector_home` of `config/acquisition.json`: energy
  direction StartX 252, EndX 1234; angle direction StartY 151, EndY 950, NoSlices 800), once, with the analyser settings of its first acquisition, whatever was left on
  the analyser (also the analyser test run).

The analyser scan windows have the same layout, from top to bottom:

0. The **control bar**: Start, Pause, Resume, STOP and one line of state. **Start first opens a
   window that lists all the settings of the scan and asks whether they are complete.** "Dry run"
   belongs to the test phase: always present with the simulation backend, otherwise only when
   `config/settings.json` has `"show_dry_run": true` (set it to `false` for normal use).

1. **Analyser now**: one read-only line (state, mode, lens mode, pass energy, Frames, NoScans...)
   and "Open the Analyser page" (deflectors and detector window are set there).
2. **Analyser Setting**, filled by the user and sent by the scan: Mode (Fixed / Swept), Lens mode
   and Pass energy are drop-downs (lists read from the analyser: `LMList`, `PEList`). The cells the
   chosen mode does not use are grey and locked. In Map/Cut every region names its **Sample
   position** (`All`, or the row number of the table "Sample positions"). No test run here (removed 2026-12-14): a
   test acquisition is made from the Analyser page (Start / Stop of GenAcqTE.vi). The help of a field is its
   tooltip.
3. The stage as it is now, then the positions / ranges filled by the user.

**No data, progress or log in the control windows.** A scan window opens its own **Data
viewer** (`Data_Viewer.pyw`) when its scan has the first data (not when the window opens; the button "Data
viewer" opens it at any time) and closes it when it closes. The viewer is a separate
program with its own memory that never talks to Tango; it follows `scan_results/_live/` (the
records in `live.jsonl`, the 2D cuts as `.npy` files) and can open a saved result. Dry runs never go
there (they write `scan_results/_dry_run/`); an old dry run left in `live.jsonl` by an older version
is not shown. (The former "Follow the beamline scan (COOX)" was removed on 2026-11-30: the scans are made by
this program's own scan engine.) The viewer:

| Part | Shows |
|---|---|
| Right | The **analyser cut** of one point: angle (horizontal) x kinetic energy (vertical). While a point is measured the cut is reloaded about once a second (`analyser.live_image_period_s`) and grows with the integration time. "always the last point" follows the running point; the spin box, a click on the map or on a SPEM pixel chooses another one |
| Left, Map/Cut and Photon energy | **Constant-energy map**: DeflX (or hv, or the motor) across x angle up, as ARPES viewer's constant-energy contour, at the energy chosen with the spin box / slider or by clicking on the cut, integrated over the width. Photon energy scan: the energy can be taken as E kinetic - hv. Several positions / regions: one map each (drop-down) |
| Left, SPEM and Focus | **Image of the total intensity** of every point; pixels not measured yet are grey. Drawn as ARPES viewer draws ANTARES spatial scans: ST / PIX across, SZ / PIY up, ST, SZ and PIX reversed (a scan of SZ first is drawn swapped). Click a pixel to see its cut. **Go to ...**: the motors of that point (Focus: only ZP S / CAP S; SPEM: both stages), asked and checked by Data acquisition (limits, anti-collision), not while a scan runs |
| Left, other scans | Curves against the scanned value (beamline alignment) |
| Below | Progress, state and log of the scan; **STOP SCAN** (as in Data acquisition) |

Colour table at the top: ours (Inferno, Gray ...) and every colour map of ARPES viewer (`ui/arpes_colormaps.py`, a copy of its `tools/output/colormaps.py`), **Flip** reverses it. While a scan runs every input of the Data acquisition windows is greyed out and keeps its value (`ui/scan_input_lock.py`): only STOP, Pause / Resume and the emergency buttons stay. A locked input also ignores the mouse, the wheel and the keys (a page may enable a drop-down again for a moment). The same during a scan of another Data acquisition program (the other server, the Assistant: the shared scan lock). Also greyed out then: Data format (entry, card, window) and, in Data storage, the project, password, Connect, Disconnect and the folder of the new files (the Assistant's *Change folder / prefix…* too). Under each image, as the level bar of ARPES viewer:
**Min% / Max%** (ends of the colour window as a percentage of the image's range, so a setting carries
from one frame or scan to the next), **Gamma** (0.05 .. 5, display only, applied through the colour
table: no extra memory) and **Clip** (1 .. 99 % percentile; right-click: other pairs). **Right-click
on the cut**: the integrated EDC (the cut summed over all angles) instead of the cut, and back. Cuts are kept binned (map: at most 200 angles x 500 energies; SPEM: 60 x 200, see
`live_data` in `config/acquisition.json`); the cut being integrated is shown at full size
(800 x 983 on the real analyser). A saved result writes its binned cuts to `<result>.npz`.

**SPEM**: the axes are fixed. Rough: X = S-T (-7 .. 7 mm), Y = S-Z (34 .. 46 mm), and PI X / PI Y
are first sent to 150. Fine: X = PI X, Y = PI Y (0 .. 300 um). These ranges are the motor limits
(`config/acquisition.json`, `motors.axes.<axis>.limits`); a value outside is refused.

**Data storage** (the Beamtime Assistant's main panel; started alone, the *Connect the data …* button of the
launcher's data line): first the **Data connection** (`acquisition/ruche_link.py`): the proposal number and its
password (used once to start, with `su`, a helper as the proposal account; never stored). The data are kept ONLY in
the project folder on Ruche, `/nfs/ruche-antares/antares-users/<proposal>/<sample folder>`: each scan writes its
`.nxs` in a private staging folder of the srv5 spool and the helper moves it to Ruche after the scan (checksum
checked); project `com-antares` (no password) writes straight into `antares-soleil/com-antares/<sample>`. The srv5
spool keeps the file list of the project; the ARPES viewer's *Quick add* (Beamtime Assistant) asks for a fresh list of a folder (`refresh` request with `folder`), shows it and fetches the files opened
(deleted when it closes). On the beamline servers the measurement cards stay grey until connected
(`ruche_link.required`). The **last project** (project, folder of the new files, prefix:
`~/.antares_last_project.json`) is kept until the *Disconnect* button: at the next start the card connects again to
com-antares by itself, or shows the proposal with its password field ready and, after *Connect*, goes straight back
to the same folder (`RucheLink.resume`). Below it, the RecordingManager `storage/management/recordingmanager.1`, as the Data Storage
window of the COOX main screen.

**Motors that are not ready** (`config/acquisition.json`, `motors`): before every move the scan reads the axis
state. DISABLE (a PowerPMAC axis cooling after a move): it waits until STANDBY (at most `disable_wait_s`). OFF (an
axis that stayed disabled too long switches itself off, white in ATK): it sends the axis its `On` command, as in its
ATK panel, waits until it is STANDBY again (at most `on_wait_s`) and goes on; every step is in the scan log and the
command in `logs/actions.log`; if the axis stays OFF the scan stops with a message (`switch_on_when_off` false: it
stops at once, nothing sent).

**One scan at a time across programs** (`acquisition/scan_lock.py`): srv11, srv12 and the Beamtime Assistant may
all have Data acquisition open; a lock in the shared home lets one scan at a time, the others show who scans, and
STOP SCAN of any of them stops it.

**One copy of each program**: starting the main panel, Data acquisition, the Data viewer or a
panel of the `apps` folder a second time only brings the running one to the front (Trend excepted).

The Scienta analyser, cameras and fluorescence detector were removed.

- **Dry run**: no button in the windows any more (2026-12-05); the API / MCP `scan_dry_run` lists every action and
  sends nothing (read-only mode too), the list is in `scan_results/_dry_run/actions.txt`.
- Every scan, Map/Cut included, is stepped by this program and written in its own NeXus file (owner,
  2026-12-01: independent of COOX). The ScanServer `i12-m-c00/ex/scan.1` can still make the Map/Cut points if
  `scanserver.scans.map_cut.points_by` is set to `scanserver` (never verified on the beamline); its state is
  read before every scan so that a COOX scan running is not disturbed.
- Every name used is in `config/acquisition.json`, each block marked `"verified": false`:
  MBS attributes and start command, motor attributes (the piezo is written through
  `X / Y / Z` of `i12-m-cx1/ex/pi`), diodes, photon energy, polarisation (attribute `polarisation` of the undulator energy device).
- Results: one NeXus file per scan (above) and one JSON file per scan in `scan_results/`. The SOLEIL
  RecordingManager is never sent anything (its recording switch was removed 2026-12-01).

### Acquisition modes: Tango (as COOX) or direct link to the LabVIEW program

`config/acquisition.json` → `"acquisition_mode"` (restart `Data_Acquisition.pyw` after a change).
Full explanation, the structure of `GenAcqTE.vi` and the list of things to test on the beamline:
**`docs/python_control/ACQUISITION_MODES.md`**.

| Mode | Analyser | Data |
|---|---|---|
| `tango` (step 1, default) | `GenAcqTE.vi` as the Tango device `i12-m-cx1/ex/mbs` (as COOX) | One NeXus file per scan written by this program into the folder of the data connection (Ruche); every scan stepped by this program |
| `direct` (step 2) | the TCP server inside `GenAcqTE.vi` (`acquisition/mbs_tcp.py`; GenAcqTE.vi started with `*TangoInstance EPICS`), no Tango for the analyser | files on this PC, `local_storage.folder` (`.npy` per cut or one `.h5`) |

Motors and photon energy are Tango devices in both modes. The direct link is shown to the
rest of the program as a pseudo device with the Tango attribute names
(`tango_access/backend_route.py`), so the scans, panels, read-only switch and API are the same.
To compare the Analyser page with LabVIEW on the beamline: `Data_Acquisition_Tango_ReadOnly.pyw`
(real Tango, read-only forced, whatever `config/settings.json` says).
Read-only check on the beamline, safe during a measurement: `Tests_done/Run_Beamline_Check.bat`
(`tools/beamline_check.py`, one zip in `logs/beamline_check/`: report + a snapshot of the real readings of
the whole interface; `python tools/use_snapshot.py <zip>` makes the simulation show those real values). More detailed probes for later, when
nobody measures: `tools/mbs_tcp_probe.py` (talks to the TCP server), `tools/scanserver_probe.py`. HTTP `GET /api/scans/mode`,
MCP `get_acquisition_mode`.

### Analyser page (GenAcqTE.vi as on its front panel)

First card of Data acquisition, `ui/analyser_page.py`: every value of GenAcqTE.vi grouped as on its
front panel (RegionParam, deflectors, detector window, DetectorPar, scales, lists), shown in full for a
digit-by-digit comparison with LabVIEW; Go for the region, deflectors and detector window; Start / Stop /
Start LD / Detector off; the image E vs K (Image32, energy vertical, angle horizontal) read every second
while the window is open (right-click on it: the integrated EDC, the image summed over all angles, and back, as
in the Data viewer; the read-only scales and lists are under the image); **Save readings** to `logs/analyser_readings/`. The scan windows only show one
read-only line of the analyser and a button to this page. Items: `acquisition/analyser_readout.py`
(override in `config/acquisition.json`, `analyser_page`). API `GET /api/analyser?image=1`, MCP
`read_analyser`. Nothing is sent from this page while a scan runs (except Stop).

### Analyser interface

The scans only call the five methods of `Analyser` in `acquisition/analyser.py`:
`configure`, `set_deflector_x`, `acquire`, `abort`, `describe`. The type follows the mode:

| type | Meaning |
|---|---|
| `tango_mbs` | Mode `tango`. The MBS analyser through its Tango device `i12-m-cx1/ex/mbs`. Interface definition: `..\POGO\MBSAcquisition.xmi`. `C:\A1Soft\GenAcqTE.vi` is a Tango device server (`MBSAcquisition/I12-M`, SOLEIL Tango binding for LabVIEW 2015); the device exists only while that VI runs. Names checked read-only on 2026-11-12; writing, `Start` and the end-of-acquisition test are not verified |
| `direct_mbs` | Mode `direct`. Same code as `tango_mbs`, through the pseudo device `direct/mbs/genacqte` served by the TCP server of the VI. Not verified |
| `simulated` | Fake spectra; used automatically with the simulation backend |

MBS settings sent by a scan (`config/acquisition.json`, block `analyser`): `Acquisition`
(Swept / Fixed), `LensMode`, `PASSENERGY`, `StartKE / EndKE / StepSize` or `CenterKE`,
**`Frames` = Step time in ms** (how long one cut is exposed), **`NoScans` = Nb scans**
(repeats of the cut; one cut lasts Frames x NoScans ms), `DeflX`. A lens
mode or pass energy that is not in the analyser's `LMList` / `PEList` is refused before
anything is written, and nothing is sent while the analyser is RUNNING. Seen on the beamline
(read-only monitor of a COOX map, 2026-11-12): `Acquisition` = `Fixed`, State RUNNING then STANDBY,
`ActScans` +1 every `Frames` ms, `Image32` 800 slices x 983 energies growing during the acquisition,
angle axis `XScaleMin + j x XScaleMult` (-18.6 .. 17.6 deg). Never done by this program: writing a
setting, `Start`.


## Safety

| Setting (`config/settings.json`) | Default | Meaning |
|---|---|---|
| `read_only` | `false` (2026-11-30) | `true`: no command, no write, no real scan, no emergency command. The command line `--read-only` always locks; the window has no read-only switch any more |
| `allow_unlock_in_ui` | `true` | The gateway may be unlocked by the program |
| `agent_control_enabled` | `false` | The API and the MCP server can read and dry-run, never act |

- `tango_access/gateway.py` is the only path to Tango and refuses actions in read-only mode.
  `backend_tango.py` checks a second time on its own.
- Every command and write asks for confirmation ("No" is the default; "Yes" on the left, "No" on the right
  in every box, on Windows and Linux alike), except the red
  STOP buttons and STOP ALL MOTORS, which are sent at once (CLOSE FRONT END asks once).
- Every attempt is written to `logs/actions.log`: `REFUSED`, or `SENT` followed by `OK` /
  `FAILED`; emergency actions are marked `EMERGENCY`.
- The same lines, with the computer, the process and the program, go to one file per day:
  `logs/operations/operations_<YYYY-MM-DD>.log`, the hardware operations of the day; the files older than a
  week (today and the 6 days before) are deleted (`OPERATIONS_KEEP_DAYS` in `tango_access/gateway.py`).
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
and set-points the interface offers. A value written to a set-point is checked as in the windows
(2026-12-16): the staff's motor limits, the limits of a scan axis and, for the sample stage, the piezo,
ZP S and CAP S, the anti-collision model on the positions read now (a rotation checked on the way).

**Same conventions as ARPES viewer** (the reference for Ding's programs). The agent's reference is
generated from the program: **`mcp_server/API.md`** (`python -m mcp_server.catalog --write` after every
change to the tools, the routes or `api/service.py`; `tests/test_catalog.py` fails while it is out of date).

**HTTP API**: `http://127.0.0.1:8765` for the main panel (or a panel started alone),
`http://127.0.0.1:8766` for the Data acquisition program. This computer only. **Every request carries
the header `X-API-Token`**: at each start the program writes its port and a random token to
`~/.antares_supervision/agent_bridge_<main|acquisition>.json`, readable by this user only (as the agent
bridge of ARPES viewer; `api/bridge.py`, from Python `bridge.request("scans/status")`). A fixed
`api_token` in `config/settings.json` replaces the random one.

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
| `GET /api/scans/cut?point=12&energy=95.6&width=0.05` | 2D cut of a point: axes, EDC, MDC at an energy |
| `POST /api/scans/<id>/dry_run`, `/api/scans/list/dry_run` | Lists the actions, sends nothing. Body `{"parameters": {...}}` or `{"steps": [...]}` |
| `POST /api/scans/<id>/start`, `/api/scans/list/start`, `/api/scans/pause|resume|stop` | **Acts** (start) |
| `POST /api/devices/…/commands/<cmd>`, `…/attributes/<attr>` | **Acts** |
| `GET /api/acquisition`; `POST /api/acquisition/setup`, `/beam_restart` | Data acquisition's state; its setup and the restart after a beam loss (**act**) |
| `GET /api/acquisition/data`, `/data/browse?folder=`; `POST /api/acquisition/data/connect`, `/folder`, `/disconnect` | The data connection (**act**; a proposal's password is never sent through an agent: only `com-antares`) |
| `GET /api/acquisition/format`; `POST /api/acquisition/format`, `/format/reset` | The Data format card (**act**) |
| `POST /api/scans/list/check` | Points and warnings of a scan list; sends nothing |
| `POST /api/interpret` `{"text": ...}` | A request in words -> the call, or numbered options to ask about |
| `GET /api/tools`; `POST /api/tools/<tool>` `{"arguments": {...}}` | Any MCP tool, same rules |

**MCP server**: `python -m mcp_server` (or `mcp_server/server.py`), a separate process started by the
MCP client; no extra package. The protocol is `mcp_server/protocol.py`, the same file as ARPES viewer's
`agent/protocol.py`: `readOnlyHint` on every tool (false for the 18 that act), an error inside a tool comes
back as a tool error with its text, a missing argument says what the tool takes, batches. `--list-tools`
marks the acting tools. 55 tools: the beamline (panels, equipment, vacuum, presets, emergency, set-points,
commands) and everything of Data acquisition (scans, scan lists, setup, restart after a beam loss, data
connection, data format). The tools of Data acquisition go to the running Data acquisition program (its HTTP
API), so they act on that program and show in its window; when it does not run, they run in the MCP process and
say so.

**Small local models** (2026-12-16): `interpret_request` turns the person's words (in English: the model
translates) into the call to make, or, when it is not sure, into numbered options that the model shows to the
person (`mcp_server/intent.py`; e.g. "stop" -> stop the scan / stop all motors / stop the one-key position).
`python -m mcp_server.local_chat` is a chat in the terminal with a model of an OpenAI-compatible server on this
computer (llama.cpp `llama-server ... --jinja`; setting `local_llm`): by default the model gets only two tools,
`interpret_request` and `run_tool`, and the program itself asks the person `[y/N]` before every call that acts.

```json
{"mcpServers": {"antares": {"command": "python",
  "args": ["D:\\AntaresSupervision\\PythonVersion\\mcp_server\\server.py"]}}}
```

**Rule for developers: every new function of the interface must also be added to
`api/service.py`, `api/http_server.py` and `mcp_server/server.py` (and its words to `mcp_server/intent.py`),
then `python -m mcp_server.catalog --write` (the agent's reference `mcp_server/API.md`). ARPES viewer is the reference for the agent interface.**

## Connecting to the real Tango system

Read-only use on the ANTARES system: done (2026-11-12, 2026-11-24). Writing: not yet.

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

The test `.bat` files that were run on 2026-11-12 are in `Tests_done\` (they still work from there):
`Run_Tango_ReadOnly_Test.bat`, `Run_ATK_Test.bat`, `Run_Acquisition_ReadOnly_Test.bat` (analyser with
every attribute, scan axes, diodes, photon energy, scan server, recording devices; `GenAcqTE.vi`
must be running), `Run_Acquisition_Monitor.bat` (read-only monitor of a running COOX measurement,
shows its cuts and map in the Data viewer), `Run_Encoding_Probe.bat`.

`Tests_done\Run_Tango_ReadOnly_Test.bat`, or:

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

`Tests_done\Run_ATK_Test.bat`, or `python tools\atk_test.py` (`--device <name>`,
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

1. `config/settings.json`: `"backend": "tango"`, `"read_only": false` (the default since 2026-11-30).
2. Start `ANTARES.pyw`: control is enabled (the header says CONTROL ENABLED); `--read-only` on the command line
   locks it.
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
  scans above; relative moves (step buttons); COOX user access levels.
- **Set-points**: the COOX "input + Go" fields are set-points here. Check that none of
  them should stay read-only.
- The COOX file format is undocumented; 161 widgets have no device name in the files.
