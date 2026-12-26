# -*- coding: utf-8 -*-
"""
Automatic corrections during long measurements (owner, 2026-12-16): config/acquisition.json "position_lock".
Two check boxes of the Data acquisition window, next to "Restart the scan after a beam loss", both OFF at every start
of the program; a scan expected to last longer than ask_above_h (4 h) asks at its Start whether to use them.

1. "Keep the beam intensity constant (M1A correction from the photodiode)"  -  ScanManager.m1a_lock
   The beam heats the first mirror: M1A reads the same but the beam moves, and the photodiode upstream of the main
   chamber (diodes.<m1a.diode>, read without moving anything) sees it. At the first point the diode current (divided
   by the ring current when m1a.normalise is set) is the REFERENCE. Every m1a.check_every_s (5 min) it is read again
   (m1a.reads readings averaged); a change of more than m1a.tolerance (5 %, up OR down) is corrected: a short M1A scan
   around its position (m1a.probe_points x m1a.probe_step) and M1A goes to the position where the diode gives the
   reference again (not the maximum: the aim is a CONSTANT intensity), on the same side of the peak as at the start
   (the slope measured at the start). One correction moves M1A by at most m1a.max_change (300 UU, owner 2026-12-16),
   and never further than m1a.max_total_change from the M1A of the start. Not used in a scan
   that moves M1A or the photon energy; a new reference when the photon energy changed between steps.

2. "Keep the beam on the same sample point (drift correction with a reference SPEM)"  -  ScanManager.drift_lock
   The sample drifts (heat, stage) by 0..10 um during hours. Ticking the box asks for a reference: a fine SPEM
   (PI X x PI Y) WITH CONTRAST (a file, or the last SPEM) and the measurement point marked on it. plan_region() decides
   from that image how small the checked area and how coarse its step may be while a drift up to drift.max_drift_um
   is still found (registration tested on the reference itself, with noise): the fewest points, i.e. the shortest
   check. At the first point a small SPEM of that area around the piezo position is measured: the BASELINE. Every
   drift.check_every_s the same small SPEM is measured again and registered to the baseline (normalised
   cross-correlation, register()); a reliable shift (correlation >= min_correlation, no second peak within
   min_margin) larger than correct_above_um moves PI X / PI Y by it. Not used in a scan that moves the sample (stage,
   piezo) or does not measure with the analyser; stopped for the rest of the step when the sample stage moves.

NO BEAM, NOTHING MOVES (owner, 2026-12-16): at a beam loss the diode falls at once, which is not the mirror. Before
every check the front end is read here (beam_loss.front_end: its state must be one of open_states, the ring current
above current_min_mA), whether "Restart the scan after a beam loss" is ticked or not; no beam, or not read: no check,
no reference, nothing moved (said once), and m1a.after_beam_back_s of quiet after the beam is back. A diode change
beyond m1a.max_drop at once (more than half) is not taken as the mirror either. The beam lost during a check: M1A
goes back where it was, the small SPEM is not used.

Both act BETWEEN two points: after a point is measured and written (the NeXus writer is waited for), before the
next one (generic._Runner calls ScanContext.between_points; Map/Cut lines made by the ScanServer: between lines).
Every correction is written down with the two points it falls between: in the scan log, in the next point's record
("correction", NeXus pythoncontrol/record_json), in the NeXus file attributes "corrections" (JSON) and
"corrections_text", and in the result .json ("corrections"). Nothing is done in a dry run (the log says what would be)
nor in the test setup without beam. NOT VERIFIED on the beamline (m1a.verified, drift.verified).
"""
import json
import math
import os
import time

try:
    import numpy as np
except ImportError:                                     # noqa: the program runs without numpy (no drift lock then)
    np = None

DEFAULTS = {
    "ask_above_h": 4.0,
    "m1a": {"axis": "M1A", "diode": "C05", "check_every_s": 300.0, "tolerance": 0.05, "reads": 5,
            "read_interval_s": 0.2, "normalise": {"device": "ans/ca/machinestatus", "attribute": "current"},
            "probe_step": 20.0, "probe_points": 7, "settle_s": 0.5, "max_change": 300.0, "max_total_change": 1000.0, "backlash": 0.0,
            "slope_at_start": True, "max_drop": 0.5,
            "after_beam_back_s": 300.0, "verified": False},
    "drift": {"offered": True, "axes": ["PI X", "PI Y"], "check_every_s": 600.0, "max_drift_um": 10.0, "min_half_width_um": 3.0,
              "max_half_width_um": 25.0, "max_step_um": 2.0, "accuracy_um": 0.5, "min_correlation": 0.6,
              "min_margin": 0.05, "min_overlap": 0.4, "correct_above_um": 0.3, "max_total_um": 30.0,
              "noise_fraction": 0.05, "point_overhead_s": 0.15,
              "beam_effect": "normal", "spot_radius_um": 1.5, "damage_threshold": 0.15, "clean_threshold": 0.15,
              "min_effect_sigma": 2.5, "avoid_distance_um": 2.5, "max_hop_radius_um": 8.0,
              "intensity_tolerance": 0.25, "max_hops": 20, "max_points": 3,
              "stage_axes": ["S-T", "S-N", "S-Z", "S-Rn", "S-Rz", "PI Z"], "verified": False},
}

MAX_DRIFT_POINTS = 3

M1A_TITLE = "Keep the beam intensity constant (M1A correction from the photodiode)"
DRIFT_TITLE = "Keep the beam on the same sample point (drift correction with a reference SPEM)"
# the check boxes (owner 2026-12-16: short names; the titles above in the scan log and the tooltips)
M1A_LABEL = "Keep intensity (M1A)"
DRIFT_LABEL = "Keep sample point (drift)"

BEAM_EFFECT_NORMAL = "normal"
BEAM_EFFECT_CLEAN = "beam_clean"
BEAM_EFFECT_DAMAGE = "beam_damage"
BEAM_EFFECT_MODES = (BEAM_EFFECT_NORMAL, BEAM_EFFECT_CLEAN, BEAM_EFFECT_DAMAGE)
BEAM_EFFECT_LABELS = {
    BEAM_EFFECT_NORMAL: "Normal (stay on the same point)",
    BEAM_EFFECT_CLEAN: "Beam clean (intensity rises; stay on this cleaned point)",
    BEAM_EFFECT_DAMAGE: "Beam damage (intensity drops; avoid damaged point, move to neighbor)",
}


def _normalize_sample_points(point, extra_points=None, max_points=MAX_DRIFT_POINTS):
    """Validate 1..max_points sample measurement points -> ([[x1, y1], ...], error_text_or_empty)."""
    pts = []
    if point is not None:
        pts.append([float(point[0]), float(point[1])])
    for p in (extra_points or []):
        if p is not None:
            pts.append([float(p[0]), float(p[1])])
    if not pts:
        return [], "mark at least 1 measurement point on the reference SPEM"
    limit = max(1, int(max_points or MAX_DRIFT_POINTS))
    if len(pts) > limit:
        return [], "at most %d measurement points are supported for drift correction (got %d)" % (limit, len(pts))
    return pts, ""


def _point_inside_ref(ref, pt):
    xmin, xmax = float(min(ref.a)), float(max(ref.a))
    ymin, ymax = float(min(ref.b)), float(max(ref.b))
    return xmin - 1e-9 <= float(pt[0]) <= xmax + 1e-9 and ymin - 1e-9 <= float(pt[1]) <= ymax + 1e-9


def config_of(config):
    """The "position_lock" section of config/acquisition.json with its defaults."""
    own = {k: v for k, v in ((config or {}).get("position_lock") or {}).items() if not k.startswith("_")}
    out = dict(DEFAULTS, **{k: v for k, v in own.items() if k not in ("m1a", "drift")})
    for part in ("m1a", "drift"):
        out[part] = dict(DEFAULTS[part], **{k: v for k, v in (own.get(part) or {}).items() if not k.startswith("_")})
    return out


def drift_offered(config):
    """Whether the drift correction is offered in the UI and scan prompts (position_lock.drift.offered).
    Enabled with beam-effect handling (Normal / Beam clean / Beam damage) and perpendicular reference boundary
    lines. Set position_lock.drift.offered to false in config/acquisition.json to hide it and disable checks."""
    return bool(config_of(config)["drift"].get("offered"))


def expected_seconds(manager, items):
    """The measuring time of a scan or a scan list (items [{"scan", "parameters"}]), without the moves; None when
    not known. The Start of a scan asks about the two corrections above position_lock.ask_above_h."""
    total, known = 0.0, False
    for item in items or []:
        scan = manager.scans.get(item.get("scan"))
        if scan is None:
            continue
        try:
            params = scan.clean(item.get("parameters") or {}, manager.config)
            seconds = scan.acquisition_seconds(params, manager.config)
        except Exception:                               # noqa: BLE001 (a form not complete yet)
            seconds = None
        if seconds:
            total, known = total + float(seconds), True
    return total if known else None


# ---- registration: where is the check image against the baseline? -------------------------------------------------
def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    den = math.sqrt(float((a * a).sum()) * float((b * b).sum()))
    return float((a * b).sum()) / den if den > 0 else 0.0


def _robust_ncc(img, base, outlier_sign=0, max_trim_frac=0.20):
    """Iteratively reweighted normalised cross-correlation (Tukey biweight on linear-fit residuals).
    Protects against unmasked residual halos or drift-smeared beam-damage / beam-clean perturbations
    without inflating wrong-shift or pure-noise correlations."""
    n = img.size
    if n < 6:
        return _ncc(img, base)
    w = np.ones(n, dtype=float)
    for _ in range(2):
        wsum = float(w.sum())
        if wsum < 4.0:
            break
        mx = float((w * base).sum()) / wsum
        my = float((w * img).sum()) / wsum
        dx = base - mx
        dy = img - my
        sxx = float((w * dx * dx).sum())
        syy = float((w * dy * dy).sum())
        sxy = float((w * dx * dy).sum())
        if sxx <= 0.0 or syy <= 0.0:
            return 0.0
        if sxy <= 0.0:
            return sxy / math.sqrt(sxx * syy)
        slope = sxy / sxx
        resid = dy - slope * dx
        med = float(np.median(resid))
        mad = float(np.median(np.abs(resid - med)))
        sigma = max(1.4826 * mad, 0.03 * math.sqrt(syy / wsum), 1e-12)
        z = (resid - med) / sigma
        if outlier_sign < 0:
            u = np.maximum(0.0, -z)
        elif outlier_sign > 0:
            u = np.maximum(0.0, z)
        else:
            u = np.abs(z)
        q = float(np.percentile(u, 100.0 * (1.0 - max_trim_frac)))
        cutoff = max(3.5, q)
        w_new = np.where(u < cutoff, (1.0 - (u / cutoff) ** 2) ** 2, 0.0)
        if float(w_new.sum()) < 4.0:
            break
        w = w_new
    wsum = float(w.sum())
    if wsum < 4.0:
        return _ncc(img, base)
    mx = float((w * base).sum()) / wsum
    my = float((w * img).sum()) / wsum
    dx = base - mx
    dy = img - my
    den = math.sqrt(float((w * dx * dx).sum()) * float((w * dy * dy).sum()))
    return float((w * dx * dy).sum()) / den if den > 0 else 0.0


def spot_mask(shape, step_um, spots_um, radius_um):
    """Boolean mask (True = valid/unmasked) excluding circular zones of `radius_um` around each (ox, oy) um offset
    relative to the image centre."""
    mask = np.ones(shape, dtype=bool)
    r = float(radius_um or 0.0)
    if r <= 0.0 or not spots_um:
        return mask
    step = float(step_um)
    eff_r = max(r, 0.75 * step)
    c0, c1 = (shape[0] - 1) / 2.0, (shape[1] - 1) / 2.0
    xs = (np.arange(shape[0], dtype=float) - c0) * step
    ys = (np.arange(shape[1], dtype=float) - c1) * step
    r2 = eff_r * eff_r
    for ox, oy in spots_um:
        d2 = (xs[:, None] - float(ox)) ** 2 + (ys[None, :] - float(oy)) ** 2
        mask &= d2 > r2
    return mask


def _fixed_mask_ncc(base, image, e0, e1, bm, im, min_overlap, min_valid):
    """Unweighted masked NCC at integer shift (e0, e1) using fixed masks `bm` and `im`; -1.0 if invalid."""
    n0, n1 = image.shape
    u0, u1 = max(0, -e0), min(n0, base.shape[0] - e0)
    v0, v1 = max(0, -e1), min(n1, base.shape[1] - e1)
    if u1 - u0 < 2 or v1 - v0 < 2 or (u1 - u0) * (v1 - v0) < min_overlap * n0 * n1:
        return -1.0
    valid = im[u0:u1, v0:v1] & bm[u0 + e0:u1 + e0, v0 + e1:v1 + e1]
    if int(valid.sum()) < min_valid:
        return -1.0
    return _ncc(image[u0:u1, v0:v1][valid], base[u0 + e0:u1 + e0, v0 + e1:v1 + e1][valid])


def _refine_outlier_mask(base, image, e0, e1, bm, im, outlier_sign=0, max_extra_frac=0.15):
    """Freeze a fixed image mask adding any strong localized beam-effect residual outliers (e.g. a halo or
    drift-smeared track outside `spot_mask`) detected at the coarse integer peak (e0, e1)."""
    n0, n1 = image.shape
    u0, u1 = max(0, -e0), min(n0, base.shape[0] - e0)
    v0, v1 = max(0, -e1), min(n1, base.shape[1] - e1)
    if u1 - u0 < 2 or v1 - v0 < 2:
        return im
    valid = im[u0:u1, v0:v1] & bm[u0 + e0:u1 + e0, v0 + e1:v1 + e1]
    nv = int(valid.sum())
    if nv < 12:
        return im
    iv = image[u0:u1, v0:v1][valid]
    bv = base[u0 + e0:u1 + e0, v0 + e1:v1 + e1][valid]
    # Robust 2-step linear fit y ~ slope * x + intercept on valid pixels
    w = np.ones(nv, dtype=float)
    slope, intercept = 1.0, 0.0
    for _ in range(2):
        wsum = float(w.sum())
        if wsum < 4.0:
            break
        mx = float((w * bv).sum()) / wsum
        my = float((w * iv).sum()) / wsum
        dx, dy = bv - mx, iv - my
        sxx = float((w * dx * dx).sum())
        if sxx <= 0.0:
            return im
        slope = float((w * dx * dy).sum()) / sxx
        if slope <= 0.0:
            return im
        intercept = my - slope * mx
        res = iv - (slope * bv + intercept)
        med = float(np.median(res))
        sig = max(1.4826 * float(np.median(np.abs(res - med))), 0.03 * float(np.std(iv)), 1e-12)
        u = np.abs(res - med) / (3.5 * sig)
        w = np.where(u < 1.0, (1.0 - u * u) ** 2, 0.0)
    res_all = image[u0:u1, v0:v1] - (slope * base[u0 + e0:u1 + e0, v0 + e1:v1 + e1] + intercept)
    rv = res_all[valid]
    med = float(np.median(rv))
    sig = max(1.4826 * float(np.median(np.abs(rv - med))), 0.03 * float(np.std(iv)), 1e-12)
    z = (res_all - med) / sig
    if outlier_sign < 0:
        mag = np.maximum(0.0, -z)
    elif outlier_sign > 0:
        mag = np.maximum(0.0, z)
    else:
        mag = np.abs(z)
    q = float(np.percentile(mag[valid], 100.0 * (1.0 - max_extra_frac)))
    thr = max(4.0, q)
    extra_bad = valid & (mag >= thr)
    if not np.any(extra_bad):
        return im
    im_fixed = im.copy()
    im_fixed[u0:u1, v0:v1] &= ~extra_bad
    return im_fixed


