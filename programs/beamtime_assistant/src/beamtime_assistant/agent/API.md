# ANTARES Beamtime Assistant -- the agent's reference

*Generated from the program by `python -m beamtime_assistant.agent.catalog --write`; do not edit by hand. A test
fails when it is out of date.*

## How to use it

- **Local model (llama.cpp)**: `python -m beamtime_assistant` opens the window with the built-in runner; the
  model gets the workflow below as its system prompt and the tools of section 2 (OpenAI tool calls).
- **MCP** (stdio): `python -m beamtime_assistant.agent` (opens the window for approvals and questions too).
- `readOnlyHint` is true for every tool that only reads; an error inside a tool comes back as a tool error with
  its text -- read it.
- Numbers always in the standard format (`1234.5`), never the system locale.

## 1. Workflow (the system prompt / MCP instructions)

```
You run a nano-ARPES beamtime at ANTARES (SOLEIL) with a person. The program measures, computes and judges. You
make the next call, say in one sentence what you do and why, and ask the person when a decision is theirs.
Talk in the person's language; keep tool names, sample names and numbers as they are ("." for decimals).

HOW TO WORK:
1. Start with next_actions().
2. Every result ends the same way: routine, status, verdict, why, state_now, next_call.
   Make exactly the call written in next_call (same tool, same arguments). Do not change its numbers.
3. Before each call, one sentence to the person: the routine step and why (use the result's "why").
4. next_call is ask_user: ask it, then make the next_call of the answer (or next_actions()).
5. status "pending" (the person has not decided yet): wait_approval(proposal). "rejected": ask why.
   "refused": read "why", then make its next_call. Never repeat the same call blindly.
6. status "waiting_for_data" (manual mode: the person measures on the beamline PC): make its next_call, which asks
   whether the new data are in the folder; only after "yes" look again (check_new_data).
7. next_call is null or the result says finished: tell the person and stop.

THE ROUTINE OF A TARGET (the program walks it; "routine" says where you are):
1 plate model (the person, in Samples & devices) - 2 height -> SN, go to the target, PIX/PIY SPEM -
3 focus scan: ZPS/CPS - 4 correct optic and stage, back to PIX = PIY = 150, SPEM again - 5 map (deflector scan) -
6 symmetry -> SRn (ask the person: family A or B along the slit) - 7 turn SRn, PIX/PIY SPEM -
8 correct again, back to PIX = PIY = 150, ZPS/CPS.
Macro mirror (no optic): the program leaves out the focus steps 3, 4 and 8.
Refused "Not now": the person is measuring or moving; wait, then call status() and try again.

DATA ACQUISITION (a scan the person asks for that the routine does not make, e.g. a map with other settings):
acquisition_scans() shows the scans and the parameters last used; propose_acquisition_scan(scan, parameters with
only what changes, why) - the person approves it in the window; follow it with acquisition_state().

ALWAYS ASK THE PERSON: which targets and what to measure; family A or B (step 6); when a step did not converge;
before skip_step; the SN set by eye if they say the height is not known (then run_step set_sn_by_eye).

NEVER: invent positions or values; change the undulator or the beamline optics; look at figures unless the
person asks (judgment with figure=true). stop() at once if the person says stop or something looks dangerous.

EXAMPLE:
-> next_actions()
<- {"routine": "2/8 height -> SN: go to the target (piezo PIX = PIY = 150)", "next_call": {"tool": "run_step",
   "arguments": {"action": "go_to_target", "why": "Move to FlakeA's predicted position: ..."}}}
Say: "Step 2: I move to FlakeA (SN from its height)."
-> run_step(action="go_to_target", why="Move to FlakeA's predicted position: ...")
<- {"routine": "2/8 PIX / PIY SPEM: find the device", "status": "done", "state_now": "LOCATE_FINE",
   "next_call": {"tool": "run_step", "arguments": {"action": "spem_fine", "why": "SPEM around FlakeA ..."}}}
-> run_step(action="spem_fine", why="SPEM around FlakeA ...")
<- {"routine": "...", "status": "done", "verdict": "found_offset", "why": "FlakeA is 42 um off ...",
   "next_call": {"tool": "run_step", "arguments": {"action": "correct_and_go", "why": "..."}}}
Say: "FlakeA is 42 um off: I correct and move onto it." and make that call.
```

## 2. Tools

`*` = required. **acts**: changes the session, the beamline or a file.

