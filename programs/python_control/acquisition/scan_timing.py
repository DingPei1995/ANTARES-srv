# -*- coding: utf-8 -*-
"""
How long scans really take (owner, 2026-12-16): one record per real step of the scans with a time budget (Map/Cut,
the SPEM: scan_timing.scans), to learn a conversion from what a scan asks for to the time it takes - above all the
rough SPEM, whose S-T goes DISABLE during long scans (tools/test_motor_disable.sh). The time budget (time_budget.py) is open only where the estimate is already
accurate (Map/Cut, the PI SPEM: measuring time + a small time per point); scans that move the rough motors wait for
them (moves, DISABLE after a move), so their conversion is learned from these records first and opened later.

Only real scans on the beamline's Tango backend are recorded (not a dry run, the simulation, the twin or a test's fake
backend; a test names its own file with ANTARES_SCAN_TIMING_FILE). Each record (a JSON line in
scan_timing.file, default ~/.antares_supervision/scan_timing.jsonl: the home folder is
shared by srv11 and srv12, so both add to it) holds:

    scan, mode, title           the scan step (mode: SPEM rough / fine, the Focus optic...)
    file                        the NeXus file
    started                     the start time IN THE FILE NAME (<prefix>_YYYY-MM-DD_HH-MM-SS.nxs or
                                YYYYMMDD_HHMMSS_<scan>.nxs)
    ended                       when the file was closed with its final state (every point written)
    wall_s                      ended - started: the real running time
    points, state               the points recorded, finished / stopped / failed
    measure_s                   the pure scan time asked of the analyser: step time x Nb scans at every point (x the
                                energy steps |High - Low| / Step + 1 in Swept: time of a sweep = steps x dwell,
                                generic.region_seconds)
    swept_measure_s             the part of measure_s in Swept: analyser_s against it tells whether the MBS sweep is
                                longer (its TotSteps may add the energy width of the detector)
    analyser_s                  what the analyser really took (from Start to its end), image reads apart
    rough                       {axis: {"moves", "distance", "seconds"}} for every axis but the analyser's and the
                                piezo's (S-T, S-N, S-Z, S-Rn, S-Rz, ZP S, CAP S, hv...): how far it moved and how long
                                the moves took
    fast                        the same for DeflX, PI X / PI Y / PI Z
    disable_wait_s, off_wait_s  the time waited for axes in DISABLE (cooling after a move) / switched ON from OFF
    rough_scan                  true when a rough axis moved during the step

fit(records) finds, by least squares, wall_s = a x measure_s + b x points + sum c_axis x distance_axis +
d x disable_wait_s (+ e): the conversion; report() prints it with how well it predicts. Open the budget for more scans
(time_budget.open in config/acquisition.json) once it predicts well (python -m acquisition.scan_timing).
"""
import json
import math
import os
import re
import time

FAST_AXES = ("DeflX", "PI X", "PI Y", "PI Z")


def path_of(config):
    """The record file: $ANTARES_SCAN_TIMING_FILE (tests), else scan_timing.file, else the default."""
    spec = (config or {}).get("scan_timing") or {}
    return os.path.expanduser(os.environ.get("ANTARES_SCAN_TIMING_FILE") or spec.get("file")
                              or "~/.antares_supervision/scan_timing.jsonl")


def scans_of(config):
    """The scans recorded: those of the time budget (owner 2026-12-16: Map/Cut and the SPEM; Focus, the Motor scans
    and the photon-energy scans have no time estimate)."""
    return tuple(((config or {}).get("scan_timing") or {}).get("scans") or ("map_cut", "spem"))


def enabled(config):
    return bool(((config or {}).get("scan_timing") or {}).get("enabled", True))


def start_from_name(path):
    """The start time written in the NeXus file name, as 'YYYY-MM-DD HH:MM:SS', and as seconds; (None, None)."""
    stem = os.path.splitext(os.path.basename(path or ""))[0]
    for pattern, form in ((r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", "%Y-%m-%d_%H-%M-%S"),
                          (r"(\d{8}_\d{6})", "%Y%m%d_%H%M%S")):
        match = re.search(pattern, stem)
        if match:
            try:
                parsed = time.strptime(match.group(1), form)
            except ValueError:
                continue
            return time.strftime("%Y-%m-%d %H:%M:%S", parsed), time.mktime(parsed)
    return None, None


class Counter(object):
    """What the scan context counts during one step: the moves of each axis and the waits."""

    def __init__(self):
        self.axes = {}
        self.disable_wait_s = 0.0
        self.off_wait_s = 0.0
        self.measure_s = 0.0                            # step time x Nb scans of every analyser point
        self.swept_measure_s = 0.0                      # the part of it in Swept (x the energy steps)

    def moved(self, axis, before, value, seconds):
        item = self.axes.setdefault(axis, {"moves": 0, "distance": 0.0, "seconds": 0.0})
        item["moves"] += 1
        if before is not None and value is not None:
            item["distance"] += abs(float(value) - float(before))
        item["seconds"] += max(0.0, float(seconds))


def real_beamline(gateway):
    """True only when the gateway talks to the real Tango backend (also behind the direct mode's router): never the
    simulation, the twin, or a test's fake Tango backend (whatever its name: some tests call theirs "tango")."""
    backend = getattr(gateway, "backend", None)
    backend = getattr(backend, "main", backend)
    return type(backend).__name__ == "TangoBackend" and type(backend).__module__.endswith("backend_tango")


def record(ctx, scan, params, state, nexus_path):
    """One record for the step that just ended (ScanContext.end_scan, after the NeXus file is closed)."""
    if not enabled(ctx.config) or not nexus_path or scan.id not in scans_of(ctx.config):
        return None
    if not real_beamline(ctx.gateway) and not os.environ.get("ANTARES_SCAN_TIMING_FILE"):
        return None                                     # simulated / test times would spoil the conversion
    started, t0 = start_from_name(nexus_path)
    ended = time.time()
    counter = getattr(ctx, "counter", None) or Counter()
    rough = {a: v for a, v in counter.axes.items() if a not in FAST_AXES}
    fast = {a: v for a, v in counter.axes.items() if a in FAST_AXES}
    timing = ctx.timing
    out = {"scan": scan.id, "title": scan.title, "mode": params.get("mode") or params.get("optic") or "",
           "file": os.path.basename(nexus_path), "started": started,
           "ended": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ended)),
           "wall_s": round(ended - t0, 1) if t0 is not None else None,
           "points": int(ctx.step_points), "state": state,
           "measure_s": round(float(counter.measure_s or timing.expected), 3),
           "swept_measure_s": round(float(counter.swept_measure_s), 3), "analyser_s": round(float(timing.sums.get("analyser", 0.0)), 3),
           "moves_s": round(float(timing.sums.get("moves", 0.0)), 3),
           "rough": {a: {k: round(v, 4) for k, v in d.items()} for a, d in rough.items()},
           "fast": {a: {k: round(v, 4) for k, v in d.items()} for a, d in fast.items()},
           "disable_wait_s": round(counter.disable_wait_s, 2), "off_wait_s": round(counter.off_wait_s, 2),
           "rough_scan": any(d["distance"] > 0 for d in rough.values()),
           "setup": getattr(ctx.manager, "setup", ""), "backend": ctx.gateway.backend.name,
           "host": os.environ.get("HOSTNAME") or ""}
    path = path_of(ctx.config)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(out) + "\n")
    except OSError as exc:
        ctx.say("scan timing not recorded (%s)" % exc)
        return None
    return out


