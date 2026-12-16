"""Server test (2026-12-16): WHY S-T goes to DISABLE during a rough SPEM ("after a few moves, even short ones";
it stays DISABLE 43-67 s; S-Z never does). No beam needed. THIS TEST MOVES S-T IN 1 mm WINDOWS AT -4, -2, +2, +4 mm,
then puts it back where it was.

Run by tools/test_motor_disable.sh. The axis is written and watched directly (not through a scan, which would wait
for DISABLE and hide it); every 0.2 s its State, its Status text and its position are logged, and every change of
state is reported with the time since the end of the last move. Read only, before and after:
  - the axis's own settings (its command GetAdvancedAxisParams) and Tango properties;
  - the PowerPMAC's variables of its motor (the controller's ExecLowLevelCmd with QUERIES only - a name, never an
    assignment: Motor[n].I2tSet / I2tTrip (the current-squared x time protection), Motor[n].AmpEna / AmpFault /
    I2tFault / ClosedLoop / InPos, the brake delays...). A name the controller does not know just answers an error.
The moves (owner: smaller windows, several of each, averaged; "S-T seems slower on the negative side"):
  in four 1 mm windows centred at -4, -2, +2, +4, with steps of 0.2, 0.1 and 0.05 mm, one pass up and one down
  each (a pass ends at its first DISABLE): every move timed; every DISABLE with the steps, the mm and the time in
  motion since the axis was ready, and how long it lasts; the summary per window (time per step up / down, mm/s,
  DISABLE count, steps before, duration) and the negative side against the positive; then steps of 0.1 mm with
  5 s rests at -4 and at +4.
An I2t (heat) protection: it trips after some moves, sooner when not rested, and the 5 s rests keep it away; a rule
per move: every move disables, whatever its length; a duty cycle: the ratio of moving to resting time.
Refused when the access switch is READ, a scan runs, or -5 .. +5 is outside S-T's limits.
ANTARES_TEST_SIMULATE=1: the simulation (checks the tool only; it never disables).
"""
import argparse
import json
import os
import re
import sys
import time
import traceback

sys.path.insert(0, os.getcwd())
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
FROM, TO = -5.0, 5.0                                            # S-T's usual range (owner 2026-12-16)
CENTRES = (-4.0, -2.0, 2.0, 4.0)                                # windows in it: the negative side against the positive
HALF = 0.5                                                      # each window: centre +-0.5 mm
STEPS = (0.2, 0.1, 0.05)                                        # S-T's usual steps in a rough SPEM
REPEATS = 2                                                     # per window and step: one pass up, one down
N_REST, REST_S = (2, 0.1) if SIMULATE else (10, 5.0)            # the simulation never disables: short
if SIMULATE:
    CENTRES, STEPS = (-2.0, 2.0), (0.2,)
QUERIES = ("I2tSet", "I2tTrip", "I2tFault", "AmpEna", "AmpFault", "ClosedLoop", "InPos", "FeFatal", "BrakeOnDelay",
           "BrakeOffDelay", "MaxDac", "FatalFeLimit", "PowerOnMode", "AbortTa")


def access_is_read():
    try:
        with open(os.path.expanduser("~/.antares_access"), "r") as fh:
            return fh.read(20).strip() == "read"
    except OSError:
        return os.environ.get("ANTARES_ACCESS") == "read"


class Watch(object):
    def __init__(self, gw, device, attribute, read_attribute):
        self.gw, self.device, self.attribute, self.read_attribute = gw, device, attribute, read_attribute
        self.t0 = time.time()
        self.last_state = None
        self.moved_at = None                            # the end of the last move

    def state(self):
        try:
            state, status = self.gw.read_state(self.device)
        except Exception as exc:                        # noqa: BLE001
            return "NOT READ", str(exc)[:200]
        return str(state).upper(), " ".join(str(status).split())

    def position(self):
        try:
            return float(self.gw.read_attribute(self.device, self.read_attribute)["value"])
        except Exception:                               # noqa: BLE001
            return None

    def log(self, state, status, note=""):
        since = "%.1f s after the end of the last move" % (time.time() - self.moved_at) if self.moved_at else ""
        print("  %7.1f s  %-8s %s  %s%s" % (time.time() - self.t0, state, since, status[:160],
                                           ("   " + note) if note else ""))

    def poll(self, seconds, until=None):
        """Watch `seconds` (or until until(state) is true): every state change logged. Returns the last state."""
        end = time.time() + seconds
        state = None
        while time.time() < end:
            state, status = self.state()
            if state != self.last_state:
                self.log(state, status)
                self.last_state = state
            if until is not None and until(state):
                return state
            time.sleep(0.2)
        return state

    def move(self, value, moving=("MOVING", "RUNNING"), timeout=60.0):
        """Write the position, wait for the end of the move; (seconds in motion, the state at its end)."""
        began = time.time()
        self.gw.write_attribute(self.device, self.attribute, float(value))
        time.sleep(0.05)
        state = self.poll(timeout, until=lambda s: s not in moving)
        self.moved_at = time.time()
        return time.time() - began, state


