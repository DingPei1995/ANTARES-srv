"""Server test (2026-12-16): WHY a PowerPMAC axis goes to DISABLE ("after a few moves, even short ones"; S-T stays
DISABLE 43-67 s, ZP S 1-5 s). No beam needed. THIS TEST MOVES ONE AXIS (S-T, or S-Z) by at most +-0.5 mm around its
position, then puts it back.

Run by tools/test_motor_disable.sh. The axis is written and watched directly (not through a scan, which would wait
for DISABLE and hide it); every 0.2 s its State, its Status text and its position are logged, and every change of
state is reported with the time since the end of the last move. Read only, before and after:
  - the axis's own settings (its command GetAdvancedAxisParams) and Tango properties;
  - the PowerPMAC's variables of its motor (the controller's ExecLowLevelCmd with QUERIES only - a name, never an
    assignment: Motor[n].I2tSet / I2tTrip (the current-squared x time protection), Motor[n].AmpEna / AmpFault /
    I2tFault / ClosedLoop / InPos, the brake delays...). A name the controller does not know just answers an error.
Three patterns of moves, which tell the possible rules apart:
  a) tiny moves (0.02 mm) back and forth, one after the other, until the axis goes DISABLE (at most 40): how many,
     how far in all, how long in motion before; then how long it stays DISABLE;
  b) one longer move (0.5 mm) after it is STANDBY again: DISABLE or not, and for how long;
  c) the tiny moves again with 5 s between them (at most 20): DISABLE again or not.
An I2t (heat) protection: (a) trips after some moves and (c) much later or never, the time DISABLE grows with the
moves; a rule per move: every move disables, whatever its length; a duty cycle: the ratio of moving to resting time.
Refused when the access switch is READ or a scan runs. ANTARES_TEST_SIMULATE=1: the simulation (checks the tool).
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
N_A, N_C, REST_S = (5, 3, 0.1) if SIMULATE else (40, 20, 5.0)   # the simulation never disables: a short run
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
    parser.add_argument("--axis", default="S-T", choices=["S-T", "S-Z"])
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
        if not (low + 0.6 <= start <= high - 0.6):
            print("REFUSED: %s is within 0.6 mm of its limits: nothing moved" % args.axis)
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

        print("\n=== a) tiny moves (0.02 mm) back and forth, one after the other, until DISABLE (at most 40)")
        watch.poll(600, until=lambda s: s not in ("DISABLE", "MOVING", "RUNNING"))
        in_motion, total, count, state = 0.0, 0.0, 0, None
        for k in range(N_A):
            target = start + (0.02 if k % 2 == 0 else 0.0)
            took, state = watch.move(target)
            count, in_motion, total = count + 1, in_motion + took, total + 0.02
            time.sleep(0.3)
            state = watch.poll(0.6)
            if state == "DISABLE":
                break
        print("RESULT a) %s after %d moves (%.2f mm in all, %.1f s in motion)" % (
            "DISABLE" if state == "DISABLE" else "NOT DISABLE", count, total, in_motion))
        if motor is not None and state == "DISABLE":
            print("    PowerPMAC now: %s" % json.dumps(low_level(gw, box, motor)))
        if state == "DISABLE":
            began = time.time()
            state = watch.poll(600, until=lambda s: s not in ("DISABLE",))
            print("RESULT a) DISABLE for %.1f s, then %s" % (time.time() - began, state))

        print("\n=== b) one move of 0.5 mm (and back), STANDBY before")
        for target in (start + 0.5, start):
            took, state = watch.move(target)
            state = watch.poll(2.0)
            began = time.time()
            if state == "DISABLE":
                state = watch.poll(600, until=lambda s: s not in ("DISABLE",))
            print("RESULT b) to %.4g: %.1f s in motion; %s%s" % (
                target, took, "DISABLE for %.1f s" % (time.time() - began) if time.time() - began > 0.5 else
                "not DISABLE", ""))

        print("\n=== c) tiny moves (0.02 mm) with 5 s between them (at most 20)")
        count, state = 0, None
        for k in range(N_C):
            target = start + (0.02 if k % 2 == 0 else 0.0)
            watch.move(target)
            count += 1
            state = watch.poll(REST_S)
            if state == "DISABLE":
                break
        print("RESULT c) %s after %d moves with 5 s rests" % ("DISABLE" if state == "DISABLE" else "NOT DISABLE",
                                                               count))
        if state == "DISABLE":
            began = time.time()
            state = watch.poll(600, until=lambda s: s not in ("DISABLE",))
            print("RESULT c) DISABLE for %.1f s" % (time.time() - began))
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
