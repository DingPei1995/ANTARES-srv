# ANTARES-srv Automatic Sample Drift Correction — Algorithm Upgrade & Test Report (2026-12-24)

> **Executive Summary**
> 1. **Beam damage and beam cleaning degrade unmasked NCC**: In low-contrast sample interiors or near bright/dark landmarks, unmasked normalised cross-correlation (NCC) drops below `0.6` or suffers **3–7 μm false drift (peak pulling)**, reducing pass rates to **0%–15%**.
> 2. **Two complementary tracking engines + three mutually exclusive beam-effect modes**:
>    - **2D small-area SPEM (two-stage masked + symmetric IRLS robust NCC)**: Across `-85% .. +350%` spot intensity perturbations, mean registration error across four morphologies drops to **`0.06–0.43 μm`**, with **100%** pass rate on 2D Flake Corner and Bright/Dark Trap benchmarks.
>    - **Reference boundary-line 1D tracking (e.g., gold pad edges)**: User-drawn strokes specify position and direction only (auto-extended to cover `±max_drift_um`), strictly enforcing at least two nearly perpendicular boundaries (**`60°–120°`, `cond <= 3.5`**). Even on a completely flat sample interior with `-90% .. +350%` spot intensity changes, 2–3 lines require only **26–39 points (~7–10 s)** and achieve **`0.092 μm` max drift error (100% pass rate)** over a 10-hour simulation.
> 3. **UI & Verification**: Enabled by default (`position_lock.drift.offered = true`) in `programs/python_control/config/acquisition.json`, with `Keep sample point (drift)` and `Reference SPEM ...` grouped together inside a bordered container visually separated from `Keep intensity (M1A)`. All automated tests pass (`test_position_lock.py`: **76/76**, `test_viewer.py`: **41/41**, `test_scan_window_fixes.py`: **46/46**, `test_acquisition_window.py`: **15/15**).
> 4. **Beamline Verification Status**: `position_lock.drift.verified` remains `false` until the first live test with beam on srv11/srv12 (see `HANDOFF.md`).

---

## 1. Physical & Mathematical Analysis: Why Beam Damage / Beam Clean Break Unmasked NCC

The original `register()` in `programs/python_control/acquisition/position_lock.py` computed unmasked normalised cross-correlation (NCC) over the entire check SPEM against the baseline SPEM:

$$r(e) = \frac{\sum_{u \in \Omega} (I(u) - \bar{I})(B(u+e) - \bar{B})}{\sqrt{\sum (I(u) - \bar{I})^2 \sum (B(u+e) - \bar{B})^2}}$$

When beam irradiation decreases local photoemission intensity (**beam damage**, forming a dark crater) or increases it (**beam clean**, forming a bright spot), three failure mechanisms arise:

1. **Denominator variance inflation**: Check windows are intentionally compact (e.g. $9\times 9$ or $11\times 11$ pixels), so a $1.5\text{–}3\,\mu\text{m}$ irradiated zone can cover **10%–20%** of the window. A deep crater or bright cleaned spot inflates $\sum (I - \bar{I})^2$, driving $r(e_{\text{true}})$ below `min_correlation = 0.6` and causing false rejections (`drift NOT corrected`).
2. **Peak pulling (false drift)**: NCC aligns bright features with bright features and dark features with dark features. When a natural bright landmark (flake corner / particle) or dark region (substrate) lies nearby, a **beam-clean bright spot is pulled toward natural bright regions and a beam-damage crater is pulled toward natural dark regions**, producing **2–7 μm false shifts** (see Section 4.2, *Low-Contrast Interior* and *Bright/Dark Trap*).
3. **Cumulative multi-crater buildup and drift smearing**: During multi-hour scans, continuous drift smears the irradiated spot; in *Beam damage* mode, each hop leaves an additional permanent crater on the surface. Without tracking and masking all historical craters, correlation steadily degrades over time.

---

## 2. Algorithm Design & User Interface

### 2.1 Grouped *During scans* Control & Three Beam-Effect Modes

In the Data acquisition *During scans* bar (`programs/python_control/ui/acquisition.py`), **Keep sample point (drift)** and **Reference SPEM ...** are grouped together inside a bordered box separated by a vertical divider from **Keep intensity (M1A)**:

![During scans bar — before and after drift setup](../beamtime_assistant/images/19_drift_bar_states.png)

Clicking **Keep sample point (drift)** or **Reference SPEM ...** opens `DriftReferenceDialog` (`programs/python_control/ui/position_lock_dialog.py`), offering arbitrary-angle reference boundary drawing on the SPEM image and **three mutually exclusive beam-effect tick boxes**:

