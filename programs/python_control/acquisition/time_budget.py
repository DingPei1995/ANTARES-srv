# -*- coding: utf-8 -*-
"""
Set a scan by the time it may take (owner, 2026-12-16: "the user often knows only how long the scan may last").

    total = measuring time (step time x Nb scans at every point, per region) + points x the time per point beyond it

The time per point beyond the measuring time (moves of DeflX / the piezo, reading the image, saving) is the median of
the records of the same scan and mode (scan_timing.py; 3 finished runs at least), else time_budget.overhead_s.
fit() scales ONE thing until the total meets the time asked, never the step time (owner 2026-12-16: the analyser's
Frames, e.g. 100 ms, stays as the user set it):
    n_scans   the number of frames (Nb scans = NoScans: the repeats of one step time; a cut lasts Frames x NoScans
              ms, ACQUISITION_MODES.md), whole, at least 1, every region by the same factor;
    points    a SPEM only: the steps of both axes alike, their ranges kept.
Map/Cut: the DeflX range and step are the user's (the window asks for them first), never changed here.

ONLY Map/Cut and the SPEM (owner 2026-12-16: Focus and the Motor scans are the staff's, no estimate; a photon-energy
scan has no reliable time - HU60's grating does not turn linearly, HU256 neither). Open where the estimate is
accurate (time_budget.open: Map/Cut, the PI SPEM "spem:fine"); the rough SPEM ("spem:rough") waits for S-T, which goes
DISABLE during long scans: it is opened once scan_timing.py's records and tools/test_motor_disable.sh tell how long.
"""
import copy
import math

SCANS = ("map_cut", "spem")                             # Map/Cut: time budget; SPEM: live estimated time
DEFAULTS = {"open": ["map_cut"],
            "overhead_s": {"map_cut": 0.3, "spem:fine": 0.25, "spem:rough": 0.4, "default": 0.3},
            "rough_line_s": 25.0}                       # S-T move + DISABLE wait per line (srv12 2026-12-18)
ADJUST = (("n_scans", "Nb scans"), ("points", "Points"))
ADJUST_HELP = {"n_scans": "the number of frames (Nb scans); the step time stays as it is",
               "points": "the number of points (the steps of both axes); the ranges stay"}


def adjust_choices(scan_id):
    """What the time budget may change for this scan: Map/Cut only the number of frames (its DeflX range and step are
    asked to the user); a SPEM also the number of points."""
    return [a for a in ADJUST if a[0] == "n_scans" or scan_id == "spem"]


def config_of(config):
    own = {k: v for k, v in ((config or {}).get("time_budget") or {}).items() if not k.startswith("_")}
    out = dict(DEFAULTS, **own)
    out["overhead_s"] = dict(DEFAULTS["overhead_s"], **(own.get("overhead_s") or {}))
    return out


def key_of(scan_id, params):
    """'spem:fine' / 'spem:rough' for a SPEM (the two image types), else the scan id."""
    return "%s:%s" % (scan_id, params.get("mode")) if scan_id == "spem" and params.get("mode") else scan_id


def is_open(config, scan_id, params=None):
    return scan_id in SCANS and key_of(scan_id, params or {}) in config_of(config)["open"]


def overhead(config, scan_id, params, records=()):
    """(seconds per point beyond the measuring time, where it comes from)."""
    from . import scan_timing
    learned = scan_timing.overhead_per_point(records, scan_id, params.get("mode") if scan_id == "spem" else None)
    if learned is not None:
        n = sum(1 for r in records if r.get("scan") == scan_id and r.get("state") == "finished"
                and (scan_id != "spem" or r.get("mode") == params.get("mode")))
        return max(0.0, learned), "learned from %d scan(s)" % n
    spec = config_of(config)["overhead_s"]
    return float(spec.get(key_of(scan_id, params), spec.get(scan_id, spec["default"]))), "default"


