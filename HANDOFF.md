# Handoff: srv11 / srv12 (state of 2026-12-26)

What is still open: the checks to do on srv11 / srv12 and the questions not decided yet. What was done, and why, is in
CHANGELOG.md (newest first); how things work is in the READMEs and `docs/`. Remove an item here once it is checked
or decided (owner, 2026-12-14: "delete what is solved").

**Rules from the owner: after every update, merge into `main` (and push). Every test on the servers is ONE
double-click (desktop icon "ANTARES server test" = `launchers/Server_test.sh` -> `tools/lib/server_test.sh`); it asks
what was seen and writes `reports/<test>_<server>_<time>.txt`; the owner uploads the reports; then fix and merge.**

## 1. To check on srv11 / srv12

**Scan timing file (2026-12-16):** if the Python Control tests were run on srv11 / srv12 after today's updates, look
at `~/.antares_supervision/scan_timing.jsonl`: lines whose "backend" is not "tango" came from tests (fixed since):
remove them.

**Two server tests waiting (updated 2026-12-25), one double-click runs them ("ANTARES server test"):**
- `test_m1a_lock.sh` (WITH beam; without, it only checks that nothing moves).
- `test_scan_timing.sh` (`analyser` Fixed / Swept part only — waiting until the analyser returns from maintenance; motors-only part done srv12 2026-12-18).

**Time budget and SPEM Estimated time (updated 2026-12-18):** once the analyser is back, compare Map/Cut "Time budget" (minutes, Fit changes Nb scans, step time kept; DeflX asked first) and SPEM live "Estimated time" against real scan durations. Every real scan adds a record to `~/.antares_supervision/scan_timing.jsonl`.