def register(base, image, max_shift, min_overlap=0.4, base_mask=None, image_mask=None, robust=False, outlier_sign=0):
    """The shift e (pixels, [axis 0, axis 1], sub-pixel) for which image(u) = base(u + e), by the normalised
    cross-correlation over the overlap of the two (zero mean, so the brightness does not matter), searched over
    |e| <= max_shift pixels. Optional `base_mask` / `image_mask` (True = valid) exclude beam-altered spots;
    `robust=True` uses symmetric IRLS Tukey-biweight search (Stage 1) followed by fixed-mask unweighted NCC
    sub-pixel refinement around the peak (Stage 2) so sharp sample edges suffer zero directional bias.
    Returns {"shift": [e0, e1], "score": the correlation at the peak (-1..1), "margin": the peak minus the
    highest OTHER local peak (1 when none), "overlap": the fraction of the image used}."""
    base, image = np.asarray(base, dtype=float), np.asarray(image, dtype=float)
    n0, n1 = image.shape
    m = int(max(1, max_shift))
    size = 2 * m + 1
    scores = np.full((size, size), -1.0)
    use_mask = base_mask is not None or image_mask is not None
    bm = np.ones(base.shape, dtype=bool) if base_mask is None else np.asarray(base_mask, dtype=bool)
    im = np.ones(image.shape, dtype=bool) if image_mask is None else np.asarray(image_mask, dtype=bool)
    min_valid = max(9, int(round(min_overlap * max(1, int(im.sum())) * 0.75)))
    for i, e0 in enumerate(range(-m, m + 1)):
        for j, e1 in enumerate(range(-m, m + 1)):
            # image[u] with base[u + e]: u from max(0, -e) to min(n, n_base - e)
            u0, u1 = max(0, -e0), min(n0, base.shape[0] - e0)
            v0, v1 = max(0, -e1), min(n1, base.shape[1] - e1)
            if u1 - u0 < 2 or v1 - v0 < 2 or (u1 - u0) * (v1 - v0) < min_overlap * n0 * n1:
                continue
            img_p = image[u0:u1, v0:v1]
            base_p = base[u0 + e0:u1 + e0, v0 + e1:v1 + e1]
            if use_mask:
                valid = im[u0:u1, v0:v1] & bm[u0 + e0:u1 + e0, v0 + e1:v1 + e1]
                if int(valid.sum()) < min_valid:
                    continue
                iv, bv = img_p[valid], base_p[valid]
                # Stage 1: symmetric robust NCC avoids directional bias on step edges
                scores[i, j] = _robust_ncc(iv, bv, outlier_sign=0) if robust else _ncc(iv, bv)
            elif robust:
                scores[i, j] = _robust_ncc(img_p.ravel(), base_p.ravel(), outlier_sign=0)
            else:
                scores[i, j] = _ncc(img_p, base_p)
    i, j = np.unravel_index(int(np.argmax(scores)), scores.shape)
    best = float(scores[i, j])

    def parabola(lo, mid, hi):
        den = lo - 2 * mid + hi
        return 0.0 if den >= 0 else max(-0.5, min(0.5, 0.5 * (lo - hi) / den))

    e0_int, e1_int = i - m, j - m
    if robust and best > 0.2:
        # Stage 2: freeze residual beam-effect outliers into a fixed mask, then refine with unbiased unweighted NCC
        im_fixed = _refine_outlier_mask(base, image, e0_int, e1_int, bm, im, outlier_sign=outlier_sign)
        min_v2 = max(9, int(round(min_overlap * max(1, int(im_fixed.sum())) * 0.75)))
        # Allow a 1-pixel local step if fixed-mask unweighted NCC peaks at an immediate neighbor
        best_f = _fixed_mask_ncc(base, image, e0_int, e1_int, bm, im_fixed, min_overlap, min_v2)
        if best_f > -1.0:
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if di == 0 and dj == 0:
                        continue
                    ne0, ne1 = e0_int + di, e1_int + dj
                    if abs(ne0) > m or abs(ne1) > m:
                        continue
                    cand = _fixed_mask_ncc(base, image, ne0, ne1, bm, im_fixed, min_overlap, min_v2)
                    if cand > best_f + 1e-9:
                        best_f, e0_int, e1_int = cand, ne0, ne1
            i, j = e0_int + m, e1_int + m
            s_lo0 = _fixed_mask_ncc(base, image, e0_int - 1, e1_int, bm, im_fixed, min_overlap, min_v2) if i > 0 else -1.0
            s_hi0 = _fixed_mask_ncc(base, image, e0_int + 1, e1_int, bm, im_fixed, min_overlap, min_v2) if i < size - 1 else -1.0
            s_lo1 = _fixed_mask_ncc(base, image, e0_int, e1_int - 1, bm, im_fixed, min_overlap, min_v2) if j > 0 else -1.0
            s_hi1 = _fixed_mask_ncc(base, image, e0_int, e1_int + 1, bm, im_fixed, min_overlap, min_v2) if j < size - 1 else -1.0
            d0 = parabola(s_lo0, best_f, s_hi0) if s_lo0 > -1.0 and s_hi0 > -1.0 else 0.0
            d1 = parabola(s_lo1, best_f, s_hi1) if s_lo1 > -1.0 and s_hi1 > -1.0 else 0.0
            best = max(best, best_f)
        else:
            d0 = parabola(scores[i - 1, j], best, scores[i + 1, j]) if 0 < i < size - 1 and scores[i - 1, j] > -1 \
                and scores[i + 1, j] > -1 else 0.0
            d1 = parabola(scores[i, j - 1], best, scores[i, j + 1]) if 0 < j < size - 1 and scores[i, j - 1] > -1 \
                and scores[i, j + 1] > -1 else 0.0
    else:
        d0 = parabola(scores[i - 1, j], best, scores[i + 1, j]) if 0 < i < size - 1 and scores[i - 1, j] > -1 \
            and scores[i + 1, j] > -1 else 0.0
        d1 = parabola(scores[i, j - 1], best, scores[i, j + 1]) if 0 < j < size - 1 and scores[i, j - 1] > -1 \
            and scores[i, j + 1] > -1 else 0.0
    second = -1.0                                       # the highest other local peak, 2 pixels or more away
    use_fixed_second = robust and best > 0.2 and "best_f" in locals() and best_f > -1.0
    for a in range(1, size - 1):
        for b in range(1, size - 1):
            if max(abs(a - i), abs(b - j)) < 2 or scores[a, b] <= -1:
                continue
            if scores[a, b] >= scores[a - 1:a + 2, b - 1:b + 2].max():
                if use_fixed_second:
                    val = _fixed_mask_ncc(base, image, a - m, b - m, bm, im_fixed, min_overlap, min_v2)
                    if val > -1.0:
                        second = max(second, float(val))
                else:
                    second = max(second, float(scores[a, b]))
    e0, e1 = e0_int + d0, e1_int + d1
    u = (n0 - abs(int(round(e0)))) * (n1 - abs(int(round(e1)))) / float(n0 * n1)
    return {"shift": [float(e0), float(e1)], "score": best, "margin": 1.0 if second <= -1 else best - second,
            "overlap": u}


def reliable(result, spec):
    return result["score"] >= float(spec["min_correlation"]) and result["margin"] >= float(spec["min_margin"])


# ---- 1D reference boundary lines (e.g. gold pad / crystal edges drawn on the reference SPEM) ----------------------
def register_1d(base_1d, img_1d, max_shift, min_overlap=0.4, base_mask=None, image_mask=None):
    """1D shift e (pixels, sub-pixel) for which img_1d(u) = base_1d(u + e), searched over |e| <= max_shift.
    Returns {"shift": e, "score": best, "margin": best - second, "overlap": fraction}."""
    base = np.asarray(base_1d, dtype=float)
    img = np.asarray(img_1d, dtype=float)
    n = img.size
    m = int(max(1, min(max_shift, max(1, n - 5))))
    size = 2 * m + 1
    scores = np.full(size, -1.0)
    bm = np.ones(base.shape, dtype=bool) if base_mask is None else np.asarray(base_mask, dtype=bool)
    im = np.ones(img.shape, dtype=bool) if image_mask is None else np.asarray(image_mask, dtype=bool)
    min_pts = max(5, int(round(min_overlap * n)))
    min_valid = max(5, int(round(min_overlap * max(1, int(im.sum())) * 0.75)))
    for i, e in enumerate(range(-m, m + 1)):
        u0, u1 = max(0, -e), min(n, base.size - e)
        if u1 - u0 < min_pts:
            continue
        valid = im[u0:u1] & bm[u0 + e:u1 + e]
        if int(valid.sum()) < min_valid:
            continue
        scores[i] = _ncc(img[u0:u1][valid], base[u0 + e:u1 + e][valid])
    i = int(np.argmax(scores))
    best = float(scores[i])
    d0 = 0.0
    if 0 < i < size - 1 and scores[i - 1] > -1.0 and scores[i + 1] > -1.0:
        den = scores[i - 1] - 2.0 * best + scores[i + 1]
        if den < 0.0:
            d0 = max(-0.5, min(0.5, 0.5 * (scores[i - 1] - scores[i + 1]) / den))
    second = -1.0
    for a in range(1, size - 1):
        if abs(a - i) < 2 or scores[a] <= -1.0:
            continue
        if scores[a] >= max(scores[a - 1], scores[a], scores[a + 1]):
            second = max(second, float(scores[a]))
    e = (i - m) + d0
    overlap = max(0, n - abs(int(round(e)))) / float(max(1, n))
    return {"shift": float(e), "score": best, "margin": 1.0 if second <= -1.0 else best - second, "overlap": overlap}


def _sample_ref_points(ref, xs, ys):
    """Bilinearly sample `ref` at paired coordinate lists (xs[k], ys[k]); returns 1D array (NaN outside)."""
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    oa = np.argsort(ref.a)
    ob = np.argsort(ref.b)
    ga, gb = ref.a[oa], ref.b[ob]
    z = ref.z[oa][:, ob]
    pa = np.interp(xs, ga, np.arange(len(ga)), left=np.nan, right=np.nan)
    pb = np.interp(ys, gb, np.arange(len(gb)), left=np.nan, right=np.nan)
    out = np.full(xs.size, np.nan)
    for k in range(xs.size):
        if np.isnan(pa[k]) or np.isnan(pb[k]):
            continue
        out[k] = _bilinear_at(z, float(pa[k]), float(pb[k]))
    return out


def line_points(p0, p1, n_pts, shift=(0.0, 0.0)):
    """(xs, ys) coordinates of `n_pts` evenly spaced points along segment p0 -> p1 shifted by `shift`."""
    t = np.linspace(0.0, 1.0, int(n_pts))
    xs = float(p0[0]) + (float(p1[0]) - float(p0[0])) * t + float(shift[0])
    ys = float(p0[1]) + (float(p1[1]) - float(p0[1])) * t + float(shift[1])
    return xs, ys


def line_sensitivity(ref, p0, p1, n_pts, spec):
    """Exact local 2D drift sensitivity vector a = [da/dDx, da/dDy] for a 1D boundary line p0 -> p1 on `ref`,
    so a 2D sample drift D = (Dx, Dy) shifts the 1D profile along the line by d_line = a . D (um).
    Computed directly from `ref` by centered finite-difference probe shifts (handles straight edges at arbitrary
    oblique angles as well as curved/textured boundaries). Returns (a_vec, ok, why)."""
    length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    if length <= 0.0 or n_pts < 7:
        return [0.0, 0.0], False, "line is too short"
    step = length / float(n_pts - 1)
    xs0, ys0 = line_points(p0, p1, n_pts)
    base = _sample_ref_points(ref, xs0, ys0)
    if np.isnan(base).any():
        return [0.0, 0.0], False, "line goes outside the reference SPEM"
    if contrast(base) < 0.03:
        return [0.0, 0.0], False, "line crosses a flat region with no boundary contrast"
    delta = max(ref.step, min(1.5, 0.15 * length))
    max_sh = max(2, int(math.ceil(2.5 * delta / step)) + 1)
    a_vec = [0.0, 0.0]
    for axis in (0, 1):
        sh_p = (-delta, 0.0) if axis == 0 else (0.0, -delta)     # sample drift +delta -> sample evaluated at r - delta
        sh_m = (delta, 0.0) if axis == 0 else (0.0, delta)
        xp, yp = line_points(p0, p1, n_pts, sh_p)
        xm, ym = line_points(p0, p1, n_pts, sh_m)
        prof_p = _sample_ref_points(ref, xp, yp)
        prof_m = _sample_ref_points(ref, xm, ym)
        if np.isnan(prof_p).any() or np.isnan(prof_m).any():
            return [0.0, 0.0], False, "line is too close to the edge of the reference SPEM"
        rp = register_1d(base, prof_p, max_sh, float(spec["min_overlap"]))
        rm = register_1d(base, prof_m, max_sh, float(spec["min_overlap"]))
        if rp["score"] < 0.4 or rm["score"] < 0.4:
            return [0.0, 0.0], False, "boundary profile is not stable under small shifts"
        dp = -rp["shift"] * step
        dm = -rm["shift"] * step
        a_vec[axis] = (dp - dm) / (2.0 * delta)
    if math.hypot(*a_vec) < 0.15:
        return a_vec, False, "boundary sensitivity along this line is too weak"
    return [float(a_vec[0]), float(a_vec[1])], True, ""


def _has_perpendicular_pair(a_vecs, min_angle_deg=60.0):
    """True when at least one pair of boundary sensitivity vectors has angle within [min_angle_deg, 180-min_angle_deg],
    along with the best (closest to 90 deg) pairwise angle in degrees."""
    max_cos = math.cos(math.radians(float(min_angle_deg)))
    best_angle = 0.0
    for i in range(len(a_vecs)):
        ni = math.hypot(a_vecs[i][0], a_vecs[i][1])
        if ni <= 1e-9:
            continue
        for j in range(i + 1, len(a_vecs)):
            nj = math.hypot(a_vecs[j][0], a_vecs[j][1])
            if nj <= 1e-9:
                continue
            cos_v = min(1.0, abs((a_vecs[i][0] * a_vecs[j][0] + a_vecs[i][1] * a_vecs[j][1]) / (ni * nj)))
            ang = math.degrees(math.acos(cos_v))
            if ang > best_angle:
                best_angle = ang
    return best_angle >= float(min_angle_deg) - 1e-6, best_angle


def solve_boundary_drift(observations, spec, max_cond=3.5, min_angle_deg=60.0, max_residual_um=1.0):
    """Solve for 2D drift D = (Dx, Dy) (um) from arbitrary M >= 2 boundary-line measurements.
    Strictly requires at least two nearly perpendicular boundaries (angle in [60, 120] deg, cond <= 3.5) so
    sliding along a single straight edge (e.g. a long gold strip) can never silently corrupt the orthogonal axis.
    When M >= 3, applies 1-step Huber reweighting and verifies geometric consistency (residual <= max_residual_um).
    Returns {"ok", "drift_um", "score", "margin", "cond", "best_angle_deg", "used_lines", "residual_um", "why"}."""
    good = [o for o in observations if reliable(o, spec)]
    if len(good) < 2:
        return {"ok": False, "drift_um": [0.0, 0.0],
                "score": float(np.mean([o["score"] for o in observations])) if observations else 0.0,
                "margin": float(np.min([o["margin"] for o in observations])) if observations else 0.0,
                "cond": float("inf"), "best_angle_deg": 0.0, "used_lines": len(good), "residual_um": 0.0,
                "why": "fewer than 2 boundary lines matched reliably (%d of %d)" % (len(good), len(observations))}
    a_vecs = [o["a"] for o in good]
    perp_ok, best_ang = _has_perpendicular_pair(a_vecs, min_angle_deg=min_angle_deg)
    if not perp_ok:
        return {"ok": False, "drift_um": [0.0, 0.0],
                "score": float(np.mean([o["score"] for o in good])),
                "margin": float(np.min([o["margin"] for o in good])),
                "cond": float("inf"), "best_angle_deg": best_ang, "used_lines": len(good), "residual_um": 0.0,
                "why": "need at least two nearly perpendicular boundaries (60..120 deg; best angle here is %.1f deg)"
                       % best_ang}
    A = np.array(a_vecs, dtype=float)
    b = np.array([o["d_um"] for o in good], dtype=float)
    w = np.array([max(0.1, float(o["score"]) ** 2) for o in good], dtype=float)
    # Check 2D rank / conditioning
    sv = np.linalg.svd(A, compute_uv=False)
    cond = float(sv[0] / sv[1]) if sv.size >= 2 and sv[1] > 1e-9 else float("inf")
    if cond > max_cond:
        return {"ok": False, "drift_um": [0.0, 0.0],
                "score": float(np.mean([o["score"] for o in good])),
                "margin": float(np.min([o["margin"] for o in good])),
                "cond": cond, "best_angle_deg": best_ang, "used_lines": len(good), "residual_um": 0.0,
                "why": "boundary lines are poorly conditioned (cond %.1f > %.1f): draw two nearly perpendicular "
                       "boundaries (e.g. two orthogonal edges of a gold pad)" % (cond, max_cond)}
    # Weighted least squares + 1-step Huber reweighting when M >= 3
    D = np.zeros(2, dtype=float)
    for it in range(2 if len(good) >= 3 else 1):
        W = np.diag(w)
        AtWA = A.T @ W @ A
        try:
            D = np.linalg.solve(AtWA, A.T @ (w * b))
        except np.linalg.LinAlgError:
            return {"ok": False, "drift_um": [0.0, 0.0], "score": 0.0, "margin": 0.0,
                    "cond": float("inf"), "best_angle_deg": best_ang, "used_lines": len(good), "residual_um": 0.0,
                    "why": "singular boundary-line geometry"}
        if it == 0 and len(good) >= 3:
            res = np.abs(A @ D - b)
            med = max(float(np.median(res)), 0.15)
            huber = np.where(res <= 2.0 * med, 1.0, (2.0 * med) / np.maximum(res, 1e-9))
            w = w * huber
    resid = np.abs(A @ D - b)
    rms = float(math.sqrt(float(np.mean(resid * resid)))) if len(good) >= 3 else 0.0
    # When M >= 3, verify at least 2 nearly-perpendicular lines agree within max_residual_um
    if len(good) >= 3 and rms > float(max_residual_um):
        inliers = [k for k in range(len(good)) if float(resid[k]) <= float(max_residual_um)]
        inlier_perp, _ = _has_perpendicular_pair([a_vecs[k] for k in inliers], min_angle_deg=min_angle_deg)
        if not inlier_perp:
            return {"ok": False, "drift_um": [0.0, 0.0],
                    "score": float(np.mean([o["score"] for o in good])),
                    "margin": float(np.min([o["margin"] for o in good])),
                    "cond": cond, "best_angle_deg": best_ang, "used_lines": len(good), "residual_um": rms,
                    "why": "boundary lines disagree (residual %.2f um > %.2f um): possible false match on a neighboring "
                           "feature" % (rms, float(max_residual_um))}
    return {"ok": True, "drift_um": [float(D[0]), float(D[1])],
            "score": float(np.mean([o["score"] for o in good])),
            "margin": float(np.min([o["margin"] for o in good])),
            "cond": cond, "best_angle_deg": best_ang, "used_lines": len(good), "residual_um": rms, "why": ""}


