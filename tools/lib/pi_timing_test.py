"""Server test (2026-12-07): timing of the piezo stage PI X / PI Y - WRITES PI X and PI Y (then puts them back).

Run by tools/archive/test_pi_timing.sh (double-click), in programs/python_control with site/ on the path. The owner's
request: the delay after a PI X / PI Y move set by the step size, measured on the stage itself (no other sensor:
the UHR interferometer is in FAULT; the stage's own readings only).

i12-m-cx1/ex/pi is a TangoParser over the analogue output card i12-m-cx1/ex/mao.1 (X um x 0.0333 = volts on channel0,
Y on channel1). Its readings: Xmao / Ymao (the voltage read back, in um), Vx / Vy (volts), its State. For every step
the test writes X (or Y) through Python Control's gateway (as a scan does, logged in operation_logs/), then reads the
State and Xmao as fast as it can until Xmao is at the target (within --tolerance um), and keeps reading a little to
see it stays there. Step sizes (--steps, um) up to --max-step (300: the line return of a 0 / 300 SPEM), each forward and back,
--repeats times, from the present position (moved inside the 0..300 um range when needed: 300 um is 0 <-> 300). At the end both axes go back where they were.

The report: per axis and step size the time from the write to the read-back at the target (median, max), the time
the write itself took, the states seen (MOVING or not), any overshoot; then the PROPOSED settle of
config/acquisition.json motors.axes.<PI X / PI Y>.settle: base_s + per_um_s x |step| (max_s), fitted to the
measured times with a margin, never below the values configured now (they also stand for the piezo's own mechanics,
which these readings cannot see: Xmao is the command, not a sensor).

Safety: refused when the access switch is "read" (~/.antares_access) or when a scan runs (the scan lock); takes the
scan lock itself while it moves; limits 0..300 um; nothing else is written.
"""
import argparse
import json
import os
import statistics
import sys
import time
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
DEVICE = "i12-m-cx1/ex/pi"
AXES = (("PI X", "X", "Xmao", "Vx"), ("PI Y", "Y", "Ymao", "Vy"))
LIMITS = (0.0, 300.0)
STEPS = (0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 300.0)


def _state(gw):
    state = gw.read_state(DEVICE)
    return str(state[0] if isinstance(state, (tuple, list)) else state).upper()


def _value(gw, attribute):
    return float(gw.read_attribute(DEVICE, attribute)["value"])


def one_step(gw, write_attr, read_attr, target, tolerance, timeout_s=2.0, hold_s=0.05, clock=time.perf_counter):
    """Write `target`, then read until the read-back is at it. Returns a dict of times (s, from the start of the
    write): write_s (the write call), reach_s (None: not reached within timeout_s; when the FIRST read is already at
    the target, the end of the write: the reads themselves take tens of ms and must not count, srv12 2026-12-07),
    first_read_s, at_first_read, reads, states, overshoot (um), stable (stayed within tolerance for hold_s)."""
    t0 = clock()
    gw.write_attribute(DEVICE, write_attr, float(target))
    written = clock() - t0
    states, reads, reach, first, first_s, at_first = set(), 0, None, None, None, False
    overshoot, stable = 0.0, True
    while True:
        now = clock() - t0
        try:
            states.add(_state(gw))
            value = _value(gw, read_attr)
        except Exception:                                       # noqa: BLE001 (a missed read: read again)
            value = None
        reads += 1
        if first_s is None:
            first, first_s = value, clock() - t0
            at_first = value is not None and abs(value - target) <= tolerance
        if value is not None:
            if reach is None and abs(value - target) <= tolerance:
                reach = written if at_first else clock() - t0   # at the first read: there when the write returned
            elif reach is not None:
                off = abs(value - target)
                if off > tolerance:
                    stable = False
                overshoot = max(overshoot, off)
        if reach is not None and clock() - t0 - reach >= hold_s:
            break
        if now > timeout_s:
            break
    return {"write_s": written, "reach_s": reach, "reads": reads, "states": sorted(states), "first_read": first,
            "first_read_s": first_s, "at_first_read": at_first, "overshoot_um": overshoot, "stable": stable}


def base_for(now, step, limits=LIMITS):
    """Where a step of `step` um starts: the present position when base + step stays inside the limits, else as near
    as possible (a 300 um step: 0 -> 300 and back, the line return of a 0 / 300 SPEM)."""
    return min(max(now, limits[0]), limits[1] - step)