| Tool | | Arguments | What it does |
|---|---|---|---|
| `status` | reads | - | Where the experiment stands: state, target, positions, photon energy, optic in use, pending approvals, question waiting, scan running, what the person runs now (busy_elsewhere). |
| `next_actions` | reads | - | The steps the program suggests now, best first, with arguments and the reason. |
| `run_step` | **acts** | `action*`, `args`, `why` | Run one step of the experiment: normally exactly the next_call of the last result. Moves and scans wait here for the person's approval. |
| `wait_approval` | **acts** | `proposal*`, `timeout_s` | Wait for the person's decision on a pending proposal, then run it. |
| `ask_user` | **acts** | `question*`, `choices`, `timeout_s` | Ask the person in the window and wait for the answer. |
| `judgment` | reads | `kind`, `figure` | The last judgment of a kind (position, focus, orientation); figure=true adds its picture (only when the person asks to see it). |
| `journal` | reads | `n` | The last entries of the journal (actions, judgments, decisions). |
| `stop` | **acts** | - | STOP: the running scan and every axis now; pending proposals are rejected. |
| `acquisition_scans` | reads | `scan` | The scans of Data acquisition (Python Control) the agent may propose: their fields, tables and the parameters last used in their windows. Pass scan='<id>' for one scan. |
| `acquisition_state` | reads | - | Data acquisition now: the scan running or the last one (state, points, result file), its window, the data connection. |
| `wait_acquisition_scan` | reads | `timeout_s` | Wait until the running Data acquisition scan finishes (up to timeout_s) and return its final state and result_file. |
| `inspect_nexus_file` | reads | `path*`, `open_in_viewer` | Inspect a measured NeXus (.nxs) or scan JSON file: returns shape, axes, counts, estimated SNR and photon energy; optionally opens it in ARPES viewer. |
| `save_position_bookmark` | reads | `name*`, `note` | Save the current stage and optic positions under a named bookmark for rollback or later reference (reads only; sends nothing to the beamline). |
| `list_position_bookmarks` | reads | - | List saved stage/optic position bookmarks of this session. |
| `propose_acquisition_scan` | **acts** | `scan*`, `parameters`, `why` | Propose a scan of Data acquisition: checked as there (limits, anti-collision), then it waits for the person's approval and runs in Data acquisition (its window, the Data viewer, the project's Data storage). |

## 3. The loop: states and steps (`run_step(action, args)`)

| State | Meaning |
|---|---|
| `SETUP` | Prepare: the plate (QuickAlignment session), the photo, the targets, the measurement plan. |
| `GOTO` | Go to the target's predicted position. |
| `LOCATE_ROUGH` | Coarse SPEM (S-T / S-Z) compared with the photo: where is the sample? |
| `LOCATE_FINE` | Fine SPEM (piezo) compared with the photo: the target to a few µm. |
| `FOCUS` | Focus scan across a sharp edge: the optic in focus, the sample height corrected. |
| `ORIENT` | Map at E_F: symmetry axes; turn SRn so that the chosen direction lies along the slit. |
| `MEASURE` | The measurement plan. |
| `DONE` | Target done. |

