"""
tools/processing/antares_angle_calib.py
=======================================
Analyzer angular-scale calibration for SOLEIL ANTARES MBS A-1 (and manual
angular scale factors for any analyzer).

On the SOLEIL ANTARES MBS A-1 hemispherical analyzer, raw NeXus angle axes
recorded in the wide-angle ``L4Ang0d8`` lens mode exhibit a deterministic,
non-magnetic angular scale compression in acceleration mode
(``R = E_k / E_p < 1``):

    theta_meas = S_defl(R) * theta_true
    phi_meas   = S_slit(R) * phi_true

anchored to crystal benchmarks (2H-WSe2 PE100 hv = 50-150 eV and 30-deg
twisted graphene PE200 hv = 95 eV):

    S_slit(R) = [1 + (R0_s / R)**p_s]**(-1/2)
    S_defl(R) = min(1.0, a_d * sqrt(R + r_d))

Restoration rescales the angle coordinate axes directly without resampling
pixel intensities, so it commutes cleanly with bad-region patching and
keystone straightening, and preserves pixel-locking for any earlier de-grid.

Pure NumPy, Qt-free.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence, Tuple

import numpy as np

__all__ = [
    "MODEL_VERSION",
    "CALIBRATED_MODES",
    "KNOWN_UNBENCHMARKED_ANGLE_MODES",
    "AngleScale",
    "parse_pass_energy",
    "compression_severity",
    "mbs_lens_mode",
    "mbs_pass_energy",
    "antares_mbs_angle_scales",
    "detect_antares_angle_scale",
    "inspect_antares_metadata",
    "parse_angle_scale_spec",
    "rescale_angle_axes",
    "angle_scale_provenance",
]

MODEL_VERSION = "ANTARES_MBS_L4Ang0d8_v1"

#: Extensible registry of calibrated analyzer angular-scale modes.
#: Future benchmarked modes (e.g. ``l4mang0d7``, ``l4ang1d6``) or updated
#: models (``v2``) plug in here without changing UI or processing logic.
CALIBRATED_MODES: dict[str, dict[str, Any]] = {
    "l4ang0d8": {
        "display_name": "L4Ang0d8",
        "beamline": "SOLEIL ANTARES",
        "analyzer": "MBS A-1",
        "preset": "SOLEIL ANTARES MBS A-1 — L4Ang0d8 (v1)",
        "version": MODEL_VERSION,
        "model_type": "power_sqrt_v1",
        "R0_s": 0.4557,
        "p_s": 1.4531,
        "a_d": 0.7820,
        "r_d": 0.1692,
        "valid_R": (0.40, 1.50),
        "eval_R_bounds": (0.20, 20.0),
    },
}

KNOWN_UNBENCHMARKED_ANGLE_MODES: tuple[str, ...] = (
    "L4MAng0d7",
    "L4Ang1d6",
    "L4Ang3d9",
)

_PE_RE = re.compile(r"(\d+(?:\.\d+)?)")
_MBS_LENS_KEYS = ("MBS.lens_mode", "MBS.lensmode", "MBS.LensMode")
_MBS_PE_KEYS = ("MBS.passenergy", "MBS.pass_energy", "MBS.PassEnergy")
_MBS_ACQUI_KEYS = (
    "MBS.Acqui_mode",
    "MBS.acquisition",
    "MBS.acquisition_mode",
    "MBS.acq_mode",
)
_MBS_CENTER_KE_KEYS = ("MBS.center_ke", "MBS.centre_ke", "MBS.CenterKE")


@dataclass(frozen=True)
class AngleScale:
    """Angular scale compression factors ``S = theta_meas / theta_true``.

    Restoration divides each angle axis (around its optical zero) by ``S``::

        phi_true   = center_slit + (phi_meas   - center_slit) / s_slit
        theta_true = center_defl + (theta_meas - center_defl) / s_defl
    """

    s_slit: float = 1.0
    s_defl: float = 1.0
    center_slit: float = 0.0
    center_defl: float = 0.0
    preset: str = ""
    version: str = ""
    lens_mode: str = ""
    pass_energy_eV: Optional[float] = None
    ek_ref_eV: Optional[float] = None
    r_ek_ep: Optional[float] = None
    severity: str = ""
    extrapolated: bool = False
    warning: str = ""

    def __post_init__(self):
        if self.s_slit <= 0.0 or not np.isfinite(self.s_slit):
            raise ValueError(
                f"s_slit must be positive and finite, got {self.s_slit!r}"
            )
        if self.s_defl <= 0.0 or not np.isfinite(self.s_defl):
            raise ValueError(
                f"s_defl must be positive and finite, got {self.s_defl!r}"
            )
        if not np.isfinite(self.center_slit):
            raise ValueError(
                f"center_slit must be finite, got {self.center_slit!r}"
            )
        if not np.isfinite(self.center_defl):
            raise ValueError(
                f"center_defl must be finite, got {self.center_defl!r}"
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "s_slit": float(self.s_slit),
            "s_defl": float(self.s_defl),
            "center_slit": float(self.center_slit),
            "center_defl": float(self.center_defl),
            "preset": self.preset,
            "version": self.version,
            "lens_mode": self.lens_mode,
            "pass_energy_eV": self.pass_energy_eV,
            "ek_ref_eV": self.ek_ref_eV,
            "r_ek_ep": self.r_ek_ep,
            "severity": self.severity,
            "extrapolated": bool(self.extrapolated),
        }


def _first_present(info: Mapping[str, Any], keys: Sequence[str]):
    for key in keys:
        if key in info and info[key] is not None:
            val = info[key]
            if isinstance(val, str) and not val.strip():
                continue
            return val
    return None


def mbs_lens_mode(info: Optional[Mapping[str, Any]]) -> str:
    """Return the MBS lens mode string from ``MBS.*`` metadata, or ``""``."""
    raw = _first_present(info or {}, _MBS_LENS_KEYS)
    return str(raw).strip() if raw is not None else ""


def parse_pass_energy(raw: Any) -> Optional[float]:
    """Parse pass energy from strings like ``'PE200'``, ``'PE100'``, or numbers."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, np.number)):
        val = float(raw)
        return val if (np.isfinite(val) and val > 0) else None
    match = _PE_RE.search(str(raw))
    if not match:
        return None
    val = float(match.group(1))
    return val if (np.isfinite(val) and val > 0) else None