**MEASURE THE GOLD FERMI-EDGE CALIBRATION (2026-12-16, owner's next step):** on gold, with the lens mode and pass
energy of the photon-energy scans, the kinetic energy of the Fermi edge at several photon energies over their
range; write them in `programs/python_control/config/acquisition.json` `photon_energy_calibration.points`
([[hv, E_F kinetic], ...]). Until then the box "Use the gold Fermi-edge calibration" of the Photon Energy scan is
refused; the window follows hv - hv initial. Also check on a first Photon Energy scan that the window moving with hv
keeps the Fermi edge in view.

**Scan range from the Data viewer (2026-12-16):** on a SPEM in the Data viewer, "Next region (box)" / "Focus line",
draw, "Send parameters to scan": the SPEM / Focus window of Data acquisition must be filled with it and shown
(nothing moves); a Focus image now has ZP S / CAP S vertical: is it the way it should be?

**Focus scan, recommended focus (2026-12-16):** after a real Focus scan across an edge, the Data viewer puts the
cursor on the recommended optic position: does it agree with the eye / a SPEM there? Then "Refine around the focus" (the finer Focus scan around it; the value
to 0.01)? (Profiles that are neither an
edge nor one small feature may fool it: the edge widths of every step are in the viewer's log.)

**M1A correction test (2026-12-16): double-click "ANTARES server test" (`tools/test_m1a_lock.sh`), WITH BEAM**, no
scan running: it MOVES M1A (reference +-20 UU, an offset of 20 / 40 / 80 UU, the correction) and puts it back; upload
`reports/m1a_lock_<server>_<time>.txt`. Without beam it only checks that nothing moves (run it again with beam).

**Map/Cut "Add viewer cursor" (2026-12-16):** open a SPEM in the Data viewer, click a point, press
the button in Map/Cut: the row must be that point (fine: PI X / PI Y; rough: S-T / S-Z, PI at 150).

**Automatic corrections during long scans (updated 2026-12-26, NOT VERIFIED):** with beam, on a Map/Cut at 1 to 3 piezo
points (`P1..P3`, coarse stage fixed): (1) tick "Keep intensity (M1A)", set `position_lock.m1a.check_every_s` low for
the test; check that diode C05 is read without moving anything, that the short M1A scan (7 x 20 UU) is a sensible size
and that the diode comes back to the reference (compare with a Beamline Alignment scan); then the photon energy:
does moving M1A shift it (Fermi edge)? (2) "Keep sample point (drift)" + "Reference SPEM ..." is offered in the UI
(`position_lock.drift.offered` true; grouped separately from M1A) with Normal / Beam clean / Beam damage modes,
perpendicular reference boundary lines (60-120 deg, e.g. gold pad corner), and multi-point tracking (up to 3 piezo
points sharing one rigid drift vector, with independent per-point hop offsets). On the first beamline check: choose a
fine SPEM with contrast, mark 1..3 points (and optionally draw 2+ perpendicular edges across a gold pad); move PI X by
+3 um by hand between two checks: the next check must bring it back (sign of the correction), and the note must name
the two points. Open: the piezo's own hysteresis/repeatability after a check and when switching between P1..P3.

**Trend chooser (2026-12-16):** open Trend from Python Control on srv11 / srv12: the "what to read?" window, then the
ATK Trend with the chosen file (the Keithley trends: their devices were not in the Tango library on 2026-12-07).

**Servers survey (2026-12-16, open staff check):** srv5's TangoTest/1-3 are stopped (the test alarms of ALARM.1 then
stay active), the other stopped servers (srv5, srv7, b1302-pci1h) and the hosts that do not answer (antares-pc1-3,
b1303-srv2): known to the staff, or to look at?

**Alarm emails (2026-12-16):** wait for colleagues to confirm they received the review sent 2026-12-16 13:48. Optional
cleanup on srv12: two stuck test emails to %DING in postfix queue (harmless; root could run `postsuper -d ALL`). Idea
(owner): notify a user by email when a scan finishes in Data acquisition.

**Alarm system (2026-12-16):** to decide with Stephane (owner of the alarm devices), then edit in Jive and Init
(pre-edit backup on shared home: `~/.antares_backups/alarm_config_2026-12-16_125936.json`): against the bursts
`AlarmThreshold 3` and `MaxMessagesPerAlarm 3` (and `AlertOnRecovery` True or False); alarms for the empty devices
(main chamber pressure, temperatures); the NaN gauge `i12-m-cx1/vi/jaull.4`; `Thrue` on MAINCHPRESSURE;
TangoTest/1-3 stopped (ALARM.1). After the edit, run `tools/archive/test_alarms.sh` (and `tools/archive/test_servers.sh`
for a fresh backup). Not decided: an alarm line in Python Control (read only).

**Stability check (2026-12-15):**
- The next time the PREVAC stage stops by itself while COOX moves it: note the time and read the axis's Status in ATK
  at once (limit switch, motor off, controller error); `operation_logs/` of that day shows whether a program of this
  repository sent anything then (it keeps one week: the first incident was older).
- A real scan: the log lines CONTACT LOST / contact back if they occur (how often, how long).
- Not decided: the home folder (NFS hard mount, its own server) holds the scan lock, the logs, `scan_results/_live`
  and the first rescue folder (`test_data/`): if that server hangs, the programs hang with it. Moving the live folder
  and the first rescue folder to a local disk (`/var/tmp`) would remove that for scans; then srv11 could no longer
  show srv12's live scan. Owner to decide.

**Agents and Data acquisition (2026-12-16; simulation only so far):** before `agent_control_enabled` is set on a
server: (1) with Data acquisition open, `python -m mcp_server --list-tools` and one read tool through the MCP
server (e.g. `get_acquisition_state`) show the program's state (reply `_program: Data acquisition (pid ...)`); (2) a
write of a stage motor through the API is refused by the anti-collision check where the window's scan is (needs the
real positions); (3) a small local model (llama.cpp on a server PC or the analyser PC) with
`python -m mcp_server.local_chat --once "..."`: which requests it gets right, which come back as options.

**The Beamtime Assistant's AI and Data acquisition (2026-12-17, owner: the AI uses Data acquisition; twin only so
far, the AI assistant hidden on the servers):** when the AI assistant is opened: `acquisition_scans` lists the scans
with the parameters last used; `propose_acquisition_scan` waits in the agent window (also at L2); approved, the scan
runs in the Data acquisition of the main panel (its window, the Data viewer, Data storage); the agent's STOP stops it.

**No hand moves of the main chamber motors during a scan (2026-12-17, `scan_guard` of config/acquisition.json):**
while a scan runs on srv12, on srv11 (and on srv12 in another program) set a main chamber motor in Main Chamber
Positions: refused with the scan named, nothing sent; STOP of the group still sent; a slit motor (Beamline optics)
still allowed; Go To Remove Sample and the Assistant's Go to position refused; everything allowed again after the
end.

