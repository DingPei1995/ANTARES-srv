"""Server test (2026-12-16): the M1A correction from the photodiode (acquisition/position_lock.py) on the beamline.
THIS TEST MOVES M1A (by at most a few hundred UU), then puts it back where it was.

Run by tools/test_m1a_lock.sh (double-click), in programs/python_control with site/ on the path. It uses the SAME code
as a scan with "Keep the beam intensity constant (M1A correction from the photodiode)" ticked:

1. the beam: the front end state and ring current (position_lock.beam_state: no beam -> the test moves nothing and
   says so: this is also the test of "beam down: M1A must not move");
2. the readings now: M1A, both diodes, the ring current (the diode used: position_lock.m1a.diode);
3. the reference, as at the first point of a scan: M1A one probe_step down and up (the side of the peak), back, the
   diode read (PositionLock._m1a_reference);
4. a heated mirror is imitated: M1A moved by --offset UU (default 40); the diode change is read;
5. the regular check (PositionLock._m1a): corrected only when the change is beyond the tolerance (5 %); if it was
   not, a correction is forced anyway (test only) so the short M1A scan and the target can be seen;
6. the result: M1A found against M1A before the offset (it should come back close to it), the diode against the
   reference;
7. M1A back to where it was at the start, read back.
Every line of the correction (as in a scan log) is in the report. Refused when the access switch is READ or a scan
runs (the scan lock is held during the test). ANTARES_TEST_SIMULATE=1: the simulation backend, with a made-up diode
that follows M1A (checks the tool only).
"""
import argparse
import json
import math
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


