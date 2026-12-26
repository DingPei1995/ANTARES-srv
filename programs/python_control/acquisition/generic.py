# -*- coding: utf-8 -*-
"""
THE scan of the Data acquisition program, as the SOLEIL ScanServer: every scan window (Motor scan, Map/Cut, Photon
Energy, SPEM, Focus, Beamline Alignment, SigRay vs MCP) only fills a Plan from its own form (scans.py); this module
runs it (execute) and checks it before the start (preflight). One loop, one set of checks for all of them.

A Plan is:
    axes        0, 1 or 2 actuators (X slow, Y fast): any motor of config/acquisition.json, the analyser deflector
                "DeflX" or the photon energy "hv". The values may depend on the energy region (Map/Cut: DeflX range
                per region). A rotation axis (S-Rn, S-Rz) with Plan.tracking keeps the sample point on the beam:
                S-T / S-N / S-Z follow the angle (QuickAlignment, preflight.Stage.tracking).
    outer       optional outer loop: one item per sample position (Map/Cut table) or per photon energy (SigRay: with
                the MCP exposure time of that energy); an item moves / sets things, says a line, adds fields to the
                points, and may restrict the regions (Map/Cut: region "Sample position").
    sensor      "mbs" (the analyser: energy regions, kept per point: E vs K cut / EDC / total; regions either OUTSIDE
                the points - one region configured, then all its points: Map/Cut and every 2D scan - or INSIDE -
                at every point each region in turn, configured only when it changes: Photon Energy, 1D scans),
                "mcp" (the MCP of the CX0 camera, sum of its image or of a ROI), "attributes" (Tango attributes
                read after a dwell time, e.g. the photodiodes of the beamline alignment) or "detectors" (only the
                extras below, after a dwell time: the Beamline scan without the analyser).
    extras      what is read at every point besides the sensor (Beamline scan, staff): {"mcp": bool, "mcp_label",
                "attributes": {label: {"device", "attribute"}}, "names": {label: Tango name}, "primary": label}:
                into the point's "series" (the Data viewer's curves / images) and "recorded" (the NeXus file:
                one data_NN each, long_name = the Tango attribute).
    before      moves made once before everything (SPEM rough image: the piezo stage to its centre).
    recording   kept for the callers; unused since 2026-12-01 (no SOLEIL RecordingManager: the NeXus file is
                written by this program, acquisition/nexus_file.py),
                "commands" (StartRecording, NewFile ... RecordDefaultList, RecordPostAcqList, EndRecording, as the
                beamline alignment) or None.
    post        optional function of the points: the one-line result (beamline alignment: the peak).

The order of operations of every scan window is the one it had before this module (checked action by action
on dry runs, 2026-11-30), i.e. that of its Passerelle sequence.
"""
import time

from . import preflight

SPECIAL_AXES = ("DeflX", "hv")
ROTATIONS = ("S-Rn", "S-Rz")
KEEP_CHOICES = ["E vs K (image)", "EDC", "Total intensity"]
TOTAL_AND_CUT = "total + cut"                  # SPEM / Focus: the total intensity and the cut, no EDC


def cut_of(result):
    """The 2D part of an analyser result, to put into a point record (the engine moves it to a file)."""
    return {k: result[k] for k in ("image", "energies", "angles", "angle_name") if result.get(k) is not None}


def keep_fields(result, keep):
    """What a point record keeps of an analyser result: the total always, the EDC, the cut (image)."""
    out = {"total": result["total"]}
    if keep in ("E vs K (image)", "EDC"):
        out.update(spectrum=result["spectrum"], axis=result["axis"])
    if keep in ("E vs K (image)", TOTAL_AND_CUT):
        out.update(cut_of(result))
    return out


def combine_slices(image, angles, n):
    """The cut [slice][energy] with its slices (angle rows) combined to n, as saved in the file: the analyser
    itself is left as it is. Adjacent slices are summed (counts kept); when n does not divide the slices, the
    groups differ by one slice and each is scaled to the mean group size, so that no row is brighter for being
    wider. angles [first, step, n] -> the centres of the groups. Fewer slices than n: unchanged."""
    import numpy as np
    arr = np.asarray(image)
    rows = arr.shape[0] if arr.ndim == 2 else 0
    n = int(n or 0)
    if rows == 0 or n < 1 or n >= rows:
        return image, angles
    if rows % n == 0:
        group = rows // n
        out = arr.reshape(n, group, arr.shape[1]).sum(axis=1)
    else:
        edges = np.round(np.linspace(0, rows, n + 1)).astype(int)
        sums = np.add.reduceat(arr.astype(float), edges[:-1], axis=0)
        out = sums / np.diff(edges)[:, None] * (float(rows) / n)
    new_angles = angles
    if angles is not None and len(angles) == 3 and angles[1] is not None:
        first, step = float(angles[0]), float(angles[1])
        edges = np.round(np.linspace(0, rows, n + 1))
        centres = first + step * ((edges[:-1] + edges[1:] - 1) / 2.0)
        new_angles = [float(centres[0]), step * rows / float(n), n]
    return out, new_angles