def run(gw, steps, repeats, tolerance, rest_s=0.2, beat=lambda: None, log=print, timeout_s=2.0):
    """Every axis, every step size forward and back. Returns {axis: {step: [results]}} and the start positions."""
    start, results = {}, {}
    for axis, write_attr, read_attr, _ in AXES:
        start[axis] = _value(gw, read_attr)
    try:
        for axis, write_attr, read_attr, volt_attr in AXES:
            log("\n=== %s: start %.3f um" % (axis, start[axis]))
            results[axis] = {}
            for step in steps:
                base = base_for(start[axis], step)
                one_step(gw, write_attr, read_attr, base, tolerance, timeout_s)
                time.sleep(rest_s)
                for repeat in range(repeats):
                    for direction, target in (("+", base + step), ("-", base)):
                        beat()
                        r = one_step(gw, write_attr, read_attr, target, tolerance, timeout_s)
                        r.update(direction=direction, repeat=repeat + 1)
                        results[axis].setdefault(step, []).append(r)
                        log("%s %g -> %g um (step %s%g): write %.1f ms, first read %.1f ms after the write: %s%s%s"
                            % (axis, target - step if direction == "+" else target + step, target, direction, step,
                               1e3 * r["write_s"], 1e3 * (r["first_read_s"] or 0),
                               "AT the target" if r["at_first_read"] else
                               ("at the target after %.1f ms" % (1e3 * r["reach_s"]) if r["reach_s"] is not None
                                else "NOT REACHED"),
                               ", states %s" % "/".join(r["states"]),
                               "" if r["stable"] else ", NOT STABLE"))
                        time.sleep(rest_s)
    finally:
        for axis, write_attr, read_attr, _ in AXES:
            try:
                gw.write_attribute(DEVICE, write_attr, float(start[axis]))
                time.sleep(0.2)
                log("%s back to %.3f um (read %.3f)" % (axis, start[axis], _value(gw, read_attr)))
            except Exception as exc:                            # noqa: BLE001
                log("%s NOT put back to %.3f um: %s (put it back by hand)" % (axis, start[axis], exc))
    return results, start


def propose(results, configured, margin_s=0.005, max_step=None):
    """The settle values. When every read-back is at the target at the first read, the read-back shows only that the
    command is there when the write returns: nothing to fit, the configured values stay (max_s raised to cover the
    largest step). Else base_s = the median time of the small steps (<= 1 um) + margin, per_um_s = the largest
    (median - base) / step of the larger steps: medians, as one slow Tango read (397 ms once on srv12) must not decide.
    Never below `configured`. Returns the table, the measured fit (None: nothing to fit), the proposal."""
    table, reach, all_first = [], {}, True
    for axis, by_step in results.items():
        for step, rows in sorted(by_step.items()):
            times = [r["reach_s"] for r in rows if r["reach_s"] is not None]
            all_first = all_first and all(r.get("at_first_read") for r in rows)
            table.append({"axis": axis, "step": step, "n": len(rows),
                          "missed": sum(1 for r in rows if r["reach_s"] is None),
                          "at_first": sum(1 for r in rows if r.get("at_first_read")),
                          "median_ms": 1e3 * statistics.median(times) if times else None,
                          "max_ms": 1e3 * max(times) if times else None,
                          "write_ms": 1e3 * statistics.median([r["write_s"] for r in rows]),
                          "first_read_ms": 1e3 * statistics.median([r.get("first_read_s") or 0 for r in rows]),
                          "overshoot_um": max(r["overshoot_um"] for r in rows),
                          "unstable": sum(1 for r in rows if not r["stable"]),
                          "states": sorted({s for r in rows for s in r["states"]})})
            if times:
                reach[step] = max(reach.get(step, 0.0), statistics.median(times))
    conf = configured or {}
    measured = None
    if not all_first and reach:
        small = [t for s, t in reach.items() if s <= 1.0] or list(reach.values())
        base = max(small) + margin_s
        slope = max([(t - base) / s for s, t in reach.items() if s > 1.0 and t > base] or [0.0])
        measured = {"base_s": round(base, 4), "per_um_s": round(slope, 6)}
    proposal = {"base_s": round(max((measured or {}).get("base_s", 0.0), float(conf.get("base_s", 0.0))), 4),
                "per_um_s": round(max((measured or {}).get("per_um_s", 0.0), float(conf.get("per_um_s", 0.0))), 6)}
    top = max_step if max_step is not None else max(reach or {0: 0})
    proposal["max_s"] = round(max(float(conf.get("max_s", 0.0)), proposal["base_s"] + proposal["per_um_s"] * top), 3)
    return table, measured, proposal


