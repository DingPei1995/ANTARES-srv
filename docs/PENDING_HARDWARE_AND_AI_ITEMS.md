# Pending Hardware-Sensitive Items & Future Local-LLM Automation Roadmap

This document records the remaining items from the 2026-12-26 codebase audit of `ANTARES-srv` that were **intentionally left unmodified** during the pure-software fix and multi-point drift correction pass. Every item below either touches live Tango / beamline hardware timing, motion, or safety logic, or represents a larger architectural feature for future local small-LLM (7B–32B) automation.

Risk labels:
- **[MED]** (`Yellow`): Touches hardware polling, Tango I/O, or cross-process state; requires verification on `srv11`/`srv12` against live Tango devices.
- **[HIGH]** (`Red`): Touches motor motion, photon-energy/undulator waiting, analyser acquisition, or hardware interlocks; must be validated on the beamline (or with beamline staff) before enabling.

---

## 1. Hardware-Sensitive Bugs & Edge Cases to Verify on the Beamline

### 1.1 [HIGH] Non-monotonic photon-energy / undulator wait in `BeamlineControl.set_photon_energy`
- **Location**: `programs/beamtime_assistant/src/beamtime_assistant/control/beamline.py` (`set_photon_energy`)
- **Issue**: Wait logic checks whether the monochromator / undulator reaches the target energy within tolerance, but some undulator/mono transitions at SOLEIL can transiently pass through `STANDBY`/`ON` before starting motion or exhibit slight backlash/settling delay.
- **Why deferred**: Changing the settle/state-transition wait without live `TANGO_HOST` testing risks either premature acquisition (before the undulator gap finishes moving) or spurious timeouts on slow harmonic switches.
- **Beamline check**: Verify actual `State()` sequence of `i12-m-c04/op/mono1` and `HU60`/`HU256` during a 5 eV and 40 eV step, and confirm whether a short post-write `MOVING` confirmation or settle delay is needed.

### 1.2 [HIGH] MBS analyser TCP / Tango timeout & recovery on `GenAcqTE.vi` stalls
- **Location**: `programs/python_control/acquisition/analyser.py`, `programs/python_control/acquisition/mbs_tcp.py`
- **Issue**: If `GenAcqTE.vi` hangs mid-acquisition or drops a TCP reply in direct mode, retry / abort semantics need careful coordination so the analyser is not left in `RUNNING` or `OverRange` state when the scan aborts or resumes.
- **Why deferred**: Altering analyser `Stop` / `Start` / timeout handling can affect live beamtime acquisitions on `i12-m-cx1/ex/mbs`.
- **Beamline check**: Test `Stop` and recovery behaviour on `GenAcqTE.vi` during a dummy Fixed/Swept scan with `no_beam_no_optic`.

### 1.3 [HIGH] Motor backlash & coupled-axis move ordering in `Safety` / `Stage` / `Preflight`
- **Location**: `programs/python_control/acquisition/preflight.py`, `programs/beamtime_assistant/src/beamtime_assistant/control/safety.py`
- **Issue**: Anti-collision checks sample intermediate states along a single-axis or tracking trajectory, while multi-axis preset / sample-position moves execute sequentially (`S-N` first when retracting, last when approaching). Any change to move ordering or intermediate sampling density affects physical clearance margins between the sample plate, OSA, and analyser nose.
- **Why deferred**: Physical hardware clearance safety boundary; must be reviewed with beamline geometry and `stage_model` calibration.

### 1.4 [HIGH] Undulator polarisation write & energy-range verification
- **Location**: `programs/python_control/acquisition/engine.py` (`set_beam`, `current_polarisation`), `programs/python_control/config/acquisition.json` (`polarisation`)
- **Issue**: Writing polarisation to `HU60`/`HU256` from Python Control is currently marked as unverified on the beamline ("Writing it has NOT been tried from this program yet").
- **Why deferred**: Requires live beamline test under staff supervision to verify attribute write semantics, `MOVING` state duration, and interlock behaviour.

### 1.5 [HIGH] Beam-loss detection (`beam_watch.py`) and Position Lock (`position_lock.py`) live verification
- **Location**: `programs/python_control/acquisition/beam_watch.py`, `programs/python_control/acquisition/position_lock.py`
- **Issue**: `beam_loss.verified`, `position_lock.m1a.verified`, and `position_lock.drift.verified` are `false` in `config/acquisition.json`.
  - M1A photodiode correction assumes monotonic slope near the starting position and a 300 UU per-step cap.
  - Multi-point (up to 3 points) drift correction now shares a single rigid piezo drift vector `D(t)` across P1..P3 while keeping independent per-point hop offsets and damaged-spot lists; this assumes coarse stage axes (`S-T`, `S-N`, `S-Z`, `S-Rn`, `S-Rz`, `PI Z`) remain fixed and piezo hysteresis/creep between P1..P3 is negligible compared to `correct_above_um` (0.3 um).
- **Beamline check**:
  1. Test M1A photodiode slope sign and step size (`probe_step = 20` UU) with live beam on `C05`.
  2. Test 1-point and 2–3-point piezo drift checks on a real gold pad / crystal edge to verify piezo repeatability when switching between P1, P2, P3 and returning to the anchor.

### 1.6 [MED] Exclusive-group interlock (`HU60` / `HU256`) cross-process synchronization
- **Location**: `programs/python_control/tango_access/interlock.py`
- **Issue**: Exclusive group selection is persisted in a JSON state file; concurrent writes from separate processes (`main panel` + `Data acquisition` + `Beamtime Assistant`) could race if two windows toggle simultaneously.
- **Why deferred**: Requires verifying file locking (`fcntl.flock`) compatibility on the shared NFS home directory between `srv11` and `srv12`.