def axis_label(axis):
    if axis in ROTATIONS:
        return "%s (deg)" % axis
    return {"DeflX": "DeflX (deg)", "hv": "Photon energy (eV)"}.get(axis, axis)


class Axis(object):
    """One actuator. values: a list, or a function of the region (Map/Cut: DeflX per region)."""

    def __init__(self, name, values, label=None):
        self.name, self._values = name, values
        self.label = label or axis_label(name)

    def values(self, region=None):
        return self._values(region) if callable(self._values) else self._values

    @property
    def is_motor(self):
        return self.name not in SPECIAL_AXES


def exit_slit_spec(config):
    """energy_dependent_scans.exit_slit of config/acquisition.json: the horizontal exit slit during the scans that
    change the photon energy (owner, 2026-12-03)."""
    return (config.get("energy_dependent_scans") or {}).get("exit_slit") or {}


def exit_slit_for(spec, hv):
    """The exit slit aperture at the photon energy hv: (value, note). "points" [[hv (eV), slit], ...], measured
    at a few photon energies: linear interpolation between them; one point: that constant; outside the measured
    range the nearest end point (kept, with a note: no extrapolation). No points: (None, note): the scan keeps
    the aperture read before it (ScanContext.read_exit_slit), a constant."""
    points = sorted((float(e), float(v)) for e, v in (spec.get("points") or []))
    if not points:
        return None, "no slit values: the aperture read before the scan is kept"
    hv = float(hv)
    if len(points) == 1:
        return points[0][1], "one slit value: constant"
    if hv <= points[0][0] or hv >= points[-1][0]:
        end = points[0] if hv <= points[0][0] else points[-1]
        note = None if hv == end[0] else "%.1f eV outside the measured slit values (%.1f-%.1f eV): the value at " \
            "%.1f eV is kept" % (hv, points[0][0], points[-1][0], end[0])
        return end[1], note
    for (e0, v0), (e1, v1) in zip(points, points[1:]):
        if e0 <= hv <= e1:
            return v0 + (v1 - v0) * (hv - e0) / (e1 - e0), None


def exit_slit_says(config, energies):
    """One line of the scan log: what the exit slit aperture does during this energy-dependent scan."""
    spec = exit_slit_spec(config)
    name = spec.get("label", "Exit slit aperture")
    points = spec.get("points") or []
    if not points:
        return "%s: kept at its reading before the scan (constant; no measured values in " \
               "energy_dependent_scans.exit_slit)" % name
    if len(points) == 1:
        return "%s: constant %s %s" % (name, points[0][1], spec.get("unit", ""))
    values = [exit_slit_for(spec, e)[0] for e in energies or []]
    text = "%s follows hv (linear between %d measured values)" % (name, len(points))
    if values:
        text += ": %.4g to %.4g %s" % (min(values), max(values), spec.get("unit", ""))
    return text.strip()


