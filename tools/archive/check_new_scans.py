"""Server test (2026-11-30): the new scans of Data acquisition on the REAL positions, read only.

Run by tools/archive/test_new_scans.sh (desktop icon "ANTARES server test"), in programs/python_control with site/ on the path.
Nothing is sent to the beamline: the gateway is read only (--read-only always wins) and every scan is a DRY RUN.

    1. positions now, the stage calibrations, the optic in use (ANTARES_OPTIC = ZP / Capillary, asked by the .sh)
    2. the analyser's detector window (slices, channels) used for the size of 2D scans
    3. Rotation scan S-Rn and S-Rz around the angles now: the S-T / S-N / S-Z it computes per angle (same sample
       point), the anti-collision result; dry runs
    4. Motor scan 1D (S-T around now) and 2D (PI X x PI Y, cuts kept: the size check); dry runs
    5. SigRay vs MCP (PI X x PI Z around now): dry run
    6. the MCP camera (i12-m-cx0/dt/vg.1-lima), read only: state, exposure, currentFrame twice, image (type, shape,
       sum, max): can the scan read the MCP intensity this way?

ANTARES_TEST_SIMULATE=1: the simulation backend (tests of this repository).
"""
import os
import sys
import time
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
OPTIC = os.environ.get("ANTARES_OPTIC") or ""


def section(title):
    print("\n=== %s" % title, flush=True)


def safe(what, call):
    try:
        return call()
    except Exception as exc:                                    # noqa: BLE001 (a test reports, it never stops)
        print("  %s: ERROR %s: %s" % (what, type(exc).__name__, str(exc).strip().splitlines()[0][:300]))
        return None


