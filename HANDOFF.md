# Handoff: srv11 / srv12 (2026-11-30, end of session; Beamtime Assistant rework and one-key homing of 2026-12-02 in part 0)

State for the next session: **real tests of Data acquisition on the beamline**. 中文摘要在最后。

**Rules from the owner: after every update, merge into `main` (and push). Every test on the servers is ONE
double-click (desktop icon "ANTARES server test" = `launchers/Server_test.sh` -> `tools/lib/server_test.sh`); it asks
what was seen and writes `reports/<test>_<server>_<time>.txt`; the owner uploads the reports; then fix and merge.**

## 0. Now (2026-12-02): the Beamtime Assistant is the place of a beamtime

**2026-12-07, card Data format (Data acquisition):** to check on srv: open it, *Read now* (tc.2 temperature, ring
current read), add the sample temperature *At every point*, Save, run a short Map and see `data_13` in the file (and
in ARPES viewer as a sensor channel); then *Default*. Not yet seen: the time a per-point read costs on the real
system (scan log "recorded"). *Browse...*: the tree of every device (live database); check it opens quickly on srv.
**Next double-click "ANTARES server test" = `tools/test_recording_config.sh` (read only):** the RecordingManager's
recording configurations and schemas, the storage devices, the whole Tango database as a library. Upload
`reports/recording_config_<server>_<time>.txt` and `reports/tango_lib_all_<server>_<time>.json.gz`; move the
.json.gz to `programs/python_control/data/tango_lib/` (Browse... then works without the live database too), and
compare the Data format choices with the configurations COOX/ScanServer recorded.
**2026-12-07, Beamtime Assistant closing:** with a project connected it always asks: *Close, keep the project* (the
next start connects again: com-antares at once, a proposal after its password, same folder) or *Close and
disconnect*. To check on srv: close with "keep", start again, type the password, see the same folder (no folder
window); *Disconnect* then a restart: nothing reconnected.
**ARPES viewer 1.4.0 (upstream 16d6226, copied):** per-point values in Experiment info (*Per-point values* table,
CSV) and T /K first..last in the experiment log. To check with a file of a scan with a per-point temperature.
**2026-12-07:** beam down seen on srv12 (DISABLE, current 0: `beam_loss.verified` true; the restart after a real loss
still untried). Tango library in `programs/python_control/data/tango_lib/`; offline `python tools/lib/tango_lib.py
[find|device|check]`. Next double-click "ANTARES server test" = the Tango scan again (fixed: 14 devices lost their
attribute list to a Latin-1 unit); upload the .txt and .json.gz, move the .json.gz to data/tango_lib/.
**PI X / PI Y timing (2026-12-07):** srv12 test 13:31: the read-back (Xmao / Ymao, the command) is at the target when
the write returns (about 35 ms), every step; State always ON. Settle now 0.02 s + 0.001 s/um, max 0.35 s (a 0 / 300
line return waits 0.32 s; steps below about 80 um add nothing to the ~100 ms a scan already spends after a write).
Still to check WITH BEAM: a SPEM 0 / 300 / 10 over a sharp edge; the first column after each line return against the
others (shifted or blurred: raise base_s / per_um_s). `tools/archive/test_pi_timing.sh` (300 um option) can be run again.

**2026-12-04:** `ChangeConfiguration` numbers from the srv12 report: HU256 = 1 (LOW ENERGY), HU60 = 2 (HIGH ENERGY),
now in `change_arguments`. To check: select HU256 in the Undulator panel and back to HU60, see currentConfiguration
follow (HU256's energy device was DISABLE, "Locked by the Control Room", on 12-03 and 12-04: the configuration may
change while the undulator itself does not move until the control room unlocks it). The front end in the report:
OPEN, frontEndStateValue 50, current 450 mA; a beam loss is now also current < 200 mA (owner: 0 at a beam loss), so the
watch works even if the front end's state at a beam loss is not DISABLE. Selecting an undulator the control room has
locked: the configuration changes, and a message says to call the control room.

**2026-12-03 evening, to check on srv tomorrow (one double-click: "ANTARES server test"):**
- *Restart the scan after a beam loss* (check box in Data acquisition, off by default): NOT tried on the beamline.
  The report shows the front end's state now; at the next beam loss note its state (expected DISABLE; if it is
  another, change `beam_loss.front_end.down_states`). Then a test with the box ticked during a real beam loss.
- *Beamline energy configuration*: the server test is now `tools/archive/test_beamline_energy.sh` (read only): it reads the
  command descriptions and properties of `i12-m-c00/ex/beamlineenergy` to find which `ChangeConfiguration` number is
  HU60 / HU256. Then fill `change_arguments` (config/layout.json, still null: nothing is sent until then) and try a
  selection in the Undulator panel. Note: the write error of 18:43 shows the coupling writing `ans-c12/ei/m-hu256.1_energy`
  (DISABLE, "Undulator Locked by the Control Room"): the configuration was HU256 then.
- *Windows on the five desktops*: the Data viewer started by a scan, Motor positions from the Assistant and child
  panels open on the desktop of the window that asked (`runtime/desktop.py`). Check: start a SPEM, switch desktop
  at once; Motor positions from the Assistant on another desktop than the main panel, and that it closes.
- *Data viewer*: pictures as ARPES viewer (map: scanned value across, angle up; SPEM: ST / PIX across, reversed as
  ARPES viewer, SZ / PIY up); all ARPES viewer colour maps + Flip; STOP SCAN; **Go to ...** of the chosen point
  (Focus: ZP S / CAP S only; SPEM: both stages) through Data acquisition (question, limits, anti-collision). Check a
  real SPEM and a Focus scan against ARPES viewer, and one Go to.
- *During a scan every input of Data acquisition is greyed out*; STOP, Pause / Resume and the emergency buttons stay
  (Pause / Resume kept: they change no parameter; tell if they should be greyed out too).
- *SPEM speed*: in the raster view no full-size image is written per point any more, and the viewer redraws the
  image at most ~3 times a second. Compare the scan log's *time per point* with the SPEM of today.

**2026-12-03, Focus Scan:** PI X fixed / PI Y fixed and *Set PI X / PI Y now...* (the piezo axis not scanned, confirmed);
the scan itself leaves the piezo where it is. To check on srv: the button and a Focus Scan with PI X and with PI Y fast.

**2026-12-03, Targets & positions:** Go to position… confirms in its own box (no agent window), Stop while moving;
rows now (green, live) / go to (white) / change; ARPES viewer's SPEM button *Cursor → Targets & positions* (answers no
longer into Motor positions). To check on srv: the box, a real move and Stop, the now row following the motors.

**2026-12-03, first real SPEM on srv: two reports.** (1) No live data in the Data viewer: fixed (the Assistant moved
Python Control's live folder; see CHANGELOG). To check: a SPEM from Data acquisition in the Assistant shows its points
in the Data viewer. (2) Slower than before: not fixed, measured. Run the same SPEM again and send the scan log lines
*time per point (mean of N): ...*. If *image read* (800 x ...) or *analyser* well above *(set ...)* is the large part,
the 800 slices of `detector_home` cost the time, and the owner decides: keep the whole detector, or set fewer slices on
the analyser for SPEM / Focus (reverses part of the request of 2026-12-03). Also: the Analyser page with *Live* on
reads the whole image every second, scans included; close it or untick Live during a SPEM.

Owner's requests of 2026-12-02 / 03, done (to test on srv11 / srv12):
- **SPEM: the file made smaller without touching the analyser** (2026-12-03): field *Slices saved in the file*
  (SPEM, Focus: default 20; Motor scan: default All; All / 400 ... 10): each cut's angle slices are combined when the point is saved
  (`generic.combine_slices`, summed; the angle scale follows); the 2D size check counts the slices saved and
  advises this field instead of changing NoSlices on the analyser. **Before every analyser scan the detector
  window is set to the whole detector** (once, with the analyser settings of its first acquisition) (`detector_home`: energy direction StartX 252,
  EndX 1234; angle direction StartY 151, EndY 950, NoSlices 800; owner 2026-12-03, corrected the same day: Y is the
  angle, X the energy). The size check takes the fixed-mode energy channels from that X window (983); NoSteps when
  no X window is set. To check on the beamline: the five values, and that the image is 800 x 983 after a scan.
- **NeXus files: the positions not scanned** (issue "Auto Exp. Log: fine_x / fine_y empty when PIX / PIY are
  fixed"): nexus_file wrote no motor at all. Now every entry has every motor of `motors.axes`, the photon energy,
  the sample temperature (`i12-m-cx1/ex/tc.2`), the ring current and the polarisation, read at the start of the
  step (`nexus_file.snapshot`), in COOX's layout; `center_ke` with the region settings (the form's `position` /
  `enabled` no longer); the EDCs only for scans that keep no cut (beside a cut they were the cut summed again).
  A two-axis EDC scan (an EDC-based SPEM) keeps its EDCs on the grid `pythoncontrol/edc` [x][y][energy] (they were
  flat, in the order measured, and read by nothing), and the motors' read-backs (`x_read` / `y_read`) are no longer
  written as sensors. ARPES viewer 1.4.0 (upstream, synced) opens EDC scans as `<entry>#edc`: a cut motor x energy
  for one axis, a map x, y, energy for two, and refuses k conversion / Fermi tools on data with no angle or energy
  axis. To check on the beamline: whether `position`
  of the motors must have the `offset` taken off as COOX's files (not written: read errors for a missing
  attribute would show), and the polarisation once an undulator is selected.
- ARPES viewer: today's two UI changes of ARPES viewer 1.3.6 (now 1.4.0) in the Assistant's simplified copy (`_apps/`): viewer
  windows open where they were last put (`ui/common/placement.py`); Plot tools' *Line at an angle* measured from the
  vertical (the slit on an ANTARES map). The left-out tools stay left out.