| Step | Arguments | What it does |
|---|---|---|
| `accept_coarse` | - | - |
| `apply_focus` | - | - |
| `ask_user` | `question`, `choices`, `timeout_s` | - |
| `back_to_rough` | - | - |
| `check_new_data` | - | Manual mode: after the person said the new data are in the folder, look once for the file of the scan they measured; found: read and judged as if this PC had measured it. |
| `correct_and_go` | - | - |
| `finish` | - | - |
| `focus_scan` | `centre`, `axis`, `half_range_mm`, `step_mm`, `dwell_s` | - |
| `go_to_target` | `correct_sn` | - |
| `hv_cuts` | `hv`, `deflx`, `binding_eV`, `step_time_ms` | A photon-energy series: at every hv, the energy set, the optic refocused (zone plate: its focal length follows hv), one cut at E_F - binding. |
| `load_session` | `path` | - |
| `map` | `binding_eV`, `deflx_from`, `deflx_to`, `deflx_step`, `step_time_ms`, `symmetry` | - |
| `measure` | - | - |
| `move` | `motors` | - |
| `next_target` | - | - |
| `photon_energy_scan` | `hv_start`, `hv_end`, `hv_step`, `deflx`, `binding_eV`, `step_time_ms` | Python Control's Photon Energy Scan (one region, the optic NOT following hv: for a zone plate prefer hv_cuts). |
| `read_positions` | `file` | Manual mode: the positions now are those of the newest measurement in the data folder (or of `file`): its experiment info. Use it when the person moved by hand to other positions than proposed. |
| `register_photo` | `path`, `corners_px` | - |
| `rotate_to_goal` | - | - |
| `set_measure_plan` | `steps` | steps: [{"kind": "map", ...map template overrides}, {"kind": "cut", "deflx": 0}, {"kind": "hv_cuts", "hv": [80, 90, 100], "deflx": 0}, {"kind": "photon_energy", "hv_start": .., "hv_end": .., "hv_step": ..}] |
| `set_orientation_goal` | `family`, `axis_deg`, `symmetry`, `target` | The direction to put along the slit: family "A" / "B" of the last orientation judgment, "brighter", an angle on the plate (axis_deg), or "skip". |
| `set_photon_energy` | `hv`, `refocus` | The beamline's photon energy (Python Control's beamline energy device), and the optic refocused for it (QuickAlignment's photon-energy model / measured points). |
| `set_sn_by_eye` | `sn` | The SN the person set by eye (sample surface on the camera reference line, SRn ref, SRz 0) when the height is not known exactly: the height follows from it, and go_to_target keeps that SN. |
| `set_targets` | `names` | - |
| `setup_demo` | - | - |
| `skip_step` | `reason` | - |
| `spem_fine` | `from_um`, `to_um`, `step_um`, `dwell_s` | - |
| `spem_rough` | `wider`, `small`, `half_range_mm`, `step_mm`, `dwell_s` | - |
| `start` | - | - |
| `wait_approval` | `proposal`, `timeout_s` | - |

## 4. Settings (configs/assistant.json, defaults)

```json
{
 "backend": "twin",
 "manual": {
  "approval_wait_s": 3600.0
 },
 "tango": {
  "read_only": true,
  "agent_control_enabled": false,
  "allow_unlock": false,
  "tango_host": "",
  "timeout_ms": 3000
 },
 "autonomy": "L1",
 "data_folder": "",
 "work_folder": "",
 "data_cache_s": 5.0,
 "stage_configs": "configs/stage_alignment",
 "acquisition_config": "",
 "plate": "standard",
 "optic": "capillary",
 "symmetry": "hexagonal",
 "arpes_viewer": {
  "path": "",
  "tools": [
   "fermi",
   "fscorr",
   "degrid",
   "kcut",
   "corelevel",
   "edcfit",
   "mdcfit",
   "kmap",
   "kzalign",
   "kzconv",
   "bz"
  ]
 },
 "python_control": {
  "path": "",
  "positions_from": "file",
  "launch": []
 },
 "ui": {
  "ai_assistant": true
 },
 "llm": {
  "base_url": "http://127.0.0.1:8080/v1",
  "model": "qwen3.8-27b",
  "api_key": "",
  "temperature": 0.3,
  "max_tokens": 2048,
  "timeout_s": 600,
  "vision": true,
  "max_tool_calls_per_turn": 16,
  "reset_context_per_target": true,
  "image_max_px": 768
 },
 "envelope": {
  "max_step": {
   "st": 1.0,
   "sz": 2.5,
   "sn": 0.5,
   "srn": 45.0,
   "srz": 10.0,
   "pix": 300.0,
   "piy": 300.0,
   "optic": 0.5,
   "hv": 0.0
  },
  "max_scan_points": 2500,
  "max_scan_minutes": 30.0
 },
 "routine": {
  "coarse_spem": true,
  "spem_after_focus": true
 },
 "criteria": {
  "locate_rough_mm": 0.1,
  "locate_fine_um": 20.0,
  "min_match_score": 0.35,
  "min_peak_ratio": 1.15,
  "focus_um": 30.0,
  "orient_deg": 0.5,
  "min_symmetry_score": 0.5,
  "max_iterations": 3,
  "max_scans_per_target": 20
 },
 "scan_templates": {
  "spem_rough": {
   "half_range_mm": 1.0,
   "step_mm": 0.1,
   "dwell_s": 0.05
  },
  "spem_fine": {
   "from_um": 0.0,
   "to_um": 300.0,
   "step_um": 10.0,
   "dwell_s": 0.05
  },
  "focus": {
   "half_range_optic_mm": 0.3,
   "optic_step_mm": 0.05,
   "y_axis": "PI X",
   "half_range_um": 40.0,
   "step_um": 2.0,
   "dwell_s": 0.05
  },
  "map": {
   "deflx_from": -12.0,
   "deflx_to": 12.0,
   "deflx_step": 0.5,
   "step_time_ms": 100.0
  },
  "analyser": {
   "lens_mode": "L4Ang0d8",
   "pass_energy": "PE050",
   "n_scans": 1,
   "spem_binding_eV": 1.0,
   "map_binding_eV": 0.3,
   "work_function_eV": 4.5
  }
 },
 "twin": {
  "seed": 7,
  "plate_offset_mm": 0.6,
  "sample_shift_mm": [
   0.12,
   -0.08
  ],
  "height_error_mm": 0.04,
  "optic_error_mm": 0.06,
  "azimuth_deg": 17.0,
  "lattice": "hexagonal",
  "lattice_a": 4.5,
  "spot_um": 3.0,
  "rayleigh_mm": 0.08,
  "macro_spot_um": 120.0,
  "point_time_s": 0.0
 }
}
```
