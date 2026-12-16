"""Server test (2026-12-16): how long scans really take, without beam. THIS TEST MOVES S-T, S-Z (+-0.1 mm) AND
PI X / PI Y (+-2 um) around their positions, and sets the analyser; every motor goes back where it was.

Run by tools/test_scan_timing.sh (double-click), in programs/python_control with site/ on the path. Real scans of the
Data acquisition engine (limits, anti-collision, scan lock, as from the windows), NeXus files in test_data/
scan_timing/; each scan also adds its record to the shared scan timing file (acquisition/scan_timing.py). Measured:

1. the analyser in Fixed: a Map/Cut of 3 DeflX points, step time 100 ms x 10 frames: its time per point;
2. the analyser in Swept, three regions (21 and 61 energy steps of 0.05 eV, 31 steps of 0.1 eV), 100 ms x 1 frame,
   3 DeflX points each: the analyser's TotSteps / NoSteps read after each, its real time per point, against
   steps x step time (|High - Low| / Step + 1): time = a x steps + b gives how many steps the sweep adds (the
   detector's energy width?) and the time per sweep beyond them;
3. the scans moving the rough motors: Motor scan of S-T and of S-Z (+-0.1 mm, 5 points), a rough SPEM 3 x 3 (S-T x
   S-Z, 0.05 mm), a PI SPEM 5 x 5 (1 um), the analyser 50 ms x 1: the moves, the DISABLE waits, the time per point.
The report gives every number and the proposed changes (nothing is changed on the server). Refused when the access
switch is READ or a scan runs. ANTARES_TEST_SIMULATE=1: the simulation backend (checks the tool only).
"""
import argparse
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"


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
    args = parser.parse_args(argv)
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
    config = manager.config
    axes = config["motors"]["axes"]
    an = config["analyser"]
    device, attrs = an.get("device"), an.get("attributes", {})
    lens = read(gw, device, attrs.get("lens_mode", "LensMode")) or "L4Ang0d8"
    pe = read(gw, device, attrs.get("pass_energy", "PASSENERGY")) or "PE050"
    centre = read(gw, device, attrs.get("center_ke", "CenterKE"))
    try:
        centre = float(centre)
    except (TypeError, ValueError):
        centre = 90.0
    if not 5.0 < centre < 1500.0:
        centre = 90.0
    print("analyser: lens %s, pass energy %s, energies around %.2f eV (no beam needed: the timing only)" % (lens, pe,
                                                                                                         centre))
    base = {"enabled": True, "lens_mode": lens, "pass_energy": pe, "position": "All", "fix_energy": centre,
            "deflx_from": -0.5, "deflx_to": 0.5, "deflx_step": 0.5}
    fixed = dict(base, mode="Fixed", step_time_ms=100, n_scans=10)
    sweeps = [("21 steps of 0.05 eV", 1.0, 0.05), ("61 steps of 0.05 eV", 3.0, 0.05), ("31 steps of 0.1 eV", 3.0, 0.1)]
    swept_rows = []
    try:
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
        print("\n=== 3. Scans moving the rough motors (no beam needed), the analyser 50 ms x 1")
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
        region = dict(quick, enabled=True, mode="Fixed")
        for axis in ("S-T", "S-Z"):
            run(manager, "motor_scan", dict(x_axis=axis, y_axis="none", x_from=now[axis] - 0.1, x_to=now[axis] + 0.1,
                                            x_step=0.05, keep="Total intensity", regions=[region]),
                "Motor scan %s %.4g .. %.4g mm, 5 points" % (axis, now[axis] - 0.1, now[axis] + 0.1))
            run(manager, "goto_position", {"moves": "%s=%r" % (axis, now[axis]), "origin": "scan timing test"},
                "%s back to %.4g" % (axis, now[axis]))
        run(manager, "spem", dict(quick, mode="rough", x_from=now["S-T"] - 0.05, x_to=now["S-T"] + 0.05, x_step=0.05,
                                  y_from=now["S-Z"] - 0.05, y_to=now["S-Z"] + 0.05, y_step=0.05),
            "Rough SPEM 3 x 3 (S-T x S-Z, 0.05 mm; the piezo to 150 first)")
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


if __name__ == "__main__":
    sys.exit(main())
