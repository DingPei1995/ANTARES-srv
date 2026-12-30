# Changelog

What changed in ANTARES-srv (the programs of the beamline servers srv11 / srv12 and of the analyser PC), newest
first, one entry per day of work. Each entry says what changed and why; how things work is in README.md and the
programs' own READMEs, the state of the work and what is still to check on the beamline in HANDOFF.md.
Before 2026-12-02 the history was kept in HANDOFF.md only; the entries up to then are a summary of it.

The repository has no version number: an entry is named by its date. Upstream copies (ARPES viewer,
QuickAlignment) are recorded with the upstream commit in UPSTREAM.md and named here with their own version.

---

## 2026-12-30

- **Synced `ARPES-viewer` v1.5.1 (`2375810`) into Beamtime Assistant** (`programs/beamtime_assistant/_apps/arpes_viewer`,
  `_vendor/arpes_viewer`, `devtools/sync_upstream.py`, `viewer_app.py`, `settings.py`, `configs/assistant.json`,
  `agent/API.md`, `tests/test_ui_apps.py`):
  - Bundled `Detector corrections...` (`detcorr`, including `processing/antares_angle_calib.py`, `processing/detector.py`,
    and `ui/panels/detector.py`) in the live Beamtime Assistant viewer right after `degrid` so users can apply
    SOLEIL ANTARES MBS A-1 `L4Ang0d8` angular-scale calibration (`[angle]`), keystone (`[keystone]`), or bad-region
    patching (`[badpx]`) directly during beamtime (de-grid first, then detector corrections, then k conversion).
- **Synced `ANTARES-stage-alignment` (`a159131`) into Beamtime Assistant and Python Control**
  (`programs/beamtime_assistant/_vendor/quickalignment`, `programs/python_control/stage_model`):
  - Added optional ANTARES MBS A-1 `L4Ang0d8` `Ek/Ep` angular-scale calibration (`lens_mode`, `pass_energy`,
    `center_ke`, `angle_scales`) to `bz_target.py` and `AlignmentSession.bz_angles` / `bz_point_to`, plus
    uncalibrated-compression hints when measured Γ–K/M is smaller than the lattice value.

## 2026-12-26

- **Multi-point (up to 3 sample points) automatic drift correction** (`programs/python_control/acquisition/position_lock.py`,
  `acquisition/generic.py`, `ui/imageview.py`, `ui/position_lock_dialog.py`, `tests/test_position_lock.py`):
  - Added `MAX_DRIFT_POINTS = 3` (`position_lock.drift.max_points = 3`) so multi-position `Map/Cut` measurements on the
    same rigid piezo frame (`PI X x PI Y`, with coarse stage axes unchanged) can track shared sample drift across up to
    3 measurement points (`P1..P3`), while keeping independent per-point beam-damage hop offsets, damaged-spot lists,
    and intensity baselines.
  - Added `PositionLock.prepare_outer_item()` hooked into `generic._Runner.run_item()` so moving to `P2` or `P3`
    immediately applies the current cumulative drift and per-point hop offset to the piezo move targets; plans visiting
    more than 3 piezo positions or moving coarse stage axes automatically disable drift correction for that step.
  - Extended `plan_region()`, `plan_boundary_lines()`, `drift_settings()`, `describe()`, `ImageView.set_overlay_points()`,
    and `DriftReferenceDialog` (`+ Add point (max 3)`, `Remove point`, `P1..P3` overlays) with full backward compatibility
    for single-point setups.
- **Pure-software bug fixes**:
  - `programs/beamtime_assistant/src/beamtime_assistant/agent/tools.py`: added missing `import os`, fixed
    `inspect_nexus_file()` to read Python Control's `total` point key (with fallback to `intensity`), and added
    `ruche_link` fetch fallback for proposal paths.
  - `programs/beamtime_assistant/src/beamtime_assistant/loop/experiment.py`: added `threading.RLock` around
    `save_checkpoint`, `load_checkpoint`, `save_bookmark`, and `list_bookmarks` with thread-unique temp filenames.
  - `programs/beamtime_assistant/src/beamtime_assistant/agent/runner.py`: dropped orphaned synthetic figure user
    messages when their preceding tool messages are trimmed from the context window.
  - `programs/beamtime_assistant/src/beamtime_assistant/agent/API.md`: regenerated via `beamtime_assistant.agent.catalog --write`.
  - `programs/python_control/api/service.py`: fixed `beamline_snapshot()` to read analyser state via
    `analyser_readings(image=False)` instead of nonexistent `self.analyser()`, fixed `scan_cut()` to use the scan
    manager's live directory, and updated `scan_list_check()` / `scan_list_file()` to report non-queueable scans and
    `max_points` overflow clearly.
  - `programs/python_control/mcp_server/intent.py`: prevented `start_scan` from silently ignoring custom numeric/range
    words, added spoken unit aliases (`micron`/`millimeter`), rejected unknown trailing units (e.g. `nm`), and fixed
    double negation on negative relative steps.
  - `check.sh` and `launchers/Access_switch.sh`: passed `ANTARES_SITE=srv` in `check.sh` and removed stale mention of
    the removed in-window read-only switch in `Access_switch.sh`.
- **Pure-software performance optimizations**:
  - `programs/python_control/tango_access/backend_tango.py`, `widgets/base.py`, `api/service.py`: kept 2D+ detector and
    camera arrays as zero-copy `numpy.ndarray` in `TangoBackend._plain()` instead of converting every pixel to nested
    Python lists, with compact formatting in `format_value()` and `Service.read_attribute()`.
  - `programs/python_control/acquisition/nexus_file.py`: applied configurable `nexus_file.compression_level` uniformly
    across all compressed NeXus datasets (`data_12`, `Image32_1`, `edc`, and `_grow()`).
  - `programs/python_control/ui/acquisition.py`: moved live Tango undulator polarisation readout in `QueuePage.add_beam()`
    to a background thread so opening the dialog never blocks the Qt UI.
- **Pending hardware-sensitive & local-LLM roadmap**:
  - Added `docs/PENDING_HARDWARE_AND_AI_ITEMS.md` documenting all deferred hardware-sensitive (`[MED]`/`[HIGH]`) items
    and planned local small-LLM automation features for further review.

---

## 2026-12-24

- **Enable and upgrade automatic sample drift correction (`position_lock.drift`)**:
  - **Beam-effect handling (Normal / Beam clean / Beam damage)** (`programs/python_control/acquisition/position_lock.py`,
    `config/acquisition.json`):
    - Added three mutually exclusive beam-effect modes (`normal`, `beam_clean`, `beam_damage`) to distinguish samples
      whose local photoemission intensity stays stable, rises (beam cleaning: stay on the cleaned point), or drops
      (beam damage: mark damaged coordinate and automatically hop `PI X / PI Y` to the nearest fresh neighboring point
      with similar reference intensity, respecting `avoid_distance_um`, `max_hop_radius_um`, and `intensity_tolerance`).
    - Upgraded 2D `register()` to a two-stage masked + symmetric IRLS Tukey-biweight normalised cross-correlation
      (Stage 1 finds the shift robustly against beam-induced spot perturbations; Stage 2 masks outlier residuals and
      refines the sub-pixel peak and second-peak margin with unbiased masked NCC), eliminating edge-shift bias.
    - Added flux-compensated local intensity change detection (`detect_beam_effect()`, `find_fresh_neighbor()`,
      `find_fresh_neighbor_ref()`) and consecutive-miss warning logging (`>= 3` missed checks).
  - **Perpendicular reference boundary-line tracking (e.g., gold pad edges)** (`position_lock.py`, `ui/imageview.py`,
    `ui/position_lock_dialog.py`):
    - Added arbitrary-angle line drawing (`"free_line"`) and persistent overlay line rendering (`set_overlay_lines()`)
      in `ui/imageview.py` so users can drag 2+ short strokes across reference feature edges on the reference SPEM.
    - Strictly enforces at least one pair of nearly perpendicular edges (`60-120 deg`, Jacobian condition number
      `<= 3.5`) to rule out 1D-edge / parallel-strip ambiguity; user strokes specify position and direction only and
      are automatically extended to cover `+-max_drift_um` (and auto-rotated `90 deg` if traced along an edge).
    - Solves 2D drift via weighted least squares with 1-step Huber reweighting and multi-line residual consistency
      gating (`<= 1.0 um`), achieving fast checks (~7 s for 2 edges) with zero extra beam dose on the sample spot.
  - **UI enabled & visually separated from M1A** (`config/acquisition.json`, `ui/acquisition.py`,
    `ui/position_lock_dialog.py`):
    - Enabled `position_lock.drift.offered = true` by default (long-scan prompt now offers both M1A and Drift).
    - Grouped `Keep sample point (drift)` and `Reference SPEM ...` inside a distinct bordered container (`drift_group`)
      with a vertical divider separating them from `Keep intensity (M1A)` in the Data acquisition *During scans* bar.
    - Rebuilt `DriftReferenceDialog` as a spacious two-column dialog (`1080x740`, equal-aspect SPEM view) with point/line
      toolbar, three mutually exclusive beam-effect tick boxes, and live auto-sized scan-line overlays on verification.
  - **Documentation & tests**:
    - Added an illustrated step-by-step user walkthrough with real UI screenshots (`19_drift_bar_states.png`,
      `20_drift_dialog_setup.png`, `21_drift_modes_guide.png`, refreshed `17_data_acquisition.png` and
      `20_acquisition.png`) to `docs/beamtime_assistant/USER_GUIDE.md` (section 8b).
    - Updated `programs/python_control/README.md`, `HANDOFF.md`, and `docs/technical/tools/content_ui.py` (rebuilt
      `docs/technical/ANTARES-srv_Technical_2_User_Interface_EN.pdf`).
    - Expanded `programs/python_control/tests/test_position_lock.py` covering beam-effect registration, multi-hop damage
      avoidance, perpendicular gold-pad boundary lines, UI grouping, and long-scan prompt behavior.

## 2026-12-18

- **SPEM page: replace Time budget with live Estimated time (based on srv12 `scan_timing` results)**:
  - `programs/python_control/config/acquisition.json` & `acquisition/time_budget.py`: remove `"spem:fine"` from
    `time_budget.open` (Time budget + Fit stays on Map/Cut only); add `rough_line_s: 25.0` (S-T move + DISABLE wait
    per line) and update `overhead_s` (`spem:fine: 0.25`, `spem:rough: 0.4`) from the three srv12 motors-only
    `scan_timing` runs (step 0.2 / 0.1 / 0.05 mm: rough SPEM 34.8 / 12.6 / 26.5 s per S-T line, S-Z 0.36 s/pt;
    PI SPEM 0.20-0.22 s/pt, 0 s DISABLE).
  - `programs/python_control/ui/scan_page.py`: replace the Time budget row on the SPEM page with a read-only live
    **Estimated time** card showing total scan duration including S-T line moves + DISABLE waits (with a hint to
    increase S-T step to shorten) or PI moves and readout; update `tests/test_time_budget.py`.
- **Fix `PowerPMACAxis` transient `MOVING`-state write failure during rough scans**:
  - `programs/python_control/acquisition/engine.py`: wait for `moving_states` to clear in `ScanContext._ready()` and
    retry in `_write_when_enabled()` when `PowerPMACAxis::write_position` refuses a write with
    `Axis position is not writable in MOVING state!` (observed twice during the srv12 0.05 mm rough SPEM timing test
    after S-T transitioned out of `DISABLE`).
- **`scan_timing_check` motors-only mode (analyser under maintenance)**:
  - `tools/scan_timing_check.py`: add `--motors-only` (skips analyser Fixed / Swept parts 1-2, sets
    `config["analyser"]["type"] = "simulated"` so `i12-m-cx1/ex/mbs` is never contacted, and redirects
    `scan_timing.file` to a temporary file so `~/.antares_supervision/scan_timing.jsonl` is not polluted by
    simulated-analyser runs while still printing all motor/DISABLE timing summaries).
  - `tools/test_scan_timing.sh`: default to `motors` (`--motors-only`) in both non-interactive runs and the zenity
    dialog, keeping `all` and `analyser` selectable for when the analyser returns from maintenance.
  - `programs/python_control/acquisition/preflight.py`: return `(None, None)` immediately in `detector_now()` when
    `analyser.type == "simulated"` so preflight never attempts Tango reads against an offline analyser.
- **S-T motor `DISABLE` server test completed (srv12, 2026-12-18) and archived**:
  - `tools/test_motor_disable.sh` and `tools/motor_disable_check.py` moved to `tools/archive/` (updated `REPO` and
    script paths, `tools/archive/README.md`, `tests/test_srv12.py`, `HANDOFF.md`).
  - srv12 report (`motor_disable_srv12_2026-12-18_131647.txt`): `PowerPMAC` `Motor[10]` reports `I2tSet = I2tTrip =
    I2tFault = 0` (not I2t thermal protection); S-T enters `DISABLE` after every single move (24/24 passes for 0.2 /
    0.1 / 0.05 mm steps, and after 1 step even with 5 s rests). Negative side: 12.30 s/mm, mean DISABLE 20 s; positive
    side: 24.21 s/mm, mean DISABLE 29 s (5.1-78.7 s).
- **Merge `test` into `main`**: verified on srv12 (`test_motor_disable.sh` passed cleanly); merged `test` branch
  updates into `main`.

## 2026-12-17

- **Hardware-policy fixes (H3, H8) and obsolete test script cleanup on `test` branch**:
  - `beamtime_assistant` (H3): restrict photon-energy changes (`do_set_photon_energy`, `do_hv_cuts`,
    `do_photon_energy_scan`) to Capillary and Macro mirror (`no_optic`) configurations and refuse Zone Plate (`ZP S`)
    in `loop/experiment.py`; validate Capillary refocus moves through `safety.plan_move()` and wait for the photon
    energy device to reach its target (`_wait_hv()`) before returning while still refocusing optics in parallel with
    the slow HU256 ramp.
  - `python_control` (H8): separate transient communication retry budget (`transient_retries`) from motor `DISABLE`
    retries in `ScanContext._write_when_enabled()`, and stop the active scan in `ScanManager._keep_lock()` only when
    another token holds the scan lock for 3 consecutive beats (tolerating transient NFS glitches) (`acquisition/engine.py`).
  - `tools/archive/` & `tests/`: remove 20 obsolete one-off diagnostic scripts whose issues are permanently resolved
    (plus 3 matching unit test files) while retaining the 3 active waiting server tests in `tools/` and 6 reusable
    diagnostic scripts in `tools/archive/`; update `tools/archive/README.md` and `tests/test_srv12.py`.
- **Hardware-policy fixes (H1, H7) on `test` branch**:
  - `beamtime_assistant` (H1): never auto-restore motors after a `stopped` or `failed` scan (`loop/experiment.py`);
    motors remain in place for manual adjustment. On normal `finished` scans, route restore moves through
    `safety.plan_move()` for safe anti-collision ordering.
  - `python_control` (H7): enforce strict manual-over-automatic priority in `BeamWatch` (`acquisition/beam_watch.py`)
    and `ScanManager` (`acquisition/engine.py`): guard `phase` and `_lost_at` under locks, yield immediately on manual
    Resume or STOP, and skip redundant `VS.10` Open commands when the shutter was already opened by hand.