def mbs_pass_energy(info: Optional[Mapping[str, Any]]) -> Optional[float]:
    """Parse pass energy (eV) from ``MBS.*`` metadata."""
    return parse_pass_energy(_first_present(info or {}, _MBS_PE_KEYS))


def _mbs_acqui_mode(info: Optional[Mapping[str, Any]]) -> str:
    raw = _first_present(info or {}, _MBS_ACQUI_KEYS)
    return str(raw).strip().lower() if raw is not None else ""


def _mbs_center_ke(info: Optional[Mapping[str, Any]]) -> Optional[float]:
    raw = _first_present(info or {}, _MBS_CENTER_KE_KEYS)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if (np.isfinite(val) and val > 0) else None


def _looks_like_binding_energy(
    info: Mapping[str, Any],
    energy_axis: Optional[np.ndarray],
    energy_label: str = "",
) -> bool:
    label = str(energy_label or "").strip().lower()
    if any(tok in label for tok in ("binding", "e - e_f", "e − e_f", "e-ef", "e−ef")):
        return True
    if any(str(k).startswith("fermi.") for k in info):
        return True
    if energy_axis is not None:
        arr = np.asarray(energy_axis, dtype=float)
        finite = arr[np.isfinite(arr)]
        if finite.size and float(np.median(finite)) <= 0.0:
            return True
    return False


def compression_severity(r_ek_ep: float) -> str:
    """Human-readable UI guidance badge based on ``R = Ek / Ep``."""
    if r_ek_ep < 0.70:
        return "strong (correction strongly recommended)"
    if r_ek_ep < 1.20:
        return "moderate (correction recommended)"
    if r_ek_ep <= 1.50:
        return "mild (optional)"
    return "near-unity (high-R; double-check against crystal)"


