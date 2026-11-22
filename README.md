# ANTARES Beamtime Assistant

A local language model (Qwen 3.8 27B through llama.cpp) runs the routine loop of a nano-ARPES beamtime at
ANTARES (SOLEIL) together with a person: **find the sample, focus on it, turn its crystal axis along the slit,
measure, next sample**. The program measures, computes and judges; the model chooses the next step and explains
it; the person approves every move and scan in a window, and answers the questions that are theirs.

**Status (2026-11-22): first version, tested on the digital twin only.** Nothing has been sent to the beamline.
The real backend ("tango") is read only with agent control off by default (`configs/assistant.json`).

```
               person  ──  monitor window: state machine, judgment figure, approvals, chat, STOP
                                 │                    ▲
          local model (llama.cpp, OpenAI tool calls)  │ approve / reject / answer
                                 │                    │
   tools (agent/tools.py, ~20) ──┴── experiment loop (loop/experiment.py) ── proposals ── safety checks
          │                    │                         │                                   │
   judgments (analysis/)   stage (QuickAlignment)   data folder (SPEM, focus scans, maps)   control (Python Control)
   position · focus ·      bring_to_beam, rotate,                                          gateway, scans,
   orientation             found_here, photon energy                                       undulator / optics panels
```

中文简介：用本地模型（Qwen 3.8 27B，llama.cpp）驱动 ANTARES 的实验循环——用 SPEM 与样品照片比对定位样品、
用 focus scan 判断聚焦、用等能面的对称性判断面内转角、由 stage alignment 计算新的样品台与光学元件坐标、
由简化的 Python Control 执行移动和扫描。每一次移动和扫描都要在窗口中由人批准（L1），判断由程序给出数字和图，
模型负责选择下一步、解释，并在需要时询问用户（例如哪个方向沿狭缝）。

## Start

```bash
pip install -r requirements.txt
```

```bash
python -m beamtime_assistant --twin
```

(or double-click `BeamtimeAssistant.pyw`). With `--twin` (default of the shipped settings) everything runs on the
**digital twin**: a fake end station with a hidden truth (plate offset, sample shifts and heights, optic error,
crystal azimuths) that the assistant has to find. Without a model: `--no-model`, then **Next step** runs the
state machine's first suggestion.

### The local model (llama.cpp)

```bash
llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080
```

`--jinja` is needed for tool calls; for a vision model add its `--mmproj` file (the runner then shows the model
the figures of the judgments; set `"vision": false` otherwise). Settings: `"llm"` in `configs/assistant.json`
(`base_url`, `model`, `temperature`, `max_tool_calls_per_turn`, `reset_context_per_target`). Nothing leaves the
computer except to `base_url`.

What the runner does for a 27B model (`agent/runner.py`): a short system prompt (`agent/workflow.py`), ~20 coarse
tools, results cut to a few thousand characters, the model's reasoning (`<think>`) not sent back, the conversation
started over at every new target from a summary the program writes, and *auto-continue* in the window.

### MCP

`python -m beamtime_assistant.agent` serves the same tools over MCP (stdio) to any MCP client, and opens the
window for approvals and questions. Reference: [`src/beamtime_assistant/agent/API.md`](src/beamtime_assistant/agent/API.md)
(generated).

## The loop

For every target (a sample or device of the plate prepared in QuickAlignment):