- **`Normal (stay on the same point)`**: Standard samples without beam-induced intensity drift. Compensates sample drift and keeps the beam on the original point.
- **`Beam clean (intensity rises; stay on this cleaned point)`**: Masks the irradiated spot and uses two-stage robust correlation so the bright spot does not bias drift detection; **keeps the beam on this cleaned point** and logs the cleaning intensity rise.
- **`Beam damage (intensity drops; avoid damaged point, move to neighbor)`**: Masks current and historical craters, fits the global beam-flux ratio `gain` on unirradiated background/reference pixels to cancel ring-current or M1A changes, and when local spot intensity drops past `damage_threshold` (default `-15%`) with $|z| \ge 2.5$, records the damaged point and automatically moves `PI X / PI Y` to the **nearest fresh neighboring point** satisfying:
  - distance from every damaged point $\ge$ `avoid_distance_um` (default `2.5 μm`),
  - distance from the original marked point $\le$ `max_hop_radius_um` (default `8.0 μm`), and
  - reference SPEM intensity within `±intensity_tolerance` (default `±25%`) of the original point (ensuring the beam stays on the same sample flake/domain and never hops onto the substrate or gold pad).

![Reference SPEM setup dialog](../beamtime_assistant/images/20_drift_dialog_setup.png)

*(For a step-by-step user walkthrough, see [`docs/beamtime_assistant/USER_GUIDE.md`](../beamtime_assistant/USER_GUIDE.md) section 8b.)*

### 2.2 Dual Tracking Engines

#### Engine A: 2D Small-Area SPEM (Two-Stage Masked + Robust IRLS NCC)
Implemented in `register()`, `spot_mask()`, `detect_beam_effect()`, and `find_fresh_neighbor()` (`programs/python_control/acquisition/position_lock.py`):

1. **Stage 1 (robust integer search)**: Masks all known irradiated spots (`base_mask` excludes the origin and all historical craters; `image_mask` excludes the current beam spot) and evaluates **symmetric Tukey-biweight IRLS NCC** over integer shifts $[-m, m]^2$ ($m = \lceil \text{max\_drift\_um}/\text{step}\rceil + 1$, overlap $\ge 40\%$), suppressing drift-smeared tails and unmasked halos without introducing asymmetric step-edge bias.
2. **Stage 2 (unbiased sub-pixel refinement)**: At the Stage-1 peak, freezes strong residual spot outliers into `im_fixed`, then evaluates **unweighted fixed-mask NCC** across the $3\times 3$ neighborhood for parabolic sub-pixel interpolation and re-verifies the second-peak margin (`min_margin = 0.05`) on the fixed-mask surface. This two-stage design reduces sharp flake-edge sub-pixel error from `0.39 μm` down to **`0.07–0.09 μm`**.
3. **Flux-compensated local effect detection**: After sub-pixel alignment to the baseline, a 2-step IRLS fit on unmasked background pixels estimates global flux ratio `gain`; local spot intensity change is evaluated against combined background and local-gradient registration uncertainty $\sigma_{\text{eff}} = \sqrt{\sigma_{\text{bg}}^2 + (g|\nabla B|\,\delta_{\text{reg}})^2}$.

#### Engine B: Reference Boundary-Line 1D Tracking (e.g., Gold Pad Edges)
Implemented in `register_1d()`, `line_sensitivity()`, `solve_boundary_drift()`, `_auto_size_line()`, and `plan_boundary_lines()` (`programs/python_control/acquisition/position_lock.py`) with arbitrary-angle drawing (`"free_line"`) and persistent overlays in `programs/python_control/ui/imageview.py`:

1. **Direction-only strokes (auto-extended length)**: Users drag short strokes (even `3 μm`) across reference edges on the SPEM. `_auto_size_line()` automatically extends each scan line along its direction to cover `±max_drift_um + 2.5*step`, and automatically rotates a stroke by `90°` if traced parallel to an edge instead of across it.
2. **Strict perpendicularity enforcement**: Requires at least one pair of boundary normals spanning **`60°–120°`** with Jacobian condition number **`cond <= 3.5`**, eliminating single-edge / parallel-strip degeneracy.
3. **Exact 2D sensitivity calibration**: Centered finite differences on the reference SPEM calibrate each line's 2D sensitivity vector $\vec{a}_k = (\partial d_k / \partial D_x, \partial d_k / \partial D_y)$ regardless of pad rotation angle. Weighted least squares $(A^T W A)\Delta\vec{D} = A^T W \vec{d}$ recovers 2D drift; with $M \ge 3$ lines, 1-step Huber reweighting and geometric residual consistency gating (`<= 1.0 μm`) reject inconsistent/ambiguous matches.
4. **Physical immunity and speed**: Reference lines sit away from the sample spot (e.g. on a gold pad), providing **100% physical immunity** to beam damage/clean at the measurement point and zero extra beam dose on the sample. Each check scans only **26–43 points (~7–11 s)** — **5–8× faster** than a 2D check SPEM.