- **Performance optimizations (Category 4) and local-LLM automation features (Category 5) on `test` branch**:
  - `python_control`: deduplicate failed-device emits in `Poller._loop()` (`poller.py`) and cache steady-state
    `proxy.status()` for 10 s (`backend_tango.py`); reuse a persistent folder-probe worker thread and support
    configurable `nexus_file.compression_level` (`nexus_file.py`); throttle dry-run status emits to 10 Hz (`engine.py`);
    align `check.sh` access-switch message with `run.sh`; add `get_beamline_snapshot` and read-only `dry_run_write`
    tools (`api/service.py`, `mcp_server/server.py`, `mcp_server/API.md`); add 3-tier `policy_tier()` (`auto` /
    `approve` / `blocked`) to `mcp_server/local_chat.py`.
  - `beamtime_assistant`: move `MonitorWindow._refresh_status()` and `GotoPanel.refresh()` Tango reads off the Qt GUI
    thread (`ui/monitor.py`, `ui/move_measure.py`); guard `ProjectFiles._ask()` against re-entrancy (`viewer_side.py`);
    speed up `DataFolder.guess_kind()` with 4 KB head read (`data/folder.py`); add `acquisition_scans(scan=...)`
    filter, `wait_acquisition_scan`, `inspect_nexus_file`, `save_position_bookmark`, `list_position_bookmarks`, and
    envelope warnings in `propose_acquisition_scan` (`ui/acquisition_host.py`, `agent/tools.py`, `agent/API.md`);
    implement `image_max_px` PNG downscaling and `figure_path` auto-attachment (`agent/runner.py`); add atomic
    `save_checkpoint` / `load_checkpoint` and position bookmarks (`loop/experiment.py`).
- **Safety gate, concurrency, and lifecycle fixes (M1-M12) on `test` branch**:
  - `python_control`: fail-closed anti-collision preflight when required stage/optic axes are unreadable (`preflight.py`);
    unconditional cross-process `scan_lock.request_stop()` on `STOP ALL MOTORS` (`emergency.py`); lock `_configs` and
    `_commands` caches (`backend_tango.py`); atomic busy-check + thread launch in `SequenceRunner` (`motion.py`,
    `presets.py`, `homing.py`) and cache locking in `mbs_tcp.py`; marshal `save_panel_pdf()` onto the Qt main thread
    (`api/service.py`); instance-level `results_dir` in `ScanManager` (`engine.py`); proxy reuse, send-failure state
    rollback, atomic temp files, and cross-host single-instance lock in `alarm_notifier.py`.
  - `beamtime_assistant`: fail-closed `safety.plan_move()` on unreadable `sn`/`optic` and `collision_check` exceptions
    plus `None`-safe `MovePlan.describe()` (`control/safety.py`); allow coarse SPEM in macro-mirror mode
    (`loop/experiment.py`); pre/post-confirmation re-validation in `MoveMeasure.move()` and stop on `MainPanel.shutdown()`
    (`ui/move_measure.py`, `ui/main_panel.py`); serialize acting MCP calls (`ui/agent_service.py`) and lock
    `ProposalQueue` (`loop/proposals.py`); preserve live ARPES viewer bridge config and clean up fetched Ruche cache on
    `SIGTERM` (`ui/viewer_link.py`, `viewer_side.py`); unregister listeners and stop timers in `MonitorWindow` and
    `PositionsWindow` (`ui/monitor.py`, `ui/chamber.py`); stop clobbering global `engine.RESULTS` and `gateway.ROOT`
    (`control/beamline.py`, `ui/chamber.py`).
- **Pure-software bug fixes and small-LLM hardening on `test` branch** (no hardware-motion or analyser timing changes):
  - `python_control`: explicit unit conversion (`um`/`µm` <-> `mm`) and photon-energy number anchoring in
    `mcp_server/intent.py`; reject `NaN`/`Inf` in `config/motor_limits.py`; add hostname verification to
    `api/bridge.py` + `mcp_server/server.py` (prevents cross-host PID collisions on shared NFS); require agent control
    for `scan_control("resume")` and protect `config/`/dotfiles in `scan_list_file()` (`api/service.py`); validate
    HTTP POST body size and dict type (`api/http_server.py`); atomic host+pid temp files and lock fixes in
    `interlock.py`, `scan_lock.py`, `motor_limits.py`, `poller.py`, `engine.py`, `nexus_file.py`, `storage.py`,
    `preflight.py`, `backend_tango.py`, `emergency.py`; add message/char history trimming to `mcp_server/local_chat.py`.
  - `beamtime_assistant`: increase `opencode.json` MCP timeout from 30 s to 600 s (`ui/assistant_prompt.py`); skip
    Tango motor reads for read-only MCP tools and fix locking/Markdown escaping in `ui/agent_service.py`; guard
    malformed `tool_calls`, stop-after-pause, and char-budget trimming in `agent/runner.py`; fix ternary precedence and
    HTML escaping in `ui/assistant_window.py`, `viewer_side.py`, and non-dict response handling in `ui/workbench_link.py`.
- **Upstream sync on `test` branch (ANTARES-stage-alignment `f68dc41`, ARPES-viewer `v1.5.0` `9d0f8e2`).**
  - `ANTARES-stage-alignment` (`f68dc41`, was `6fe7fd1`): riser corner detection, device matching homography, and GJK
    collision solver optimizations synced into `beamtime_assistant/_vendor/quickalignment/` and
    `python_control/stage_model/collision.py`.
  - `ARPES-viewer` (`v1.5.0` branch `9d0f8e2`, was `v1.4.3`): synced into `beamtime_assistant/_apps/arpes_viewer/`
    (including new modularized UI/viewer modules, MBS A-1 deflector k-conversion, CODATA 2018 constants, curated
    scientific colormaps, and physics/performance fixes), `beamtime_assistant/_vendor/arpes_viewer/`, and
    `python_control/ui/arpes_colormaps.py`.
  - Verified with `beamtime_assistant` `test_vendor.py`, `test_ui_apps.py`, `test_single_viewer.py` and
    `python_control` `test_viewer.py` (41/41), `test_acquisition_modes.py` (143/143).
- **QuickAlignment copied again (ANTARES-stage-alignment 6fe7fd1, was c3d9382 of 2026-12-10)** so that the sample
  configurations made in QuickAlignment carry their photos to the servers. A session file now lists its plate and
  device photos by path relative to the file (`<name>_photos/` next to it, sha256, registration) and keeps the plate
  photo resampled on the riser inside it; the Assistant's `load_session` (stage/service.py, through the copied agent
  API) registers the plate photo again, or uses the riser photo of the file when the folder is not there. The
  QuickAlignment windows the Assistant embeds show that photo on the riser in Stage & Optics (tick box "Plate photo on
  the riser", off by default). Sessions without photos load and save as before. The copy is complete (owner): the
  riser finder of the photo window (`ui/riser_finder.py`, `alignment/riser_edges.py`, new upstream) is added to
  `devtools/sync_upstream.py`; without it the photo window failed when its riser finder was used. Python Control's `stage_model/` copied from the
  same commit (`schematic.py`: the photo on the riser; `geometry.py`). Tests: beamtime_assistant `test_vendor.py`,
  `test_ui_apps.py`; python_control `test_acquisition_modes.py`.
- **Tests after a copy of QuickAlignment** (owner: the full suites took too long). CLAUDE.md (and the Assistant's)
  now names the only tests to run after such a copy: beamtime_assistant `test_vendor.py` + `test_ui_apps.py` (about
  1.5 min) and python_control `test_acquisition_modes.py` when `stage_model/` changed (about 1.5 min). New check in
  `test_vendor.py`: every module the copied QuickAlignment files import, also inside functions, was copied (it runs
  without the upstream checkout, unlike the comparison with upstream, which is skipped then).
- **Owner's checks and decisions** (HANDOFF updated): Go To Remove Sample worked; a Focus scan with PI X / PI Y as
  the fast axis works; ARPES viewer reaches the project folder; Print / PDF prints correctly now.
- **No hand moves of the main chamber motors during a scan** (owner). `acquisition/scan_guard.py`, devices in
  `config/acquisition.json` `scan_guard` (sample stage, piezo, ZP, OSA, capillary, pinhole): while a scan runs in this
  program or in any other Data acquisition program (the scan lock of srv11 / srv12 / the Assistant), a write or a
  command to them from a panel (`Scope`), a one-key position, a homing, the API / MCP or the Beamtime Assistant's
  moves (Go to position, the agent) is refused before anything is sent, with the scan named; STOP / Abort always
  pass. Tests in `tests/test_goto_and_lock.py` (10 new checks).
- **The Beamtime Assistant's AI can use Data acquisition** (owner). Three agent tools: `acquisition_scans` (the scans
  of the non-staff cards, their fields and the parameters last used in their windows), `acquisition_state`,
  `propose_acquisition_scan` (checked as Data acquisition checks a start, then ALWAYS waits for the person's approval
  in the agent window, also at L2; approved, it runs in the Data acquisition of the main panel - its window, the Data
  viewer, the Data storage). The agent's STOP stops it. Workflow text and `agent/API.md` updated; tests
  `tests/test_agent_data_acquisition.py` (twin).

- **Changes without AI help made easier** (owner asked for the two changes proposed while writing the technical
  document's Part 2). (1) The cards of Data acquisition - which, order, title / text, staff only, analyser
  measurement - and the sections of its list on the left are now in `config/acquisition_window.json`
  (`config/acquisition_window.py`) instead of lists in `ui/acquisition.py`; the window is unchanged. A card naming
  an unknown scan is left out (log); a broken file gives the usual cards and the status bar says why. While a scan
  runs, its own card stays open for every scan with a card (the Beamline scan was missing from the old list). (2)
  `add_devices` in `config/tango_corrections.json` adds a Tango device that is not in `data/interface.json` (new
  hardware), usually `like` a device of the same kind, so the extracted file is never edited. New tests
  `tests/test_acquisition_window.py` (15 checks) and `tests/test_tango_corrections.py` (11); Parts 1 and 2 of the
  technical document updated.

- **Technical document split into three documents** (owner: the single document was largely out of date and every
  change meant updating a long document). `docs/technical/` now has Part 1 *Architecture and hardware maintenance*
  (stable: UI -> Python -> Gateway -> PyTango, the scan engine underneath, data, safety, deployment, and a new
  chapter on what to edit when the hardware changes - a motor replaced with the same or a new Tango name, a new
  scan axis, detector or device), Part 2 *User interface and functions* (changes often; written for changes
  without AI help: what can be changed where, `config/layout.json` keys and recipes, the Data acquisition cards,
  scan forms built from their fields, the modules of a scan (generic Plan), a worked example of a new scan - run
  in simulation while writing it -, the Data viewer, the Beamtime Assistant's windows, the catalogue of today's
  functions, the checklist after a change) and Part 3 *AI assistant and agent interfaces* (what exists, safety,
  configuration, what SOLEIL must allow, the steps to open it). Volatile facts (test counts, dates of features) left
  out of Part 1. `python build_pdf.py` builds the three (`architecture | ui | ai` for one); index in
  `docs/technical/README.md`; the former single document and the unmaintained French text moved to
  `docs/technical/archive/`. CLAUDE.md files and READMEs point to the three parts.

- **Drift correction hidden** (owner: too many cases not covered yet, e.g. beam damage that changes the SPEM
  itself, so a comparison with the reference could "find" a drift that is not one). New switch
  `position_lock.drift.offered` (false): the Data acquisition window no longer shows *Keep sample point (drift)*
  nor its *Reference ...* button, the long-scan question offers only the M1A correction (and is not asked when M1A
  is already ticked), and the scans never use a drift setting. The code and its test are kept (the test turns the
  switch on); user guide, README, technical document and HANDOFF updated.

## 2026-12-16

- **Documentation brought up to date**: the user guide (`docs/beamtime_assistant/USER_GUIDE.md`: the SPEM's time
  budget, the viewer's click = cursor, *Focus line* and *Next region (box)* with *Send parameters to scan*, the
  recommended focus and *Refine*, Map/Cut's *Add current position* / *Add viewer cursor* and its budget, Data
  acquisition's *Current optics* and *During scans*, the long-scan question, the Photon Energy window, the
  polarisation list), Python Control's and the guide's screenshots (taken again), the technical document.
- **Scan timing records only from the real Tango backend** (found while taking the screenshots: a test's fake Tango
  backend, named "tango-test", had written 21 records to the home folder; some tests even call theirs "tango"):
  `scan_timing.real_beamline` checks the backend class itself (also behind the direct mode's router). If the tests
  were run on srv11 / srv12 after today's updates, `~/.antares_supervision/scan_timing.jsonl` may hold such records:
  their "backend" field is not "tango" - remove those lines.
- **Data viewer: drawing only with its own buttons** (owner: the box and the cursor should not conflict; no hidden
  menus). Before, a press always moved the cursor, also when it started a box. Now a click on the image is only the
  cursor; "Next region (box)" (SPEM and Focus images: the next scan of the same kind - SPEM ranges, or the Focus
  scan's optic range and the range across the beam) and "Focus line" (SPEM images: a line between two points,
  forced horizontal or vertical; that axis is the Focus scan's fast axis from the first point to the second, the
  other piezo axis fixed at the line) arm a drawing tool (the button then reads "Cancel"); once drawn it reads "Send
  parameters to scan", which fills that window in Data acquisition and shows it. A new scan drops a tool left armed.
  A Focus scan is drawn with its optic (ZP S / CAP S) vertical (owner). Checked with real mouse events: the values
  sent are the motors' (a swapped Focus image, PI X drawn reversed), and scans stopped part-way give no error
  (`test_scan_inputs.py`).
- **Data acquisition aligned with the owner's review of the screenshots.** "Setup" replaced by **Current optics**, the
  Beamtime Assistant's own choice (Zone plate + OSA / Capillary / Macro mirror, one setting for every program; it sets
  the scan setup as the Assistant does; changed there, it changes the Assistant's card through `ctx.optic_host`); the
  test setup without beam stays a start option (`--setup`). The scan windows have no Save / Load parameters any more;
  Map/Cut's buttons are "Add current position" and "Add viewer cursor"; the SPEM has no "Around now" buttons (its
  ranges still start around the positions when it opens). The Map/Cut time budget reads the Analyser Setting as it is
  (no DeflX question; a hint "Set the Analyser Setting first" beside Fit; a region without DeflX is said). The
  polarisation list starts with the one read from the undulator now ("LH (now)": no change), not "(unchanged)", and
  HU60's TILT0 (listed in its ATK panel) is not offered any more.
- **"During scans": the three check boxes on one line, short names** (owner: too long, ugly): "Restart after beam
  loss", "Keep intensity (M1A)", "Keep sample point (drift)", "Reference ..." beside Setup; the full titles and the
  explanations in their tooltips; the notes (beam loss on, the drift reference) on a line below only when set.
- **Time budget row compact, in minutes** (owner): a number box "60 min" (whole minutes, numbers only), the choice
  "Nb scans" / "Points" (explained in its tooltip), the button "Fit"; the result on a line below. Photon Energy: the
  two boxes renamed "Window follows hv" / "Gold E_F calibration" (the explanations in their tooltips): the long
  labels made the row wider than the window.
- **Time budget and timing records narrowed to Map/Cut and the SPEM** (owner: Focus and the Motor scans are the
  staff's, no estimate; photon-energy scans have no reliable time - HU60's grating does not turn linearly, HU256
  neither). Their budget code and per-point defaults are removed (`time_budget.SCANS`); records only for
  `scan_timing.scans` (Map/Cut, SPEM). What remains to learn is S-T's DISABLE during rough SPEMs (S-Z moves fast and
  never disables).
- **The two server tests measure S-T where it is used** (owner: its usual range -5 .. +5, steps 0.2 / 0.1 / 0.05 mm,
  several smaller windows averaged; "S-T seems slower on the negative side"): `test_motor_disable.sh` moves S-T in
  1 mm windows at -4, -2, +2, +4 with steps of 0.2, 0.1 and 0.05 mm, one pass up and one down each (a pass ends at its
  first DISABLE), then steps with 5 s rests at -4 and +4; it gives per window the time per step up / down, mm/s,
  DISABLE count, steps before and duration, and the negative side against the positive. `test_scan_timing.sh` makes
  small rough SPEMs (1 mm of S-T at the step chosen, 3 S-Z points) at the same windows, two each, instead of the
  Motor scans of S-T / S-Z.
- **Swept mode timed as a sweep** (owner: "Swept is not like Fixed"). A Swept region lasts energy steps x step time
  x Nb scans, steps = |High - Low| / Step + 1 (one sweep = steps x dwell, as the usual hemispherical analysers;
  checked online: no MBS document gives the exact number of steps, NSLS2's A1Soft-IOC lists TotSteps as unknown);
  before, every region was timed as Fixed (step time x Nb scans). `generic.region_seconds`, used by every estimate,
  the time budget, the timing records (also `swept_measure_s`) and the scan log's comparison; on the real analyser
  the expected time of a sweep uses its own TotSteps (new read-back `tot_steps`).
- **Two server tests, no beam needed** (owner: "measure it"): `tools/test_scan_timing.sh` - the analyser in Fixed,
  in Swept with three regions (does the sweep add steps: TotSteps, a fit time = a x steps + b), Motor scans of S-T /
  S-Z, a rough and a PI SPEM (moves, DISABLE waits); every motor goes back. `tools/test_motor_disable.sh` - why a
  PowerPMAC axis goes DISABLE: its settings (GetAdvancedAxisParams), its motor's PowerPMAC variables (queries only:
  I2t, amplifier, brake), and three patterns of moves (tiny moves one after the other, one longer move, tiny moves
  with 5 s rests) with every change of state timed: an I2t (heat) protection, a rule per move or a duty cycle look
  different. From the Tango library: the sample axes are PowerPMACAxis with EnableDutyCycle false (the two composed
  axes have it true). `tests/test_srv12.py` follows the current tests in `tools/` (it still expected none: failing
  on main since the M1A test was added, fixed here).
- **Time budget: a scan set by the time it may take** (owner: "the user often knows only how long a scan may last").
  A row "Time budget" under Start in Map/Cut and the SPEM: the time in minutes, then "Fit"
  sets the number of frames (Nb scans = NoScans; the step time = Frames, e.g. 100 ms, is never changed: a cut lasts
  Frames x NoScans, ACQUISITION_MODES.md), or for a SPEM the number of points (its steps, ranges kept). Map/Cut asks
  the DeflX range and step of every region first and keeps them as given. Estimate: measuring time + points x the time
  per point of the moves and readout (learned from the records, 3 finished runs of the same scan, else a default);
  the line under Start shows it too. OPEN only for Map/Cut and the PI (fine) SPEM (`time_budget.open`); the rough
  SPEM is refused with the reason; the other scans have the code but no row (their rough motors wait: learned first).
  `acquisition/time_budget.py`.
- **Scan timing records** (owner: learn the conversion for the scans moving the rough motors). Every real scan step
  adds a line to `~/.antares_supervision/scan_timing.jsonl` (the shared home of srv11 / srv12; not in simulation):
  the start written in the NeXus file name, the end when the file is closed, the real running time, the pure
  measuring time (step time x Nb scans of every analyser point), each rough axis's distance and move time, DeflX /
  piezo moves, the DISABLE and OFF waits. `python -m acquisition.scan_timing` prints the per-point times and the
  conversion fitted for the rough scans (wall = a measuring + b points + c per unit of each axis + d waits + e); open
  more scans in `time_budget.open` once it predicts well. `acquisition/scan_timing.py`; test `test_time_budget.py`
  (25 checks).
- **Focus: the recommendation to 0.01, and "Refine around the focus"** (owner: the optic's precision is 0.01). The
  recommended ZP S / CAP S is rounded to `focus_precision` (0.01; "Go to" moves there). When the scan's optic step
  is coarser, the Data viewer offers "Refine around the focus": the Focus window is filled with +-2 of those steps
  around it at a fifth of the step (at least 0.01); nothing moves. Not offered when the best is at an end of the
  range (extend it instead). `test_focus_finder.py` (17 checks).
- **Beamline Alignment: M1A now +-500, 50 steps** (owner). When the window opens, M1A from / to are set around M1A
  read then (`scan_half_range.M1A` 500; the field "from_monitor" was never read by the windows: M1A from had to be
  typed); a button "M1A scan: around M1A now" does it again; Nb steps 50 by default. `test_scan_inputs.py`.
- **Photon Energy scan: the energy window follows hv** (owner). New box "Energy window follows hv", on by default:
  the regions are set for hv initial and moved at each hv by hv - hv initial (before: the same kinetic energies at
  every hv, so the Fermi edge walked out of a narrow window); off: as before. Box "Use the gold Fermi-edge
  calibration": the window moves by E_F(hv) - E_F(hv initial) from `photon_energy_calibration.points` (hv, kinetic
  energy of the gold Fermi edge), so the Fermi edge stays at the same place on the analyser's energy axis; refused at
  Start while not measured. Data format: each frame `Phd_xxxx/MBS_0_0` adds `Energy_shift_eV` and, with the
  calibration, `Fermi_level_KE`; nothing else changes, old readers read the new files. ARPES viewer (upstream
  556fde3, copied with `devtools/sync_upstream.py`): when every frame has `Fermi_level_KE` the frames are referred
  to it (no assumed work function); files without it, all the older ones, are read exactly as before. Its windows
  that now move with hv are stacked without resampling. Python Control's Data viewer: "E kinetic - hv" becomes
  E - E_F with the calibration.
- **Scan ranges drawn on the Data viewer's SPEM image** (owner). A drag on the SPEM image (a click stays a click)
  opens a menu: a SPEM of the same type over the rectangle, or a Focus scan along its longer side (fast axis and
  range; the other piezo axis fixed at its middle); the choice fills that window in Data acquisition ("range:"
  message, as "Go to"); nothing moves, nothing starts. `ImageView.drag_enabled` / `dragged`.
- **Polarisation chosen from a list** ("Add photon energy / polarisation..."): the polarisations of the undulator in
  use; those without flux at the energy typed are greyed out (`polarisation.energy_ranges`). Test of the three:
  `test_scan_inputs.py` (18 checks).
- **Focus scan: the recommended focus** (owner: "the eye cannot always tell the best focus from the colour map").
  `acquisition/focus_finder.py`: each optic step's profile across the beam is fitted around its steepest point (an
  edge: error function; a small feature: Gaussian) and gives the spot's FWHM (between the Y steps, brightness not
  counted; rows lost in the noise left out); the beam's width^2 = w0^2 + k (X - X0)^2 is fitted over the rows near the
  smallest width, and X0 is the focus, between the optic steps. The Data viewer does it at the end of a Focus scan
  (and on opening a Focus result, or its button "Find the focus"): the cursor goes to the nearest point at the edge,
  a line under the image gives the focus and the widths (all in the log), and "Go to" moves the optic to the fitted
  value. Warnings: the best at an end of the range (extend it), the width hardly changing. Simulated tests (20 noise
  samples): within 0.15 of an optic step with fine Y steps, 0.33 with Y steps coarser than the spot
  (`test_focus_finder.py`, 12 checks).