def find_fresh_neighbor_ref(ref, point, damaged_spots_um, spec):
    """Reference-SPEM version of find_fresh_neighbor() for boundary-line mode: finds the nearest undamaged offset
    [ox, oy] (um relative to `point`) on `ref` that stays >= avoid_distance_um from every point in `damaged_spots_um`,
    lies within max_hop_radius_um, and matches the undamaged intensity at `point` within intensity_tolerance."""
    p0 = (float(point[0]), float(point[1]))
    i0 = float(_sample_ref_points(ref, [p0[0]], [p0[1]])[0])
    if not (math.isfinite(i0) and i0 > 0.0):
        return None
    avoid = float(spec.get("avoid_distance_um", 2.5))
    max_r = float(spec.get("max_hop_radius_um", 8.0))
    if max_r < avoid - 1e-9:
        return None
    tol = float(spec.get("intensity_tolerance", 0.25))
    grid = min(0.5, max(0.25, ref.step / 2.0))
    n_steps = int(math.floor(max_r / grid + 1e-9))
    coords = [k * grid for k in range(-n_steps, n_steps + 1)]
    cands = []
    for ox in coords:
        for oy in coords:
            r0 = math.hypot(ox, oy)
            if r0 < 1e-6 or r0 > max_r + 1e-9:
                continue
            if any(math.hypot(ox - dx, oy - dy) < avoid - 1e-9 for dx, dy in damaged_spots_um):
                continue
            cands.append((ox, oy, r0))
    if not cands:
        return None
    xs = [p0[0] + c[0] for c in cands]
    ys = [p0[1] + c[1] for c in cands]
    vals = _sample_ref_points(ref, xs, ys)
    best, best_cost = None, float("inf")
    for (ox, oy, r0), ic in zip(cands, vals):
        if not (math.isfinite(ic) and ic > 0.0):
            continue
        rel_diff = abs(float(ic) - i0) / i0
        if rel_diff > tol:
            continue
        cost = r0 + 0.5 * avoid * rel_diff
        if cost < best_cost:
            best_cost = cost
            best = {"offset_um": [round(float(ox), 3), round(float(oy), 3)], "distance_um": float(r0),
                    "rel_intensity_diff": float(rel_diff), "baseline_intensity": float(ic)}
    return best


def _auto_size_line(ref, x0, y0, x1, y1, d_max, step):
    """Treat a user-drawn line (x0, y0) -> (x1, y1) as a boundary position and direction (not a strict length).
    Auto-extends the scan segment along the direction to cover +-max_drift_um with comfortable overlap, clamped
    inside `ref` with margin `d_max`. If the user traced ALONG a sharp boundary instead of across it, automatically
    rotates the scan direction by 90 deg so the 1D scan crosses the boundary perpendicularly."""
    dx, dy = float(x1) - float(x0), float(y1) - float(y0)
    drawn_len = math.hypot(dx, dy)
    if drawn_len < 1e-6:
        return None, False
    mx, my = 0.5 * (float(x0) + float(x1)), 0.5 * (float(y0) + float(y1))
    ux, uy = dx / drawn_len, dy / drawn_len

    xmin, xmax = float(min(ref.a)), float(max(ref.a))
    ymin, ymax = float(min(ref.b)), float(max(ref.b))
    # Safe inner box leaving margin d_max for drift shifts
    safe_x0, safe_x1 = xmin + d_max, xmax - d_max
    safe_y0, safe_y1 = ymin + d_max, ymax - d_max

    def make_seg(vx, vy, req_half):
        # Clamp half-length asymmetrically/symmetrically to stay inside safe box
        h = req_half
        if abs(vx) > 1e-9:
            h = min(h, max(0.0, (safe_x1 - mx) / abs(vx)), max(0.0, (mx - safe_x0) / abs(vx)))
        if abs(vy) > 1e-9:
            h = min(h, max(0.0, (safe_y1 - my) / abs(vy)), max(0.0, (my - safe_y0) / abs(vy)))
        if h < max(1.5 * step, d_max * 0.6):
            # Fall back to full ref extent if drawn near border (will be tested by drift check next)
            h = req_half
            if abs(vx) > 1e-9:
                h = min(h, max(0.0, (xmax - mx) / abs(vx)), max(0.0, (mx - xmin) / abs(vx)))
            if abs(vy) > 1e-9:
                h = min(h, max(0.0, (ymax - my) / abs(vy)), max(0.0, (my - ymin) / abs(vy)))
        return (mx - h * vx, my - h * vy, mx + h * vx, my + h * vy, 2.0 * h)

    req_half = max(0.5 * drawn_len, d_max + 2.5 * step)
    seg_u = make_seg(ux, uy, req_half)
    seg_p = make_seg(-uy, ux, req_half)

    def seg_contrast(seg):
        if seg[4] < 2.0 * step:
            return 0.0
        n = max(7, int(round(seg[4] / step)) + 1)
        xs, ys = line_points((seg[0], seg[1]), (seg[2], seg[3]), n)
        prof = _sample_ref_points(ref, xs, ys)
        return 0.0 if np.isnan(prof).any() else contrast(prof)

    cu = seg_contrast(seg_u)
    cp = seg_contrast(seg_p)
    rotated = False
    chosen = seg_u
    if cu < 0.05 and cp >= 0.05 and cp > 2.0 * max(cu, 1e-6):
        chosen = seg_p
        rotated = True
    return chosen[:4], rotated


def plan_boundary_lines(ref, point, lines, spec, step_um=None, beam_effect=None, extra_points=None):
    """Validate arbitrary user-drawn reference boundary lines [(x0, y0, x1, y1), ...] on `ref` (e.g. crossing edges
    of a gold pad or crystal boundary). Each drawn line indicates boundary location and direction (not strict length):
    the 1D scan length is automatically sized to cover +-max_drift_um, and if a line was traced along an edge it is
    automatically scanned perpendicularly across it. Strictly requires at least two nearly perpendicular boundaries
    (60..120 deg, cond <= 3.5), computes each line's 2D sensitivity vector a_k, and tests 2D drifts up to max_drift_um
    with realistic noise on `ref` itself. Supports 1..max_points (default 3) measurement points.
    Returns {"ok", "method": "lines", "lines": [...], "points", "step_um", "cond", "best_angle_deg", "contrast",
    "why", "tests", "beam_effect", "neighbor_available", "sample_points"}."""
    mode = str(beam_effect or spec.get("beam_effect") or BEAM_EFFECT_NORMAL)
    if mode not in BEAM_EFFECT_MODES:
        mode = BEAM_EFFECT_NORMAL
    max_pts = int(spec.get("max_points", MAX_DRIFT_POINTS))
    sample_pts, pts_err = _normalize_sample_points(point, extra_points=extra_points, max_points=max_pts)
    out = {"ok": False, "method": "lines", "lines": [], "points": 0, "step_um": None, "cond": None,
           "best_angle_deg": 0.0, "contrast": 0.0, "why": "", "tests": 0, "beam_effect": mode,
           "neighbor_available": None, "sample_points": sample_pts}
    if pts_err:
        out["why"] = pts_err
        return out
    for idx_p, pt in enumerate(sample_pts, 1):
        if not _point_inside_ref(ref, pt):
            out["why"] = "measurement point P%d (%.4g, %.4g um) is outside the reference SPEM" % (idx_p, pt[0], pt[1])
            return out
    if not lines or len(lines) < 2:
        out["why"] = "draw at least 2 nearly perpendicular reference boundary lines (60..120 deg, e.g. two orthogonal " \
                     "edges of a gold pad)"
        return out
    d_max = float(spec["max_drift_um"])
    step = float(step_um) if step_um else max(ref.step, min(float(spec["max_step_um"]), max(ref.step, 0.5)))
    sigma = pixel_noise(ref.z)
    noise = float(spec["noise_fraction"])
    p0_mark = (float(sample_pts[0][0]), float(sample_pts[0][1]))
    prepared = []
    contrasts = []
    for idx, seg in enumerate(lines, 1):
        sized, rotated = _auto_size_line(ref, seg[0], seg[1], seg[2], seg[3], d_max, step)
        if sized is None:
            out["why"] = "line L%d has zero length" % idx
            return out
        x0, y0, x1, y1 = sized
        length = math.hypot(x1 - x0, y1 - y0)
        if length < max(3.0 * step, 2.0 * d_max * 0.5):
            out["why"] = ("line L%d is too close to the reference SPEM border to fit +-%.1f um drift: choose a "
                          "boundary further inside the SPEM or reduce max drift" % (idx, d_max))
            return out
        n_pts = max(7, int(round(length / step)) + 1)
        lstep = length / float(n_pts - 1)
        a_vec, ok_s, why_s = line_sensitivity(ref, (x0, y0), (x1, y1), n_pts, spec)
        if not ok_s:
            out["why"] = "line L%d: %s" % (idx, why_s)
            return out
        xs, ys = line_points((x0, y0), (x1, y1), n_pts)
        base = _sample_ref_points(ref, xs, ys)
        contrasts.append(contrast(base))
        prepared.append({
            "label": "L%d" % idx,
            "p0": [x0, y0],
            "p1": [x1, y1],
            "drawn": [float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3])],
            "auto_rotated": rotated,
            "offset0": [x0 - p0_mark[0], y0 - p0_mark[1]],
            "offset1": [x1 - p0_mark[0], y1 - p0_mark[1]],
            "n_points": n_pts,
            "step_um": float(lstep),
            "length_um": float(length),
            "a": a_vec,
            "_base": base,
        })
    # Strictly enforce at least two nearly perpendicular boundaries (60..120 deg) and low condition number
    a_vecs = [ln["a"] for ln in prepared]
    perp_ok, best_ang = _has_perpendicular_pair(a_vecs, min_angle_deg=60.0)
    out["best_angle_deg"] = best_ang
    out["contrast"] = float(np.mean(contrasts)) if contrasts else 0.0
    if not perp_ok:
        out["why"] = ("need at least two nearly perpendicular reference boundaries (60..120 deg; best angle between "
                      "drawn boundaries is %.1f deg): draw lines across two orthogonal edges (e.g. two adjacent edges "
                      "of a gold pad)" % best_ang)
        return out
    A = np.array(a_vecs, dtype=float)
    sv = np.linalg.svd(A, compute_uv=False)
    cond = float(sv[0] / sv[1]) if sv.size >= 2 and sv[1] > 1e-9 else float("inf")
    out["cond"] = cond
    if cond > 3.5:
        out["why"] = ("the drawn boundary lines are too poorly conditioned (condition number %.1f > 3.5): draw two "
                      "nearly perpendicular boundaries (e.g. two adjacent edges of a gold pad)" % cond)
        return out
    # Test 2D drifts up to max_drift_um on `ref` with realistic noise
    rng = np.random.RandomState(1)
    test_drifts = [(d_max, 0.0), (-d_max, 0.0), (0.0, d_max), (0.0, -d_max),
                   (0.7 * d_max, 0.7 * d_max), (-0.5 * d_max, 0.4 * d_max), (0.6, -0.8)]
    for dx, dy in test_drifts:
        obs = []
        for ln in prepared:
            xp, yp = line_points(ln["p0"], ln["p1"], ln["n_points"], (-dx, -dy))
            prof = _sample_ref_points(ref, xp, yp)
            if np.isnan(prof).any():
                out["why"] = ("line %s plus max drift (%g um) goes outside the reference SPEM: draw the line further "
                              "from the image border or reduce max drift" % (ln["label"], d_max))
                return out
            level = max(float(np.std(ln["_base"])), 1e-12)
            scatter = math.hypot(noise * level, sigma)
            b_n = ln["_base"] + rng.normal(0.0, scatter, ln["_base"].shape)
            p_n = prof + rng.normal(0.0, scatter, prof.shape)
            max_sh = max(2, int(math.ceil(d_max * max(1.0, math.hypot(*ln["a"])) / ln["step_um"])) + 1)
            r1 = register_1d(b_n, p_n, max_sh, float(spec["min_overlap"]))
            obs.append({"a": ln["a"], "d_um": -r1["shift"] * ln["step_um"],
                        "score": r1["score"], "margin": r1["margin"]})
        out["tests"] += 1
        solved = solve_boundary_drift(obs, spec)
        if not solved["ok"]:
            out["why"] = "test drift (%.1f, %.1f) um failed: %s" % (dx, dy, solved["why"])
            return out
        err = math.hypot(solved["drift_um"][0] - dx, solved["drift_um"][1] - dy)
        if err > float(spec["accuracy_um"]):
            out["why"] = ("test drift (%.1f, %.1f) um had error %.2f um (> %g um): draw longer or clearer boundary "
                          "lines, or reduce max drift" % (dx, dy, err, float(spec["accuracy_um"])))
            return out
    clean_lines = [{k: v for k, v in ln.items() if not k.startswith("_")} for ln in prepared]
    total_pts = sum(ln["n_points"] for ln in clean_lines) + 1   # +1 for the spot intensity check
    neighbor_ok = None
    if mode == BEAM_EFFECT_DAMAGE:
        neighbor_ok = all(find_fresh_neighbor_ref(ref, pt, [(0.0, 0.0)], spec) is not None for pt in sample_pts)
    out.update(ok=True, lines=clean_lines, points=total_pts, step_um=step, why="", neighbor_available=neighbor_ok,
               sample_points=sample_pts, anchor_point=list(sample_pts[0]), anchor_index=0)
    return out


def _bilinear_at(arr, fi, fj):
    """Bilinear sample of 2D `arr` at floating-point index (fi, fj); NaN outside or if any corner is NaN."""
    n0, n1 = arr.shape
    if fi < 0.0 or fj < 0.0 or fi > n0 - 1.0 or fj > n1 - 1.0:
        return float("nan")
    i0 = min(int(math.floor(fi)), n0 - 2) if n0 > 1 else 0
    j0 = min(int(math.floor(fj)), n1 - 2) if n1 > 1 else 0
    i1 = min(i0 + 1, n0 - 1)
    j1 = min(j0 + 1, n1 - 1)
    di, dj = fi - i0, fj - j0
    v00, v10, v01, v11 = arr[i0, j0], arr[i1, j0], arr[i0, j1], arr[i1, j1]
    if not (math.isfinite(v00) and math.isfinite(v10) and math.isfinite(v01) and math.isfinite(v11)):
        return float("nan")
    return float((1.0 - di) * (1.0 - dj) * v00 + di * (1.0 - dj) * v10 +
                 (1.0 - di) * dj * v01 + di * dj * v11)


def align_image(image, base_shape, shift_px):
    """Resample `image` onto `base`'s grid using `shift_px = [e0, e1]` (image(u) = base(u + e)), so
    out[v] = image(v - e). NaN outside overlap."""
    img = np.asarray(image, dtype=float)
    n0, n1 = base_shape
    out = np.full((n0, n1), np.nan)
    e0, e1 = float(shift_px[0]), float(shift_px[1])
    for i in range(n0):
        fi = i - e0
        if fi < 0.0 or fi > img.shape[0] - 1.0:
            continue
        for j in range(n1):
            fj = j - e1
            if fj < 0.0 or fj > img.shape[1] - 1.0:
                continue
            out[i, j] = _bilinear_at(img, fi, fj)
    return out


