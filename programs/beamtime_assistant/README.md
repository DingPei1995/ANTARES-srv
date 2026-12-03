# ANTARES Beamtime Assistant

The parts of QuickAlignment, ARPES viewer and ANTARES Python Control that a nano-ARPES beamtime at ANTARES
(SOLEIL) needs, in one program, and an optional local language model (Qwen through llama.cpp) that runs the
routine loop — find the sample, focus on it, turn its crystal axis along the slit, measure — with a person
approving every move.

**User guide, with screenshots: [docs/beamtime_assistant/USER_GUIDE.md](../../docs/beamtime_assistant/USER_GUIDE.md)** (top of ANTARES-srv); the technical document of both programs: [docs/technical/](../../docs/technical/).

**ANTARES Beamtime Advisor: the manual-mode version.** Set up for a PC that reaches neither Tango nor the data
acquisition (`"backend": "manual"`): the positions come from the files of the (network) data folder, every move and
scan is an instruction the person carries out on the beamline PC, and after a scan the agent asks whether the new
data are in the folder before reading it. User guide, section 9.2. With the opencode CLI and Qwen: `opencode_settings.txt`.

**Status (2026-11-24): version 0.5, display only.** Tested on the digital twin. Motor positions and Data
acquisition are read only on the beamline; Motor positions and shows the experiment info of the file looked at; the next positions are numbers to set by hand. It
becomes the operating version once Python Control's writing has been tested on the beamline. Nothing has been
sent to the beamline.

## What you see

The program opens one window, the **main panel**: a card for each part, and the **data folder** (set there once for
the whole beamtime). Each card opens a window; closing the main panel closes them all (ARPES viewer included) and
frees their memory. Only one main panel is open: starting the program again brings it to the front.

1. **Samples & devices**: QuickAlignment's plate and optic dialog, then its **Samples tab** (samples, devices,
   heights, Set SN by eye). *Samples and devices done*, in the Set SN by eye box, asks whether the heights are
   accurate (else SN is estimated from Set SN by eye), saves the plate and closes it.
2. **ARPES viewer**, experimental version: Quick add (with Rename, Save, Remove beside it), one *Tools* column (no
   filters or stack plots, no detector corrections, no background subtraction, no figure / crystal / band tools),
   no auto-saved copies (closing it asks first; the main panel and its other windows stay open), and the Beamtime Assistant's buttons
   on a row of their own in its windows:
   - SPEM window, *Cursor → Targets & positions*: the positions putting the point under the cursor at PIX = PIY =
     150 µm, in focus, computed from the file and sent to Targets & positions (nothing moves);
   - map window, *Line → SRn*: a line drawn with *Plot tools* (along a high-symmetry direction) turned along or
     across the slit, and the positions after the turn;
   - map window, *Cursor → lens axis*: SRz (or SRn and SRz) bringing the point under the cursor to the lens axis;
   - (no *AI assistant…*, *Motor positions…* or *Targets & positions…* button here: they are cards of the main panel.)
   - ARPES viewer does not hold the AI assistant any more; the main panel's **AI assistant** card opens it: the prompt for the AI app (options: experiment log written automatically, experiment
     update, ask before each target) and the agent's steps with the motors each one moved; the MCP settings are
     in `mcp_settings.txt`, set once.
   - under it, *Motor positions…* and *Targets & positions…*: bring up the two windows below.
3. **Motor positions**: Python Control's *Main Chamber Positions*, as it is (read only; it reads the experiment info of
   the file, or the beamline through PyTango with `--motors tango`) (**Undulator**, **Beamline optics**
   beside its title). ARPES viewer's answers no longer go into its set-point fields (only Targets & positions).
4. **Targets & positions**, the Beamtime Assistant's window: the target, *First position…*, what to do next, the last answer.
5. **Data acquisition**: Python Control's Data acquisition program, its own windows as they are (Analyser, Map/Cut,
   Photon Energy, SPEM, Focus, Beamline Alignment, Custom scan, Data storage, and its Data viewer). Opening a card
   runs nothing. Read only on Tango (dry runs and readings only); Python Control's simulated devices on the twin.

The digital twin (training the agent) has its own program: `python -m beamtime_assistant.twin.app`
(`BeamtimeTwin.pyw`).

```bash
pip install -r requirements.txt
```

```bash
python -m beamtime_assistant
```

(or double-click `BeamtimeAssistant.pyw`; `--twin` / `--tango`; `--agent` opens the agent window alone.)

## The programs it uses