def antares_mbs_angle_scales(
    lens_mode: str,
    pass_energy_eV: float,
    ek_eV: float,
    *,
    cap_high_r: bool = True,
) -> AngleScale:
    """Compute ``AngleScale(s_slit, s_defl)`` for SOLEIL ANTARES MBS A-1."""
    mode = str(lens_mode or "").strip()
    key = mode.lower()
    if key not in CALIBRATED_MODES:
        supported = ", ".join(v["display_name"] for v in CALIBRATED_MODES.values())
        raise ValueError(
            f"No calibrated Ek/Ep angular scale model for MBS lens mode {mode!r} yet "
            f"(calibrated: {supported}). Use manual scale factors to test other modes."
        )
    pe = float(pass_energy_eV)
    ek = float(ek_eV)
    if not (np.isfinite(pe) and pe > 0 and np.isfinite(ek) and ek > 0):
        raise ValueError(
            f"pass_energy_eV ({pe}) and ek_eV ({ek}) must be positive and finite"
        )

    params = CALIBRATED_MODES[key]
    r_val = ek / pe
    r_lo, r_hi = params["eval_R_bounds"]
    r_eval = float(np.clip(r_val, r_lo, r_hi))

    model_type = params.get("model_type", "power_sqrt_v1")
    if model_type != "power_sqrt_v1":
        raise ValueError(f"Unsupported calibration model_type: {model_type!r}")

    s_slit = float(1.0 / np.sqrt(1.0 + (params["R0_s"] / r_eval) ** params["p_s"]))
    s_defl_raw = float(params["a_d"] * np.sqrt(r_eval + params["r_d"]))
    s_defl = min(1.0, s_defl_raw) if cap_high_r else s_defl_raw

    v_lo, v_hi = params["valid_R"]
    extrap = not (v_lo <= r_val <= v_hi)
    warn = ""
    if extrap:
        warn = (
            f"R = Ek/Ep = {r_val:.3f} is outside the experimentally anchored range "
            f"[{v_lo:.2f}, {v_hi:.2f}] for {params['display_name']}; "
            f"double-check against a crystal reference."
        )

    return AngleScale(
        s_slit=s_slit,
        s_defl=s_defl,
        preset=params["preset"],
        version=params["version"],
        lens_mode=params["display_name"],
        pass_energy_eV=pe,
        ek_ref_eV=ek,
        r_ek_ep=r_val,
        severity=compression_severity(r_val),
        extrapolated=extrap,
        warning=warn,
    )


def _reference_ek(
    info: Mapping[str, Any],
    energy_axis: Optional[np.ndarray],
    energy_label: str = "",
) -> Optional[float]:
    acqui = _mbs_acqui_mode(info)
    center_ke = _mbs_center_ke(info)
    if acqui == "fixed" and center_ke is not None:
        return center_ke
    if energy_axis is not None and not _looks_like_binding_energy(
        info, energy_axis, energy_label
    ):
        arr = np.asarray(energy_axis, dtype=float)
        finite = arr[np.isfinite(arr)]
        if finite.size:
            med = float(np.median(finite))
            if med > 0.0:
                return med
    return center_ke


def detect_antares_angle_scale(
    info: Optional[Mapping[str, Any]],
    energy_axis: Optional[np.ndarray] = None,
    *,
    energy_label: str = "",
    cap_high_r: bool = True,
) -> Optional[AngleScale]:
    """Auto-detect an ANTARES MBS A-1 ``AngleScale`` from ``scan.info``.

    Uses ``MBS.*`` metadata keys only (preventing false positives on other
    beamlines that share a bare ``lens_mode`` string). Returns ``None`` if the
    dataset is not a supported ANTARES angle-mode scan.
    """
    info = info or {}
    if info.get("scan.no_angle_axis"):
        return None
    lens_mode = mbs_lens_mode(info)
    if lens_mode.lower() not in CALIBRATED_MODES:
        return None
    pe = mbs_pass_energy(info)
    if pe is None:
        return None
    ek_ref = _reference_ek(info, energy_axis, energy_label)
    if ek_ref is None or ek_ref <= 0.0:
        return None
    return antares_mbs_angle_scales(lens_mode, pe, ek_ref, cap_high_r=cap_high_r)


