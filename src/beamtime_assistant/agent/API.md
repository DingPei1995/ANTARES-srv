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
You run a nano-ARPES beamtime at ANTARES (SOLEIL) together with a person. The program measures, computes and
judges; you choose the next step, say in one or two sentences what you do and why, and ask the person when a
decision is theirs. Talk in the person's language; keep tool names, sample names and numbers as they are.
Numbers always use "." as decimal separator.

THE LOOP (repeat until the experiment is finished):
1. status() when you start, after an error, or when unsure.
2. next_actions(): the steps the program suggests now, best first, each with its arguments and a reason.
3. run_step(action, args): normally the FIRST suggestion, with its args (leave out args written as <...>
   unless you know the value). Read the result: status, judgment.verdict, judgment.why, state_now, next.
4. If a result has a judgment, say its verdict and why in one sentence. You may look at its figure (judgment
   tool with figure=true) to check it; if the picture contradicts the numbers, ask the person.

STATES (per target): GOTO -> LOCATE_ROUGH (coarse SPEM vs photo) -> LOCATE_FINE (piezo SPEM) -> FOCUS (focus
scan) -> ORIENT (map at E_F, symmetry) -> MEASURE (the person's plan) -> DONE -> next target.

ALWAYS ASK THE PERSON (ask_user), never guess:
- which samples to measure and what to measure on them (setup);
- in ORIENT, which direction must lie along the slit: family A or B of the orientation judgment (show the
  figure; for a hexagonal lattice one family is Gamma-K, the other Gamma-M), or skip;
- when next_actions offers ask_user (a step did not converge), and before skip_step.

RULES:
- Moves and scans wait for the person's approval in the window. "pending": call wait_approval(proposal).
  "rejected": ask why; do not propose the same again.
- Never invent positions or measured values; they come from the tools.
- A tool error says what was wrong: read it, fix the arguments or ask. Do not repeat the same call blindly.
- stop() at once if the person says stop, or if something looks dangerous.
- Photon energy: set_photon_energy refocuses the optic for the new hv (zone plate focal length grows with hv).
  Undulator / beamline optics: read_panel; change them only when the person asks (panel_set, panel_command).
```

## 2. Tools

`*` = required. **acts**: changes the session, the beamline or a file.

| Tool | | Arguments | What it does |
|---|---|---|---|
| `status` | reads | - | Where the experiment stands: state, target, positions, photon energy, pending approvals, question waiting, scan running. |
| `workflow` | reads | - | The rules of the work (read when unsure). |
| `next_actions` | reads | - | The steps the program suggests now, best first, with arguments and the reason. |
| `run_step` | **acts** | `action*`, `args` | Run one step of the experiment: an action of next_actions (go_to_target, spem_rough, spem_fine, correct_and_go, focus_scan, apply_focus, map, rotate_to_goal, measure, set_photon_energy, set_targets, set_measure_plan, set_orientation_goal, skip_step, next_target ...). Moves and scans wait for the person's approval. |
| `wait_approval` | **acts** | `proposal*`, `timeout_s` | Wait for the person's decision on a pending proposal, then run it. |
| `ask_user` | **acts** | `question*`, `choices`, `timeout_s` | Ask the person in the window and wait for the answer. |
| `judgment` | reads | `kind`, `figure` | The last judgment of a kind (position, focus, orientation); figure=true adds its picture. |
| `judge` | **acts** | `kind*`, `file`, `target`, `symmetry`, `energy` | Judge a measurement file of the data folder (e.g. measured with COOX): position (SPEM), focus (focus scan) or orientation (map). |
| `data_files` | reads | `limit` | The newest files of the data folder (what can be judged). |
| `set_data_folder` | **acts** | `path*` | Use another data folder (where the measurements are read). |
| `stage_compute` | reads | `method*`, `args` | QuickAlignment computations (no motion): bring_to_beam, rotate, beam_on, centre_piezo, collision_check, sample_positions, samples, status, bz_angles, bz_point_to, optics_vs_hv, align_edge. |
| `panels` | reads | - | The Undulator and Beamline optics panels and the undulator in use. |
| `read_panel` | reads | `panel` | Every value of a panel now: 'source' (Undulator, beamline energy) or 'optics' (M1, slits, Wolter, monochromator). |
| `panel_set` | **acts** | `device*`, `attribute*`, `value*` | Change a set-point of the Undulator / Beamline optics panels (only when the person asks); waits for approval. |
| `panel_command` | **acts** | `device*`, `command*`, `argument` | Send a command of those panels (only when the person asks); waits for approval. |
| `select_undulator` | **acts** | `option*` | Which undulator the control room gave (HU60 / HU256); sends nothing to the beamline; waits for approval. |
| `journal` | reads | `n` | The last entries of the journal (actions, judgments, decisions). |
| `stop` | **acts** | - | STOP: the running scan and every axis now; pending proposals are rejected. |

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
| `register_photo` | `path`, `corners_px` | - |
| `rotate_to_goal` | - | - |
| `set_measure_plan` | `steps` | steps: [{"kind": "map", ...map template overrides}, {"kind": "cut", "deflx": 0}, {"kind": "hv_cuts", "hv": [80, 90, 100], "deflx": 0}, {"kind": "photon_energy", "hv_start": .., "hv_end": .., "hv_step": ..}] |
| `set_orientation_goal` | `family`, `axis_deg`, `symmetry`, `target` | The direction to put along the slit: family "A" / "B" of the last orientation judgment, "brighter", an angle on the plate (axis_deg), or "skip". |
| `set_photon_energy` | `hv`, `refocus` | The beamline's photon energy (Python Control's beamline energy device), and the optic refocused for it (QuickAlignment's photon-energy model / measured points). |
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
 "tango": {
  "read_only": true,
  "agent_control_enabled": false,
  "allow_unlock": false,
  "tango_host": "",
  "timeout_ms": 3000
 },
 "autonomy": "L1",
 "data_folder": "",
 "stage_configs": "configs/stage_alignment",
 "acquisition_config": "configs/acquisition.json",
 "plate": "standard",
 "optic": "capillary",
 "symmetry": "hexagonal",
 "arpes_viewer": {
  "path": "",
  "tools": [
   "fermi",
   "fscorr",
   "degrid",
   "smooth",
   "derivative",
   "curvature",
   "kcut",
   "corelevel",
   "stack",
   "edcfit",
   "mdcfit",
   "kmap",
   "kzalign",
   "kzconv",
   "bz"
  ]
 },
 "python_control": {
  "path": ""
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
  "point_time_s": 0.0
 }
}
```