def low_level(gw, box, motor):
    """The PowerPMAC's answers to QUERIES of Motor[motor] (names only, never '=')."""
    out = {}
    for name in QUERIES:
        query = "Motor[%d].%s" % (motor, name)
        assert "=" not in query
        try:
            out[name] = " ".join(str(gw.command(box, "ExecLowLevelCmd", query)).split())[:120]
        except Exception as exc:                        # noqa: BLE001 (not allowed, not known)
            out[name] = "error: %s" % " ".join(str(exc).split())[:100]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--axis", default="S-T", choices=["S-T"])
    args = parser.parse_args(argv)
    from acquisition import engine, scan_lock
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    if access_is_read() and not SIMULATE:
        print("REFUSED: the access switch is on READ: this test moves %s. Nothing sent." % args.axis)
        return 2
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    if SIMULATE:
        settings.update(read_only=False, allow_unlock_in_ui=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(False)
    config = engine.load_config()
    spec = config["motors"]["axes"][args.axis]
    device = spec["device"]
    low, high = min(spec["limits"]), max(spec["limits"])
    token = None
    if not SIMULATE:
        try:
            token = scan_lock.acquire("motor DISABLE test (tools/test_motor_disable.sh)", program="motor DISABLE test")
        except scan_lock.LockHeld as exc:
            print("REFUSED: a scan runs (%s): nothing sent." % exc)
            return 2
    watch = Watch(gw, device, spec["attribute"], spec.get("read_attribute") or spec["attribute"])
    start = watch.position()
    try:
        print("=== %s = %s (%s), position %s, limits %g .. %g" % (args.axis, device, watch.state()[0], start, low, high))
        if start is None:
            print("NOT READ: nothing moved")
            return 1
        if SIMULATE:                                    # the simulation's position inside the limits
            start = (low + high) / 2.0
            gw.backend._written[(device.lower(), spec["attribute"].lower())] = start
        if not (low <= FROM and TO <= high):
            print("REFUSED: %g .. %g is outside the limits of %s: nothing moved" % (FROM, TO, args.axis))
            return 2
        print("\n=== The axis's settings (read only)")
        try:
            print("GetAdvancedAxisParams: %s" % " ".join(str(gw.command(device, "GetAdvancedAxisParams")).split())[:1500])
        except Exception as exc:                        # noqa: BLE001
            print("GetAdvancedAxisParams: not answered (%s)" % " ".join(str(exc).split())[:200])
        try:
            props = gw.read_property(device, "AxisDefinition")
        except Exception:                               # noqa: BLE001
            props = None
        print("AxisDefinition: %s" % props)
        motor = None
        match = re.match(r"\s*(\d+)", str(props[0] if isinstance(props, (list, tuple)) and props else props or ""))
        if match:
            motor = int(match.group(1))
        box = config.get("pmac_box", "pbr/ca/bai.1317-mos.2")
        if motor is not None:
            print("PowerPMAC %s, Motor[%d] (queries only): %s" % (box, motor, json.dumps(low_level(gw, box, motor))))
        else:
            print("the motor number is not known (AxisDefinition not read): no PowerPMAC variables")

        moves = []                                      # (region, step, direction, distance, seconds)
        events = []                                     # (region, step, steps since ready, mm, seconds moving, wait)
        for centre in CENTRES:
            for step in STEPS:
                for rep in range(REPEATS):
                    up = rep % 2 == 0
                    first = centre - HALF if up else centre + HALF
                    print("\n=== region %+g, steps of %g mm %s (pass %d)" % (centre, step, "up" if up else "down",
                                                                         rep + 1))
                    watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
                    watch.move(first)
                    watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
                    position, since, moving_s = first, 0, 0.0
                    for k in range(int(round(2 * HALF / step))):
                        position += step if up else -step
                        took, _state = watch.move(position)
                        moves.append((centre, step, "up" if up else "down", step, took))
                        since, moving_s = since + 1, moving_s + took
                        state = watch.poll(1.0)
                        if state == "DISABLE":
                            began = time.time()
                            detail = ""
                            if motor is not None and not events:
                                detail = json.dumps(low_level(gw, box, motor))
                            state = watch.poll(600, until=lambda s: s not in ("DISABLE",))
                            wait = time.time() - began
                            events.append((centre, step, since, since * step, moving_s, wait))
                            print("RESULT region %+g step %g: DISABLE after %d steps (%.3g mm, %.1f s moving), for "
                                  "%.1f s%s" % (centre, step, since, since * step, moving_s, wait,
                                                ("; PowerPMAC: " + detail) if detail else ""))
                            break                       # this pass ends at its first DISABLE
                    else:
                        print("RESULT region %+g step %g: NOT DISABLE in %d steps (%.3g mm, %.1f s moving)" % (
                            centre, step, since, since * step, moving_s))

        print("\n=== Summary (means over the passes)")
        for centre in CENTRES:
            for step in STEPS:
                times = [m[4] for m in moves if m[0] == centre and m[1] == step]
                up = [m[4] for m in moves if m[0] == centre and m[1] == step and m[2] == "up"]
                down = [m[4] for m in moves if m[0] == centre and m[1] == step and m[2] == "down"]
                mine = [e for e in events if e[0] == centre and e[1] == step]
                if not times:
                    continue
                print("RESULT summary region %+g step %g: %.2f s per step (up %s, down %s), %.3f mm/s; DISABLE %d of "
                      "%d passes%s" % (
                          centre, step, sum(times) / len(times), "%.2f s" % (sum(up) / len(up)) if up else "-",
                          "%.2f s" % (sum(down) / len(down)) if down else "-", step * len(times) / sum(times),
                          len(mine), REPEATS, (", after %.1f steps, for %.0f s" % (
                              sum(e[2] for e in mine) / len(mine), sum(e[5] for e in mine) / len(mine))) if mine else ""))
        for side, test in (("negative", lambda c: c < 0), ("positive", lambda c: c > 0)):
            times = [m[4] / m[3] for m in moves if test(m[0])]
            mine = [e for e in events if test(e[0])]
            if times:
                print("RESULT %s side: %.2f s per mm moved (mean of %d moves); %d DISABLE%s" % (
                    side, sum(times) / len(times), len(times), len(mine),
                    ", mean %.0f s" % (sum(e[5] for e in mine) / len(mine)) if mine else ""))

        for centre in (CENTRES[0], CENTRES[-1]):
            print("\n=== steps of 0.1 mm with %g s rests at %+g (at most %d)" % (REST_S, centre, N_REST))
            watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
            position = centre - HALF
            watch.move(position)
            watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
            count, state = 0, None
            for k in range(N_REST):
                position += 0.1
                watch.move(position)
                count += 1
                state = watch.poll(REST_S)
                if state == "DISABLE":
                    break
            print("RESULT rests %+g: %s after %d steps with %g s rests" % (
                centre, "DISABLE" if state == "DISABLE" else "NOT DISABLE", count, REST_S))
            if state == "DISABLE":
                began = time.time()
                watch.poll(600, until=lambda s: s not in ("DISABLE",))
                print("RESULT rests %+g: DISABLE for %.1f s" % (centre, time.time() - began))
        if motor is not None:
            print("PowerPMAC at the end: %s" % json.dumps(low_level(gw, box, motor)))
        return 0
    except Exception:                                   # noqa: BLE001 (in the report)
        traceback.print_exc()
        return 1
    finally:
        if start is not None:
            try:
                watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
                watch.move(start)
                print("\n%s back to %.6g: read %s" % (args.axis, start, watch.position()))
            except Exception as exc:                    # noqa: BLE001
                print("%s NOT PUT BACK: %s -- set it to %.6g by hand" % (args.axis, exc, start))
        if token:
            scan_lock.release(token)


if __name__ == "__main__":
    sys.exit(main())
