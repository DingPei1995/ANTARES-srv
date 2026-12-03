# -*- coding: utf-8 -*-
"""
Map/Cut points made by the SOLEIL ScanServer i12-m-c00/ex/scan.1, as COOX does
(config/acquisition.json  "scanserver": {"points_by": "scanserver"}; default "python").

What COOX does (Multi_ARPES_DeflX.moml, actor PreConfiguredScan "root/GS/FS/LineScan_FS_MBS_DeflX"),
and what the read-only monitor saw on scan.1 while COOX measured (2026-11-12 17:51):
    actuators   ["i12-m-cx1/ex/mbs/deflx"]
    sensors     mbs/escalemin, escalemult, escalemax, xscalemin, xscalemult, xscalemax,
                mbs-parser/escale, mbs-parser/xscale, mbs/image32
    timebases   ["i12-m-cx1/ex/mbs"]          (the ScanServer sends Start to the MBS and waits)
    actuatorsDelay 2.0, scanType 1, recordData True, dataRecorderPartialMode True
The ScanServer moves DeflX, triggers the MBS and hands every point to the data recorder: the NeXus file
then holds the cut of every DeflX point, exactly as with COOX.

This module writes the same configuration itself (no Salsa / Passerelle), then sends Start and follows
the scan. Checked read-only on scan.1 while COOX made a Map (Run_Beamline_Check.bat, 2026-11-24):
  - the attributes are DevString SPECTRUM (actuators, sensors, timebases), DevDouble IMAGE (trajectories,
    one row per actuator), DevDouble SPECTRUM (integrationTimes, one per point), all writable; commands
    Start, Abort, Pause, Resume, Clean exist
  - COOX writes integrationTimes = 1.0 for every point: the MBS timebase acquires Frames x NoScans itself
  - pointNumber = number of points DONE: it goes +1 exactly when the MBS cut ends (RUNNING -> STANDBY);
    scanCompletion = pointNumber / points; the next cut starts actuatorsDelay (2 s) later
  - the RecordingManager does nothing per point (the ScanServer records the points itself)
NOT VERIFIED: that writing this configuration and Start from this program behaves as with COOX.

While the ScanServer runs, this program only READS: State / pointNumber of scan.1 and Image32 of the
analyser (for the Data viewer). STOP of the scan sends Abort to the ScanServer.
"""
import time

DEFAULT = {
    "device": "i12-m-c00/ex/scan.1",
    "attributes": {"actuators": "actuators", "sensors": "sensors", "timebases": "timebases",
                   "trajectories": "trajectories", "integration_times": "integrationTimes",
                   "run_name": "runName", "actuators_delay": "actuatorsDelay", "point_number": "pointNumber",
                   "record_data": "recordData"},
    "commands": {"start": "Start", "abort": "Abort"},
    "busy_states": ["RUNNING", "MOVING"],
    "start_grace_s": 5.0,
    "timeout_s": 14400,
}


def spec_of(config):
    spec = dict(DEFAULT, **(config.get("scanserver") or {}))
    spec["attributes"] = dict(DEFAULT["attributes"], **((config.get("scanserver") or {}).get("attributes") or {}))
    spec["commands"] = dict(DEFAULT["commands"], **((config.get("scanserver") or {}).get("commands") or {}))
    return spec


def uses_scanserver(config, scan_id):
    """True when the points of this scan are made by the ScanServer: scanserver.scans.<id>.points_by, else
    scanserver.points_by (both default "python"); only for the scans configured in scanserver.scans."""
    spec = config.get("scanserver") or {}
    line = (spec.get("scans") or {}).get(scan_id)
    if not isinstance(line, dict):
        return False
    if (config.get("_mode") or {}).get("mode", "tango") != "tango":
        return False                                    # direct mode: the MBS is not a Tango timebase
    return str(line.get("points_by", spec.get("points_by", "python"))).lower() == "scanserver"