def inspect_antares_metadata(
    info: Optional[Mapping[str, Any]],
    energy_axis: Optional[np.ndarray] = None,
    *,
    energy_label: str = "",
    cap_high_r: bool = True,
) -> dict[str, Any]:
    """Inspect ``scan.info`` and return UI/diagnostic status for angle scaling.

    ``status`` is one of: ``"already_applied"``, ``"spatial"``, ``"calibrated"``,
    ``"uncalibrated_mode"``, ``"missing_metadata"``, or ``"not_antares"``.
    """
    info = info or {}
    lens_mode = mbs_lens_mode(info)
    pe = mbs_pass_energy(info)
    ek_ref = _reference_ek(info, energy_axis, energy_label)

    if info.get("det.angle_scale.applied"):
        ver = info.get("det.angle_scale.version") or info.get("det.angle_scale.preset") or "manual"
        s_slit = info.get("det.angle_scale.s_slit")
        s_defl = info.get("det.angle_scale.s_defl")
        detail = f" (S_slit={s_slit:.4f}, S_defl={s_defl:.4f})" if (s_slit and s_defl) else ""
        return {
            "status": "already_applied",
            "lens_mode": lens_mode,
            "pass_energy_eV": pe,
            "ek_ref_eV": ek_ref,
            "scale": None,
            "message": f"Angular scale correction was already applied ({ver}){detail}.",
            "warning": "Refusing to apply angular scale correction twice on this dataset.",
        }

    if info.get("scan.no_angle_axis"):
        mode_note = f" ({lens_mode})" if lens_mode else ""
        return {
            "status": "spatial",
            "lens_mode": lens_mode,
            "pass_energy_eV": pe,
            "ek_ref_eV": ek_ref,
            "scale": None,
            "message": (
                f"Spatial mode{mode_note}: slit axis is sample position (mm), "
                f"not emission angle. Angular scale correction is not applicable."
            ),
            "warning": "",
        }

    if not lens_mode:
        return {
            "status": "not_antares",
            "lens_mode": "",
            "pass_energy_eV": pe,
            "ek_ref_eV": ek_ref,
            "scale": None,
            "message": (
                "No MBS analyzer metadata (MBS.*) detected. Auto-calibration "
                "recognizes SOLEIL ANTARES MBS A-1 data only; manual scale "
                "factors remain available for testing."
            ),
            "warning": "",
        }

    if lens_mode.lower() not in CALIBRATED_MODES:
        return {
            "status": "uncalibrated_mode",
            "lens_mode": lens_mode,
            "pass_energy_eV": pe,
            "ek_ref_eV": ek_ref,
            "scale": None,
            "message": (
                f"Detected MBS lens mode: {lens_mode} — not yet experimentally "
                f"calibrated. Use Manual scale factors to test."
            ),
            "warning": "",
        }

    if pe is None or ek_ref is None:
        missing = []
        if pe is None:
            missing.append("pass energy (MBS.passenergy)")
        if ek_ref is None:
            missing.append("reference kinetic energy (MBS.center_ke or kinetic axis)")
        return {
            "status": "missing_metadata",
            "lens_mode": lens_mode,
            "pass_energy_eV": pe,
            "ek_ref_eV": ek_ref,
            "scale": None,
            "message": (
                f"Detected {lens_mode}, but missing {' and '.join(missing)}. "
                f"Enter manual scale factors below."
            ),
            "warning": "",
        }

    scale = antares_mbs_angle_scales(lens_mode, pe, ek_ref, cap_high_r=cap_high_r)
    pe_txt = f"PE{pe:g}"
    return {
        "status": "calibrated",
        "lens_mode": scale.lens_mode,
        "pass_energy_eV": pe,
        "ek_ref_eV": ek_ref,
        "scale": scale,
        "message": (
            f"Detected: {scale.lens_mode}, {pe_txt}, Ek = {ek_ref:.2f} eV "
            f"→ R = {scale.r_ek_ep:.3f} ({scale.severity})"
        ),
        "warning": scale.warning,
    }