- **Automatic corrections during long scans** (owner: the mirror M1A heats and the beam moves while M1A reads the
  same; the sample drifts 0..10 um in hours). Two check boxes of the Data acquisition window, under "Restart the scan
  after a beam loss", OFF at every start; the Start of a scan measuring longer than 4 h asks about them
  (`acquisition/position_lock.py`, `ui/position_lock_dialog.py`, config `position_lock`).
  *Keep the beam intensity constant (M1A correction from the photodiode)*: diode C05 / ring current read every 5 min;
  beyond 5 % (up or down) M1A is moved to where the diode gives the reference again (constant, not maximum); one
  correction moves M1A by at most 300 UU (owner), at most 1000 UU from the M1A of the start.
  *Keep the beam on the same sample point (drift correction with a reference SPEM)*: the user chooses a fine SPEM with
  contrast and clicks the point; the program finds the smallest check area that still sees a 10 um drift (tested on
  that image; refused with the reason when the contrast is too weak); small SPEMs every 10 min, compared by
  normalised cross-correlation, move PI X / PI Y when the shift is reliable. Both act between two points, after the
  point is saved (`generic._Runner.between_points`; between lines when the ScanServer makes them), and each correction
  is noted with the two points it falls between: log, next point's record, NeXus attributes `corrections` /
  `corrections_text`, result .json. Not verified on the beamline. Test: `test_position_lock.py` (43 checks).
  **No beam, nothing moves** (owner: at a beam loss the diode falls at once; also when "Restart the scan after a beam
  loss" is not ticked): before every check the front end is read here (state OPEN, ring current above 200 mA); no
  beam: no check, no reference, nothing moved (said once), and 5 min after the beam is back before the next M1A check
  (the mirror heats again); a diode fall of more than 50 % at once is not corrected; the beam lost during the short
  M1A scan: M1A back where it was. Server test `tools/test_m1a_lock.sh` (moves M1A: reference, an offset that
  imitates the heated mirror, the correction, M1A put back; without beam it checks that nothing moves).
- **Map/Cut: a sample position from the Data viewer's cursor** (owner). The Data viewer writes the point its cursor is
  on to `scan_results/viewer_cursor.json` (`livedata.write_cursor`, with its pid: a closed viewer's file is not used);
  the button "Add the Data viewer's cursor (SPEM)" next to "Add the current position to the table" adds the row: fine
  SPEM: Rough off, PI X / PI Y of the cursor; rough SPEM: Rough on, S-T / S-Z of the cursor, PI X / PI Y at 150 as the
  rough SPEM puts them; the viewer showing something else than a SPEM, or closed: said, nothing added.
- **Title bar: Print / PDF away from the emergency buttons** (owner: "keep the functional buttons away from STOP, not
  to press them by mistake"; the print button had been put just before STOP ALL MOTORS, unlike the demo). Print / PDF
  and Staff mode are now on the left, by the window's title; the data source and the mode in the middle; STOP ALL
  MOTORS and CLOSE FRONT END alone on the right (`ui/windows.py` Header). The Data viewer's button was already on the
  left (STOP SCAN on another line); the Beamtime Assistant's main panel has no stop button. Test: `test_printing.py`.
- **Print / PDF: the giant header and footer fixed; automatic orientation** (owner: two printed pages, Main Chamber
  Positions and Vacuum, with huge cut-off black letters at the top and bottom; "why not choose the scale or the
  orientation from the content?"). The page is drawn in points on a 1200 dpi printer: the fonts were sized for 1200 dpi
  and then scaled again, about 17 times too large (header, footer and table text; the PDF too; the preview at 96 dpi
  looked right). Fonts are now sized for the device (`_font`). The page keeps its proportions on the printable area
  (`render`). Orientation: Automatic (new default) = where the picture is the largest (without a picture: fewer pages);
  in landscape with readings the picture goes beside or above the tables, whichever is larger. Tests
  (`test_printing.py`, 23 checks): a page drawn for 1200 dpi equals the 96 dpi preview (fails on the old code).
- **Salsa configurations checked** (owner: the Salsa folder of COOX copied to the Test-data repository; only the
  check that Data acquisition reads the right sources is needed now, the rest kept for later):
  `docs/python_control/SALSA_REFERENCE.md`. Every Tango source read by both Salsa and Data acquisition (sample, PI,
  ZP, OSA, pinhole, M1A, mono, beamline energy, both diodes, the MBS image and its axes, DeflX, the CX0 camera of
  the MCP) has the same device and attribute; not seen in Salsa: the capillary motors, slit gaps, grating / mirror Rx,
  exit slit position, M3Z / M4Z. The scans run in the last month (historic.log) all have their Data acquisition scan.
  Kept for later: motor vs diode / Io scans, mono x undulator maps, gas cell, XIA, the MCP ROI counters and parser
  (SigRay vs MCP). No program change.
- **Print / PDF in the programs** (owner, after the demos). Python Control: Print / PDF... (Ctrl+P) in every window's
  title bar (tab layout: the program's, for the page shown or the overview); prints or saves as PDF the picture of the
  page, every value / state / valve it shows (where, unit, colour of its level), its tables and logs; the trend adds
  its curves, a scan page its parameters; the Data viewer has the button too. Beamtime Assistant: the main panel, and
  Targets & positions (QuickAlignment's window: the button is attached from the Assistant, `_vendor/` unchanged).
  A4 pages with a header line, several pages when needed, a dialog (what, printer and / or PDF, orientation, black
  and white, preview). API `POST /api/panels/<id>/pdf`, MCP `save_panel_pdf` (55 tools). `widgets/printing.py`;
  tests: `programs/python_control/tests/test_printing.py`, the Assistant's `test_ui_apps.py`.
- **Printer test done (srv12 15:26; archived):** the test page came out in colour on A4 from `antares-printer1`.
- **Printer test, first run (srv12 15:17): no page printed, because of the test.** CUPS runs with one queue,
  `antares-printer1` (the HP Color LaserJet Enterprise M554 of the beamline, owner; lpd, Generic PostScript driver,
  A4 and colour offered), seen by Qt as well; the PDF test page was written. But there is no system default and this
  account's own default (~/.cups/lpoptions) names `antares-printer1-helium`, which does not exist: the test then
  printed nothing. It now takes the default only if it exists, else the only printer, says so, and shows the queue and
  the last finished jobs after sending. README: where the screenshot tool's own installer is (`install.sh` does
  not install it).
- **Saved trends cleaned up, and the chooser for this program's trend window too** (owner). Removed: the exact
  duplicates (M1 PT100s twice, beamline intensity twice), what cannot be read (the Keithley 2450 trends: no attribute
  read; the manipulator lists: no such devices; the valve list and the Stenope State: states, not numbers), the near
  duplicates and subsets (CX1 thermocouples / pressures, PinXZ, tempHUCH, Test, the UHRx trends: all NaN, FAULT), and
  inside the others the curves of gauges "Not used" or in FAULT (jba.1, jpen.1, jaull.4, cx1 pi.1, mir1-pt100.3,
  tc.4). Left: 6 ATK trends and 9 lists, every curve in the Tango library, named by what they measure (e.g. "CX1
  degas - chamber pressures and sample thermocouples", "M1 cryo-cooler - LN2 vessel level, PT1 PT3 pressures, T5
  T6"). The "what to read?" window now opens before either trend (the ATK Trend on Tango, this program's trend window
  in simulation or as the fallback), Cancel opens nothing.
- **Printer test (`tools/test_printers.sh`, read only).** CUPS (running, server, printers, default), the printers Qt
  sees (the programs' print dialog), a PDF test page; one page on paper only after a Yes. Printing in the programs
  waits for the owner's confirmation of the demos.
- **ANTARES Snip: Print** (owner): Print... (Ctrl+P) puts the capture with its marks on one page, fitted, landscape
  when wide; the dialog's "Print to File" gives a PDF.
- **ANTARES Snip (`programs/snip/`), a standalone screenshot tool** (owner: the servers' tool closes after each
  capture). Double-click `Install_Snip.sh` once for the desktop icon. Region or full screen (with a delay), the
  window stays open; pen, highlighter, rectangle, arrow, text in six colours and four widths, undo / redo; save (PNG,
  JPG), quick save, copy. Not connected to any other program; left alone unless mentioned (CLAUDE.md).
- **PANIC emails: one email per receiver (owner).** The review reached all four, but the "To" field showed only the
  first (PyAlarm's SendMail: `msg['To'] = receivers[0]`; the others got it like a hidden copy). PyAlarm is not
  changed: `runtime/alarms.send` now calls SendMail once per receiver, so each person sees their own address, and the
  text still starts with all of them ("Sent to / Envoye a : %STEPHANE, %PAVEL, %JOSE, %DING"). The notifier and the
  review use it.
- **Trend: what to read is chosen when it opens** (owner: no folder to look for, no config to open step by step).
  The beamline's saved trends (owner's Test-data repository) are in `programs/python_control/config/trends/library/`:
  `atk/` the ATK Trend's own files (Config_Trends: 16, of which 2 saved without curves are not offered) and `lists/`
  the attribute lists of the ATK Tuning panel (ConfigTuning: 15; the `~` editor copies left out). On Tango a window
  (`ui/trend_chooser.py`) lists them with a filter and their curves, marks the curves no longer in the Tango library
  (Keithleys, manipulator motors, valve states...), then starts the ATK Trend with the file (a list becomes an ATK
  file: pressures left in log). This program's trend window gets a "Saved trend" drop-down. API / MCP
  `list_saved_trends`. Tests: `programs/python_control/tests/test_trend_library.py`. The two .gitignore files kept all
  of `config/trends/` out (the trends people save): `config/trends/library/` is delivered now, a test checks it.
- **HEASON anticollision test: written, then removed (owner: not to be dealt with).**
- **Colour email test done (srv12 14:09; archived): srv12 cannot send email.** Its postfix has no relayhost and
  srv12 cannot resolve synchrotron-soleil.fr ("Name service error ... Host not found"): both test emails stayed in
  the queue, none arrived. With the direct SMTP refused earlier ("Relay access denied"), only srv10's PyAlarm can
  send. Decision (owner): the alarms stay with PANIC, plain text with one field per line; colours only if IT one day
  gives srv11 / srv12 a relay. The two queued test emails cannot leave (no DNS); postfix drops them after its
  queue lifetime (5 days by default).
- **reports/ emptied (owner):** the 5 reports of the server tests kept in it (2026-12-07 .. 12-16) were removed (the .txt / .json.gz reports
  of 2026-12-16 had never been committed: .gitignore keeps them out); what they
  showed is in the entries below and in HANDOFF.md. From now on a report is removed once read (reports/README.md).
- **Alarm review sent through PANIC (srv12 13:48, reports `alarm_review*_srv12_2026-12-16_134830`; archived).** It
  reached the four receivers, but in plain text: PyAlarm's SendMail cannot send colours (MIMEText plain). So (owner):
  the plain-text alarm email now puts one field per line with its label first (chamber, device, reading now with
  how far from normal, normal, limits): mail programs show plain text in a proportional font, where columns made of
  spaces never line up. PANIC stays the way the alarms are sent.
- **Colour test, to %DING only (`tools/test_html_mail.sh`, `tools/html_mail_check.py`).** Whether srv12's own mail
  program (sendmail / postfix) can deliver an HTML email: it shows where the program forwards, then, after a Yes,
  sends two coloured test emails to %DING only (sender of the alarm system / of the account), with a TEST banner and
  simulated values, and reads the queue. The notifier gets `send.method "sendmail"` for that case.
- **The ANTARES alarm notifier, NOT started (`runtime/alarm_notifier.py`, `config/alarm_rules.json`).** Owner: a fixed
  format, never the same email again and again; the limits are not decided, so it stays off (`enabled: false`, every
  rule `proposed`; `python -m runtime.alarm_notifier` says so and starts nothing). Seven proposed rules on real devices
  (beamline vacuum, main and preparation chamber vacuum, turbo backing pressure, M1 temperature, LN2 level, chamber
  pumps' states), each with normal / warning / alarm and the readings they come from. One rule = one category: one
  email when an episode starts (3 readings in a row), one if it gets worse, one when back to normal (5 min), a new
  problem within 30 min continues the episode, at most 6 per rule and day, several rules in one email. Format per
  abnormal reading: chamber | device | reading (bold, red / yellow, "x26 the normal") | normal (green); HTML when it
  may be sent as HTML (IT must allow srv11 / srv12), plain text with markers through PyAlarm until then. Tests:
  `programs/python_control/tests/test_alarm_notifier.py` (25 checks).
- **The review email gets three sections and a TEST notice:** the alarms proposed (limits, readings now, questions),
  how often to send (now and proposed), the fixed format with a SIMULATED example (the main chamber gauge at 1.3e-07
  mbar of the 2026-12-07 email) framed as such; the subject and a banner at the top say in English and French that
  it is a test, not a real alarm (owner). The .sh also shows the coloured HTML version of the example.
- **Readable, bilingual alarm messages (`programs/python_control/runtime/alarms.py`, `config/alarm_names.json`).**
  Owner: alarms that a person can read, in English and French, not a row of numbers. The module reads the PANIC
  alarms (formula, receivers, values, Tango units and labels) and writes per alarm: its title, its state, the rule in
  words ("alarm when one of 12 values goes above 1.0e-07 mbar, checked every 10 s"), what is over the limit with a
  readable name ("Penning gauge of the main chamber (CX1)"), what has no value (NaN: cannot raise the alarm), and the
  others summed up; names from `alarm_names.json`, else `interface.json`. Sending goes through PyAlarm's SendMail
  (the only sender the mail server accepts), accents as plain letters (PyAlarm 7 mail is us-ascii).
- **The review of the alarm system, sent through PANIC (`tools/send_alarm_review.sh`, `tools/alarm_review.py`).**
  One double-click: the email (how the alarm emails work, why the same email comes several times and the settings
  proposed, the other findings, the alarms now in the readable form; English then French) is shown, then sent after a
  Yes (default No) to the receivers of BeamLine_Pressure_Control (%STEPHANE, %PAVEL, %JOSE, %DING). Nothing in the
  alarm configuration is changed. French strings in the repository: an exception the owner asked for (CLAUDE.md).
- **Alarm test done (srv12 13:14, `reports/alarms_srv12_2026-12-16_131409.txt`; archived: `tools/archive/test_alarms.sh`).**
  Email A (PyAlarm SendMail on srv10) ARRIVED at %DING: the alarm emails work. Email B (directly from srv12 to the
  same mail server) was refused: `554 5.7.1 Relay access denied`: only srv10 may send through that server, so a
  program on srv11 / srv12 that must send an alert asks PyAlarm (SendMail, `[message, subject, receivers]`), never
  SMTP. Also read: the pressure alarm fired 5 times since 2026-10-30 (last 2026-12-07 13:58); `jaull.4` still NaN;
  the test alarms of ALARM.1 cannot read tango/tangotest/1-3 (stopped on srv5). The report's last line showed the
  receiver's address unmasked (fixed; the stored copy is masked).
- **Alarm test: the test email could not arrive as sent (fixed).** PyAlarm's SendMail takes `[message, subject,
  receivers]` (its description "message,subject,receivers"); the test sent the subject first. And with the smtp
  method PyAlarm 7 answers `FAILED` even when the mail went out and does not count it in SentEmails, so its answer
  proved nothing. The test now sends in PyAlarm's order (A) and, in the same Yes, one email directly from this server
  to the same mail server with the same sender (B): A and B arriving, B only, or neither tells which link fails.
- **Servers survey done (srv12 12:59, `reports/servers_srv12_2026-12-16_125920.txt` + masked JSON; archived:
  `tools/archive/test_servers.sh`, `tools/lib/server_survey.py` for `--show`).** 17 hosts; the alarm servers run on
  srv10 (7 PyAlarm servers, 6 PyAlarm devices found); srv5's TangoTest/1-3 are STOPPED while the test alarms of
  ALARM.1 read tango/tangotest/1-3 (with RethrowAttribute a read error counts as active: why ALARM.1 is in ALARM since
  2026-10-30); stopped servers also on srv5 (Publisher/HU256, HU60, RecipesManager/MBS), srv7 (ControlBox
  BAI.1317-MOS.1/2, Keithley2450/2701, LDS1000) and b1302-pci1h; antares-pc1-3 and b1303-srv2 do not answer; no
  password-free ssh to any other server; srv12 has `mail` / `sendmail`, Jive 7.39.2, Astor 7.5.8, ATK 9.3.31, Pogo,
  PyTango 10.3.2, but neither PANIC nor fandango (no PANIC GUI: alarms are edited in Jive). The TangoRoot jars were
  listed twice (one folder under two names): listed once now. Backup of the alarm configuration kept on srv12
  (`~/.antares_backups/alarm_config_2026-12-16_125936.json`).
- **Server test: the servers and their tools, with a backup (`tools/test_servers.sh`, `tools/server_survey.py`; archived the same day, see above).**
  Owner: check the other servers and the tools there, keep a backup to use later. Read only: every host of the Tango
  database with its device servers and classes, its Starter (running / stopped servers), ping, ssh port; over ssh
  only where no password is needed (BatchMode); this server's tools, Python environments (PyTango, PANIC, taurus...)
  and TangoRoot jars. Backup in `~/.antares_backups/` (private, full): the survey and the whole PANIC alarm
  configuration (to put an alarm back after an edit); a masked copy to upload. Offline: `--show <file> [host]`.
- **Alarm test: why the same email comes several times in a few minutes.** PyAlarm 7 (`process_alarm`) sends ALARM
  once per episode, but with `AlertOnRecovery` a RECOVERED at EVERY return below the limit; with `AlarmThreshold 1`
  (ANTARES, 10 s polls) one reading is enough either way, and `MaxMessagesPerAlarm 0` sets no cap. The test now shows,
  per device, the effective settings (PyAlarm's defaults where unset), what they send, how often each alarm fired,
  and PROPOSES (never writes) `AlarmThreshold 3`, `MaxMessagesPerAlarm 3`, `AutoReset 3600`, `Reminder 0`.
- **Server test: the alarm system (`tools/test_alarms.sh`, `tools/alarm_check.py`).** The alarm emails ("TAG:
  BeamLine_Pressure_Control ... Alarm receivers are: %STEPHANE,%PAVEL,%JOSE,%DING") come from the Tango PANIC
  devices of class PyAlarm (`I12-M/CA/ALARM.*`, servers `PyAlarm/*` on srv10), not from COOX: formulas, receivers
  and settings are properties in the Tango database, the mail goes out by `smtp:<host>:25` (class property
  `MailMethod`). The test reads all of it (addresses masked: public repository), reads every attribute of every
  formula now, and, only after a Yes in its box, sends ONE email to %DING through SendMail of the test device
  ALARM.1 (nothing changed in the alarm configuration). The Tango library of 2026-12-07 already shows: three of the
  six devices have no alarm defined (MAINCHPRESSURE, TEMPCONTROL.1 / .2), `AlertOnRecovery = Thrue` on MAINCHPRESSURE,
  and the gauge `i12-m-cx1/vi/jaull.4` reading NaN (a NaN gauge can never raise the pressure alarm). Tested on a
  fake Tango built from that library (`tests/test_alarm_check.py`).

- **Python Control, agents: a value written through the API or MCP is checked as in the windows.** `write_attribute`
  went straight to the device: no staff motor limits (the panels' fields check them), no axis limits, no
  anti-collision (only scans had it). Now: the staff's motor limits, the limits of a scan axis and, for the axes of
  the stage model (S-T, S-N, S-Z, S-Rn, S-Rz, PI X, PI Y, ZP S, CAP S), the anti-collision model on the positions
  read now (a rotation checked every degree on the way); when the model cannot be used the write is refused too
  (`api/service.py` `motion_checks`).
- **Everything of Data acquisition in the API and MCP** (owner: the AI mode should cover every operation): setup,
  restart after a beam loss, the data connection (connect / folder / disconnect / browse; a proposal's password is
  never sent through an agent, only `com-antares` connects there), the Data format card, scan lists (check, save,
  load), its state. Refused without agent control and while a scan runs (here or in another program), as the
  greyed-out window. The MCP server sends these tools and the scan tools to the running Data acquisition program
  (new `POST /api/tools/<tool>`), so they act on that program and show in its window; 53 tools, 18 act
  (`SETUP_TITLES` moved to `acquisition/engine.py`).
- **Small local models** (owner: understand the person's words, offer the possible readings when not sure):
  `interpret_request` (`mcp_server/intent.py`) turns a request into the call, or into numbered options ("stop" ->
  stop the scan / stop all motors / stop the one-key position; "move S-T by 0.1" -> the absolute target read now, or
  only read); `python -m mcp_server.local_chat` runs a model of a local OpenAI-compatible server (llama.cpp) with two
  tools, and the program asks the person `[y/N]` before every call that acts. Tests: `tests/test_agent_acquisition.py`
  (59 checks, a fake model server). Docs: Python Control README, `mcp_server/README.md`, the technical document.
- **Python Control, tab layout: Trend / Jive / Astor entries stayed blue.** Their entries in the left list open
  another window or program (no page in the list), so they were never unchecked once clicked. They are no longer
  checkable: a click opens the tool and the entry keeps its normal colour (`ui/shell.py` `add_card`; check in
  `tests/test_tab_layout.py`).

## 2026-12-15

**Beamtime Assistant: the AI assistant and the digital twin updated again, still hidden (owner: "update the AI
assistant and the digital twin, keep them hidden, their UI consistent with the other pages").**
- The AI assistant window, the agent's window (approvals) and the twin's window have the look of the main panel and of
  Python Control's pages: its style sheet, page title, white cards, the blue main button (Copy the prompt, Approve,
  Move there), the red STOP (`ui/look.py`); the explanations are tooltips of the card titles, no long texts.
- The agent's moves and scans also wait while ANOTHER Data acquisition program scans (the scan lock shared by srv11
  and srv12, 2026-12-14): before, only a scan of this program held it (`MainPanel.other_scan`, `busy_elsewhere`;
  beamline only, the twin takes no lock). The AI assistant's lines: the project connected, Targets & positions in the
  quick-rotation-only mode, the other program's scan.
- **Python Control, tab layout: a crash found on the way.** Opening Data acquisition from the Assistant crashed Qt
  (segmentation fault): the overview cards are as high as a fraction of their width, so wider cards made a scroll bar
  appear, the page 14 px narrower, the cards shorter, the scroll bar go... (852 <-> 866 px without end). It can happen
  at some window sizes on the servers too. When the width flips between two values a scroll bar apart, the narrower
  layout is kept (`ui/shell.py` `_CardScaler.scale`; check in `tests/test_stability.py`). The user guide's Data
  acquisition screenshots (17, 18) are taken again.
- Still hidden: `ui.ai_assistant` false on the servers, no twin icon. The twin's loop tests were run (owner's
  request): all pass. User guide sections 9-10 and screenshots, twin README, technical document.

**Python Control: stability check (owner: what happens when the communication breaks, whether Python Control and
COOX disturb each other, whether the commands can overload a device, the project's server lost while saving).**
Read through the Tango access, the poller, the scan engine, the analyser (Tango and TCP), the NeXus writer and the
data connection; the weak points found, and what was changed:
- **One failed read ended a scan.** A motor state, a position write or the analyser state that fails with a
  connection error (timeout, server unreachable, not exported) is now tried again for 30 s (`communication.grace_s`,
  `analyser.comm_grace_s`; `acquisition/comm.py`); the scan log says CONTACT LOST / contact back; STOP works meanwhile.
  The analyser image at the end of an acquisition is read again instead of losing the point. Before the first
  acquisition, an analyser program that does not run is still said at once.
- **A motor reading UNKNOWN was taken as "arrived"** (UNKNOWN is not a moving state): the scan then measured at a
  position not reached. UNKNOWN / INIT are now waited for like a lost contact, then the scan stops. The same in the
  one-key positions and the homing (`acquisition/motion.py`): an axis reading UNKNOWN let the NEXT axis of the list
  start (Go To Remove Sample is ordered against collisions); now it waits (`unknown_wait_s`, 30 s), then stops the
  list.
- **A position write that timed out** may have arrived: the motor moving -> it did, not written again; otherwise
  written again (absolute position). **A move still running after `move_timeout_s`**: the axis gets its Stop before
  the scan ends (`motors.stop_on_timeout`), so nothing keeps moving with nobody watching.
- **The project's disk lost during a scan** stopped the scan; a disk that hangs (NFS hard mount) could block the scan
  thread for good (the queue of the writer full, no timeout, STOP not working). Now the folder is checked before
  each point (os.stat in a helper thread, 10 s) and the file goes on in a rescue file on this computer
  (`<name>_rescue.nxs`, `rescue_of`, `rescue_from_point`; `test_data/` on the servers, then `/var/tmp/antares_rescue`);
  the scan finishes and its log names both files. Measured here: h5py lets other threads run during a write but no
  other h5py call, so a disk hanging INSIDE a write cannot be rescued in HDF5: after `stall_s` (60 s) the scan stops
  and the points in memory are saved as `.npy` + `.jsonl` (no h5py).
- **Load on one controller:** the four PREVAC axes and their state composer (one controller, which COOX drives too)
  are read one after the other instead of up to 5 at once (`poll_serial_groups` in settings). The Analyser page's
  Live image (the whole image, about 3 MB, every second) pauses while a scan runs: the scan reads it already.
- PREVAC stopping when Python Control was opened: nothing in Python Control sends a command by itself (every write
  needs Go + Yes; only the STOP buttons send at once, on a click; every command is in the operations log). The
  likely cause is the controller or a COOX sequence reacting to a slow answer while two programs read; not proven.
  The server test `tools/test_stability.sh` (read only) reads the operations logs of the last week, the device
  servers and Tango polling of the PREVAC axes, their reading time with one and five readers, the analyser image
  read time and the mount options of the network disks.
- **Server test result (srv12 15:40, `reports/stability_srv12_2026-12-15_154036.txt`, test archived):** no command
  of Python Control or the Assistant to the preparation chamber in the operations logs (they hold 14-15 Dec only);
  the PREVAC axes are GalilAxis devices of ONE Galil ControlBox (srv7, 10 axes), no Tango polling; a read takes about
  6 ms and five readers at once are no slower, none failed: reading cannot overload that controller, so the stop seen
  once is not explained by Python Control's reads (the cause stays unknown: next time, the axis's Status in ATK).
  Sample stage (PowerPMAC, 18 axes): at most 158 ms with five readers; the analyser image 53-61 ms (timeout 3000 ms):
  wide margins. The srv5 spool and the home folder are NFS HARD mounts (a lost server blocks the calls until it is
  back): the folder check before each point of the NeXus writer is what keeps a scan alive then. Ruche was not
  mounted at that moment (automount); the archived test now reaches inside each share, and masks IP addresses in its
  report (the repository is public).
- Tests: `tests/test_stability.py` (24 checks, simulation: lost motor, UNKNOWN, timeouts, lost analyser, data disk
  lost and hanging, serial groups, Live paused); `tests/test_srv12.py` follows the current server test. Technical
  document: section "Sudden failures during a scan".

## 2026-12-14

**Python Control and Data acquisition: tab layout, as COOX (owner: "too many windows"; on the branch
`claude/laughing-dirac-niwe2e` for the owner's review, not merged).** The main panel and Data acquisition are each ONE
window: the list of pages on the left, the page on the right (`ui/shell.py`, setting `"ui_layout": "tabs"`;
`"windows"` gives the former layout back). The pages are the former windows, embedded (`AppContext.open_window`), so
nothing of the pages changed; a window opened from a page (a vacuum chamber, M1 temperature, a homing procedure, a
trend) is an entry below its page, with x to close it. The overview keeps the beamline map and the cards. Only the page
shown reads: the Scopes of the other pages are paused (`widgets/base.py` `scopes_in`, `set_active`), their Tango
connections dropped after `release_connections_after_s` as for a closed window; a hidden page keeps what was typed.
Data acquisition: the acquisition mode, Setup, beam loss and Data storage above, the scan state and STOP SCAN below,
on every page. The emergency buttons are in the program's title bar, hidden on the pages that move no motor (as
before). Panels started alone (apps folder) stay windows. Measured in simulation before the change: a tab layout
saves no Tango time (the poller reads what is subscribed, whatever the layout) and a few MB only (each panel 2-9 MB).

**Python Control, after the owner's first look at the tab layout (same day, same branch):**
- Fewer long texts on the pages: the explanations that this README or the user guide already give (page subtitles,
  the launcher's text, the Analyser page and Data format notes, the scan descriptions, the help of the scan fields,
  the one-key and homing notes, the beamline map and pressure legends) are now the tooltips of their titles or fields;
  short state warnings stay (not yet run on the beamline, test setup, data not connected).
- The Analyser page opens as a window of its own again, beside the page shown (owner: needed beside a scan).
- Main chamber pre-defined positions: PIX / PIY are no longer shown nor edited; Go To Remove Sample still moves them
  to 150 / 150 um, last, as before (`"hidden": true` per axis in `config/presets.json`).
- Scan pages no wider than they need (at most 1200 px unless a page needs more): Focus about 1150 px.
- "Test run without saving" removed from every scan page (owner: the users make it from the Analyser page).
- Data acquisition opens only as wide as its pages (about 1430 px instead of the whole screen, owner: "blank space at
  the right"); a page that needs more widens the window when shown. Data format opens as a window of its own, as the
  Analyser page (owner); the Data viewer stays a program of its own.
- Overview cards of Data acquisition: one line each (the user guide's table has the rest); shorter descriptions of
  Main Chamber Positions and Homing in `config/layout.json`.

**Python Control, owner's second review (same day); merged into main.**
- Reading speeds (owner: less traffic): the vacuum gauges and pumps of the beamline are read every 10 s, those of the
  main and preparation chambers every 3 s (`poll_slow_period_s`, `poll_chamber_period_s`; `tango_access/poller.py`
  periods per device, `ui/app.py` `slow_devices`); motors and valves stay at 2 s (`poll_period_s`). A slower device is
  read at once when its page opens and after a command. The vacuum page: about 19 values a second instead of 29. (1 s
  for the motors was tried: it would double the reads of their pages and raise the vacuum page to 34 a second.)
- Focus Scan, Scan limits: PI X fixed and PI Y fixed on one row (field option `new_row`).
- The cards of the overviews fill the width, 3 a row: main panel 3 x 2, Data acquisition 3 x 3 (no blank space); the
  main panel's pages fill the window again (only Data acquisition's pages keep their width, its window fits them).
- The left list: one font size larger (10.5 pt), 206 px wide (the main panel window 1900 px); "Prep chamber stage" in
  the list.
- The owner's rule on windows (HANDOFF section 4), README, the file guide, UI_TREE.md (`config/layout.py`
  `tree_text`) and the technical document follow the tab layout and the reading speeds.

**Python Control, owner's third review (same day); merged into main.**
- The motors of Main Chamber Positions (ZP, OSA, capillary, pinhole, sample stage, piezo; 19 devices, not the
  temperatures) are read every second (`poll_fast_period_s`); the poller turns at the shortest period and reads each
  device at its own (`tango_access/poller.py`). That page: about 47 values a second instead of 27.
- Overview cards: no Open button, a click on the card opens it (the hidden button is pressed: the same questions and
  locks); height about a third of the width (owner: "too narrow"), larger title and text.

**Data acquisition: what a scan locks (owner, same day); merged into main.**
- Data format is locked during a scan (entry, card, its window's inputs): the file cannot change while measuring.
- Data storage: the project, password, Connect, Disconnect and the folder of the new files are greyed out during a
  scan, and the Assistant's "Change folder / prefix…" with them (`DataConnectionCard.lock_also`); before, they only
  refused with a message.
- A drop-down of the analyser settings could still be turned with the wheel during a scan: a page enables some inputs
  again (e.g. the cells of the regions table by mode) and the lock greys them out again only every 0.3 s. Every
  locked input now also swallows the mouse, wheel and key events while the lock is on (`ui/scan_input_lock.py`).
- A scan on the other server (or in the Assistant), seen through the shared scan lock, locks this program the same
  way as its own scan (inputs, Data format, data connection; STOP SCAN stays and stops it).

**Tab layout: a back button on every page (owner, same day; merged into main).** A standard push button at the top
right of every page: "Back" to the overview; on a page opened from another page "<- <that page>" (e.g. "<- Vacuum" on
a vacuum chamber page). Owner: a person who does not know the list on the left would close the page to go back. The
entry of the page shown no longer carries the dot of the open pages (it was cut off in bold).
Then (owner: "too small, too close to the emergency stop"): the button is larger (120 x 34 px, 10.5 pt, bold) and the
title bar of a page starts 12 px lower, away from the emergency buttons of the program's title bar.

**Beamtime Assistant: Targets & positions with the optic of Current optics, and the plate asked (owner's bug report).**
Zone plate + OSA chosen in Current optics, Targets & positions opened at once (no sample configuration) showed the
capillary's configuration: the Assistant starts its stage session with the optic of its settings (default capillary)
and the main panel did not start it again when the global optic was another one. Now it does
(`ui/main_panel.py`), and the window takes the newest configuration of the optic in use if the session's is of the
other optic (`ui/targets.py` `record_for`). Without a sample configuration the plate mounted is asked first, as
QuickAlignment does at its start (`MainPanel.ask_quick_plate`); test `test_targets_and_positions_follow_the_global_
optic_and_ask_the_plate`.

**ARPES viewer in the Assistant, a proposal connected: Folder... and Quick add show the project on Ruche (owner:
"Change folder points to this computer; not a real file explorer, a path display").** Both open the project window:
a path line with every folder of the project (6 levels, typed text filters them), the subfolders of the folder chosen
and its files that ARPES viewer reads (its loaders' patterns; *Every file* for the others), one folder read at a time
(fast on a large project; before, Quick add listed a folder and all its subfolders and showed only the folders that
held files); it opens again where it was left. com-antares and not connected: ARPES viewer's own windows, as before.
Data connection (`acquisition/ruche_link.py`): the helper's op `here` (one folder, one level), `RucheLink.browse`,
`all_folders`, the ARPES viewer's requests `browse` / `folders` and `ask()` (the whole answer). Tests:
`test_ruche_link.py` (through the proposal's helper), the Assistant's `test_beamline_files.py`.

**HANDOFF.md cleaned (owner: "delete what is solved"):** 788 -> about 150 lines. Kept: the checks still to do on
srv11 / srv12 (grouped by program), the questions not decided, the facts about the servers, maintenance and rules.
Removed: the history of 2026-11-27 .. 12-07 (it is here and in git), the items verified on the beamline (scan
tests of 12-01, Ruche access, ATK Trend, DISABLE waits ...) and the decided ones (data writing not on srv5).

## 2026-12-12

**Python Control: Analyser page, integrated EDC on right-click.** Right-click on the E vs K image of the Analyser page
(Data acquisition) shows the integrated EDC (the image summed over all its angles) instead, and back, as the Data
viewer does for its cut (owner: the right image had no EDC). It follows the live image (`ui/analyser_page.py`).

**Python Control: every window shows all its information when it opens (owner: "some windows must be resized by
hand; the spacing is too loose; some texts do not wrap").** Checked window by window on a 1920x1080 screen:
- Windows open as large as their content asks, within the screen (`BaseWindow.fit_to_page`), instead of fixed sizes
  (scan windows were 1460x900, the launcher 1100x760, the main panel 1400x760), and once more 1.5 s later if the
  first values widened a box (larger only, never after a resize by hand).
- Denser style: smaller paddings of input fields, buttons, tabs, notes, group boxes and table headers; tighter
  margins and spacing of the pages, group boxes, device tables and one-key positions (`widgets/style.py`,
  `ui/pages.py`, `widgets/device_table.py`, `ui/panels.py`).
- Cards of the main panel and the Data acquisition launcher: as high as their whole description (texts were cut),
  same height per row; the launcher shows four cards a row; Setup and the beam loss watch on one line.
- Analyser page: Scales and Lists under the image (the right column was half empty), Deflectors and Detector window
  side by side; values are shown whole (no "..."): the whole page on one screen.
- Scan windows: tables as high as their rows (no empty white area under one row), as wide as their columns; two
  boxes of plain fields side by side (e.g. Axes | Detectors of the Beamline scan).
- Main Chamber Positions: narrower one-key position table (it made the window scroll sideways and cut its text);
  Undulator panel in two columns; vacuum chamber: name and device on one line; Motor limits in two columns, one line
  each (device/attribute and the whole source in the tooltips).
- Read value boxes are 100 px wide in every panel (was 120; the one-key position table uses the same width, so all
  boxes of a panel stay equal). The screenshots of `docs/python_control/screenshots/` are taken again at the size
  each window opens with.

**Python Control: every value read from the beamline has a green background (owner: "the grey cannot be told from a
disabled input").** `ValueField` (all panels, scan windows, Analyser page, vacuum): a reading is light green
(`style.READ_BG`; TRUE a stronger green); orange / yellow / blue for the Tango qualities ALARM / WARNING / CHANGING
stay; grey is kept only for "no answer" and for disabled inputs. The "Now" column of Motor limits too.


**Beamtime Assistant: Targets & positions without a sample configuration.** The card is no longer greyed until a
sample configuration is loaded in Samples & devices: without one, the window opens with only QuickAlignment's
"Quick sample rotation (without pre-setup)" tab, as in ANTARES-stage-alignment (owner: a sample found on the beam
with nothing prepared). Its "1. Current position" has Read the motors now / From a previous scan…, and the Go to
strip sends the new position computed there (step 4, else step 3) with Go to position…, as with a configuration.
Once a configuration is chosen the window is made again with Stage & Optics and Rotate sample
(`ui/targets.py` `quick_rotation_window`, `ui/move_measure.py` `quick_positions`, `ui/main_panel.py`).

**Beamtime Assistant: a sample found in the quick rotation can be saved.** Read the motors now in the quick rotation
means the sample is found: it asks whether to save its position. Yes: a sample configuration of that one sample
(plate x, y and H from the optic position in focus) is written to `<work folder>/sample_configs/` (and to the folder of
the new files when the project is connected) and becomes the configuration in use, so the work goes on with Stage &
Optics and Rotate sample on it (`MainPanel.save_found_sample`, `use_configuration`).

**Python Control: staff card "Motor limits".** In staff mode the main panel has a card to type the limits of each
motor by hand (`config/motor_limits.py`, `ui/motor_limits.py`); off by default. Switched on, they limit the values
typed in the panels (refused before the confirmation box) and in Data acquisition's scan forms; the anti-collision
check before a run stays a separate double check (owner: the two do not repeat each other). Defaults
(`config/motor_limits.json`) where known: scan limits of acquisition.json (S-T, S-Z), the SN travel, the Tango database
of 2026-12-07 (S-Rn / S-Rz software limits, PI 0..300, ZP S -20..60, M1A, CAP S max 100); none known for ZP X / Z,
OSA X / Z / S, CAP X / RZ: server test `tools/test_motor_limits.sh` (read only) reads them from Tango. The staff's
values go to `~/.antares_motor_limits.json` (shared by srv11 / srv12; git pull never stops).

**Motor limits: every value typed in the panels, beamline optics included (owner: "the limits of the optics
upstream?").** The first card listed only the 18 axes of Data acquisition. It now has one line for every numeric
set-point of the panels (47, grouped by panel), keyed by device/attribute: M1, slits, monochromator motors and
energy / exit slit, Wolter mirrors, undulators (gap, phase, energy, currents), beamline energy, ZP / OSA / capillary /
pinhole / sample stage / piezo, PREVAC. Defaults found for 18 of them: besides the earlier ones, M1 (A+B+C)
-55000 .. 90000 and V slits pos. -125000 .. 155000 (Tango attribute min/max), PREVAC Z max 672.1, Cap Rx -70 .. 70
(ANC350 properties), beamline and monochromator energy 8 .. 1500 eV and HU60 energy 95 .. 1500 eV (the flux ranges of
the undulators in acquisition.json). The others (Wolter, slit gaps, monochromator motors, ZP X / Z, OSA, Cap X / Rz,
pinhole, PREVAC X / Y / R1, gaps, currents) have no limit in Tango nor in COOX (the Galil controllers' own limits are
not in Tango): the staff types them; a server test cannot read them.

**Python Control: the spatial lens mode L4MSpat5 (A1Soft report `reports/a1soft_lens_report_2026-12-11_124327.txt`).**
A1Soft's lens table of L4MSpat5 is `Position(mm)` with LensScale 5 (the detector axis along the slit is the position
on the sample, +-2.5 mm), the angle modes `Angle(Degrees)`; A1Soft sets DeflX to 0 in the spatial modes. Python
Control labelled that axis "Angle (deg)" whatever the mode. Now: the analyser's XScaleName is read with every cut
(`readbacks.angle_name`); each NeXus entry with a cut records it (`ANTARES/MBSAcquisition_1/xscale_name`) and its
label (`slit_axis`: "Angle (deg)" or "Position along slit (mm)"; from the lens mode when XScaleName is not read,
`livedata.slit_axis_label`); the Data viewer labels the cut and the map with it; a Map (DeflX) in a spatial mode is
warned in the form, the scan list and the start box (`ScanManager.lens_warnings`), and the scan log says SPATIAL.

**Python Control: Beamline scan (staff), any motors x any detectors (owner: checks of the beamline optics, as COOX's
ScanServer).** The motors of the beamline optics (M1 (A+B+C), V / H slits, monochromator Grating Rx / Mirror Rx /
Grating Tx, Mono energy, exit slit aperture / position, Wolter M3Z / M4Z / Rz) and of the main chamber not used
before (pinhole S / X / Z, Cap Rx) are axes now (`motors.axes`, marked `staff`: offered only in the staff scans,
refused by Go to position of the scan list; recorded in every NeXus file as the other motors). The undulators are
not axes: they follow the photon energy (axis hv). The new staff window **Beamline scan** scans one or two of these
(or DeflX, hv) against any detectors read at every point: the analyser, the MCP of the CX0 camera, the photodiodes
C05 / CX0, any Tango attribute (`generic.Plan.extras`, sensor "detectors"). Each detector is a curve in the Data
viewer, and a 2D scan draws the one chosen, with *Image of* under the image to switch; each is a `data_NN` of the
NeXus file named by its Tango attribute (actuators now carry `units`); at the end the axes go back to the start,
stay, or go to the maximum. Data format's per-point values are merged with the scan's own (they were replaced).
ARPES viewer (upstream 017d521, copied) titles these axes and detectors as the beamline names them (Grating Rx,
Diode CX0, MCP (CX0)) and lists each detector of a 2D scan by name, only in Python Control's files: COOX's files
read exactly as before (checked file by file on every ANTARES file of its tests, before / after).

**ARPES viewer (upstream fee5fec, copied): the spatial lens mode.** ARPES viewer's ANTARES reader reads
`MBSAcquisition_1/slit_axis` / `xscale_name` (else the lens mode): in L4MSpat5 the slit axis is "Position along slit
(mm)" (Cut, Map, SPEM, photon-energy scans; DeflX stays an angle), `SlitAxis` is in the info table and the k
conversion is refused with the reason. Copied into the Beamtime Assistant (`devtools/sync_upstream.py --only
viewer`); `tests/test_srv12.py` opens a Python Control Map in L4MSpat5 with ARPES viewer's reader and checks it.

**Python Control: `tools/a1soft_lens_scan.py` (read only, for a Windows PC with a copy of A1Soft).** To learn what
the spatial lens mode L4MSpat5 gives (the name, unit and range of the detector axis that the Data viewer and ARPES
viewer label "angle") from the MBS software's own files: the tree and CALIB folder, the text files about the lens
modes, the configuration files in full, the readable strings of the LabVIEW files (scales, demo, simulation). It
writes `a1soft_lens_report_<time>.txt` to upload.

**Motor limits read from Tango (srv12 12:13, `reports/motor_limits_srv12_2026-12-11_121303.txt`).** The same values
as the defaults; no limit in Tango for ZP X / Z, OSA X / Z / S, CAP X / RZ, nor the min of CAP S (their defaults stay
empty: the staff types them in the card); S-Rz keeps the controller's software limits -63.5 .. 47 (tighter than its
attribute max 60). The test is archived (`tools/archive/test_motor_limits.sh`).

## 2026-12-10

**Capillary data from the vendor (QuickAlignment c3d9382, copied into Python Control and the Beamtime Assistant).**
The capillary is a Sigray achromatic ellipsoidal X-ray mirror lens: source-to-sample 1.5 m, semi-minor axis 4.3 mm,
mirror length 14 mm, working distance 7.4 mm, entrance / exit aperture 2.01 / 1.18 mm, 30 nm Pt coating
(`CAPILLARY_SPEC` in the stage model's `collision.py`). The anti-collision model now puts the capillary front at
7.4 mm from the focus (was 7.2 mm, the earlier beamline value), so the limits of ST / SN / SZ near the capillary are
0.2 mm less tight. The same copy brings the upstream changes not copied yet (stage model, session, plate editor,
the calibrations of 2026-12-01 / 12-03). `devtools/sync_upstream.py` of the assistant: `bz_target_dialog` removed
from the copied windows (deleted upstream, used nowhere), `wafer_presets` added (the plate editor imports it).

## 2026-12-08

**ARPES viewer 1.4.2 copied into the Beamtime Assistant (`_apps/arpes_viewer`).** Owner's requests. The pictures'
right-click menu keeps only the readout cursor and the pop-out: *View all* is gone (nothing drags the data any
more), *Export* moved to each viewer's **Functions → Export** (and a pop-out's *Export* button), and a SPEM box is
dismissed by a single click on the picture, as on a desktop. The spatial map's *Swap X Y* became **Swap axes...** in
the Datasets box, exchanging any two axes of any dataset into a new row. The **core-level check** no longer asks for
the elements: E_F is fitted and the raw EDC shown; peaks are marked by clicking and dragged to move; a separate
*Elements* window guesses the elements from them (spin-orbit doublets counted, the sample's elements typed there so
the others read as contamination); its zoom window fits several peaks together and sends the range and fit to the
main list or the figure composer. Later the same day: the core-level check asks for the Fermi level again on
opening (fitted on the edge, to check), a peak's line ends at the spectrum instead of crossing the plot, and in every
viewer plot the wheel zooms out no further than the whole picture as it opened. Later still: on a SPEM map,
moving the cursor lets go of a box's sum (the right-click entries that did it are gone); right-click **Integrate
around the cursor** (greyed while the cursor is off, not on a map's pictures) sums the cut's EDC/MDC or the SPEM
spectrum over a window around the cursor, resized by dragging the band edges or the dashed box's handles; and a
SPEM scan stopped part-way opens with only its complete rows (or columns), unmeasured pixels left out at load. Synced with `devtools/sync_upstream.py --only viewer`; the Assistant's tool keys
are unchanged.

**ARPES viewer 1.4.1 copied into the Beamtime Assistant (`_apps/arpes_viewer`).** Owner: the integration box of a
spatial (SPEM) scan was awkward to use. In the viewer's spatial map and its spectrum a left drag now draws the box as
a desktop selection does (dashed, see-through, no grips); right-click *Update the spectrum with this box* / *Update
the map with this box* integrates, and the box then disappears (*Spectrum at the cursor again* / *Full map again*
leave the integration). The old *Selection box* row (checkbox, corners, Refresh, Reset) is gone. In every viewer
plot a mouse drag no longer moves the data (it used to slide the picture to odd axis ranges until *View all*); the
wheel zooms. Synced with `devtools/sync_upstream.py --only viewer`; nothing in the Assistant itself used the old box.

## 2026-12-07

**Data acquisition: new card "Data format": choose what the NeXus file records about the beamline, also at every
point.** Owner: the SOLEIL ScanServer could record the state of any device at every data point (e.g. the temperature
of each point), not only at the start; the person should choose what is recorded; the default stays as now. The
window has two tables of Tango attributes: *At the start of each scan step* (default `nexus_file.snapshot`: photon
energy, sample temperature, ring current; every motor is always written) and *At every point* (default
`nexus_file.per_point`, empty: files as before). Values read at every point go to `scan_data/data_NN` (one per point,
on the grid of the scan; `data_13` on in entries with a cut, after the sensors otherwise; `long_name` = the
attribute), into the point records, and for a photon-energy entry into its ANTARES group. *Save* keeps the choice
in `~/.antares_data_format.json` (shared by srv11 / srv12), *Default* removes it, *Read now* checks the names; greyed
out during a scan. The reads are timed in the scan log ("recorded"). Code: `acquisition/data_format.py`,
`ui/data_format_page.py`, `nexus_file.py`, `engine.py`. New: `docs/python_control/NEXUS_FILE_SIZE.md`, for the
users, why the new files are much smaller than the old COOX ones (compression, slices saved, nothing written twice).

**Data format: every Tango attribute, grouped; a read-only test of the recording configurations.** Owner: the list
offered far fewer values than Jive / ScanServer, and should not open every attribute at once. The editable list keeps
the usual values (thermocouples, ring current, monitors, diodes, motors); *Browse...* opens a tree domain / family /
member of every device (Tango database live, else the newest library in `data/tango_lib/`), a device's attributes
read only when it is opened, with a filter. New current server test `tools/test_recording_config.sh` (+
`tools/lib/recording_config_test.py`; `test_pi_timing.sh` moved to `tools/archive/`): RecordingManager.1's
properties, attributes and read-only commands, the other `storage/*` devices, the configuration files they name, and
the whole database saved as a library. The first value read at every point now also goes into the ANTARES group when
the start list lacks it, so the readers of one value (Experiment info, the experiment log) see the same as before.

**ARPES viewer 1.4.0 (upstream 16d6226, copied into the Assistant): the values recorded at every point.** Owner: the
files must still open, COOX files too, and a value recorded at every point should be seen per point. The ANTARES
reader puts them in `scan.per_point` (one row per measured point with its positions; photon energy: one per frame);
Experiment info gets `PerPoint.*` rows and a *Per-point values* table (CSV export); the experiment log's T /K gives
first..last of the recorded temperature (in K); agent op `per_point`. COOX files and files without per-point values
read as before (tests: maps, SPEM order, photon energy, the log, the window). Data acquisition's Data viewer reads
named keys only and is unaffected (tested with per-point values on).

**English only: the repository is public.** Owner: remove the Chinese notes. Removed the Chinese summaries of
README.md, HANDOFF.md (its last part, a repeat of the English parts), `tests/scan_tests/README.md` and
`test_data/README.md`, and a Chinese file name in `_internal/README.md`; CLAUDE.md now says English only. Kept: the
Beamtime Assistant still accepts a "yes" typed in Chinese (an answer the program reads, not text of the repository).

**Data format: "COOX's list", from the recording test of srv12 (16:00).** The report gave what was missing: the
RecordingManager's recording configurations ("default", "default_2"), its device lists (39 devices at the start,
7 at the end) and the TangoRecorder's schemas (which attributes of each device or Tango class, in which context;
`[mbsdata]` = with every analyser frame). `tools/lib/coox_recording.py` turns them and the library into
`data/coox_recording.json` (106 values at the start, 15 per frame, 13 at the end); each table of Data format has a
button *COOX's list* (about 80 single values at the start: undulators, machine, mirrors, mono, slits, every motor
and offset, thermocouples, project; with every point: hv, PI X / Y / Z, Phi, Theta), also offered in its list. The
analyser's own values are left out (the scan writes them). The whole-database library (455 devices) is in
`data/tango_lib/` for *Browse...*. The test is archived: `tools/` holds no test now, and the double-click says so.
The default lists are unchanged.

**How long the tests take: `devtools/timed.py`.** Owner: a test running for 5 min or more could be stuck or normal,
nobody could tell. The wrapper prints the usual time of a suite and when it is probably stuck (2x + 30 s), and keeps
the duration of every passing run in `devtools/test_times.json` (committed; the last 10 per suite). CLAUDE.md: long
suites go through it, and the usual time is said when a test starts in the background. The digital twin is frozen
(owner): its loop tests (`test_routine.py`, `test_loop.py`, `test_twin_and_agent_update.py`, many minutes of
simulated scans) are no longer run unless asked; the Beamtime Assistant's CLAUDE.md says which files to run.

**Beamtime Assistant: closing asks whether to keep the project; the next start goes back to it.** Owner: closing had
no confirmation about the project, and a close by mistake lost the connection. With a project connected, closing
always asks *Close, keep the project* / *Close and disconnect* / *Cancel*. The last project (project, folder of the
new files, prefix) is kept in `~/.antares_last_project.json` until the person disconnects; at the next start Data
storage connects again to com-antares by itself, or shows the proposal with the password field ready and goes
straight back to the same folder after *Connect* (`RucheLink.resume`). The password is still never stored (the
helper, the proposal account, ends with its program). Python Control's own Data storage behaves the same.

**`tools/` keeps only the test to click.** Owner: archive the finished tests so that none is started by mistake.
`tools/` now holds only `test_pi_timing.sh`; the finished tests (beam down, Tango scan, beamline energy, one-key, new
scans, vacuum colours, Trend) are in `tools/archive/` (README with what each read), the helpers still used (the PI
test's Python, the Tango library, `server_test.sh`, the scripts of `tests/scan_tests/`) in `tools/lib/`. Their paths
to the repository and to each other follow; `launchers/Server_test.sh` -> `tools/lib/server_test.sh`, which runs
every `.sh` at the top of `tools/` (no edit when the current test changes). CLAUDE.md states the rule; the tests check
that `tools/` holds only the current test.

**PI timing on srv12 (13:31): the read-back is at the target when the write returns; settle up to 300 um.** The report
(`reports/pi_timing_srv12_2026-12-07_133117.txt`, steps 0.1 .. 100 um, both axes put back): writing X / Y takes about
35 ms and the FIRST read after it (State + Xmao, about 70 ms) is already at the target, at every step size; State always
ON. Its ~106 ms were the measuring itself, and its proposal (0.053 s/um, 5.4 s for 100 um) came from one slow read
(397 ms): wrong. The test now times the first read apart, counts a target seen at the first read as reached when the
write returned, fits medians, proposes nothing the read-back cannot show (the configured values stay), measures the
State and Xmao reads (a scan already spends about 100 ms after a PI write before the analyser starts) and offers steps
up to 300 um (0 <-> 300: the owner's 0 / 300 / 10 SPEM changes line with a 300 um return; default). `settle.max_s`
0.2 -> 0.35 s so that return waits its 0.32 s. Tests updated.

**PI timing test: visible while it runs.** Owner: the terminal stayed still and a Data acquisition window asked for a
project. The PI test opens no program and needs no data connection (that is the scan tests, `tests/scan_tests/*.sh`,
which also show nothing until Data acquisition is closed). Its output was buffered by the pipe to the report: now
unbuffered (`python -u`), each line in the terminal and in a progress window (zenity) while PI X / PI Y move.

**PI X / PI Y: a delay after each move set by the step size, and a test that measures it (it moves the piezo).**
Owner: the delay of the piezo axes set by the step size; the test may write PI X / PI Y; a report to decide. As the
piezo never shows MOVING (an analogue output) a SPEM step waited only 50 ms. Now `motors.axes.<PI X / PI Y / PI Z>.settle`
{base_s, per_um_s, max_s}: after each move the scan waits base_s + per_um_s x |step| (at most max_s; the first move of
a scan max_s), counted from the write (`ScanContext._settle`, said once per axis in the scan log). Start values 0.02 s
+ 0.001 s/um, max 0.2 s (0.1 um: 20 ms, 10 um: 30 ms, 100 um: 120 ms), `verified` false. The read-back of the PI axes
is now `Xmao` / `Ymao` / `Zmao` (`read_attribute`: `X` is write-only, it gives the last value written; Z read 0 while
Zmao was 150). `tools/test_pi_timing.sh` (`pi_timing_test.py`; the icon "ANTARES server test" now runs it): refused on
the READ access switch or during a scan (takes the scan lock); steps 0.1 .. 20 / 50 / 100 um (chosen) forward and back,
3 times, through the gateway as a scan (logged), timing the State and Xmao / Ymao until at the target; both axes put
back; the report proposes base_s / per_um_s from the measured times (+5 ms), never below the configured values (Xmao is
the command, not a sensor: the piezo's own settling cannot be seen without one). The second Tango library (12:59, all
14 devices now listed, 0 missing) is kept in `data/tango_lib/`. The simulation backend writes Xmao / Ymao / Zmao with X / Y / Z, as the real parser. Tests: `tests/test_pi_timing.py`.

**Beam down seen on srv12; Tango library: first snapshot, fix for units in Latin-1; the piezo stage has no
"moving".** The reports of 12:48 (`reports/beam_down_srv12_...`, `reports/tango_lib_srv12_...`): at the beam down the
front end is DISABLE ("Front End Locked by Machine Operator", frontEndStateValue 20), its `current` -0.02 mA and the
machine's 0.0 mA, so both criteria of the beam watch see it: `beam_loss.verified` true with a `_checked` note (the
Open after a real loss is still untried). The Tango library (366 devices, 25 s) is kept in
`programs/python_control/data/tango_lib/`. Its check listed names as missing that exist: on 14 devices (GalilAxis with
a degree unit, the monochromator, thermocouples) `attribute_list_query` failed on a unit in Latin-1 (byte 0xb0) and
dropped the whole list; the scan now lists names first and reads each configuration on its own (a bad one is kept as
`config_error`), and `check` says NOT LISTED for such a snapshot instead of MISSING; patterns of `layout.json` exclude
are no longer taken as device names; one Starter per host. The icon "ANTARES server test" now runs the scan alone
(again, for those 14 devices). Found in the library: `i12-m-cx1/ex/pi` (PI X / PI Y) is a TangoParser over the
analogue output card `i12-m-cx1/ex/mao.1` (SingleShotAO, X um x 0.0333 = volts, no ramp): its state is always ON,
never MOVING, and Xmao / Ymao are the voltages read back, not a sensor. A SPEM step on the piezo therefore waits only
the 50 ms before the state read; nothing in the scan waits for the piezo itself (open question to the owner: a settle
time for the PI axes).

**Beam down today: a double-click report of the beam-loss settings, and the Tango library.** Owner: the beam is down
today; read the instrument and report what the beam watch (*Restart the scan after a beam loss*) must know; and scan
the Tango database (Jive / Astor) into a library so the uncertain names and values can be looked up and parameters
adjusted without a test on srv. `tools/test_beam_down.sh` (`beam_down_check.py`, read only): the front end
(state, status, all attributes, the current the watch reads), `ans/ca/machinestatus` (a second ring current), VS.10
and the piezo stage `i12-m-cx1/ex/pi` (whether its state shows MOVING: the scan's only wait after a PI X / PI Y
move); the report gives a PROPOSED change of `beam_loss` (a new state at the beam down added to `down_states`, never
CLOSE: also the hand-closed state; `verified`); nothing is written on the server, the change goes into
`config/acquisition.json` here once the report is uploaded; the two currents disagreeing: nothing proposed.
`tools/tango_scan.sh` (`tango_scan.py`, read only): every device of `i12-*`, `tdl-i12-*`, `ans/ca/*` with class,
server, properties, attribute configurations (type, unit, min / max) and values now, commands with argument types,
class properties, servers and every host's Starter; `reports/tango_lib_<server>_<time>.json.gz` plus a report that
checks every device / attribute / command Python Control's configs name, and lists the sections not verified.
Offline: `python tools/tango_lib.py [find|device|check]`; snapshots kept in `programs/python_control/data/tango_lib/`.
The icon "ANTARES server test" now runs both. Tests: `tests/test_beam_down.py`, `tests/test_tango_lib.py`.

**AI assistant and digital twin brought up to the current Assistant (both still hidden).** Owner's request: only their
code, nothing visible on the servers changes (the AI assistant card stays hidden there, `ui.ai_assistant` false; the
twin has no icon). Digital twin (`twin/README.md`): Data acquisition opened from the twin's main panel measures the
twin's world (`ui/acquisition_host.py` `on_twin`: the twin's backend, every scan stepped by the engine) instead of
Python Control's simulated devices; the twin's window moves to the *go to* row of Targets & positions (ARPES viewer's
answers, its old source, were removed on 12-04); the twin follows Current optics (`TwinWorld.set_optic`; macro mirror:
a 120 um spot, nothing to focus). AI assistant: with the macro mirror the agent's loop leaves out the focus steps and
moves no optic axis (it moved the parked ZP S before); the agent's moves and scans are refused while Data acquisition
measures or Go to position moves (`Assistant.busy_elsewhere`, set by the main panel, checked when proposed and again
when sent: two scans at once would fight over the motors); `status()` gives the optic and what the person runs; the
AI assistant window shows Data storage, Current optics, Targets & positions' *go to* row and Data acquisition; the
prompt and the MCP settings text name the main panel's AI assistant, not ARPES viewer's (gone). `agent/API.md`
regenerated; technical document's twin and agent paragraphs updated. Tests: `tests/test_twin_and_agent_update.py`.

**User guide: screenshots of the real windows only; an example of finding a sample.** The guide
(`docs/beamtime_assistant/USER_GUIDE.md`, version 0.7) still showed ARPES viewer's Beamtime Assistant buttons removed on
2026-12-04 (05, 06, 08-12 `_viewer_*` / `_positions_fine_spem` images): they are deleted, and sections 6 (SPEM → Go to)
and 7 (Map → rotation) are replaced by **section 6, Example: finding a sample, step by step** (the configuration made
in QuickAlignment on another PC; Samples & devices with Set SN by eye; Bring target onto the beam and Go to position;
a 300 × 300 µm PIX / PIY SPEM; Data viewer Go to + Read the motors now + Centre the piezo; a focus scan on an edge and
Go to the best focus; a fine SPEM; a map and the SRn from the symmetry of the constant-energy contour; Rotate sample
and Go to position). `twin/screenshots.py` now presses the windows' own buttons (Read the motors now, Bring target
onto the beam, Rotate sample → Compute new position) instead of the removed ones; all guide images and Python
Control's `docs/python_control/screenshots` were taken again (the example uses its SPEM, Focus and Data viewer
pictures). The twin itself is unchanged (its window still names the old buttons: frozen).

---

## 2026-12-05

**Analyser Fixed -> Swept: no data from the first Start -> check and start again.** The first Start after the analyser
went from Fixed to Swept can produce no data (Tango / MBS LabVIEW; COOX has it too). It is started as usual and is the
real acquisition when data come back (no scan wasted). If the analyser never ran or the image is empty, the settings are
compared with the analyser (what differs is written again) and the acquisition is started once more; the scan log says
so. Only the first acquisition after the change; `analyser.swept_warmup` in config/acquisition.json (default true;
false = off). Test: `swept_warmup_checks`.

**Scan windows.** Focus Scan: *Set PI X / PI Y now...* sits directly under the PI X / PI Y fields (it was below the
ranges). Every *Dry run* / *Dry-run list* button is removed (the setting `show_dry_run` too; the API / MCP dry run stays).
Map/Cut Scan (and the others) are no longer wide: long help texts of the forms wrap (Map/Cut asked for 1783 px, now 1067).

**Data viewer: Fix axis ratio 1:1** (left image, map and raster): one unit of x as long as one unit of y on the screen.

**Go to position / one-key positions.** Rotations S-Rn / S-Rz count as "there" within 0.05 deg (`tolerance` of the axes in
config/acquisition.json and presets.json); before, 1e-4 made them move again for nothing. Beamtime Assistant's move now
uses Python Control's `Motion`: an axis in DISABLE (cooling after a rotation) is waited for before the write, OFF is
switched ON, a refused write is retried (it failed at once before).

**Go To Remove Sample (sample to transfer):** PIX and PIY go back to 150 / 150 um (last moves); at the end, when SN > 50
VS.10 is closed (`chamber.shutter_when` in presets.json). Not yet tried on the beamline (verified stays false).

---

## 2026-12-04

**MBS analyser: only settings that differ from the analyser are written.** The MBS LabVIEW program flashed three times at
the start of every scan: `TangoMbsAnalyser.configure` (also the direct TCP variant) wrote every setting (mode, lens,
pass energy, energy, step time, Nb scans and the five `detector_home` values) every time, ~11-13 writes, 0.5 s apart.
`_write` now reads the setting first (the attribute that is written, not the read-back) and skips it when it is already
right (numbers within 1e-4, text without case); an attribute that cannot be read is written; the 5 s settle after a
mode change only when the mode was written. `analyser.write_only_changes` (config/acquisition.json, default true;
false = write everything as before). Not tried on the beamline: if the window still flashes, note which values
differed (scan log) and tell; the cause may then be the detector window itself. Test: `write_only_changes_checks`.

**Targets & positions: *Centre the piezo* corrects the sample in memory; *Fine tunings by ZPS/CPS* ends with the piezo centred.**
A sample that must be centred with the piezo was not where the drawing put it: after the move, *Centre the piezo* asks
whether to correct it as "found on the beam" (the sample's x with its devices, the plate offset; H kept), in memory only,
never the sample configuration file. *Fine tunings* kept the PIX / PIY at which the sample was seen (ST / SN / SZ computed
with the piezo off centre); its result now has PIX = PIY = 150 µm with the same point on the analyzer focus. The other
buttons already centre the piezo (Bring target onto the beam, Correct SN, Rotate sample). Wrapped in
`ui/targets.py` (`adjust_piezo_buttons`; QuickAlignment itself is unchanged). Test: `tests/test_target_switch.py`.

**Positions no longer pushed from ARPES viewer; "From a previous scan…" instead.** Beamtime Assistant: ARPES viewer's
*Cursor → Targets & positions*, *Line → SRn* and *Cursor → lens axis* buttons and the workbench requests behind them
(goto / direction / axis) are removed (`viewer_side.py`, `ui/chamber.py`); ARPES viewer itself is untouched. Python
Control's Data viewer keeps its own *Go to cursor…* (owner's choice). Instead: Targets & positions (Stage & Optics and
Rotate sample) has **From a previous scan…** beside *Read the motors now*: a list of the earlier scans of the data
folder with the stage positions (ST, SZ, SN, SRn, SRz); the one chosen goes into the fields, nothing moves
(`ui/move_measure.py`). Every Data acquisition scan window has **From a previous scan...** too (`ui/scan_page.py`): it
lists the saved scans of the same kind (the same form) and the one chosen gives its analyser settings and scan ranges to
the form (a range only where the same motor was scanned); nothing is sent to the beamline. `stage/navigate.py`
(spem_goto etc.) stays as a library; the user guide marks sections 6-7 outdated and `twin/screenshots.py` needs
rewriting for steps 4-6.

**Switching target or sample configuration no longer leaves the old target's positions on show (Beamtime Assistant).**
Checked: loading another sample configuration rebuilds Targets & positions and the layout/targets of the stage
session, so the combo boxes and the start-position table follow. What stayed stale: (1) the answer of *Targets and next
positions* (`last`, its text, `fresh`) after a new configuration or another target, so ARPES viewer's reveal or the
agent could still show the previous target's positions; now dropped (`PositionsWindow.clear_answer`, `target_changed`);
(2) the green read-out of *Bring target onto the beam* in Stage & Optics when the Target box was switched to another
device, or the optic's configuration changed: now hidden. Test: `tests/test_target_switch.py`.

**The undulator in use switches the beamline energy configuration (numbers found).** The server test on srv12
(reports `beamline_energy_srv12_2026-12-04_*.txt`) gave the device's six configurations (1 LOW ENERGY, 2 HIGH ENERGY,
3-6 the same with ZP1/OSA1, ZP2/OSA2) and MemorizedConfigurationNumber 2 while the configuration is "HU60 (HIGH
ENERGY)" (coupling: 1 = MONO + UNDULATOR, in use): numbered from 1. `change_arguments` in config/layout.json is now
HU256 = 1, HU60 = 2 (it was null: nothing was sent). After ChangeConfiguration the Undulator panel waits up to 5 s for
currentConfiguration to follow before it warns, and reads the value itself (not the reading's whole record).
The undulator itself is operated by the control room, the configuration by the beamline (owner): after the switch
(or when the configuration was already right) the undulator's energy device (`undulator_devices`) is read; not ready
(DISABLE, "Undulator Locked by the Control Room") -> a message: call the control room.

**Beam loss also from the ring current** (owner: at a beam loss the current is 0). The beam watch (check box
"Restart the scan after a beam loss") reads the front end's `current` too: below `current_min_mA` (200) is a beam
loss as well as the front end DISABLE; the beam is back when neither holds for 5 s; a front end still OPEN is not
commanded again (only VS.10 is opened). `test_beam_loss.py`: 20 checks.

## 2026-12-03

**Restart the scan after a beam loss** (owner). A check box in the Data acquisition window, "Restart the scan after
a beam loss", off at every start (not ticked: as before). Ticked, during a real scan measuring the beam
(`acquisition/beam_watch.py`) the front end (TDL) is read every second; DISABLE (closed by the machine, not by hand)
closes VS.10 at once and pauses the scan; when the front end leaves DISABLE it is opened, then VS.10, and the scan goes
back 2 points (the point being measured and the two before are measured again and replace the old ones: local data,
NeXus file, result, Data viewer; a SPEM goes back across its lines; a ScanServer line is aborted and measured again
from there) and goes on. Not opened: stays paused (open by hand, Resume). Config `beam_loss` (acquisition.json),
verified = false: the front end's state at a beam loss is in the server test report now. Test `test_beam_loss.py`.

**Data viewer drawn as ARPES viewer, Go to the cursor, STOP; inputs locked during a scan; SPEM lighter; server test
of the beamline energy configuration** (owner).
- The constant-energy map was transposed against ARPES viewer's contour: now the scanned value (DeflX, hv, the motor)
  across and the angle up. SPEM / Focus images follow ARPES viewer's rule for ANTARES spatial scans (`ui/viewer.py`
  `spatial_orientation`, as `antares_spatial_orientation`): ST / PIX across, SZ / PIY up, ST, SZ and PIX reversed,
  a scan of SZ first drawn swapped; ImageView can draw an axis reversed (display only). The SPEM picture of the
  Assistant's judgments (`analysis/figures.py`) follows the same rule. Cuts were already as ARPES viewer.
- Colour maps: every map of ARPES viewer (`ui/arpes_colormaps.py`, its `colormaps.py` copied unchanged) and Flip.
- **Go to ...** under the image: the motors of the chosen point (a Focus scan only ZP S / CAP S, a SPEM both stages,
  a 1D motor scan its motor). The viewer moves nothing: it sends "goto:" to Data acquisition, which shows now ->
  target, asks, and runs the new step `goto_position` (acquisition/scans.py `GoToPosition`: limits, anti-collision
  on the positions read now, read-only switch, scan lock, STOP; nothing saved, not written to the viewer's live
  file). Refused while a scan runs.
- **STOP SCAN in the Data viewer** ("stop" to Data acquisition; if it does not answer, through the scan lock).
- **During a scan every input of the Data acquisition windows is greyed out** and keeps its value
  (`ui/scan_input_lock.py`, windows opened during the scan included); STOP, Pause / Resume, the emergency buttons
  and the buttons that only show something stay; everything comes back at the end.
- SPEM slower with "always the last point": the scan itself does not read the viewer, but at every point the engine
  wrote the full-size image (a few MB) for the viewer, which read and drew it, and redrew the whole SPEM image
  (all points) at every point, on the same server. Now in the raster view the full-size image is not written (the
  binned cut is shown) and the image is redrawn at most ~3 times a second.
- Server test (`tools/server_test.sh`, icon "ANTARES server test") is now `tools/test_beamline_energy.sh`
  (`tools/beamline_energy_check.py`, read only): the device, its commands with their argument descriptions, its
  device and class properties, both undulators, what Python Control would send; the numbers found under CANDIDATES.
- New tests: `programs/python_control/tests/test_goto_and_lock.py`; viewer / scan-window tests follow the new map.

**Windows open on the desktop of the window that asked for them** (srv11 / srv12 have five virtual desktops).
A window that appears a few seconds after the click was put by the window manager on the desktop shown at that
moment: the Data viewer started at the start of a scan appeared on another desktop after a switch, and Motor positions
of the Beamtime Assistant (opened by the main panel's process) on the main panel's desktop or wherever one was
then; this is probably also why a Motor positions window "could not be closed". New `runtime/desktop.py` of Python
Control (EWMH `_NET_WM_DESKTOP` through libX11; nothing on Windows or offscreen): a child window goes to the desktop
of its parent; a program started from a window gets `ANTARES_DESKTOP` (Data viewer from a scan window, Motor positions
from the Beamtime Assistant) and puts its window there; a single-instance message carries the asker's desktop
(`@desktop=N`), so a panel opened by the running main panel goes to the asker's desktop. Checked on Xvfb + Openbox
with four desktops (without the fix the new window lands on the desktop shown, with it on the asker's).

**Fix of the fix: ChangeConfiguration needs a DevShort argument.** On srv12 the command was refused ("needs an
argument of type DevShort"). The argument of each undulator is now in `config/layout.json`
(`exclusive / undulator / change_arguments`), still `null` (not known yet): until it is filled in, nothing is sent and
the program says so, with the Tango description of the argument (`in_desc`, added to `command_infos` of the Tango
backend). With a number, `ChangeConfiguration(<number>)` is sent and the configuration read back.
Motor positions that could not be closed (srv11, Beamtime Assistant and the main panel on two desktops, Vacuum opened
from the main panel): not reproduced in simulation (Motor positions, then Vacuum, then closing Motor positions
works); `logs/app.log` of that time is needed.

**Fix: selecting the undulator in use now changes the beamline energy configuration.** Choosing HU60 / HU256 in the
Undulator panel only wrote `config/state.json`; `i12-m-c00/ex/beamlineenergy` kept its old `currentConfiguration`.
Now (`ExclusiveBar` of `ui/panels.py`, `change_command` of the group in `config/layout.json`) the confirmation says so,
and after the selection the program reads `currentConfiguration` and, if it is not the chosen undulator, sends
`ChangeConfiguration` through the Gateway (read-only mode and the audit log apply), then reads it back and warns if
it did not change. Not checked on the real beamline: the match is by the option name inside `currentConfiguration`.

**Photon-energy-dependent scans open for the capillary and the macro mirror** (owner). The capillary's working
distance was measured almost the same at 70 and 95 eV, as expected, so it needs no follow-up: nothing moves.

- The Photon Energy Scan and hv as the axis of a Motor scan are gated per focusing optic
  (`energy_dependent_scans.optics` of `config/acquisition.json`): Capillary and None (macro mirror) open, the zone
  plate still refused "Waiting for calibration" (its calibration is pending). The Photon Energy Scan has a field
  *Focusing optic in use* offering only the open optics; the card is greyed only when no optic is open.
- New: the **exit slit aperture follows the photon energy** (`energy_dependent_scans.exit_slit`,
  `i12-m-c04/op/mono1/exitSlitAperture`, um; first set on the H slit gap motor fent_h.1, corrected by the owner the
  same day): apertures measured at a few photon energies, linear interpolation in between, the end value outside
  the measured range (warning, no extrapolation). The default is the aperture read just before the scan: for now no
  values are given, so that reading is kept at every energy (a constant); values are entered as `points` [[eV, um], ...] once measured. Writing it during a scan is not
  yet verified on the beamline.

The analyser's detector is no longer changed to make files smaller; every scan starts on the whole detector.

**Correction of the detector directions** (owner): on the MBS detector **Y is the angle direction and X the energy
direction** (this morning's entry below had StartX / EndX as the angle).

- `detector_home` is now StartX 252, EndX 1234 (energy: 983 channels in fixed mode, the 800 x 983 image seen on the
  beamline on 2026-11-12), StartY 151, EndY 950 and NoSlices 800 (angle). Before: StartX 151, EndX 950, so the
  energy window was cut and the angle window never set.
- 2D size check: the energy channels are EndX - StartX + 1 of the window the scan sets (983), as before this
  morning; NoSteps only when the scan sets no X window.

Focus Scan (owner): the piezo axis that is not scanned is set to a fixed value.

- *Scan limits* has **PI X fixed** and **PI Y fixed** (filled with the piezo as read when the window opens) and a
  button **Set PI X / PI Y now...**: scanning PI X it sets PI Y, scanning PI Y it sets PI X, scanning S-Z both,
  through Python Control's set-point write (one confirmation box per axis, current -> new; nothing while a scan
  runs; limits checked). The scan itself does not move the piezo: a first version set them before the first point,
  with 150 as default, and took the beam off the point the fine SPEM had found (seen in the Assistant's twin test).
  The field of the axis being scanned is greyed (Python Control's style: a disabled text field now looks disabled).

Targets & positions and ARPES viewer (owner): every move started by a person is confirmed where it is started; the
agent window (the AI assistant is frozen) is not used.

- **Go to position… asks in a confirmation box** (the steps in their safe order, now -> go to -> change; *Move* /
  *Cancel*, Enter = Cancel) and then runs, with **Stop** beside the button while it moves. Before, it put the move
  in the approval queue and waited for the agent window, which on srv never came up (the AI assistant card is
  hidden there and the window opened only through ARPES viewer's link): there was no button to confirm. The safety
  plan (order, limits, anti-collision after every step) is unchanged; a refused plan asks nothing.
- **The three rows above Go to position:** *now* green, read from the motors every second in a thread while the
  window is shown; *go to* white, in bold; *change* without a frame, on the window's background, a change in bold
  red.
- **ARPES viewer's SPEM button** is now *Cursor → Targets & positions*: the positions computed from the file's data
  go to Targets & positions only. ARPES viewer's answers (SPEM cursor, Line → SRn, Cursor → lens axis) are no longer
  written into the set-point fields of Motor positions, from where a *Set* moved a motor without the Assistant's
  safety checks.

First real SPEM on srv (owner): no live data in the Data viewer, and the scan slower than before.

- **No live data in the Data viewer (fixed):** the Beamtime Assistant pointed Python Control's live folder
  (`engine.LIVE_DIR`) at `<data folder>/assistant_scans/_live` when it started. Since Data acquisition runs inside
  the Assistant (2026-12-02), every scan started there wrote its live data into that folder, while the Data viewer
  (a program of its own) reads `programs/python_control/scan_results/_live`. It was not about the 20 slices: every
  scan of Data acquisition in the Assistant had it. The Assistant now moves only its result files
  (`engine.RESULTS`), never the live folder. `ANTARES_LIVE_DIR` (read by the engine, the Data viewer and the
  acquisition monitor) gives the tests their own live folder. Test: `beamtime_assistant/tests/test_live_folder.py`.
- **Scan speed, measured from now on:** the scan log gives, after points 1 and 10, every 100 points and at the end,
  the mean time of a point split into moves, the analyser (against the time set, Frames x NoScans), the image read
  (with its size), the live frames, saving, and the rest (`engine.PointTiming`). Expected main cause, to confirm with
  this line: since this morning every point reads the whole detector (800 slices, about 3 MB through Tango from the
  analyser PC), 40 times the image of 20 slices on the analyser.
- **Less per point:** SPEM / Focus read no image while a point integrates (each read was the whole image, for a
  cut seen a second; the final cut of every point is still shown; `analyser.live_image_in_raster`, default false);
  the image is converted from Tango's lists to one array once (`analyser.as_counts`, counts kept exact) instead of
  three times (about 50 ms per point at 800 slices).

- **Every analyser scan sets the whole detector first** (`detector_home` of `config/acquisition.json`: StartX
  151, EndX 950, NoSlices 800, all three the angle direction), once, with the analyser settings of its first
  acquisition (each write takes 0.5 s), whatever was left on the analyser; the analyser test run too. A window
  the scan's parameters name (API) replaces it; without `detector_home` the window is left as it is.
- **Slices saved in the file** (SPEM, Focus: default 20; Motor scan: default All): the angle slices of each
  cut are combined (summed) to this number when a point is saved (`generic.combine_slices`; the angle scale in
  the file follows, at the centre of each group). The analyser measures with all its slices. Before, the size
  check of 2D scans told the user to set NoSlices = 20 on the analyser itself.
- **2D size check:** counts the slices saved, and takes the fixed-mode energy channels from NoSteps (1000 when
  unknown) instead of EndX − StartX + 1, which is the angle direction.
- To check on the beamline: the three values of `detector_home`, and NoSteps after a fixed-mode acquisition.

## 2026-12-02

The NeXus files complete; EDC scans readable; the Beamtime Assistant the place of a beamtime.

- **NeXus files: the positions not scanned** (issue "Auto Exp. Log: fine_x / fine_y empty when PIX / PIY are
  fixed"): every entry now has the beamline's state at the start of the step in COOX's layout
  (`nexus_file.snapshot`): every motor of `motors.axes`, the piezo stage, the photon energy, the sample
  temperature, the ring current, the polarisation; `center_ke` with the region settings (the form's
  `position` / `enabled` no longer). A position the scan sets replaces the one read.
- **EDC scans:** the EDCs are kept only for scans without a cut (beside a cut they were the cut summed again).
  A two-axis EDC scan (EDC-based SPEM) keeps them on the grid `pythoncontrol/edc` [x][y][energy] (they were
  flat, in the order measured, and read by nothing); the motors' read-backs (`x_read` / `y_read`) are no
  longer written as sensors.
- **ARPES viewer 1.4.0** (upstream, synced): EDC scans open as `<entry>#edc`, a cut motor × energy for one
  axis, a map x × y × energy for two; k conversion and the Fermi tools refuse data with no angle or energy
  axis. Earlier the same day, 1.3.6: windows open where they were last put; *Line at an angle* measured from
  the vertical.
- **One-key positions and homing:** a motor in DISABLE (cooling) is waited for (at most 600 s), one in OFF is
  sent On; an Edit button beside every one-key button (staff); one-key homing for the devices COOX describes.
  Photon-energy-dependent scans greyed ("Waiting for calibration") until the optics are calibrated against hv.
- **Beamtime Assistant:** Data storage (the data connection to the Ruche project folder) at the top of its
  main panel; Data acquisition runs inside it and uses that connection; Current optics (zone plate + OSA /
  capillary / macro mirror, also used by the anti-collision check); Samples & devices from a sample config of
  the connected folder; Targets & positions with Go to position.
- **Documentation** moved to `docs/` (the technical document of both programs, the user guide);
  `programs/beamtime_advisor` renamed `programs/beamtime_assistant`.
- **Review of the files unchanged for more than two days:** outdated ones removed (the Chinese copy of
  ACQUISITION_MODES, Python Control's old handoff, Windows shortcuts and `python_path.txt`, made by
  `Setup_Python.bat` on each PC), the rest brought up to date. Upstream: only ARPES-viewer and
  ANTARES-stage-alignment.

## Up to 2026-12-01 (summary of HANDOFF.md)

From the original programs on the servers to Data acquisition tested on srv12.

- **Servers** (up to 2026-11-29): the Python 3.6 + Tk version removed; the original programs (PyQt5) run in the
  conda environment `antares` (Python 3.12), made by `install.sh`; `check.sh` writes a read-only report;
  `site/sitecustomize.py` holds the servers' specifics.
- **Hardware access** (2026-11-30): with the access switch on WRITE every hardware control is open (the
  Beamtime Assistant's moves and scans still checked and approved); `error_logs/` and `operation_logs/`
  (one file per day); New value then Go.
- **Data acquisition** (2026-11-30): one generic scan (`generic.py`), every scan window a form of it; Motor scan
  on S-Rn / S-Rz keeps the same sample point; before every scan: limits, anti-collision, size of 2D scans,
  VS.10; a Setup choice (normal / beam without optics / test without beam); Scan sequence; vacuum colours as
  COOX (Tango quality). Every real scan writes a .nxs file point by point from a background thread to srv5,
  as the data recorder did (`test_data/` when srv5 cannot be written).
- **After the scan tests on srv12** (2026-12-01): a motor in DISABLE is waited for instead of failing the scan;
  the Data viewer one pixel per point with the read-back positions; remaining time and end time shown; the
  analyser settings of a scan window taken from the analyser; scan ranges centred on the position now; the
  parameters remembered.
- **Server tests:** one double-click each (`tools/server_test.sh`, `tests/scan_tests/Test_*.sh`), reports in
  `reports/`.