**Beamtime Assistant, AI assistant / agent / twin windows (2026-12-15, hidden on the servers):** nothing to check
there unless the AI assistant is opened to users; then: the agent waits while Data acquisition scans on the OTHER
server (its line "waits: a scan runs in another Data acquisition program").

**Python Control, tab layout (2026-12-14; `"ui_layout": "windows"` in config/settings.json gives the former layout):**
- Every page fits the real screen (the widest, Main Chamber Positions, 1673 px beside the 206 px list); the cards of
  the overviews (3 a row) and the Back button (top right) are easy to use; the readings (green) are clear on the
  servers' screens; nothing cut or behind a scroll bar in the windows of their own (Analyser page, Data format).
- Staff mode shows the staff entries; during a scan the measurement entries are greyed as their cards.
- Reading speeds: the motors of Main Chamber Positions follow a move every second; the pressures of the vacuum page
  update every 10 s (3 s for the main / prep chambers); the Tango load stays reasonable.
- Scan locks: with Data acquisition open on srv11 AND srv12, a short scan on one: on the other the measurement
  entries, Data format, every input (try the wheel on an analyser drop-down) and Data storage are greyed out, STOP
  SCAN usable; everything back after the end.

**Beamtime Assistant:**
- Current optics = Zone plate + OSA, then Targets & positions with no sample configuration: the plate is asked, the
  configuration is the zone plate's (its name in the window) (2026-12-14).
- Quick rotation: Read the motors now -> save the sample found: the saved file in the project folder; Stage & Optics
  brings that sample back onto the beam (2026-12-11).
- Closing with a project connected: *Close, keep the project*, start again, type the password, the same folder (no
  folder window); *Disconnect* then a restart: nothing reconnected (2026-12-07).
- Targets & positions, Go to position…: the confirmation box, a real move and Stop, the "now" row following the
  motors (2026-12-03).
- Motor positions from the Assistant on another desktop than the main panel opens there and closes with it
  (2026-12-03).
- With the access switch on WRITE: connect a proposal, open Data acquisition from the Assistant, a scan writes to
  Ruche; Current optics read by a Motor scan's anti-collision.

**Data acquisition:**
- Data format: *Read now* (tc.2, ring current), the sample temperature *At every point*, Save, a short Map: `data_13`
  in the file (and in ARPES viewer as a sensor channel); *COOX's list* in both tables, *Read now* (every value read?)
  then a short Map: the time per point ("recorded") and at the start of a step; *Browse...* opens quickly; then
  *Default* (2026-12-07). ARPES viewer 1.4.0: the *Per-point values* table with such a file.
- Restart the scan after a beam loss (check box, off by default): never tried with a real beam loss. Note the front
  end's state at the next loss (expected DISABLE, or current < 200 mA), then a scan with the box ticked.
- PI X / PI Y settle time, WITH BEAM: a SPEM 0 / 300 / 10 over a sharp edge; the first column after each line return
  against the others (shifted or blurred: raise base_s / per_um_s). `tools/archive/test_pi_timing.sh` can be run again.
- SPEM speed (slower than COOX at the first real SPEM, 2026-12-03): send the scan log lines *time per point (mean of
  N)*. If *image read* (800 x ...) or *analyser* well above *(set ...)* dominates, the 800 slices of `detector_home`
  cost the time; the owner decides (whole detector, or fewer slices on the analyser for SPEM / Focus). The Analyser
  page with *Live* reads the whole image every second, scans included.
- Detector window before every analyser scan (`detector_home`: StartX 252, EndX 1234, StartY 151, EndY 950, NoSlices
  800): the five values, and the image 800 x 983 after a scan. SPEM: the live points in the Data viewer.
- Data viewer pictures against ARPES viewer (a real SPEM and a Focus scan), and one *Go to ...* of a chosen point.
- Beamline scan (staff): a short 1D scan of a beamline-optics motor (e.g. M3Z) with the two photodiodes: MOVING
  during a move, "back to the start"; then Mono energy / exit slit as axes, the MCP as detector, the file in ARPES
  viewer (Diode C05 / CX0 names) (2026-12-11).
