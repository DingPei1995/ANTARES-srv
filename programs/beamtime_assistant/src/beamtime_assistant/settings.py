"""The assistant's settings: configs/assistant.json on top of the defaults below.

Numbers in the file are written and read in the standard format ("." as decimal separator), never the system
locale. Every key is optional; a missing key takes its default. `load()` returns a plain dict.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent          # the repository (src/beamtime_assistant/..)
CONFIGS = ROOT / "configs"
SETTINGS_FILE = CONFIGS / "assistant.json"

DEFAULTS = {
    # "twin": the digital twin (no hardware; a hidden truth to find); "tango": the real beamline; "manual": a PC
    # without Tango and without data acquisition (test version): the positions from the files' experiment info,
    # every move and scan made by the person on the beamline PC (control/manual.py)
    "backend": "twin",
    # backend "manual": how long the agent waits for "Done" (moving or measuring by hand). The data folder is not
    # watched: after a scan, the agent asks the person whether the new data are in the folder, then looks once
    "manual": {"approval_wait_s": 3600.0},
    # only for backend "tango" (the twin can always act): both must allow before anything is sent
    "tango": {"read_only": True, "agent_control_enabled": False, "allow_unlock": False, "tango_host": "",
              "timeout_ms": 3000},
    # L0: the assistant only advises (no move, no scan); L1: every move and scan waits for a person's approval in
    # the window; L2: moves and scans inside the envelope run without approval, the others wait
    "autonomy": "L1",
    # where the judgments read data (SPEM, focus scans, maps): the newest file of the kind needed, or a named one.
    # Empty: <repository>/data. The assistant's own scans are written to <data_folder>/assistant_scans
    "data_folder": "",
    # where the assistant writes (journal, figures, experiment log, plate session). Empty: the data folder; with the
    # backend "manual" (data folder on a network share): <repository>/data/work
    "work_folder": "",
    # the data folder's listing is kept this many seconds (a network share is slow to list)
    "data_cache_s": 5.0,
    "stage_configs": "configs/stage_alignment",     # QuickAlignment calibration configurations (read only)
    "acquisition_config": "",          # "" = Python Control's own config/acquisition.json (python_control.py)
    "plate": "standard",
    "optic": "capillary",
    "symmetry": "hexagonal",            # lattice of the samples for the orientation judgment (2, 3, 4, 6-fold)
    # ARPES viewer (bundled, experimental version): the tools of its one Tools column; "path": another copy to use
    "arpes_viewer": {"path": "", "tools": ["fermi", "fscorr", "degrid", "detcorr", "kcut",
                                           "corelevel", "edcfit", "mdcfit", "kmap", "kzalign", "kzconv",
                                           "bz"]},
    # the panels of ANTARES Python Control (bundled): Motor positions, Undulator, Beamline optics.
    # "positions_from": "file" = the experiment info of the file shown in ARPES viewer; "tango" = read the beamline
    # through PyTango (reading only, whatever "tango" above allows; TANGO_HOST or tango.tango_host)
    # "path": Python Control's folder ("" = ../python_control beside this program, ANTARES-srv's programs/).
    # "launch": a command starting ANTARES Python Control's OWN program (["run.sh", "control", "--tango"] on the
    # beamline servers, site/sitecustomize.py). Data acquisition is always that program (one copy, brought to the
    # front when open); [] = this Python with Python Control's main.py (--tango [--read-only] or --simulate).
    # Motor positions: that program when "launch" is given, else Python Control's panel in this process (read only).
    "python_control": {"path": "", "positions_from": "file", "launch": []},
    # what the main panel shows: "ai_assistant" false hides the AI assistant card (until it is opened to users)
    "ui": {"ai_assistant": True},
    # the local model: llama.cpp's llama-server (OpenAI-compatible, start it with --jinja for tool calls)
    "llm": {"base_url": "http://127.0.0.1:8080/v1", "model": "qwen3.8-27b", "api_key": "",
            "temperature": 0.3, "max_tokens": 2048, "timeout_s": 600, "vision": True,
            "max_tool_calls_per_turn": 16, "reset_context_per_target": True, "image_max_px": 768},
    # what L2 may do without a person (anything beyond waits for approval)
    "envelope": {"max_step": {"st": 1.0, "sz": 2.5, "sn": 0.5, "srn": 45.0, "srz": 10.0, "pix": 300.0,
                              "piy": 300.0, "optic": 0.5, "hv": 0.0},
                 "max_scan_points": 2500, "max_scan_minutes": 30.0},
    # the routine of a target (the 8 steps of the user guide, section 9): "coarse_spem": a coarse S-T / S-Z SPEM
    # before the piezo SPEM (false: straight to the piezo SPEM, the coarse one only when the piezo SPEM finds
    # nothing); "spem_after_focus": after the focus correction, the device back at PIX = PIY = 150 and a piezo SPEM
    # again before the map (false: a second, finer focus scan instead)
    "routine": {"coarse_spem": True, "spem_after_focus": True},
    # when a judgment is good enough (the state machine's exit criteria)
    "criteria": {"locate_rough_mm": 0.10, "locate_fine_um": 20.0, "min_match_score": 0.35,
                 "min_peak_ratio": 1.15, "focus_um": 30.0, "orient_deg": 0.5, "min_symmetry_score": 0.5,
                 "max_iterations": 3, "max_scans_per_target": 20},
    # scan settings the assistant starts from (the model may change ranges / steps within the envelope)
    "scan_templates": {
        "spem_rough": {"half_range_mm": 1.0, "step_mm": 0.1, "dwell_s": 0.05},
        "spem_fine": {"from_um": 0.0, "to_um": 300.0, "step_um": 10.0, "dwell_s": 0.05},
        "focus": {"half_range_optic_mm": 0.3, "optic_step_mm": 0.05, "y_axis": "PI X", "half_range_um": 40.0,
                  "step_um": 2.0, "dwell_s": 0.05},
        "map": {"deflx_from": -12.0, "deflx_to": 12.0, "deflx_step": 0.5, "step_time_ms": 100.0},
        "analyser": {"lens_mode": "L4Ang0d8", "pass_energy": "PE050", "n_scans": 1,
                     # kinetic energy = hv - work function - binding energy: SPEM / focus images, and maps
                     "spem_binding_eV": 1.0, "map_binding_eV": 0.3, "work_function_eV": 4.5},
    },
    # the digital twin (backend "twin"): what is hidden from the assistant
    "twin": {"seed": 7, "plate_offset_mm": 0.6, "sample_shift_mm": [0.12, -0.08], "height_error_mm": 0.04,
             "optic_error_mm": 0.06, "azimuth_deg": 17.0, "lattice": "hexagonal", "lattice_a": 4.5,
             "spot_um": 3.0, "rayleigh_mm": 0.08, "macro_spot_um": 120.0, "point_time_s": 0.0},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def resolve(path: str | os.PathLike) -> Path:
    """A path of the settings: absolute as given, relative to the repository otherwise."""
    p = Path(os.path.expanduser(str(path)))
    return p if p.is_absolute() else ROOT / p


def load(path: str | os.PathLike | None = None, overrides: dict | None = None) -> dict:
    """The settings: defaults <- configs/assistant.json (or `path`) <- `overrides`."""
    file = Path(path) if path else SETTINGS_FILE
    data = {}
    if file.exists():
        with open(file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    out = _merge(_merge(DEFAULTS, data), overrides or {})
    if out["backend"] not in ("twin", "tango", "manual"):
        raise ValueError(f"backend must be 'twin', 'tango' or 'manual', not {out['backend']!r}")
    if out["autonomy"] not in ("L0", "L1", "L2"):
        raise ValueError(f"autonomy must be L0, L1 or L2, not {out['autonomy']!r}")
    out["data_folder"] = str(resolve(out["data_folder"] or "data"))
    work = out.get("work_folder") or ("data/work" if out["backend"] == "manual" else "")
    out["work_folder"] = str(resolve(work)) if work else ""          # "": the data folder (Assistant.work_path)
    return out


def save_defaults(path: str | os.PathLike) -> None:
    """Write the defaults as a starting file (standard number format)."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(DEFAULTS, fh, indent=2)
        fh.write("\n")