| State | What happens | Judgment (analysis/) |
|---|---|---|
| GOTO | the predicted ST, SZ, SN (analyser focus), piezo centred, optic in focus | – |
| LOCATE_ROUGH | SPEM on S-T / S-Z around it (smaller once the plate is located) | **position**: the SPEM against the plate photo mapped through the stage model; shift, match score, peak ratio → `found_here` |
| LOCATE_FINE | SPEM on the piezo (0–300 µm) | the same, to a few µm; uniform area → keep the coarse location |
| FOCUS | focus scan across the sharpest edge of the last SPEM | **focus**: edge sharpness against the optic; best position → height corrected (*Fine tunings by ZPS/CPS*), SN to the analyser focus |
| ORIENT | map (DeflX) at E_F | **orientation**: Γ and the mirror lines of the n-fold contour in the plate frame; the person chooses the family along the slit; SRn (stage follows, QuickAlignment's rotate); locate and map again until within 0.5° |
| MEASURE | the person's plan: maps, cuts, photon-energy series (optic follows hv) | – |

Criteria, templates and the envelope: `configs/assistant.json`. Every few tries without success the loop asks
the person instead of insisting.

On the twin (tests): the plate offset is found to 0.03 mm, a located target is within 20 µm of its mark, the
focus within 10 µm of the true one, the crystal azimuth within 0.5°; two targets run from start to finish.

## Safety

- **Approvals**: L0 advises only; **L1** (default) every move and scan waits for *Approve* in the window; L2 runs
  what is inside the envelope (`envelope` in the settings) and asks for the rest. Undulator / optics set-points
  always wait for a person. Only the window approves; no tool can.
- **Before anything moves** (`control/safety.py`): axes one at a time, away from the analyser / optic first and
  towards them last; every value against the limits of Python Control and QuickAlignment; QuickAlignment's
  anti-collision model after every step. A plan with a problem is refused, nothing is sent.
- **Python Control's gateway**: read-only switch, `logs/actions.log` (REFUSED / SENT / OK / FAILED), HU60 /
  HU256 interlock. For "tango": `tango.read_only` and `tango.agent_control_enabled` must both allow.
- **STOP** in the window: the scan, a stop to every stage and optic axis, pending proposals rejected.
- Scans put their axes back (a raster leaves them at its end).

## Data

The judgments read the **data folder** (settings `data_folder`, or *Data folder…* in the window): the
assistant's own scans (`<data_folder>/assistant_scans`, Python Control's result format with the stage positions)
and ANTARES NeXus files (ARPES viewer's reader; **not yet checked on beamline files here**). The journal
(`assistant_journal/*.jsonl`) and the figures (`assistant_figures/`) are written there too.

## Photon energy

The QuickAlignment configurations, and the fixed working distance of the optic, hold at 95 eV. QuickAlignment
now carries the optic against photon energy (`configs/stage_alignment/optics_vs_hv.json`: zone plate focal
length ∝ hv, capillary achromatic, measured points first). `set_photon_energy` sets the beamline energy and
refocuses the optic; the measurement plan step `hv_cuts` does a photon-energy series with the optic following hv.
Until the zone plate focal length (or measured points) is in that file, the zone-plate shift is reported as not
known. Undulator and beamline optics: the panels of Python Control (read, set-points, commands, through approval).

## Repository

```
src/beamtime_assistant/
  analysis/   the three judgments (locate, focus, symmetry), figures, numpy image tools
  stage/      QuickAlignment's AlignmentSession + raster -> plate, reference image, focus at a point, SRn for an axis
  control/    Python Control's gateway and scan engine (simplified), safety, undulator / optics panels
  data/       the data folder; result files and NeXus -> one Dataset
  loop/       the state machine and its steps, proposals (approval queue), journal
  agent/      tools, workflow (system prompt), runner (llama.cpp), MCP server, API.md
  sim/        the digital twin
  ui/         the monitor window
  _vendor/    copies of ANTARES-stage-alignment, ARPES viewer, ANTARES Python Control (devtools/sync_upstream.py)
configs/      assistant.json, acquisition.json, beamline_panels.json, stage_alignment/ (calibrations, optics_vs_hv)
tests/        python -m pytest (the whole loop on the twin, a fake llama.cpp server for the runner)
```

Upstream versions: [UPSTREAM.md](UPSTREAM.md). Never edit `_vendor/`: change upstream, then
`python devtools/sync_upstream.py`.

## Not done yet / to check at the beamline

- Real backend: Python Control's analyser writes, `Start` and the scans were never run on the beamline
  (Python Control's own status); the assistant adds nothing that has been.
- NeXus files from COOX: read with ARPES viewer's reader, axis names from the trajectory; check on real files.
- The SPEM ↔ photo match searches translations only (the rotation comes from the stage model); a photo far from
  straight above needs QuickAlignment's 3D correction first.
- Γ–K / Γ–M are not told apart by the symmetry: the person chooses the family.
- The OSA does not follow the zone plate when hv changes.