- L4MSpat5: a short Map/Cut with DeflX fixed: XScaleName read as 'Y Position(mm)'? the Data viewer's label? (ARPES
  viewer labels it "Position along slit (mm)" and refuses the k conversion) (2026-12-11).
- NeXus files: whether the motors' `position` must have the `offset` taken off as COOX's files; the polarisation once
  an undulator is selected.
- An axis that went OFF is switched ON by the scan (`On` command): that this brings a PowerPMAC axis back to STANDBY.
- Photon Energy Scan: writing `exitSlitAperture` during a scan (moving states, time) before the first slit points.
- SigRay vs MCP for real (camera Start / Stop, two new frames per point, the intensity); VS.10 Open from the box;
  a rotation keeping the sample point on a real sample (focus on the plate). ScanServer mode (`points_by`) never tried.

**Python Control panels:**
- Motor limits (staff): switch on, Save, type a value outside in Main Chamber Positions (refused, nothing sent),
  switch off. The owner or staff to give the limits that neither Tango nor COOX has (29 of 47 values) (2026-12-11).
- Undulator panel: select HU256 and back to HU60, currentConfiguration follows (`ChangeConfiguration` HU256 = 1,
  HU60 = 2); a locked undulator: the configuration changes and a message says to call the control room (2026-12-04).
- One-key homing: every procedure's first real run with an expert watching.

## 2. Not decided yet

- S-T `DISABLE` lockout (2026-12-18): check with SOLEIL motion/ECA staff whether the controller PLC / driver lockout on
  `pbr/ca/bai.1317-mos.2` `Motor[10]` (which enters `DISABLE` after every move, 20–29 s mean, not thermal I2t) can be
  safely shortened.
- ZP for photon-energy-dependent scans: the zone plate calibration against hv (ANTARES-stage-alignment
  `configs/optics_vs_hv.json`, then `optics.ZP.available` and the ZP S follow-up); HU60 vs HU256 (COOX's scanHU256
  moved only the mono for HU256); the optics set-up (M1 2.5 / 5 deg, grating) over the energy range.
- Data writing from srv11 / srv12 (decided 2026-12-01, srv5 short of memory): watch the free space of the spool
  (staging of proposals) and the gzip CPU on srv11 for SPEM with 800 slices.
- Salsa features kept for later (`docs/python_control/SALSA_REFERENCE.md` section 2): motor vs diode / Io scans,
  mono x undulator maps, gas cell, XIA, MCP ROI counters / parser for SigRay vs MCP. Not wanted now (owner 2026-12-16).

### Pending hardware-sensitive items & local-LLM roadmap (2026-12-26 audit; full details in `docs/PENDING_HARDWARE_AND_AI_ITEMS.md`)

**Hardware-sensitive bugs / edge cases to decide and verify on srv11 / srv12 (deferred — not modified in the 2026-12-26 software pass):**
- **[HIGH] Photon-energy / undulator wait** (`beamtime_assistant/control/beamline.py` `set_photon_energy`): verify actual `State()` transitions of `i12-m-c04/op/mono1` and `HU60`/`HU256` on 5 eV and 40 eV steps to check whether transient `STANDBY`/`ON` or settling delays need an extra post-write `MOVING` wait.
- **[HIGH] MBS analyser stall / timeout recovery** (`python_control/acquisition/analyser.py`, `mbs_tcp.py`): verify `Stop` and recovery behaviour on `GenAcqTE.vi` if an acquisition hangs or drops a TCP reply, ensuring the analyser is not left in `RUNNING` or `OverRange`.
- **[HIGH] Coupled-axis move ordering & anti-collision clearance** (`acquisition/preflight.py`, `beamtime_assistant/control/safety.py`): any changes to `S-N` retract/approach order or trajectory sampling density require live beamline geometry verification.
- **[HIGH] Undulator polarisation writes** (`acquisition/engine.py` `set_beam`, `config/acquisition.json` `polarisation`): live write semantics, `MOVING` duration, and interlock behaviour on `HU60`/`HU256` have not been tried yet.
- **[MED] Exclusive-group interlock (`HU60` / `HU256`) cross-process locking** (`tango_access/interlock.py`): check `fcntl.flock` behaviour on the shared NFS home folder between `srv11` and `srv12` before adding file locks around state-file updates.
- **[MED] Tango `DeviceProxy` eviction & poller retry bounding** (`tango_access/backend_tango.py`, `poller.py`): verify clean proxy recreation after Tango device-server restarts on `srv11`/`srv12`.