- **Data storage** (the data connection to the Ruche project folder) is at the top of the Assistant's main panel
  (Python Control's `DataConnectionCard`); Data acquisition runs **inside the Assistant** (`ui/acquisition_host.py`)
  so its scans use that connection. Data acquisition has no Data storage card any more (a *Data storage* line shows
  the state); Python Control's main panel has no Data acquisition card. `install.sh` makes two icons only: ANTARES
  main panel and Beamtime Assistant (the other launchers stay in `launchers/`; the scan tests still start Data
  acquisition alone, with *Connect the data …* on its data line).
- Until the project folder is connected, Samples & devices, ARPES viewer and Data acquisition are greyed (where the
  connection is required: the servers).
- **Current optics** card: Zone plate + OSA / Capillary / Macro mirror, one global setting
  (`programs/python_control/config/current_optics.py`, `~/.antares_current_optics.json`) read by Data acquisition
  (anti-collision, default optic of the forms) and the Assistant (QuickAlignment model, Motor positions). Macro
  mirror: no optic body in the anti-collision model; QuickAlignment has no model of it (ZP stage constants used).
- **Samples & devices**: a sample configuration (QuickAlignment session .json, prepared in QuickAlignment) chosen
  from the connected folder, shown display only (Set SN by eye kept); *Samples and devices done* -> Targets &
  positions.
- **Targets & positions**: QuickAlignment's own window (Stage & Optics, Rotate sample); ARPES viewer's buttons put
  the next positions there; **Go to position…** sends them to the motors (safety plan, then a confirmation box there; no agent window since 2026-12-03).
  Measurements are started in Data acquisition itself (the owner dropped scan buttons there).
- Python Control fix found on the way: the analyser's acquisition mode ("Fixed") was written into the SPEM / Focus
  image field (rough / fine) when the window opened.
- Scans: an axis that went **OFF** (it stayed DISABLE too long; white in ATK) is switched ON by the scan itself with
  its `On` command, as in its ATK panel, then the scan goes on (config `motors.switch_on_when_off`, `on_command`,
  `on_wait_s`, `on_retries`; logged). Not verified on the beamline: the command name `On` and that it brings a
  PowerPMAC axis back to STANDBY are as the owner does it in ATK. The Assistant's Go to position moves do not do this
  (only the scans).
- Targets & positions (later the same day): the bottom strip shows WHERE Go to position goes (now / go to /
  change, and which result: the last operation of Stage & Optics or Rotate sample); a map's answer (Line -> SRn,
  Cursor -> lens axis) is computed in Rotate sample (the file's positions as current position); "Read the motors
  now" in both tabs.
- ARPES viewer (Assistant): **Quick add does it all**, the "Beamline files" button is gone. com-antares / not
  connected: its own file window in the connected folder. A proposal: the list of the connected folder is read
  again on Ruche (ruche_link `refresh` with `folder`), shown as a file window (folders, Up, Refresh, filter), the
  chosen files fetched and listed.
- Connecting a proposal was slow: connect read the whole project (every file stat'ed on Ruche through the su helper)
  and choosing the folder read it again. Now nothing is listed until the folder is chosen, then only that folder
  (as com-antares). Samples & devices asks for the .json of the whole project only (helper op `find`), with their
  subfolder. Main panel: **Change folder / prefix…** under Data storage (no reconnection; not during a scan).
- Targets & positions card greyed until a sample configuration is chosen; its facts line shows the configuration
  (`<sub folder>/<file>.json`) in blue; the configuration's plate is taken over when it is chosen.
- **Documentation moved and joined (2026-12-02):** `docs/` at the top: `docs/technical/ANTARES-srv_Technical_Document_EN.pdf`
  (version 2.0: Python Control updated + the Beamtime Assistant + deployment and maintenance; built by
  `docs/technical/tools/`, `python build_pdf.py en`), `docs/python_control/`, `docs/beamtime_assistant/`; the former
  document of Python Control alone (EN + FR, 17 Nov) in `docs/technical/archive/`. The folder `programs/beamtime_advisor`
  is now `programs/beamtime_assistant`.
- Fetched copies (ruche_link): deleted when the connection ends (Beamtime Assistant closed, proposal disconnected),
  and after a crash when the next connection is another project (the old state file left; only when its program
  ran on this server and is gone; another server's are kept). Only `<spool>/<proposal>/.antares/viewer_cache` is
  ever emptied; never anything of com-antares.
- **The digital twin** (owner): everything of it is in `programs/beamtime_assistant/src/beamtime_assistant/twin/`
  (world.py, app.py, screenshots.py, README.md). Frozen 2026-12-02, brought up to date 2026-12-07 together with the AI
  assistant (both still hidden; see CHANGELOG 2026-12-07). The user guide and all its screenshots were
  brought up to date on 2026-12-02 (screenshots.py follows the new Samples & devices / Targets & positions).
- Later on 2026-12-02: Data acquisition opened from the Assistant has Python Control's look again (its launcher
  window had no style sheet: no cards); outdated comments removed from the code; the technical document's Figures 19
  / 20 taken again (the screenshot scripts use matplotlib's own defaults, a site matplotlibrc of 200 dpi had doubled
  the fonts of QuickAlignment's plots) and its "Open points" section removed.
To test on the servers: connect a proposal in the Assistant, open Data acquisition from it, a scan writes to Ruche;
Current optics read by a Motor scan's anti-collision; Go to position… on WRITE (approval window).

**One-key positions and one-key homing (owner, 2026-12-02, after the review of Test-data `not_implemented/`):**
- **DISABLE is waited for, not a stop:** one-key positions and homing use `acquisition/motion.py` (a DISABLE axis is
  waited for up to `motion.disable_wait_s` = 600 s, a refused write is tried again, an OFF axis gets its On command),
  the same handling as the scans. The status line shows WAITING while an axis cools down.
- **Edit beside every one-key button (staff question):** a window of the numbers (targets of a position; targets,
  DefinePosition values and expected values of a homing). Saved at once in `config/presets.json` /
  `config/homing.json`, the line becomes "not verified"; nothing moves.
- **Main Chamber Positions > sample stage: Go To Remove Sample** (group `chamber` of presets.json): SN 62, SRz 0,
  SRn 120, SZ 39, ST -1, SN first (as GoToRemoveSample.moml). Not verified: try it once with the stage clear.
  The other sample-stage positions, zone-plate positions, UHR initialisation and testhoy were dropped (outdated).
- **One-key homing (Homing page, staff):** for every procedure with a COOX written text (M1 x4 variants, Mono and
  slits, Pinhole, ZP + OSA, Sample stage, PREVAC, Capillary). The steps FOLLOW THE TEXT, not the Homing*.moml
  sequences; every difference is listed on the page (`sequence_differences`), e.g. M1: every DefinePosition and
  target differs and the text has 2.5 deg / 5 deg and coders variants (its Salsa scan of RZ2 is listed as a step by
  hand); ZP + OSA follows the February 2023 text (SN to +65 first), not the 2010 sequence; sample stage: other order,
  and the text's "Check velocity = 5mm/s" of SN is checked (the homing stops if it differs); Capillary had no sequence. Wolter mirrors: no text, so no
  one-key homing. Values read after a reference that differ from the text are WARNINGS in the log. Not run on the
  real motors yet: every procedure's first real run with an expert watching.
- **Server test:** `tools/lib/server_test.sh` now also runs `tools/archive/test_one_key.sh` (read-only: every axis and command of
  presets.json / homing.json exists, current states; report `reports/one_key_<server>_<time>.txt`).
- **Photon-energy-dependent scans, per focusing optic (owner, 2026-12-03).** The Photon Energy Scan and hv as the
  axis of a Motor scan are **open for the capillary and the macro mirror** (field *Focusing optic in use*; the
  capillary's working distance was measured almost unchanged at 70 and 95 eV, as expected, so nothing moves) and
  **refused for the zone plate** ("Waiting for calibration": ZP S must follow hv). `energy_dependent_scans.optics`
  of `config/acquisition.json`. At each photon energy the **exit slit aperture** (`exit_slit`,
  `i12-m-c04/op/mono1/exitSlitAperture`, um, write not verified) is set from `points` [[eV, slit], ...], linear in between,
  the end value outside the measured range (warning); **no points yet: the aperture read just before the scan is
  kept at every energy (the default, a constant)**.
  To check on the beamline: writing exitSlitAperture during a scan (moving states, time) before the first points.
  Still open: the ZP calibration (then `optics.ZP.available` true and its ZP S follow-up), HU60 vs HU256 (COOX's
  scanHU256 moved only the mono for HU256), the optics set-up (M1 2.5 / 5 deg, grating) over the energy range.
  Owner's plan for the ZP: configurations at different photon energies in ANTARES-stage-alignment
  (`configs/optics_vs_hv.json`), copied here (UPSTREAM.md); `tools/sync_stage_model.py` must then also copy it.
- **Review of the files unchanged for more than two days (owner, 2026-12-02):** every file whose content was last
  changed before 2026-11-30 (211, without `_vendor/` / `_apps/`) checked for use and outdated content. Removed:
  `docs/python_control/ACQUISITION_MODES_CN.md` (replaced by `ACQUISITION_MODES.md`, English, brought up to date:
  points stepped by this program, NeXus written into the data connection, the tests still to do R2 / R3 / D2-D8),
  Python Control's old Chinese handover `_internal/会话交接文档.md` (its interface rules moved to part 4 here, the
  hidden items to `PythonVersion-File-Guide-EN.md`), the Windows `Shortcuts/*.lnk` and `python_path.txt` (made per PC
  by `Setup_Python.bat`, they pointed to C:\Code\PythonVersion; now in .gitignore: run `Setup_Python.bat` once again
  on the analyser PC). Updated: old names (PythonVersion, Beamtime Advisor, `_apps/antares_control`), the matplotlib
  notes (optional now), the comments of `config/acquisition.json`, Python Control's README (one-key positions).
  Everything else is in use and still right (launchers, Windows `.pyw` / `Tests_done`, the agent, images).
- Test-data: 8 sequences moved to `implemented/`, 5 kept in `not_implemented/` (HomingWolter, Pinhole,
  Pinhole_vs_WRz, SaveLeedToNexus, scanHU256), the rest removed (`MOML_FILES.md`).

## 0. Now (2026-11-30; scan-test fixes of 2026-12-01 at the end of this part)

**Since 2026-11-30 this repository holds Python Control (`programs/python_control`, merged with its history up to
64e2af0; the repository ANTARES-Python-Control can be deleted) and the Beamtime Assistant (`programs/beamtime_assistant`,
up to advisor d8ad854); they are edited here (CLAUDE.md, UPSTREAM.md). The other repositories are downstream and are
not updated with every change.** Python Control runs on the Windows PC of the analyser too (`config/site.json`).
DingPei1995/Test-data: COOX sequences sorted into implemented/ and not_implemented/, MOML_FILES.md.

Data acquisition (Python Control, `acquisition/`):
- ONE generic scan (`generic.py`, as the ScanServer): 0-2 axes (any motor, DeflX, hv) x a sensor (analyser, MCP
  camera, Tango attributes), optional outer loop (positions, photon energies). Every window (Motor scan, Map/Cut,
  Photon Energy, SPEM, Focus, Beamline Alignment, SigRay vs MCP) only fills a Plan (`scans.py`). Motor scan on
  S-Rn / S-Rz keeps the sample point (QuickAlignment `stage_model/`), refused when the focus is not on the plate.
- Checks before every start (`preflight.py`, `generic.check`): limits; anti-collision (ends of translations, every
  angle of rotations); 2D scans keeping cuts above 2000 MB refused ("combine the slices to 20"); VS.10 (CX0)
  asked before analyser / MCP scans (not the photodiodes): open / start anyway / cancel.
- Verified on srv11 (read only, dry runs, reports of 2026-11-30): positions and calibrations read, rotation
  trajectories, size check (20 slices: 76 MB), MCP camera i12-m-cx0/dt/vg.1-lima `image` readable (415 x 445 ROI),
  Cap Rz = i12-m-cx1/op/cap-mt-rz (i12-cm-cx1 does not exist), vacuum colours = Tango quality (alarm limits of the
  attribute configuration; Python Control now the same, mode "coox").
- Write access: the owner moved a motor, stopped the capillary and opened / closed vacuum valves (access switch on
  WRITE) - OK.

2026-11-30 (later), Data acquisition launcher reworked:
- Order of the cards: Analyser, SPEM, Focus Scan, Map/Cut, Photon Energy, Scan sequence (was "Custom scan (user)":
  combines the scans above, run one after the other), Beamline Alignment, Data storage, Data viewer; then Motor scan
  and SigRay vs MCP, shown only in staff mode (header check box).
- A scan window no longer opens the Data viewer when it opens: the viewer opens when its scan has the first data
  (engine event "data", first frame or point; never for dry runs). The "Data viewer" button still opens it any time.
- "Follow the beamline scan (COOX)" removed (viewer check box, acquisition/follower.py, tools/beamline_follow.py,
  the follower state of the API): the scans are made by this program's own scan engine. The lock while the
  ScanServer runs a scan not started here stays (a safety check).
- "Setup" line in the launcher (config/acquisition.json "setup", default normal): normal (beam, ZP or capillary);
  beam_no_optic (beam, ZP and capillary parked); no_beam_no_optic (test: no beam, no ZP / capillary). Without optic:
  anti-collision against the analyser only (optic "None" in preflight.py), S-Rn / S-Rz turn without keeping a
  sample point. Without beam: VS.10 not asked. The setup is in the Start box, the scan log and the result file.

2026-11-30 (evening): scan tests and NeXus files.
- `tests/scan_tests/Test_<scan>.sh` (SPEM, Focus_scan, Map_Cut, Photon_energy, Scan_sequence, Motor_scan,
  SigRay_MCP), one double-click each -> `tools/lib/scan_test.sh <window>`: setup asked (default: test without beam and
  optic), Data acquisition opened on Tango with `--open <window> --setup <setup>` (new options), every scan log line
  recorded (`ANTARES_SCAN_SESSION`); when the program is closed `tools/lib/scan_test_report.py` writes
  `reports/scan_test_<window>_<server>_<time>.txt` (session record, the .nxs files checked, errors), then a box
  asks what was seen.
- Every real scan step writes ONE NeXus file (`acquisition/nexus_file.py`, config `nexus_file`), opened / one point
  appended / closed at every point: a stopped, failed or crashed scan keeps its points (entry/state finished,
  stopped, failed, or running). Folder: `ANTARES_NEXUS_DIR`, set by site/sitecustomize.py to `test_data/` of the
  repository. Scan refused when the file cannot be created (`nexus_file.required`). Layout: entry/points (numbers of
  every point), entry/data [point][angle][energy] + point, angle, energy; entry/edc; entry/instrument/analyser.
- Later the same evening: the .nxs files now use the ANTARES (COOX) layout of ARPES viewer's loader (2D scans with
  cuts: case 2, scan_data/data_12 [y][x][angle][energy] + trajectory; 1D with cuts: case 4, actuator_1_1 + data_04..09
  + data_11; photon energy: one Phd_NNNN entry per hv with MBS_0_0/Image32_1; no cut: case 7 sensors); checked by
  tests/test_srv12.py (every scan type opened with the loader, also a stopped SPEM). Known: a Motor scan 1D with cuts
  opens as a "Map" whose axis the loader titles "Angle, deflector" (the values are the motor's).
- Data storage paths (RecordingManager, srv11 snapshot 2026-11-24): spoolProjectPath
  /nfs/srv5/spool1/tangorecorder/20262169 (TangoRecorder writes here), storageProjectPath
  /nfs/ruche-antares/antares-users/20262169 (FileTransfer copies here). acquisition/data_sync.py: after every scan the
  closed .nxs of test_data/ are copied (SHA-256 checked) to <spool project>/python_control (config data_sync, target
  spool or ruche); project read from the RecordingManager, remembered in ~/.antares_data_paths.json. The ARPES viewer
  of the assistant starts in that spool folder (viewer_side.start_in_beamline_data) and its dialogs put Yes left.
  NOT verified: /nfs mounted on srv11/srv12, writable by the antares account, FileTransfer taking our subfolder to
  Ruche -> tests/scan_tests/Test_Data_sync.sh after the scan tests.
- Owner's decision (2026-11-30, late): data on srv5 at the same path as before, but NOT through the RecordingManager
  (it crashes often), and nothing heavy on srv11. So: nexus_file writes directly to
  <spoolProjectPath>/<dataSubDirectory>/<rootFileName>_<YYYY-MM-DD_HH-MM-SS>.nxs (names read from the RecordingManager
  at each scan start, read only, else ~/.antares_data_paths.json, else newest project of spool_root + config
  sub_directory / root_file_name), from a background writer thread (queue_points 20), HDF5 file locking off (NFS);
  test_data/ only as fallback when srv5 cannot be written (copied to srv5 after a later scan); then copy to Ruche
  (<storageProjectPath>/<dataSubDirectory>, to_ruche true), SHA-256 checked. ARPES viewer starts in that srv5 folder.
- **TO CONSIDER (owner's reminder, 2026-11-30): the memory and CPU of the data work on srv11.** Now the Data
  acquisition program on srv11 holds every cut in memory until the writer thread has sent it (queue_points 20; a cut
  800 x 1000 int32 = 3.2 MB), compresses it (gzip level 4: CPU on srv11) and sends it to srv5 over NFS; it also keeps
  binned copies on srv11 (scan_results/*.json + .npz, the live files of the Data viewer, the full frame about once a
  second), and the Data viewer process holds the cuts it shows. The SOLEIL data recorder (TangoRecorder) did this work
  on its own server (which host: Test_Resources.sh says). Ways to move the heavy work to srv5, to decide after the
  measurements: (a) a small writer service on srv5 (Python, or a Tango device) that reads Image32 from
  i12-m-cx1/ex/mbs itself and writes the .nxs locally on srv5, Data acquisition only telling it "scan / point N /
  positions" - needs an account, Python and permission on srv5 (IT); (b) srv11 sends the raw cuts to that service
  over a socket instead of NFS; (c) meanwhile, lighter on srv11: no gzip (or lzf), no second binned copy, fewer live
  frames. Measurements first: tests/scan_tests/Test_Resources.sh (hosts of the data devices, srv11 memory, NFS speed,
  ssh to srv5, the cost of the writing) and the srv11 load now recorded by every scan test (scan_test.sh). Nothing of
  the scan code was changed for this.
- **srv5 as the place of the data writing (to decide; test: tests/scan_tests/Test_srv5_environment.sh ->
  tools/lib/srv5_env_test.py, read only).** What the TangoRecorder already tells about srv5 (to be confirmed by the test):
  it is a Tango device server running there (registered in the Tango database, started by the Starter
  tango/admin/<host> that Astor drives), so srv5 at least has: the Tango libraries and the runtime of that server
  (SOLEIL's data storage servers are, as far as known here, Java; the test prints the process command line), network
  access to the Tango database and to the analyser's device i12-m-cx1/ex/mbs on the Windows PC (it read Image32 over
  Tango), and the spool disk (/spool1, exported as /nfs/srv5/spool1) local. So the natural way to deploy our writer
  there is the same: a Tango device server (PyTango if srv5 has Python + PyTango, else Java) registered in the
  database and started by srv5's Starter - which needs the beamline's controls / IT people (database entry, Starter,
  account), not only us. A plain Python process started over ssh by the antares account is the other way (needs a key,
  Python with h5py / numpy / PyTango there, and the right to run a long process). The test reads: the hosts and kinds
  of the storage servers, the Starter's executable folders and running servers, every server of that host, the ssh
  port, and through ssh (key only): system, CPUs, memory, disks, account and groups, Python / conda / Java / TangoRoot
  / PyTango / h5py / numpy, the recorder's process (command line, memory), write rights (home, /spool1), crontab /
  systemd --user, TANGO_HOST, same home as srv11.
  **Load of srv5 (owner, 2026-11-30: Astor shows many Tango devices running on srv5).** Before adding our writer there,
  check that srv5 is not already loaded: the same test lists every device server of that host with its devices and
  the answer time of its admin device (ping, read only, no ssh needed: slow or missing answers = a busy host), and,
  through ssh, the load average over 30 s, vmstat (CPU, I/O wait, swapping), the processes by CPU and memory, the sum
  of the Java / Tango processes, iostat (is the spool disk the limit?) and the NFS server. To weigh: our writer would
  add about the work the TangoRecorder did for a scan (receive the cuts, compress, write), and srv5 also serves the
  spool to every server over NFS. If srv5 is loaded, keep the writer on srv11 (lighter: no gzip) or ask IT for
  another host near the storage.
  **First result (2026-12-01, from srv11, report srv5_environment_srv11_2026-12-01_093328.txt):** every storage
  device (TangoRecorder, RecordingManager, FileTransfer, NexusExtractor, FSMonitor, ProjectManager, all .1) runs on
  srv5.antares.rcl, started by the Starter tango/admin/srv5 (HostUsage "Scan, Recording, Archiving"; StartDsPath
  /usr/Local/DeviceServers/java and /linux, /usr/Local/ArchivingRoot, /usr/Local/LimaRoot). srv5 holds 56 device
  servers / 87 devices: the storage servers (.1 and .2), both ScanServers (ds_ScanServer/I12-M.1 and .2), the whole
  archiving (TimeseriesArchiver, HdbExtractor, Snap*), StateComposer / TangoParser / AttributeListWriter / Publisher.
  Every running server answered a ping in 0.0-0.2 ms (once 7 ms) over five rounds: the Tango side of srv5 is not
  stuck. The 7 silent ones (Publisher/HU256, HU60, RecipesManager/MBS, TangoTest/1, 2, 3, test) are exactly the
  Starter's StoppedServers: expected. ssh FAILED: "REMOTE HOST IDENTIFICATION HAS CHANGED" (RSA fingerprint
  SHA256:doEcnDQUD5kIiczSArkJSX6cicQDZaJGMe1NoC8nbGk; old entry line 1 of com-antares' known_hosts) - so parts 4/5
  (CPU, memory, disks, Python / PyTango / h5py, load) are still unknown. The owner asks IT to confirm the new host key
  before removing the old entry (ssh-keygen -R srv5), then runs the test again. Test fixes from this report: the
  host was added once per storage device (srv5.antares.rcl compared with "srv5"), so parts 1-2 were printed six
  times; DevFailed now gives its reason and description; servers the Starter keeps stopped are marked as expected;
  a changed host key gets its own explanation.
  Same test from srv12 (2026-12-01 09:46, the fixed script): parts 1-2 once, 49 running servers all at 0.0-0.1 ms,
  the 7 stopped ones marked expected, 0 running but silent; ssh refused the same way with the same fingerprint (the
  home and its known_hosts are shared by srv11 and srv12, so one fix after IT's answer serves both).
  Until then the test also reads what needs no ssh: part 2b (Tango, read only) the State / Status of the storage
  devices and every attribute of the devices that watch srv5 itself (ControlSystemMonitor/1, ds_CompactPCICrate/srv5,
  ds_FSMonitor/1), part 3b (NFS) the size, free space and mount options of /nfs/srv5/spool1. Not reachable this way:
  srv5's Python / PyTango / h5py, its CPU and memory use (unless those devices publish them), the account's rights.
  **Result without ssh (srv12, 2026-12-01 10:04):** tango/sysadmin/srv5 (CompactPCICrate) says srv5 is up 31 days
  (since 2026-10-30 ~12:36, the same time NexusExtractor and that device started: a restart or reinstall then, which
  may explain the new ssh host key - told to IT), physical memory 91.9 % used, SWAP 100 % used, memoryFreeTrend about
  1.85 (GB presumably) free; its CPU values are all 0 and its status "Not initialised", so CPU is not trusted from
  there. => srv5 is short of memory today: do not add a writer there before IT looks at it (which processes hold the
  memory: the next run lists processesList sorted by memory). TangoRecorder is in ALARM: it cannot read
  i12-m-c04/op/mono1/realconstraint (one of the attributes it records); RecordingManager ON, FileTransfer STANDBY with
  2 jobs (a CalibrationCap .nxs of 09:35 waiting to be copied to Ruche), FSMonitor: both Ruche file systems ok (Ruche
  Soleil was slow once, 7.9 s, on 2026-11-25). Spool over NFS: 100.9 GB, 93.4 GB free; NFS v3, hard, 1 MB rsize /
  wsize. The owner reported the host key warning to IT (2026-12-01) and waits for the answer before any ssh step.
  Test changes: processesList sorted by memory (top 25 + total), numeric spectra as min / max / last, logs and
  histories as their last 8 lines, status up to 1500 characters, the root file system no longer listed as NFS.
  **Memory of the data writing on srv11 / srv12 (estimate from the code, 2026-12-01; both servers 32 GB):** a SPEM
  50 x 50 points of 940 x N int32 (N = 20 / 40 / 80 / 800): one frame 0.075 / 0.15 / 0.30 / 3.0 MB, the whole scan
  0.19 / 0.38 / 0.75 / 7.5 GB raw (on disk less: gzip 4). The cube is never in memory: nexus_file opens the file,
  writes one point and closes it; at most queue_points 20 frames wait (+ about 3 being compressed / written), so the
  writer holds at most about 1.7 / 3.5 / 7 / 70 MB. The binned cuts of a raster (at most 60 x 200 float32) are kept
  by the Data viewer (cache) and loaded once at the end for the .npz: about 40 / 80 / 120 / 120 MB each time. So the
  data work adds well under 0.5 GB to the processes' own few hundred MB: small next to 32 GB. Owner's conclusion:
  writing from srv11 / srv12 is the better choice while srv5 is short of memory (srv5 still receives the file over
  NFS: kernel work, little memory). To watch instead: the spool (93.4 GB free: about 12 raw N = 800 scans) and the gzip
  CPU on srv11 for N = 800 (3 MB per point). To confirm by Test_Resources.sh / the scan tests (memory measured).
- **Owner's request (2026-12-01): write the data directly from srv11 / srv12 to Ruche, the user "connects" his
  project folder (antares-users/<project>) in Data acquisition > Data storage with his credentials; until then every
  scan is greyed with "connect the data first"; then the ARPES viewer and the other paths point to that project
  folder.** Feasible now: the greyed scans (the windows already lock cards), the project choice, the check of the
  folder (exists, writable), the paths of nexus_file / data_sync / the viewer. NOT known, hence the test
  tests/scan_tests/Test_Ruche_access.sh -> tools/lib/ruche_access_test.py (the current "ANTARES server test"): (1) can
  com-antares write in the Ruche project folders at all (only FileTransfer on srv5 copied there so far, as an account
  still unknown); (2) how Ruche is mounted: with sec=sys (srv5's spool is) the file server trusts the Unix account of
  the program, so a user's password can only PROVE who he is (kinit, his groups vs the folder's group), not give the
  program more rights; with sec=krb5 a kinit of the user opens his own folders; (3) LDAP / sssd / Kerberos on the
  servers, sudo rights; (4) the commands of the ProjectManager / RecordingManager (names only) - how COOX links a
  project. The only change of the test: a probe folder + 4 MB file in the current Ruche project and in
  antares-soleil/com-antares, removed at once. Optional: one user's login (password in a zenity window, private
  ticket cache, destroyed; never written). Build the "connect" page after this report.
  **Result (srv12, 2026-12-01 10:50):** Ruche = ruche-antares, NFS v3 sec=sys (share-temp, antares-users,
  antares-soleil), smb 445 open, ssh closed. com-antares (uid 100011, group grp-com-antares) writes in
  antares-soleil/com-antares (the current project of RecordingManager / ProjectManager: probe 4 MB, about 95 MB/s
  write, 150 MB/s read, checksum OK). The user project folders antares-users/<proposal> (365) are owned by the
  proposal account, group g<proposal>, rwxrwx---: CLOSED to com-antares. So a password cannot make the program (as
  com-antares) write there over NFS. How SOLEIL does it: the ProjectManager (projectsList 20262169, com-antares)
  authenticates the proposal account against LDAP (ldap://195.221.10.1:389, its log) and sets the project
  (projectUID / projectGID); the TangoRecorder writes in the spool and FileTransfer copies to Ruche. The servers
  resolve users by LDAP (nsswitch files ldap; proposal login 20260700 = uid 445451, group g20260700); no Kerberos
  (no kinit, no realm), no sudo. Ways left, now in the test (part 7, with a proposal login + password): LDAP bind
  (StartTLS only), su (a process as the proposal account writing in its folder), SMB on ruche-antares. Also read
  now: the argument types of SetProject / UpdateProjectsList, the spool project folders. The test no longer prints
  the ProjectManager's mu* attributes (main proposer's name, address, mail, telephone; also in data_sync_test):
  the srv12 report of 10:49 contains them and must not be uploaded to GitHub as is.
  **Result with a proposal login (srv12, 2026-12-01 11:04, login 20260700):** su WORKS: a process as 20260700
  (uid 445451, group g20260700) wrote a 4 MB probe in antares-users/20260700 and removed it. So "connect with the
  user's credentials" is feasible: the program starts, with the typed password (pty, never stored), a helper process
  as the proposal account that puts the files into antares-users/<proposal>. LDAP: the entry is found anonymously
  (dn uid=<login>,ou=Projets,ou=Users,dc=EXP); StartTLS fails (the certificate does not name 195.221.10.1), ldaps
  636 closed, so no LDAP bind (the password would go in clear; su checks it anyway). No smbclient. ProjectManager:
  SetProject takes a DevString "uid/psw, project" (COOX sends the password to the device); owner (2026-12-01):
  its project list is buggy (the project number must be entered twice to appear, maybe because a new project folder
  is made) - so this program does not call SetProject. The ProjectManager's log lists the project members' logins:
  no longer printed by the test. The spool of srv5 holds only com-antares now (owned by com-antares, rwxr-xr-x).
  Open before building: com-antares cannot READ antares-users/<proposal> (rwxrwx---), so the ARPES viewer (run as
  com-antares) cannot open the Ruche copy: it would show the staging copy (srv5 spool) or run as the user.
  **Owner's decisions (2026-12-01):** (1) RUCHE ONLY, the ARPES viewer runs as the user: the NeXus files are written
  only in antares-users/<proposal>/<sub directory> by a helper process started with su as the proposal account
  (password typed once in Data acquisition > Data storage, through a pty, never stored); Data acquisition (as
  com-antares) hands it the points (pipe); the ARPES viewer is started as the same account (X display granted to
  that account only: xhost +si:localuser:<login>, removed at disconnect). (2) Project com-antares (antares-soleil/
  com-antares, writable by com-antares) connects WITHOUT a password (a write check only). (3) No antares-users/
  <proposal> folder: Connect refuses and explains (set the project once in COOX or ask IT); nothing is created.
  Until connected, every scan card is greyed ("connect the data first: Data storage"). Before building, the test
  checks what the proposal account can use (part 7d): HOME, this Python env (numpy, h5py, PyQt5, tango), the
  repository readable, a window on the screen, a pipe from this program to its process (fd 9).
  **Result 7d (srv12, 2026-12-01 11:24, login 20260700):** su still writes in antares-users/20260700 (folder +
  file made, removed: the proposal account can make SUBFOLDERS there, e.g. one per sample); the pipe from this
  program reaches its process. But the proposal account cannot run our programs: its HOME
  (/home/experiences/projects/20260700) does not exist; /home/experiences/antares/com-antares is drwxr-x--- so this
  Python env and the repository are out of its reach; xhost +si:localuser fails (X error BadValue: this X server
  does not take server-interpreted addresses). So "the ARPES viewer as the user" (decision 1) is NOT possible as
  the servers are now; it needs IT: a Python env + the programs in a place readable by the proposal accounts, and a
  way to grant the screen. What works today: Data acquisition (as com-antares) writes each .nxs in a staging folder
  it owns (the viewer, as com-antares, opens it), and a helper started with su as the proposal account (shell only:
  mkdir, cp, sha256sum; no Python needed) makes the sample subfolders and copies each closed file to
  antares-users/<proposal>/<subfolder>, checksum checked. Owner to choose (asked 2026-12-01).
  Owner first chose "staging + Ruche", then (after the explanation: the permissions follow the Unix account of a
  process, a typed password cannot change a running process, only a NEW process started with su runs as the
  proposal account) asked to test way 1: the ARPES viewer started with su as the proposal account. Test part 7e
  (nothing of com-antares changed): the screen through this session's X cookie handed over the pipe into a private
  temporary HOME (removed after; the cookie never printed), a small window; which Python environments the proposal
  account can reach with every module of the ARPES viewer (numpy, scipy, matplotlib, h5py, PIL, PyQt5, pyqtgraph);
  read only: com-antares' home mode, its files already readable by others (they would be reachable once the home
  is opened with o+x; sensitive ones flagged), and the places writable by com-antares for a shared copy (/opt,
  /usr/local, /usr/Local, ...). Nothing is built until this report is read.
  **Result 7e (srv12, 2026-12-01 11:36):** the SCREEN WORKS for the proposal account: DISPLAY is a TCP display
  (172.19.24.17:0, X.Org; why xhost +si:localuser failed); this session's X cookie (57 bytes) handed over the pipe
  into a private temporary HOME let its process connect (xdpyinfo OK). What is missing is a PYTHON it can run: only
  /usr/bin/python3 (3.6.8) and /usr/Local/miniforge3 (base, 3.14) are reachable, both without numpy, scipy,
  matplotlib, h5py, PIL, PyQt5, pyqtgraph; our env is in com-antares' home (drwxr-x---). Opening that home (o+x) is
  NOT advised: 5684 files there are readable by others (people's measurement folders, .antares_access,
  .ssh/authorized_keys2, KeePass config, ...) and would become reachable by any account that guesses a path.
  com-antares can write only in /nfs/srv5/spool1 and /nfs/ruche-antares/share-temp (data disks), not in /opt,
  /usr/local, /usr/Local. So for "the ARPES viewer as the user": ask IT for a folder readable by every account and
  writable by com-antares on srv11 / srv12 (e.g. /usr/Local/antares or /opt/antares) for a Python env + a copy of
  the programs; the rest (su with the typed password, X cookie over the pipe, temporary HOME) is proven. The test
  no longer prints the names in com-antares' home (people's folders); the srv12 report of 11:36 lists them: do not
  upload it to GitHub as is.
  **Owner's design (2026-12-01, replaces the earlier choices; users do not process data on srv11 / srv12):** the
  data are kept ONLY on Ruche (antares-users/<proposal>/<sample subfolder>); srv5's spool keeps a FILE LIST of the
  project folder; the ARPES viewer reads the list, and a file chosen there is fetched from the project folder into
  the spool, the fetched copies are deleted when the ARPES viewer closes. Needed for it: during a scan the .nxs is
  written by Data acquisition (as com-antares, h5py) in a private staging folder on the spool
  (<spool>/<proposal>/.writing, 0700), and copied to Ruche at the end of the scan, checksum, then deleted; a helper
  started with su as the proposal account (password typed in Data storage) does every access to Ruche (save, list,
  fetch, sample subfolders) with the system Python 3 (standard library only), over two pipes (no file readable by
  other accounts anywhere); fetched copies in <spool>/<proposal>/.viewer_cache (0700), stale ones removed at the
  next start; the fetch needs Data acquisition open and connected. Test part 7f (Test_Ruche_access.sh) checks this
  helper: a 100 MB probe saved into a sample subfolder, listed, fetched back into a 0700 folder on the spool,
  checksums, speeds; removed after.
  **Result 7f (srv12, 2026-12-01 12:37):** the helper ran as 20260700 (uid 445451) with /usr/bin/python3 3.6.8:
  sample subfolder made, 100 MB SAVED to Ruche at 49 MB/s (checksum checked by the helper), LISTED, FETCHED to a
  0700 folder on the spool at 189 MB/s (checksum same), all removed. (A SPEM of 7.5 GB: about 2.5 min to Ruche after
  the scan, about 40 s to fetch.)
  **Built so far (2026-12-01):** acquisition/ruche_link.py (the helper as the proposal account through su and two
  pipes, the direct way for com-antares, connect / sample folder / file list / save / pending files / fetch / the
  ARPES viewer's requests on the spool / cache cleaning) with tests/test_ruche_link.py (fake su; 30 checks, also the
  scan engine: refused when not connected, staging -> Ruche sample folder after the scan); engine.py uses it when
  connected (staging folder, save_to_ruche after the scan, else the old data_sync). config ruche_link.required is
  FALSE until the Data storage page can connect (then true: the scans are refused until connected, only where Ruche
  is mounted, not in simulation). NEXT: the Data storage page (project, password, sample folder, file list),
  the launcher cards greyed until connected, the ARPES viewer's "Beamline files" (list, fetch, open, delete its
  fetched copies at close).
- **Stage schematic removed (owner, 2026-12-01):** the "Stage schematic" button of Main Chamber Positions and its
  window (ui/stage_schematic.py, assets/images/stage_geometry.png) are gone. stage_model/ (the QuickAlignment core
  copied from ANTARES-stage-alignment) is unchanged: the anti-collision check of every scan (acquisition/preflight.py)
  uses it, and QuickAlignment in the Beamtime Assistant has its own copy (_vendor). Assistant re-synced
  (devtools/sync_upstream.py --only control; ruche_link added to its copied acquisition modules).
- **One scan at a time across programs (owner, 2026-12-01: srv11 and srv12 may both have Data acquisition open;
  STOP must be shared):** acquisition/scan_lock.py: ~/.antares_scan_lock.json in the home shared by srv11 / srv12
  (made with O_EXCL; host, pid, program, scan, beat refreshed every 2 s). A real scan takes it; another program
  (either server, or the Assistant's Data acquisition) refuses to start ("Another Data acquisition program is
  scanning: ...") and its launcher locks the measurement cards and shows who scans; its STOP SCAN writes
  ~/.antares_scan_stop.json and the scanning program stops at its next beat. A lock whose beat is older than 30 s
  (crash, server off) or whose process is gone on the same host is taken over. Dry runs and the simulation take no
  lock. config scan_lock.enabled. tests/test_scan_lock.py (13 checks). Not covered: motors moved by hand from a
  panel during a scan (only scans are locked).
- **Every program once per server (owner, 2026-12-01: ARPES viewer could be opened twice on one server):** a second
  start brings the open one to the front and ends (a local socket per user and program; per server, so srv11 and
  srv12 each have their own). Python Control had it already (runtime/single_instance.py: main panel, Data
  acquisition, Data viewer, a panel alone; a panel started alone while the main panel runs opens in the main panel).
  Added: the ARPES viewer (viewer_side.one_viewer, before its window shows; tests/test_single_viewer.py with two real
  processes), and the Assistant's Data acquisition card on Tango brings Python Control's Data acquisition program
  forward when it is open instead of opening its read-only copy. The Assistant's main panel and twin had it already.
- **No copy of Python Control in the Beamtime Assistant (owner, 2026-12-01: "srv first"; the downstream repositories
  may be redone later):** _vendor/antares_control, _apps/antares_control, configs/acquisition.json,
  configs/beamline_panels.json and the Assistant's embedded Data acquisition (ui/acquisition.py) are deleted. The
  Assistant uses programs/python_control where it is (src/beamtime_assistant/python_control.py: its folder on
  sys.path; python_control.path / BTA_PYTHON_CONTROL for another place): its gateway and scan engine (control/
  beamline.py, panels.py, sim/twin.py), its config/acquisition.json (acquisition_config "" = that file), the
  Undulator / Beamline optics panels resolved at start from its layout (control/panels.snapshot), its Main Chamber
  Positions panel (ui/chamber.py). The Data acquisition card ALWAYS starts Python Control's own Data acquisition
  program (servers: run.sh control --tango; elsewhere main.py --tango [--read-only] or --simulate; one per server).
  devtools/sync_upstream.py copies only QuickAlignment and ARPES viewer now (no --only control after a change of
  Python Control). The twin keeps Python Control's invented values (SimBackend(snapshot=False): its snapshot has the
  ScanServer MOVING) and takes no scan lock / needs no Ruche link (backend "twin" counted as simulated).
- **Data connection finished (2026-12-01; ruche_link.required now TRUE):** Data acquisition > Data storage has a
  "Data connection (Ruche)" card: project (proposal number, or com-antares), password (cleared at once, given only to
  su), Connect / Disconnect, sample folder (editable list of the project's folders; "Use this sample folder" makes
  it), "Refresh the file list". Until connected, on the servers, the launcher greys every measurement card (Analyser,
  Data storage, Data viewer stay open) and says why; the engine refuses real scans too (dry runs allowed). Proposal:
  the .nxs is written in <spool>/<proposal>/.antares/writing (0700), the helper (su, the proposal account) moves it to
  antares-users/<proposal>/<sample> after the scan (checksum), files left by a crash are moved at the next scan or
  connection. **com-antares (owner, 2026-12-01): written STRAIGHT into antares-soleil/com-antares/<sample>, no srv5
  staging, and the ARPES viewer opens it there (no copy).** ARPES viewer: "Beamline files" button beside Pick files:
  the file list (filter, size, date), Open fetches the chosen file(s) through Data acquisition (requests on the
  spool, any server) into <spool>/<project>/.antares/viewer_cache (0700) and lists them; those copies (only those)
  are deleted when ARPES viewer closes; copies older than a day are removed at the next connection; its start
  folder is the cache (or the com-antares sample folder). Fixed on the way: the helper's pipes could be clobbered
  when one end was fd 8 (also in tools/lib/ruche_access_test.py). Tests: python_control tests/test_ruche_link.py (32,
  with the scan engine for com-antares and a proposal through a fake su), tests/test_ui_panels.py (the card and the
  greyed cards), beamtime_assistant tests/test_beamline_files.py. NOT yet tried on the beamline: a real connect with a
  proposal password from Data acquisition, a real scan saved to Ruche, Beamline files on srv11 / srv12.
- **Server tests checked against the data connection (owner, 2026-12-01):** the scan tests (Test_SPEM.sh ...,
  tools/lib/scan_test.sh) stay valid: the box says to connect first; --open waits (Data storage opens, the scan window
  opens by itself once connected); the report knows a proposal's file moved to Ruche (checked before the move: lines
  "checked before the move to Ruche", report "MOVED TO RUCHE"). Test_Data_sync.sh (old srv5 -> Ruche copy, wrote
  files) is REPLACED by Test_Data_connection.sh (tools/lib/data_connection_test.py, read only). Still valid unchanged:
  Test_Resources.sh, Test_srv5_environment.sh, Test_Ruche_access.sh, the server test icon (dry runs only),
  vacuum colours, trend. Suggested for the beamline: a scan test with com-antares, one with a proposal, then
  Test_Data_connection.sh.
- **Data storage page redone after the first try on srv (owner, 2026-12-01, photo):** Connect failed with
  "No such file ... com-antares/2014/Run1/Pinhole/...nxs" (the list walked all of com-antares since 2014 and stopped
  at a vanished file) and stayed half connected. Now: a file that vanished / a broken link / no right is skipped; a
  connection failing half way is disconnected; com-antares lists only the chosen folder (a proposal: the whole
  project); the folders of the project are listed to 4 levels. Flow: Project (+ password) -> Connect -> the
  FOLDER WINDOW of the project opens (tree of its folders; "Folder (inside the project)", a relative path such as
  2026/Run5/Sample_A, made at OK; a full path inside the project is accepted and made relative; "File name prefix",
  default the last part of the folder; the full path of the new files shown) -> OK = connected, Cancel = not
  connected. File name: <prefix>_<YYYY-MM-DD_HH-MM-SS>.nxs, the srv's system time at the start of the scan. With
  the data connection NOTHING is read from the SOLEIL data recorder (RecordingManager) any more (before: the root
  file name "BLS" came from it); its part of the page is hidden and not read from Tango until "Show the SOLEIL data
  recorder of COOX" is ticked. Texts fixed: the Start confirmation names the NeXus file path; the launcher banner and
  the Data storage card describe the data connection.
- **Independent of the COOX chain (owner, 2026-12-01, after the audit):** (1) Map/Cut is stepped by this program
  (scanserver.scans.map_cut.points_by = "python"; the ScanServer variant stays in the code as an option, never
  verified; its state is still READ before every scan so that a COOX scan is not disturbed, and recordData is
  always written False when it is used). (2) The RecordingManager recording is removed: the switch, storage.
  ServerStorage, the engine's record / start_recording / new_entry / end_recording / set_recording, the plans'
  recording commands; config "recording" replaced by "soleil_recorder" (device names for the information part
  only). The SOLEIL part of Data storage is read only (no Set, no Reset counters). (3) data_sync.py and config
  "data_sync" removed: without the data connection the .nxs goes to the local folder (<YYYYmmdd_HHMMSS>_<scan>.nxs);
  the ARPES viewer starts in the folder of the data connection only. (4) The "NeXus file" line of every scan window
  shows the data connection's folder + prefix (it showed the RecordingManager's fileName, live from Tango); the
  Start confirmation names the file. Tools: resource_test measures the srv5 spool and Ruche com-antares;
  readonly_test lists the RecordingManager as read only.
- **Connect com-antares fast + status light (owner, 2026-12-01: "connecting com-antares is too slow, it has too many
  subfolders"; "a status light: ScanServer busy, reading / writing, moving to Ruche, errors"):** the connection read
  nothing but the first level of the project; com-antares lists NO file until a folder is chosen (it walked years
  of data before); the folder window opens one level at a time (one directory read per folder opened). Data storage
  has a status light (refreshed every second, ScanServer read every 2 s): RED an error (connection lost, a move to
  Ruche, a fetch, the file list, the NeXus file; kept until the same work succeeds or Clear), ORANGE the ScanServer
  busy with a scan not started by this program (COOX), another Data acquisition program scanning, or files waiting
  on srv5, BLUE the work now (writing the scan's file, moving it to Ruche, fetching for an ARPES viewer, reading
  the list), GREEN connected and idle, GREY not connected. ruche_link: busy / idle / failed / succeeded /
  pending; the engine marks "writing" while a scan writes its file.
- NEXT: the owner runs the scan tests (first without beam and optic), then Test_Data_sync.sh, Test_Resources.sh and
  Test_srv5_environment.sh; uploads the reports; then decide the memory question above (where the data writing runs).

- **Scan tests of srv12 (2026-12-01 14:37-15:03: SPEM x 3, Map/Cut x 3, Focus x 1) and the fixes (owner's list):**
  SPEM 31 x 31 PI X / PI Y finished (961 points, 6.4 min, file on Ruche com-antares), SPEM 16 x 16 as 20260700
  saved to antares-users/20260700 (checksum OK); Map/Cut 21 points and 2 positions x 2 regions finished. Three scans
  FAILED on "Axis position is not writable in DISABLE state!" (S-T in SPEM rough, S-N in Map/Cut, ZP S in Focus):
  the PowerPMAC axes are DISABLE for a while after a move (motor cooling). Changes:
  1. engine.ScanContext.move reads the state first: DISABLE (motors.wait_states) -> waits until it is ready
     (STANDBY), at most motors.disable_wait_s 600 s, says so in the scan log and in the window ("WAITING: ...");
     a write still refused for DISABLE is tried again after the wait (disable_retries 5). Only then it fails.
  2. Data viewer, left image: one pixel per point at its exact scanned value; the mouse shows the point of the
     pixel (scanned value and the position read back after the move), a click chooses the pixel's point (was: the
     nearest in axis units). The points carry x_read / y_read (engine reads the position after each move).
  3. Time left: status eta_s / ends_at (mean time per point so far, moves and waits included), shown in the scan
     window ("about 3 min 20 s left (ends ~15:12:30)") and the viewer's progress bar; before the start the window
     shows the number of points (e.g. "PI X 31 x PI Y 31") and the measuring time alone (step time x Nb scans).
  4. Analyser settings of a window = the analyser now when it opens (fields read once from LensMode, PASSENERGY,
     CenterKE, Frames, NoScans...; the first energy region too when nothing is remembered); a value the scans cannot
     use (FixedTrigd, a lens mode not in LMList) leaves the default. SPEM / Focus have a "Step time (ms)" there.
  5. While a scan runs the windows read their read-backs every 0.5 s (poll period, was 2 s) and at once after
     every point; under Start a line "Now: PI X 150 (read 150.012), PI Y 140 (read 139.998)" from the scan itself.
  6. Forms: the from / to / step of a scanned motor on ONE line named after the motor (e.g. "ZP S (slow axis,
     outer loop)", "PI X (fast axis, inner loop)", with its unit), renamed when the image / optic / axis changes;
     the "Integration time (s)" of SPEM / Focus removed (it was the step time; old parameters with dwell_s are
     converted); bool options on their own line; the Start box lists "PI X (X, slow axis): from .. to .., step .."
     and the points / time. Parameters remembered in ~/.antares_scan_parameters.json (at Start and when a window
     closes), so a window opens with the last values, also after a restart.
  7. Map/Cut: option "Move the rough sample motors S-N, S-Z, S-T" (off: only PI X / PI Y of the table move); an axis
     already at its position (motors.tolerance 0.0005) is not written. Viewer: the map has its final size (every
     DeflX value of the region, x_grid in the points) from the first cut; one cut per region (DeflX from = to):
     no left image ("single_cut").
  Tests: programs/python_control/tests/test_scan_window_fixes.py (26 checks, a simulated axis that is DISABLE after
  each move). NOT verified on the beamline: how long the axes stay DISABLE (the scan log now says), the read-back
  positions of PI X / PI Y.

- **Second scan tests of srv12 (2026-12-01 18:18-19:02) and fixes:** the DISABLE wait WORKS: Focus 21 x 11 (ZP S x
  PI Y) finished, ZP S DISABLE 1-5 s after each move; Map/Cut 21 points with the rough motors not moved; Scan
  sequence SPEM 21 x 21 (PI X / PI Y) + Map/Cut finished; Beamline Alignment 21 and 51 points finished; analyser
  test runs OK. SPEM rough (S-T x S-Z 16 x 16) works but S-T stays DISABLE 43-67 s after every move of the slow
  axis (8 waits in 10 min; the window was closed at point 208 of 256): S-T cooling is slow, a rough SPEM with
  many lines takes long (use few lines, or PI X / PI Y). Owner's requests and changes:
  1. Defaults far from the real positions are dangerous (Focus: ZP S / CAP S): the from / to of every scanned
     motor now start around its position read NOW, +- config scan_half_range (ZP S / CAP S / S-T / S-Z / S-N 0.2
     mm, PI 20 um; remembered parameters keep their width), at least 5 points; again when the motor of a line
     changes (optic, image, axis); button "Around now" on each line; never outside the motor's limits (a motor
     outside its limits leaves the form as it is).
  2. DeflX fields were empty: filled with the analyser's DeflX now (with the other analyser settings).
  3. Map/Cut: the "On" column of 'Sample positions' is now the switch "Rough" of each row (move S-N / S-Z / S-T to
     it or not; the window-wide option is removed); which positions are measured is chosen by the regions'
     'Sample position', whose drop-down offers All + the rows that exist (was 1..20).
  4. "Start test" renamed "Test scan", plain button (was blue like Start).
  5. Data viewer, curves (M1A scan): the mouse reads every series at the nearest measured point, a click keeps the
     cursor, max / min of each series and their positions above the curves; no empty cut panel on the right.
  Also seen: a write of M1 mirror Rz.2 = -131000 from the M1 motors line of the window was refused by Tango (below
  the attribute's minimum): a typing mistake, refused safely. test_scan_window_fixes.py: 32 checks.

NOT verified yet (the real tests should check them, with short scans first):
1. NeXus recording through the RecordingManager (`recording.enabled` false): file and entries as COOX? the names
   of motor_scan / rotation axes (expName / rootNode) are not from COOX.
2. A real analyser acquisition from the scans (Map/Cut, Photon Energy, SPEM, Focus, Motor scan) and the Data viewer.
3. ScanServer mode (`scanserver.points_by`, default python): not tried; its actuatorsDelay 2 s per point.
4. SigRay vs MCP for real: Start / Stop of the camera, two new frames per point, the intensity.
5. VS.10 Open from the box; the rotation with the sample point kept on a real sample (focus on the plate).
6. ATK Trend launcher test (`tools/archive/test_trend_launcher.sh`, the Trend icon): pending, the owner tests it later.

## 1. Where it stands

- The Python 3.6 + Tk version (`python_version/`, `beamtime_assistant/`, `devtools/port36*`, `srv12_check.py`,
  `install_desktop_icons.sh`) was **removed** on 2026-11-27. The programs now run unchanged (PyQt5) in the conda
  environment `antares`. Layout in README.md: `programs/` (copies), `install.sh`, `check.sh`, `run.sh`,
  `launchers/`, `site/sitecustomize.py`, `environment.yml`, `devtools/sync_programs.py`, `tests/test_srv12.py`.
- Tested only in the development container, in simulation (no Tango, no conda there): the six programs start
  through `run.sh`; the launcher / access-switch rules and the sitecustomize fixes pass `tests/` (22 tests).
  **Not yet run on srv12.**

- 2026-11-30, for the write tests on the servers: the access switch on WRITE now opens all the hardware, the
  Beamtime Assistant included (`site/sitecustomize.py` patches `beamtime_assistant.settings.load`: tango
  read_only false, allow_unlock and agent_control_enabled true; on READ all three locked). New folder
  `error_logs/`: every failed or refused command / write of Python Control's gateway (and its two copies in the
  assistant) with the Tango reason, traceback, calling code, server and program, `write_errors_<date>.log`
  (README there; `.log` not committed); `check.sh` shows the last lines and ignores the switch.
  Tests: 32 in `tests/`.
- 2026-11-30, after the first write tests on the beamline (motor move, capillary stop, vacuum valves: OK):
  upstream Python Control 5e71aae (set-points "Go", the typed value stays; day files of the operations, a week
  kept; Yes left / No right) and advisor 5818bd2 (the same button order in its own windows), synced here.
  `site/sitecustomize.py` puts every program's day files in `operation_logs/`; `check.sh` lists them. Tests: 33.
  `tools/archive/find_tango_trend.sh` (read only): the ATK Trend (`fr.esrf.tangoatk.widget.attribute.Trend`, ATKWidget
  9.3.31, own main(), optional settings file) is the Tango trend to link Python Control's Trend to; the script
  finds it in TangoRoot and opens it with a generated settings file.
  srv11 report (2026-11-30, uploaded then untracked again: logs/ is not committed): /usr/Local/TangoRoot
  (= TangoRoot-26.4.x) has bin/linux/atktrend (TangoRoot's own start script of the Trend), atkpanel sources
  $(dirname $0)/common.sh and passes only $1; share/java = ATK 9.3.31 / JTango 9.7.4 (Java 8), share/java6 =
  old ATK 4.5.26. The first run opened nothing: copy of atkpanel lost common.sh, java -cp used share/java6.
  Fixed: atktrend first, the copy keeps TangoRoot's common.sh, -cp share/java. Second run on srv11: YES (the
  Trends window opened with the curves moving).
- 2026-11-30: Python Control a152d0e: the Trend on Tango is the ATK Trend (runtime/atk_trend.py, settings
  "trend_tool": "atk"; Linux: TangoRoot's bin/linux/atktrend <settings file>); the Python trend window when it
  cannot start, in simulation, and "Open in ATK Trend" in it. Synced (advisor 9730c15). Current server test:
  tools/archive/test_trend_launcher.sh (the Trend icon opens the ATK Trend?). Waiting for its report.
- 2026-11-30: Python Control b501135 (advisor 3a30385), synced: Data acquisition has a Motor scan (1-2 axes: any
  motor, DeflX, hv x MBS; E vs K / EDC / total), a Rotation scan (S-Rn / S-Rz; the sample point at the optic focus is
  kept: S-T/S-N/S-Z recomputed per angle with the QuickAlignment model) and SigRay vs MCP (PI X x PI Z x the MCP
  intensity of the CX0 camera i12-m-cx0/dt/vg.1-lima, sum of `image` after two new frames; config "mcp" NOT
  verified). Before every scan (acquisition/preflight.py): limits, anti-collision (extremes of translations, every
  angle of rotations), 2D scans keeping cuts above 2000 MB refused with "combine the slices to 20". Not yet run on
  the beamline. Current server test: tools/archive/test_new_scans.sh (dry runs on the real positions, the MCP camera read
  only): waiting for its report (reports/new_scans_*.txt). Then a short real SigRay vs MCP.
- 2026-11-30: Python Control 670a60d: ONE generic scan (acquisition/generic.py); every Data acquisition window only
  fills its plan (dry-run actions unchanged, checked case by case); the Rotation scan is the Motor scan on S-Rn /
  S-Rz ("keep the same sample point"). Cap Rz = Galil motor i12-m-cx1/op/cap-mt-rz (the user wrote
  "I12-CM-CX1 ... CAP-MT-Rz": taken as i12-m-cx1, the only CAP-MT-RZ known; the server test reads both names);
  the ANC350 piezo i12-m-cx1/op/cap_rz (ALARM) is excluded from the panels; axis CAP RZ for the Motor scan.
- 2026-11-30: server test (4) tools/archive/test_vacuum_colours.sh: COOX's vacuum fields had no limits of their own
  (alarmEnabled): green = Tango quality VALID, orange = ALARM / WARNING. The test reads, per gauge / ion pump, the
  quality, the attribute config alarms (min/max_alarm, min/max_warning), the device's own thresholds (alarmPressure,
  prealarmPressure ...) and database properties, and the user's list of orange fields. Next: set config/vacuum.json
  (Python Control) from the report (verified: true). The icon now runs tests (3) and (4) one after the other.
  Note: advisor's `devtools/screenshots.py` fails with its backend "manual" (it needs the twin): not fixed.

## 2. Facts about srv11 / srv12 (from the user's reports, 2026-11-27)

- CentOS 7.9, glibc 2.17, 64 cores, 32 GB. Home `/home/experiences/antares/com-antares` on NFS, **shared by srv11
  and srv12** (one installation serves both; 15 GB free). `TANGO_HOST=tangodb:20001,tangodb:20002` (srv2).
- conda: `/usr/Local/miniforge3/bin/conda` (26.9.4, base read only), **not on the PATH** of a script. Channels
  from `/usr/Local/miniforge3/.condarc`: `https://condaforge.synchrotron-soleil.fr/get/{soleil,mini-conda-forge}`
  (conda-forge mapped to the mirror). envs_dirs / pkgs_dirs: `~/miniforge3/envs`, `~/miniforge3/pkgs`.
  A dry run of `python=3.12 numpy scipy matplotlib h5py pyqt pyqtgraph pytango pillow pytest` solves
  (pytango 10.3.2, pyqt 5.15.11, Qt 5.15.15, pyqtgraph 0.14.0).
- IT's environment `~/miniforge3/envs/taurus` (Python 3.14, taurus 5.5, pytango 10.3.2, PyQt5, no matplotlib):
  **do not touch it**.
- **The login profile sets** `PYTHONPATH=/usr/Local/pyroot/PyNeXus3Root/.../python3.6/site-packages:...PyScientific3Root...`
  and `LD_LIBRARY_PATH=/usr/Local/pyroot/...` (not in the user's dot files). They break numpy of any conda
  Python; with them cleared, taurus' Python imports numpy / tango and reads Tango (database srv2, 210 servers,
  MBS ping 134 us, state STANDBY). `run.sh`, `install.sh` and `check.sh` clear them for our programs only.
- Network: github.com reachable through `proxy:8080`; pypi.org and conda.anaconda.org refused (pip installs
  nothing: conda only). ANTARES-beamtime-advisor and ANTARES-Python-Control are private, hence the copies in
  `programs/` (the servers clone only this repository).
- Display: X server of the PC (`DISPLAY=172.19.24.x:0`), 3840x1080, 96 dpi, GLX = llvmpipe (software, OpenGL 2.1);
  Qt windows open (the "qglx_findConfig" / "Session management" warnings are harmless).
- The former Tk version used `/usr/Local/pyroot/PyTango3Root/bin/python3.6` (Python 3.6.13, Tk 8.5): no longer used.

## 3. Next steps

1. The user runs on srv12 (srv11: `~/Desktop/ANTARES-srv-main`, a zip download, not a git clone): `git pull`, `./install.sh`,
   `./check.sh`, and uploads `check_report_*.txt`. Read it:
   - `install.sh` failing: conda path, the mirror, a package name (e.g. `colorama` was added for pyqtgraph 0.14);
   - `check.sh` "FAILED" / "ERRORS" lines: the program's traceback is under it;
   - TangoRoot: `check.sh` prints the ATKPanel / Jive / Astor command lines (expects `/usr/Local/TangoRoot/bin/linux/`);
   - Python Control's read-only test: `programs/python_control/logs/tango_test/error_log_latest.log` (excerpt in the report).
2. Then the user tries the windows by hand (icons directly on the desktop `/home/experiences/antares/com-antares/Desktop`, `antares-*.desktop`), reading first, then the access switch on WRITE.
3. After an upstream change (only ARPES-viewer and ANTARES-stage-alignment, UPSTREAM.md): with their checkouts next
   to this repository, `programs/beamtime_assistant/devtools/sync_upstream.py --only viewer` / `--only stage`, and for
   ANTARES-stage-alignment also `programs/python_control/tools/sync_stage_model.py --stage <checkout>`; then the tests,
   commit, merge into main.

## 4. Rules

- Owner's way of testing (2026-11-30): every test on the servers is ONE double-click: put it in
  `tools/lib/server_test.sh` (desktop icon "ANTARES server test", `launchers/Server_test.sh`); it asks at the end what
  was seen and writes `reports/<test>_<server>_<time>.txt`, which the owner uploads to GitHub `reports/`. Merge
  into main when done. When a test confirms the ATK Trend works, link Python Control's Trend to it directly.

- (until 2026-11-30: never edit `programs/`) Since 2026-11-30 `programs/python_control` and `programs/beamtime_assistant`
  ARE the sources, edited here (CLAUDE.md, UPSTREAM.md); the Assistant uses Python Control where it is (no sync since
  2026-12-01). Upstream (2026-12-02): only ARPES-viewer and ANTARES-stage-alignment, copied here; no downstream. Server specifics stay in this repository's own files
  (`site/sitecustomize.py`, `run.sh`, `launchers/`).
- Numbers in the standard format (`1234.5`), never the system locale. Documentation in English.
- Owner's standing requirements for the windows of Python Control (from its old Chinese handoff, 2026-11-24):
  windows open from the buttons of cards (card style, no large plain buttons, no side list, no tabs); closing a
  window closes its child windows; values are read only while a window is open. Every Set and one-key action asks
  first, with the current and the new value; a settable value has two columns (reading, then input + Set). An ATK
  button beside every device that can be driven (no Details window); reading boxes aligned, same width, right
  aligned; Init only on the Homing page. STOP buttons red, large, one per group; two emergency buttons in the title
  bar (Close front end > Stop all motors > everything else), none in Vacuum, Undulator, the chamber windows and
  windows without motors. No state composer or attributelistwriter shown; names as on the COOX screens; Qt layouts,
  no fixed coordinates. Opening a card of Data acquisition never runs a dry run or a scan. HU60 / HU256 exclusive;
  the Homing texts stay word for word. After every step: update the documentation, remove what is done and the
  files and logs of no use; answers to the owner in Chinese; a conclusion not verified is said to be a guess.
- Safety: Tango read only by default; writing only with the access switch on WRITE (`launchers/Access_switch.sh`,
  `~/.antares_access`), and then through Python Control's own confirmations, or for the Beamtime Assistant through
  its safety checks and approval queue (its own Motor positions / Data acquisition windows stay read only).
  On READ (or no switch) the assistant is forced read only with agent control off, whatever its assistant.json.
- Work on a `claude/...` branch, then merge into main when the user asks.

## 中文摘要

- 2026-12-03 Focus Scan：Scan limits 增加 PI X fixed / PI Y fixed 和按钮 *Set PI X / PI Y now...*（扫 PI X 时设 PI Y，反之亦然，扫 S-Z 时两者都设；每个轴一个确认框）；数值初始为打开窗口时读到的 piezo 位置；扫描本身不移动 piezo。

- 2026-12-03 Targets & positions：一键 Go to position 改为本窗口内确认框（不再经 agent 窗口），移动中可 Stop；上方三栏 now（绿色、实时读取）/ go to（白色）/ change（无边框）；ARPES viewer 的 SPEM 按钮改为 *Cursor → Targets & positions*，只把计算出的坐标传回 Targets & positions，不再写入 Motor positions。

- 2026-12-03 srv 首次真实 SPEM：(1) Data viewer 看不到实时数据——已修复（与 slices=20 无关：Assistant 把 live 文件夹改到了别处，Data viewer 读不到）。(2) 扫描变慢——尚未定因：扫描日志现在给出每点用时分解（移动、分析器、读图、保存），请再跑一次 SPEM 并上传这几行；很可能是 800 slices 的整幅图像（约 3 MB/点）经 Tango 传输所致。

- **2026-12-03 SPEM 减小文件不再改探测器：** 新增“Slices saved in the file”（SPEM、Focus、Motor scan），保存每个点时把
  cut 的角度 slices 合并（求和）到所选数目，分析器本身的设置不变；2D 文件大小检查按保存的 slices 计算，并提示用这个选项。
  每次分析器扫描前（只写一次）把探测器窗口归位（`detector_home`：能量方向 StartX 252、EndX 1234；角度方向 StartY 151、EndY 950、NoSlices 800。12-03 更正：Y 是角度方向，X 是能量方向）。待在束线上确认这五个数值（扫描后图像应为 800 x 983）。

- **2026-12-02 NeXus 文件补全位置信息：** 之前 srv 写的 .nxs 不含任何马达位置，所以 Exp Log 中未扫描的 PIX / PIY、S-Z、
  S-T 等都是空的。现在每个 entry 在扫描开始时按 COOX 的格式写入所有马达、光子能量、样品温度、环流和偏振，以及
  `center_ke`；不再写表单里的 `position` / `enabled`；EDC 只在不保留 cut 的扫描中保存（ARPES viewer 以 `<entry>#edc`
  打开：单轴为 motor×E 的 cut，双轴 EDC SPEM 为 x-y-E 的 map，EDC 现按 [x][y][E] 网格保存；读回值 x_read/y_read
  不再作为传感器写入；ARPES viewer 1.4.0 对没有角度/能量轴的数据拒绝 k 转换和 Fermi 工具）。待在束线上确认：马达位置是否需要像 COOX 那样减去 offset。

- **2026-12-02 旧文件检查：** 检查了内容两天以上没改的 211 个文件。删除：ACQUISITION_MODES_CN.md（改为英文
  ACQUISITION_MODES.md 并更新到现状）、Python Control 的旧中文交接文档（界面规则移到 HANDOFF 第 4 部分）、Windows 的
  Shortcuts/*.lnk 和 python_path.txt（每台电脑由 Setup_Python.bat 生成；分析器电脑上需要重新运行一次）。其余旧名称、
  旧说明已更新；其他文件都在使用且内容正确。

- **2026-12-02 上下游：** 只剩两个上游仓库：ARPES-viewer（修正 ARPES viewer 的小问题）和 ANTARES-stage-alignment（更新算法和
  config）。它们的内容拷贝到这里，不在这里修改。ANTARES-beamtime-advisor / ANTARES-beamtime-assistant 已过时，不再有下游。
  光子能量相关扫描：先在 stage alignment 里做一组不同光能的 configs（`optics_vs_hv.json`），再拷贝过来使用。

- **2026-12-02 一键位置和一键 homing：** 一键到达时马达 DISABLE（冷却）会等待（最多 600 秒），OFF 时自动发送 On，不再直接终止。
  每个一键按钮旁有 Edit（需 staff 确认），修改的数值直接写入 presets.json / homing.json，并标为未验证。主腔样品台只保留
  Go To Remove Sample（SN=62, SRz=0, SRn=120, SZ=39, ST=-1，先动 SN）。Homing 页面：有 COOX 文字说明的设备增加一键 homing，
  步骤以文字说明为准（与旧 .moml 序列的差别逐条列出）；Wolter 没有文字说明，不加。新增服务器测试 test_one_key.sh（只读）。
  **光子能量相关扫描（2026-12-03）：** Capillary 和 macro mirror 已开放（Capillary 在 70 / 95 eV 工作距离几乎不变，
  不移动任何轴）；Zone plate 仍等待标定。每个光子能量设置出射狭缝开口（mono1/exitSlitAperture, µm）：在几个能量测得的值之间线性插值，目前没有数值
  = 保持扫描前的读数（常数）。acquisition.json 的 energy_dependent_scans（optics, exit_slit）。

- **2026-12-02 Beamtime Assistant 改版：** ARPES viewer 今天的两个界面修改（窗口记住位置；斜线角度从竖直方向算）已加入
  Assistant 的简化版。主面板最上方是 Data storage（连接 Ruche 项目文件夹），Data acquisition 在 Assistant 进程内运行、
  使用这个连接；Data acquisition 不再有 Data storage 标签，ANTARES 主面板不再有 Data acquisition 标签；install.sh 只生成
  主面板和 Beamtime Assistant 两个图标。未连接前 Samples & devices、ARPES viewer、Data acquisition 为灰色。新增
  Current optics（Zone plate + OSA / Capillary / Macro mirror，全局设置，Data acquisition 的防碰撞也读它）。Samples &
  devices 从连接的文件夹选一个做好的 sample config，只显示（保留 Set SN by eye）；Done 后跳到 Targets & positions
  （QuickAlignment 的 Stage & Optics 和 Rotate sample），在那里用 Go to position 移动马达（安全检查 + 审批窗口）。
  扫描时马达因 DISABLE 太久变成 OFF（ATK 白色）时，扫描自动发送 On 命令（与 ATK 面板相同），回到 STANDBY 后继续。
  Digital twin 暂停更新，相关文件移到 beamtime_assistant/twin/ 文件夹，以后整体更新。
  文档移到仓库顶层 docs/：docs/technical 是两个程序合并的技术文档（2.0 版，英文 PDF），docs/python_control、
  docs/beamtime_assistant；programs/beamtime_advisor 改名为 programs/beamtime_assistant。

- **2026-12-01 srv12 扫描测试后的修改：** (1) 马达 DISABLE（冷却）时扫描等待它回到 STANDBY 再移动，最多 600 秒，不再直接
  失败；(2) Data viewer 左图每个点一个像素、坐标准确，鼠标显示该点的扫描值和移动后读回的位置；(3) 扫描时显示剩余时间和
  预计结束时间，开始前显示点数和测量时间；(4) 打开扫描窗口时分析器设置取自分析器当前值，SPEM / Focus 增加 Step time；
  (5) 扫描时读数每 0.5 秒刷新且每个点后立即刷新，Start 下方显示当前点的位置（读回值）；(6) 参数面板：同一马达的
  from / to / step 放在一行并以马达名命名，删除 Integration time，确认窗口写明马达名，参数自动记住（重启后也保留）；
  (7) Map/Cut 可选择不移动 S-N / S-Z / S-T，已在位置的轴不再写入；Map 图一开始就是完整尺寸；单个 cut 时左图隐藏。
- **2026-12-01 第二轮测试：** DISABLE 等待有效（Focus、Map/Cut、Scan sequence、M1A 都完成；S-T 每次冷却 43–67 秒，
  rough SPEM 很慢）。修改：(1) 扫描范围默认以马达当前位置为中心 ±0.2 mm（PI ±20 µm），换马达时重新居中，每行有
  "Around now" 按钮，不超出限位；(2) DeflX 默认取分析器当前值；(3) Map/Cut 位置表的 On 改为每行的 Rough 开关，
  region 的 Sample position 只列出已有的行；(4) "Start test" 改名 "Test scan"，去掉蓝色；(5) M1A 曲线可以用鼠标读数，
  显示每条曲线的最大 / 最小值及位置。

- **需要考虑（用户提醒）：数据处理占用 srv11 的内存和 CPU。** 现在每张 cut 在 srv11 上的 Data acquisition 进程里排队、压缩
  （gzip，占 CPU），再经 NFS 写到 srv5；srv11 本地还有缩小的副本和 Data viewer 的实时文件。原来的数据记录器（TangoRecorder）
  在它自己的服务器上做这些。可否把重的工作搬到 srv5（在 srv5 上跑一个写文件的小服务，直接从 MBS 的 Tango 设备读图像）
  要先测量：双击 tests/scan_tests/Test_Resources.sh；每次扫描测试也会记录 srv11 的内存。没有为此改动扫描代码。
- **srv5 能否部署程序（待定）：** 双击 tests/scan_tests/Test_srv5_environment.sh（只读）。已知 srv5 上运行着 TangoRecorder：
  说明它至少能跑由 Starter（Astor 管理）启动的 Tango 设备服务器（SOLEIL 存储链的服务器据所知是 Java，测试会打印进程命令行），
  能通过 Tango 访问数据库和 Windows 电脑上的分析器设备（它读过 Image32），spool 磁盘在本地。所以最自然的部署方式也是一个
  Tango 设备服务器（srv5 有 Python + PyTango 就用 PyTango，否则 Java），由 srv5 的 Starter 启动——这需要束线控制组 / IT 配合
  （数据库登记、Starter、账号）。另一种是 antares 账号经 ssh 在 srv5 上跑 Python 进程（需要密钥、h5py / numpy / PyTango、
  长时间运行的权限）。测试会查清这些条件。
  **srv5 的负载**（用户在 Astor 里看到很多设备在 srv5 上运行）：同一个测试列出 srv5 上每个设备服务器、设备数和响应时间
  （只读 ping，不需要 ssh），并经 ssh 记录 30 秒负载、CPU / 磁盘等待 / swap、最占 CPU 和内存的进程、全部 Java / Tango 进程
  合计、磁盘和 NFS 服务器情况。若 srv5 已经很忙，就先把写文件留在 srv11（去掉 gzip 减负），或请 IT 另找靠近存储的机器。
- 2026-11-30（最后）：按用户决定，数据直接写到 srv5，和以前相同的路径
  （/nfs/srv5/spool1/tangorecorder/<项目>/<子目录>/<根文件名>_<时间>.nxs），不经过 RecordingManager；后台线程写入，
  不拖慢 srv11；srv5 写不了时临时存 test_data/，之后补传；再复制到 Ruche。ARPES viewer 默认打开这个 srv5 目录。
- 2026-11-30（晚上）：新增 tests/scan_tests/Test_*.sh（每个扫描窗口一个，双击运行）：选择 setup，打开对应扫描窗口，
  后台记录运行情况，关闭 Data acquisition 后在 reports/ 生成报告。每次真实扫描都在 test_data/ 生成一个 .nxs 文件，
  逐点写入，中途中断也保留已测的点。下一步：传输到 Ruche（尚未开始）。

- 2026-11-30（之后）：Data acquisition 启动窗口顺序改为 Analyser、SPEM、Focus Scan、Map/Cut、Photon Energy、
  Scan sequence（原 Custom scan，把前面的扫描组合起来依次运行）、Beamline Alignment、Data storage、Data viewer；
  Motor scan 和 SigRay vs MCP 放在最后，只在 staff mode 显示。打开扫描窗口不再自动打开 Data viewer，扫描出现第一个
  数据时才打开。删除了 Data viewer 的 "Follow the beamline scan (COOX)"。新增 "Setup"：正常 / 有 beam 无 optics
  （ZP 和 capillary 在 parking position）/ 测试：无 beam 无 ZP、capillary（不问 VS.10，防碰撞只算分析器，转动不保持样品点）。

- 2026-11-30 本 session 结束时：Data acquisition 统一为一个通用扫描（generic.py），各窗口只是快捷表单；Motor scan 选 S-Rn/S-Rz
  时保持同一样品点；开始前检查限位、防碰撞、2D 文件大小、VS.10（分析器 / MCP 扫描）。真空颜色已与 COOX 一致（Tango quality）。
  Cap Rz = i12-m-cx1/op/cap-mt-rz。下一个 session：Data acquisition 实测，先做第 0 节列出的未验证项（NeXus 录制、真实采集、
  ScanServer 模式、SigRay 实测、VS.10 打开、实际样品上的转动），都用短扫描。

- 2026-11-30：access switch 设为 WRITE 时开放所有硬件的写入控制（包括 Beamtime Assistant，其移动/扫描仍经过安全检查
  和窗口批准）；新增 `error_logs/` 文件夹，记录硬件写入操作的报错（失败或被拒绝），每天一个文件。
- 2026-11-30（第二次）：New value 后的按钮改为 Go，输入值保留；`operation_logs/` 按天记录所有硬件操作，保留一周；
  确认框 Yes 在左、No 在右。

- **规则：每次更新之后都 merge 到 `main` 并推送。**
- 2026-11-29 srv11 的 check：6 个程序都正常；只读测试因 `check.sh` 以脚本方式运行 `readonly_test.py`
  （模块是 `__main__`，sitecustomize 补不上 `WARNING_CATEGORIES`）而 NameError，已改为 import 方式运行。
  srv11 的文件夹是 zip 下载的，不是 git clone。

- srv12 仓库：删掉了 Python 3.6 + Tk 版本，改为在 conda 环境 `antares`（Python 3.12）里直接运行原版程序（PyQt5）。
  只在开发环境里用模拟模式测过，服务器上还没跑过。
- 下一步：在 srv12 上 `git pull`、`./install.sh`、`./check.sh`，把 `check_report_*.txt` 发给新 session 检查。
- 服务器要点：conda 在 `/usr/Local/miniforge3/bin/conda`（不在脚本的 PATH 里），用 SOLEIL 镜像；登录环境里的
  `PYTHONPATH`/`LD_LIBRARY_PATH` 指向旧 Python 3.6 包，会弄坏 numpy，我们的脚本只对自己的程序清掉；
  srv11 和 srv12 共用 home；IT 的 taurus 环境不要动；pip 不能用（pypi 被代理拒绝）。