def detect_beam_effect(base, image, shift_px, step_um, spot_offset_um, spec, excluded_spots_um=None, aligned=None):
    """Compare the current check image against the undamaged baseline at `spot_offset_um` (relative to base centre),
    after compensating any global beam-flux gain from the unmasked surrounding pixels.
    Returns {"valid", "effect" ("beam_damage" | "beam_clean" | "none"), "rel_change", "z_score", "gain",
    "sigma_bg", "expected", "measured"}."""
    base = np.asarray(base, dtype=float)
    step = float(step_um)
    if aligned is None:
        aligned = align_image(image, base.shape, shift_px)
    spot_r = float(spec.get("spot_radius_um", 1.5))
    exclude = list(excluded_spots_um or []) + [list(spot_offset_um)]
    finite = np.isfinite(base) & np.isfinite(aligned)
    bg = finite & spot_mask(base.shape, step, exclude, max(1.5 * spot_r, spot_r + step))
    if int(bg.sum()) < 10:
        bg = finite & spot_mask(base.shape, step, exclude, spot_r)
    if int(bg.sum()) < 6:
        bg = finite
    xb, yb = base[bg], aligned[bg]
    if xb.size < 4:
        return {"valid": False, "effect": "none", "rel_change": 0.0, "z_score": 0.0, "gain": 1.0,
                "sigma_bg": 0.0, "expected": 0.0, "measured": 0.0}
    pos = xb > 0.05 * max(float(np.max(xb)), 1e-12)
    gain = float(np.median(yb[pos] / xb[pos])) if np.any(pos) else 1.0
    if not (math.isfinite(gain) and gain > 0.0):
        gain = 1.0
    # 2-step IRLS multiplicative gain so residual unmasked artifacts do not bias global flux normalisation
    for _ in range(2):
        resid = yb - gain * xb
        med = float(np.median(resid))
        sig = max(1.4826 * float(np.median(np.abs(resid - med))), 1e-9)
        u = np.abs(resid - med) / (3.5 * sig)
        w = np.where(u < 1.0, (1.0 - u * u) ** 2, 0.0)
        den = float((w * xb * xb).sum())
        if den > 0.0 and float(w.sum()) >= 4.0:
            g_new = float((w * xb * yb).sum()) / den
            if math.isfinite(g_new) and g_new > 0.0:
                gain = g_new
    bg_resid = yb - gain * xb
    sigma_bg = max(1.4826 * float(np.median(np.abs(bg_resid - float(np.median(bg_resid))))), 1e-9)

    c0, c1 = (base.shape[0] - 1) / 2.0, (base.shape[1] - 1) / 2.0
    si, sj = c0 + float(spot_offset_um[0]) / step, c1 + float(spot_offset_um[1]) / step
    base_val = _bilinear_at(base, si, sj)
    img_val = _bilinear_at(aligned, si, sj)
    if not (math.isfinite(base_val) and math.isfinite(img_val) and base_val > 0.0):
        return {"valid": False, "effect": "none", "rel_change": 0.0, "z_score": 0.0, "gain": float(gain),
                "sigma_bg": float(sigma_bg), "expected": 0.0, "measured": 0.0}
    exp_val = gain * base_val
    delta = img_val - exp_val
    rel_change = delta / exp_val
    # include local gradient uncertainty so tiny sub-pixel registration jitter on a cliff edge never false-triggers
    ii = min(max(int(round(si)), 1), base.shape[0] - 2) if base.shape[0] >= 3 else 0
    jj = min(max(int(round(sj)), 1), base.shape[1] - 2) if base.shape[1] >= 3 else 0
    gx = (base[ii + 1, jj] - base[ii - 1, jj]) / (2.0 * step) if base.shape[0] >= 3 else 0.0
    gy = (base[ii, jj + 1] - base[ii, jj - 1]) / (2.0 * step) if base.shape[1] >= 3 else 0.0
    grad_err = gain * math.hypot(gx, gy) * min(0.2 * step, 0.25)
    sigma_eff = math.hypot(sigma_bg, grad_err)
    z_score = delta / max(sigma_eff, 1e-9)

    dmg_thr = float(spec.get("damage_threshold", 0.15))
    cln_thr = float(spec.get("clean_threshold", 0.15))
    min_sig = float(spec.get("min_effect_sigma", 2.5))
    if rel_change <= -dmg_thr and z_score <= -min_sig:
        effect = BEAM_EFFECT_DAMAGE
    elif rel_change >= cln_thr and z_score >= min_sig:
        effect = BEAM_EFFECT_CLEAN
    else:
        effect = "none"
    return {"valid": True, "effect": effect, "rel_change": float(rel_change), "z_score": float(z_score),
            "gain": float(gain), "sigma_bg": float(sigma_bg), "expected": float(exp_val), "measured": float(img_val)}


def find_fresh_neighbor(base, step_um, damaged_spots_um, spec, aligned=None, gain=1.0):
    """Find the nearest undamaged sample offset [ox, oy] (um, relative to base centre) that:
    (1) stays at least `avoid_distance_um` from every point in `damaged_spots_um`,
    (2) lies within `max_hop_radius_um` and inside the baseline check area,
    (3) matches the undamaged baseline intensity at the original point within `intensity_tolerance` (same flake/domain),
    (4) is not already damaged in the current aligned check image (when provided).
    Returns {"offset_um", "distance_um", "rel_intensity_diff", "baseline_intensity"} or None."""
    base = np.asarray(base, dtype=float)
    step = float(step_um)
    c0, c1 = (base.shape[0] - 1) / 2.0, (base.shape[1] - 1) / 2.0
    half_w = min(c0, c1) * step
    i0 = _bilinear_at(base, c0, c1)
    if not (math.isfinite(i0) and i0 > 0.0):
        return None
    avoid = float(spec.get("avoid_distance_um", 2.5))
    max_r = min(float(spec.get("max_hop_radius_um", 8.0)), max(0.0, half_w - max(step, 0.5)))
    if max_r < avoid - 1e-9:
        return None
    tol = float(spec.get("intensity_tolerance", 0.25))
    dmg_thr = float(spec.get("damage_threshold", 0.15))
    grid = min(0.5, max(0.25, step / 2.0))
    n_steps = int(math.floor(max_r / grid + 1e-9))
    coords = [k * grid for k in range(-n_steps, n_steps + 1)]
    best = None
    best_cost = float("inf")
    for ox in coords:
        for oy in coords:
            r0 = math.hypot(ox, oy)
            if r0 < 1e-6 or r0 > max_r + 1e-9:
                continue
            if any(math.hypot(ox - dx, oy - dy) < avoid - 1e-9 for dx, dy in damaged_spots_um):
                continue
            si, sj = c0 + ox / step, c1 + oy / step
            ic = _bilinear_at(base, si, sj)
            if not (math.isfinite(ic) and ic > 0.0):
                continue
            rel_diff = abs(ic - i0) / i0
            if rel_diff > tol:
                continue
            if aligned is not None:
                icur = _bilinear_at(aligned, si, sj)
                if math.isfinite(icur) and (icur - gain * ic) / (gain * ic) <= -0.8 * dmg_thr:
                    continue
            cost = r0 + 0.5 * avoid * rel_diff
            if cost < best_cost:
                best_cost = cost
                best = {"offset_um": [round(float(ox), 3), round(float(oy), 3)], "distance_um": float(r0),
                        "rel_intensity_diff": float(rel_diff), "baseline_intensity": float(ic)}
    return best


# ---- the reference SPEM -------------------------------------------------------------------------------------------
class Reference(object):
    """A fine SPEM image: z[i][j] with i along axes[0] (PI X) at a[i], j along axes[1] (PI Y) at b[j] (um), and the
    analyser settings it was measured with (params: lens_mode, pass_energy, fix_energy, step_time_ms, n_scans, deflx;
    None: not in the file)."""

    def __init__(self, z, a, b, axes=("PI X", "PI Y"), params=None, source="", photon_energy=None):
        self.z, self.a, self.b = np.asarray(z, dtype=float), np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        self.axes, self.params, self.source, self.photon_energy = tuple(axes), params, source, photon_energy

    @property
    def step(self):
        return float(min(abs(self.a[1] - self.a[0]) if len(self.a) > 1 else 1e9,
                         abs(self.b[1] - self.b[0]) if len(self.b) > 1 else 1e9))

    def index_of(self, x, y):
        return int(np.argmin(abs(self.a - x))), int(np.argmin(abs(self.b - y)))

    def sample(self, xs, ys):
        """The image at the positions xs (axis 0) x ys (axis 1): bilinear between the pixels; NaN outside."""
        def frac(grid, values):
            order = np.argsort(grid)
            g = grid[order]
            pos = np.interp(values, g, np.arange(len(g)), left=np.nan, right=np.nan)
            return order, pos
        oa, pa = frac(self.a, np.asarray(xs, dtype=float))
        ob, pb = frac(self.b, np.asarray(ys, dtype=float))
        z = self.z[oa][:, ob]
        out = np.full((len(pa), len(pb)), np.nan)
        for i, p in enumerate(pa):
            if np.isnan(p):
                continue
            i0 = min(int(p), len(oa) - 2) if len(oa) > 1 else 0
            fi = p - i0
            for j, q in enumerate(pb):
                if np.isnan(q):
                    continue
                j0 = min(int(q), len(ob) - 2) if len(ob) > 1 else 0
                fj = q - j0
                i1, j1 = min(i0 + 1, len(oa) - 1), min(j0 + 1, len(ob) - 1)
                out[i, j] = ((1 - fi) * (1 - fj) * z[i0, j0] + fi * (1 - fj) * z[i1, j0] +
                             (1 - fi) * fj * z[i0, j1] + fi * fj * z[i1, j1])
        return out


def _grid(records, value="total"):
    """[(x, y, ix, iy, value)] -> (z[ix][iy], xs, ys)."""
    nx = max(int(r["ix"]) for r in records) + 1
    ny = max(int(r["iy"]) for r in records) + 1
    z = np.full((nx, ny), np.nan)
    xs, ys = np.full(nx, np.nan), np.full(ny, np.nan)
    for r in records:
        ix, iy = int(r["ix"]), int(r["iy"])
        z[ix, iy] = float(r.get(value) if r.get(value) is not None else np.nan)
        xs[ix] = float(r.get("x_read", r["x"]) if r.get("x_read") is not None else r["x"])
        ys[iy] = float(r.get("y_read", r["y"]) if r.get("y_read") is not None else r["y"])
    return z, xs, ys


def _oriented(z, xs, ys, x_label, y_label, axes):
    """The image with its axes in the order of `axes` (PI X, PI Y); ValueError when it is not a PI X x PI Y image."""
    labels = (str(x_label or "").strip(), str(y_label or "").strip())
    if labels == tuple(axes):
        return z, xs, ys
    if labels == tuple(axes[::-1]):
        return z.T, ys, xs
    raise ValueError("this SPEM is %s x %s: choose a FINE SPEM (%s x %s)" % (labels[0] or "?", labels[1] or "?",
                                                                             axes[0], axes[1]))


def _finite(z, xs, ys):
    """Rows / columns not measured (a SPEM stopped early) are dropped."""
    keep_x = ~np.all(np.isnan(z), axis=1) & ~np.isnan(xs)
    keep_y = ~np.all(np.isnan(z), axis=0) & ~np.isnan(ys)
    z, xs, ys = z[keep_x][:, keep_y], xs[keep_x], ys[keep_y]
    if z.size == 0 or np.isnan(z).any():
        if z.size and np.isnan(z).mean() < 0.05:        # a few points missing: the mean of the image
            z = np.where(np.isnan(z), np.nanmean(z), z)
        else:
            raise ValueError("the SPEM image is not complete (stopped during a line?)")
    if z.shape[0] < 5 or z.shape[1] < 5:
        raise ValueError("the SPEM image is too small (%d x %d points)" % z.shape)
    return z, xs, ys


def load_reference(path, axes=("PI X", "PI Y")):
    """A fine SPEM from a file: the NeXus file of this program (.nxs: the point records), a result of this program
    (scan_results/*.json) or a NeXus file in the COOX layout (scan_data/data_11 or data_01 and the trajectory).
    ValueError with the reason when it cannot be used."""
    if np is None:
        raise ValueError("numpy is not installed")
    if not os.path.isfile(path):
        raise ValueError("no such file: %s" % path)
    if path.lower().endswith(".json"):
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        records = [p for p in data.get("points", []) if p.get("ix") is not None and p.get("total") is not None]
        if not records:
            raise ValueError("no SPEM points in %s" % os.path.basename(path))
        z, xs, ys = _grid(records)
        z, xs, ys = _oriented(z, xs, ys, records[0].get("x_label"), records[0].get("y_label"), axes)
        z, xs, ys = _finite(z, xs, ys)
        return Reference(z, xs, ys, axes, dict(data.get("parameters") or {}), path)
    import h5py
    with h5py.File(path, "r") as fh:
        params = None
        try:
            params = json.loads(fh.attrs.get("parameters")) if fh.attrs.get("parameters") else None
        except (TypeError, ValueError):
            params = None
        for name in fh:
            g = fh[name]
            if not hasattr(g, "keys"):
                continue
            hv = None
            try:
                hv = float(g["ANTARES/i12-m-c04-op-mono1/energy"][()])
            except Exception:                           # noqa: BLE001
                pass
            own = g.get("pythoncontrol/record_json")
            if own is not None:
                records = []
                for row in own[()]:
                    try:
                        r = json.loads(row.decode() if isinstance(row, bytes) else row)
                    except (TypeError, ValueError):
                        continue
                    if r.get("ix") is not None and r.get("total") is not None:
                        records.append(r)
                if records:
                    z, xs, ys = _grid(records)
                    z, xs, ys = _oriented(z, xs, ys, records[0].get("x_label"), records[0].get("y_label"), axes)
                    z, xs, ys = _finite(z, xs, ys)
                    return Reference(z, xs, ys, axes, params, path, hv)
            sd = g.get("scan_data")
            if sd is not None and ("data_11" in sd or "data_01" in sd):   # COOX layout: [y][x][...]
                arr = np.asarray(sd["data_11" if "data_11" in sd else "data_01"][()], dtype=float)
                z = arr.reshape(arr.shape[0], arr.shape[1], -1).sum(axis=2).T     # [x][y]
                traj = g.get("scan_config/trajectory")
                if traj is None:
                    continue

                def axis(k, n):
                    t = traj["actuator_%d_1" % k]
                    name = t.attrs.get("name") or (t["name"][()] if "name" in t else "")
                    name = name.decode() if isinstance(name, bytes) else str(name)
                    lo, hi = float(t["from"][()]), float(t["to"][()])
                    return name, np.linspace(lo, hi, n)
                xname, xs = axis(1, z.shape[0])
                yname, ys = axis(2, z.shape[1])
                labels = {"i12-m-cx1/ex/pi/x": "PI X", "i12-m-cx1/ex/pi/y": "PI Y"}
                z, xs, ys = _oriented(z, xs, ys, labels.get(xname.lower(), xname), labels.get(yname.lower(), yname),
                                      axes)
                z, xs, ys = _finite(z, xs, ys)
                return Reference(z, xs, ys, axes, params, path, hv)
    raise ValueError("no SPEM image found in %s" % os.path.basename(path))


def contrast(z):
    """RMS contrast: the standard deviation over the mean."""
    z = np.asarray(z, dtype=float)
    mean = float(np.mean(z))
    return float(np.std(z)) / mean if mean > 0 else 0.0


def pixel_noise(z):
    """The noise of one pixel of an image, from the differences of neighbouring pixels (robust: the median), so a
    feature smaller than the noise is not taken as something to follow."""
    z = np.asarray(z, dtype=float)
    diffs = np.concatenate([np.abs(np.diff(z, axis=0)).ravel(), np.abs(np.diff(z, axis=1)).ravel()])
    return float(np.median(diffs)) / (0.6745 * math.sqrt(2.0)) if diffs.size else 0.0


def _inject_beam_spot(image, step_um, centre_offset_um, radius_um, rel_amp):
    """Apply a local Gaussian beam-effect perturbation (rel_amp < 0: beam damage, > 0: beam clean) to `image`."""
    out = np.array(image, dtype=float, copy=True)
    c0, c1 = (out.shape[0] - 1) / 2.0, (out.shape[1] - 1) / 2.0
    xs = (np.arange(out.shape[0], dtype=float) - c0) * float(step_um) - float(centre_offset_um[0])
    ys = (np.arange(out.shape[1], dtype=float) - c1) * float(step_um) - float(centre_offset_um[1])
    sig = max(0.5 * float(radius_um), 0.5 * float(step_um))
    prof = np.exp(-(xs[:, None] ** 2 + ys[None, :] ** 2) / (2.0 * sig * sig))
    out = np.maximum(0.0, out * (1.0 + float(rel_amp) * prof))
    return out


