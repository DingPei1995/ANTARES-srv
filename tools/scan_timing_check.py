"""Server test (2026-12-16): how long scans really take, without beam. THIS TEST MOVES S-T in 1 mm windows at -4,
-2, +2, +4 mm (rough SPEMs), S-Z (+-0.05 mm) and PI X / PI Y (+-2 um), and sets the analyser; every motor goes back.

Run by tools/test_scan_timing.sh (double-click), in programs/python_control with site/ on the path. Real scans of the
Data acquisition engine (limits, anti-collision, scan lock, as from the windows), NeXus files in test_data/
scan_timing/; each scan also adds its record to the shared scan timing file (acquisition/scan_timing.py). Measured:

1. the analyser in Fixed: a Map/Cut of 3 DeflX points, step time 100 ms x 10 frames: its time per point;
2. the analyser in Swept, three regions (21 and 61 energy steps of 0.05 eV, 31 steps of 0.1 eV), 100 ms x 1 frame,
   3 DeflX points each: the analyser's TotSteps / NoSteps read after each, its real time per point, against
   steps x step time (|High - Low| / Step + 1): time = a x steps + b gives how many steps the sweep adds (the
   detector's energy width?) and the time per sweep beyond them;
3. rough SPEMs in 1 mm S-T windows centred at -4, -2, +2, +4, two each (S-T step 0.2 mm, or 0.1 / 0.05: --st-step;
   S-T goes DISABLE during long scans, S-Z does not: only 3 S-Z points around where it is): per window the time per
   line, S-T's time per move, the DISABLE wait per line; the negative side against the positive, and a PI SPEM 5 x 5 (1 um), the analyser 50 ms x 1: S-T's moves and
   DISABLE waits per step, the time per point. Every motor goes back where it was.
The report gives every number and the proposed changes (nothing is changed on the server). Refused when the access
switch is READ or a scan runs. ANTARES_TEST_SIMULATE=1: the simulation backend (checks the tool only).
"""
import argparse
import json
import os
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
ST_CENTRES, ST_HALF, ST_REPEATS = (-4.0, -2.0, 2.0, 4.0), 0.5, 2   # 1 mm S-T windows in -5 .. +5 (owner 2026-12-16)
ST_STEP = 0.2                                                   # its usual S-T steps: 0.2, 0.1, 0.05 (--st-step)


def access_is_read():
    try:
        with open(os.path.expanduser("~/.antares_access"), "r") as fh:
            return fh.read(20).strip() == "read"
    except OSError:
        return os.environ.get("ANTARES_ACCESS") == "read"


def read(gw, device, attribute):
    try:
        return gw.read_attribute(device, attribute)["value"]
    except Exception:                                           # noqa: BLE001
        return None