class Plan(object):
    def __init__(self, scan_id, axes=(), sensor="mbs", regions=(), keep="E vs K (image)", detector=None,
                 region_loop="inside", outer=None, before=None, deflx=None, tracking=None, optic=None,
                 recording="standard", warn_energies=None, says=(), mcp=None, roi=None, attributes=None,
                 dwell_s=None, acquire_xy=False, post=None, size_regions=None, saved_slices=None,
                 follow_energy=False, extras=None, region_at=None):
        self.scan_id, self.axes, self.sensor = scan_id, list(axes), sensor
        self.regions = list(regions)            # [(region number, region dict), ...]
        self.keep, self.detector, self.region_loop = keep, detector, region_loop
        self.outer = outer                      # [{"say", "moves": [(axis, value)], "hv", "exposure_ms", "record",
        self.before = dict(before or {})        #   "regions": [(n, region)]}, ...] or None
        self.deflx, self.tracking, self.optic = deflx, tracking, optic
        self.recording, self.warn_energies, self.says = recording, warn_energies, list(says)
        self.mcp, self.roi, self.attributes, self.dwell_s = mcp, roi, attributes, dwell_s
        self.acquire_xy, self.post = acquire_xy, post
        self.size_regions = size_regions        # regions for the size estimate of a 2D scan (default: regions)
        self.saved_slices = saved_slices        # the slices of each cut combined to this many before saving
        self.follow_energy = follow_energy      # an energy-dependent scan: the exit slit aperture follows hv (exit_slit_for)
        self.extras = extras                    # read at every point besides the sensor (Beamline scan)
        # region_at(region, x) -> (the region at the value x of the first axis, {fields for the point record}):
        # Photon Energy, the energy window following hv (scans.PhotonEnergyScan). None: the regions as given
        self.region_at = region_at

    @property
    def uses_mcp(self):
        return self.sensor == "mcp" or bool((self.extras or {}).get("mcp"))

    @property
    def two_d(self):
        return len(self.axes) == 2

    def outer_items(self):
        return self.outer if self.outer is not None else [{}]

    def count(self):
        n = 0
        for item in self.outer_items():
            regions = item.get("regions", self.regions) if self.sensor == "mbs" else [(1, None)]
            if self.sensor == "mbs" and (self.region_loop == "outside" or self.two_d):
                for _, region in regions:
                    n += _grid_size(self.axes, region)
            else:
                n += _grid_size(self.axes, None) * max(1, len(regions))
        return n


    def acquisition_seconds(self):
        """The time spent measuring (without the moves): analyser cuts (step time x Nb scans), dwell times."""
        total = 0.0
        for item in self.outer_items():
            if self.sensor == "mbs":
                regions = item.get("regions", self.regions)
                if self.region_loop == "outside" or self.two_d:
                    total += sum(_grid_size(self.axes, r) * _region_seconds(r) for _, r in regions)
                else:
                    total += _grid_size(self.axes, None) * sum(_region_seconds(r) for _, r in regions)
            elif self.sensor in ("attributes", "detectors"):
                total += _grid_size(self.axes, None) * float(self.dwell_s or 0)
                if self.uses_mcp:
                    exposure = item.get("exposure_ms") or (self.mcp or {}).get("default_exposure_ms", 100.0)
                    total += _grid_size(self.axes, None) * 2 * float(exposure) / 1000.0
            else:
                exposure = item.get("exposure_ms") or (self.mcp or {}).get("default_exposure_ms", 100.0)
                total += _grid_size(self.axes, None) * 2 * float(exposure) / 1000.0
        return total


def sweep_steps(region):
    """The energy steps of one sweep: Swept, |High - Low| / Step + 1 (the analyser's own TotSteps may add the energy
    width of the detector: compared in the scan log, 'analyser ... (set ...)'); Fixed: 1 (one exposure)."""
    region = region or {}
    mode = str(region.get("mode") or "").strip().lower()
    swept = mode == "swept" or (not mode and region.get("swept"))
    if not swept:
        return 1
    try:
        low, high, step = float(region["low_energy"]), float(region["high_energy"]), abs(float(region["energy_step"]))
    except (KeyError, TypeError, ValueError):
        return 1
    return int(round(abs(high - low) / step)) + 1 if step > 0 else 1


def region_seconds(region):
    """How long one cut of the region lasts (owner 2026-12-16: Fixed and Swept differ): the step time (Frames, ms)
    x Nb scans (NoScans) in Fixed; x the energy steps of the sweep in Swept."""
    region = region or {}
    return float(region.get("step_time_ms") or 0) * float(region.get("n_scans") or 1) * sweep_steps(region) / 1000.0


_region_seconds = region_seconds


def grid_of(values):
    """[first, step, n] of a list of scanned values (the whole scan, for the Data viewer: its image has the final
    size from the first point); step 0 for one value."""
    values = list(values)
    if not values:
        return None
    step = (values[-1] - values[0]) / float(len(values) - 1) if len(values) > 1 else 0.0
    return [float(values[0]), step, len(values)]


def _grid_size(axes, region):
    n = 1
    for axis in axes:
        n *= len(axis.values(region))
    return n


def _points(axes, region):
    """[(ix, iy, x, y)] in the scan order (X slow, Y fast); 1D: iy = y = None."""
    xs = axes[0].values(region) if axes else [None]
    ys = axes[1].values(region) if len(axes) > 1 else [None]
    return [(ix, iy, x, y) for ix, x in enumerate(xs) for iy, y in enumerate(ys)]