def _plan_region_one(ref, point, spec, half_width_um=None, step_um=None, beam_effect=None):
    """Single-point implementation of plan_region() around `point` (PI X, PI Y)."""
    s = ref.step
    d_max = float(spec["max_drift_um"])
    mode = str(beam_effect or spec.get("beam_effect") or BEAM_EFFECT_NORMAL)
    if mode not in BEAM_EFFECT_MODES:
        mode = BEAM_EFFECT_NORMAL
    spot_r = float(spec.get("spot_radius_um", 1.5))
    avoid_d = float(spec.get("avoid_distance_um", 2.5))
    ia, ib = ref.index_of(point[0], point[1])
    rng = np.random.RandomState(1)
    noise = float(spec["noise_fraction"])
    sigma = pixel_noise(ref.z)                          # every measurement has its own noise of this size
    out = {"ok": False, "half_width_um": None, "step_um": None, "points": None, "contrast": None, "seconds": None,
           "why": "", "tests": 0, "beam_effect": mode, "neighbor_available": None}
    if step_um:
        ks = [max(1, int(round(float(step_um) / s)))]
    else:
        ks = [k for k in range(1, 9) if s * k <= float(spec["max_step_um"]) + 1e-9] or [1]
    min_hw = float(spec["min_half_width_um"])
    if mode == BEAM_EFFECT_DAMAGE and not half_width_um:
        min_hw = max(min_hw, avoid_d + max(s, 1.0))
    candidates = []
    for k in ks:
        step = s * k
        if half_width_um:
            widths = [max(2, int(round(float(half_width_um) / step)))]
        else:
            lo = max(2, int(math.ceil(min_hw / step - 1e-9)))
            hi = int(math.floor(float(spec["max_half_width_um"]) / step + 1e-9))
            widths = list(range(lo, hi + 1))
        for n in widths:
            candidates.append(((2 * n + 1) ** 2, -k, k, n))
    candidates.sort()
    shift_px = int(round(d_max / s))
    tests = [(shift_px, 0), (-shift_px, 0), (0, shift_px), (0, -shift_px),
             (int(round(0.7 * shift_px)), int(round(0.7 * shift_px))),
             (-int(round(0.5 * shift_px)) - 1, int(round(0.3 * shift_px)) + 1), (1, -1)]
    use_beam_robust = mode in (BEAM_EFFECT_CLEAN, BEAM_EFFECT_DAMAGE)
    sign = -1 if mode == BEAM_EFFECT_DAMAGE else (1 if mode == BEAM_EFFECT_CLEAN else 0)
    biggest = None
    for _cost, _neg, k, n in candidates:
        reach = n * k + shift_px
        if ia - reach < 0 or ib - reach < 0 or ia + reach >= ref.z.shape[0] or ib + reach >= ref.z.shape[1]:
            continue                                    # the reference does not cover the area plus the drift
        biggest = biggest or (n, k)
        idx = np.arange(-n, n + 1) * k
        base = ref.z[np.ix_(ia + idx, ib + idx)]
        step = s * k
        bmask = spot_mask(base.shape, step, [(0.0, 0.0)], spot_r) if use_beam_robust else None
        imask = bmask
        level = max(float(np.std(base)), 1e-12)
        scatter = math.hypot(noise * level, sigma)
        ok = True
        for t_idx, (d0, d1) in enumerate(tests):
            if not (d0 or d1):
                continue
            image = ref.z[np.ix_(ia + d0 + idx, ib + d1 + idx)]
            if use_beam_robust:
                amp = -0.55 if mode == BEAM_EFFECT_DAMAGE else 1.2
                # simulate both a stationary beam spot at image centre and a spot at the drifted baseline origin
                image = _inject_beam_spot(image, step, (0.0, 0.0), spot_r, amp)
                if t_idx % 2 == 1:
                    image = _inject_beam_spot(image, step, (-d0 * s * 0.5, -d1 * s * 0.5), spot_r, amp * 0.6)
            image = image + rng.normal(0.0, scatter, image.shape)
            base_n = base + rng.normal(0.0, scatter, base.shape)
            res = register(base_n, image, int(math.ceil(d_max / step)) + 1, float(spec["min_overlap"]),
                           base_mask=bmask, image_mask=imask, robust=use_beam_robust, outlier_sign=sign)
            out["tests"] += 1
            # image(u) = base(u + e), e = the test drift in check pixels
            err = math.hypot((res["shift"][0] - d0 / float(k)) * step, (res["shift"][1] - d1 / float(k)) * step)
            if err > float(spec["accuracy_um"]) or not reliable(res, spec):
                ok = False
                break
        if ok:
            points = (2 * n + 1) ** 2
            neighbor_ok = None
            if mode == BEAM_EFFECT_DAMAGE:
                neighbor_ok = find_fresh_neighbor(base, step, [(0.0, 0.0)], spec) is not None
            out.update(ok=True, half_width_um=n * step, step_um=step, points=points, contrast=contrast(base),
                       why="", neighbor_available=neighbor_ok)
            return out
    if biggest is None:
        out["why"] = ("the reference SPEM does not cover the area around the marked point plus the drift (%g um): "
                      "mark a point further from the edge, or measure a larger SPEM" % d_max)
    else:
        n, k = biggest
        idx = np.arange(-n, n + 1) * k
        out["contrast"] = contrast(ref.z[np.ix_(ia + idx, ib + idx)])
        extra = " outside the masked beam spot" if use_beam_robust else ""
        out["why"] = ("not enough contrast%s around the marked point: a drift of %g um is not found reliably even with "
                      "the largest area (+-%g um). Choose a SPEM with clear features (an edge, a flake, a "
                      "particle) near the point, or mark another point" % (extra, d_max, float(spec["max_half_width_um"])))
    return out


def plan_region(ref, point, spec, half_width_um=None, step_um=None, beam_effect=None, extra_points=None):
    """How small the checked area (half width, um) and how coarse its step (um) may be around `point` (PI X, PI Y)
    while a drift up to max_drift_um is still found within accuracy_um, tested on the reference itself. Supports
    1..max_points (default 3) measurement points via `extra_points`: uses P1 as the 2D check-area anchor when valid,
    falling back to another marked point if P1 lacks contrast or is near the border."""
    mode = str(beam_effect or spec.get("beam_effect") or BEAM_EFFECT_NORMAL)
    if mode not in BEAM_EFFECT_MODES:
        mode = BEAM_EFFECT_NORMAL
    max_pts = int(spec.get("max_points", MAX_DRIFT_POINTS))
    sample_pts, pts_err = _normalize_sample_points(point, extra_points=extra_points, max_points=max_pts)
    if pts_err:
        return {"ok": False, "half_width_um": None, "step_um": None, "points": None, "contrast": None, "seconds": None,
                "why": pts_err, "tests": 0, "beam_effect": mode, "neighbor_available": None, "sample_points": sample_pts}
    for idx_p, pt in enumerate(sample_pts, 1):
        if not _point_inside_ref(ref, pt):
            return {"ok": False, "half_width_um": None, "step_um": None, "points": None, "contrast": None,
                    "seconds": None, "why": "measurement point P%d (%.4g, %.4g um) is outside the reference SPEM" % (
                        idx_p, pt[0], pt[1]),
                    "tests": 0, "beam_effect": mode, "neighbor_available": None, "sample_points": sample_pts}
    first_fail = None
    for idx_p, pt in enumerate(sample_pts):
        res = _plan_region_one(ref, pt, spec, half_width_um=half_width_um, step_um=step_um, beam_effect=mode)
        if res["ok"]:
            if mode == BEAM_EFFECT_DAMAGE and len(sample_pts) > 1:
                others_ok = all(find_fresh_neighbor_ref(ref, sample_pts[j], [(0.0, 0.0)], spec) is not None
                                for j in range(len(sample_pts)) if j != idx_p)
                res["neighbor_available"] = bool(res.get("neighbor_available")) and others_ok
            res["sample_points"] = sample_pts
            res["anchor_point"] = list(pt)
            res["anchor_index"] = idx_p
            return res
        if first_fail is None:
            first_fail = res
    first_fail["sample_points"] = sample_pts
    return first_fail


def check_seconds(points, settings, spec):
    """The time of one check: points x (step time x Nb scans + the time per point besides the analyser)."""
    params = settings.get("params") or {}
    per = float(params.get("step_time_ms") or 100.0) / 1000.0 * float(params.get("n_scans") or 1)
    return points * (per + float(spec["point_overhead_s"]))


# ---- M1A: where does the diode give the reference again? ----------------------------------------------------------
def m1a_target(positions, values, reference, slope, current):
    """The M1A position where the (normalised) diode reading is `reference` again, from a short scan (positions,
    values): the crossings of the reference (linear between points); among them those on the side of the peak of the
    start (slope +1: the reading grows with M1A; -1: it falls; 0: at the top, any), the nearest to `current`.
    Returns (position, how): how "reference", "other side" (only crossings on the other side of the peak), "maximum"
    (the reference is above every reading: the top of the scan), "closest" (below every reading)."""
    pairs = sorted(zip(positions, values))
    crossings = []
    for (pa, va), (pb, vb) in zip(pairs, pairs[1:]):
        if va is None or vb is None or va == vb:
            continue
        if (va - reference) * (vb - reference) <= 0:
            crossings.append((pa + (reference - va) * (pb - pa) / (vb - va), 1 if vb > va else -1))
    if crossings:
        good = [c for c in crossings if slope == 0 or c[1] == slope]
        pick = min(good or crossings, key=lambda c: abs(c[0] - current))
        return pick[0], "reference" if good else "other side"
    ps = [p for p, v in pairs if v is not None]
    vs = [v for p, v in pairs if v is not None]
    if reference > max(vs):
        k = vs.index(max(vs))
        if 0 < k < len(vs) - 1:
            den = vs[k - 1] - 2 * vs[k] + vs[k + 1]
            if den < 0:
                step = (ps[k + 1] - ps[k - 1]) / 2.0
                return ps[k] + step * max(-0.5, min(0.5, 0.5 * (vs[k - 1] - vs[k + 1]) / den)), "maximum"
        return ps[k], "maximum"
    k = min(range(len(vs)), key=lambda i: abs(vs[i] - reference))
    return ps[k], "closest"


