# ANTARES Beamtime Assistant — user guide

*Version 0.7, 7 December 2026. The screenshots were taken on the digital twin (`twin/screenshots.py`) and in Python
Control's simulation (`tests/test_ui_panels.py --shots`, `tests/test_viewer.py --shots`) on 7 December 2026.*

The Beamtime Assistant puts together, for a nano-ARPES beamtime at ANTARES, the parts of three programs you
already know:

| You do | With | Comes from |
|---|---|---|
| connect the project folder (Data storage), choose the optic in use (Current optics) | the top of the main panel, the Current optics card | ANTARES Python Control, the assistant |
| choose the sample configuration prepared in QuickAlignment, correct SN by eye | QuickAlignment's Samples tab (display only) | ANTARES-stage-alignment |
| bring targets onto the beam, rotate a sample; go to that position | QuickAlignment's Stage & Optics and Rotate sample in Targets & positions | ANTARES-stage-alignment, the assistant |
| look at SPEM images, maps, cuts | ARPES viewer (experimental version) | ARPES viewer |
| read the stage, the optics, the undulator and the beamline optics | Motor positions, Undulator, Beamline optics | ANTARES Python Control |
| prepare and follow the measurements: analyser, Motor scan (any 1-2 axes; S-Rn / S-Rz keeping the same sample point), Map/Cut, Photon energy, SPEM, Focus, Beamline alignment, SigRay vs MCP (capillary alignment), scan sequence, Data viewer | Data acquisition | ANTARES Python Control |
| go to what you see on an image | the Data viewer's *Go to …* (Data acquisition), *Read the motors now* / *From a previous scan…* in Targets & positions | ANTARES Python Control, the assistant |
| start and find everything | the main panel | the assistant |
| let a local model or an AI app run the routine loop (optional) | the main panel's **AI assistant**, the agent window | the assistant |

