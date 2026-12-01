# ANTARES Beamtime Assistant — user guide

*Version 0.5, 24 November 2026. The screenshots were taken on the digital twin (`devtools/screenshots.py`).*

The Beamtime Assistant puts together, for a nano-ARPES beamtime at ANTARES, the parts of three programs you
already know:

| You do | With | Comes from |
|---|---|---|
| choose the plate and the optic, mark the samples and devices | QuickAlignment's plate dialog and Samples tab | ANTARES-stage-alignment |
| look at SPEM images, maps, cuts | ARPES viewer (experimental version) | ARPES viewer |
| read the stage, the optics, the undulator and the beamline optics | Motor positions, Undulator, Beamline optics | ANTARES Python Control |
| prepare and follow the measurements: analyser, Motor scan (any 1-2 axes; S-Rn / S-Rz keeping the same sample point), Map/Cut, Photon energy, SPEM, Focus, Beamline alignment, SigRay vs MCP (capillary alignment), custom scan list, data storage, Data viewer | Data acquisition | ANTARES Python Control |
| get the next motor positions from what you see | the Beamtime Assistant's buttons in ARPES viewer's windows, the Beamtime Assistant's window | the assistant |
| start and find everything, set the data folder | the main panel | the assistant |
| let a local model or an AI app run the routine loop (optional) | the main panel's **AI assistant**, the agent window | the assistant |

**This version only shows.** On the beamline, Motor positions and Data acquisition are read only; Motor positions is read only and takes its values from the experiment
info of the file you are looking at; the next positions are numbers you set by hand (Python Control / COOX). It
becomes the operating version once Python Control's writing has been tested on the beamline.