# ---- the corrections of one run -----------------------------------------------------------------------------------
class PositionLock(object):
    """One per run (a scan or a scan list) with one of the two boxes ticked: ScanManager._run_scan."""

    def __init__(self, manager, m1a, drift):
        self.manager = manager
        self.spec = config_of(manager.config)
        self.m1a_on, self.drift = bool(m1a), (dict(drift) if drift else None)
        if self.drift:
            for key in ("max_drift_um", "spot_radius_um", "damage_threshold", "clean_threshold",
                        "avoid_distance_um", "max_hop_radius_um", "intensity_tolerance"):
                if self.drift.get(key) is not None:
                    self.spec["drift"][key] = float(self.drift[key])
            if self.drift.get("beam_effect") in BEAM_EFFECT_MODES:
                self.spec["drift"]["beam_effect"] = str(self.drift["beam_effect"])
        self.events = []                                # the corrections (and checks), in order
        self._plans = {}                                # id(plan) -> (m1a usable, drift usable)
        # M1A
        self.m1a_ref = self.m1a_slope = self.m1a_start = self.m1a_hv = None
        self.m1a_last = 0.0
        # drift
        self.base = self.base_centre = self.base_stage = self.base_hv = None
        self.drift_mode = str(self.spec["drift"].get("beam_effect") or BEAM_EFFECT_NORMAL)
        if self.drift_mode not in BEAM_EFFECT_MODES:
            self.drift_mode = BEAM_EFFECT_NORMAL
        self.drift_estimate = [0.0, 0.0]                # cumulative sample drift from t=0 (um)
        self.target_offset = [0.0, 0.0]                 # active point's hop offset from its nominal position (um)
        self.damaged_spots = []                         # active point's damaged offsets [ox, oy] (um)
        self.hop_count = 0                              # active point's hop count
        self.current_spot_base = 0.0                    # active point's undamaged spot intensity (lines / off-window)
        self.point_slots = []                           # up to max_points per-point tracking slots
        self.active_slot = 0                            # index into self.point_slots
        self.consecutive_misses = 0
        self.drift_last = 0.0
        self.drift_off = None                           # why the drift correction stopped (the sample stage moved)
        self.pending_note = None                        # the text put into the next point's record
        self.no_beam = None                             # why there is no beam now (said once), or None
        self.beam_back_at = None                        # when the beam came back (M1A: a quiet time after it)

    def _max_points(self):
        return max(1, int(self.spec["drift"].get("max_points", MAX_DRIFT_POINTS)))

    def _active_slot(self, centre=None):
        """Return the active per-point slot dict, creating slot 0 from `centre` if none exists yet."""
        if not self.point_slots:
            nom = list(centre) if centre is not None else [0.0, 0.0]
            ref_pts = (self.drift or {}).get("sample_points") or ([(self.drift or {}).get("point")] if (self.drift or {}).get("point") else [])
            ref_pt = list(ref_pts[0]) if ref_pts else list(nom)
            self.point_slots.append({
                "index": 0, "label": "P1", "nominal": [float(nom[0]), float(nom[1])],
                "ref_point": [float(ref_pt[0]), float(ref_pt[1])],
                "target_offset": [0.0, 0.0], "damaged_spots": [], "hop_count": 0, "spot_base": None,
            })
            self.active_slot = 0
            self._sync_from_slot()
        return self.point_slots[self.active_slot]

    def _sync_from_slot(self):
        if not self.point_slots:
            return
        slot = self.point_slots[self.active_slot]
        self.target_offset = slot["target_offset"]
        self.damaged_spots = slot["damaged_spots"]
        self.hop_count = slot["hop_count"]
        self.current_spot_base = float(slot["spot_base"] or 0.0)

    def _sync_to_slot(self):
        if not self.point_slots:
            return
        slot = self.point_slots[self.active_slot]
        slot["target_offset"] = list(self.target_offset)
        slot["damaged_spots"] = self.damaged_spots
        slot["hop_count"] = int(self.hop_count)
        if self.current_spot_base:
            slot["spot_base"] = float(self.current_spot_base)
        self.target_offset = slot["target_offset"]

    def _select_or_create_slot(self, nominal):
        """Match `nominal` [PI X, PI Y] to an existing slot (within 0.05 um) or allocate a new one (up to max_points)."""
        nom = [float(nominal[0]), float(nominal[1])]
        for idx, slot in enumerate(self.point_slots):
            if math.hypot(slot["nominal"][0] - nom[0], slot["nominal"][1] - nom[1]) <= 0.05:
                self.active_slot = idx
                self._sync_from_slot()
                return slot
        if len(self.point_slots) >= self._max_points():
            return None
        idx = len(self.point_slots)
        ref_pts = (self.drift or {}).get("sample_points") or []
        if ref_pts:
            # Pick the closest marked reference point to `nom` (exact match when user marked P1..Pk on the SPEM)
            ref_pt = min(ref_pts, key=lambda p: math.hypot(float(p[0]) - nom[0], float(p[1]) - nom[1]))
            ref_pt = [float(ref_pt[0]), float(ref_pt[1])]
        else:
            ref_pt = list(nom)
        slot = {
            "index": idx, "label": "P%d" % (idx + 1), "nominal": nom, "ref_point": ref_pt,
            "target_offset": [0.0, 0.0], "damaged_spots": [], "hop_count": 0, "spot_base": None,
        }
        self.point_slots.append(slot)
        self.active_slot = idx
        self._sync_from_slot()
        return slot

    def _point_tag(self, slot):
        return ("[%s] " % slot["label"]) if len(self.point_slots) > 1 else ""

    # ---- what a plan allows --------------------------------------------------------------------------------------
    def _usable(self, ctx, plan):
        key = id(plan)
        if key in self._plans:
            return self._plans[key]
        names = [a.name for a in plan.axes]
        m1a_spec, drift_spec = self.spec["m1a"], self.spec["drift"]
        m1a = self.m1a_on
        if m1a and (m1a_spec["axis"] in names or "hv" in names or m1a_spec["axis"] in plan.before):
            ctx.say("M1A correction: not in this step (it scans %s): the diode reading changes with it"
                    % (m1a_spec["axis"] if m1a_spec["axis"] in names else "the photon energy"))
            m1a = False
        drift = self.drift is not None and self.drift_off is None
        if drift:
            moved = [n for n in names + list(plan.before) if n in drift_spec["axes"] or n in drift_spec["stage_axes"]
                     or n in ("ZP S", "CAP S", "ZP X", "ZP Z")]
            if plan.sensor != "mbs":
                ctx.say("drift correction: not in this step (it does not measure with the analyser)")
                drift = False
            elif moved:
                ctx.say("drift correction: not in this step (it moves %s)" % ", ".join(sorted(set(moved))))
                drift = False
            elif plan.outer:
                piezo_axes = tuple(drift_spec["axes"])
                stage_vals = {}
                optic_moved = set()
                piezo_positions = []
                for item in plan.outer:
                    mv = {ax: float(val) for ax, val in (item.get("moves") or []) if val is not None}
                    for ax, val in mv.items():
                        if ax in ("ZP S", "CAP S", "ZP X", "ZP Z"):
                            optic_moved.add(ax)
                        elif ax in drift_spec["stage_axes"]:
                            stage_vals.setdefault(ax, set()).add(round(val, 6))
                    if piezo_axes[0] in mv or piezo_axes[1] in mv:
                        pos = (round(mv.get(piezo_axes[0], float("nan")), 4),
                               round(mv.get(piezo_axes[1], float("nan")), 4))
                        if pos not in piezo_positions:
                            piezo_positions.append(pos)
                varying_stage = sorted(ax for ax, vals in stage_vals.items() if len(vals) > 1)
                if optic_moved:
                    ctx.say("drift correction: not in this step (it moves %s)" % ", ".join(sorted(optic_moved)))
                    drift = False
                elif varying_stage:
                    ctx.say("drift correction: not in this step (sample positions move coarse stage %s)"
                            % ", ".join(varying_stage))
                    drift = False
                elif len(piezo_positions) > self._max_points():
                    ctx.say("drift correction: not in this step (it visits %d sample positions; at most %d supported)"
                            % (len(piezo_positions), self._max_points()))
                    drift = False
        self._plans[key] = (m1a, drift)
        return m1a, drift

    def prepare_outer_item(self, ctx, plan, item):
        """Called before executing an outer-loop item's moves (e.g. Map/Cut sample position table).
        Tracks up to max_points (3) piezo positions and applies the current cumulative drift + per-point hop
        offset directly to the piezo move targets once a baseline exists."""
        moves = list(item.get("moves") or [])
        _m1a, drift = self._usable(ctx, plan)
        if not drift:
            return moves
        piezo_axes = tuple(self.spec["drift"]["axes"])
        mv_map = {ax: float(val) for ax, val in moves if val is not None}
        if piezo_axes[0] not in mv_map and piezo_axes[1] not in mv_map:
            return moves
        nom = [
            mv_map[piezo_axes[0]] if piezo_axes[0] in mv_map else (
                self._axis_value(ctx, piezo_axes[0]) - self.drift_estimate[0]),
            mv_map[piezo_axes[1]] if piezo_axes[1] in mv_map else (
                self._axis_value(ctx, piezo_axes[1]) - self.drift_estimate[1]),
        ]
        slot = self._select_or_create_slot(nom)
        if slot is None:
            self.drift_off = "more than %d sample positions visited" % self._max_points()
            self._plans.clear()
            ctx.say("drift correction: OFF for the rest of the scan: %s" % self.drift_off)
            return moves
        if self.base is None:
            return moves
        dx = self.drift_estimate[0] + slot["target_offset"][0]
        dy = self.drift_estimate[1] + slot["target_offset"][1]
        if math.hypot(dx, dy) < 1e-6:
            return moves
        adjusted = []
        for ax, val in moves:
            if val is not None and ax == piezo_axes[0]:
                adjusted.append((ax, float(val) + dx))
            elif val is not None and ax == piezo_axes[1]:
                adjusted.append((ax, float(val) + dy))
            else:
                adjusted.append((ax, val))
        ctx.say("drift correction: %s piezo target adjusted by drift (%+.2f, %+.2f um)%s -> %s=%.4g, %s=%.4g" % (
            slot["label"], self.drift_estimate[0], self.drift_estimate[1],
            " + hop (%+.2f, %+.2f um)" % (slot["target_offset"][0], slot["target_offset"][1])
            if math.hypot(*slot["target_offset"]) > 1e-6 else "",
            piezo_axes[0], nom[0] + dx, piezo_axes[1], nom[1] + dy))
        return adjusted

    # ---- called between two points -------------------------------------------------------------------------------
    def between_points(self, ctx, plan):
        """True when the analyser was used (the caller sets its region again before the next point)."""
        m1a, drift = self._usable(ctx, plan)
        if not (m1a or drift):
            return False
        before = getattr(self.manager, "_beam_losses", 0)
        if self.manager.beam_is_down():
            return False
        ok, why = self.beam_state(ctx)
        if not ok:
            if self.no_beam is None:
                ctx.say("position lock: NO BEAM (%s): no check and nothing moved until the beam is back" % why)
            self.no_beam = why
            return False
        if self.no_beam is not None:
            self.no_beam, self.beam_back_at = None, time.time()
            ctx.say("position lock: beam back (%s): the drift checks go on; the M1A checks after %g s" % (
                why, float(self.spec["m1a"]["after_beam_back_s"])))
        used = False
        if m1a:
            self._m1a(ctx)
        if drift:
            used = self._drift(ctx, plan)
        if getattr(self.manager, "_beam_losses", 0) != before:
            ctx.say("position lock: the beam was lost during the check: nothing kept from it")
        return used

    def beam_state(self, ctx):
        """(True, text) when the beam reaches the beamline: the front end (beam_loss.front_end) in one of its
        open_states and the ring current not below current_min_mA; (False, why) otherwise, also when not read."""
        from . import beam_watch
        fe = beam_watch.config_of(ctx.config)["front_end"]
        try:
            state = ctx.gateway.read_state(fe["device"])
            state = str(state[0] if isinstance(state, (tuple, list)) else state).upper()
        except Exception as exc:                        # noqa: BLE001 (not read: no correction)
            return False, "%s not read (%s)" % (fe.get("label", fe["device"]), " ".join(str(exc).split())[:80])
        if state in {s.upper() for s in fe.get("down_states", [])} or \
                state not in {s.upper() for s in fe.get("open_states", ["OPEN"])}:
            return False, "%s %s" % (fe.get("label", fe["device"]), state)
        current = None
        if fe.get("current_attribute") and fe.get("current_min_mA") is not None:
            try:
                current = float(ctx.gateway.read_attribute(fe["device"], fe["current_attribute"])["value"])
            except Exception:                           # noqa: BLE001 (the state alone)
                current = None
            if current is not None and current < float(fe["current_min_mA"]):
                return False, "ring current %.1f mA (below %g mA)" % (current, float(fe["current_min_mA"]))
        return True, "%s %s%s" % (fe.get("label", fe["device"]), state,
                                  ", %.1f mA" % current if current is not None else "")

    def _between(self, ctx):
        """(the last point measured, the next one), counted over the whole run, and the step's own numbers."""
        done = getattr(self.manager, "_offset", 0) + ctx.step_points
        return done, done + 1

    def _record(self, ctx, kind, text, **values):
        after, before = self._between(ctx)
        event = dict(kind=kind, time=time.strftime("%Y-%m-%d %H:%M:%S"), after_point=after, before_point=before,
                     step_point=ctx.step_points, scan=ctx.scan_id, text=text, **values)
        self.events.append(event)
        line = "%s between points %d and %d: %s" % (kind, after, before, text) if after else \
            "%s before the first point: %s" % (kind, text)
        ctx.say(line)
        self.pending_note = line if not self.pending_note else self.pending_note + "; " + line
        if ctx.nexus is not None:
            try:
                ctx.nexus.note_correction(event)
            except Exception as exc:                    # noqa: BLE001 (the log has it)
                ctx.say("NeXus file: the correction note was not written (%s)" % exc)

    def take_note(self):
        note, self.pending_note = self.pending_note, None
        return note

    def _wait_saved(self, ctx):
        """The point just measured is written before anything moves (the NeXus writer has nothing waiting)."""
        nexus = ctx.nexus
        end = time.time() + 30.0
        while nexus is not None and time.time() < end:
            try:
                if nexus.pending() == 0 and getattr(nexus, "_current", None) is None:
                    return
            except Exception:                           # noqa: BLE001
                return
            time.sleep(0.05)

    def _hv(self, ctx):
        return ctx.photon_energy if ctx.photon_energy is not None else self.manager.current_photon_energy()

    # ---- 1. M1A ------------------------------------------------------------------------------------------------
    def _read_m1a(self, ctx):
        spec = ctx.config["motors"]["axes"][self.spec["m1a"]["axis"]]
        return float(ctx.gateway.read_attribute(spec["device"], spec.get("read_attribute") or spec["attribute"])["value"])

    def _diode(self, ctx):
        """The diode current averaged over m1a.reads readings, divided by the ring current (normalise); None when
        not read."""
        spec = self.spec["m1a"]
        diode = (ctx.config.get("diodes") or {}).get(spec["diode"])
        if not isinstance(diode, dict):
            raise ValueError("diodes.%s is not in config/acquisition.json" % spec["diode"])
        values = []
        for k in range(max(1, int(spec["reads"]))):
            if k:
                time.sleep(float(spec["read_interval_s"]))
            try:
                value = float(ctx.read_value(diode["device"], diode["attribute"]))
            except Exception:                           # noqa: BLE001 (one reading lost)
                continue
            norm = spec.get("normalise") or {}
            if norm.get("device"):
                try:
                    current = float(ctx.read_value(norm["device"], norm["attribute"]))
                except Exception:                       # noqa: BLE001
                    current = None
                if not current or current <= 0:
                    continue
                value /= current
            values.append(value)
        return sum(values) / len(values) if values else None

    def _move_m1a(self, ctx, value):
        spec = self.spec["m1a"]
        backlash = float(spec["backlash"])
        now = ctx.positions.get(spec["axis"])
        if backlash and now is not None and value < now:     # always arrive from below
            ctx.move(spec["axis"], value - backlash)
        ctx.move(spec["axis"], value)
        ctx.wait(float(spec["settle_s"]))

    def _m1a(self, ctx):
        spec = self.spec["m1a"]
        hv = self._hv(ctx)
        if self.m1a_ref is not None and hv is not None and self.m1a_hv is not None and abs(hv - self.m1a_hv) > 0.01:
            ctx.say("M1A correction: the photon energy changed (%.3f -> %.3f eV): new reference" % (self.m1a_hv, hv))
            self.m1a_ref = None
        if self.m1a_ref is None:
            self._m1a_reference(ctx, hv)
            return
        if time.time() - self.m1a_last < float(spec["check_every_s"]):
            return
        if self.beam_back_at is not None and time.time() - self.beam_back_at < float(spec["after_beam_back_s"]):
            return                                      # the beam just came back: the mirror heats again first
        self.m1a_last = time.time()
        value = self._diode(ctx)
        if value is None:
            ctx.say("M1A correction: diode %s not read: checked again in %g s" % (spec["diode"],
                                                                               float(spec["check_every_s"])))
            return
        change = value / self.m1a_ref - 1.0
        if change < -float(spec["max_drop"]):
            ctx.say("M1A check: diode %s %+.1f %% at once: more than the mirror does (beam, a valve, a shutter?): M1A "
                    "NOT moved; checked again in %g s" % (spec["diode"], 100 * change, float(spec["check_every_s"])))
            return
        if abs(change) <= float(spec["tolerance"]):
            ctx.say("M1A check: diode %s %+.1f %% from the reference (within %g %%): nothing changed"
                    % (spec["diode"], 100 * change, 100 * float(spec["tolerance"])))
            return
        self._wait_saved(ctx)
        self._m1a_correct(ctx, change)
        self.m1a_last = time.time()

    def _m1a_reference(self, ctx, hv):
        spec = self.spec["m1a"]
        self.m1a_hv = hv
        if self.m1a_start is None:
            self.m1a_start = self._read_m1a(ctx)
        m0 = self._read_m1a(ctx)
        ctx.positions[spec["axis"]] = m0
        self.m1a_slope = 0
        if spec.get("slope_at_start", True):          # which side of the peak: one step down and up, back
            step = float(spec["probe_step"])
            self._move_m1a(ctx, m0 - step)
            low = self._diode(ctx)
            self._move_m1a(ctx, m0 + step)
            high = self._diode(ctx)
            self._move_m1a(ctx, m0)
            if low is not None and high is not None and max(low, high) > 0:
                if abs(high - low) > 0.5 * float(spec["tolerance"]) * max(low, high):
                    self.m1a_slope = 1 if high > low else -1
        self.m1a_ref = self._diode(ctx)
        self.m1a_last = time.time()
        ok, why = self.beam_state(ctx)
        if not ok:                                      # lost while the reference was taken: taken again later
            ctx.say("M1A correction: the beam was lost while the reference was taken (%s): taken again when it is "
                    "back" % why)
            self.m1a_ref = None
            return
        if self.m1a_ref is None or self.m1a_ref <= 0:
            ctx.say("M1A correction: diode %s gives nothing (%s): OFF for this scan" % (spec["diode"], self.m1a_ref))
            self.m1a_on = False
            self._plans.clear()
            return
        ctx.say("M1A correction: reference diode %s = %.4g%s at M1A %.6g (the reading %s with M1A); checked every "
                "%g s, corrected beyond +-%g %%%s" % (
                    spec["diode"], self.m1a_ref, " per mA" if (spec.get("normalise") or {}).get("device") else "",
                    m0, {1: "grows", -1: "falls", 0: "is at its top"}[self.m1a_slope], float(spec["check_every_s"]),
                    100 * float(spec["tolerance"]), "" if spec.get("verified") else " (NOT VERIFIED on the beamline)"))

    def _m1a_correct(self, ctx, change):
        spec = self.spec["m1a"]
        m = self._read_m1a(ctx)
        ctx.positions[spec["axis"]] = m
        n, step = max(3, int(spec["probe_points"])), float(spec["probe_step"])
        positions = [m + step * (k - (n - 1) / 2.0) for k in range(n)]
        values = []
        for p in positions:
            self._move_m1a(ctx, p)
            values.append(self._diode(ctx))
        if all(v is None for v in values):
            self._move_m1a(ctx, m)
            ctx.say("M1A correction: the diode was not read during the M1A scan: M1A back to %.6g" % m)
            return
        ok, why = self.beam_state(ctx)
        if not ok:                                      # lost during the short M1A scan: its readings mean nothing
            self._move_m1a(ctx, m)
            self._record(ctx, "M1A NOT corrected", "the beam was lost during the M1A scan (%s): M1A back to %.6g"
                         % (why, m), m1a_before=m, m1a_after=m, change_before=change)
            return
        target, how = m1a_target(positions, [v for v in values], self.m1a_ref, self.m1a_slope, m)
        too_far = None
        if abs(target - m) > float(spec["max_change"]):           # one correction: at most max_change (300 UU)
            too_far = "a move of %.6g, more than %g in one correction" % (target - m, float(spec["max_change"]))
        elif abs(target - self.m1a_start) > float(spec["max_total_change"]):
            too_far = "more than %g from the M1A of the start (%.6g)" % (float(spec["max_total_change"]), self.m1a_start)
        if too_far:
            self._move_m1a(ctx, m)
            self._record(ctx, "M1A NOT corrected", "diode %+.1f %%; the position found (%.6g) is %s: M1A left at "
                         "%.6g. Check the beamline" % (100 * change, target, too_far, m),
                         m1a_before=m, m1a_after=m, change_before=change)
            return
        self._move_m1a(ctx, target)
        after = self._diode(ctx)
        left = None if after is None else after / self.m1a_ref - 1.0
        note = {"reference": "", "other side": " (only on the other side of the peak)",
                "maximum": " (the reference is above the maximum: M1A at the top)",
                "closest": " (the reference was not crossed: the closest reading)"}[how]
        self._record(ctx, "M1A correction", "diode %s %+.1f %% from the reference -> M1A %.6g -> %.6g, now %s%s"
                     % (spec["diode"], 100 * change, m, target, "not read" if left is None else "%+.1f %%" % (100 * left),
                        note), m1a_before=m, m1a_after=target, change_before=change, change_after=left, how=how)

    # ---- 2. drift ------------------------------------------------------------------------------------------------
    def _axis_value(self, ctx, axis):
        spec = ctx.config["motors"]["axes"][axis]
        try:
            return float(ctx.gateway.read_attribute(spec["device"], spec.get("read_attribute") or spec["attribute"])["value"])
        except Exception:                               # noqa: BLE001
            return ctx.positions.get(axis)

    def _stage(self, ctx):
        return {a: ctx.positions.get(a) for a in self.spec["drift"]["stage_axes"] if ctx.positions.get(a) is not None}

    def _add_damaged_spot(self, offset_um):
        avoid = float(self.spec["drift"].get("avoid_distance_um", 2.5))
        if not any(math.hypot(offset_um[0] - d[0], offset_um[1] - d[1]) < 0.4 * avoid for d in self.damaged_spots):
            self.damaged_spots.append([round(float(offset_um[0]), 3), round(float(offset_um[1]), 3)])

    def _drift(self, ctx, plan):
        spec = self.spec["drift"]
        if self.base is not None:
            stage = self._stage(ctx)
            moved = [a for a, v in stage.items() if self.base_stage.get(a) is not None and abs(v - self.base_stage[a]) > 1e-6
                     or (self.base_stage.get(a) is None)]
            if moved:
                self.drift_off = "the sample stage moved (%s)" % ", ".join(moved)
                self._plans.clear()
                ctx.say("drift correction: OFF for the rest of the scan: %s since the baseline" % self.drift_off)
                return False
            if time.time() - self.drift_last < float(self.drift.get("check_every_s") or spec["check_every_s"]):
                return False
        self._wait_saved(ctx)
        names = [a.name for a in plan.axes]
        if "hv" in names and self.base_hv is not None and ctx.photon_energy is not None \
                and abs(ctx.photon_energy - self.base_hv) > 0.01:
            ctx.say("drift correction: photon energy back to %.3f eV for the check (the scan sets it again)" % self.base_hv)
            ctx.set_photon_energy(self.base_hv)
            if plan.follow_energy:
                ctx.set_exit_slit_for(self.base_hv)
        centre = [self._axis_value(ctx, a) for a in spec["axes"]]
        slot = self._active_slot(centre)
        self._sync_from_slot()
        if self.drift.get("method") == "lines":
            return self._drift_lines(ctx, plan, centre, slot)
        if self.base is None:
            anchor_ref = self.drift.get("anchor_point") or self.drift.get("point") or slot["ref_point"]
            anchor_off = [float(anchor_ref[k]) - float(slot["ref_point"][k]) for k in range(2)]
            check_centre = [centre[k] + anchor_off[k] for k in range(2)]
        else:
            check_centre = [self.base_centre[k] + (centre[k] - slot["nominal"][k] - slot["target_offset"][k])
                            for k in range(2)]
        image = self._image(ctx, plan, check_centre, return_to=centre)
        self.drift_last = time.time()
        if image is None:
            return True
        if self.base is None:
            self.base, self.base_centre, self.base_stage = image, list(check_centre), self._stage(ctx)
            self.base_hv = self._hv(ctx)
            self.drift_estimate = [0.0, 0.0]
            slot["target_offset"] = [0.0, 0.0]
            slot["damaged_spots"] = []
            slot["hop_count"] = 0
            self._sync_from_slot()
            self._compare_reference(ctx, check_centre, image)
            self._record(ctx, "drift baseline", "small SPEM %d x %d (+-%g um, step %g um, mode %s) around %s = %.4g, "
                         "%s = %.4g" % (image.shape[0], image.shape[1], self.drift["half_width_um"],
                                        self.drift["step_um"], self.drift_mode, spec["axes"][0], check_centre[0],
                                        spec["axes"][1], check_centre[1]),
                         centre=check_centre, beam_effect=self.drift_mode)
            return True
        step = float(self.drift["step_um"])
        spot_r = float(spec.get("spot_radius_um", 1.5))
        use_beam_robust = self.drift_mode in (BEAM_EFFECT_CLEAN, BEAM_EFFECT_DAMAGE)
        sign = -1 if self.drift_mode == BEAM_EFFECT_DAMAGE else (1 if self.drift_mode == BEAM_EFFECT_CLEAN else 0)
        half_w = float(self.drift.get("half_width_um") or 0.0)
        slot_rel_base = [slot["nominal"][k] - self.base_centre[k] for k in range(2)]
        spot_in_base = [slot_rel_base[k] + slot["target_offset"][k] for k in range(2)]
        inside_window = (abs(spot_in_base[0]) <= max(0.0, half_w - step)
                         and abs(spot_in_base[1]) <= max(0.0, half_w - step))
        bmask = imask = None
        if use_beam_robust:
            base_spots = []
            for s_item in self.point_slots:
                rel = [s_item["nominal"][k] - self.base_centre[k] for k in range(2)]
                for d in s_item["damaged_spots"]:
                    base_spots.append([rel[0] + d[0], rel[1] + d[1]])
                base_spots.append([rel[0] + s_item["target_offset"][0], rel[1] + s_item["target_offset"][1]])
            bmask = spot_mask(self.base.shape, step, base_spots, spot_r)
            imask = spot_mask(image.shape, step, [spot_in_base], spot_r) if inside_window else None
        res = register(self.base, image, int(math.ceil(float(spec["max_drift_um"]) / step)) + 1,
                       float(spec["min_overlap"]), base_mask=bmask, image_mask=imask,
                       robust=use_beam_robust, outlier_sign=sign)
        # image(u) = base(u + e): the baseline origin has drifted by -e * step relative to check_centre
        delta_drift = [-res["shift"][k] * step for k in range(2)]
        total = [check_centre[k] - self.base_centre[k] + delta_drift[k] for k in range(2)]
        stay_target = [slot["nominal"][k] + total[k] + slot["target_offset"][k] for k in range(2)]
        moved = math.hypot(stay_target[0] - centre[0], stay_target[1] - centre[1])
        ptag = self._point_tag(slot)
        values = dict(centre_before=centre, score=res["score"], margin=res["margin"],
                      drift_um=[round(v, 3) for v in total], beam_effect=self.drift_mode,
                      target_offset_um=[round(v, 3) for v in slot["target_offset"]],
                      point_label=slot["label"])
        if not reliable(res, spec):
            self._move_centre(ctx, centre)
            self._record(ctx, "drift NOT corrected", "%sthe check image does not match the baseline reliably "
                         "(correlation %.2f, margin %.2f; needed %g, %g): the piezo stays at %.4g, %.4g. Contrast lost, "
                         "beam lost, or the sample changed?" % (ptag, res["score"], res["margin"],
                                                               float(spec["min_correlation"]), float(spec["min_margin"]),
                                                               centre[0], centre[1]), **values)
            return True
        if math.hypot(*total) > float(spec["max_total_um"]):
            self._move_centre(ctx, centre)
            self._record(ctx, "drift NOT corrected", "%sthe drift found (%.2f, %.2f um from the baseline) is more than "
                         "%g um: the piezo stays at %.4g, %.4g. Check the sample" % (
                             ptag, total[0], total[1], float(spec["max_total_um"]), centre[0], centre[1]), **values)
            return True

        # Local beam-effect inspection: inside 2D baseline window -> aligned image; outside -> 1-point spot check
        aligned = align_image(image, self.base.shape, res["shift"])
        if inside_window:
            last_beam_offset = [spot_in_base[k] + res["shift"][k] * step for k in range(2)]
            slot_damaged_in_base = [[slot_rel_base[0] + d[0], slot_rel_base[1] + d[1]] for d in slot["damaged_spots"]]
            excluded = slot_damaged_in_base + [list(spot_in_base), last_beam_offset]
            spot_info = detect_beam_effect(self.base, image, res["shift"], step, spot_in_base, spec,
                                           excluded_spots_um=excluded, aligned=aligned)
            if self.drift_mode == BEAM_EFFECT_DAMAGE and math.hypot(*delta_drift) > 0.5 * spot_r:
                last_info = detect_beam_effect(self.base, image, res["shift"], step, last_beam_offset, spec,
                                               excluded_spots_um=excluded, aligned=aligned)
                if last_info["effect"] == BEAM_EFFECT_DAMAGE:
                    self._add_damaged_spot([last_beam_offset[k] - slot_rel_base[k] for k in range(2)])
        else:
            # Active point is outside the 2D check window (multi-point scan): estimate gain from aligned window + 1-pt check
            bg_info = detect_beam_effect(self.base, image, res["shift"], step, [0.0, 0.0], spec, aligned=aligned)
            gain_bg = float(bg_info["gain"])
            sigma_bg = float(bg_info["sigma_bg"])
            spot_meas = self._acquire_spot(ctx, plan, stay_target)
            if spot_meas is None:
                self._move_centre(ctx, centre)
                ctx.say("drift check: the beam was lost during %sspot check: nothing moved" % ptag)
                self.drift_last = 0.0
                return True
            if not slot["spot_base"]:
                slot["spot_base"] = spot_meas / max(gain_bg, 1e-6)
                self._sync_from_slot()
            exp_val = gain_bg * float(slot["spot_base"])
            rel_c, z_s, eff = 0.0, 0.0, "none"
            if exp_val > 0.0:
                di = spot_meas - exp_val
                rel_c = di / exp_val
                z_s = di / max(sigma_bg, 0.02 * exp_val, 1e-9)
                if rel_c <= -float(spec.get("damage_threshold", 0.15)) and z_s <= -float(spec.get("min_effect_sigma", 2.5)):
                    eff = BEAM_EFFECT_DAMAGE
                elif rel_c >= float(spec.get("clean_threshold", 0.15)) and z_s >= float(spec.get("min_effect_sigma", 2.5)):
                    eff = BEAM_EFFECT_CLEAN
            spot_info = {"valid": True, "effect": eff, "rel_change": rel_c, "z_score": z_s,
                         "gain": gain_bg, "sigma_bg": sigma_bg, "expected": exp_val, "measured": spot_meas}
        values.update(spot_rel_change=round(spot_info["rel_change"], 4), spot_z=round(spot_info["z_score"], 2),
                      spot_effect=spot_info["effect"], bg_gain=round(spot_info["gain"], 4))

        # Mode 1: Beam damage -> avoid damaged point and move to a fresh neighboring point
        if self.drift_mode == BEAM_EFFECT_DAMAGE and spot_info["effect"] == BEAM_EFFECT_DAMAGE:
            self._add_damaged_spot(slot["target_offset"])
            neighbor = None
            if slot["hop_count"] < int(spec.get("max_hops", 20)):
                if inside_window and math.hypot(*slot_rel_base) < 1e-6:
                    neighbor = find_fresh_neighbor(self.base, step, slot["damaged_spots"], spec,
                                                   aligned=aligned, gain=spot_info["gain"])
                elif self.drift.get("_reference") is not None:
                    neighbor = find_fresh_neighbor_ref(self.drift["_reference"], slot["ref_point"],
                                                       slot["damaged_spots"], spec)
            if neighbor is not None:
                old_offset = list(slot["target_offset"])
                slot["target_offset"] = list(neighbor["offset_um"])
                slot["hop_count"] += 1
                self.drift_estimate = list(total)
                hop_target = [slot["nominal"][k] + total[k] + slot["target_offset"][k] for k in range(2)]
                if not inside_window:
                    new_spot = self._acquire_spot(ctx, plan, hop_target)
                    if new_spot is not None and new_spot > 0.0:
                        slot["spot_base"] = new_spot / max(float(spot_info["gain"]), 1e-6)
                self._sync_from_slot()
                self._move_centre(ctx, hop_target)
                self._record(ctx, "beam damage avoidance",
                             "%sbeam damage at spot (%+.1f %%, z=%.1f): avoiding damaged offset (%.2f, %.2f) um -> "
                             "fresh neighbor offset (%.2f, %.2f) um (%.2f um from start); %s %.4g -> %.4g, "
                             "%s %.4g -> %.4g (drift %.2f, %.2f um; correlation %.2f)" % (
                                 ptag, 100.0 * spot_info["rel_change"], spot_info["z_score"],
                                 old_offset[0], old_offset[1], slot["target_offset"][0], slot["target_offset"][1],
                                 neighbor["distance_um"], spec["axes"][0], centre[0], hop_target[0],
                                 spec["axes"][1], centre[1], hop_target[1], total[0], total[1], res["score"]),
                             centre_after=hop_target, hop_count=slot["hop_count"],
                             new_offset_um=list(slot["target_offset"]), damaged_spots=list(slot["damaged_spots"]), **values)
                return True
            # No suitable fresh neighbor: still compensate drift (if above threshold), but warn clearly
            dest = stay_target if moved >= float(spec["correct_above_um"]) else centre
            self._move_centre(ctx, dest)
            if moved >= float(spec["correct_above_um"]):
                self.drift_estimate = list(total)
            self._record(ctx, "beam damage (no fresh neighbor)",
                         "%sbeam damage detected (%+.1f %%, z=%.1f) but no undamaged neighbor found within %g um "
                         "(intensity +-%.0f %%, avoid %g um): piezo at %.4g, %.4g (drift %.2f, %.2f um; correlation %.2f)"
                         % (ptag, 100.0 * spot_info["rel_change"], spot_info["z_score"], float(spec["max_hop_radius_um"]),
                            100.0 * float(spec["intensity_tolerance"]), float(spec["avoid_distance_um"]),
                            dest[0], dest[1], total[0], total[1], res["score"]),
                         centre_after=dest, hop_count=slot["hop_count"], damaged_spots=list(slot["damaged_spots"]), **values)
            return True

        # Mode 2 & Mode 3: Beam clean (keep beam on this cleaned point) or Normal (keep beam on same point)
        clean_note = ""
        if self.drift_mode == BEAM_EFFECT_CLEAN and spot_info["effect"] == BEAM_EFFECT_CLEAN:
            clean_note = " [beam clean %+.1f %% at spot: keeping beam on cleaned point]" % (
                100.0 * spot_info["rel_change"])
        elif self.drift_mode == BEAM_EFFECT_NORMAL and spot_info["effect"] != "none":
            ctx.say("drift check: %slocal intensity change %+.1f %% at spot (%s detected; mode is normal, staying on "
                    "same point)" % (ptag, 100.0 * spot_info["rel_change"], spot_info["effect"].replace("_", " ")))

        if moved < float(spec["correct_above_um"]):
            self._move_centre(ctx, centre)
            ctx.say("drift check: %sshift %.2f um (correlation %.2f): below %g um, the piezo stays%s" % (
                ptag, moved, res["score"], float(spec["correct_above_um"]), clean_note))
            return True
        self._move_centre(ctx, stay_target)
        self.drift_estimate = list(total)
        self._record(ctx, "drift correction", "%ssample moved %.2f um: %s %.4g -> %.4g, %s %.4g -> %.4g (drift since "
                     "the baseline %.2f, %.2f um; correlation %.2f)%s" % (
                         ptag, moved, spec["axes"][0], centre[0], stay_target[0], spec["axes"][1], centre[1], stay_target[1],
                         total[0], total[1], res["score"], clean_note), centre_after=stay_target, **values)
        return True

    def _move_centre(self, ctx, centre):
        axes = self.spec["drift"]["axes"]
        ctx.move(axes[0], centre[0])
        ctx.move(axes[1], centre[1])

    def _image(self, ctx, plan, centre, return_to=None):
        """The small SPEM around `centre` with the reference's analyser settings: z[i][j] (PI X slow, PI Y fast).
        The piezo goes back to `return_to` (default `centre`) after it."""
        spec = self.spec["drift"]
        n = int(round(float(self.drift["half_width_um"]) / float(self.drift["step_um"])))
        step = float(self.drift["step_um"])
        xs = [centre[0] + step * k for k in range(-n, n + 1)]
        ys = [centre[1] + step * k for k in range(-n, n + 1)]
        params = self.drift.get("params") or {}
        region = {"mode": "Fixed", "fix_energy": params.get("fix_energy"), "lens_mode": params.get("lens_mode"),
                  "pass_energy": params.get("pass_energy"), "n_scans": params.get("n_scans") or 1,
                  "step_time_ms": params.get("step_time_ms") or 100.0}
        from .scans import detector_home
        view = getattr(self.manager, "_view", None)
        self.manager._view = "raster"                   # no live frames of the check in the Data viewer
        losses = getattr(self.manager, "_beam_losses", 0)
        try:
            ctx.configure(region, detector_home(ctx.config) or None)
            deflx = params.get("deflx")
            if deflx in (None, "") and "DeflX" in [a.name for a in plan.axes]:
                deflx = 0.0                             # the scan moves DeflX: the checks at one value
            if deflx not in (None, ""):
                ctx.set_deflector_x(float(deflx))
            z = np.zeros((len(xs), len(ys)))
            dwell = float(region["step_time_ms"]) / 1000.0
            for i, x in enumerate(xs):
                ctx.move(spec["axes"][0], x)
                for j, y in enumerate(ys):
                    ctx.move(spec["axes"][1], y)
                    z[i, j] = float(ctx.acquire(dwell_s=dwell, x=x, y=y).get("total") or 0.0)
        finally:
            self.manager._view = view
        self._move_centre(ctx, return_to if return_to is not None else centre)
        if getattr(self.manager, "_beam_losses", 0) != losses or not self.beam_state(ctx)[0]:
            ctx.say("drift check: the beam was lost during the small SPEM: not used, measured again at the next check")
            self.drift_last = 0.0
            return None
        return z

    def _compare_reference(self, ctx, centre, image):
        """The baseline against the reference SPEM around the same piezo position: said in the log only."""
        ref = self.drift.get("_reference")
        if ref is None:
            return
        spec = self.spec["drift"]
        step = float(self.drift["step_um"])
        n = (image.shape[0] - 1) // 2
        xs = [centre[0] + step * k for k in range(-n, n + 1)]
        ys = [centre[1] + step * k for k in range(-n, n + 1)]
        part = ref.sample(xs, ys)
        point = self.drift.get("point") or centre
        away = math.hypot(centre[0] - point[0], centre[1] - point[1])
        if away > max(1.0, step):
            ctx.say("drift correction: WARNING the piezo is at %.4g, %.4g, %.2f um from the point marked on the "
                    "reference (%.4g, %.4g): the baseline is taken where it is" % (centre[0], centre[1], away,
                                                                                    point[0], point[1]))
        if np.isnan(part).any():
            ctx.say("drift correction: the baseline area is partly outside the reference SPEM: not compared")
            return
        res = register(part, image, int(math.ceil(float(spec["max_drift_um"]) / step)) + 1, float(spec["min_overlap"]))
        if reliable(res, spec):
            ctx.say("drift correction: the baseline matches the reference SPEM (correlation %.2f); offset from the "
                    "reference %.2f, %.2f um" % (res["score"], -res["shift"][0] * step, -res["shift"][1] * step))
        else:
            ctx.say("drift correction: WARNING the baseline does NOT match the reference SPEM around the marked "
                    "point (correlation %.2f): check the point, the analyser settings, the contrast" % res["score"])

    def _analyser_region(self, plan):
        params = self.drift.get("params") or {}
        region = {"mode": "Fixed", "fix_energy": params.get("fix_energy"), "lens_mode": params.get("lens_mode"),
                  "pass_energy": params.get("pass_energy"), "n_scans": params.get("n_scans") or 1,
                  "step_time_ms": params.get("step_time_ms") or 100.0}
        deflx = params.get("deflx")
        if deflx in (None, "") and "DeflX" in [a.name for a in plan.axes]:
            deflx = 0.0
        return region, deflx

    def _scan_lines(self, ctx, plan, check_centre, return_to=None, also_spot=None):
        """Measure all user-drawn reference boundary lines around `check_centre` (plus optional single point
        `also_spot`). Returns (profiles_list, spot_val) or (None, None) if beam was lost."""
        spec = self.spec["drift"]
        lines = self.drift.get("lines") or []
        region, deflx = self._analyser_region(plan)
        from .scans import detector_home
        view = getattr(self.manager, "_view", None)
        self.manager._view = "raster"
        losses = getattr(self.manager, "_beam_losses", 0)
        profiles, spot_val = [], None
        try:
            ctx.configure(region, detector_home(ctx.config) or None)
            if deflx not in (None, ""):
                ctx.set_deflector_x(float(deflx))
            dwell = float(region["step_time_ms"]) / 1000.0
            for ln in lines:
                p0 = (check_centre[0] + float(ln["offset0"][0]), check_centre[1] + float(ln["offset0"][1]))
                p1 = (check_centre[0] + float(ln["offset1"][0]), check_centre[1] + float(ln["offset1"][1]))
                xs, ys = line_points(p0, p1, int(ln["n_points"]))
                prof = np.zeros(len(xs), dtype=float)
                for k, (x, y) in enumerate(zip(xs, ys)):
                    ctx.move(spec["axes"][0], float(x))
                    ctx.move(spec["axes"][1], float(y))
                    prof[k] = float(ctx.acquire(dwell_s=dwell, x=float(x), y=float(y)).get("total") or 0.0)
                profiles.append(prof)
            if also_spot is not None:
                ctx.move(spec["axes"][0], float(also_spot[0]))
                ctx.move(spec["axes"][1], float(also_spot[1]))
                spot_val = float(ctx.acquire(dwell_s=dwell, x=float(also_spot[0]), y=float(also_spot[1])).get("total") or 0.0)
        finally:
            self.manager._view = view
        self._move_centre(ctx, return_to if return_to is not None else check_centre)
        if getattr(self.manager, "_beam_losses", 0) != losses or not self.beam_state(ctx)[0]:
            ctx.say("drift check: the beam was lost during boundary-line scan: not used, measured again at next check")
            self.drift_last = 0.0
            return None, None
        return profiles, spot_val

    def _acquire_spot(self, ctx, plan, pos):
        """Measure one single point at `pos` with the reference analyser settings; None if beam lost."""
        spec = self.spec["drift"]
        region, deflx = self._analyser_region(plan)
        from .scans import detector_home
        view = getattr(self.manager, "_view", None)
        self.manager._view = "raster"
        losses = getattr(self.manager, "_beam_losses", 0)
        try:
            ctx.configure(region, detector_home(ctx.config) or None)
            if deflx not in (None, ""):
                ctx.set_deflector_x(float(deflx))
            dwell = float(region["step_time_ms"]) / 1000.0
            ctx.move(spec["axes"][0], float(pos[0]))
            ctx.move(spec["axes"][1], float(pos[1]))
            val = float(ctx.acquire(dwell_s=dwell, x=float(pos[0]), y=float(pos[1])).get("total") or 0.0)
        finally:
            self.manager._view = view
        if getattr(self.manager, "_beam_losses", 0) != losses or not self.beam_state(ctx)[0]:
            return None
        return val

    def _drift_lines(self, ctx, plan, centre, slot=None):
        """Drift correction via arbitrary user-drawn reference boundary lines (e.g. gold pad edges) + 1-point
        local beam-effect check at the active measurement spot (supports up to 3 sample points)."""
        spec = self.spec["drift"]
        lines = self.drift.get("lines") or []
        slot = slot or self._active_slot(centre)
        self._sync_from_slot()
        if self.base is None:
            anchor_ref = self.drift.get("anchor_point") or self.drift.get("point") or slot["ref_point"]
            anchor_off = [float(anchor_ref[k]) - float(slot["ref_point"][k]) for k in range(2)]
            check_centre = [centre[k] + anchor_off[k] for k in range(2)]
        else:
            check_centre = [self.base_centre[k] + (centre[k] - slot["nominal"][k] - slot["target_offset"][k])
                            for k in range(2)]
        profiles, spot_val = self._scan_lines(ctx, plan, check_centre, return_to=centre,
                                              also_spot=centre if self.base is None else None)
        self.drift_last = time.time()
        if profiles is None:
            return True
        if self.base is None:
            self.base = {"lines": profiles, "spot_base": spot_val}
            slot["spot_base"] = float(spot_val or 0.0)
            self.base_centre, self.base_stage = list(check_centre), self._stage(ctx)
            self.base_hv = self._hv(ctx)
            self.drift_estimate = [0.0, 0.0]
            slot["target_offset"] = [0.0, 0.0]
            slot["damaged_spots"] = []
            slot["hop_count"] = 0
            self._sync_from_slot()
            self._record(ctx, "drift baseline", "%d boundary lines (%d points total, mode %s) anchored to %s = %.4g, "
                         "%s = %.4g" % (len(lines), int(self.drift["points"]), self.drift_mode,
                                        spec["axes"][0], check_centre[0], spec["axes"][1], check_centre[1]),
                         centre=check_centre, beam_effect=self.drift_mode, method="lines", n_lines=len(lines))
            return True

        spot_r = float(spec.get("spot_radius_um", 1.5))
        use_beam_mask = self.drift_mode in (BEAM_EFFECT_CLEAN, BEAM_EFFECT_DAMAGE)
        base_spots = []
        for s_item in self.point_slots:
            rel = [s_item["nominal"][k] - self.base_centre[k] for k in range(2)]
            for d in s_item["damaged_spots"]:
                base_spots.append([rel[0] + d[0], rel[1] + d[1]])
            base_spots.append([rel[0] + s_item["target_offset"][0], rel[1] + s_item["target_offset"][1]])
        obs = []
        aligned_b, aligned_c = [], []
        for ln, b_prof, c_prof in zip(lines, self.base["lines"], profiles):
            xs_off, ys_off = line_points(ln["offset0"], ln["offset1"], int(ln["n_points"]))
            lmask = np.ones(len(xs_off), dtype=bool)
            if use_beam_mask and spot_r > 0.0:
                for ox, oy in base_spots:
                    lmask &= ((xs_off - float(ox)) ** 2 + (ys_off - float(oy)) ** 2) > (spot_r * spot_r)
                if int(lmask.sum()) < 5:
                    lmask[:] = True
            max_sh = max(2, int(math.ceil(float(spec["max_drift_um"]) * max(1.0, math.hypot(*ln["a"]))
                                          / float(ln["step_um"]))) + 1)
            r1 = register_1d(b_prof, c_prof, max_sh, float(spec["min_overlap"]), base_mask=lmask, image_mask=lmask)
            obs.append({"a": ln["a"], "d_um": -r1["shift"] * float(ln["step_um"]),
                        "score": r1["score"], "margin": r1["margin"]})
            if reliable(r1, spec):
                idx = np.arange(len(b_prof), dtype=float)
                src = idx - r1["shift"]
                ok_i = (src >= 0.0) & (src <= len(c_prof) - 1.0) & lmask
                if np.any(ok_i):
                    aligned_b.append(b_prof[ok_i])
                    aligned_c.append(np.interp(src[ok_i], np.arange(len(c_prof), dtype=float), c_prof))

        solved = solve_boundary_drift(obs, spec)
        delta_drift = solved["drift_um"]
        total = [check_centre[k] - self.base_centre[k] + delta_drift[k] for k in range(2)]
        stay_target = [slot["nominal"][k] + total[k] + slot["target_offset"][k] for k in range(2)]
        moved = math.hypot(stay_target[0] - centre[0], stay_target[1] - centre[1])
        ptag = self._point_tag(slot)
        values = dict(centre_before=centre, score=solved["score"], margin=solved["margin"],
                      drift_um=[round(v, 3) for v in total], beam_effect=self.drift_mode,
                      target_offset_um=[round(v, 3) for v in slot["target_offset"]],
                      point_label=slot["label"],
                      method="lines", used_lines=solved["used_lines"], cond=round(solved["cond"], 2))
        if not solved["ok"]:
            self.consecutive_misses += 1
            self._move_centre(ctx, centre)
            extra = (" — WARNING: %d consecutive checks failed; boundary may have drifted out of line window or onto "
                     "a different feature" % self.consecutive_misses) if self.consecutive_misses >= 3 else ""
            self._record(ctx, "drift NOT corrected", "%sboundary lines did not give a reliable 2D drift (%s): the piezo "
                         "stays at %.4g, %.4g%s" % (ptag, solved["why"], centre[0], centre[1], extra),
                         consecutive_misses=self.consecutive_misses, **values)
            return True
        if math.hypot(*total) > float(spec["max_total_um"]):
            self.consecutive_misses += 1
            self._move_centre(ctx, centre)
            self._record(ctx, "drift NOT corrected", "%sthe drift found (%.2f, %.2f um from the baseline) is more than "
                         "%g um: the piezo stays at %.4g, %.4g. Check the sample" % (
                             ptag, total[0], total[1], float(spec["max_total_um"]), centre[0], centre[1]),
                         consecutive_misses=self.consecutive_misses, **values)
            return True
        self.consecutive_misses = 0

        # Estimate global beam-flux gain & noise from aligned boundary-line profiles
        gain, sigma_bg = 1.0, 0.0
        if aligned_b:
            xb = np.concatenate(aligned_b)
            yb = np.concatenate(aligned_c)
            pos = xb > 0.05 * max(float(np.max(xb)), 1e-12)
            if np.any(pos):
                g0 = float(np.median(yb[pos] / xb[pos]))
                if math.isfinite(g0) and g0 > 0.0:
                    gain = g0
                for _ in range(2):
                    resid = yb - gain * xb
                    med = float(np.median(resid))
                    sig = max(1.4826 * float(np.median(np.abs(resid - med))), 1e-9)
                    u = np.abs(resid - med) / (3.5 * sig)
                    w = np.where(u < 1.0, (1.0 - u * u) ** 2, 0.0)
                    den = float((w * xb * xb).sum())
                    if den > 0.0 and float(w.sum()) >= 4.0:
                        gn = float((w * xb * yb).sum()) / den
                        if math.isfinite(gn) and gn > 0.0:
                            gain = gn
                res_bg = yb - gain * xb
                sigma_bg = max(1.4826 * float(np.median(np.abs(res_bg - float(np.median(res_bg))))), 1e-9)

        # Single-point spot intensity check at stay_target
        spot_meas = self._acquire_spot(ctx, plan, stay_target)
        if spot_meas is None:
            self._move_centre(ctx, centre)
            ctx.say("drift check: the beam was lost during %sspot check: nothing moved" % ptag)
            self.drift_last = 0.0
            return True
        if not slot["spot_base"]:
            slot["spot_base"] = spot_meas / max(gain, 1e-6)
            self._sync_from_slot()
        exp_val = gain * float(slot["spot_base"])
        rel_change, z_score, spot_effect = 0.0, 0.0, "none"
        if exp_val > 0.0:
            delta_i = spot_meas - exp_val
            rel_change = delta_i / exp_val
            sigma_eff = max(sigma_bg, 0.02 * exp_val, 1e-9)
            z_score = delta_i / sigma_eff
            if rel_change <= -float(spec.get("damage_threshold", 0.15)) and z_score <= -float(spec.get("min_effect_sigma", 2.5)):
                spot_effect = BEAM_EFFECT_DAMAGE
            elif rel_change >= float(spec.get("clean_threshold", 0.15)) and z_score >= float(spec.get("min_effect_sigma", 2.5)):
                spot_effect = BEAM_EFFECT_CLEAN
        values.update(spot_rel_change=round(rel_change, 4), spot_z=round(z_score, 2),
                      spot_effect=spot_effect, bg_gain=round(gain, 4))

        # Mode 1: Beam damage -> avoid damaged spot and hop to nearest fresh neighbor on reference SPEM
        if self.drift_mode == BEAM_EFFECT_DAMAGE and spot_effect == BEAM_EFFECT_DAMAGE:
            self._add_damaged_spot(slot["target_offset"])
            ref = self.drift.get("_reference")
            neighbor = None
            if ref is not None and slot["hop_count"] < int(spec.get("max_hops", 20)):
                neighbor = find_fresh_neighbor_ref(ref, slot["ref_point"], slot["damaged_spots"], spec)
            if neighbor is not None:
                old_offset = list(slot["target_offset"])
                slot["target_offset"] = list(neighbor["offset_um"])
                slot["hop_count"] += 1
                self.drift_estimate = list(total)
                hop_target = [slot["nominal"][k] + total[k] + slot["target_offset"][k] for k in range(2)]
                new_spot = self._acquire_spot(ctx, plan, hop_target)
                if new_spot is not None and new_spot > 0.0:
                    slot["spot_base"] = new_spot / max(gain, 1e-6)
                self._sync_from_slot()
                self._move_centre(ctx, hop_target)
                self._record(ctx, "beam damage avoidance",
                             "%sbeam damage at spot (%+.1f %%, z=%.1f; %d boundary lines): avoiding damaged offset "
                             "(%.2f, %.2f) um -> fresh neighbor offset (%.2f, %.2f) um (%.2f um from start); "
                             "%s %.4g -> %.4g, %s %.4g -> %.4g (drift %.2f, %.2f um; correlation %.2f)" % (
                                 ptag, 100.0 * rel_change, z_score, solved["used_lines"],
                                 old_offset[0], old_offset[1], slot["target_offset"][0], slot["target_offset"][1],
                                 neighbor["distance_um"], spec["axes"][0], centre[0], hop_target[0],
                                 spec["axes"][1], centre[1], hop_target[1], total[0], total[1], solved["score"]),
                             centre_after=hop_target, hop_count=slot["hop_count"],
                             new_offset_um=list(slot["target_offset"]), damaged_spots=list(slot["damaged_spots"]), **values)
                return True
            dest = stay_target if moved >= float(spec["correct_above_um"]) else centre
            self._move_centre(ctx, dest)
            if moved >= float(spec["correct_above_um"]):
                self.drift_estimate = list(total)
            self._record(ctx, "beam damage (no fresh neighbor)",
                         "%sbeam damage detected (%+.1f %%, z=%.1f) but no undamaged neighbor found within %g um "
                         "(intensity +-%.0f %%, avoid %g um): piezo at %.4g, %.4g" % (
                             ptag, 100.0 * rel_change, z_score, float(spec["max_hop_radius_um"]),
                             100.0 * float(spec["intensity_tolerance"]), float(spec["avoid_distance_um"]),
                             dest[0], dest[1]), centre_after=dest, hop_count=slot["hop_count"],
                         damaged_spots=list(slot["damaged_spots"]), **values)
            return True

        clean_note = ""
        if self.drift_mode == BEAM_EFFECT_CLEAN and spot_effect == BEAM_EFFECT_CLEAN:
            clean_note = " [beam clean %+.1f %% at spot: keeping beam on cleaned point]" % (100.0 * rel_change)
        elif self.drift_mode == BEAM_EFFECT_NORMAL and spot_effect != "none":
            ctx.say("drift check: %slocal intensity change %+.1f %% at spot (%s detected; mode is normal, staying on "
                    "same point)" % (ptag, 100.0 * rel_change, spot_effect.replace("_", " ")))

        if moved < float(spec["correct_above_um"]):
            self._move_centre(ctx, centre)
            ctx.say("drift check (%d boundary lines): %sshift %.2f um (correlation %.2f): below %g um, the piezo stays%s"
                    % (solved["used_lines"], ptag, moved, solved["score"], float(spec["correct_above_um"]), clean_note))
            return True
        self._move_centre(ctx, stay_target)
        self.drift_estimate = list(total)
        self._record(ctx, "drift correction", "%ssample moved %.2f um (%d boundary lines): %s %.4g -> %.4g, "
                     "%s %.4g -> %.4g (drift since the baseline %.2f, %.2f um; correlation %.2f)%s" % (
                         ptag, moved, solved["used_lines"], spec["axes"][0], centre[0], stay_target[0],
                         spec["axes"][1], centre[1], stay_target[1], total[0], total[1], solved["score"], clean_note),
                     centre_after=stay_target, **values)
        return True

    def summary(self):
        return [dict(e) for e in self.events]