**What moves the beamline.** Motor positions is always read only (it reads the beamline, or the experiment info of
the file you are looking at). Two things can move motors, both only while the access switch of the servers is on
WRITE: **Go to position…** in Targets & positions (planned by the safety checks and approved by you in the agent
window, section 5) and the scans of **Data acquisition** (Python Control's own checks and confirmations, section 8b).
The AI agent never acts without your approval (section 9).

Contents: [Start: the main panel](#1-start-the-main-panel) · [Data storage and Current optics](#2-data-storage-and-current-optics) ·
[Samples and devices](#3-samples-and-devices) · [The beamtime screens](#4-the-beamtime-screens) ·
[Targets & positions](#5-targets-and-positions) ·
[Example: finding a sample, step by step](#6-example-finding-a-sample-step-by-step) · [Undulator and beamline optics](#8-undulator-and-beamline-optics) ·
[Data acquisition](#8b-data-acquisition) ·
[The AI assistant and the agent](#9-the-ai-assistant-and-the-agent-optional) ·
[Example: the routine with a local model](#91-example-the-routine-of-a-target-with-a-small-local-model) ·
[Manual mode](#92-manual-mode-a-pc-without-tango-and-without-data-acquisition) · [The digital twin](#10-the-digital-twin) ·
[Settings](#11-settings) · [When something goes wrong](#12-when-something-goes-wrong)

## 1. Start: the main panel

Once:

```bash
pip install -r requirements.txt
```

On the beamline servers: the desktop icon **Beamtime Assistant** (`launchers/BeamtimeAssistant.sh`). Elsewhere
double-click `BeamtimeAssistant.pyw`, or:

```bash
python -m beamtime_assistant
```

(from `src/`, or after `pip install -e .`). `--tango` reads the beamline (read only); the digital twin has its own
program (section 10).

The program opens **one window, the main panel**: at the top **Data storage** (the project folder), then the same
cards as Python Control's main panel, one for each part of the Beamtime Assistant.

![The main panel](images/00_main_panel.png)

(The screenshot is the digital twin's program, which adds the **Digital twin** card, section 10; with the twin no
connection is needed, so a local data folder is shown under Data storage.)

| Card | Opens |
|---|---|
| **Current optics** | no window: the focusing optic in use, for every program (section 2) |
| **Samples & devices** | a sample configuration from the connected folder, shown in QuickAlignment's Samples tab (section 3) |
| **Targets & positions** | QuickAlignment's Stage & Optics and Rotate sample; Go to position from there (section 5) |
| **ARPES viewer** | the experimental version, with the project's files (section 4) |
| **Data acquisition** | Python Control's Data acquisition, in this program (section 8b) |
| **Motor positions** | Python Control's Main Chamber Positions, read only (section 4) |
| **AI assistant** | its own window, apart from ARPES viewer: monitors all the cards, the prompt and steps of the agent (section 9) |

**Until the project folder is connected** (Data storage), *Samples & devices*, *ARPES viewer* and *Data
acquisition* are greyed out (on the beamline servers; elsewhere no connection is needed). *Targets & positions* opens at
any time: without a sample configuration it has only the quick sample rotation (section 5); once one is chosen in
Samples & devices the bottom left of its card shows, in blue, which one: `<sub folder>/<file>.json`.

Every window is a child of the main panel:

- **Closing the main panel closes all of them**, ARPES viewer and Data acquisition included, stops what they
  read, ends the data connection and frees their memory. It asks first when something is open (and says so when
  a scan is running: it is stopped); it sends nothing to the beamline. Datasets computed in ARPES viewer and not
  saved are lost.
- **While a project is connected, closing always asks**: *Close, keep the project* (the next start goes back to the
  same project folder and folder of the new files: `com-antares` at once; a proposal as soon as its password is
  typed in Data storage, since the password is never stored), *Close and disconnect* (the project is forgotten, as
  with the *Disconnect* button) or *Cancel*. A program that stopped without closing (a crash) also goes back to its
  last project at the next start.
- **Only one main panel exists.** Double-clicking `BeamtimeAssistant.pyw` again, while it is open, brings the open
  one to the front instead of starting a second program.
- Closing a single window (Samples & devices, ARPES viewer, Motor positions, Data acquisition …) leaves the others
  open; its card opens it again. Closing Data acquisition stops its scan loop (it asks first).

## 2. Data storage and Current optics

**Data storage** (the top of the main panel) is Python Control's data connection, moved here from Data
acquisition: type the project — the proposal number and its password (used once, never stored), or `com-antares`
for commissioning — press **Connect**, then choose or make the folder of the new files inside the project folder on
Ruche. Its light says what the data work is doing (error, a scan running, files moving to Ruche, idle). Connecting is quick:
nothing of the project is read until the folder of the new files is chosen, then only that folder.
**Change folder / prefix…** (the line *New files: …* under it) changes the subfolder of the new files and the start
of their names at any time, **without connecting again** (not while a scan runs: its file goes where it started). This is the
connection Data acquisition's scans write to, and where ARPES viewer's *Quick add* looks. *Disconnect* is there too:
it also forgets the project. Until then the project is the **last project**: at the next start the Assistant connects
to it again by itself (`com-antares`) or shows it with the password field ready (a proposal: type the password,
*Connect*, and the files go to the same folder again, without the folder window). On a computer without Ruche (development, the
twin, manual mode) no connection is needed: a local **data folder** (*Browse…*) is used instead.

**Current optics**: *Zone plate + OSA*, *Capillary* or *Macro mirror*. It is **one setting for every program**
(kept in `~/.antares_current_optics.json`, Python Control's `config/current_optics.py`): QuickAlignment's model in
Samples & devices and Targets & positions (its optic choice there is locked), the optic shown in Motor positions,
and Data acquisition's anti-collision check and the default optic of its scan forms. **Macro mirror means no
optic at the sample**: the ZP, the OSA and the capillary are all in their parking positions. Then no optic body is
in the anti-collision models (Data acquisition's and the Assistant's), *Go to position* moves no optic axis, Data
acquisition's *Current optics* shows the same choice (changing it there changes it here) and its scans run without
optic (unless the test setup without beam is chosen), and QuickAlignment,
which has no model without optic, uses the zone plate's stage constants. It cannot be changed while a scan runs.

The plate can sit **tilted in its holder** (*Plate tilt along u / v*, in degrees: the plate surface rises towards
the analyzer along +u / +v; it turns with SRn and the piezo). The tilt is a property of the sample stage, not of the
optic: the newest tilt measured is used with every configuration, capillary and zone plate (QuickAlignment's
*Configuration…* says where it comes from). The positions, the SN of a height (H) and the starting surface normal of
the Brillouin-zone tools follow the tilted plate; 0 means the plate sits flat. Measured on 2026-11-27 on the gold
lines (−0.26° along u, +1.60° along v); it belongs to one mounting: check it again after the plate is put back in.

## 3. Samples and devices

The samples and devices are **prepared beforehand in QuickAlignment** (ANTARES-stage-alignment: plate photo,
samples, devices, heights) and saved as a sample configuration (a QuickAlignment session, `.json`) into the project
folder. The **Samples & devices** card lists the `.json` files, newest first, with the **sub folder** each one is in:
for a proposal, those of the **whole project** (users often keep their sample configurations and their data in
different subfolders; only `.json` files are looked for, read on Ruche when the card is pressed, and the one chosen
is fetched through the data connection); for com-antares, those of the folder of the new files. Choose one. The plate is the configuration's.

![The sample configurations of the connected folder](images/01_setup.png)

It is then shown in QuickAlignment's window, Samples tab only, **as a display**: no *Add sample*, *From photo…*,
devices, *Delete*, *Default H*, *Save* or *Change plate*, no drawing or dragging on the plate, no editing of the
tables. To change the samples, change the configuration in QuickAlignment and choose it again.

![The sample configuration](images/02_samples.png)

The height correction stays: if a height is not known exactly, use the **Set SN by eye** box — at SRn 120°, SRz
0°, drive the sample's top surface onto the camera reference line, enter the SN read there and press *Set SN by
eye*.

Then press **Samples and devices done**, at the bottom of the same box. It asks whether the sample heights are
accurate:

- **Yes** (e.g. wafers of known thickness): the start positions take SN from H, so the sample is on the analyser
  focus.
- **No**: SN is estimated from the values of *Set SN by eye*.
- **Cancel**: stay in the tab.

(An SN typed but not set is asked about first, as QuickAlignment does.) The plate is saved as
`plate_session.json` in the work folder, the window closes and **Targets & positions** opens on these samples.
Choosing the same configuration again brings back the SN set by eye.

## 4. The beamtime screens

Three windows are used for the rest of the beamtime, each opened from its card of the main panel.

**ARPES viewer**, the experimental version: the program you know, simplified for the beamtime.

![ARPES viewer, experimental version](images/03_arpes_viewer.png)

- Files come in with **Quick add…**; **Rename**, **Save** and **Remove** sit beside it. Double-click a file to open
  it. **Folder…** and Quick add follow the connection of Data storage (the top of the main panel):
  - **com-antares** (or not connected): their windows as always, starting in the connected folder on Ruche
    (the files are opened where they are);
  - **a proposal**: this account cannot read the proposal's folder, so both open the **project window**, read on
    Ruche through the data connection: a **path line** with every folder of the project (choose one, or type part of
    its name), *Up*, *Refresh*; below, the subfolders of that folder (double-click to go in) and its files that ARPES
    viewer reads, newest first (*Every file* shows the others too; a filter by name). One folder is read at a time,
    so a large project stays fast, and a file written since is seen at once. Choose one or more files and *Open*:
    they are fetched from Ruche to srv5 and listed. The window opens again where it was left. **The fetched copies
    are deleted** when ARPES viewer closes, when the Beamtime Assistant closes (or
    the proposal is disconnected), and - after the Assistant stopped without closing (a crash, the server switched
    off) - when it next connects another project. Files of com-antares are never deleted: they are opened where
    they are, not copied.
  One ARPES viewer per server: starting it again brings the open one to the front.
- **One *Tools* column**: E_F (Fermi edge fit, Fermi surface correction), the detector grid, the k conversions,
  the core-level check, EDC / MDC fits, kz, the Brillouin zone overlay. Not here: smoothing, second derivative,
  curvature, stack plots, detector corrections, background subtraction, the 3-D views, the figure composer, the
  crystal and band tools (set in `configs/assistant.json`, section 11).
- Since 2026-12-04 its windows carry **no buttons of the Beamtime Assistant** (the cursor / line buttons that sent
  positions to Targets & positions are removed): the positions of an earlier scan are read in Targets & positions
  itself, with **From a previous scan…** (section 5).
- **No auto-saved copies**: a dataset computed here (a k conversion, a fit …) stays in the list until ARPES viewer
  closes; use **Save** to keep it.
- **Closing ARPES viewer** asks first (computed datasets not saved are lost) and closes its windows; the main panel and the other windows stay open, and its card starts it again.
- It has no *AI assistant*, *Motor positions* or *Targets & positions* button: those are cards of the main panel.

**Motor positions**: Python Control's *Main Chamber Positions* panel as it is (only its title renamed), with two more buttons beside its title, **Undulator** and
**Beamline optics**.

![Motor positions](images/07_motor_positions.png)

- **Where it reads** (`python_control.positions_from` in `configs/assistant.json`, or `--motors file|tango` on the command line):
  `"file"` (default) or `"tango"`. With **`tango`** the panel reads the beamline itself through PyTango
  (Python Control's own backend; `pytango` installed and `TANGO_HOST` set, or `tango.tango_host`): the pill says
  *Tango: host:port*. It only **reads**: the gateway is read only whatever else is set, so no *Go*, command or scan
  can leave this window. If PyTango or the database is not available the panel falls back to the file and the main
  panel says why. With Tango, the readings are the beamline's, not the file's; the next positions still go into the
  *New value* fields.
- With `file`, its readings are those of the file the last answer came from (its experiment info: the stage, the piezo, the
  optic, the photon energy when it was measured). The pill says *Tango: experiment info of the file …*; values
  the file does not hold show `-----`.
- It is **read only**: the *Go* buttons are greyed out; *STOP ALL MOTORS* and *CLOSE FRONT END* send nothing.
- The next positions are written into its **New value** fields, highlighted in yellow, ready for the day *Go*
  is allowed.

## 5. Targets and positions

**Targets & positions** is QuickAlignment's own window, used as it is, on the plate of Samples & devices, with its
**Stage && Optics** and **Rotate sample** tabs: the targets of the plate, *Bring target onto the beam* (SN from H,
or the SN set by eye), the stage and optic positions with the schematic and the anti-collision readouts, *Fine
tunings by ZPS/CPS*, and the rotations that keep a target on the beam. Its *Configuration…* button chooses the
calibration configuration; the optic is the Current optics (locked here). It opens by itself after *Samples and
devices done*.

**Without a sample configuration** (nothing loaded in Samples & devices), Targets & positions opens with only
QuickAlignment's **Quick sample rotation (without pre-setup)** tab, as in ANTARES-stage-alignment: for a sample found
on the beam and in focus, nothing else known. It first asks **which plate is mounted** (QuickAlignment's own plate
question; the optic is the Current optics, with its newest configuration). Its *1. Current position* has the same *Read the motors now* and *From a
previous scan…* buttons, and the Go to strip at the bottom sends the new position it computed (step 4 if computed,
else step 3) with **Go to position…**, as above. Once a sample configuration is chosen, the window is made again with
Stage && Optics and Rotate sample.

**Read the motors now** there means the sample is found: it asks **Save the sample position?** Yes (and a name) saves a
sample configuration of that one sample, at the plate position x, y and height H that the optic position in focus
gives (the same estimate as the quick rotation), in `sample_configs/` of the work folder and, when the project is
connected, in the folder of the new files (offered in Samples & devices next time). It is then the sample
configuration in use: the card names it and Targets & positions opens with Stage && Optics and Rotate sample on it.

![Targets & positions: FlakeA brought onto the beam, the Go to strip at the bottom](images/04_first_position.png)

ARPES viewer sends nothing here any more (2026-12-04). The strip at the bottom shows the answer of **First
position…** and of a move to make by hand; nothing moves until **Go to position…**. A whole search with these
buttons: section 6.

**From a previous scan…** (in both tabs, beside *Read the motors now*): a list of the earlier scans of the data folder
that have the stage positions (ST, SZ, SN, SRn, SRz), newest first; the one you choose puts the positions where the
stage was when it was measured into the fields (Stage && Optics: its motor and optic fields; Rotate sample: *1.
Current position*). Nothing moves. In Data acquisition every scan window has **From a previous scan...** too: the
saved scans of the same kind (the same form), the one chosen gives its analyser settings and scan ranges to the form
(the ranges only where it scanned the same motor).

**Read the motors now** (in both tabs): the positions read from the motors into that tab's current position
(Stage && Optics: its motor, optic and photon-energy fields; Rotate sample: *1. Current position*).

**Go to** (the bottom strip) shows **where** the motors would go, in three rows for ST, SZ, SN, SRn, SRz, PIX, PIY and
the optic: *now* (green: the motors, read every second), *go to* (white, in bold) and *change* (no frame; a change
in bold red), and above them which result that is — the **last
operation of the tabs above**: the motor fields of *Stage && Optics* as last changed (Bring target onto the beam,
Centre the piezo, Correct SN, Fine tunings, typed, *Send to Stage && Optics tab*, a SPEM answer, Read the motors
now), or the new position *Rotate sample* computed last (Compute new position, steps 4 and 5).
**Go to position…** sends these positions to the motors. The move is planned by the Beamtime
Assistant's safety checks — a safe order of the axes (away from the analyser and the optic first), the limits, the
anti-collision model after every step — and shown in a **confirmation box** (the steps in their order, now → go to):
nothing moves until you press **Move** there (Enter = Cancel). While it moves, **Stop** beside the button stops it
(Stop sent to the axes). It does not use the agent window. A plan with a problem is refused before anything is sent; nothing is sent while read only
(the access switch on READ), and in manual mode the positions are only shown, to be set by hand. Measurements are
started in Data acquisition itself.

## 6. Example: finding a sample, step by step

A whole search, from the plate photo to a rotated sample, with the windows as they are. Only the program's own
buttons are used; every move is checked (limits, anti-collision) and confirmed before anything is sent. Values are
examples (zone plate; with the capillary read CAP S where ZP S is written).

**Step 1 — The sample / device configuration (on another computer, before the beamtime).** In QuickAlignment
(ANTARES-stage-alignment), on an office PC: the plate photo, the samples and their devices, their heights H. Save it
as a sample configuration (`.json`) into the project folder (any subfolder): the Beamtime Assistant only reads it.

**Step 2 — Samples & devices: the sample height, or Set SN by eye.** In the Beamtime Assistant, connect the project
(Data storage), press **Samples & devices** and choose the configuration (section 3).

![The sample configuration, with Set SN by eye](images/02_samples.png)

- H known exactly (e.g. a wafer of known thickness): nothing to do, SN is computed from H.
- H not known: at SRn 120°, SRz 0°, drive the top surface of the sample onto the camera reference line, choose the
  sample, type the SN read there and press **Set SN by eye**.

Then **Samples and devices done ▶** (*Yes* if the heights are accurate, *No* to use the SN set by eye). Targets &
positions opens.

**Step 3 — Targets & positions: bring the beam to the device, Go to position.** In **Stage & Optics**: **Read the
motors now**, choose the sample / device in the target list and press **Bring target onto the beam** (ST, SZ with the
piezo centred, PIX = PIY = 150 µm; the optic refocused; if the target is too far from the analyser focus, **Correct
SN**). The **Go to** strip at the bottom shows *now / go to / change*: press **Go to position…**, read the steps in
the confirmation box and press **Move**.

![Bring target onto the beam, then Go to position…](images/04_first_position.png)

**Step 4 — Data acquisition, SPEM: a 300 × 300 µm PIX / PIY scan at this rough position.** The plate is rarely
exactly where the configuration says (it can sit 0–2 mm off), so look around with the piezo. **Data acquisition** →
**SPEM**: *Image* **fine** (piezo: X (slow) = PI X, Y (fast) = PI Y), PI X from 0 to 300 µm, PI Y from 0 to 300 µm,
a step of e.g. 10 µm; the analyser settings in fixed mode (an energy where the sample shines, e.g. a core level or
the valence band). If you know how long the SPEM may take, type it in **Time budget** (minutes) and press **Fit**:
it sets *Nb scans* (the number of frames; the step time you chose is kept), or the steps if you choose *Points*
(set the analyser first). **Start**. The Data viewer opens with the first data.

![SPEM in Data acquisition](../python_control/screenshots/22_acquisition_spem.png)

(If nothing shows in 300 × 300 µm, take a *rough* SPEM with the sample stage, S-T × S-Z over a few mm, then come
back to step 3 with the position found.)

**Step 5 — The sample found: Data viewer → Go to, then centre the piezo.** In the **Data viewer**, click the pixel of
the sample on the SPEM image (a click on the image only moves the cursor; nothing is drawn unless a drawing button
is pressed, see steps 6 and 7): the button under the image becomes **Go to PI X …, PI Y …** — press it; Data
acquisition asks first, checks and moves the piezo there. Then in Targets & positions, Stage & Optics: **Read the
motors now** (the fields now hold the PIX / PIY where the sample is) and **Centre the piezo**: ST / SZ that put the
same point on the beam with the piezo back at 150 / 150 µm (SN kept, the optic refocused). Answer *Yes* to correct
the sample position in memory (the configuration file is not changed: the next targets of the plate are then better
placed). **Go to position…** → **Move**.

![The SPEM in the Data viewer: click the sample, Go to PI X, PI Y](../python_control/screenshots/32_viewer_spem.png)

**Step 6 — Focus scan on an edge of the sample, Data viewer → go to the best focus.** The quickest way: on the SPEM
in the Data viewer press **Focus line**, draw a line across an edge of the sample (it is kept horizontal or
vertical: along PI X or PI Y, from the first point to the second) and press **Send parameters to scan**: the
**Focus Scan** window of Data acquisition opens with that fast axis, its range and the other piezo axis fixed on the
line. Or set it by hand in **Data acquisition** → **Focus Scan**: the focusing optic (ZP or Capillary), the fast axis
across the edge (S-Z for a horizontal edge; the piezo axis that is not scanned is set with **Set PI X / PI Y now…**),
the fast axis over e.g. ±0.5 mm across the edge. ZP S (slow) over e.g. ±150 µm around now. **Start**.
In the Data viewer the Focus image is drawn with the optic (ZP S / CAP S) vertical. At the end of the scan the viewer
**recommends the focus**: the line under the image gives ZP S (to 0.01) and the spot width; the cursor is already on
it and the button reads **Go to ZP S …** (only the optic moves) — press it. If the scan's steps were coarser than
0.01, **Refine around the focus** fills a finer Focus scan around it (Start it, then Go to again). *Find the focus*
does it again on a scan opened from a file.

![Focus Scan](../python_control/screenshots/23_acquisition_focus.png)

**Step 7 — SPEM fine scan.** SPEM again, *fine*, on the sample only: on the first SPEM in the Data viewer press
**Next region (box)**, draw a box around the sample and press **Send parameters to scan**: the SPEM window opens
with that PI X / PI Y range (choose a finer step, e.g. 2 µm), now in focus. (A box on a Focus image gives the next
Focus scan the same way.) Choose the point to measure on it and bring it there as in step 5 (Data
viewer → Go to, Read the motors now, Centre the piezo, Go to position…).

**Step 8 — Map on the sample; the rotation from the constant-energy contour.** **Data acquisition** → **Map/Cut**: a
deflector map (DeflX) at the point. Its *Sample positions* table is filled with **Add current position** (the
stage now) or **Add viewer cursor** (the point the Data viewer's cursor is on, on a SPEM). Set the energy regions
(Analyser Setting, with their DeflX range and step) first; then **Time budget** (minutes) and **Fit** set their
*Nb scans* (the step time and the DeflX are kept). For a long map tick the **During scans** boxes (section 8b). In the Data viewer (or in ARPES viewer, with *Quick add…*) look at the map at
constant energy (e.g. at E_F): from the symmetry of the equal-energy contour (the high-symmetry directions, e.g. the
mirror lines or the Γ-K direction of a 6-fold contour) read the angle by which the sample must turn in plane so that
the wanted direction lies along (or across) the slit. That angle is the change of **SRn**.

![Map/Cut](images/18_map_cut.png)

![A map in the Data viewer: the constant-energy image](../python_control/screenshots/30_viewer_map.png)

**Step 9 — Rotate sample: the new coordinates, Go to position.** Targets & positions → **Rotate sample**: *1. Current
position* with **Read the motors now** (the sample point on the beam, in focus, piezo centred); *2. Wanted angles*:
SRn = the SRn now + the angle of step 8 (SRz as wanted); **Compute new position**. *3. New position* gives ST / SZ /
SN and the optic that keep the same sample point on the beam (*SN kept*, or tick *Correct SN* when it says the point
is too far from the analyser focus). **Go to position…** → **Move**.

![Rotate sample: wanted SRn, Compute new position](images/13_positions_rotation.png)

After the turn the point is on the beam within the accuracy of the calibration (tens of µm): take a fine SPEM again
and, if the sample is seen off the piezo centre, use step 5 (or *4. Sample seen off the piezo centre* in Rotate
sample); a map then checks that the chosen direction lies along the slit.

## 8. Undulator and beamline optics

The two buttons beside the title of Motor positions open Python Control's **Undulator** (machine,
beamline energy, the undulator in use) and **Beamline optics** (M1, slits, Wolter mirrors, monochromator)
panels, read from the same source. The undulator in use (HU60 / HU256, given by the control room) is selected as
in Python Control.

The photon energy matters for the optic: the configurations hold at 95 eV and a zone plate's focal length grows
with hv. QuickAlignment now carries the optic against photon energy (`configs/stage_alignment/optics_vs_hv.json`);
the positions computed for a file use the photon energy recorded in it.

## 8b. Data acquisition

The **Data acquisition** card opens ANTARES Python Control's Data acquisition as it is — the same launcher with its
cards and the same windows — **in the Beamtime Assistant's program**, so that its scans write to the project
folder connected in Data storage (section 2). It is opened only from here: Python Control's main panel has no Data
acquisition card any more, and the launcher has no *Data storage* card (its *Data storage* line shows the
connection and *Show in the Beamtime Assistant* brings the main panel to the front).

![Data acquisition](images/17_data_acquisition.png)

Above the cards:

- **Current optics** — the same choice as the main panel's (section 2): changing it in one changes it in the other.
- **During scans** — three controls, all **off at every start** (their tooltips explain them):
  - *Restart after beam loss*: a beam loss closes VS.10 and pauses the scan; when the beam is back the scan goes
    back a few points and goes on.
  - *Keep intensity (M1A)*: the photodiode upstream of the main chamber is read every 5 min; a change of more than
    5 % (up or down) is corrected by M1A (at most 300 UU at a time), after the point being measured is saved.
  - *Keep sample point (drift)* + **Reference SPEM ...** (grouped inside their own bordered box on the right,
    visually separated from the M1A tick box): tracks sample drift on `PI X / PI Y` using a reference fine SPEM
    (either fast 1D scans across two nearly perpendicular reference edges such as a gold pad corner, or a small 2D
    SPEM around the measurement point) and handles **Normal**, **Beam clean**, and **Beam damage** reactions.
  Without beam nothing is corrected. Every correction (and every neighbor hop in *Beam damage* mode) is written in
  the data with the two points it falls between. A scan measuring for more than 4 h asks at its Start whether to use
  the automatic corrections (M1A and/or drift).
- **While a scan runs** (here or on the other server) the main chamber motors (sample stage, piezo, zone plate, OSA,
  capillary, pinhole) cannot be moved by hand: a value set in Main Chamber Positions, a one-key position or *Go to
  position* is refused with the scan named. STOP always works.

### Automatic sample drift correction — step by step

During a multi-hour **Map/Cut** or **Photon Energy** scan at one sample point, thermal or mechanical drift can move
the sample by several micrometres. Automatic drift correction periodically checks a reference feature between scan
points (after the current point is saved) and moves `PI X / PI Y` to keep the beam on target.

> **Note:** Drift correction is only used on scans that stay on one sample point with the analyser (such as
> *Map/Cut* or *Photon Energy*). It stops automatically if the sample stage (`S-T`, `S-N`, `S-Z`, `S-Rn`, `S-Rz`,
> `PI Z`) moves, and nothing moves when there is no beam. *(First-time check on the beamline: `position_lock.drift.verified` is still `false` until verified with beam.)*

#### Step 1 — Take a fine SPEM covering your sample and a clear reference feature

Before starting your long scan, take a **fine SPEM (`PI X × PI Y`)** that includes:
- Your **sample measurement point** (e.g., on your 2D flake or crystal), and
- A **high-contrast reference feature** with at least two nearly perpendicular edges (for example, two adjacent
  edges of a nearby **gold pad**, or a sharp crystal corner).

Using a nearby gold pad as the reference feature is strongly recommended: the periodic drift checks scan across the
gold edges away from your sample point, so they add **zero extra beam dose** to your sample and are completely
unaffected by beam damage or beam cleaning at the measurement spot.

#### Step 2 — Open the Reference SPEM setup from the *During scans* bar

In the **Data acquisition** window, look at the **During scans** card at the top right. The drift tick box
(**Keep sample point (drift)**) and its **Reference SPEM ...** button are grouped together inside a bordered box,
clearly separated from **Keep intensity (M1A)**.

![During scans bar — before and after drift setup](images/19_drift_bar_states.png)

- Click **Keep sample point (drift)** (or press **Reference SPEM ...**) to open the setup dialog.
- If you cancel the dialog without confirming, the tick box stays unticked and no drift check runs.

#### Step 3 — Configure the Reference SPEM dialog (steps ① to ⑥)

Follow the numbered controls in the screenshot below:

![Reference SPEM setup dialog with step callouts](images/20_drift_dialog_setup.png)

1. **① Load your reference fine SPEM**: press **Choose a SPEM file ...** (accepts a `.nxs` NeXus file from this
   program or COOX, or a saved `scan_results/*_spem.json`) or **Use the last SPEM of this program**. Only fine
   (`PI X × PI Y`) SPEMs are accepted.
2. **② Mark your measurement point**: keep **Click measurement point** selected and click your sample position on
   the SPEM image (the dashed cyan crosshair moves there; initially it starts at the current piezo position if
   inside the image).
3. **③ Draw reference boundary lines *(recommended)* — or use 2D SPEM mode**:
   - Press **Draw boundary line**, then drag **two or more short strokes** across at least two **nearly
     perpendicular edges (`60°–120°`)** of a reference feature (for example, drag `L1` across the vertical left edge
     of the gold pad and `L2` across its horizontal bottom edge).
   - **Your drawn stroke sets only position and direction, not strict length**: when you verify in step ⑤, the
     program automatically extends each scan line to cover `±Largest drift between two checks` (and even rotates a
     stroke by `90°` if you accidentally traced along an edge instead of across it).
   - **Why two nearly perpendicular edges are required**: a single edge — or multiple parallel strokes along one
     long gold strip — cannot detect drift parallel to the edge (and could confuse adjacent samples along the strip).
     The dialog strictly enforces at least one pair of boundaries at `60°–120°` and rejects parallel-only setups.
   - *Alternative (no reference lines)*: if you leave **Use drawn reference boundary lines** unticked, the program
     instead uses a small **2D SPEM** around your measurement point with two-stage masked robust correlation.
4. **④ Choose how your sample reacts to the beam** (tick exactly one box):
   - **Normal (stay on the same point)**: standard samples whose intensity does not change under the beam. The piezo
     corrects drift to stay on the exact same spot.
   - **Beam clean (intensity rises; stay on this cleaned point)**: samples whose photoemission intensity rises under
     irradiation (surface cleaning / desorption). The bright spot is masked in 2D correlation so it never biases
     drift detection, and the beam stays on this cleaned point.
   - **Beam damage (intensity drops; avoid damaged point, move to neighbor)**: beam-sensitive samples whose intensity
     drops under irradiation. After each drift check, the program checks local intensity at the measurement spot
     (compensated for global flux changes). Once local intensity drops past **Damage drop threshold** (default
     `15 %`), the damaged coordinate is added to an exclusion list and `PI X / PI Y` automatically hops to the
     nearest undamaged point on the same sample region (at least **Avoid damaged spot by** away from every damaged
     spot, within **Max neighbor distance**, and with similar reference intensity).
   - Adjust **Largest drift between two checks** (default `10 um`; e.g. `4 um` for fast checks) and **Check every**
     (default `10 min`) as needed.
5. **⑤ Press *Find / verify check***: the program tests your lines (or 2D check area) directly on the reference SPEM
   against simulated drifts up to `±Largest drift`.
   - When ready, the green **OK:** line reports the number of scan points, step size, estimated time per check
     (e.g., ~7 s for 2 boundary lines), edge angle and conditioning (`cond`), and whether a fresh neighbor is
     available (in *Beam damage* mode). The SPEM image updates to display the auto-extended green scan lines (`L1`,
     `L2`).
   - If the check cannot uniquely lock 2D drift (e.g., flat contrast, only parallel edges, or edges too close to the
     SPEM border), a red **NOT POSSIBLE:** message explains what to adjust and keeps **Use this reference** disabled.
6. **⑥ Press *Use this reference***: the dialog closes, **Keep sample point (drift)** becomes ticked, and the live
   summary line appears directly under the **During scans** bar (see image 2 of the bar above).

![How Normal, Beam clean, Beam damage, and perpendicular reference boundaries work](images/21_drift_modes_guide.png)

#### Step 4 — Start your scan and monitor corrections

- Open **Map/Cut Scan** (or **Photon Energy Scan**) and press **Start** as usual.
- At the first point, the program records the **baseline** (either the 1D edge profiles along `L1`, `L2`, … or the
  small 2D baseline SPEM).
- Every *Check every* minutes — always **between two points**, after the current spectrum is saved — the program
  repeats the check, shifts `PI X / PI Y` if the measured drift is reliable and above `0.3 um`, and (in *Beam
  damage* mode) hops to a fresh neighbor if local intensity dropped past the threshold.
- Every drift correction and every beam-damage hop is recorded in:
  - the **scan log**,
  - the saved NeXus file attributes (`corrections` and `corrections_text`, naming the two scan points it fell
    between), and
  - the result `.json` file (`correction` field on the next point).
- If a check cannot match reliably (e.g., drift exceeded `±Largest drift` or low contrast), **nothing moves** and
  the reason is logged. After 3 consecutive missed checks, a clear warning is written in the scan log so you can
  pause and re-centre on your reference feature.

| Card | What |
|---|---|
| Analyser (GenAcqTE.vi) | the MBS analyser as on the LabVIEW front panel, with its E vs K image |
| SPEM, Focus, Map/Cut, Photon Energy | the analyser measurements (one window open at a time) |
| Scan sequence | the scans above combined, run one after the other |
| Beamline Alignment | M1 and the photodiodes |
| Data viewer | Python Control's Data viewer, a program of its own: the 2D cut of every point, the map or SPEM image |
| Data format | what the NeXus file records about the beamline: at the start of each scan (motors, photon energy, temperature, ring current: the default) and, if added, at every point (e.g. the sample temperature along a long SPEM); *COOX's list* adds what COOX's recording chain records (about 80 values at the start; hv, PI X / Y / Z, Phi, Theta with every point); *Browse...* every device of the Tango database, grouped; *Save* keeps the choice, *Default* goes back |
| Motor scan, SigRay vs MCP, Beamline scan | staff mode only; the Beamline scan is for the checks of the beamline optics: any one or two motors (M1, slits, monochromator, Wolter mirrors, main chamber) against any detectors (analyser, MCP, photodiodes, any Tango attribute) |

![Map/Cut](images/18_map_cut.png)

- **Opening a card sends nothing and runs nothing.** A scan or a dry run only starts from its own
  button; the Data viewer opens when a scan has its first data.
- **Time budget** (Map/Cut and the fine SPEM): the time a scan may take, in minutes; *Fit* changes the number of
  frames (Nb scans), never the step time; for a SPEM it can change the points instead.
- **Photon Energy Scan**: *Window follows hv* (on by default) moves the energy window with the photon energy (set
  for hv initial, moved by hv − hv initial); *Gold E_F calibration* keeps the Fermi edge at the same place on the
  analyser's energy axis, once the calibration is measured on gold.
- **Scan sequence → Add photon energy / polarisation…**: the polarisation is chosen from the list of the undulator
  in use, the one now first (*LH (now)*: no change); those without flux at the energy typed are greyed out.
- **Until the project folder is connected** the measurement windows are locked (on the beamline servers).
- **Reading and writing as Python Control's own program**: on the servers the access switch decides (WRITE: scans
  and moves are sent, each one confirmed and logged by Python Control); read only otherwise. On the digital twin,
  Python Control's simulated devices: nothing leaves the PC and the scans can be tried.
- Before every scan Python Control checks, on the positions read then, the limits, the anti-collision (with the
  Current optics) and the size of 2D scans (save fewer slices: "Slices saved in the file"). One scan at a time between srv11 and srv12.
- The AI agent has no path to these windows: the scans are started by the person.
- How each window works: Python Control's `README.md`, section *Data acquisition*.
- **On the beamline servers** (ANTARES-srv) `configs/assistant.json` gets `"python_control": {"launch": [...]}`:
  the *Motor positions* card then starts Python Control's own program (reading and writing as that program).
  `"ui": {"ai_assistant": false}` hides the *AI assistant* card (srv: until it is opened to the users).

## 9. The AI assistant and the agent (optional)

The agent is an AI app (Claude, or LM Studio with a local model such as Qwen 27B …) that runs the loop *go to
the target → coarse SPEM → piezo SPEM → focus scan → map → rotation → measurement plan* through the Beamtime
Assistant's MCP server. It has only the core tools — `status`, `next_actions`, `run_step`, `wait_approval`,
`ask_user`, `judgment`, `journal`, `stop` — so that a small model has little to choose from and nothing to
invent; the panels, QuickAlignment's computations and the data folder stay yours.

**Once**: add the server to the AI app's MCP settings. The entry is in `mcp_settings.txt` in the program's folder
(written when the program starts; Claude desktop: *Settings → Developer → Edit config*; LM Studio: *mcp.json*).
It does not change from one beamtime to the next: the server works on the Beamtime Assistant open on screen.

**Each beamtime**: the **AI assistant** card of the main panel (hidden on the beamline servers until it is opened to
users: `ui.ai_assistant`). Its window is the main panel's, not ARPES viewer's: it stays open whether ARPES viewer is
open or not, and it monitors every card. It has the look of the main panel and of Python Control's pages (cards, the
blue main button, the red STOP); the explanations are in the tooltips of the card titles.

![The AI assistant window](images/14_ai_assistant.png)

- **Top**, the card *Main panel*: one line per card — Data storage (connected or not, the project and its folder,
  the data folder), Current optics, Samples & devices (plate, sample configuration, samples done, heights), Targets &
  positions (the *go to* row: where Go to position would go; *quick sample rotation only* without a sample
  configuration), ARPES viewer (open or not), Data acquisition (open, scan running, a scan of another Data
  acquisition program), Motor positions, the agent (paused, waiting for you, last step) — and a blue button when a
  move, a scan or a question waits for approval.
- While **you** measure in Data acquisition (on this server or on the other one: the scan lock of srv11 / srv12) or
  move with Go to position, the agent's moves and scans are refused ("Not now"); it waits and tries again. With the **macro mirror** (Current optics) the agent leaves out the focus
  steps and moves no optic axis.

- **Left**: tick the options and press **Copy the prompt**, then paste it into the AI app.
  - *Experiment log, written automatically*: every step goes to `experiment_log.md` in the data folder (time,
    target, step, the agent's reason, motors moved, result), written by the program, not by the model.
  - *Experiment update after each target*: the agent sums up each target (state, positions, judgments, files,
    what comes next) from what the program returns.
  - *Ask me before starting each target*.
- **Right**: **the agent's steps**, as they run: time, step, target, **motors moved** (before → after) and the
  result; click a step for its arguments and a table motor / before / after / change. **Pause the agent** holds
  its moves and scans (it may still read) while you work by hand; **STOP** stops the scan and every axis. Beside
  the steps, a **Journal** tab shows everything that happens as it happens. The *AI assistant* card of the main
  panel says *agent ready / paused* and how many approvals wait.

When a move or a scan, or a question, waits for you, the **agent window** comes up by itself: approve or reject
there (only there). Its cards: the state machine with the targets and the positions now, the latest judgment, what
waits for approval (**Approve** in blue), and the conversation with the agent.

![The agent window](images/15_agent_window.png)

Every move and scan waits for **Approve** in this window (autonomy L1); L0 only advises; L2 runs what is inside
the envelope set in `configs/assistant.json`. **STOP** stops the scan and every axis. On the beamline the agent
only acts once `tango.read_only` is false and `tango.agent_control_enabled` is true in the settings.

Without an AI app, `python -m beamtime_assistant --agent` opens the agent window with its own runner for a model
served by llama.cpp (`llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080`).

### 9.1 Example: the routine of a target with a small local model

The routine of a target has 8 steps. The program walks them: it measures, computes and judges. The model only
makes the next call and asks you what is yours to decide. This is what lets a 27B model such as Qwen 3.8 27B do
it:

- **Every result says where you are and what comes next**, in the same order: `routine` (which of the 8 steps),
  `status`, `verdict` and `why` (of a judgment), `state_now`, and `next_call`: the exact next tool call with all
  its arguments filled in. The model copies `next_call`; it never has to build positions or scan ranges.
- **Step names cannot be misspelt**: `run_step`'s action is a fixed list (an enum), so llama.cpp can only write
  an existing step.
- **`run_step` waits for your approval itself** (up to 10 minutes): there is no second call to forget.
- **The judgments come as numbers**; the figures are only sent when you ask the model to look at one.

| Step | What happens | Who |
|---|---|---|
| 1 | The plate model: samples and devices with their heights, prepared in QuickAlignment and chosen in **Samples & devices** (section 3) | you |
| 2 | Height → SN, go to the device (PIX = PIY = 150), coarse SPEM if needed, PIX / PIY SPEM: the device found | program; you approve |
| 3 | Focus scan across an edge of the device: ZPS / CPS | program; you approve |
| 4 | The optic's working distance is fixed: the optic and the sample height corrected, the device back at PIX = PIY = 150, SPEM again | program; you approve |
| 5 | Deflector scan: a map | program; you approve |
| 6 | Symmetry of the constant-energy contour → SRn and the positions after the turn | **you choose family A or B** |
| 7 | Turn SRn, PIX / PIY SPEM | program; you approve |
| 8 | Corrected again (back at PIX = PIY = 150, ZPS / CPS), map: the chosen axis along the slit | program; you approve |

**What you do.** Finish step 1 in Samples & devices, open the **AI assistant**, copy the prompt into the AI app
(or start the built-in runner) and write, for example:

> Measure FlakeA and FlakeB: on each, one map at E_F after the orientation. Start.

The model asks which targets and what to measure if you did not say it. Then you approve each move and scan in the
agent window and answer its one question per target (family A or B).

**What the model does** (a run on the digital twin, FlakeA; `→` the call the model copies, `←` the essential part
of the result):

```
→ run_step  go_to_target          ← 2/8 coarse SPEM (S-T / S-Z): where is the sample on the plate · done
→ run_step  spem_rough            ← found_offset: the sample is 601 µm from where the model puts it
→ run_step  correct_and_go        ← 2/8 PIX / PIY SPEM: find the device · done
→ run_step  spem_fine             ← in_place: off by 7 µm ≤ 20            → 3/8 focus scan on the device: ZPS/CPS
→ run_step  focus_scan            ← in_focus: the optic is within 30 µm of the best focus
                                    (when the result is "refocus": apply_focus → 4/8 back at PIX = PIY = 150, SPEM again)
→ run_step  map                   ← ok: 6-fold symmetry found (score 0.98)  → 6/8 symmetry -> SRn
→ ask_user  "Which direction should lie along the slit? Family A or B …"   ← you answer: A
→ run_step  set_orientation_goal {"family": "A"}
→ run_step  rotate_to_goal        ← 7/8 PIX / PIY SPEM after the rotation · done
→ run_step  spem_fine             ← found_offset: 32 µm off
→ run_step  correct_and_go        ← done
→ run_step  spem_fine             ← in_place: off by 3 µm                  → 8/8 focus scan after the rotation
→ run_step  focus_scan            ← in_focus                               → 8/8 map: is the chosen axis along the slit?
→ run_step  map                   ← aligned: the chosen axis is 0.00° from the slit
→ run_step  measure               ← target done
→ run_step  next_target           ← FlakeB: 2/8 …
```

Before each call the model says one sentence, e.g. *"Step 2: FlakeA is 601 µm from the model; I correct the plate
offset and move onto it."* The same lines appear in the AI assistant window and, with the log option, in
`experiment_log.md`.

**When something does not fit**:

- *The height is not known exactly*: tell the model the SN you set by eye; it calls `set_sn_by_eye` and
  `go_to_target` keeps that SN.
- *The piezo SPEM finds nothing to match* (a uniform sample): the program makes a small coarse SPEM, then offers to
  keep the coarse location (`accept_coarse`).
- *A step does not converge after 3 tries*: the model asks you (continue, skip, stop).
- *Straight to the PIX / PIY SPEM* (step 2 without the coarse SPEM), when the plate model is good:
  `"routine": {"coarse_spem": false}` in `configs/assistant.json`. The coarse SPEM then only runs when the piezo
  SPEM finds nothing.

`tests/test_routine.py` checks that a model that only copies `next_call` finishes the routine of both targets of
the twin.

### 9.2 Manual mode: a PC without Tango and without data acquisition

This repository is set up for it (`"backend": "manual"` in `configs/assistant.json`; or `python -m
beamtime_assistant --manual`). The PC reaches neither Tango nor the data acquisition; the data folder is on the
network. Nothing is ever sent from this PC.

| | How it works |
|---|---|
| **Positions** | From the files: the experiment info (motors) of the newest measurement in the data folder. Before the first file: the plate model's start positions. `read_positions` reads them again from the newest (or a named) file |
| **Moves** | An instruction. The agent window shows *To do by hand, then Done* with every position to set; **Targets & positions** shows the table (now / set to / change) and the values go, highlighted, into the set-point fields of **Motor positions**. Set them on the beamline PC (COOX / Python Control), then press **Done (I did it by hand)** |
| **Scans** | An instruction too: the scan and all its parameters. Measure on the beamline PC, then press **Done**. This PC looks **once** in the data folder for a new file of that kind (a file that was not there when the scan was proposed). Not there yet: nothing waits; the agent asks you *"Is the new … data in the data folder now?"* and looks again only after you answer **yes** (step `check_new_data`). The file found is read and judged as usual |
| **Data acquisition card** | Off: there is no acquisition on this PC |
| **STOP** | Sends nothing: stop the motors and the scan on the beamline PC |
| **What the assistant writes** | Journal, figures, experiment log, plate session: `data/work/` of this repository (`work_folder`), not the network data folder |

**The network data folder.** Set it in the main panel (the local data folder under Data storage, *Browse…*, e.g.
`\\server\share\beamtime\2026-12`) or
in `configs/assistant.json` (`data_folder`, written with `\\` or `/`). Listing and reading take time there: the
listing is kept a few seconds (`data_cache_s`) and a file is read once and kept in memory. A file still being
written does not count until it reads as complete; answer *not yet* and then *yes* a bit later.

**Running it with Qwen.**

1. Start the model server (llama.cpp), on this PC or one it reaches:

```bash
llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080
```

2. Start the Beamtime Assistant (double-click `BeamtimeAssistant.pyw`), set the data folder, do step 1: choose the
   sample configuration prepared in QuickAlignment in **Samples & devices**, then *Samples and devices done*. If the model server is not on this PC, set
   `llm.base_url` in `configs/assistant.json`.
3. Start the agent, either with the opencode CLI (`opencode_settings.txt` in this folder: the Beamtime Assistant
   writes `opencode.json` here at start; run `opencode` in this folder), or with its own runner for that model:

```bash
python -m beamtime_assistant --agent
```

4. Write, for example: *"Measure FlakeA: one map at E_F after the orientation. Start."* Then follow the agent window:
   do each move and scan on the beamline PC, press **Done**, answer its questions (family A or B; whether the new
   data are in the folder).

`tests/test_manual.py` plays this on the digital twin: a second assistant is the beamline PC, a "person" makes each
move and measurement there and presses Done (also before the file is written), and the manual assistant, driven by
copying `next_call`, finishes the routine.

## 10. The digital twin

The digital twin is for training and testing the agent, not part of the beamtime's windows. It has its own
program:

```bash
python -m beamtime_assistant.twin.app
```

(or double-click `BeamtimeTwin.pyw`). It opens the same main panel as at the beamtime, always on the twin — a fake
end station with hidden errors (the plate 0.6 mm higher than configured, samples shifted from their marks,
heights and the optic slightly off, crystals turned in-plane) — plus a **Digital twin** card, whose window is:

![The digital twin](images/16_twin_window.png)

It has the look of the other pages. Its card shows the *go to* row of Targets & positions (what Go to position would
send: the last operation of Stage & Optics, Rotate sample or the quick sample rotation): **Move there** moves the twin to it; **Coarse SPEM**, **Piezo SPEM** and **Map** move and
measure there; the new file opens in ARPES viewer. **Data acquisition** opened from the twin's main panel measures
the same twin (a SPEM there moves the twin's stage and shows its samples), and the twin follows **Current optics**
(the macro mirror: a large spot, nothing to focus). The twin's plate photo and sample configuration are in
`<data folder>/twin/`: choose `twin/plate_session.json` in Samples & devices. It is the place to learn the procedure.
The twin's program has no icon on the servers.

## 11. Settings

`configs/assistant.json` (every key optional; numbers with "."):

| Key | What |
|---|---|
| `backend` | `"twin"`, `"tango"` or `"manual"` (no Tango, no data acquisition: section 9.2) |
| `work_folder` | where the assistant writes (journal, figures, log, plate session); empty: the data folder (manual: `data/work`) |
| `data_cache_s` | how long the data folder's listing is kept (a network share is slow) |
| `manual.approval_wait_s` | how long the agent waits for **Done** (moving and measuring by hand) |
| `tango.read_only`, `tango.agent_control_enabled` | both must allow before anything is sent (default: read only, agent off) |
| `data_folder` | default data folder |
| `arpes_viewer.tools` | the one Tools column: a list of ARPES viewer's tool ids, e.g. `["fermi", "kmap", "edcfit"]` (grouped as ARPES viewer groups them) |
| `arpes_viewer.path` | another ARPES viewer than the bundled one (its folder) |
| `python_control.path` | another Python Control than the one beside this program (`../python_control`; its folder) |
| `python_control.launch` | on the servers: the command that starts Python Control's own program for *Motor positions* |
| `python_control.positions_from` | `"file"` (default) or `"tango"`: where Motor positions reads (reading only) |
| `stage_configs` | QuickAlignment's calibration configurations |
| `ui.ai_assistant` | `false` hides the *AI assistant* card |
| `routine.coarse_spem` | `true` (default): a coarse S-T / S-Z SPEM before the PIX / PIY SPEM; `false`: straight to the PIX / PIY SPEM (section 9.1) |
| `routine.spem_after_focus` | `true` (default): after the focus correction, back at PIX = PIY = 150 and a SPEM again (step 4); `false`: a finer focus scan instead |
| `autonomy`, `envelope`, `criteria`, `scan_templates`, `llm` | the agent |

## 12. When something goes wrong

- **ARPES viewer does not start**: the bundled copy needs `pyqtgraph` and `scipy`
  (`pip install -r requirements.txt`). Its settings and bridge file are in `~/.antares_beamtime_assistant/arpes_viewer`.
- **ARPES viewer was closed by mistake**: its card in the main panel starts it again. **The main panel was closed by
  mistake**: start the Beamtime Assistant again; the last project is connected again (a proposal: type its password),
  into the same folder of the new files; choose the same sample configuration in Samples & devices (the SN set by
  eye comes back).
- **Readings `-----`**: the file does not record that device (only the stage, the piezo, the optic and the photon
  energy are recorded in the assistant's files; NeXus files of COOX carry more).
- **A position is refused or flagged**: read the red lines under the result (out of range, collision with the
  analyser or the optic, too far from the analyser focus).
- Numbers are always shown and read as `1234.5`, whatever the language of the computer.