def run_line(ctx, scan_id, values, integration_s, on_point):
    """One line of points by the ScanServer: actuator through `values`, `integration_s` per point.
    on_point(k, value, image, energies, angles) is called when point k (0-based) is finished.
    Honours Stop (Abort) of the scan. Returns the number of points seen."""
    spec = spec_of(ctx.config)
    line = (spec.get("scans") or {})[scan_id]
    device, attrs, cmds = spec["device"], spec["attributes"], spec["commands"]
    n = len(values)
    if line.get("integration_time_s") is not None:     # as COOX: 1.0 (the MBS timebase times itself)
        integration_s = float(line["integration_time_s"])
    writes = [(attrs["actuators"], list(line["actuators"])),
              (attrs["sensors"], list(line["sensors"])),
              (attrs["timebases"], list(line["timebases"])),
              (attrs["trajectories"], [list(map(float, values))] * len(line["actuators"])),
              (attrs["integration_times"], [float(integration_s)] * n)]
    if line.get("actuators_delay") is not None:
        writes.append((attrs["actuators_delay"], float(line["actuators_delay"])))
    if line.get("run_name"):
        writes.append((attrs["run_name"], line["run_name"]))
    if attrs.get("record_data"):                        # always False: COOX may have left it True; the SOLEIL
        writes.append((attrs["record_data"], False))    # data recorder is not used (the NeXus file is ours)
    for attribute, value in writes:
        ctx.checkpoint()
        shown = value if not isinstance(value, list) or len(value) <= 6 else "%s ... (%d values)" % (value[:3], len(value))
        if ctx._act("ScanServer: %s = %s   (%s)" % (attribute, shown, device)):
            ctx.gateway.write_attribute(device, attribute, value)
    if not ctx._act("ScanServer: %s, %d points of %g s   (%s)" % (cmds["start"], n, integration_s, device)):
        for k, value in enumerate(values):              # dry run: the points are only counted
            on_point(k, value, None, None, None)
        return n
    ctx.gateway.command(device, cmds["start"])
    busy = set(spec["busy_states"])
    started, seen_busy, reported = time.time(), False, 0
    deadline = started + float(spec["timeout_s"])
    period = float(ctx.config.get("analyser", {}).get("live_image_period_s", 1.0))
    last_frame = 0.0
    analyser = ctx.config.get("analyser", {})
    while True:
        if ctx.manager._stop.is_set() or ctx.manager.beam_is_down():     # beam loss: the line is measured again
            try:
                ctx.gateway.command(device, cmds["abort"])
            except Exception as exc:
                ctx.say("ScanServer Abort failed: %s" % str(exc).splitlines()[0])
            ctx.analyser.abort()
            break
        state = ctx.gateway.read_state(device)[0]
        if state in ("FAULT", "ALARM") and not seen_busy and time.time() - started > spec["start_grace_s"]:
            raise RuntimeError("ScanServer state %s: %s" % (state, ctx.gateway.read_state(device)[1]))
        if state in busy:
            seen_busy = True
        try:
            number = int(ctx.gateway.read_attribute(device, attrs["point_number"])["value"] or 0)
        except Exception:
            number = reported
        # pointNumber = points done (beamline 2026-11-24); before the scan is seen running it may still
        # hold the last scan's count, so it is only trusted once the scan runs
        finished = (number if state in busy else n) if seen_busy else 0
        while reported < min(finished, n):
            _wait_cut_end(ctx, analyser)                # the counter can step up to ~1 s before the MBS state
            image, energies, angles = _image(ctx, analyser)
            on_point(reported, values[reported], image, energies, angles)
            reported += 1
        if state in busy and time.time() - last_frame >= period:
            last_frame = time.time()
            image, energies, angles = _image(ctx, analyser)
            if image is not None:
                ctx.manager._frame(image, energies, angles)
        if not state in busy and (seen_busy or time.time() - started > spec["start_grace_s"]):
            break
        if time.time() > deadline:
            raise RuntimeError("ScanServer did not finish within %s s" % spec["timeout_s"])
        time.sleep(0.2)
    return reported


def _wait_cut_end(ctx, analyser, timeout=1.5):
    """Until the analyser is no longer RUNNING (its cut is complete), at most `timeout` s: the next cut
    starts 2 s (actuatorsDelay) after the end, so the image read just after is the finished one."""
    busy = set(analyser.get("busy_states", ["RUNNING"]))
    end = time.time() + timeout
    while time.time() < end:
        try:
            if ctx.gateway.read_state(analyser["device"])[0] not in busy:
                return
        except Exception:
            return
        time.sleep(0.1)


def _image(ctx, analyser):
    """The analyser cut as it is now (read only), with its axes; (None, None, None) if unreadable."""
    try:
        image = ctx.gateway.read_attribute(analyser["device"], analyser["attributes"]["image"])["value"]
        energies, angles = ctx.analyser.axes() if hasattr(ctx.analyser, "axes") else (None, None)
        return image, energies, angles
    except Exception:
        return None, None, None