def drift_settings(ref, point, plan, spec, check_every_s=None, beam_effect=None, sample_points=None):
    """The settings ScanManager.drift_lock keeps (the reference dialog's result)."""
    mode = str(beam_effect or plan.get("beam_effect") or spec.get("beam_effect") or BEAM_EFFECT_NORMAL)
    if mode not in BEAM_EFFECT_MODES:
        mode = BEAM_EFFECT_NORMAL
    method = str(plan.get("method") or "spem")
    max_pts = int(spec.get("max_points", MAX_DRIFT_POINTS))
    raw_pts = sample_points if sample_points else plan.get("sample_points")
    if raw_pts:
        pts, _err = _normalize_sample_points(raw_pts[0], extra_points=raw_pts[1:], max_points=max_pts)
    else:
        pts = [[float(point[0]), float(point[1])]]
    out = {"reference": ref.source, "point": [float(pts[0][0]), float(pts[0][1])],
           "sample_points": pts,
           "method": method,
           "half_width_um": plan.get("half_width_um"),
           "step_um": plan["step_um"], "points": plan["points"], "params": dict(ref.params or {}),
           "check_every_s": float(check_every_s or spec["check_every_s"]), "contrast": plan["contrast"],
           "beam_effect": mode, "_reference": ref}
    if plan.get("anchor_point") is not None:
        out["anchor_point"] = [float(plan["anchor_point"][0]), float(plan["anchor_point"][1])]
        out["anchor_index"] = int(plan.get("anchor_index") or 0)
    if method == "lines":
        out["lines"] = [dict(ln) for ln in (plan.get("lines") or [])]
    for key in ("spot_radius_um", "damage_threshold", "clean_threshold", "avoid_distance_um",
                "max_hop_radius_um", "intensity_tolerance"):
        if spec.get(key) is not None:
            out[key] = float(spec[key])
    return out