def parse_angle_scale_spec(
    angle_scale: Any,
    info: Optional[Mapping[str, Any]] = None,
    energy_axis: Optional[np.ndarray] = None,
    *,
    energy_label: str = "",
) -> Optional[AngleScale]:
    """Normalize scripting/API ``angle_scale`` argument into an ``AngleScale``.

    Accepted values:
    - ``None`` or ``False`` -> ``None`` (disabled)
    - ``"auto"`` or ``True`` -> auto-detect from ``MBS.*`` metadata
    - ``AngleScale`` instance -> returned unchanged
    - ``(s_slit, s_defl)`` 2-sequence -> manual factors
    - single positive float -> ``AngleScale(s_slit=val, s_defl=1.0)``
    - ``dict`` -> either explicit ``s_slit`` / ``s_defl`` (with optional
      ``center_slit``, ``center_defl``, ``preset``) or preset lookup via
      ``lens_mode`` + ``pass_energy_eV`` + ``ek_eV``.
    """
    if angle_scale is None or angle_scale is False:
        return None
    if isinstance(angle_scale, AngleScale):
        return angle_scale
    if angle_scale is True or (
        isinstance(angle_scale, str) and angle_scale.strip().lower() == "auto"
    ):
        info = info or {}
        if info.get("scan.no_angle_axis"):
            raise ValueError(
                "Cannot apply angular scale correction to a spatial-mode dataset."
            )
        scale = detect_antares_angle_scale(
            info, energy_axis, energy_label=energy_label
        )
        if scale is None:
            mode = mbs_lens_mode(info)
            if mode and mode.lower() not in CALIBRATED_MODES:
                supported = ", ".join(
                    v["display_name"] for v in CALIBRATED_MODES.values()
                )
                raise ValueError(
                    f"No calibrated Ek/Ep angular scale model for MBS lens mode "
                    f"{mode!r} yet (calibrated: {supported}). Pass explicit "
                    f"(s_slit, s_defl) to test manually."
                )
            raise ValueError(
                "Cannot auto-detect ANTARES angular scale: missing supported "
                "MBS.lens_mode, MBS.passenergy, or reference kinetic energy."
            )
        return scale
    if isinstance(angle_scale, (int, float, np.number)):
        return AngleScale(
            s_slit=float(angle_scale), s_defl=1.0, preset="Manual scale factors"
        )
    if isinstance(angle_scale, (tuple, list)):
        if len(angle_scale) != 2:
            raise ValueError(
                f"angle_scale tuple must be (s_slit, s_defl), got length {len(angle_scale)}"
            )
        return AngleScale(
            s_slit=float(angle_scale[0]),
            s_defl=float(angle_scale[1]),
            preset="Manual scale factors",
        )
    if isinstance(angle_scale, Mapping):
        if "s_slit" in angle_scale or "s_defl" in angle_scale:
            return AngleScale(
                s_slit=float(angle_scale.get("s_slit", 1.0)),
                s_defl=float(angle_scale.get("s_defl", 1.0)),
                center_slit=float(angle_scale.get("center_slit", 0.0)),
                center_defl=float(angle_scale.get("center_defl", 0.0)),
                preset=str(angle_scale.get("preset", "Manual scale factors")),
                version=str(angle_scale.get("version", "")),
                lens_mode=str(angle_scale.get("lens_mode", "")),
            )
        if "lens_mode" in angle_scale and "pass_energy_eV" in angle_scale and "ek_eV" in angle_scale:
            return antares_mbs_angle_scales(
                angle_scale["lens_mode"],
                angle_scale["pass_energy_eV"],
                angle_scale["ek_eV"],
                cap_high_r=bool(angle_scale.get("cap_high_r", True)),
            )
        raise ValueError(
            "angle_scale dict must contain ('s_slit'/'s_defl') or "
            "('lens_mode', 'pass_energy_eV', 'ek_eV')."
        )
    raise ValueError(f"Unsupported angle_scale specification: {angle_scale!r}")