def load(config=None, path=None):
    """Every record of the file (bad lines skipped)."""
    out = []
    try:
        with open(path or path_of(config), "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def overhead_per_point(records, scan_id, mode=None, minimum=3):
    """The median of (wall - measuring time) / points of the finished records of this scan (and mode), or None
    when there are fewer than `minimum` of them."""
    values = sorted((r["wall_s"] - r["measure_s"]) / r["points"] for r in records
                    if r.get("scan") == scan_id and (mode is None or r.get("mode") == mode)
                    and r.get("state") == "finished" and r.get("wall_s") and r.get("points"))
    if len(values) < minimum:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0


def features(record_, axes):
    row = [float(record_.get("measure_s") or 0.0), float(record_.get("points") or 0.0)]
    rough = record_.get("rough") or {}
    row += [float((rough.get(a) or {}).get("distance") or 0.0) for a in axes]
    row += [float(record_.get("disable_wait_s") or 0.0) + float(record_.get("off_wait_s") or 0.0), 1.0]
    return row


def fit(records, scan_id=None):
    """wall_s = a measure_s + b points + sum c_axis distance_axis + d (disable + off waits) + e, by least squares
    over the finished records (of one scan, or all). Returns {"names", "coef", "n", "rms_s", "rel"} or None (too
    few records: at least as many as the terms + 2)."""
    try:
        import numpy as np
    except ImportError:
        return None
    rows = [r for r in records if r.get("state") == "finished" and r.get("wall_s") and
            (scan_id is None or r.get("scan") == scan_id)]
    axes = sorted({a for r in rows for a, d in (r.get("rough") or {}).items() if d.get("distance")})
    names = ["per s of measuring", "per point"] + ["per unit of %s" % a for a in axes] + ["per s of DISABLE / OFF",
                                                                                       "per step"]
    if len(rows) < len(names) + 2:
        return None
    a = np.array([features(r, axes) for r in rows])
    y = np.array([float(r["wall_s"]) for r in rows])
    keep = [k for k in range(a.shape[1]) if np.any(a[:, k])]      # a term never seen: left out
    coef = np.zeros(a.shape[1])
    coef[keep] = np.linalg.lstsq(a[:, keep], y, rcond=None)[0]
    residual = y - a.dot(coef)
    rms = float(math.sqrt(np.mean(residual ** 2)))
    return {"names": names, "axes": axes, "coef": [float(c) for c in coef], "n": len(rows), "rms_s": rms,
            "rel": float(np.sqrt(np.mean((residual / y) ** 2)))}


def predict(model, record_):
    return sum(c * v for c, v in zip(model["coef"], features(record_, model["axes"])))


def report(records):
    """The lines of the summary: per scan, how many records and the median time per point beyond the measuring
    time; then the conversion of the rough scans and how well it predicts."""
    lines = ["%d records" % len(records)]
    for scan_id in sorted({r.get("scan") for r in records}):
        mine = [r for r in records if r.get("scan") == scan_id]
        extra = overhead_per_point(mine, scan_id, minimum=1)
        lines.append("  %-20s %3d records (%d rough), beyond the measuring time: %s per point" % (
            scan_id, len(mine), sum(1 for r in mine if r.get("rough_scan")),
            "%.3f s" % extra if extra is not None else "-"))
    model = fit([r for r in records if r.get("rough_scan")])
    if model is None:
        lines.append("rough scans: not enough records for the conversion yet")
    else:
        lines.append("rough scans, wall time = (%d records, rms %.0f s, %.0f %%):" % (model["n"], model["rms_s"],
                                                                                    100 * model["rel"]))
        for name, c in zip(model["names"], model["coef"]):
            lines.append("    %10.4f s  %s" % (c, name))
    return lines


if __name__ == "__main__":                              # python -m acquisition.scan_timing [file]
    import sys
    print("\n".join(report(load(path=sys.argv[1] if len(sys.argv) > 1 else path_of(None)))))