# ---- the sample point during a rotation ----------------------------------------------------------------------
class Tracking(object):
    """S-T / S-N / S-Z for every angle of a rotation axis, from the positions read when the plan was made."""

    MAX_HEIGHT_MM = 30.0                         # a sample point higher than this above the back face: not on the plate

    def __init__(self, axis, angles, optic, now):
        self.axis, self.now = axis, dict(now)
        self.stage = preflight.Stage(optic, now)
        self.check_on_plate()
        self.targets = {a: t for a, t in zip(angles, self.stage.tracking(axis, angles))}

    def check_on_plate(self):
        """The optic focus must be on the sample plate now, else there is no sample point to keep (srv11 2026-11-30:
        S-N 62, ZP S -20 gave a point 120 mm above the plate, and S-Z 18 mm away after 20 deg)."""
        (u, v, w), _ = self.stage.sample_point()
        plate = self.stage.layout.plate
        if abs(u) > plate.width / 2.0 or abs(v) > plate.height / 2.0 or not -1.0 <= w <= self.MAX_HEIGHT_MM:
            raise preflight.PreflightError(
                "Keep the same sample point: the focus of the optic is NOT on the sample plate now (plate point u %.1f, "
                "v %.1f, height %.1f mm; S-N %s, %s %s).\nBring the sample into the beam and focus it first, or switch "
                "'keep the same sample point' off. The scan was NOT started." % (
                    u, v, w, self.now.get("S-N"), self.stage.optic_axis, self.now.get(self.stage.optic_axis)))

    @staticmethod
    def order(current, target):
        """Move order: S-N first when it goes away from the analyser (+SN), else last."""
        keys = [k for k in target if k != "S-N"]
        if "S-N" not in target:
            return keys
        away = current.get("S-N") is None or target["S-N"] > current["S-N"]
        return (["S-N"] + keys) if away else (keys + ["S-N"])

    def summary(self, angles):
        first, last = self.targets[angles[0]], self.targets[angles[-1]]
        return ("same sample point: S-T %.3f..%.3f, S-N %.3f..%.3f, S-Z %.3f..%.3f mm follow %s (%s)" % (
            first["S-T"], last["S-T"], first["S-N"], last["S-N"], first["S-Z"], last["S-Z"], self.axis,
            self.stage.describe()))