**Hardware-sensitive performance optimizations (deferred):**
- **[MED] Batched `DeviceProxy.read_attributes()`** (`tango_access/poller.py`, `acquisition/analyser_readout.py`): test on live `i12-m-cx1/ex/mbs` (`GenAcqTE.vi`) whether a single invalid/unserved attribute fails the whole batch before enabling batched reads.
- **[MED] ScanServer / hardware-triggered fast SPEM** (`acquisition/scanserver.py`, `generic.py`): evaluate hardware stepping for `PI X`/`PI Y` to cut per-point Python overhead (~0.15 s/pt).

**Future features for local small-LLM (7B–32B) autonomous experimentation (to design / prioritize):**
1. **Structured Experiment Recipe DSL & end-to-end dry-run validator**: let the small LLM emit a single schema-validated multi-stage plan (`locate -> focus -> Fermi map -> cuts at P1..P3 -> hv series`) checked for limits, anti-collision, duration, and Ruche storage before one human approval.
2. **Read-only deterministic ARPES / SPEM quality-scoring tools (< 300 tokens)**: Fermi-edge fit (`E_F`, FWHM, SNR), focus-edge sharpness metric, band/symmetry SNR sufficiency score, and `OverRange` saturation detector so the small model does not rely purely on vision tokens.
3. **Small-model guardrails & loop recovery in `Runner`**: structured self-correction hints on tool errors (allowed enums/ranges), repetition/loop detection escalating to `ask_user`, and a compact persistent experiment memory injected after context trimming or target resets.
4. **Multi-point (`P1..P3`) drift integration in `beamtime_assistant` / MCP**: expose `sample_points` (up to 3) through `propose_acquisition_scan` and `Service.scan_start`.
5. **Automatic anomaly watchdog**: auto-pause the AI runner on ring-current drop, vacuum alerts, `OverRange`, or `>= 3` consecutive failed drift checks and notify the operator.
6. **Offline mock-beamline benchmark harness**: 10–20 deterministic scenarios to benchmark tool-call accuracy, safety refusal compliance, and token usage across candidate local models before deploying on `srv11`/`srv12`.


## 3. Facts about srv11 / srv12

- Printing (srv12, 2026-12-16): CUPS, one queue `antares-printer1` = the HP Color LaserJet Enterprise M554 (lpd,
  Generic PostScript driver), no system default; the account's `~/.cups/lpoptions` names `antares-printer1-helium`,
  which does not exist (`lpoptions -d antares-printer1` would fix it; not done by any program).
- CentOS 7.9, glibc 2.17, 64 cores, 32 GB. Home `/home/experiences/antares/com-antares` on NFS, **shared by srv11
  and srv12** (one installation serves both). `TANGO_HOST=tangodb:20001,tangodb:20002` (srv2).
- conda: `/usr/Local/miniforge3/bin/conda`, **not on the PATH** of a script; channels from the SOLEIL mirror
  (`https://condaforge.synchrotron-soleil.fr/...`); envs in `~/miniforge3/envs`. IT's environment
  `~/miniforge3/envs/taurus`: **do not touch it**.
- **The login profile sets** `PYTHONPATH` / `LD_LIBRARY_PATH` to `/usr/Local/pyroot/...` (Python 3.6): they break numpy
  of any conda Python. `run.sh`, `install.sh` and `check.sh` clear them for our programs only.
- Network: github.com through `proxy:8080`; pypi.org and conda.anaconda.org refused (conda only, from the mirror).
- Display: X server of the PC (`DISPLAY=172.19.24.x:0`, a TCP display), 3840x1080, 96 dpi, software OpenGL; the
  "qglx_findConfig" / "Session management" warnings are harmless.
- Ruche: NFS v3 sec=sys; the proposal folders `antares-users/<proposal>` (rwxrwx---, group g<proposal>) are closed to
  com-antares: every access goes through the helper started with su as the proposal account (`ruche_link.py`).
  com-antares writes `antares-soleil/com-antares` directly. srv11 / srv12 reports of 2026-12-01 10:49 and 11:36
  (Ruche access tests) contain people's names and folders: never upload them to GitHub as they are.