---

## 3. Corner-Case Analysis & Safeguards

| Corner Case | What Happens | Built-In Safeguard |
|---|---|---|
| **1. First 1–2 checks miss the boundary** (transient noise / jitter) | Piezo **does not move** (`check_centre` stays unchanged). As long as cumulative drift stays $\le$ `max_drift_um`, the next reliable check compensates the full cumulative drift in one step. | Strict reliability gate (`score >= 0.6`, `margin >= 0.05`); unreliable checks log `drift NOT corrected` and move nothing. |
| **2. Repeated misses until boundary drifts out of the scan window** | If cumulative drift exceeds `max_drift_um`, the edge leaves the 1D scan window and subsequent checks see flat gold or substrate (safely refused, cannot self-recover). | `consecutive_misses` counter logs an explicit **`WARNING`** once $\ge 3$ consecutive checks fail so the operator can pause and re-centre. |
| **3. Adjacent samples sharing one long straight gold edge** (aperture degeneracy) | A single edge or parallel strokes along one long gold strip cannot detect drift parallel to the strip; 1D profiles remain identical even after sliding onto a neighboring sample. | `plan_boundary_lines()` and `solve_boundary_drift()` **strictly require** at least one nearly perpendicular boundary pair (`60°–120°`, `cond <= 3.5`), rejecting parallel-only strips at setup time. |
| **4. Drift into a nearby periodic / look-alike feature** | Periodic structures create secondary correlation peaks; if true drift exceeds `max_drift_um` while a look-alike enters the window, a single line could false-lock. | ① `min_margin = 0.05` catches dual peaks at planning time; ② with $\ge 3$ lines, multi-line residual gating (`max_residual_um = 1.0 μm`) rejects geometrically contradictory locks; ③ prefer unique asymmetric corners (gold pad corner) over periodic arrays. |
| **5. Global beam flux variation** (ring current decay / M1A heating) | Comparing raw spot counts would misclassify a `-20%` global flux drop as beam damage and trigger a false hop. | Every check estimates global `gain` via 2-step IRLS on unirradiated background/reference pixels and normalises spot intensity before evaluating local beam effects (**100%** accuracy in benchmark). |

---

## 4. Quantitative Test & Benchmark Results

### 4.1 Automated Test Suites (0 Failed)

- `programs/python_control/tests/test_position_lock.py`: **76 / 76 checks passed** (51 algorithm + simulated end-to-end Map/Cut scan + NeXus checks, plus 25 PyQt5 UI checks covering the grouped `drift_group` control, `Reference SPEM ...` button, 3 mutually exclusive beam-effect tick boxes, gold-pad boundary lines, and long-scan prompt).
- `programs/python_control/tests/test_viewer.py`: **41 / 41 checks passed** (verifying zero regression in `ui/imageview.py`).
- `programs/python_control/tests/test_scan_window_fixes.py`: **46 / 46 checks passed**.
- `programs/python_control/tests/test_acquisition_window.py`: **15 / 15 checks passed**.

### 4.2 Benchmark 1: Old Unmasked NCC vs. New Two-Stage Masked + Robust IRLS (4 Morphologies)

Test conditions: 10 local spot intensity perturbation levels from `-85%` to `+350%`, **20 randomized trials per point** per morphology (random drift `0.8–3.5 μm`, half stationary spot and half drift-smeared, 4% pixel noise; pass criterion: `reliable == True` and 2D error $\le 0.5\,\mu\text{m}$).

| Sample Morphology | Strong Damage (`-85%`) Old -> New | Moderate Clean (`+150%`) Old -> New | Strong Clean (`+350%`) Old -> New |
|---|---|---|---|
| **2D Flake Corner** | `0.17 μm (100%)` -> **`0.08 μm (100%)`** | `0.28 μm (100%)` -> **`0.12 μm (100%)`** | `0.46 μm (50%)` -> **`0.22 μm (100%)`** |
| **Low-Contrast Interior** | `3.16 μm (15%)` -> **`0.37 μm (75%)`** | `5.72 μm (0%)` -> **`0.35 μm (75%)`** | `7.32 μm (0%)` -> **`0.43 μm (60%)`** |
| **Multi-Domain Crystal** | `0.11 μm (100%)` -> **`0.09 μm (100%)`** | `0.17 μm (90%)` -> **`0.11 μm (100%)`** | `3.94 μm (15%)` -> **`0.24 μm (95%)`** |
| **Bright/Dark Trap** | `0.10 μm (100%)` -> **`0.07 μm (100%)`** | `2.23 μm (50%)` -> **`0.14 μm (100%)`** | `5.66 μm (0%)` -> **`0.21 μm (100%)`** |