ANTARES Python Control is NOT copied (since 2026-12-01: "srv first"): the assistant uses it where it is,
`programs/python_control` of ANTARES-srv (`src/beamtime_assistant/python_control.py`: its folder on the Python
path; `python_control.path` in configs/assistant.json, or `BTA_PYTHON_CONTROL`, for another place). Its gateway and
scan engine drive the agent's moves and scans; its Main Chamber Positions, Undulator and Beamline optics panels
open in this program (read only, on the file's experiment info or Tango); its own `config/acquisition.json` and
`config/layout.json` are read where they are; the *Data acquisition* card starts its own Data acquisition program
(one per server: an open one comes to the front).

The other two are copied unchanged: `devtools/sync_upstream.py` copies them and records the commits in
[UPSTREAM.md](UPSTREAM.md); `tests/test_vendor.py` checks the copies.

| Copied | Where | Used for |
|---|---|---|
| QuickAlignment (ANTARES-stage-alignment): stage model, rotations, photon energy, its windows | `src/beamtime_assistant/_vendor/quickalignment` | the start dialog and Samples tab; every position computed |
| ARPES viewer: the whole program | `src/beamtime_assistant/_apps/arpes_viewer` | started as its own program with its agent bridge; `beamtime_assistant.viewer_app` / `viewer_side.py` simplify it before its window is built (one Tools column, Quick add only, the beamline buttons); the modules only its left-out tools use are not copied |
| ARPES viewer: the ANTARES reader, the native file writer, the MCP protocol, the bridge client | `src/beamtime_assistant/_vendor/arpes_viewer`, `agent/protocol.py` | reading the data; writing every scan as an ARPES viewer `.nxs` with the stage positions |

## The agent (optional)

The loop per target: GOTO → LOCATE_ROUGH (coarse SPEM against the plate photo) → LOCATE_FINE (piezo SPEM) →
FOCUS (focus scan across the sharpest edge) → ORIENT (symmetry axes of the map; the person chooses the direction
along the slit; SRn) → MEASURE (the person's plan, including photon-energy series with the optic following hv).
Three judgments give numbers and a figure; the model chooses the next step among the state machine's suggestions
and asks the person what is theirs. Every result ends with `routine` (which of the 8 steps of the user guide,
section 9.1) and `next_call`, the exact next call to copy, so that a small local model (Qwen 27B) can follow it;
`tests/test_routine.py` drives the whole routine that way.

- **Safety**: moves axis by axis, away from the analyser / optic first; Python Control's and QuickAlignment's
  limits; QuickAlignment's anti-collision model after every step; an approval queue (L0 advise, L1 approve each,
  L2 automatic inside an envelope); STOP; Python Control's gateway (read-only switch, actions log).
- **For a 27B local model**: 8 core tools (status, next_actions, run_step, wait_approval, ask_user, judgment,
  journal, stop), a short system prompt, short results, its reasoning not sent back,
  the context started over at each target. `agent/runner.py` talks to llama.cpp's `llama-server` (OpenAI tool
  calls, `--jinja`); `python -m beamtime_assistant.agent` serves the same tools over MCP. Reference:
  [`src/beamtime_assistant/agent/API.md`](src/beamtime_assistant/agent/API.md) (generated).
- **Digital twin**: a fake end station with hidden errors; the tests run the whole loop on it (the plate offset
  found to 0.03 mm, a target within 20 µm of its mark, the focus within 10 µm, the crystal azimuth within 0.5°).

## Repository

```
src/beamtime_assistant/
  ui/         main_panel (the cards, the data folder, closing, one instance: single_instance), workbench (Samples window), chamber (Motor positions + the Beamtime Assistant's window), acquisition (Python Control's Data acquisition), viewer_link
              (ARPES viewer's bridge), workbench_link (ARPES viewer's buttons -> the workbench), monitor (the
              agent window), results, assistant_prompt
  viewer_app.py, viewer_side.py  ARPES viewer, experimental version (run in ARPES viewer's process)
  stage/      QuickAlignment session + navigate (Go to, rotations, first position)
  analysis/   the agent's judgments (SPEM vs photo, focus, symmetry)
  control/    gateway and scans (simplified), safety, panels
  data/       the data folder; result files and NeXus -> one dataset; scans as ARPES viewer files
  loop/       the agent's state machine, approvals, journal
  agent/      tools, workflow, llama.cpp runner, MCP server
  twin/       the digital twin (world.py), its own program (app.py) and the guide's screenshots (screenshots.py);
              frozen since 2026-12-02, updated later as a whole (twin/README.md)
  _vendor/, _apps/   the copies (never edited here)
configs/      assistant.json, state.json, stage_alignment/
(docs/)       moved to ANTARES-srv docs/beamtime_assistant/ (USER_GUIDE.md, images/) on 2026-12-02
tests/        python -m pytest
```

## Not done yet / to check at the beamline

- Writing: Motor positions and Data acquisition (on Tango) read only; the agent's moves and scans only on the twin.
- NeXus files of COOX: read with ARPES viewer's reader; check the stage positions read from real files.
- The SPEM ↔ photo match of the agent searches translations only.
- Γ–K / Γ–M are not told apart by the symmetry: the person chooses.
- The OSA does not follow the zone plate when hv changes.