def simulated_diode(gw, config):
    """Simulation only: the diode follows M1A (a peak at M1A 0, 150 UU wide), the front end open at 450 mA."""
    backend = gw.backend
    m1a = config["motors"]["axes"]["M1A"]
    diodes = {(v["device"].lower(), v["attribute"].lower()) for v in config["diodes"].values() if isinstance(v, dict)}
    fe = config["beam_loss"]["front_end"]
    backend._state[fe["device"].lower()] = "OPEN"
    backend._written[(fe["device"].lower(), fe["current_attribute"].lower())] = 450.0
    backend._written[("ans/ca/machinestatus", "current")] = 450.0
    backend._written[(m1a["device"].lower(), m1a["attribute"].lower())] = 60.0
    read = backend.read_attribute
    write = backend.write_attribute

    def read_attribute(device, attribute):
        if (device.lower(), attribute.lower()) in diodes:
            position = float(backend._written.get((m1a["device"].lower(), m1a["attribute"].lower()), 0.0))
            return {"value": 9e-7 * math.exp(-(position / 150.0) ** 2), "quality": "VALID", "unit": "A"}
        return read(device, attribute)

    def write_attribute(device, attribute, value):
        write(device, attribute, value)
        with backend._lock:
            backend._moving.pop(device.lower(), None)
    backend.read_attribute, backend.write_attribute = read_attribute, write_attribute


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--offset", type=float, default=40.0, help="M1A offset imitating the heated mirror (UU)")
    args = parser.parse_args(argv)
    from acquisition import engine, position_lock, scan_lock
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    if access_is_read() and not SIMULATE:
        print("REFUSED: the access switch is on READ (Access switch icon): this test moves M1A. Nothing sent.")
        return 2
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    if SIMULATE:
        settings.update(read_only=False, allow_unlock_in_ui=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(False)                                     # write access from the switch (site/sitecustomize.py)
    config = engine.load_config()
    if SIMULATE:
        simulated_diode(gw, config)
        config["position_lock"]["m1a"]["settle_s"] = 0.0
    spec = position_lock.config_of(config)["m1a"]
    if abs(args.offset) > float(spec["max_change"]):
        print("REFUSED: --offset %g is more than one correction may move (max_change %g UU)" % (args.offset,
                                                                                               float(spec["max_change"])))
        return 2
    token = None
    if not SIMULATE:
        try:
            token = scan_lock.acquire("M1A correction test (tools/test_m1a_lock.sh)", program="M1A correction test")
        except scan_lock.LockHeld as exc:
            print("REFUSED: a scan runs (%s): nothing sent; try again when it has finished." % exc)
            return 2
    manager = engine.ScanManager(gw, config)
    printed = [0]

    def show_log():
        lines = manager._status["log"]
        for line in lines[printed[0]:]:
            print("    log: %s" % line)
        printed[0] = len(lines)
    ctx = engine.ScanContext(manager, gw, config, None, False)
    ctx.scan_id = "m1a_lock_test"
    lock = position_lock.PositionLock(manager, True, None)
    axis = spec["axis"]
    start = None
    try:
        print("=== 1. The beam (read here, as before every M1A check of a scan)")
        ok, why = lock.beam_state(ctx)
        print("beam: %s (%s)" % ("YES" if ok else "NO", why))
        if not ok:
            print("NO BEAM: as in a scan, the M1A correction does NOTHING now (no reference, M1A not moved).")
            print("RESULT: beam-down protection seen (nothing moved). Run the test again with beam for the correction.")
            return 0
        print("\n=== 2. The readings now")
        start = lock._read_m1a(ctx)
        ctx.positions[axis] = start
        print("M1A = %.6g UU" % start)
        for key, diode in sorted((k, v) for k, v in config["diodes"].items() if isinstance(v, dict)):
            try:
                print("diode %s (%s) = %s A" % (key, diode.get("label", ""),
                                                gw.read_attribute(diode["device"], diode["attribute"])["value"]))
            except Exception as exc:                            # noqa: BLE001
                print("diode %s NOT READ: %s" % (key, exc))
        norm = spec.get("normalise") or {}
        if norm.get("device"):
            try:
                print("ring current (%s/%s) = %s mA" % (norm["device"], norm["attribute"],
                                                        gw.read_attribute(norm["device"], norm["attribute"])["value"]))
            except Exception as exc:                            # noqa: BLE001
                print("ring current NOT READ: %s" % exc)
        print("used: diode %s%s, %d readings averaged; tolerance %g %%, short scan %d x %g UU, at most %g UU per "
              "correction" % (spec["diode"], " / ring current" if norm.get("device") else "", int(spec["reads"]),
                              100 * float(spec["tolerance"]), int(spec["probe_points"]), float(spec["probe_step"]),
                              float(spec["max_change"])))

        print("\n=== 3. The reference (as at the first point of a scan: M1A +-%g UU for the side of the peak)"
              % float(spec["probe_step"]))
        t0 = time.time()
        lock._m1a_reference(ctx, manager.current_photon_energy())
        show_log()
        if lock.m1a_ref is None:
            print("NO REFERENCE (see the log above): M1A back to the start")
            return 1
        print("reference = %.5g, slope %+d, %.1f s" % (lock.m1a_ref, lock.m1a_slope, time.time() - t0))

        print("\n=== 4. A heated mirror imitated: M1A %+g UU" % args.offset)
        lock._move_m1a(ctx, start + args.offset)
        value = lock._diode(ctx)
        change = None if value is None else value / lock.m1a_ref - 1.0
        print("M1A = %.6g, diode = %s (%s from the reference)" % (
            lock._read_m1a(ctx), value, "not read" if change is None else "%+.1f %%" % (100 * change)))

        print("\n=== 5. The regular check (corrects beyond +-%g %%)" % (100 * float(spec["tolerance"])))
        lock.m1a_last = 0.0
        events = len(lock.events)
        t0 = time.time()
        lock._m1a(ctx)
        show_log()
        if len(lock.events) == events:
            print("not corrected by the regular check (within the tolerance, or see the log); forcing a correction "
                  "(TEST ONLY) to see the short M1A scan:")
            lock._m1a_correct(ctx, change if change is not None else 0.0)
            show_log()
        print("correction time %.1f s" % (time.time() - t0))

        print("\n=== 6. Result")
        found = lock._read_m1a(ctx)
        value = lock._diode(ctx)
        print("M1A before the offset %.6g, with the offset %.6g, after the correction %.6g (%+.6g from the start)"
              % (start, start + args.offset, found, found - start))
        print("diode after the correction: %s (%s from the reference)" % (
            value, "not read" if value is None else "%+.1f %%" % (100 * (value / lock.m1a_ref - 1.0))))
        for event in lock.events:
            print("event: %s" % json.dumps({k: v for k, v in event.items() if k not in ("scan",)}))
        good = value is not None and abs(value / lock.m1a_ref - 1.0) <= float(spec["tolerance"])
        print("RESULT: %s" % ("the diode is back within the tolerance of the reference" if good else
                              "the diode is NOT back within the tolerance (see above)"))
        return 0 if good else 1
    except Exception:                                           # noqa: BLE001 (in the report)
        traceback.print_exc()
        return 1
    finally:
        if start is not None:
            print("\n=== 7. M1A back to the start (%.6g)" % start)
            try:
                lock._move_m1a(ctx, start)
                print("M1A read back: %.6g" % lock._read_m1a(ctx))
            except Exception as exc:                            # noqa: BLE001
                print("M1A NOT PUT BACK: %s -- set it to %.6g by hand (ATK / COOX)" % (exc, start))
        if token:
            scan_lock.release(token)


if __name__ == "__main__":
    sys.exit(main())
