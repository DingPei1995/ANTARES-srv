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
    "drift": {"offered": False, "axes": ["PI X", "PI Y"], "check_every_s": 600.0, "max_drift_um": 10.0, "min_half_width_um": 3.0,
              "max_half_width_um": 25.0, "max_step_um": 2.0, "accuracy_um": 0.5, "min_correlation": 0.6,
              "min_margin": 0.05, "min_overlap": 0.4, "correct_above_um": 0.3, "max_total_um": 30.0,
              "noise_fraction": 0.05, "point_overhead_s": 0.15,
              "stage_axes": ["S-T", "S-N", "S-Z", "S-Rn", "S-Rz", "PI Z"], "verified": False},
}

M1A_TITLE = "Keep the beam intensity constant (M1A correction from the photodiode)"
DRIFT_TITLE = "Keep the beam on the same sample point (drift correction with a reference SPEM)"
# the check boxes (owner 2026-12-16: short names; the titles above in the scan log and the tooltips)
M1A_LABEL = "Keep intensity (M1A)"
DRIFT_LABEL = "Keep sample point (drift)"


def config_of(config):
    """The "position_lock" section of config/acquisition.json with its defaults."""
    own = {k: v for k, v in ((config or {}).get("position_lock") or {}).items() if not k.startswith("_")}
    out = dict(DEFAULTS, **{k: v for k, v in own.items() if k not in ("m1a", "drift")})
    for part in ("m1a", "drift"):
        out[part] = dict(DEFAULTS[part], **{k: v for k, v in (own.get(part) or {}).items() if not k.startswith("_")})
    return out


def drift_offered(config):
    """Whether the drift correction is offered at all (position_lock.drift.offered). Hidden since 2026-12-17
    (owner): too many cases not covered yet, e.g. beam damage that changes the SPEM itself, so a comparison with
    the reference may "find" a drift that is not one. Hidden: no box, no question, and the scans never use it."""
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


def register(base, image, max_shift, min_overlap=0.4):
    """The shift e (pixels, [axis 0, axis 1], sub-pixel) for which image(u) = base(u + e), by the normalised
    cross-correlation over the overlap of the two (zero mean, so the brightness does not matter), searched over
    |e| <= max_shift pixels. Returns {"shift": [e0, e1], "score": the correlation at the peak (-1..1), "margin": the
    peak minus the highest OTHER local peak (1 when none), "overlap": the fraction of the image used}."""
    base, image = np.asarray(base, dtype=float), np.asarray(image, dtype=float)
    n0, n1 = image.shape
    m = int(max(1, max_shift))
    size = 2 * m + 1
    scores = np.full((size, size), -1.0)
    for i, e0 in enumerate(range(-m, m + 1)):
        for j, e1 in enumerate(range(-m, m + 1)):
            # image[u] with base[u + e]: u from max(0, -e) to min(n, n_base - e)
            u0, u1 = max(0, -e0), min(n0, base.shape[0] - e0)
            v0, v1 = max(0, -e1), min(n1, base.shape[1] - e1)
            if u1 - u0 < 2 or v1 - v0 < 2 or (u1 - u0) * (v1 - v0) < min_overlap * n0 * n1:
                continue
            scores[i, j] = _ncc(image[u0:u1, v0:v1], base[u0 + e0:u1 + e0, v0 + e1:v1 + e1])
    i, j = np.unravel_index(int(np.argmax(scores)), scores.shape)
    best = float(scores[i, j])

    def parabola(lo, mid, hi):
        den = lo - 2 * mid + hi
        return 0.0 if den >= 0 else max(-0.5, min(0.5, 0.5 * (lo - hi) / den))
    d0 = parabola(scores[i - 1, j], best, scores[i + 1, j]) if 0 < i < size - 1 and scores[i - 1, j] > -1 \
        and scores[i + 1, j] > -1 else 0.0
    d1 = parabola(scores[i, j - 1], best, scores[i, j + 1]) if 0 < j < size - 1 and scores[i, j - 1] > -1 \
        and scores[i, j + 1] > -1 else 0.0
    second = -1.0                                       # the highest other local peak, 2 pixels or more away
    for a in range(1, size - 1):
        for b in range(1, size - 1):
            if max(abs(a - i), abs(b - j)) < 2 or scores[a, b] <= -1:
                continue
            if scores[a, b] >= scores[a - 1:a + 2, b - 1:b + 2].max():
                second = max(second, float(scores[a, b]))
    e0, e1 = i - m + d0, j - m + d1
    u = (n0 - abs(int(round(e0)))) * (n1 - abs(int(round(e1)))) / float(n0 * n1)
    return {"shift": [float(e0), float(e1)], "score": best, "margin": 1.0 if second <= -1 else best - second,
            "overlap": u}


def reliable(result, spec):
    return result["score"] >= float(spec["min_correlation"]) and result["margin"] >= float(spec["min_margin"])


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