# ---- run ---------------------------------------------------------------------------------------------------------
class _Runner(object):
    def __init__(self, ctx, plan):
        self.ctx, self.plan = ctx, plan
        self.done, self.total = 0, plan.count()
        self.points = []
        self.configured = None
        self.detector_set = False
        self.current = dict(plan.tracking.now) if plan.tracking else {}
        self.exposure = None

    # the actuators
    def set_axis(self, axis, value):
        ctx = self.ctx
        if axis.name == "DeflX":
            ctx.set_deflector_x(value)
        elif axis.name == "hv":
            ctx.set_photon_energy(value)
            if self.plan.follow_energy:
                ctx.set_exit_slit_for(value)
        elif self.plan.tracking and axis.name == self.plan.tracking.axis:
            target = self.plan.tracking.targets[value]
            for name in Tracking.order(self.current, target):
                ctx.move(name, target[name])
            self.current.update(target)
        else:
            ctx.move(axis.name, value)

    def point(self, record):
        self.done += 1
        self.points.append(record)
        self.ctx.point(record, self.done, self.total)

    # the sensors
    def measure(self, region, ix, iy, x, y, record):
        plan, ctx = self.plan, self.ctx
        if plan.sensor == "mbs":
            dwell = (region["step_time_ms"] or 0) / 1000.0
            result = ctx.acquire(dwell_s=dwell, x=x, y=y) if plan.acquire_xy else ctx.acquire(dwell_s=dwell)
            record.update(keep_fields(result, plan.keep))
            if plan.saved_slices and record.get("image") is not None:
                record["image"], record["angles"] = combine_slices(record["image"], record.get("angles"),
                                                                   plan.saved_slices)
        elif plan.sensor == "mcp":
            value = self.mcp_intensity(self.exposure)
            record.update(total=value if value is not None else 0.0, mcp_intensity=value)
        elif plan.sensor == "detectors":                # only the extras, after the dwell time
            ctx.wait(plan.dwell_s)
        else:                                           # Tango attributes after the dwell time
            ctx.wait(plan.dwell_s)
            series = {}
            for name, spec in plan.attributes["items"].items():
                value = ctx.read_value(spec["device"], spec["attribute"])
                record["%s%s" % (plan.attributes.get("prefix", ""), name)] = value
                series[plan.attributes.get("series_label", "%s") % name] = value
            record["series"] = series
            record["total"] = record.get(plan.attributes.get("result")) or 0.0
        if plan.extras:
            self.read_extras(record)
        self.point(record)

    def read_extras(self, record):
        """The extras of the plan at this point (Beamline scan): the MCP, Tango attributes (the photodiodes...).
        Into record["series"] (with the analyser's total), record["recorded"] by Tango name (NeXus data_NN) and
        record["image_of"] (the detector the Data viewer draws as the image of a 2D scan). A value that cannot be
        read is None (NaN in the file) and said once in the scan log."""
        plan, ctx, extras = self.plan, self.ctx, self.plan.extras
        values = {}
        if extras.get("mcp"):
            values[extras.get("mcp_label", "MCP")] = self.mcp_intensity(self.exposure)
        for label, spec in (extras.get("attributes") or {}).items():
            try:
                value = ctx.read_value(spec["device"], spec["attribute"])
                values[label] = float(value) if value is not None else None
            except Exception as exc:                    # noqa: BLE001 (one detector: the scan goes on)
                values[label] = None
                said = self.__dict__.setdefault("_unreadable", set())
                if label not in said:
                    said.add(label)
                    ctx.say("%s (%s/%s) not read: %s" % (label, spec["device"], spec["attribute"], exc))
        series = {}
        if plan.sensor == "mbs" and record.get("total") is not None:
            series[extras.get("analyser_label", "Analyser (total)")] = record["total"]
        series.update(values)
        record["series"] = series
        names = extras.get("names") or {}
        recorded = dict(record.get("recorded") or {})
        recorded.update({names.get(label, label): value for label, value in values.items()})
        record["recorded"] = recorded
        if extras.get("primary"):
            record["image_of"] = extras["primary"]

    def mcp_intensity(self, exposure_ms):
        """Wait for a frame taken entirely after the last move (two new frames of currentFrame, at most
        frame_timeout_s; without currentFrame, twice the exposure time), then sum the image (or the ROI)."""
        ctx, mcp = self.ctx, self.plan.mcp
        if ctx.dry:
            ctx.say("[dry run] wait for two new MCP frames, read %s/%s" % (mcp["camera"], mcp["image_attribute"]))
            return None
        exposure = (exposure_ms or float(mcp.get("default_exposure_ms", 100))) / 1000.0
        try:
            first = ctx.read_value(mcp["camera"], mcp["frame_attribute"])
        except Exception:                               # noqa: BLE001
            first = None
        if first is None:
            ctx.wait(2 * exposure + float(mcp.get("settle_s", 0.1)))
        else:
            end = time.time() + max(float(mcp.get("frame_timeout_s", 5.0)), 4 * exposure)
            while time.time() < end:
                ctx.checkpoint()
                time.sleep(min(0.05, exposure / 4 or 0.05))
                try:
                    now = ctx.read_value(mcp["camera"], mcp["frame_attribute"])
                except Exception:                       # noqa: BLE001
                    now = None
                if now is None or now - first >= 2 or now < first:
                    break
        return intensity(ctx.read_value(mcp["camera"], mcp["image_attribute"]), self.plan.roi)

    # the analyser settings of a region
    def start_region(self, number, region, always=True):
        ctx = self.ctx
        self.region_now = (number, region)
        if always or self.configured != number:
            # the detector window once, before the first acquisition of the scan (each write takes 0.5 s)
            ctx.configure(region, None if self.detector_set else self.plan.detector)
            self.detector_set = True
            self.configured = number
            if always and self.plan.deflx is not None:  # SPEM / Focus: DeflX after the analyser settings
                ctx.set_deflector_x(self.plan.deflx)
        ctx.start_region(number, region)

    def base_record(self, item, ix, iy, x, y, region_number=None, region=None):
        plan, record = self.plan, {}
        record.update(item.get("record") or {})
        if plan.two_d:
            ax, ay = plan.axes
            record.update(ix=ix, iy=iy, x=x, y=y, nx=len(ax.values(None)), ny=len(ay.values(None)),
                          x_label=ax.label, y_label=ay.label)
        elif plan.axes:
            if region_number is not None:
                record["region"] = region_number
            record.update(x=x, x_label=plan.axes[0].label)
            if all(isinstance(v, (int, float)) for v in plan.axes[0].values(region)):
                record["x_grid"] = grid_of(plan.axes[0].values(region))
        if plan.tracking and plan.axes and plan.axes[0].name == plan.tracking.axis and not plan.two_d:
            record.update({k: v for k, v in plan.tracking.targets[x].items() if k in ("S-T", "S-N", "S-Z")})
        return record

    def run(self):
        plan, ctx = self.plan, self.ctx
        for text in plan.says:
            ctx.say(text)
        for axis, value in plan.before.items():
            ctx.move(axis, value)
        if plan.uses_mcp:
            self.start_camera()
        if plan.sensor == "mbs" and plan.region_loop == "inside" and plan.deflx is not None:
            ctx.set_deflector_x(plan.deflx)             # Photon Energy, 1D scans: DeflX once, before everything
        if plan.warn_energies:
            ctx.warn_beam(plan.warn_energies)
        if plan.follow_energy:
            ctx.read_exit_slit()                        # the default of the exit slit aperture: its reading now
        try:
            for item in plan.outer_items():
                self.run_item(item)
        finally:
            if plan.uses_mcp:
                self.stop_camera()
        return plan.post(self.points, ctx) if plan.post is not None else None

    def start_camera(self):
        """Start the camera (continuous frames) if it is not running; it is stopped again at the end of the scan
        (srv11 2026-11-30: STANDBY, acquisitionMode SINGLE, currentFrame not moving, image readable)."""
        ctx, mcp = self.ctx, self.plan.mcp
        self.camera_started = False
        if mcp.get("start_command") and ctx._act("start the MCP camera (%s %s)" % (mcp["camera"],
                                                                                   mcp["start_command"])):
            state = ctx.gateway.read_state(mcp["camera"])
            state = state[0] if isinstance(state, (tuple, list)) else state
            if str(state).upper() not in [s.upper() for s in mcp.get("running_states", ["RUNNING"])]:
                ctx.gateway.command(mcp["camera"], mcp["start_command"])
                self.camera_started = True

    def stop_camera(self):
        ctx, mcp = self.ctx, self.plan.mcp
        if getattr(self, "camera_started", False) and mcp.get("stop_command"):
            if ctx._act("stop the MCP camera again (%s %s)" % (mcp["camera"], mcp["stop_command"])):
                ctx.gateway.command(mcp["camera"], mcp["stop_command"])
            self.camera_started = False

    def run_item(self, item):
        plan, ctx = self.plan, self.ctx
        if item.get("say"):
            ctx.say(item["say"])
        moves = list(item.get("moves") or [])
        lock = getattr(ctx.manager, "_position_lock", None)
        if lock is not None and not ctx.dry:
            moves = lock.prepare_outer_item(ctx, plan, item)
        for axis, value in moves:
            if item.get("skip_if_there") and ctx.is_there(axis, value):
                continue                                # Map/Cut: an axis already at its position is not written
            ctx.move(axis, value)
        if item.get("hv") is not None:
            ctx.set_photon_energy(item["hv"])
            if plan.follow_energy:
                ctx.set_exit_slit_for(item["hv"])
        self.exposure = item.get("exposure_ms")
        if item.get("exposure_ms") is not None and ctx._act("MCP exposure time %.4g ms   (%s/%s)" % (
                item["exposure_ms"], plan.mcp["camera"], plan.mcp["exposure_attribute"])):
            ctx.gateway.write_attribute(plan.mcp["camera"], plan.mcp["exposure_attribute"],
                                        float(item["exposure_ms"]))
        if plan.sensor != "mbs":
            self.loop(item, None, None)
            return
        regions = item.get("regions", plan.regions)
        if plan.region_loop == "outside" or plan.two_d:
            for number, region in regions:
                self.start_region(number, region)
                if self.scanserver_line(item, number, region):
                    continue
                self.loop(item, number, region)
            return
        points, per = list(_points(plan.axes, None)), max(1, len(regions))
        self._loop(points, per, lambda point, first: self._inside_point(item, regions, point))

    def _inside_point(self, item, regions, point):      # INSIDE: at every point each region
        ix, iy, x, y = point
        if self.plan.axes:
            self.set_axis(self.plan.axes[0], x)
        for number, region in regions:
            extra = {}
            if self.plan.region_at is not None:         # the window moved for this hv: set at every point
                region, extra = self.plan.region_at(region, x)
                last = getattr(self, "_moved_regions", {})
                if last.get(number) != region:          # a new window: the analyser is set again
                    self.configured = None
                last[number] = dict(region)
                self._moved_regions = last
            self.start_region(number, region, always=False)
            record = self.base_record(item, ix, iy, x, y, number)
            record.update(extra)
            self.measure(region, ix, iy, x, y, record)

    def loop(self, item, number, region):
        plan = self.plan

        def one(point, first):
            ix, iy, x, y = point
            if plan.axes and (first or iy in (0, None) or not plan.two_d):
                self.set_axis(plan.axes[0], x)
            if plan.two_d:
                self.set_axis(plan.axes[1], y)
            record = self.base_record(item, ix, iy, x, y, number if not plan.two_d else None, region)
            self.measure(region, ix, iy, x, y, record)
        self._loop(list(_points(plan.axes, region)), 1, one)

    # ---- the automatic corrections between two points (position_lock.py) --------------------------------------
    def between_points(self):
        """M1A / drift corrections after the point just saved; True when the next point must set its axes again (the
        analyser, DeflX, the piezo or the photon energy may have been used)."""
        ctx, plan = self.ctx, self.plan
        if getattr(ctx.manager, "_position_lock", None) is None or ctx.dry:
            return False
        used = ctx.between_points(plan)
        if used and plan.sensor == "mbs":               # the scan's own analyser settings again
            if plan.region_loop == "outside" or plan.two_d:
                current = getattr(self, "region_now", None)
                if current is not None:
                    ctx.configure(current[1], plan.detector)
            else:
                self.configured, self.detector_set = None, False
            if plan.deflx is not None:
                ctx.set_deflector_x(plan.deflx)
        return bool(used)

    # ---- after a beam loss (beam_watch.py): the loop goes back a few points ------------------------------------
    def _loop(self, points, per, one):
        """one(point, first) for every point; `per` records per point. After a beam loss the loop goes back to the
        point the scan manager asks (ScanContext.take_rewind) and measures again from there; `first` is True for
        the first point measured after going back (the slow axis of a 2D scan is set again)."""
        from .engine import ScanRewind
        ctx, start, i, first = self.ctx, self.ctx.step_points, 0, True
        while i < len(points):
            back = self._go_back(start, per)
            if back is not None:
                i, first = back, True
                continue
            if self.between_points():               # after a saved point (or before the first: the references)
                first = True
            ctx.rewind_ok = True
            try:
                one(points[i], first)
            except ScanRewind:
                continue                                # _go_back at the top of the loop
            finally:
                ctx.rewind_ok = False
            i, first = i + 1, False

    def _go_back(self, start, per=1):
        """The point index (in this loop) to measure again from, after a beam loss; None: nothing asked."""
        ctx = self.ctx
        keep = ctx.take_rewind()
        if keep is None:
            return None
        if keep < start:
            ctx.say("BEAM: %d point(s) of the loop before (another region or position) taken around the beam loss "
                    "are NOT measured again; this loop starts again from its first point" % (start - keep))
            keep = start
        keep = start + (keep - start) // per * per
        drop = ctx.forget(ctx.step_points - keep)
        if drop:
            del self.points[len(self.points) - min(drop, len(self.points)):]
        self.done = ctx.step_points
        return (keep - start) // per

    def scanserver_line(self, item, number, region):
        """Map/Cut on the beamline: the ScanServer steps DeflX (scanserver.py), as COOX."""
        plan, ctx = self.plan, self.ctx
        if not (ctx.points_by_scanserver and len(plan.axes) == 1 and plan.axes[0].name == "DeflX"):
            return False
        from .scans import _image_point, region_seconds
        values = list(plan.axes[0].values(region))
        start, k = ctx.step_points, 0
        while k < len(values):
            base = start + k
            self.between_points()                       # between two lines of the ScanServer

            def on_point(j, value, image, energies, angles, base=base):
                record = dict(item.get("record") or {}, region=number, x=value, x_label=plan.axes[0].label,
                              by="scanserver")
                record.update(_image_point(image, energies, angles))
                ctx.point(record, base + j + 1, self.total)
            got = ctx.scanserver_line(values[k:], region_seconds(region), on_point)
            self.done = base + got
            ctx.checkpoint()                            # a beam loss aborts the line: paused here until it is back
            back = self._go_back(start)
            if back is not None:
                k = back
                continue
            k = len(values)
        return True