### 1.7 [MED] Poller reconnection & stale-connection cleanup under Tango server restarts
- **Location**: `programs/python_control/tango_access/poller.py`, `programs/python_control/tango_access/backend_tango.py`
- **Issue**: When a Tango device server restarts on the beamline, `DeviceProxy` handles cached in `TangoBackend` may need explicit eviction/recreation after repeated `DevFailed` timeouts, and `Poller` worker threads should bound retry storms when an entire crate is offline.
- **Why deferred**: Needs verification against real PyTango exception types and server-restart timing on `srv11`/`srv12`.

---

## 2. Hardware-Sensitive Performance Optimizations

### 2.1 [MED] Batch Tango `read_attributes()` calls in `Poller` and `analyser_readout.py`
- **Location**: `programs/python_control/tango_access/poller.py`, `programs/python_control/acquisition/analyser_readout.py`
- **Idea**: Group multiple attributes belonging to the same Tango device into a single `DeviceProxy.read_attributes(attr_list)` CORBA round-trip instead of N sequential `read_attribute()` calls (especially impactful for `GenAcqTE.vi` which has ~45 attributes on `i12-m-cx1/ex/mbs`).
- **Why deferred**: Some LabVIEW/Tango servers (`GenAcqTE.vi`) occasionally fail an entire `read_attributes()` batch if a single attribute is in `INVALID` quality or unserved, whereas per-attribute reads isolate failures. Needs live test on `i12-m-cx1/ex/mbs` to verify batch fault isolation.

### 2.2 [MED] Hardware-triggered / ScanServer fly-scan integration for fast SPEM
- **Location**: `programs/python_control/acquisition/scanserver.py`, `programs/python_control/acquisition/generic.py`
- **Idea**: Currently `Map/Cut` supports `ScanServer` line stepping for `DeflX`, while fine SPEM and drift checks step `PI X`/`PI Y` point-by-point in Python. Using hardware/ScanServer stepping for fast SPEM could reduce point overhead (~0.15 s/pt).
- **Why deferred**: Depends on beamline `ScanServer` configuration and `PI` piezo trigger wiring.

---

## 3. Future Features for Local Small-LLM (7B–32B) Autonomous Experimentation

These features are designed specifically to make a small local model (e.g., Qwen/Gemma/Llama 7B–32B via `llama.cpp` / Ollama / vLLM) reliable, safe, and token-efficient when running real ARPES/SPEM beamtime experiments:

### 3.1 Structured Experiment Plan / Recipe DSL & Dry-Run Validator
- Define a compact, schema-validated JSON recipe for multi-stage beamtime workflows (e.g., `locate -> focus -> Fermi map -> high-res cuts at P1..P3 -> hv series`) that the small LLM emits once and `beamtime_assistant` validates end-to-end (motor limits, anti-collision, estimated duration, Ruche storage) before requesting a single human approval.

### 3.2 Automatic Data Quality & ARPES Feature Scoring Tools (Read-Only)
- Add lightweight deterministic analysis tools returning compact numbers (< 300 tokens) so a small LLM does not have to rely purely on vision tokens:
  - **Fermi edge / gold reference fit**: returns `E_F` (eV), resolution FWHM (meV), and SNR.
  - **Sharpness / focus metric**: edge-gradient FWHM vs `ZP S` / `CAP S` position with confidence score.
  - **Band / symmetry contrast metric**: whether an ARPES cut or Fermi map has sufficient signal-to-noise to stop early or needs longer dwell / more scans.
  - **OverRange / saturation detector**: flags `OverRange` or detector clipping and recommends pass-energy / slit / dwell adjustment.

### 3.3 Deterministic State-Machine Guardrails & Tool-Call Recovery for Small Models
- Small local models (7B–27B) occasionally loop on refused calls, hallucinate parameter names, or forget beamline state after long runs:
  - Add a **structured self-correction hint** on every tool error (exact allowed enum values + valid numeric ranges).
  - Add **loop/repetition detection** in `Runner` (if the same tool+args is called twice in a row with no state change, automatically pause and escalate to `ask_user`).
  - Persist a **compact running experiment memory** (current sample, located coordinates, `E_F` calibration, completed scans, anomalies) injected into the system prompt after context trimming or target resets.

### 3.4 Multi-Point (P1..P3) Measurement Queue & AI Integration
- Expose the new multi-point drift correction (`sample_points` up to 3 points) to `beamtime_assistant` and the MCP server (`propose_acquisition_scan` / `Service.scan_start`), allowing the AI to propose a 2- or 3-point `Map/Cut` measurement with shared drift tracking from a single reference SPEM.

### 3.5 Automatic Anomaly Watchdog & Safe Pause/Resume Hooks
- Watch for ring-current drops, vacuum pressure warnings (`vacuum()` alerts), `OverRange`, or 3+ consecutive failed drift checks (`consecutive_misses >= 3`), automatically pausing the AI runner and notifying the user with a structured diagnostic summary rather than letting the LLM burn tool calls while the beamline is degraded.

### 3.6 Offline Replay & Benchmark Harness for Local Model Evaluation
- Build a deterministic mock-beamline benchmark suite (10–20 realistic scenarios: noisy SPEM, beam loss mid-scan, beam damage on P2, bad photon-energy request, near-collision move) to quantitatively measure tool-call accuracy, safety refusal compliance, and token cost across candidate local models before deploying a model on `srv11`/`srv12`.