def plan_region(ref, point, spec, half_width_um=None, step_um=None):
    """How small the checked area (half width, um) and how coarse its step (um) may be around `point` (PI X, PI Y)
    while a drift up to max_drift_um is still found within accuracy_um, tested on the reference itself: the area is
    cut out of the reference around the point (the baseline) and again around the point moved by test drifts (the
    check), with noise; every test drift must be found, reliably. The candidates are tried from the fewest points up:
    the first that passes is the shortest check. half_width_um / step_um given: only that one is tested.
    Returns {"ok", "half_width_um", "step_um", "points", "contrast", "seconds", "why", "tests"}."""
    s = ref.step
    d_max = float(spec["max_drift_um"])
    ia, ib = ref.index_of(point[0], point[1])
    rng = np.random.RandomState(1)
    noise = float(spec["noise_fraction"])
    sigma = pixel_noise(ref.z)                          # every measurement has its own noise of this size
    out = {"ok": False, "half_width_um": None, "step_um": None, "points": None, "contrast": None, "seconds": None,
           "why": "", "tests": 0}
    if step_um:
        ks = [max(1, int(round(float(step_um) / s)))]
    else:
        ks = [k for k in range(1, 9) if s * k <= float(spec["max_step_um"]) + 1e-9] or [1]
    candidates = []
    for k in ks:
        step = s * k
        if half_width_um:
            widths = [max(2, int(round(float(half_width_um) / step)))]
        else:
            lo = max(2, int(math.ceil(float(spec["min_half_width_um"]) / step - 1e-9)))
            hi = int(math.floor(float(spec["max_half_width_um"]) / step + 1e-9))
            widths = list(range(lo, hi + 1))
        for n in widths:
            candidates.append(((2 * n + 1) ** 2, -k, k, n))
    candidates.sort()
    shift_px = int(round(d_max / s))
    tests = [(shift_px, 0), (-shift_px, 0), (0, shift_px), (0, -shift_px),
             (int(round(0.7 * shift_px)), int(round(0.7 * shift_px))),
             (-int(round(0.5 * shift_px)) - 1, int(round(0.3 * shift_px)) + 1), (1, -1)]
    biggest = None
    for _cost, _neg, k, n in candidates:
        reach = n * k + shift_px
        if ia - reach < 0 or ib - reach < 0 or ia + reach >= ref.z.shape[0] or ib + reach >= ref.z.shape[1]:
            continue                                    # the reference does not cover the area plus the drift
        biggest = biggest or (n, k)
        idx = np.arange(-n, n + 1) * k
        base = ref.z[np.ix_(ia + idx, ib + idx)]
        level = max(float(np.std(base)), 1e-12)
        scatter = math.hypot(noise * level, sigma)
        ok = True
        for d0, d1 in tests:
            if not (d0 or d1):
                continue
            image = ref.z[np.ix_(ia + d0 + idx, ib + d1 + idx)]
            image = image + rng.normal(0.0, scatter, image.shape)
            base_n = base + rng.normal(0.0, scatter, base.shape)
            res = register(base_n, image, int(math.ceil(d_max / (s * k))) + 1, float(spec["min_overlap"]))
            out["tests"] += 1
            # image(u) = base(u + e), e = the test drift in check pixels
            err = math.hypot((res["shift"][0] - d0 / float(k)) * s * k, (res["shift"][1] - d1 / float(k)) * s * k)
            if err > float(spec["accuracy_um"]) or not reliable(res, spec):
                ok = False
                break
        if ok:
            step = s * k
            points = (2 * n + 1) ** 2
            out.update(ok=True, half_width_um=n * step, step_um=step, points=points, contrast=contrast(base),
                       why="")
            return out
    if biggest is None:
        out["why"] = ("the reference SPEM does not cover the area around the marked point plus the drift (%g um): "
                      "mark a point further from the edge, or measure a larger SPEM" % d_max)
    else:
        n, k = biggest
        idx = np.arange(-n, n + 1) * k
        out["contrast"] = contrast(ref.z[np.ix_(ia + idx, ib + idx)])
        out["why"] = ("not enough contrast around the marked point: a drift of %g um is not found reliably even with "
                      "the largest area (+-%g um). Choose a SPEM with clear features (an edge, a flake, a "
                      "particle) near the point, or mark another point" % (d_max, float(spec["max_half_width_um"])))
    return out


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
        if self.drift and self.drift.get("max_drift_um"):     # set in the reference dialog
            self.spec["drift"]["max_drift_um"] = float(self.drift["max_drift_um"])
        self.events = []                                # the corrections (and checks), in order
        self._plans = {}                                # id(plan) -> (m1a usable, drift usable)
        # M1A
        self.m1a_ref = self.m1a_slope = self.m1a_start = self.m1a_hv = None
        self.m1a_last = 0.0
        # drift
        self.base = self.base_centre = self.base_stage = self.base_hv = None
        self.drift_last = 0.0
        self.drift_off = None                           # why the drift correction stopped (the sample stage moved)
        self.pending_note = None                        # the text put into the next point's record
        self.no_beam = None                             # why there is no beam now (said once), or None
        self.beam_back_at = None                        # when the beam came back (M1A: a quiet time after it)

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
        self._plans[key] = (m1a, drift)
        return m1a, drift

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
        image = self._image(ctx, plan, centre)
        self.drift_last = time.time()
        if image is None:
            return True
        if self.base is None:
            self.base, self.base_centre, self.base_stage = image, centre, self._stage(ctx)
            self.base_hv = self._hv(ctx)
            self._compare_reference(ctx, centre, image)
            self._record(ctx, "drift baseline", "small SPEM %d x %d (+-%g um, step %g um) around %s = %.4g, %s = %.4g"
                         % (image.shape[0], image.shape[1], self.drift["half_width_um"], self.drift["step_um"],
                            spec["axes"][0], centre[0], spec["axes"][1], centre[1]), centre=centre)
            return True
        step = float(self.drift["step_um"])
        res = register(self.base, image, int(math.ceil(float(spec["max_drift_um"]) / step)) + 1,
                       float(spec["min_overlap"]))
        # image(u) = base(u + e): the feature of the baseline is now at centre - e * step; it is followed there
        target = [centre[k] - res["shift"][k] * step for k in range(2)]
        total = [target[k] - self.base_centre[k] for k in range(2)]
        moved = math.hypot(target[0] - centre[0], target[1] - centre[1])
        values = dict(centre_before=centre, score=res["score"], margin=res["margin"],
                      drift_um=[round(v, 3) for v in total])
        if not reliable(res, spec):
            self._move_centre(ctx, centre)
            self._record(ctx, "drift NOT corrected", "the check image does not match the baseline reliably "
                         "(correlation %.2f, margin %.2f; needed %g, %g): the piezo stays at %.4g, %.4g. Contrast lost, "
                         "beam lost, or the sample changed?" % (res["score"], res["margin"],
                                                               float(spec["min_correlation"]), float(spec["min_margin"]),
                                                               centre[0], centre[1]), **values)
            return True
        if math.hypot(*total) > float(spec["max_total_um"]):
            self._move_centre(ctx, centre)
            self._record(ctx, "drift NOT corrected", "the drift found (%.2f, %.2f um from the baseline) is more than "
                         "%g um: the piezo stays at %.4g, %.4g. Check the sample" % (
                             total[0], total[1], float(spec["max_total_um"]), centre[0], centre[1]), **values)
            return True
        if moved < float(spec["correct_above_um"]):
            self._move_centre(ctx, centre)
            ctx.say("drift check: shift %.2f um (correlation %.2f): below %g um, the piezo stays" % (
                moved, res["score"], float(spec["correct_above_um"])))
            return True
        self._move_centre(ctx, target)
        self._record(ctx, "drift correction", "sample moved %.2f um: %s %.4g -> %.4g, %s %.4g -> %.4g (drift since "
                     "the baseline %.2f, %.2f um; correlation %.2f)" % (
                         moved, spec["axes"][0], centre[0], target[0], spec["axes"][1], centre[1], target[1],
                         total[0], total[1], res["score"]), centre_after=target, **values)
        return True

    def _move_centre(self, ctx, centre):
        axes = self.spec["drift"]["axes"]
        ctx.move(axes[0], centre[0])
        ctx.move(axes[1], centre[1])

    def _image(self, ctx, plan, centre):
        """The small SPEM around `centre` with the reference's analyser settings: z[i][j] (PI X slow, PI Y fast).
        The piezo goes back to the centre after it."""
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
        self._move_centre(ctx, centre)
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

    def summary(self):
        return [dict(e) for e in self.events]


def drift_settings(ref, point, plan, spec, check_every_s=None):
    """The settings ScanManager.drift_lock keeps (the reference dialog's result)."""
    return {"reference": ref.source, "point": [float(point[0]), float(point[1])], "half_width_um": plan["half_width_um"],
            "step_um": plan["step_um"], "points": plan["points"], "params": dict(ref.params or {}),
            "check_every_s": float(check_every_s or spec["check_every_s"]), "contrast": plan["contrast"],
            "_reference": ref}


def describe(settings, spec):
    """One line for the window: the reference, the point, the area, the time of a check."""
    if not settings:
        return ""
    seconds = check_seconds(settings["points"], settings, spec)
    return ("reference %s, point %.4g, %.4g um; checked every %g min: %d x %d points (+-%g um, step %g um), about "
            "%s each" % (os.path.basename(settings.get("reference") or "?"), settings["point"][0], settings["point"][1],
                         settings["check_every_s"] / 60.0, int(round(math.sqrt(settings["points"]))),
                         int(round(math.sqrt(settings["points"]))), settings["half_width_um"], settings["step_um"],
                         "%.0f s" % seconds if seconds < 120 else "%.1f min" % (seconds / 60.0)))