def rescale_angle_axes(
    axes: Sequence[np.ndarray],
    kind: str,
    angle_scale: AngleScale,
    *,
    axis0_role: str = "angle",
    info: Optional[Mapping[str, Any]] = None,
) -> Tuple[np.ndarray, ...]:
    """Return rescaled axes tuple without mutating input arrays or pixel values.

    Axis layout in ARPES-viewer (matching ``axis_slots(kind, 'constructor')``
    and ``axis_slots(kind, 'array')`` for cut/map/kz_map):
      - ``'cut'``    : ``(slit_angle, energy)``            -> rescale axis 0 by ``s_slit``
      - ``'map'``    : ``(axis0, slit_angle, energy)``     -> rescale axis 1 by ``s_slit``;
                                                              rescale axis 0 by ``s_defl`` ONLY if ``axis0_role == 'angle'``
      - ``'kz_map'`` : ``(photon_energy, slit_angle, E)``  -> rescale axis 1 by ``s_slit`` only
    """
    if info and info.get("det.angle_scale.applied"):
        raise ValueError(
            "Angular scale correction was already applied to this dataset "
            f"(version={info.get('det.angle_scale.version')!r}); refusing to apply twice."
        )
    if info and info.get("scan.no_angle_axis"):
        raise ValueError(
            "Cannot apply angular scale correction to a spatial-mode dataset."
        )

    out = [np.array(a, dtype=float, copy=True) for a in axes]
    if kind == "cut":
        out[0] = (
            angle_scale.center_slit
            + (out[0] - angle_scale.center_slit) / angle_scale.s_slit
        )
    elif kind == "map":
        out[1] = (
            angle_scale.center_slit
            + (out[1] - angle_scale.center_slit) / angle_scale.s_slit
        )
        if str(axis0_role or "angle").strip().lower() == "angle":
            out[0] = (
                angle_scale.center_defl
                + (out[0] - angle_scale.center_defl) / angle_scale.s_defl
            )
    elif kind == "kz_map":
        out[1] = (
            angle_scale.center_slit
            + (out[1] - angle_scale.center_slit) / angle_scale.s_slit
        )
    else:
        raise ValueError(
            f"Unsupported dataset kind for angular scale correction: {kind!r}"
        )
    return tuple(out)


def angle_scale_provenance(
    angle_scale: AngleScale,
    raw_axes: Sequence[np.ndarray],
    kind: str,
    *,
    axis0_role: str = "angle",
) -> dict[str, Any]:
    """Build canonical ``det.angle_scale.*`` metadata keys (HDF5/JSON-safe)."""
    slit_idx = 0 if kind == "cut" else 1
    slit_arr = np.asarray(raw_axes[slit_idx], dtype=float)
    meta: dict[str, Any] = {
        "det.angle_scale.applied": True,
        "det.angle_scale.version": angle_scale.version or "manual",
        "det.angle_scale.preset": angle_scale.preset or "Manual scale factors",
        "det.angle_scale.lens_mode": angle_scale.lens_mode,
        "det.angle_scale.s_slit": float(angle_scale.s_slit),
        "det.angle_scale.s_defl": float(angle_scale.s_defl),
        "det.angle_scale.center_slit": float(angle_scale.center_slit),
        "det.angle_scale.center_defl": float(angle_scale.center_defl),
        "det.angle_scale.severity": angle_scale.severity,
        "det.angle_scale.extrapolated": bool(angle_scale.extrapolated),
        "det.angle_scale.raw_slit_bounds": [
            float(np.nanmin(slit_arr)),
            float(np.nanmax(slit_arr)),
        ],
    }
    if angle_scale.r_ek_ep is not None:
        meta["det.angle_scale.R_ek_ep"] = float(angle_scale.r_ek_ep)
    if angle_scale.pass_energy_eV is not None:
        meta["det.angle_scale.pass_energy_eV"] = float(angle_scale.pass_energy_eV)
    if angle_scale.ek_ref_eV is not None:
        meta["det.angle_scale.ek_ref_eV"] = float(angle_scale.ek_ref_eV)
    if kind == "map" and str(axis0_role or "angle").strip().lower() == "angle":
        defl_arr = np.asarray(raw_axes[0], dtype=float)
        meta["det.angle_scale.raw_defl_bounds"] = [
            float(np.nanmin(defl_arr)),
            float(np.nanmax(defl_arr)),
        ]
    return meta