Contents: [Start: the main panel](#1-start-the-main-panel) · [Data folder, plate and optic](#2-data-folder-plate-and-optic) ·
[Samples and devices](#3-samples-and-devices) · [The beamtime screens](#4-the-beamtime-screens) ·
[First position](#5-the-first-position-of-a-target) · [SPEM → Go to](#6-spem-go-to) ·
[Map → rotation](#7-map-rotation) · [Undulator and beamline optics](#8-undulator-and-beamline-optics) ·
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

Then double-click `BeamtimeAssistant.pyw`, or:

```bash
python -m beamtime_assistant
```

(from `src/`, or after `pip install -e .`). `--tango` reads the beamline (read only); the digital twin has its own
program (section 10).

The program opens **one window, the main panel**: the same cards as Python Control's main panel, one for each
part of the Beamtime Assistant.

![The main panel](images/00_main_panel.png)

(The screenshot is the digital twin's program, which adds the **Digital twin** card, section 10.)

| Card | Opens |
|---|---|
| **Samples & devices** | QuickAlignment's plate and optic dialog, then its Samples tab (section 3) |
| **ARPES viewer** | the experimental version, with the data folder listed (section 4) |
| **AI assistant** | its own window, apart from ARPES viewer: monitors all the cards, the prompt and steps of the agent (section 9) |
| **Motor positions** | Python Control's Main Chamber Positions, read only (section 4) |
| **Targets & positions** | the Beamtime Assistant's own window (sections 4 and 5) |
| **Data acquisition** | Python Control's Data acquisition program, its own windows (section 8b) |

Every window is a child of the main panel:

- **Closing the main panel closes all of them**, ARPES viewer included, stops what they
  read and frees their memory. It asks first when something is open; it sends nothing to the beamline. Datasets
  computed in ARPES viewer and not saved, and samples not saved to the plate file, are lost.
- **Only one main panel exists.** Double-clicking `BeamtimeAssistant.pyw` again, while it is open, brings the open
  one to the front instead of starting a second program.
- Closing a single window (Samples & devices, ARPES viewer, Motor positions, Data acquisition …) leaves the others
  open; its card opens it again. Closing the main panel also stops a scan running in Data acquisition.

## 2. Data folder, plate and optic

The **data folder** (*Browse…*, or type the path and press Enter) is set at the top of the main panel, once for
the beamtime: where the SPEM images, maps and focus scans are written. The assistant reads them there, ARPES viewer
lists them, and the plate and the journal are saved there. A folder that does not exist is made.

The plate and the optic are asked by **Samples & devices**: QuickAlignment's own dialog, which sample plate is
mounted (standard, gating, custom) and which focusing optic (capillary or zone plate + OSA) — the newest
calibration configuration of that optic is used.

The plate can sit **tilted in its holder** (*Plate tilt along u / v*, in degrees: the plate surface rises towards
the analyzer along +u / +v; it turns with SRn and the piezo). The tilt is a property of the sample stage, not of the
optic: the newest tilt measured is used with every configuration, capillary and zone plate (QuickAlignment's
*Configuration…* says where it comes from). The positions, the SN of a height (H) and the starting surface normal of
the Brillouin-zone tools follow the tilted plate; 0 means the plate sits flat. Measured on 2026-11-27 on the gold
lines (−0.26° along u, +1.60° along v); it belongs to one mounting: check it again after the plate is put back in.

![Plate and optic](images/01_setup.png)

## 3. Samples and devices

QuickAlignment's window with its **Samples** tab only, as you know it: open a photo of the plate (*From
photo…*), mark the sample-area corners and the samples, add devices (*Add device*, *Device from photo…*), type
the heights H.

![The Samples tab](images/02_samples.png)

If a height is not known exactly, use the **Set SN by eye** box: at SRn 120°, SRz 0°, drive the sample's top
surface onto the camera reference line, enter the SN read there and press *Set SN by eye*.

Open it from the **Samples & devices** card. Then press **Samples and devices done**, at the bottom of the same box. It asks whether the sample heights are
accurate:

- **Yes** (e.g. wafers of known thickness): the start positions take SN from H, so the sample is on the analyser
  focus.
- **No**: SN is estimated from the values of *Set SN by eye*; for a sample without one, *First position…* asks
  for it.
- **Cancel**: stay in the tab.

(An SN typed but not set is asked about first, as QuickAlignment does.) The plate is saved as
`plate_session.json` in the data folder (QuickAlignment opens it again with *Open…*) and the window closes: from
now on the assistant works with these samples, and **Targets & positions** lists them. Opening the card again
with the same plate and optic brings the saved plate back.

## 4. The beamtime screens

Three windows are used for the rest of the beamtime, each opened from its card of the main panel.

**ARPES viewer**, the experimental version: the program you know, simplified for the beamtime.

![ARPES viewer, experimental version](images/03_arpes_viewer.png)

- Files come in with **Quick add…** (the data folder is listed when it starts, and when you change it in the main panel); **Rename**, **Save** and
  **Remove** sit beside it. Double-click a file to open it.
- **Beamline files** (beside *Pick files*): the files of the project folder on Ruche, once Data acquisition is
  connected (Data storage: proposal number and password). Choose one (filter by name or sample folder): it is
  fetched from Ruche to srv5 and listed; the fetched copies are deleted when ARPES viewer closes. com-antares files
  are opened where they are. One ARPES viewer per server: starting it again brings the open one to the front.
- **One *Tools* column**: E_F (Fermi edge fit, Fermi surface correction), the detector grid, the k conversions,
  the core-level check, EDC / MDC fits, kz, the Brillouin zone overlay. Not here: smoothing, second derivative,
  curvature, stack plots, detector corrections, background subtraction, the 3-D views, the figure composer, the
  crystal and band tools (set in `configs/assistant.json`, section 11).
- Its windows carry the **Beamtime Assistant's buttons** (in brown, on a row of their own at the top): *Go to the red
  target* in a SPEM window (section 6), *Line → SRn* and *Cursor → lens axis* in a map window (section 7).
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

**The Beamtime Assistant's window** (*targets and next positions*), apart from the hardware panel:

| | |
|---|---|
| **Target**, **First position…** | the sample or device, its height and where its SN comes from; its first positions (section 5) |
| **Next** | what to do next, and which button of ARPES viewer gives what |
| the result | the last answer: the positions in the file → new → change, and what to watch (range, collisions, distance from the analyser focus) |

## 5. The first position of a target

Choose the **Target** and press **First position…**. SN follows the answer given at *Samples and devices done*:
from H if the heights are accurate, else the SN set by eye (asked here if the sample has none).

The answer is the order of the moves: **1** SN and the optic (ZPS / CPS), **2** ST and SZ with the piezo at
150 / 150 µm, **3** a PIX × PIY SPEM, 0 … 300 µm.

![First position of FlakeA](images/04_first_position.png)

## 6. SPEM → Go to

Open the SPEM in ARPES viewer, put the **cursor** of the spatial map on the point you want and press **Go to
the cursor ▶**, on the *Beamtime Assistant* row at the top of the window.

![Go to the cursor in ARPES viewer's SPEM window](images/05_viewer_spem_goto.png)

The answer opens beside the window, in the Beamtime Assistant's window, and in the set-point fields of Main
Chamber Positions. It puts that point **on the beam
at PIX = PIY = 150 µm, in focus**:

- from a coarse image (S-T × S-Z, piezo at the centre): that ST / SZ, and the optic position for focus on the
  surface the beam then lands on;
- from a piezo image (PI X × PI Y): QuickAlignment's *Centre the piezo* — SN kept, ST / SZ take over the piezo
  offset, the point slides along the beam and the optic refocuses on it (recommended); or ST / SN / SZ all move
  and the optic stays (shown below it).

![The next positions, beside the SPEM window](images/06_viewer_next_positions.png)

The usual sequence: a coarse SPEM finds the sample (the plate is rarely exactly where the configuration says: it
can sit 0–2 mm off in SZ), **Go to**, then a piezo SPEM, **Go to** the feature you want:

![Go to on a piezo SPEM](images/08_viewer_fine_spem_goto.png)

![Go to from the piezo SPEM, in the Beamtime Assistant's window](images/09_positions_fine_spem.png)

## 7. Map → rotation

**A direction along (or across) the slit.** Open the map in ARPES viewer. With **Plot tools** (its top row) draw
a **Line at an angle** — or a vertical / horizontal line — along the high-symmetry direction you want, e.g. Γ-K
through two spots of the constant-energy contour (drag the line to adjust it). Then press **Line → SRn** (on the
*Beamtime Assistant* row at the top) and choose *Turn the line along the slit* or *Turn the line across the
slit*. The line selected in Plot tools is used, else the last one drawn. No k conversion is needed.

![A line drawn with Plot tools on the map](images/10_viewer_map_line.png)

![Plot tools](images/11_viewer_plot_tools.png)

The answer gives the SRn (of the turns 180° apart, the one inside the usable SRn range), and the positions after
the turn that keep the measured point on the beam: *SN kept* (how the stage is run) or *SN corrected* (onto the
analyser focus); the recommended one is written into the set-point fields.

![Line → SRn](images/12_viewer_line_to_srn.png)

![The turn, in the Beamtime Assistant's window](images/13_positions_rotation.png)

**A point to the lens axis.** Switch on the map's readout cursor, put it on the point (Γ, or a K / M point) and
press **Cursor → lens axis**. First answer, the usual way: **SRz only** (SRn kept), with the deflector angle at
which the point then sits on the lens axis. Second: SRn and SRz that bring the point exactly to the lens axis —
the stage has no tilt about the horizontal axis, so a point away from the slit needs SRn as well.

After a rotation, take a piezo SPEM again and **Go to** the feature: the turn keeps the point within the
accuracy of the calibration (tens of µm), the SPEM tells exactly.

## 8. Undulator and beamline optics

The two buttons beside the title of Motor positions open Python Control's **Undulator** (machine,
beamline energy, the undulator in use) and **Beamline optics** (M1, slits, Wolter mirrors, monochromator)
panels, read from the same source. The undulator in use (HU60 / HU256, given by the control room) is selected as
in Python Control.

The photon energy matters for the optic: the configurations hold at 95 eV and a zone plate's focal length grows
with hv. QuickAlignment now carries the optic against photon energy (`configs/stage_alignment/optics_vs_hv.json`);
the positions computed for a file use the photon energy recorded in it.

## 8b. Data acquisition

The **Data acquisition** card opens ANTARES Python Control's Data acquisition program as it is: the same launcher
with its cards and the same windows (only its title says where it reads).

![Data acquisition](images/17_data_acquisition.png)

| Card | What |
|---|---|
| Analyser (GenAcqTE.vi) | the MBS analyser as on the LabVIEW front panel, with its E vs K image |
| Map/Cut, Photon Energy, SPEM, Focus | the four analyser measurements (one window open at a time) |
| Beamline Alignment | M1 and the photodiodes |
| Custom scan (user) | a list of measurements run one after the other |
| Data storage | the SOLEIL RecordingManager (paths, file names, NeXus recording) |
| Data viewer | Python Control's Data viewer, a program of its own: the 2D cut of every point, the map or SPEM image |

![Map/Cut](images/18_map_cut.png)

- **Opening a card sends nothing and runs nothing.** A scan window starts the Data viewer beside it; a scan, a
  test run or a dry run only starts from its own button.
- **Where it reads**: with `"backend": "tango"`, the beamline through PyTango, **read only** whatever the settings
  say (readings, Dry run and the Data viewer work; Start, Go and the commands are refused: a move or a scan of the
  Beamtime Assistant goes through its safety checks and the approval of the agent window). On the digital twin,
  Python Control's simulated devices: nothing leaves the PC and the scans can be tried.
- It has its own readings, apart from Motor positions. The Data viewer follows the scans of this Data acquisition
  only (Python Control's copy inside the Beamtime Assistant); the scans of the twin write there, not in the data
  folder.
- Before every scan Python Control checks, on the positions read then, the limits and the size of 2D scans
  (combine the slices to 20). Its own anti-collision check is off here: the assistant's moves and scans go through
  its safety checks (QuickAlignment model) instead.
- How each window works: Python Control's `README.md`, section *Data acquisition*.
- The *Data acquisition* card always starts Python Control's own Data acquisition program (programs/python_control;
  one per server: an open one comes to the front; with the twin its simulated devices). **On the beamline servers**
  (ANTARES-srv) `configs/assistant.json` gets `"python_control": {"launch": [...]}`: the *Motor positions* card then
  starts Python Control's own program too (reading and writing as that program). `"ui": {"ai_assistant": false}` hides the *AI assistant* card (srv: until it is
  opened to the users).

## 9. The AI assistant and the agent (optional)

The agent is an AI app (Claude, or LM Studio with a local model such as Qwen 27B …) that runs the loop *go to
the target → coarse SPEM → piezo SPEM → focus scan → map → rotation → measurement plan* through the Beamtime
Assistant's MCP server. It has only the core tools — `status`, `next_actions`, `run_step`, `wait_approval`,
`ask_user`, `judgment`, `journal`, `stop` — so that a small model has little to choose from and nothing to
invent; the panels, QuickAlignment's computations and the data folder stay yours.

**Once**: add the server to the AI app's MCP settings. The entry is in `mcp_settings.txt` in the program's folder
(written when the program starts; Claude desktop: *Settings → Developer → Edit config*; LM Studio: *mcp.json*).
It does not change from one beamtime to the next: the server works on the Beamtime Assistant open on screen.

**Each beamtime**: the **AI assistant** card of the main panel. Its window is the main panel's, not ARPES viewer's: it stays open whether ARPES viewer is open or not, and it monitors every card.

![The AI assistant window](images/14_ai_assistant.png)

- **Top**: one line per card — data folder, Samples & devices (plate, optic, samples done, heights), ARPES viewer
  (open or not), Motor positions, Targets & positions (last answer), the agent (paused, last step) — and a yellow
  button when a move, a scan or a question waits for approval.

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
there (only there).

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
| 1 | The plate model: plate photo, microscope photos, samples and devices with their heights (**Samples & devices**, section 3) | you |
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

**The network data folder.** Set it in the main panel (*Data folder*, e.g. `\\server\share\beamtime\2026-12`) or
in `configs/assistant.json` (`data_folder`, written with `\\` or `/`). Listing and reading take time there: the
listing is kept a few seconds (`data_cache_s`) and a file is read once and kept in memory. A file still being
written does not count until it reads as complete; answer *not yet* and then *yes* a bit later.

**Running it with Qwen.**

1. Start the model server (llama.cpp), on this PC or one it reaches:

```bash
llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080
```

2. Start the Beamtime Assistant (double-click `BeamtimeAssistant.pyw`), set the data folder, do step 1 in
   **Samples & devices** (plate, photos, samples and heights). If the model server is not on this PC, set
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
python -m beamtime_assistant.twin_app
```

(or double-click `BeamtimeTwin.pyw`). It opens the same main panel as at the beamtime, always on the twin — a fake
end station with hidden errors (the plate 0.6 mm higher than configured, samples shifted from their marks,
heights and the optic slightly off, crystals turned in-plane) — plus a **Digital twin** card, whose window is:

![The digital twin](images/16_twin_window.png)

It shows the last next positions (from a button of ARPES viewer's windows, or *First position…*): **Move there**
moves the twin to them; **Coarse SPEM**, **Piezo SPEM** and **Map** move and measure there; the new file opens in
ARPES viewer. The twin's plate photo and session are in `<data folder>/twin/`: open the session in the Samples tab
(*Open…*). It is the place to learn the procedure.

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
| `python_control.path` | another Python Control than the bundled one (its folder) |
| `python_control.positions_from` | `"file"` (default) or `"tango"`: where Motor positions reads (reading only) |
| `stage_configs` | QuickAlignment's calibration configurations |
| `routine.coarse_spem` | `true` (default): a coarse S-T / S-Z SPEM before the PIX / PIY SPEM; `false`: straight to the PIX / PIY SPEM (section 9.1) |
| `routine.spem_after_focus` | `true` (default): after the focus correction, back at PIX = PIY = 150 and a SPEM again (step 4); `false`: a finer focus scan instead |
| `autonomy`, `envelope`, `criteria`, `scan_templates`, `llm` | the agent |

## 12. When something goes wrong

- **ARPES viewer does not start**: the bundled copy needs `pyqtgraph` and `scipy`
  (`pip install -r requirements.txt`). Its settings and bridge file are in `~/.antares_beamtime_assistant/arpes_viewer`.
- **ARPES viewer was closed by mistake**: its card in the main panel starts it again. **The main panel was closed by
  mistake**: start the Beamtime Assistant again (the plate is in `plate_session.json` of the data folder: *Open…* in
  the Samples tab).
- **"Not connected to the Beamtime Assistant"** or **"did not answer"** in ARPES viewer: it was not started by
  the Beamtime Assistant's main panel, or the main panel was closed; start the Beamtime Assistant again.
- **"This window's data have no file"**: the buttons work on measured files; open the file itself, not a
  computed dataset.
- **Readings `-----`**: the file does not record that device (only the stage, the piezo, the optic and the photon
  energy are recorded in the assistant's files; NeXus files of COOX carry more).
- **A position is refused or flagged**: read the red lines under the result (out of range, collision with the
  analyser or the optic, too far from the analyser focus).
- Numbers are always shown and read as `1234.5`, whatever the language of the computer.