def rough_line_overhead(config, records=(), minimum=3):
    """(seconds per S-T line including DISABLE waits, source) for a rough SPEM."""
    values = []
    for r in records:
        if r.get("scan") == "spem" and r.get("mode") == "rough" and r.get("state") == "finished":
            st = (r.get("rough") or {}).get("S-T") or {}
            moves = int(st.get("moves") or 0)
            if moves > 0:
                values.append((float(st.get("seconds") or 0.0) + float(r.get("disable_wait_s") or 0.0)) / moves)
    if len(values) >= minimum:
        values.sort()
        return max(0.0, values[len(values) // 2]), "learned from %d scan(s)" % len(values)
    return float(config_of(config).get("rough_line_s", DEFAULTS["rough_line_s"])), "measured on srv12"


def estimate(scan, params, config, records=()):
    """{"points", "measure_s", "overhead_s", "per_point_s", "total_s", "source"} of the cleaned params.
    For a rough SPEM, includes S-T line moves + DISABLE waits (lines x rough_line_s) plus S-Z point moves."""
    points = int(scan.count(params))
    measure = float(scan.acquisition_seconds(params, config) or 0.0)
    if scan.id == "spem" and params.get("mode") == "rough":
        from .scans import frange
        lines = len(frange(params["x_from"], params["x_to"], params["x_step"]))
        line_s, source = rough_line_overhead(config, records)
        point_s = float(config_of(config)["overhead_s"].get("spem:rough", DEFAULTS["overhead_s"]["spem:rough"]))
        line_total = lines * line_s
        point_total = points * point_s
        motor_total = line_total + point_total
        return {"points": points, "lines": lines, "measure_s": measure,
                "line_s": line_s, "line_total_s": line_total,
                "point_s": point_s, "point_total_s": point_total,
                "per_point_s": motor_total / max(1, points), "overhead_s": motor_total,
                "total_s": measure + motor_total, "source": source}
    per, source = overhead(config, scan.id, params, records)
    return {"points": points, "measure_s": measure, "per_point_s": per, "overhead_s": per * points,
            "total_s": measure + per * points, "source": source}


def _regions(params):
    return [r for r in params.get("regions") or [] if r.get("enabled")]


def _mutate(scan_id, params, adjust, f, config):
    """A copy of params with `adjust` scaled by f (f > 1: a longer scan)."""
    out = copy.deepcopy(params)
    holders = _regions(out) if scan_id == "map_cut" else [out]
    if adjust == "n_scans":
        for h in holders:
            h["n_scans"] = int(max(1, round(float(h.get("n_scans") or 1) * f)))
    elif adjust == "points" and scan_id == "spem":
        for key in ("x_step", "y_step"):
            if out.get(key):
                out[key] = float(out[key]) / math.sqrt(f)
    return out


def _nice(value):
    """A step as the form shows it: 3 significant digits."""
    return float("%.3g" % value)


def fit(scan, params, config, target_s, adjust, records=()):
    """The parameters that make the scan last about target_s: (changed params, estimate, note). The total grows with
    f, by steps (whole ms, whole scans, whole points): the f giving the total closest to the target is kept."""
    def total(f):
        try:
            return estimate(scan, _mutate(scan.id, params, adjust, f, config), config, records)["total_s"]
        except Exception:                               # noqa: BLE001 (a step too small: no estimate)
            return float("inf")
    low, high = math.log(1e-3), math.log(1e3)
    for _ in range(60):                                 # bisection on log f
        mid = (low + high) / 2.0
        if total(math.exp(mid)) < target_s:
            low = mid
        else:
            high = mid
    f = min((math.exp(low), math.exp(high)), key=lambda v: abs(total(v) - target_s))
    changed = _mutate(scan.id, params, adjust, f, config)
    if adjust == "points":                              # the steps rounded as the form shows them
        for key in ("x_step", "y_step"):
            if changed.get(key):
                changed[key] = _nice(changed[key])
    result = estimate(scan, changed, config, records)
    note = ""
    holders = _regions(changed) if scan.id == "map_cut" else [changed]
    if adjust == "n_scans" and result["total_s"] > 1.1 * target_s and all(int(h.get("n_scans") or 1) <= 1
                                                                          for h in holders):
        note = ("even 1 frame per point lasts longer than this: fewer points, or a shorter step time (yours to "
                "change), are needed")
    elif result["overhead_s"] > result["measure_s"]:
        note = "more time goes to the moves and the readout than to measuring: fewer points measure better"
    if abs(result["total_s"] - target_s) > 0.1 * target_s and not note:
        note = "the closest whole values give %s" % hms(result["total_s"])
    return changed, result, note


def parse_duration(text):
    """'2:30' (h:mm), '1.5h', '90min', '90' (minutes), '45s' -> seconds; ValueError."""
    text = str(text or "").strip().lower().replace(" ", "")
    if not text:
        raise ValueError("no time given")
    if ":" in text:
        parts = text.split(":")
        if len(parts) == 2:
            return float(parts[0]) * 3600 + float(parts[1]) * 60
        if len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        raise ValueError("h:mm or h:mm:ss")
    for unit, scale in (("min", 60.0), ("h", 3600.0), ("s", 1.0), ("m", 60.0)):
        if text.endswith(unit):
            return float(text[:-len(unit)]) * scale
    return float(text) * 60.0


def hms(seconds):
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return "%d h %02d min" % (h, m) if h else ("%d min %02d s" % (m, s) if m else "%d s" % s)