def run(manager, scan_id, params, label, timeout_s=1200):
    """One scan; (status, its timing record or None)."""
    from acquisition import scan_timing
    before = len(scan_timing.load(manager.config))
    print("\n--- %s" % label)
    try:
        manager.start(scan_id, params)
    except Exception as exc:                                    # noqa: BLE001 (limits, anti-collision, lock...)
        print("NOT STARTED: %s" % " ".join(str(exc).split())[:400])
        return None, None
    end = time.time() + timeout_s
    while manager.is_busy() and time.time() < end:
        time.sleep(0.5)
    if manager.is_busy():
        manager.stop()
        print("STOPPED after %d s" % timeout_s)
    status = manager.status()
    records = scan_timing.load(manager.config)
    record = records[-1] if len(records) > before else None
    print("state %s: %s" % (status["state"], status["message"]))
    for line in status["log"][-12:]:
        if "time per point" in line or "WARNING" in line or "DISABLE" in line or "OFF" in line:
            print("    log: %s" % line)
    if record:
        print("wall %.1f s, %d points, measuring %.2f s (swept %.2f), analyser %.2f s, moves %.2f s, DISABLE %.1f s,"
              " OFF %.1f s" % (record["wall_s"] or -1, record["points"], record["measure_s"], record["swept_measure_s"],
                               record["analyser_s"], record["moves_s"], record["disable_wait_s"], record["off_wait_s"]))
        for axis, d in sorted(dict(record["rough"], **record["fast"]).items()):
            print("    %-6s %3d moves, %.4g in all, %.2f s" % (axis, d["moves"], d["distance"], d["seconds"]))
        if record["points"]:
            print("per point: %.3f s in all, %.3f s beyond the measuring time" % (
                record["wall_s"] / record["points"], (record["wall_s"] - record["measure_s"]) / record["points"]))
    return status, record


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-motors", action="store_true", help="the analyser only (parts 1 and 2)")
    parser.add_argument("--motors-only", action="store_true",
                        help="motors only (part 3): rough SPEMs and PI SPEM with a simulated analyser "
                             "(real analyser is not contacted)")
    parser.add_argument("--st-step", type=float, default=0.2, choices=[0.2, 0.1, 0.05],
                        help="the S-T step of the rough SPEM (-5 .. +5)")
    args = parser.parse_args(argv)
    if args.skip_motors and args.motors_only:
        print("REFUSED: --skip-motors and --motors-only cannot be used together.")
        return 2
    global ST_STEP, ST_CENTRES, ST_REPEATS
    ST_STEP = args.st_step
    if SIMULATE:                                                # the tool only: two short rough SPEMs
        ST_CENTRES, ST_REPEATS = (-2.0, 2.0), 1
    from acquisition import engine, scan_lock
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    if access_is_read() and not SIMULATE:
        print("REFUSED: the access switch is on READ (Access switch icon): this test moves motors. Nothing sent.")
        return 2
    if scan_lock.holder() is not None and not SIMULATE:
        print("REFUSED: a scan runs (%s): nothing sent." % scan_lock.describe(scan_lock.holder()))
        return 2
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    if SIMULATE:
        settings.update(read_only=False, allow_unlock_in_ui=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(False)
    manager = engine.ScanManager(gw)
    if SIMULATE:                                                # the simulated plate meets the OSA: no optic body
        manager.set_setup("no_beam_no_optic")
    config = manager.config
    axes = config["motors"]["axes"]
    an = config["analyser"]
    device, attrs = an.get("device"), an.get("attributes", {})
    temp_timing_file = None
    if args.motors_only:
        # Analyser under maintenance: use SimulatedAnalyser so i12-m-cx1/ex/mbs is never contacted,
        # and keep these runs out of ~/.antares_supervision/scan_timing.jsonl.
        an["type"] = "simulated"
        if not os.environ.get("ANTARES_SCAN_TIMING_FILE"):
            fd, temp_timing_file = tempfile.mkstemp(prefix="scan_timing_motors_only_", suffix=".jsonl")
            os.close(fd)
            config.setdefault("scan_timing", {})["file"] = temp_timing_file
        lens, pe, centre = "L4Ang0d8", "PE050", 90.0
        print("analyser: simulated (motors-only mode; real analyser %s not contacted)" % device)
    else:
        lens = read(gw, device, attrs.get("lens_mode", "LensMode")) or "L4Ang0d8"
        pe = read(gw, device, attrs.get("pass_energy", "PASSENERGY")) or "PE050"
        centre = read(gw, device, attrs.get("center_ke", "CenterKE"))
        try:
            centre = float(centre)
        except (TypeError, ValueError):
            centre = 90.0
        if not 5.0 < centre < 1500.0:
            centre = 90.0
        print("analyser: lens %s, pass energy %s, energies around %.2f eV (no beam needed: the timing only)" % (
            lens, pe, centre))
    base = {"enabled": True, "lens_mode": lens, "pass_energy": pe, "position": "All", "fix_energy": centre,
            "deflx_from": -0.5, "deflx_to": 0.5, "deflx_step": 0.5}
    fixed = dict(base, mode="Fixed", step_time_ms=100, n_scans=10)
    sweeps = [("21 steps of 0.05 eV", 1.0, 0.05), ("61 steps of 0.05 eV", 3.0, 0.05), ("31 steps of 0.1 eV", 3.0, 0.1)]
    swept_rows = []
    try:
        if not args.motors_only:
            print("=== 1. Analyser, Fixed: 100 ms x 10 frames, 3 DeflX points")
            _status, record = run(manager, "map_cut", {"regions": [fixed], "positions": [{"enabled": True}]},
                                  "Map/Cut, Fixed")
            if record and record["points"]:
                per = record["analyser_s"] / record["points"]
                print("RESULT Fixed: the analyser %.3f s per point for 1.000 s asked (Frames 100 x NoScans 10)" % per)
            print("\n=== 2. Analyser, Swept: 100 ms x 1 frame, 3 DeflX points per region")
            for label, width, step in sweeps:
                region = dict(base, mode="Swept", step_time_ms=100, n_scans=1, low_energy=round(centre - width / 2, 4),
                              high_energy=round(centre + width / 2, 4), energy_step=step)
                _status, record = run(manager, "map_cut", {"regions": [region], "positions": [{"enabled": True}]},
                                      "Map/Cut, Swept %s (%.4g .. %.4g eV)" % (label, region["low_energy"],
                                                                               region["high_energy"]))
                tot = read(gw, device, "TotSteps")
                nos = read(gw, device, "NoSteps")
                steps = int(round(width / step)) + 1
                if record and record["points"]:
                    per = record["analyser_s"] / record["points"]
                    swept_rows.append((steps, tot, nos, per))
                    print("RESULT Swept %s: TotSteps %s, NoSteps %s; the analyser %.3f s per point; steps x 100 ms = "
                          "%.3f s%s" % (label, tot, nos, per, steps * 0.1,
                                        "; TotSteps x 100 ms = %.3f s" % (float(tot) * 0.1) if tot else ""))
            if len(swept_rows) >= 2:
                import numpy as np
                x = np.array([r[0] for r in swept_rows], dtype=float)
                y = np.array([r[3] for r in swept_rows], dtype=float)
                a, b = np.polyfit(x, y, 1)
                print("\nRESULT Swept fit: time per sweep = %.4f s x steps + %.3f s (100 ms per step asked: %.0f %%; the "
                      "constant = %.1f steps of 100 ms)" % (a, b, 100 * a / 0.1, b / 0.1))
                print("PROPOSED: %s" % (
                    "keep steps = |High - Low| / Step + 1" if abs(a / 0.1 - 1) < 0.1 and abs(b) < 0.3 else
                    "steps = |High - Low| / Step + 1 + %.0f (the sweep adds them), x %.2f" % (b / 0.1, a / 0.1)))
        if args.skip_motors:
            return 0
        print("\n=== 3. Scans moving the rough motors (%s)" % (
            "no beam needed; simulated analyser, real motors" if args.motors_only
            else "no beam needed, the analyser 50 ms x 1"))
        now = {}
        if SIMULATE:                                            # the simulation's positions: inside the limits
            for axis in ("S-T", "S-Z", "PI X", "PI Y"):
                spec = axes[axis]
                middle = (min(spec["limits"]) + max(spec["limits"])) / 2.0
                gw.backend._written[(spec["device"].lower(), spec["attribute"].lower())] = middle
                if spec.get("read_attribute"):
                    gw.backend._written[(spec["device"].lower(), spec["read_attribute"].lower())] = middle
        for axis in ("S-T", "S-Z", "PI X", "PI Y"):
            value = read(gw, axes[axis]["device"], axes[axis].get("read_attribute") or axes[axis]["attribute"])
            now[axis] = float(value) if value is not None else None
            print("%s now: %s" % (axis, value))
        if None in now.values():
            print("NOT ALL POSITIONS READ: part 3 skipped")
            return 1
        quick = {"lens_mode": lens, "pass_energy": pe, "fix_energy": centre, "step_time_ms": 50, "n_scans": 1}
        # rough SPEMs in 1 mm S-T windows across S-T's usual range (owner: several of each, averaged; "S-T seems
        # slower on the negative side"; S-Z never disables: only 3 points around where it is)
        rows = []
        for centre in ST_CENTRES:
            for rep in range(ST_REPEATS):
                lines = int(round(2 * ST_HALF / ST_STEP)) + 1
                status, record = run(manager, "spem", dict(
                    quick, mode="rough", x_from=centre - ST_HALF, x_to=centre + ST_HALF, x_step=ST_STEP,
                    y_from=now["S-Z"] - 0.05, y_to=now["S-Z"] + 0.05, y_step=0.05),
                    "Rough SPEM %d: S-T %+g +-%g step %g (%d lines) x S-Z 3 points" % (
                        rep + 1, centre, ST_HALF, ST_STEP, lines), timeout_s=1800)
                if record:
                    st = record["rough"].get("S-T") or {}
                    rows.append((centre, record["wall_s"] or 0.0, lines, st.get("seconds", 0.0), st.get("moves", 0),
                                 record["disable_wait_s"], record["off_wait_s"], record["measure_s"], record["points"]))
        print("\n=== Rough SPEM summary (means of %d per window; S-T step %g)" % (ST_REPEATS, ST_STEP))
        for centre in ST_CENTRES:
            mine = [r for r in rows if r[0] == centre]
            if not mine:
                continue
            n = float(len(mine))
            print("RESULT rough SPEM S-T %+g: %.1f s per line in all; S-T %.2f s per move; DISABLE %.1f s per line, "
                  "OFF %.1f s; beyond the measuring time %.2f s per point" % (
                      centre, sum(r[1] / r[2] for r in mine) / n, sum(r[3] / max(1, r[4]) for r in mine) / n,
                      sum(r[5] / r[2] for r in mine) / n, sum(r[6] for r in mine) / n,
                      sum((r[1] - r[7]) / max(1, r[8]) for r in mine) / n))
        for side, test in (("negative", lambda c: c < 0), ("positive", lambda c: c > 0)):
            mine = [r for r in rows if test(r[0])]
            if mine:
                print("RESULT rough SPEM %s side: %.1f s per line, DISABLE %.1f s per line" % (
                    side, sum(r[1] / r[2] for r in mine) / len(mine), sum(r[5] / r[2] for r in mine) / len(mine)))
        run(manager, "goto_position", {"moves": "S-T=%r; S-Z=%r; PI X=%r; PI Y=%r" % (
            now["S-T"], now["S-Z"], now["PI X"], now["PI Y"]), "origin": "scan timing test"}, "all back")
        run(manager, "spem", dict(quick, mode="fine", x_from=now["PI X"] - 2, x_to=now["PI X"] + 2, x_step=1,
                                  y_from=now["PI Y"] - 2, y_to=now["PI Y"] + 2, y_step=1),
            "PI SPEM 5 x 5 (1 um)")
        run(manager, "goto_position", {"moves": "PI X=%r; PI Y=%r" % (now["PI X"], now["PI Y"]),
                                       "origin": "scan timing test"}, "piezo back")
        for axis in ("S-T", "S-Z", "PI X", "PI Y"):
            value = read(gw, axes[axis]["device"], axes[axis].get("read_attribute") or axes[axis]["attribute"])
            print("%s at the end: %s (start %s)" % (axis, value, now[axis]))
        return 0
    except Exception:                                           # noqa: BLE001 (in the report)
        traceback.print_exc()
        return 1
    finally:
        if temp_timing_file:
            try:
                os.unlink(temp_timing_file)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
