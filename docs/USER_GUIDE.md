# ANTARES Beamtime Assistant — user guide

*Version 0.2, 22 November 2026. The screenshots were taken on the digital twin (`devtools/screenshots.py`).*

The Beamtime Assistant puts together, for a nano-ARPES beamtime at ANTARES, the parts of three programs you
already know:

| You do | With | Comes from |
|---|---|---|
| choose the plate and the optic, mark the samples and devices | QuickAlignment's start dialog and Samples tab | ANTARES-stage-alignment |
| look at SPEM images, maps, cuts | ARPES viewer (experiment tool panel) | ARPES viewer |
| read the stage, the optics, the undulator and the beamline optics | Main Chamber Positions, Undulator, Beamline optics | ANTARES Python Control |
| get the next motor positions from what you see | the **ANTARES** dock | the assistant |
| let a local model run the routine loop (optional) | the agent window | the assistant |

**This version only shows.** Main Chamber Positions is read only and takes its values from the experiment
info of the file you are looking at; the next positions are numbers you set by hand (Python Control / COOX). It
becomes the operating version once Python Control's writing has been tested on the beamline.

Contents: [Start](#1-start) · [Plate and optic](#2-plate-optic-and-data-folder) ·
[Samples and devices](#3-samples-and-devices) · [The beamtime screens](#4-the-beamtime-screens) ·
[First position](#5-the-first-position-of-a-target) · [SPEM → Go to](#6-spem-go-to) ·
[Map → rotation](#7-map-rotation) · [Undulator and beamline optics](#8-undulator-and-beamline-optics) ·
[The agent](#9-the-agent-optional) · [The digital twin](#10-the-digital-twin) · [Settings](#11-settings) ·
[When something goes wrong](#12-when-something-goes-wrong)

## 1. Start

Once:

```bash
pip install -r requirements.txt
```

Then double-click `BeamtimeAssistant.pyw`, or:

```bash
python -m beamtime_assistant
```

(from `src/`, or after `pip install -e .`). `--twin` runs everything on the digital twin (section 10, the
default of the shipped settings); `--tango` on the beamline (read only).

## 2. Plate, optic and data folder

QuickAlignment's own start dialog: which sample plate is mounted (standard, gating, custom) and which focusing
optic (capillary or zone plate + OSA). The newest calibration configuration of that optic is used.

![QuickAlignment's start dialog](images/01_plate_and_optic.png)

Then choose the **data folder**: where the SPEM images, maps and focus scans of this beamtime are written. The
assistant reads them there; ARPES viewer lists them.

## 3. Samples and devices

QuickAlignment's window with its **Samples** tab only, as you know it: open a photo of the plate (*From
photo…*), mark the sample-area corners and the samples, add devices (*Add device*, *Device from photo…*), type
the heights H.

![The Samples tab](images/02_samples.png)

If a height is not known exactly, *Set SN by eye* in the same tab: at SRn 120°, SRz 0°, drive the sample's top
surface onto the camera reference line and enter the SN read there.

Press **Samples and devices done** (bottom right). The plate is saved as `plate_session.json` in the data folder
(QuickAlignment opens it again with *Open…*) and the window closes: from now on the assistant works with these
samples.

## 4. The beamtime screens

Two windows stay open for the rest of the beamtime:

**ARPES viewer**, the experiment version: the program you know, with its tool panel kept to what is used during
a beamtime — *Basic* complete, *Advanced* with the EDC and MDC fits only, no *Figure* section. The data folder is
listed; double-click a file to open it. (The tools kept are set in `configs/assistant.json`, section 11.)

![ARPES viewer, experiment version](images/04_arpes_viewer.png)

**Main Chamber Positions** of Python Control, with two more buttons beside its title, **Undulator** and
**Beamline optics**, and the **ANTARES** dock on its right.

- Its readings are those of the file you look at in ARPES viewer (its experiment info: the stage, the piezo, the
  optic, the photon energy when it was measured). The pill says *Tango: experiment info of the file …*; values
  the file does not hold show `-----`.
- It is **read only**: the *Set* buttons are greyed out; *STOP ALL MOTORS* and *CLOSE FRONT END* send nothing.
- The next positions computed by the dock are written into its **New value** fields, highlighted in yellow, ready
  for the day *Set* is allowed.

The dock, from top to bottom:

| | |
|---|---|
| **Open ARPES viewer**, **Data folder → ARPES viewer** | start ARPES viewer (done once at the start), list the data folder in it again |
| **Target**, **First position…** | the first positions of a sample or device (section 5) |
| the window list, **Read ARPES viewer** | the SPEM and map windows open in ARPES viewer, with their cursors; choosing one shows its file's readings in Main Chamber Positions |
| **Go to the red target (SPEM)** | section 6 |
| **Sample rotation → SRn (map)**, **Map cursor → lens axis** | section 7 |
| the result | the positions: in the file → new → change, and what to watch (range, collisions, distance from the analyser focus) |
| **Twin: …** | only with the digital twin (section 10) |
| **Agent…** | the agent window (section 9) |

The dock asks ARPES viewer only when you press one of its buttons (through ARPES viewer's agent bridge; the
requests appear in ARPES viewer's AI-assistant step list).

## 5. The first position of a target

Choose the **Target** and press **First position…**. The assistant asks whether the sample height H is known
exactly:

- **Yes** (e.g. a wafer of known thickness): SN follows from H, so the sample is on the analyser focus.
- **No**: give the SN set by eye (at SRn ref, SRz 0, the top surface on the camera reference line).

The answer is the order of the moves: **1** SN and the optic (ZPS / CPS), **2** ST and SZ with the piezo at
150 / 150 µm, **3** a PIX × PIY SPEM, 0 … 300 µm.

![First position of FlakeA](images/03_first_position.png)

## 6. SPEM → Go to

Open the SPEM in ARPES viewer and put the **red target** (the readout cursor of the spatial map) on the point you
want. Then **Read ARPES viewer** and **Go to the red target (SPEM)**.

![The red target on a coarse SPEM in ARPES viewer](images/05_viewer_coarse_spem_target.png)

The answer puts that point **on the beam at PIX = PIY = 150 µm, in focus**:

- from a coarse image (S-T × S-Z, piezo at the centre): that ST / SZ, and the optic position for focus on the
  surface the beam then lands on;
- from a piezo image (PI X × PI Y): QuickAlignment's *Centre the piezo* — SN kept, ST / SZ take over the piezo
  offset, the point slides along the beam and the optic refocuses on it (recommended); or ST / SN / SZ all move
  and the optic stays (shown below it).

![Go to from the coarse SPEM](images/06_goto_from_coarse_spem.png)

The usual sequence: a coarse SPEM finds the sample (the plate is rarely exactly where the configuration says: it
can sit 0–2 mm off in SZ), **Go to**, then a piezo SPEM, **Go to** the feature you want:

![The red target on a piezo SPEM](images/07_viewer_fine_spem_target.png)

![Go to from the piezo SPEM](images/08_goto_from_fine_spem.png)

## 7. Map → rotation

**A direction along the slit.** Open the map in ARPES viewer, open its **k conversion (map)…** and use **Set
rotation from contour…** to pick the direction that should lie along the slit: ARPES viewer writes the angle into
**Sample rotation**. Then **Read ARPES viewer** and **Sample rotation → SRn (map)**.

![The map in ARPES viewer](images/09_viewer_map.png)

![ARPES viewer's k conversion with the sample rotation](images/10_viewer_k_conversion.png)

The answer gives the SRn (QuickAlignment's conversion of ARPES viewer's sample rotation; of the two turns 180°
apart, the one inside the usable SRn range), and the positions after the turn that keep the measured point on
the beam: *SN kept* (how the stage is run) or *SN corrected* (onto the analyser focus); the recommended one is
written into the set-point fields.

![Sample rotation → SRn](images/11_rotation_to_srn.png)

**A point to the lens axis.** Switch on the map's cursor, put it on the point (Γ, or a K / M point), **Read ARPES
viewer**, **Map cursor → lens axis**. First answer, the usual way: **SRz only** (SRn kept), with the deflector
angle at which the point then sits on the lens axis. Second: SRn and SRz that bring the point exactly to the
lens axis — the stage has no tilt about the horizontal axis, so a point away from the slit needs SRn as well.

After a rotation, take a piezo SPEM again and **Go to** the feature: the turn keeps the point within the
accuracy of the calibration (tens of µm), the SPEM tells exactly.

## 8. Undulator and beamline optics

The two buttons beside the title of Main Chamber Positions open Python Control's **Undulator** (machine,
beamline energy, the undulator in use) and **Beamline optics** (M1, slits, Wolter mirrors, monochromator)
panels, read from the same source. The undulator in use (HU60 / HU256, given by the control room) is selected as
in Python Control.

The photon energy matters for the optic: the configurations hold at 95 eV and a zone plate's focal length grows
with hv. QuickAlignment now carries the optic against photon energy (`configs/stage_alignment/optics_vs_hv.json`);
the positions computed for a file use the photon energy recorded in it.

## 9. The agent (optional)

**Agent…** opens the agent window: a local model (Qwen through llama.cpp) runs the loop *go to the target →
coarse SPEM → piezo SPEM → focus scan → map → rotation → measurement plan*, judging each measurement itself
(SPEM against the photo, focus from the edge sharpness, symmetry axes of the map) and asking you what is yours to
decide (which direction along the slit, what to measure).

![The agent window](images/12_agent_window.png)

Every move and scan waits for **Approve** in this window (autonomy L1); L0 only advises; L2 runs what is inside
the envelope set in `configs/assistant.json`. **STOP** stops the scan and every axis. Without a model, **Next
step** runs the state machine's suggestion yourself. Starting the model:

```bash
llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080
```

(`--jinja` is needed for tool calls; add `--mmproj …` for a vision model.) On the beamline the agent only acts
once `tango.read_only` is false and `tango.agent_control_enabled` is true in the settings.

## 10. The digital twin

With `--twin` (the shipped default) nothing real is moved: a fake end station with hidden errors (the plate
0.6 mm higher than configured, samples shifted from their marks, heights and the optic slightly off, crystals
turned in-plane) answers the scans. Its plate photo and session are in `<data folder>/twin/`: open the session
in the Samples tab (*Open…*). The **Twin:** buttons of the dock move the twin to the last answer and measure
there (a coarse SPEM, a piezo SPEM or a map); the result opens in ARPES viewer. It is the place to learn the
procedure.

## 11. Settings

`configs/assistant.json` (every key optional; numbers with "."):

| Key | What |
|---|---|
| `backend` | `"twin"` or `"tango"` |
| `tango.read_only`, `tango.agent_control_enabled` | both must allow before anything is sent (default: read only, agent off) |
| `data_folder` | default data folder |
| `arpes_viewer.tools` | the tool panel: `{"Basic": "all", "Advanced": ["edcfit", "mdcfit"]}` (sections and tool ids of ARPES viewer; a section left out is not shown) |
| `arpes_viewer.path` | another ARPES viewer than the bundled one (its folder) |
| `python_control.path` | another Python Control than the bundled one (its folder) |
| `stage_configs` | QuickAlignment's calibration configurations |
| `autonomy`, `envelope`, `criteria`, `scan_templates`, `llm` | the agent |

## 12. When something goes wrong

- **ARPES viewer does not start**: the bundled copy needs `pyqtgraph` and `scipy`
  (`pip install -r requirements.txt`). Its settings and bridge file are in `~/.antares_beamtime_assistant/arpes_viewer`.
- **"ARPES viewer did not answer"** after it was closed: press **Open ARPES viewer** again.
- **Readings `-----`**: the file does not record that device (only the stage, the piezo, the optic and the photon
  energy are recorded in the assistant's files; NeXus files of COOX carry more).
- **A position is refused or flagged**: read the red lines under the result (out of range, collision with the
  analyser or the optic, too far from the analyser focus).
- Numbers are always shown and read as `1234.5`, whatever the language of the computer.