- PowerPMAC axes are DISABLE for a while after a move (cooling): ZP S 1-5 s, S-T 43-67 s; the scans wait (a rough
  SPEM with many lines takes long: use few lines, or PI X / PI Y).
- TangoRoot: `/usr/Local/TangoRoot` (ATK 9.3.31 in share/java); the ATK Trend starts with `bin/linux/atktrend`.

## 4. Maintenance

After an upstream change (only ARPES-viewer and ANTARES-stage-alignment, UPSTREAM.md): with their checkouts next to
this repository, `programs/beamtime_assistant/devtools/sync_upstream.py --only viewer` / `--only stage`, and for
ANTARES-stage-alignment also `programs/python_control/tools/sync_stage_model.py --stage <checkout>`; then the tests,
commit, merge into main.

Technical documents (three parts since 2026-12-17, `docs/technical/README.md`): Part 2 (`content_ui.py`) with every
new, removed or moved function; Part 1 only for architecture, deployment or hardware procedures; Part 3 when the
AI assistant work resumes. `cd docs/technical/tools && python build_pdf.py`.

## 5. Rules

- Owner's way of testing (2026-11-30): every test on the servers is ONE double-click: put it in
  `tools/lib/server_test.sh` (desktop icon "ANTARES server test", `launchers/Server_test.sh`); it asks at the end what
  was seen and writes `reports/<test>_<server>_<time>.txt`, which the owner uploads to GitHub `reports/`. `tools/`
  holds only the file of the current test; a test done moves to `tools/archive/`.
- `programs/python_control` and `programs/beamtime_assistant` ARE the sources, edited here (CLAUDE.md, UPSTREAM.md);
  the Assistant uses Python Control where it is. Upstream: only ARPES-viewer and ANTARES-stage-alignment, copied
  here. Server specifics stay in this repository's own files (`site/sitecustomize.py`, `run.sh`, `launchers/`).
- Numbers in the standard format (`1234.5`), never the system locale. Repository and documentation in English.
- Owner's requirements for the windows of Python Control (2026-11-24; layout changed 2026-12-14): the main panel and
  Data acquisition are each ONE window, as COOX: the list of pages on the left, the page on the right with a Back
  button at its top right (on a page opened from another page "<- <that page>"), an overview of cards (3 a row: main
  panel 3 x 2, Data acquisition 3 x 3) filling the width, height proportional to the width, a click on the card opens
  it; the Analyser page, Data format and the Data viewer are windows of their own; only the page shown is read. No
  long explanatory texts on the pages: what the README or the user guide says goes into tooltips. Reading speeds:
  motors of the main chamber 1 s, the other motors and the valves 2 s, vacuum gauges and pumps of the beamline 10 s,
  of the main and prep chambers 3 s. Closing a window closes its child windows. Every Set and one-key action asks
  first, with the current and the new value; a settable value has two columns (reading, then input + Set). An ATK
  button beside every device that can be driven (no Details window); reading boxes aligned, same width, right
  aligned; Init only on the Homing page. STOP buttons red, large, one per group; two emergency buttons in the title
  bar (Close front end > Stop all motors > everything else), hidden on the pages that move no motor (Vacuum,
  Undulator, the chamber pages, Trend). No state composer or attributelistwriter shown; names as on the COOX screens;
  Qt layouts, no fixed coordinates. Opening a card of Data acquisition never runs a dry run or a scan. During a scan
  (of this program or of another one) every input, Data format and the data connection are locked. HU60 / HU256
  exclusive; the Homing texts stay word for word. After every step: update the documentation, remove what is done and
  the files and logs of no use; answers to the owner in Chinese; a conclusion not verified is said to be a guess.
- Safety: Tango read only by default; writing only with the access switch on WRITE (`launchers/Access_switch.sh`,
  `~/.antares_access`), and then through Python Control's own confirmations, or for the Beamtime Assistant through
  its safety checks and approval queue (its own Motor positions / Data acquisition windows stay read only).
  On READ (or no switch) the assistant is forced read only with agent control off, whatever its assistant.json.
- Work on a `claude/...` branch, then merge into main (after every update, owner).