def describe(settings, spec):
    """One line for the window: the reference, the point(s), the area/lines, the mode, the time of a check."""
    if not settings:
        return ""
    seconds = check_seconds(settings.get("points") or 0, settings, spec)
    mode = settings.get("beam_effect") or BEAM_EFFECT_NORMAL
    mode_text = {
        BEAM_EFFECT_NORMAL: "normal (stay on point)",
        BEAM_EFFECT_CLEAN: "beam clean (stay on cleaned point)",
        BEAM_EFFECT_DAMAGE: "beam damage (avoid spot >=%g%% drop, step >=%g um)" % (
            round(100.0 * float(settings.get("damage_threshold", spec.get("damage_threshold", 0.15)))),
            float(settings.get("avoid_distance_um", spec.get("avoid_distance_um", 2.5)))),
    }.get(mode, mode)
    dur = "%.0f s" % seconds if seconds < 120 else "%.1f min" % (seconds / 60.0)
    step_s = "%g" % settings["step_um"] if settings.get("step_um") is not None else "?"
    pts = settings.get("sample_points") or [settings["point"]]
    if len(pts) > 1:
        pt_text = "%d points (%s)" % (
            len(pts), ", ".join("P%d %.4g, %.4g" % (i, p[0], p[1]) for i, p in enumerate(pts, 1)))
    else:
        pt_text = "point %.4g, %.4g um" % (pts[0][0], pts[0][1])
    if settings.get("method") == "lines":
        n_lines = len(settings.get("lines") or [])
        return ("reference %s, %s [%s]; checked every %g min: %d boundary lines (%d points, step %s "
                "um), about %s each" % (os.path.basename(settings.get("reference") or "?"), pt_text,
                                        mode_text, settings["check_every_s"] / 60.0,
                                        n_lines, int(settings.get("points") or 0), step_s, dur))
    hw_s = "%g" % settings["half_width_um"] if settings.get("half_width_um") is not None else "?"
    return ("reference %s, %s [%s]; checked every %g min: %d x %d points (+-%s um, step %s um), about "
            "%s each" % (os.path.basename(settings.get("reference") or "?"), pt_text,
                         mode_text, settings["check_every_s"] / 60.0, int(round(math.sqrt(settings["points"]))),
                         int(round(math.sqrt(settings["points"]))), hw_s, step_s, dur))