def execute(ctx, plan):
    ctx.plan = plan                                     # the NeXus file reads the axes of the scan from it
    return _Runner(ctx, plan).run()


def intensity(image, roi):
    """Sum of a camera image (or of the ROI x, y, w, h); a scalar is taken as it is."""
    if image is None:
        return None
    try:
        import numpy as np
        arr = np.asarray(image, dtype=float)
    except (TypeError, ValueError):
        return None
    if arr.ndim < 2:
        return float(arr.sum())
    if roi:
        x, y, w, h = roi
        arr = arr[y:y + h, x:x + w]
    return float(arr.sum())


# ---- checks before the start --------------------------------------------------------------------------------
def check(gateway, config, plan, now):
    """Limits, anti-collision and size of a plan, on the positions `now`. Returns the notes for the scan log;
    raises preflight.PreflightError."""
    from .engine import ScanError, check_axis_value
    notes = []
    if plan.tracking:
        notes.append(plan.tracking.summary(plan.axes[[a.name for a in plan.axes].index(plan.tracking.axis)]
                                           .values(None)))
    targets, order = [], None
    if plan.before:
        targets.append(dict(plan.before))
    motor_axes = [a for a in plan.axes if a.is_motor and not (plan.tracking and a.name == plan.tracking.axis)]
    for item in plan.outer_items():
        base = dict(plan.before, **{axis: value for axis, value in item.get("moves") or [] if value is not None})
        if item.get("moves"):
            targets.append({axis: value for axis, value in item["moves"] if value is not None})
        if plan.tracking:
            angles = [a for a in plan.axes if a.name == plan.tracking.axis][0].values(None)
            targets += [dict(base, **plan.tracking.targets[a]) for a in angles]
            order = Tracking.order
        elif motor_axes:
            regions = item.get("regions", plan.regions) or [(None, None)]
            for _, region in regions:
                # translations: the two ends; a rotation (S-Rn, S-Rz): every angle (the plate turns on an arc)
                ranges = []
                for axis in motor_axes:
                    values = axis.values(region)
                    ranges.append((axis.name, values if axis.name in ROTATIONS else [values[0], values[-1]]))
                if len(ranges) == 2:
                    combos = [dict(base, **{ranges[0][0]: a, ranges[1][0]: b}) for a in ranges[0][1]
                              for b in ranges[1][1]]
                else:
                    combos = [dict(base, **{ranges[0][0]: a}) for a in ranges[0][1]]
                targets += [t for t in combos if t not in targets]
    targets = [t for t in targets if t]
    if targets:
        for i, state in enumerate(targets, 1):          # limits of the values moved to
            for axis, value in state.items():
                if axis in config["motors"]["axes"]:
                    try:
                        check_axis_value(config, axis, value, "move %d" % i)
                    except ScanError as exc:
                        raise preflight.PreflightError(str(exc))
        settings = preflight.settings(config)
        if not settings["enabled"]:
            notes.append("anti-collision check OFF (config/acquisition.json, collision_check.enabled)")
        else:
            stage = plan.tracking.stage if plan.tracking else preflight.Stage(plan.optic or settings["optic"], now)
            start = {k: v for k, v in now.items() if k in {a for t in targets for a in t}}
            states = [s for s, _ in preflight.path(targets, start=start, order=order)]
            n = preflight.check_collisions(stage, states, label=lambda i: "move %d of %d" % (i + 1, len(states)))
            if n:
                notes.append("anti-collision: %d stage state(s) checked, no contact (%s)" % (n, stage.describe()))
    if plan.sensor == "mbs" and plan.two_d and plan.keep in ("E vs K (image)", TOTAL_AND_CUT):
        slices, channels = preflight.detector_now(gateway, config)
        window = plan.detector or {}
        if window.get("slices"):                        # the detector window the scan sets (SPEM, Focus)
            slices = int(window["slices"])
        if window.get("first_x") is not None and window.get("last_x") is not None:   # X: the energy direction
            channels = abs(int(window["last_x"]) - int(window["first_x"])) + 1
        measured = slices
        if plan.saved_slices and (slices is None or int(plan.saved_slices) < slices):
            slices = int(plan.saved_slices)
        points = _grid_size(plan.axes, None) * len(plan.outer_items())
        mb = preflight.check_size(config, points, plan.size_regions or [r for _, r in plan.regions], slices, channels)
        notes.append("2D scan: about %.0f MB of cuts (%d points, %s slices saved%s)" % (
            mb, points, slices or "?", " of %s measured" % measured if measured and measured != slices else ""))
    return notes