def main():
    from acquisition import engine, preflight
    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from ui.app import _load_data

    settings = settings_module.load(["--simulate" if SIMULATE else "--tango", "--read-only"])
    gateway = make_gateway(settings, _load_data())
    print("backend %s, host %s, READ ONLY: %s" % (gateway.backend.name, getattr(gateway.backend, "host", "?"),
                                                  gateway.read_only))
    if not gateway.read_only:
        print("NOT READ ONLY: stopped (this test must send nothing)")
        return 1
    manager = engine.ScanManager(gateway)
    config = manager.config
    optic = OPTIC if OPTIC in preflight.OPTICS else preflight.settings(config)["optic"]

    section("1. Positions now, calibration, optic")
    now = preflight.read_positions(gateway, config, ["PI Z", "CAP X", "ZP X", "ZP Z", "OSA S"])
    for axis in sorted(now):
        print("  %-6s %12.4f" % (axis, now[axis]))
    missing = sorted(set(preflight.MODEL_AXES) - set(now))
    print("  not read: %s" % (", ".join(missing) or "none"))
    print("  optic used for the checks: %s (%s)" % (optic, "chosen" if OPTIC else "config collision_check.optic"))
    stage = safe("stage model", lambda: preflight.Stage(optic, now))
    if stage is not None:
        print("  %s" % stage.describe())
        hits = safe("collision now", lambda: stage.collisions({}))
        print("  collision at the positions NOW (model): %s" % (", ".join(hits) if hits else "none"))

    print("  Cap Rz (Galil motor CAP-MT-RZ, axis CAP RZ):")
    for device in ("i12-m-cx1/op/cap-mt-rz", "i12-cm-cx1/op/cap-mt-rz", "i12-m-cx1/op/cap_rz"):
        state = safe(device, lambda d=device: gateway.read_state(d))
        position = safe(device + "/position", lambda d=device: gateway.read_attribute(d, "position")["value"])
        if state is not None or position is not None:
            print("    %-26s state %s, position %s" % (device, state, position))

    section("2. Analyser detector window (size of 2D scans)")
    slices, channels = preflight.detector_now(gateway, config)
    print("  NoSlices %s (angle), energy channels (NoSteps) %s" % (slices, channels))

    def dry(scan_id, params, title):
        print("--- %s" % title)
        print("  parameters: %s" % ", ".join("%s=%s" % (k, v) for k, v in params.items() if k != "regions"))
        try:
            manager.start(scan_id, params, dry_run=True)
        except engine.ScanError as exc:
            print("  REFUSED before the start:\n    " + str(exc).replace("\n", "\n    "))
            return None
        end = time.time() + 120
        while manager.is_busy() and time.time() < end:
            time.sleep(0.1)
        status = manager.status()
        print("  dry run: %s - %s" % (status["state"], status["message"][:200]))
        for line in status.get("log") or []:
            if "checked before the start" in line or "same sample point" in line:
                print("  " + line[:600])
        listing = manager.dry_run_list()
        if listing and os.path.exists(listing):
            lines = open(listing, encoding="utf-8").read().splitlines()
            print("  first actions (%d in all):" % len(lines))
            for line in lines[1:9]:
                print("    " + line[:160])
        return status

    region = [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0,
               "step_time_ms": 100, "n_scans": 1}]

    section("3. Motor scans on S-Rn / S-Rz (rotation, the sample point kept) around the angles now (dry runs)")
    for axis, span, step in (("S-Rn", 20.0, 5.0), ("S-Rz", 6.0, 2.0)):
        a0 = now.get(axis)
        if a0 is None:
            print("--- %s not read: skipped" % axis)
            continue
        params = {"x_axis": axis, "x_from": round(a0, 3), "x_to": round(a0 + span, 3), "x_step": step,
                  "keep_point": True, "optic": optic, "keep": "EDC", "regions": region}
        if stage is not None:
            targets = safe("trajectory", lambda: stage.tracking(axis, preflight.angles(a0, a0 + span, step)))
            if targets:
                print("--- %s %.3f -> %.3f: S-T / S-N / S-Z computed to keep the sample point" % (axis, a0, a0 + span))
                for t in targets:
                    print("    %s %8.3f   S-T %8.4f   S-N %8.4f   S-Z %8.4f" % (axis, t[axis], t["S-T"], t["S-N"],
                                                                         t["S-Z"]))
        dry("motor_scan", params, "Motor scan on %s (keep the sample point), dry run" % axis)

    section("4. Motor scans (dry runs)")
    if now.get("S-T") is not None:
        st = now["S-T"]
        dry("motor_scan", {"x_axis": "S-T", "x_from": round(st - 0.1, 4), "x_to": round(st + 0.1, 4), "x_step": 0.1,
                           "keep": "EDC", "optic": optic, "regions": region}, "Motor scan 1D: S-T now +- 0.1 mm, EDC")
    dry("motor_scan", {"x_axis": "PI X", "x_from": 0, "x_to": 300, "x_step": 10, "y_axis": "PI Y", "y_from": 0,
                       "y_to": 300, "y_step": 10, "keep": "E vs K (image)", "optic": optic, "regions": region},
        "Motor scan 2D: PI X x PI Y 0..300 step 10 (961 points), cuts kept: the size check")

    section("5. SigRay vs MCP (dry run)")
    pix, piz = now.get("PI X"), now.get("PI Z")
    if pix is None or piz is None:
        print("--- PI X / PI Z not read: the default ranges of the window are used")
        pix, piz = 150.0, 150.0
    dry("sigray_mcp", {"x_axis": "PI X", "x_from": round(pix - 10, 2), "x_to": round(pix + 10, 2), "x_step": 10,
                       "y_axis": "PI Z", "y_from": round(piz - 10, 2), "y_to": round(piz + 10, 2), "y_step": 10,
                       "optic": "Capillary"}, "SigRay vs MCP: PI X x PI Z now +- 10, 3 x 3 points")

    section("6. The MCP camera, read only")
    mcp = dict(config.get("mcp") or {})
    camera = mcp.get("camera", "i12-m-cx0/dt/vg.1-lima")
    print("  camera %s (config mcp, verified: %s)" % (camera, mcp.get("verified")))
    print("  state: %s" % (safe("state", lambda: gateway.read_state(camera)),))
    for name in ("exposureTime", "acquisitionMode", "triggerMode", "nbFrames", "frameRate", "roiX", "roiY",
                 "roiWidth", "roiHeight", "detectorWidthMax", "detectorHeightMax", "detectorPixelDepth"):
        value = safe(name, lambda n=name: gateway.read_attribute(camera, n)["value"])
        if value is not None:
            print("  %-20s %r" % (name, value))
    frame = mcp.get("frame_attribute", "currentFrame")
    first = safe(frame, lambda: gateway.read_attribute(camera, frame)["value"])
    time.sleep(2.0)
    second = safe(frame, lambda: gateway.read_attribute(camera, frame)["value"])
    print("  %s: %s, 2 s later %s  -> %s" % (frame, first, second,
                                             "frames ARRIVE (the camera runs)" if (first is not None and second is not None
                                                                                   and second != first)
                                             else "no new frame (camera stopped? the scan sends Start first)"))
    image = safe("image", lambda: gateway.read_attribute(camera, mcp.get("image_attribute", "image"))["value"])
    if image is not None:
        try:
            import numpy as np
            arr = np.asarray(image)
            print("  image: type %s, dtype %s, shape %s, sum %.6g, max %.6g, min %.6g" % (
                type(image).__name__, arr.dtype, arr.shape, float(arr.sum()), float(arr.max()), float(arr.min())))
            from acquisition.scans import SigRayMcpScan
            print("  MCP intensity as the scan computes it (whole image): %s" % (SigRayMcpScan.intensity(image, None),))
        except Exception as exc:                                # noqa: BLE001
            print("  image: %s (%s)" % (type(image).__name__, exc))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