![Old Unmasked NCC vs New Masked + Robust IRLS Registration](figures/drift_benchmark_comparison.png)

### 4.3 Benchmark 2: Local Beam-Effect Classification Under Global Flux Changes (210 Trials)

| Scenario (30 randomized drift trials each) | Expected Class | Accuracy | Mean Local Change | Mean Fitted `gain` |
|---|---|---:|---:|---:|
| No effect + stable flux (`1.00x`) | `none` | **100.0%** | `-0.0%` | `1.002` |
| No effect + global flux drop (`0.75x`) | `none` | **100.0%** | `+0.4%` | `0.750` |
| No effect + global flux rise (`1.25x`) | `none` | **100.0%** | `-0.2%` | `1.250` |
| Mild damage (`-25%`) + flux `0.85x` | `beam_damage` | **100.0%** | `-21.1%` | `0.851` |
| Strong damage (`-55%`) + flux `1.15x` | `beam_damage` | **100.0%** | `-47.3%` | `1.148` |
| Mild clean (`+30%`) + flux `0.80x` | `beam_clean` | **100.0%** | `+24.9%` | `0.801` |
| Strong clean (`+120%`) + flux `1.10x` | `beam_clean` | **100.0%** | `+98.9%` | `1.106` |

### 4.4 Benchmark 3: 10-Hour Continuous Drift & Multi-Crater Hop Simulation (2D Small SPEM)

Simulated 10-hour thermal drift (~`8 μm` total):
- **Beam Clean (10 h)** (spot brightens cumulatively to `+250%`): mean error **`0.13 μm`** (max `0.27 μm`), stably locked onto the cleaned spot (vs. `0.35 μm` for old unmasked NCC).
- **Beam Damage (10 h)** (`-14%`/hour decay triggering **5 automatic neighbor hops**, leaving 5 permanent craters): mean drift error **`0.08 μm`** (max **`0.12 μm`**); all 5 hops stayed strictly inside the sample flake (`intensity 710–729`), never jumping onto the substrate.

![10-hour 2D SPEM continuous drift and hop simulation](figures/drift_10h_simulation.png)

### 4.5 Benchmark 4: Completely Flat Sample + 25°-Rotated Gold Pad Boundary Lines (10-Hour Simulation)

Typical nano-ARPES geometry: measurement point `(150, 150)` inside a **completely flat, zero-contrast** sample region, `16 μm` away from a `25°`-rotated bright Gold Pad.
- **2D small-area SPEM (`±10 μm`)**: **refused (`ok = False`)** due to zero local contrast around the measurement point.
- **2 perpendicular Gold Pad boundary lines**: **26 points (~6.5 s)**, `cond = 1.01`, mean drift error **`0.061 μm`** (**100% pass rate**) across `-90% .. +350%` spot intensity changes.
- **3 Gold Pad boundary lines (with redundancy & consistency gating)**: **39 points (~9.8 s)**, `cond = 1.41`, mean drift error **`0.073 μm`** (**100% pass rate**); over 10 h of continuous drift + **6 beam-damage hops**, maximum error was **`0.092 μm`** (mean **`0.061 μm`**).

![Rotated Gold Pad boundary-line 10-hour simulation](figures/drift_gold_pad_lines.png)

---

## 5. Modified Code & Documentation Files

- `programs/python_control/acquisition/position_lock.py`
- `programs/python_control/ui/position_lock_dialog.py`
- `programs/python_control/ui/imageview.py`
- `programs/python_control/ui/acquisition.py`
- `programs/python_control/config/acquisition.json`
- `programs/python_control/tests/test_position_lock.py`
- `docs/beamtime_assistant/USER_GUIDE.md` (and `docs/beamtime_assistant/images/17_data_acquisition.png`, `19_drift_bar_states.png`, `20_drift_dialog_setup.png`, `21_drift_modes_guide.png`)
- `docs/python_control/DRIFT_CORRECTION_REPORT.md` (this report) and `docs/python_control/figures/drift_*.png`
- `programs/python_control/README.md`, `docs/technical/tools/content_ui.py`, `docs/technical/ANTARES-srv_Technical_2_User_Interface_EN.pdf`, `HANDOFF.md`, `CHANGELOG.md`