def access_is_read():
    if os.environ.get("ANTARES_ACCESS") == "read":
        return True
    try:
        with open(os.path.expanduser("~/.antares_access"), "r") as fh:
            return fh.read(20).strip() == "read"
    except OSError:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-step", type=float, default=50.0)
    parser.add_argument("--steps", default=",".join("%g" % s for s in STEPS))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--tolerance", type=float, default=0.02, help="um (16-bit card: about 0.01 um a level)")
    args = parser.parse_args(argv)
    steps = sorted({float(s) for s in args.steps.split(",") if float(s) <= args.max_step})

    from acquisition import engine, scan_lock
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    simulate = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
    if access_is_read() and not simulate:
        print("REFUSED: the access switch is on READ (Access switch icon): this test writes PI X / PI Y. Nothing sent.")
        return 2
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if simulate else [])
    if simulate:
        settings.update(read_only=False, allow_unlock_in_ui=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(False)                                     # write access from the switch (site/sitecustomize.py)
    config = engine.load_config()
    axes_cfg = config["motors"]["axes"]

    token = None
    if not simulate:
        try:
            token = scan_lock.acquire("PI timing test (tools/archive/test_pi_timing.sh)", program="PI timing test")
        except scan_lock.LockHeld as exc:
            print("REFUSED: a scan runs (%s): nothing sent; try again when it has finished." % exc)
            return 2
    try:
        print("=== Before the test (read)")
        print("%s state %s" % (DEVICE, _state(gw)))
        for name in ("X", "Y", "Xmao", "Ymao", "Vx", "Vy"):
            try:
                print("    %s = %s" % (name, gw.read_attribute(DEVICE, name)["value"]))
            except Exception as exc:                            # noqa: BLE001
                print("    %s NOT READ: %s" % (name, exc))
        for axis, _, _, _ in AXES:
            print("configured %s.settle: %s" % (axis, json.dumps(axes_cfg.get(axis, {}).get("settle"))))
        n = 20
        t0 = time.perf_counter()
        for _ in range(n):
            _value(gw, "Xmao")
        read_ms = 1e3 * (time.perf_counter() - t0) / n
        t0 = time.perf_counter()
        for _ in range(n):
            _state(gw)
        state_ms = 1e3 * (time.perf_counter() - t0) / n
        print("one read through the gateway (mean of %d): Xmao %.1f ms, State %.1f ms" % (n, read_ms, state_ms))
        print("after each PI write a scan already spends about %.0f ms before the analyser starts (50 ms + one State "
              "read + one Xmao read); the settle counts from the write, so it adds only what is above that"
              % (50 + state_ms + read_ms))
        print("steps (um): %s, %d repeats, forward and back, tolerance %g um" % (
            ", ".join("%g" % s for s in steps), args.repeats, args.tolerance))

        results, start = run(gw, steps, args.repeats, args.tolerance,
                             beat=(lambda: scan_lock.beat(token)) if token else (lambda: None),
                             timeout_s=0.5 if simulate else 2.0)
        print("\n=== Results: is the read-back (Xmao / Ymao) at the target, and when (from the start of the write)")
        print("%-5s %8s %4s %9s %10s %10s %10s %9s %s" % ("axis", "step um", "n", "write ms", "first rd ms",
                                                        "at 1st rd", "median ms", "max ms", "states / problems"))
        conf = axes_cfg.get("PI X", {}).get("settle")
        table, measured, proposal = propose(results, conf, max_step=max(steps))
        for row in table:
            problems = []
            if row["missed"]:
                problems.append("%d NOT REACHED" % row["missed"])
            if row["unstable"]:
                problems.append("%d NOT STABLE" % row["unstable"])
            print("%-5s %8g %4d %9.1f %10.1f %10s %10s %9s %s%s" % (
                row["axis"], row["step"], row["n"], row["write_ms"], row["first_read_ms"],
                "%d/%d" % (row["at_first"], row["n"]),
                "%.1f" % row["median_ms"] if row["median_ms"] is not None else "-",
                "%.1f" % row["max_ms"] if row["max_ms"] is not None else "-",
                "/".join(row["states"]), (" | " + ", ".join(problems)) if problems else ""))
        moving = any("MOVING" in row["states"] for row in table)
        print("\nState: %s" % ("MOVING seen during some moves: the scan's wait for the state does part of the work"
                               if moving else "never MOVING (as expected for an analogue output): only the settle "
                               "time makes a scan wait after a PI move"))
        print("\n=== PROPOSED motors.axes.PI X / PI Y .settle (config/acquisition.json; NOT applied: upload this report)")
        if measured is None:
            print("Every read-back was AT the target at the first read: the command is on the card when the write "
                  "returns, for every step size. The read-back cannot show more (it is the command, not a sensor): "
                  "nothing to fit; the configured values stay, max_s covers the largest step.")
        else:
            print("fitted to the read-back (medians, +5 ms): base_s %.4f, per_um_s %.6f" % (measured["base_s"],
                                                                                       measured["per_um_s"]))
        if any(row["missed"] for row in table):
            print("WARNING: some read-backs never reached the target within the time limit (see NOT REACHED): the "
                  "tolerance may be too small for the card, or the stage did not follow; check before using this")
        print("proposed (never below the configured values, which stand for the piezo's own mechanics): %s"
              % json.dumps(proposal))
        for step in sorted({0.1, 1.0, 10.0, 100.0, max(steps)}):
            print("    a step of %g um would wait %.1f ms" % (step, 1e3 * engine.ScanContext.settle_time(proposal, step)))
        print("\nPI X / PI Y were put back to %s" % ", ".join("%s %.3f um" % kv for kv in start.items()))
    finally:
        if token:
            scan_lock.release(token)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001 (the report says why)
        traceback.print_exc()
        sys.exit(1)
