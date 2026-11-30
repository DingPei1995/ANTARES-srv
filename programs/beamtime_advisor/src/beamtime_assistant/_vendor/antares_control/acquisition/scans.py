# -*- coding: utf-8 -*-
"""
The scans of the Data acquisition program:

    motor_scan          Motor scan          one or two axes (any motor, DeflX, hv) x the analyser, as the ScanServer
                                            (sequences LineScan, Multi_LineScan); E vs K, EDC or total per point
    rotation            Rotation scan       S-Rn or S-Rz x the analyser (sequence AzimuthalMBS), the same sample point
                                            kept on the beam at every angle (QuickAlignment, acquisition/preflight.py)
    sigray_mcp          SigRay vs MCP       capillary (SigRay) alignment: 2D scan (PI X x PI Z) x the MCP intensity of the
                                            CX0 camera, optionally at several photon energies (sequence SigRay_hv_MCP)
    map_cut             Map/Cut Scan        (COOX screen view_Multi_Arpes_DeflX, sequence Multi_Arpes_DeflX)
    photon_energy       Photon Energy Scan  (COOX screen view_PhD, sequence PhD)
    spem                SPEM                (COOX screen view_microscope, sequence SPEM)
    focus               Focus Scan          (COOX screen view_Align_ZP_OSA)
    beamline_alignment  Beamline Alignment  (COOX screen view_Beamline_Homing_Alig2: M1A scan on two diodes)
    set_beam            photon energy / polarisation step, only for the custom scan list (queue)

The PARAMETERS are those of the COOX screens. The ORDER OF OPERATIONS follows
the Passerelle sequences (.moml), written as step scans in Python: Python
moves, then asks the analyser to acquire, point by point. The sequences
themselves hand each Map/Cut line to the SOLEIL ScanServer; that is optional
here (config "scanserver": "points_by", acquisition/scanserver.py, not verified).
Where the data go depends on the acquisition mode (acquisition/modes.py,
storage.py): NeXus on the server (tango) or files on this PC (direct).
Check each scan with a dry run and a short test.

Every analyser parameter is in the group "Analyser Setting" (energy regions +
detector window + deflector). They reach the analyser only through
acquisition/analyser.py (today the MBS Tango device; later its LabVIEW program).

Each scan gives: schema() for the forms and the API, clean() to validate
parameters, count() the number of points, preflight() the checks made on the positions read just before
it starts (anti-collision, size of 2D scans: acquisition/preflight.py), run() the scan itself.
"""
import time

from .analyser import MODES, region_mode
from .engine import ScanError, check_axis_value

ANALYSER = "Analyser Setting"
MODE_CHOICES = ["Fixed", "Swept"]
# "options": the drop-down is filled by the interface from the analyser (LMList, PEList).
# "modes": the cell can only be filled in these acquisition modes (grey otherwise).
REGION_COLUMNS = [
    {"key": "enabled", "label": "On", "type": "bool", "default": True},
    {"key": "mode", "label": "Mode", "type": "option", "choices": MODE_CHOICES, "default": "Fixed"},
    {"key": "lens_mode", "label": "Lens mode", "type": "option", "options": "lens_mode", "default": "L4Ang0d8"},
    {"key": "pass_energy", "label": "Pass energy", "type": "option", "options": "pass_energy", "default": "PE050"},
    {"key": "low_energy", "label": "Low E (eV)", "type": "number", "default": 0.0, "modes": ["swept"]},
    {"key": "high_energy", "label": "High E (eV)", "type": "number", "default": 1.0, "modes": ["swept"]},
    {"key": "energy_step", "label": "Step E (eV)", "type": "number", "default": 0.05, "modes": ["swept"]},
    {"key": "fix_energy", "label": "Centre E (eV)", "type": "number", "default": 0.0, "modes": ["fixed"]},
    {"key": "step_time_ms", "label": "Step time (ms)", "type": "number", "default": 100.0},
    {"key": "n_scans", "label": "Nb scans", "type": "int", "default": 1},
]
POSITION_CHOICES = ["All"] + [str(i) for i in range(1, 21)]
POSITION_COLUMN = {"key": "position", "label": "Sample position", "type": "option", "choices": POSITION_CHOICES,
                   "default": "All"}
DEFLX_FIXED = {"key": "deflx", "label": "DeflX (fixed during the scan; empty = leave as it is)", "type": "number",
               "default": None, "group": ANALYSER}
FIXED_MODE_FIELDS = [
    {"key": "lens_mode", "label": "Lens mode", "type": "option", "options": "lens_mode", "default": "L4Ang0d8",
     "group": ANALYSER},
    {"key": "pass_energy", "label": "Pass energy", "type": "option", "options": "pass_energy", "default": "PE050",
     "group": ANALYSER},
    {"key": "fix_energy", "label": "Centre energy (eV)", "type": "number", "default": 95.0, "group": ANALYSER},
    {"key": "n_scans", "label": "Nb scans", "type": "int", "default": 1, "group": ANALYSER},
    DEFLX_FIXED,
]
# No output name in the forms: the name of the NeXus file is fixed by the data storage (root file name,
# i.e. the sample, followed by the start time of the measurement); see the page "Data storage".


def frange(start, stop, step):
    """Inclusive range; a zero step or start == stop gives one point."""
    start, stop = float(start), float(stop)
    step = abs(float(step or 0))
    if step == 0 or start == stop:
        return [start]
    n = int(abs(stop - start) / step + 1e-9) + 1
    sign = 1.0 if stop > start else -1.0
    return [start + sign * i * step for i in range(n)]


def _convert(field, value):
    kind = field["type"]
    if value is None or value == "":
        return None if kind in ("number", "int") else (False if kind == "bool" else "")
    try:
        if kind == "number":
            return float(value)
        if kind == "int":
            return int(float(value))
        if kind == "bool":
            return value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        return str(value)
    except (TypeError, ValueError):
        raise ScanError("'%s' is not a valid value for %s" % (value, field["label"]))


def cut_of(result):
    """The 2D part of an analyser result, to put into a point record (the engine moves it to a file)."""
    return {k: result[k] for k in ("image", "energies", "angles") if result.get(k) is not None}


def region_seconds(region):
    """How long one cut of the region lasts: Frames (ms) x NoScans."""
    return float(region.get("step_time_ms") or 0) * float(region.get("n_scans") or 1) / 1000.0


def _image_point(image, energies, angles):
    """Point fields for an image read while the ScanServer measures (total, spectrum and the cut)."""
    from .analyser import _reduce
    if image is None:
        return {"total": 0.0}
    reduced = _reduce(image)
    out = {"total": reduced["total"], "spectrum": reduced["spectrum"], "axis": reduced["axis"], "image": image}
    if energies:
        from . import livedata
        out["axis"] = livedata.axis_values(energies, len(reduced["spectrum"]))
        out["energies"] = energies
    if angles:
        out["angles"] = angles
    return out


KEEP_CHOICES = ["E vs K (image)", "EDC", "Total intensity"]


def keep_fields(result, keep):
    """What a point record keeps of an analyser result: the total always, the EDC, the cut (image)."""
    out = {"total": result["total"]}
    if keep != "Total intensity":
        out.update(spectrum=result["spectrum"], axis=result["axis"])
    if keep == "E vs K (image)":
        out.update(cut_of(result))
    return out


def _collision_stage(gateway, config, optic, axes=()):
    """(Stage of acquisition/preflight.py with the positions read now, notes), or (None, notes) when off."""
    from . import preflight
    cfg = preflight.settings(config)
    if not cfg["enabled"]:
        return None, ["anti-collision check OFF (config/acquisition.json, collision_check.enabled)"], {}
    now = preflight.read_positions(gateway, config, axes)
    stage = preflight.Stage(optic or cfg["optic"], now)
    return stage, [], now


def _check_states(config, stage, states, notes, what="point", targets=None):
    """Limits of the values the scan moves to (targets), then the anti-collision check of the QuickAlignment
    model on every state (the axes not moved keep the values read now)."""
    from . import preflight
    for i, state in enumerate(states if targets is None else targets, 1):
        for axis, value in state.items():
            if axis in config["motors"]["axes"]:
                try:
                    check_axis_value(config, axis, value, "%s %d" % (what, i))
                except ScanError as exc:
                    raise preflight.PreflightError(str(exc))
    if stage is not None:
        n = preflight.check_collisions(stage, states, label=lambda i: "%s %d of %d" % (what, i + 1, len(states)))
        if n:
            notes.append("anti-collision: %d stage state(s) checked, no contact (%s)" % (n, stage.describe()))
    return notes


def _model_start(now, states):
    """The positions now, of the axes the states move (the start of the path)."""
    axes = {k for state in states for k in state}
    return {k: v for k, v in now.items() if k in axes}


class Scan(object):
    id, title, description, source = "", "", "", ""
    fields, tables = [], []
    uses_analyser = True
    queue_only = False                  # True: no tab of its own, only a step of the custom scan list
    save_result = True                  # False: a test run, no result file
    in_queue = False                    # True: can be added to the custom scan list
    view = "curve"                      # what the Data viewer draws on the left: curve | map | raster | cut


    def schema(self, config):
        return {"id": self.id, "title": self.title, "description": self.description, "coox_screen": self.source,
                "fields": self._fields(config), "tables": self.tables, "uses_analyser": self.uses_analyser,
                "queue_only": self.queue_only, "in_queue": self.in_queue}

    def _fields(self, config):
        return self.fields

    def clean(self, params, config):
        """Fill defaults, convert types, check. Returns a new dict."""
        out = {}
        for field in self._fields(config):
            value = _convert(field, params.get(field["key"], field.get("default")))
            if field["type"] == "choice" and value not in field["choices"]:
                raise ScanError("%s must be one of: %s" % (field["label"], ", ".join(field["choices"])))
            out[field["key"]] = value
        for table in self.tables:
            rows = params.get(table["key"])
            if rows is None:
                rows = table.get("default_rows", [])
            if len(rows) > table.get("max_rows", 100):
                raise ScanError("%s: at most %d rows" % (table["label"], table["max_rows"]))
            rows = [dict(row, mode="Swept" if row["swept"] in (True, "true", "True", 1) else "Fixed")
                    if "swept" in row and "mode" not in row else row for row in rows]   # parameters saved before
            out[table["key"]] = [{c["key"]: _convert(c, row.get(c["key"], c.get("default"))) for c in table["columns"]}
                                 for row in rows]
        self.check(out, config)
        return out

    def check(self, params, config):
        pass

    def view_for(self, params):
        """What the Data viewer draws for these parameters (default: the class's view)."""
        return self.view

    def preflight(self, gateway, config, params):
        """Checks on the positions read now, before anything moves (dry runs too). Returns notes for the scan
        log; raises preflight.PreflightError to refuse the scan."""
        return []

    def photon_energies(self, params, current):
        """Photon energies (eV) this scan uses, for the polarisation warnings; current: the energy now."""
        return [current] if current is not None else []

    def count(self, params):
        raise NotImplementedError

    def run(self, ctx, params):
        raise NotImplementedError

    @staticmethod
    def detector(params):
        """The detector window and the slices are set directly on the analyser (row "Detector" of the
        scan windows): a scan leaves them as they are, unless its parameters name them (API)."""
        return {k: params.get(k) for k in ("first_x", "last_x", "first_y", "last_y", "slices")}

    @staticmethod
    def check_regions(regions):
        for i, r in enumerate(regions, 1):
            if not r["enabled"]:
                continue
            if str(r.get("mode") or "").strip().lower() not in MODES:
                raise ScanError("Region %d: the mode must be Fixed or Swept" % i)
            mode = region_mode(r)
            if mode == "swept" and (r["low_energy"] is None or r["high_energy"] is None or not r["energy_step"]):
                raise ScanError("Region %d is swept: low, high and step energy are needed" % i)
            if mode != "swept" and r["fix_energy"] is None:
                raise ScanError("Region %d is in %s mode: the centre energy is needed" % (i, mode))
            if not r.get("step_time_ms") or r["step_time_ms"] < 1 or not r.get("n_scans") or r["n_scans"] < 1:
                raise ScanError("Region %d: the step time (ms) and the number of scans must be at least 1" % i)


# --------------------------------------------------------------------------
class MapCutScan(Scan):
    id, title, source, in_queue = "map_cut", "Map/Cut Scan", "view_Multi_Arpes_DeflX", True
    view = "map"
    description = ("For every enabled sample position and every enabled energy region: step the analyser "
                   "deflector DeflX and record one spectrum per DeflX value. DeflX from = to gives a single cut; "
                   "a range gives a map.")
    fields = []
    tables = [
        {"key": "regions", "label": "Energy regions. 'Sample position' = the row number of the table 'Sample "
                                     "positions' where this region is measured (All = at every enabled position). "
                                     "DeflX from = to: one cut; a range: a map.", "max_rows": 4, "group": ANALYSER,
         "columns": REGION_COLUMNS[:1] + [POSITION_COLUMN] + REGION_COLUMNS[1:] + [
             {"key": "deflx_from", "label": "DeflX from", "type": "number", "default": -1.0},
             {"key": "deflx_to", "label": "DeflX to", "type": "number", "default": 1.0},
             {"key": "deflx_step", "label": "DeflX step", "type": "number", "default": 0.5}],
         "default_rows": [{"enabled": True, "fix_energy": 95.0}]},
        {"key": "positions", "label": "Sample positions (empty cell = do not move that axis). The row number on "
                                       "the left is the one used in the column 'Sample position' of the energy "
                                       "regions.", "max_rows": 20,
         "group": "Sample positions", "monitor": True,
         "columns": [{"key": "enabled", "label": "On", "type": "bool", "default": True},
                     {"key": "S-N", "label": "S-N", "type": "number", "default": None},
                     {"key": "S-Z", "label": "S-Z", "type": "number", "default": None},
                     {"key": "S-T", "label": "S-T", "type": "number", "default": None},
                     {"key": "PI X", "label": "PI X", "type": "number", "default": None},
                     {"key": "PI Y", "label": "PI Y", "type": "number", "default": None}],
         "default_rows": [{"enabled": True}]},
    ]
    AXES = ("S-N", "S-Z", "S-T", "PI X", "PI Y")

    def check(self, params, config):
        self.check_regions(params["regions"])
        positions = params["positions"]
        for i, position in enumerate(positions, 1):
            for axis in self.AXES:
                if position["enabled"]:
                    check_axis_value(config, axis, position.get(axis), "Sample position %d" % i)
        for i, r in enumerate(params["regions"], 1):
            where = str(r.get("position") or "All").strip()
            if not r["enabled"] or where.lower() == "all":
                continue
            if not where.isdigit() or not 1 <= int(where) <= len(positions):
                raise ScanError("Region %d: sample position '%s' is not a row of the table 'Sample positions' "
                                "(%d row(s))" % (i, where, len(positions)))
            if not positions[int(where) - 1]["enabled"]:
                raise ScanError("Region %d is measured at sample position %s, but that position is switched off"
                                % (i, where))

    def preflight(self, gateway, config, params):
        from . import preflight
        stage, notes, now = _collision_stage(gateway, config, None)
        targets = [{a: position[a] for a in self.AXES if position.get(a) is not None}
                   for _, position, _ in self._plan(params)]
        targets = [t for t in targets if t]
        if targets:
            states = [state for state, _ in preflight.path(targets, start=_model_start(now, targets))]
            _check_states(config, stage, states, notes, "sample position move", targets)
        return notes

    def _plan(self, params):
        """[(row number of the position, position, [(row number of the region, region), ...]), ...]"""
        plan = []
        for p_index, position in enumerate(params["positions"], 1):
            if not position["enabled"]:
                continue
            regions = [(r_index, r) for r_index, r in enumerate(params["regions"], 1) if r["enabled"]
                       and str(r.get("position") or "All").strip().lower() in ("all", str(p_index))]
            if regions:                                  # a position without any region is not visited
                plan.append((p_index, position, regions))
        return plan

    def count(self, params):
        return sum(len(frange(r["deflx_from"], r["deflx_to"], r["deflx_step"]))
                   for _, _, regions in self._plan(params) for _, r in regions)

    def run(self, ctx, params):
        plan = self._plan(params)
        total, done = self.count(params), 0
        ctx.start_recording(self.id)
        for p_index, position, regions in plan:
            ctx.say("sample position %d: region(s) %s" % (p_index, ", ".join(str(i) for i, _ in regions)))
            for axis in self.AXES:
                ctx.move(axis, position.get(axis))
            for r_index, region in regions:            # order of Multi_ARPES_DeflX.moml
                ctx.new_entry()
                ctx.configure(region, self.detector(params))
                ctx.start_region(r_index, region)
                values = frange(region["deflx_from"], region["deflx_to"], region["deflx_step"])
                if ctx.points_by_scanserver:           # as COOX: the ScanServer steps DeflX (scanserver.py)
                    def on_point(k, value, image, energies, angles, p_index=p_index, r_index=r_index):
                        record = {"position": p_index, "region": r_index, "x": value, "x_label": "DeflX (deg)",
                                  "by": "scanserver"}
                        record.update(_image_point(image, energies, angles))
                        ctx.point(record, done + k + 1, total)
                    seen = ctx.scanserver_line(values, region_seconds(region), on_point)
                    done += seen
                    ctx.checkpoint()
                    continue
                for value in values:
                    ctx.set_deflector_x(value)
                    result = ctx.acquire(dwell_s=(region["step_time_ms"] or 0) / 1000.0)
                    done += 1
                    ctx.point(dict({"position": p_index, "region": r_index, "x": value, "x_label": "DeflX (deg)",
                                    "total": result["total"], "spectrum": result["spectrum"],
                                    "axis": result["axis"]}, **cut_of(result)), done, total)
        ctx.end_recording()


# --------------------------------------------------------------------------
class PhotonEnergyScan(Scan):
    id, title, source, in_queue = "photon_energy", "Photon Energy Scan", "view_PhD", True
    view = "map"
    description = ("Step the beamline photon energy from the initial to the final value; at every energy acquire "
                   "each enabled region. The energy is set through the beamline energy device of the Undulator panel "
                   "(it moves the monochromator and the undulator together).")
    fields = [
        {"key": "hv_start", "label": "hv initial (eV)", "type": "number", "default": 100.0,
         "group": "Energy scan range", "from_monitor": "photon_energy"},
        {"key": "hv_end", "label": "hv final (eV)", "type": "number", "default": 110.0, "group": "Energy scan range"},
        {"key": "hv_step", "label": "hv step (eV)", "type": "number", "default": 1.0, "group": "Energy scan range"},
        DEFLX_FIXED,
    ]
    tables = [{"key": "regions", "label": "Energy regions", "max_rows": 4, "columns": REGION_COLUMNS,
               "group": ANALYSER, "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]

    def check(self, params, config):
        self.check_regions(params["regions"])
        if params["hv_start"] is None or params["hv_end"] is None:
            raise ScanError("The initial and final photon energies are needed")

    def photon_energies(self, params, current):
        return frange(params["hv_start"], params["hv_end"], params["hv_step"])

    def count(self, params):
        return len(frange(params["hv_start"], params["hv_end"], params["hv_step"])) * \
            len([r for r in params["regions"] if r["enabled"]])

    def run(self, ctx, params):
        regions = [r for r in params["regions"] if r["enabled"]]
        total, done = self.count(params), 0
        ctx.start_recording(self.id)
        if params["deflx"] is not None:
            ctx.set_deflector_x(params["deflx"])
        configured = None
        ctx.warn_beam(self.photon_energies(params, None))
        for hv in frange(params["hv_start"], params["hv_end"], params["hv_step"]):
            ctx.set_photon_energy(hv)
            for r_index, region in enumerate(regions, 1):
                ctx.new_entry()
                if configured != r_index:               # with one region the analyser is set once
                    ctx.configure(region, self.detector(params))
                    configured = r_index
                ctx.start_region(r_index, region)
                result = ctx.acquire(dwell_s=(region["step_time_ms"] or 0) / 1000.0)
                done += 1
                ctx.point(dict({"region": r_index, "x": hv, "x_label": "Photon energy (eV)", "total": result["total"],
                                "spectrum": result["spectrum"], "axis": result["axis"]}, **cut_of(result)),
                          done, total)
        ctx.end_recording()


# --------------------------------------------------------------------------
class RasterScan(Scan):
    """2D raster with the analyser in fixed mode: X is the SLOW axis (outer loop), Y the FAST axis."""
    tables = []
    view = "raster"

    def _axes(self, params, config):
        raise NotImplementedError

    def before(self, ctx, params):
        """Moves made once, before the first point."""

    def _range_fields(self):
        return [
            {"key": "x_from", "label": "X (slow) from", "type": "number", "default": -1.0, "group": "Scan limits"},
            {"key": "x_to", "label": "X (slow) to", "type": "number", "default": 1.0, "group": "Scan limits"},
            {"key": "x_step", "label": "X step size", "type": "number", "default": 0.2, "group": "Scan limits"},
            {"key": "y_from", "label": "Y (fast) from", "type": "number", "default": -1.0, "group": "Scan limits"},
            {"key": "y_to", "label": "Y (fast) to", "type": "number", "default": 1.0, "group": "Scan limits"},
            {"key": "y_step", "label": "Y step size", "type": "number", "default": 0.2, "group": "Scan limits"},
            {"key": "dwell_s", "label": "Integration time (s)", "type": "number", "default": 0.1,
             "group": "Scan limits"},
        ]

    def check(self, params, config):
        x_axis, y_axis = self._axes(params, config)
        if x_axis == y_axis:
            raise ScanError("The X and Y axes must be different")
        for axis in (x_axis, y_axis):
            if axis not in config["motors"]["axes"]:
                raise ScanError("Axis '%s' is not defined in config/acquisition.json" % axis)
        for key in ("x_from", "x_to", "y_from", "y_to"):
            if params[key] is None:
                raise ScanError("The scan limits are needed")
        for axis, keys in ((x_axis, ("x_from", "x_to")), (y_axis, ("y_from", "y_to"))):
            for key in keys:                            # motor limits: refused before anything moves
                check_axis_value(config, axis, params[key], "X" if key[0] == "x" else "Y")
        params["_x_axis"], params["_y_axis"] = x_axis, y_axis

    def count(self, params):
        return len(frange(params["x_from"], params["x_to"], params["x_step"])) * \
            len(frange(params["y_from"], params["y_to"], params["y_step"]))

    def before_moves(self, params):
        """The moves made once before the first point (SPEM rough image: the piezo stage to its centre)."""
        return dict(params.get("_before") or {})

    def preflight(self, gateway, config, params):
        """The extremes of the raster (its corners, after the moves made before it) and the size of its cuts."""
        from . import preflight
        x_axis, y_axis = params["_x_axis"], params["_y_axis"]
        stage, notes, now = _collision_stage(gateway, config, params.get("optic"))
        xs = frange(params["x_from"], params["x_to"], params["x_step"])
        ys = frange(params["y_from"], params["y_to"], params["y_step"])
        before = self.before_moves(params)
        targets = ([before] if before else []) + preflight.extremes(x_axis, xs, y_axis, ys, before)
        states = [state for state, _ in preflight.path(targets, start=_model_start(now, targets))]
        _check_states(config, stage, states, notes, "move", targets)
        slices, width = preflight.detector_now(gateway, config)
        region = {"mode": "Fixed", "fix_energy": params.get("fix_energy")}
        mb = preflight.check_size(config, len(xs) * len(ys), [region], slices, width)
        notes.append("2D scan: about %.0f MB of cuts (%d points, %s slices)" % (mb, len(xs) * len(ys),
                                                                               slices or "?"))
        return notes

    def run(self, ctx, params):
        x_axis, y_axis = params["_x_axis"], params["_y_axis"]
        xs = frange(params["x_from"], params["x_to"], params["x_step"])
        ys = frange(params["y_from"], params["y_to"], params["y_step"])
        total, done = len(xs) * len(ys), 0
        ctx.say("X (slow) = %s, Y (fast) = %s" % (x_axis, y_axis))
        self.before(ctx, params)
        ctx.start_recording(self.id)
        ctx.new_entry()
        region = {"mode": "Fixed", "fix_energy": params["fix_energy"], "lens_mode": params["lens_mode"],
                  "pass_energy": params["pass_energy"], "n_scans": params["n_scans"],
                  "step_time_ms": (params["dwell_s"] or 0) * 1000.0}
        ctx.configure(region, self.detector(params))
        if params.get("deflx") is not None:
            ctx.set_deflector_x(params["deflx"])
        ctx.start_region(1, region)
        for ix, x in enumerate(xs):                     # slow axis
            ctx.move(x_axis, x)
            for iy, y in enumerate(ys):                 # fast axis
                ctx.move(y_axis, y)
                result = ctx.acquire(dwell_s=params["dwell_s"], x=x, y=y)
                done += 1
                ctx.point(dict({"ix": ix, "iy": iy, "x": x, "y": y, "nx": len(xs), "ny": len(ys),
                                "total": result["total"], "x_label": x_axis, "y_label": y_axis}, **cut_of(result)),
                          done, total)
        ctx.end_recording()


class SpemScan(RasterScan):
    id, title, source, in_queue = "spem", "SPEM", "view_microscope", True
    description = ("Image: raster two axes and record the analyser counts in fixed mode at every point. "
                   "Rough image: sample stage, X (slow) = S-T, Y (fast) = S-Z; the piezo stage is first sent "
                   "to PI X = PI Y = 150. Fine image: piezo stage, X (slow) = PI X, Y (fast) = PI Y. "
                   "The axes are fixed; a range outside the motor limits is refused.")
    MODES = {"rough": {"x": "S-T", "y": "S-Z", "x_step": 0.5, "y_step": 0.5, "before": {"PI X": 150, "PI Y": 150}},
             "fine": {"x": "PI X", "y": "PI Y", "x_step": 10, "y_step": 10}}

    @classmethod
    def modes(cls, config):
        return config.get("spem") or cls.MODES

    @staticmethod
    def _range(config, axis):
        spec = config["motors"]["axes"].get(axis, {})
        limits = spec.get("limits") or [None, None]
        return min(limits) if limits[0] is not None else None, max(limits) if limits[0] is not None else None, \
            spec.get("unit", "")

    def _fields(self, config):
        modes = self.modes(config)
        sets, texts = {}, []
        for mode, spec in modes.items():
            (x0, x1, xu), (y0, y1, yu) = self._range(config, spec["x"]), self._range(config, spec["y"])
            sets[mode] = {"x_from": x0, "x_to": x1, "x_step": spec.get("x_step"),
                          "y_from": y0, "y_to": y1, "y_step": spec.get("y_step")}
            texts.append("%s: X (slow) = %s, %s .. %s %s; Y (fast) = %s, %s .. %s %s" % (
                mode, spec["x"], x0, x1, xu, spec["y"], y0, y1, yu))
        first = "rough" if "rough" in modes else list(modes)[0]
        fields = [{"key": "mode", "label": "Image", "type": "choice", "choices": list(modes), "default": first,
                   "group": "Scan limits", "sets": sets, "help": "   |   ".join(texts)}]
        for field in self._range_fields():
            if field["key"] in sets[first] and sets[first][field["key"]] is not None:
                field = dict(field, default=sets[first][field["key"]])
            fields.append(field)
        return fields + FIXED_MODE_FIELDS

    def _axes(self, params, config):
        spec = self.modes(config)[params["mode"]]
        params["_before"] = dict(spec.get("before") or {})
        return spec["x"], spec["y"]

    def before(self, ctx, params):
        for axis, value in (params.get("_before") or {}).items():   # rough image: piezo stage to its centre
            ctx.move(axis, value)


class FocusScan(RasterScan):
    id, title, source, in_queue = "focus", "Focus Scan", "view_Align_ZP_OSA", True
    description = ("Find the focus: step the focusing optic along the beam (X, slow) and, at each step, scan the "
                   "sample across the beam (Y, fast). Zone plate: X = ZP S. Capillary: X = CAP S (CAP-MT-TS).")
    OPTICS = {"ZP": "ZP S", "Capillary": "CAP S"}

    def _fields(self, config):
        optics = config.get("focus_optics") or self.OPTICS
        y_axes = list(config.get("focus_y_axes") or ["S-Z", "PI X", "PI Y"])
        ranges = self._range_fields()
        limits = config.get("motors", {}).get("axes", {}).get(y_axes[0], {}).get("limits")
        if limits:                                      # default Y range: 1 unit around the middle of the axis
            middle = (float(min(limits)) + float(max(limits))) / 2.0
            ranges = [dict(f, default={"y_from": middle - 0.5, "y_to": middle + 0.5}[f["key"]])
                      if f["key"] in ("y_from", "y_to") else f for f in ranges]
        return [
            {"key": "optic", "label": "Focusing optic", "type": "choice", "choices": list(optics), "default": "ZP",
             "group": "Scan limits",
             "help": "   |   ".join("%s: X (slow) = %s" % (k, v) for k, v in optics.items())},
            {"key": "y_axis", "label": "Y axis (fast)", "type": "choice", "choices": y_axes, "default": y_axes[0],
             "group": "Scan limits"},
        ] + ranges + FIXED_MODE_FIELDS

    def _axes(self, params, config):
        optics = config.get("focus_optics") or self.OPTICS
        return optics[params["optic"]], params["y_axis"]


# --------------------------------------------------------------------------
class BeamlineAlignment(Scan):
    """M1 - monochromator alignment: scan the first mirror M1A and record the two photodiodes.
    Tango only: the analyser is not used."""
    id, title, source = "beamline_alignment", "Beamline Alignment", "view_Beamline_Homing_Alig2"
    uses_analyser = False
    description = ("M1A goes to the start position; then, at each M1A position up to the end position, the two "
                   "photodiodes (C05 and CX0) are read after the integration time. Both currents are drawn against "
                   "the M1A position. Reports the position of the maximum; nothing is moved to it.")
    fields = [
        {"key": "m1a_from", "label": "M1A from", "type": "number", "default": None, "group": "M1A scan",
         "from_monitor": "M1A"},
        {"key": "m1a_to", "label": "M1A to", "type": "number", "default": None, "group": "M1A scan"},
        {"key": "n_steps", "label": "Nb steps", "type": "int", "default": 20, "group": "M1A scan"},
        {"key": "integration_s", "label": "Integration time (s)", "type": "number", "default": 1.0, "group": "M1A scan"},
        {"key": "use_cx0_diode", "label": "Result from the diode at CX0 (normal use); off = diode at C05",
         "type": "bool", "default": True, "group": "M1A scan"},
    ]
    tables = []

    def check(self, params, config):
        if params["m1a_from"] is None or params["m1a_to"] is None:
            raise ScanError("The M1A start and end positions are needed")
        if not params["n_steps"] or params["n_steps"] < 1:
            raise ScanError("The number of steps must be at least 1")

    def count(self, params):
        return int(params["n_steps"]) + 1

    def run(self, ctx, params):
        n = int(params["n_steps"])
        start, end = params["m1a_from"], params["m1a_to"]
        diodes = {k: v for k, v in ctx.config["diodes"].items() if isinstance(v, dict)}
        chosen = "CX0" if params["use_cx0_diode"] else "C05"
        ctx.say("diode used for the result: %s (%s)" % (chosen, diodes[chosen].get("label", "")))
        ctx.record("StartRecording")
        ctx.record("NewFile")
        ctx.say("M1A to the start position %g" % start)
        curve = []
        for i in range(n + 1):
            position = start + (end - start) * i / float(n)
            ctx.move("M1A", position)
            ctx.wait(params["integration_s"])
            record = {"x": position, "x_label": "M1A position", "series": {}}
            for name, spec in diodes.items():
                value = ctx.read_value(spec["device"], spec["attribute"])
                record["diode_" + name] = value
                record["series"]["Diode %s" % name] = value
            record["total"] = record["diode_" + chosen] or 0.0
            curve.append((position, record["total"]))
            ctx.point(record, i + 1, n + 1)
        ctx.record("RecordDefaultList")
        ctx.record("RecordPostAcqList")
        ctx.record("EndRecording")
        if ctx.dry:
            return None
        best = max(curve, key=lambda c: c[1])
        base = min(c[1] for c in curve)
        weight = sum(c[1] - base for c in curve)
        centre = sum(c[0] * (c[1] - base) for c in curve) / weight if weight > 0 else best[0]
        return "Diode %s maximum %.4g at M1A = %.6g  (weighted centre %.6g). M1A was left at %.6g." % (
            chosen, best[1], best[0], centre, end)


# --------------------------------------------------------------------------
class SetBeam(Scan):
    """A step of the custom scan list: change the photon energy and / or the polarisation."""
    id, title, source = "set_beam", "Set photon energy / polarisation", "-"
    uses_analyser, queue_only, in_queue = False, True, True
    description = ("Set the beamline photon energy and / or the polarisation, then go on with the next step. The "
                   "polarisation is written to the undulator in use (HU60: LH 1, LV 2, CL 3, CR 4, TILT0 5; HU256: LV 0, "
                   "LH 1, AV 2, AH 3, CR 4, CL 5).")
    fields = [
        {"key": "energy", "label": "Photon energy (eV, empty = unchanged)", "type": "number", "default": None,
         "group": "Beam"},
        {"key": "polarisation", "label": "Polarisation (LH, LV, CR... or its number; empty = unchanged)", "type": "text",
         "default": "",
         "group": "Beam"},
    ]
    tables = []

    def check(self, params, config):
        if params["energy"] is None and not params["polarisation"]:
            raise ScanError("Give a photon energy, a polarisation, or both")

    def count(self, params):
        return 1

    def photon_energies(self, params, current):
        energy = params["energy"] if params["energy"] is not None else current
        return [energy] if energy is not None else []

    def run(self, ctx, params):
        name = ctx.set_polarisation(params["polarisation"]) if params["polarisation"] else None
        current = ctx.photon_energy if ctx.photon_energy is not None else ctx.manager.current_photon_energy()
        ctx.warn_beam(self.photon_energies(params, current), name)       # a warning only: the step goes on
        if params["energy"] is not None:
            ctx.set_photon_energy(params["energy"])
        ctx.point({"x": params["energy"] or 0.0, "x_label": "Photon energy (eV)", "total": 0.0,
                   "polarisation": params["polarisation"]}, 1, 1)


class AnalyserTest(Scan):
    """Test run of the analyser, as Start / Stop of the COOX screen View_MBS: the settings are sent,
    ONE acquisition is made and its spectrum is shown. No axis moves, nothing is recorded or saved."""
    id, title, source = "analyser_test", "Analyser test run (nothing saved)", "View_MBS"
    queue_only, in_queue, save_result = True, False, False
    view = "cut"
    description = "Send the analyser settings and make one acquisition. No motion, no recording, no result file."
    fields = [dict(c, group=ANALYSER) for c in REGION_COLUMNS[1:]]
    tables = []

    def check(self, params, config):
        self.check_regions([dict(params, enabled=True)])

    def count(self, params):
        return 1

    def run(self, ctx, params):
        ctx.configure(params)
        result = ctx.acquire(dwell_s=(params["step_time_ms"] or 0) / 1000.0)
        ctx.point(dict({"x": 0.0, "x_label": "test run", "total": result["total"], "spectrum": result["spectrum"],
                        "axis": result["axis"], "show_spectrum": True}, **cut_of(result)), 1, 1)
        return "total counts %.6g, %d channels" % (result["total"], len(result["spectrum"]))


# --------------------------------------------------------------------------
SPECIAL_AXES = ("DeflX", "hv")             # the analyser deflector and the photon energy, as motors here


def _set_axis(ctx, axis, value):
    if axis == "DeflX":
        ctx.set_deflector_x(value)
    elif axis == "hv":
        ctx.set_photon_energy(value)
    else:
        ctx.move(axis, value)


def _axis_label(axis):
    return {"DeflX": "DeflX (deg)", "hv": "Photon energy (eV)"}.get(axis, axis)


class MotorScan(Scan):
    """As the ScanServer: one or two actuators (any motor of config/acquisition.json, the analyser deflector DeflX,
    the photon energy hv) x the analyser. X is the slow axis, Y the fast one."""
    id, title, source, in_queue = "motor_scan", "Motor scan", "LineScan / Multi_LineScan (ScanServer)", True
    description = ("One or two axes x the analyser, as the ScanServer: any motor of the beamline, the deflector "
                   "DeflX or the photon energy hv. At every point each enabled region is acquired (2D: one region). "
                   "Kept per point: the E vs K cut, the EDC, or only the total intensity. Before the start: limits "
                   "and anti-collision check of the extremes; a 2D scan keeping the cuts is limited in size "
                   "(combine the slices to 20).")
    tables = [{"key": "regions", "label": "Energy regions (a 2D scan uses one region)", "max_rows": 4,
               "columns": REGION_COLUMNS, "group": ANALYSER, "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]

    def _fields(self, config):
        axes = list(config["motors"]["axes"]) + list(SPECIAL_AXES)
        rng = []
        for a, title in (("x", "X (slow)"), ("y", "Y (fast)")):
            rng += [{"key": "%s_from" % a, "label": "%s from" % title, "type": "number", "default": None,
                     "group": "Axes"},
                    {"key": "%s_to" % a, "label": "%s to" % title, "type": "number", "default": None, "group": "Axes"},
                    {"key": "%s_step" % a, "label": "%s step" % title, "type": "number", "default": None,
                     "group": "Axes"}]
        return ([{"key": "x_axis", "label": "X axis (slow)", "type": "choice", "choices": axes, "default": "S-T",
                  "group": "Axes"},
                 {"key": "y_axis", "label": "Y axis (fast; none = 1D scan)", "type": "choice",
                  "choices": ["none"] + axes, "default": "none", "group": "Axes"}] + rng +
                [{"key": "keep", "label": "Kept per point", "type": "choice", "choices": KEEP_CHOICES,
                  "default": "E vs K (image)", "group": ANALYSER},
                 {"key": "optic", "label": "Focusing optic in use (anti-collision model)", "type": "choice",
                  "choices": ["ZP", "Capillary"], "default": (config.get("collision_check") or {}).get("optic", "ZP"),
                  "group": "Axes"}])

    def two_d(self, params):
        return params["y_axis"] != "none"

    def view_for(self, params):
        if self.two_d(params):
            return "raster"
        return "map" if params["keep"] == "E vs K (image)" else "curve"

    def check(self, params, config):
        self.check_regions(params["regions"])
        regions = [r for r in params["regions"] if r["enabled"]]
        if not regions:
            raise ScanError("Enable at least one energy region")
        axes = [("X", params["x_axis"], "x")] + ([("Y", params["y_axis"], "y")] if self.two_d(params) else [])
        if self.two_d(params):
            if params["x_axis"] == params["y_axis"]:
                raise ScanError("The X and Y axes must be different")
            if len(regions) > 1:
                raise ScanError("A 2D scan uses one energy region (%d enabled)" % len(regions))
        for name, axis, a in axes:
            if params["%s_from" % a] is None or params["%s_to" % a] is None:
                raise ScanError("%s (%s): from and to are needed" % (name, axis))
            if axis in config["motors"]["axes"]:
                for key in ("%s_from" % a, "%s_to" % a):
                    check_axis_value(config, axis, params[key], name)

    def _values(self, params, a):
        return frange(params["%s_from" % a], params["%s_to" % a], params["%s_step" % a])

    def count(self, params):
        n = len(self._values(params, "x")) * (len(self._values(params, "y")) if self.two_d(params) else 1)
        return n * (1 if self.two_d(params) else len([r for r in params["regions"] if r["enabled"]]))

    def photon_energies(self, params, current):
        if "hv" in (params["x_axis"], params["y_axis"]):
            return self._values(params, "x" if params["x_axis"] == "hv" else "y")
        return super(MotorScan, self).photon_energies(params, current)

    def preflight(self, gateway, config, params):
        from . import preflight
        stage, notes, now = _collision_stage(gateway, config, params["optic"])
        xs = self._values(params, "x")
        ys = self._values(params, "y") if self.two_d(params) else None
        x_axis, y_axis = params["x_axis"], (params["y_axis"] if self.two_d(params) else None)
        motors = [a for a in (x_axis, y_axis) if a and a not in SPECIAL_AXES]
        if motors:                                     # the extremes of the motors (DeflX and hv: no motion)
            mx = x_axis if x_axis in motors else None
            my = y_axis if y_axis in motors else None
            if mx and my:
                targets = preflight.extremes(mx, xs, my, ys)
            else:
                targets = preflight.extremes(mx or my, xs if mx else ys)
            states = [state for state, _ in preflight.path(targets, start=_model_start(now, targets))]
            _check_states(config, stage, states, notes, "move", targets)
        if self.two_d(params):
            regions = [r for r in params["regions"] if r["enabled"]]
            slices, width = preflight.detector_now(gateway, config)
            mb = preflight.check_size(config, len(xs) * len(ys), regions, slices, width,
                                      keeps_image=params["keep"] == "E vs K (image)")
            notes.append("2D scan: %d points, about %.0f MB of cuts kept" % (len(xs) * len(ys), mb))
        return notes

    def run(self, ctx, params):
        regions = [(i, r) for i, r in enumerate(params["regions"], 1) if r["enabled"]]
        xs, keep = self._values(params, "x"), params["keep"]
        total, done = self.count(params), 0
        ctx.start_recording(self.id)
        if self.two_d(params):
            ys = self._values(params, "y")
            r_index, region = regions[0]
            ctx.new_entry()
            ctx.configure(region, self.detector(params))
            ctx.start_region(r_index, region)
            for ix, x in enumerate(xs):
                _set_axis(ctx, params["x_axis"], x)
                for iy, y in enumerate(ys):
                    _set_axis(ctx, params["y_axis"], y)
                    result = ctx.acquire(dwell_s=(region["step_time_ms"] or 0) / 1000.0, x=x, y=y)
                    done += 1
                    ctx.point(dict({"ix": ix, "iy": iy, "x": x, "y": y, "nx": len(xs), "ny": len(ys),
                                    "x_label": _axis_label(params["x_axis"]),
                                    "y_label": _axis_label(params["y_axis"])}, **keep_fields(result, keep)),
                              done, total)
        else:
            configured = None
            for x in xs:
                _set_axis(ctx, params["x_axis"], x)
                for r_index, region in regions:
                    ctx.new_entry()
                    if configured != r_index:          # with one region the analyser is set once
                        ctx.configure(region, self.detector(params))
                        configured = r_index
                    ctx.start_region(r_index, region)
                    result = ctx.acquire(dwell_s=(region["step_time_ms"] or 0) / 1000.0)
                    done += 1
                    ctx.point(dict({"region": r_index, "x": x, "x_label": _axis_label(params["x_axis"])},
                                   **keep_fields(result, keep)), done, total)
        ctx.end_recording()


class RotationScan(Scan):
    """S-Rn (azimuth) or S-Rz x the analyser, the sample point at the beam now kept there at every angle."""
    id, title, source, in_queue = "rotation", "Rotation scan (S-Rn / S-Rz)", "AzimuthalMBS", True
    description = ("Rotate the sample (S-Rn: azimuth, or S-Rz) and acquire each enabled region at every angle. "
                   "The sample point on the beam at the start stays on the beam and in focus: at every angle S-T, "
                   "S-N and S-Z are recomputed with the QuickAlignment model (newest calibration of the optic in "
                   "use). Before the start: every angle and every move between two angles is checked against the "
                   "limits and for collisions.")
    tables = [{"key": "regions", "label": "Energy regions", "max_rows": 4, "columns": REGION_COLUMNS,
               "group": ANALYSER, "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]
    ORDER_AWAY = ("S-N",)                      # moving away from the analyser (+SN): SN first, else last

    def _fields(self, config):
        return [
            {"key": "axis", "label": "Rotation", "type": "choice", "choices": ["S-Rn", "S-Rz"], "default": "S-Rn",
             "group": "Rotation"},
            {"key": "angle_from", "label": "Angle from (deg)", "type": "number", "default": None, "group": "Rotation"},
            {"key": "angle_to", "label": "Angle to (deg)", "type": "number", "default": None, "group": "Rotation"},
            {"key": "angle_step", "label": "Angle step (deg)", "type": "number", "default": 1.0, "group": "Rotation"},
            {"key": "keep_point", "label": "Keep the same sample point on the beam (S-T, S-N, S-Z follow)",
             "type": "bool", "default": True, "group": "Rotation"},
            {"key": "optic", "label": "Focusing optic in use", "type": "choice", "choices": ["ZP", "Capillary"],
             "default": (config.get("collision_check") or {}).get("optic", "ZP"), "group": "Rotation"},
            {"key": "keep", "label": "Kept per point", "type": "choice", "choices": KEEP_CHOICES,
             "default": "E vs K (image)", "group": ANALYSER},
            DEFLX_FIXED,
        ]

    def view_for(self, params):
        return "map" if params["keep"] == "E vs K (image)" else "curve"

    def check(self, params, config):
        self.check_regions(params["regions"])
        if not any(r["enabled"] for r in params["regions"]):
            raise ScanError("Enable at least one energy region")
        if params["angle_from"] is None or params["angle_to"] is None:
            raise ScanError("The start and end angles are needed")
        for key in ("angle_from", "angle_to"):
            check_axis_value(config, params["axis"], params[key], "Rotation")

    def _angles(self, params):
        from .preflight import angles
        return angles(params["angle_from"], params["angle_to"], params["angle_step"])

    def count(self, params):
        return len(self._angles(params)) * len([r for r in params["regions"] if r["enabled"]])

    @staticmethod
    def order(current, target):
        """Move order between two angles: S-N first when it goes away from the analyser (+SN), else last."""
        keys = [k for k in target if k != "S-N"]
        if "S-N" not in target:
            return keys
        away = current.get("S-N") is None or target["S-N"] > current["S-N"]
        return (["S-N"] + keys) if away else (keys + ["S-N"])

    def trajectory(self, gateway, config, params):
        """(stage, [state of every angle]) from the positions read now."""
        from . import preflight
        now = preflight.read_positions(gateway, config)
        stage = preflight.Stage(params["optic"], now)
        angles_ = self._angles(params)
        if params["keep_point"]:
            return stage, stage.tracking(params["axis"], angles_), now
        return stage, [{params["axis"]: a} for a in angles_], now

    def preflight(self, gateway, config, params):
        from . import preflight
        stage, targets, now = self.trajectory(gateway, config, params)
        notes = []
        if params["keep_point"]:
            first, last = targets[0], targets[-1]
            notes.append("same sample point: S-T %.3f..%.3f, S-N %.3f..%.3f, S-Z %.3f..%.3f mm follow %s (%s)" % (
                first["S-T"], last["S-T"], first["S-N"], last["S-N"], first["S-Z"], last["S-Z"], params["axis"],
                stage.describe()))
        if not preflight.settings(config)["enabled"]:
            stage = None
            notes.append("anti-collision check OFF (config/acquisition.json, collision_check.enabled)")
        states = [state for state, _ in preflight.path(targets, start=_model_start(now, targets), order=self.order)]
        return _check_states(config, stage, states, notes, "rotation state", targets)

    def run(self, ctx, params):
        regions = [(i, r) for i, r in enumerate(params["regions"], 1) if r["enabled"]]
        stage, targets, now = self.trajectory(ctx.gateway, ctx.config, params)
        if params["keep_point"]:
            ctx.say("same sample point kept: %s" % stage.describe())
        total, done, configured = self.count(params), 0, None
        ctx.start_recording(self.id)
        if params.get("deflx") is not None:
            ctx.set_deflector_x(params["deflx"])
        current = _model_start(now, targets)
        for target in targets:
            for axis in self.order(current, target):
                ctx.move(axis, target[axis])
            current = dict(current, **target)
            angle = target[params["axis"]]
            for r_index, region in regions:
                ctx.new_entry()
                if configured != r_index:
                    ctx.configure(region, self.detector(params))
                    configured = r_index
                ctx.start_region(r_index, region)
                result = ctx.acquire(dwell_s=(region["step_time_ms"] or 0) / 1000.0)
                done += 1
                record = {"region": r_index, "x": angle, "x_label": "%s (deg)" % params["axis"]}
                record.update({k: target[k] for k in ("S-T", "S-N", "S-Z") if k in target})
                ctx.point(dict(record, **keep_fields(result, params["keep"])), done, total)
        ctx.end_recording()


class SigRayMcpScan(Scan):
    """Alignment of the capillary (SigRay), as SigRay_hv_MCP.moml: a 2D scan (X slow, Y fast; PI X x PI Z) and, at every
    point, the intensity of the MCP seen by the CX0 camera (config/acquisition.json "mcp"); optionally repeated at
    several photon energies, the exposure time going linearly from its first to its last value with the energy."""
    id, title, source, in_queue = "sigray_mcp", "SigRay vs MCP (capillary alignment)", "SigRay_hv_MCP", True
    uses_analyser = False
    view = "raster"
    description = ("Capillary alignment: raster two axes (default PI X slow, PI Z fast, as SigRay_hv_MCP) and read the "
                   "MCP intensity on the CX0 camera at every point (sum of its image, or of a ROI): the image of the "
                   "MCP intensity on the 2D plane. Photon energies (optional): the raster is repeated at each energy, "
                   "the exposure time going linearly from 'first' to 'last'. The analyser is not used.")
    tables = []

    def _fields(self, config):
        axes = list(config["motors"]["axes"])
        return [
            {"key": "x_axis", "label": "X axis (slow)", "type": "choice", "choices": axes,
             "default": "PI X" if "PI X" in axes else axes[0], "group": "Scan"},
            {"key": "x_from", "label": "X from", "type": "number", "default": 110.0, "group": "Scan"},
            {"key": "x_to", "label": "X to", "type": "number", "default": 190.0, "group": "Scan"},
            {"key": "x_step", "label": "X step", "type": "number", "default": 1.0, "group": "Scan"},
            {"key": "y_axis", "label": "Y axis (fast)", "type": "choice", "choices": axes,
             "default": "PI Z" if "PI Z" in axes else axes[-1], "group": "Scan"},
            {"key": "y_from", "label": "Y from", "type": "number", "default": 50.0, "group": "Scan"},
            {"key": "y_to", "label": "Y to", "type": "number", "default": 250.0, "group": "Scan"},
            {"key": "y_step", "label": "Y step", "type": "number", "default": 10.0, "group": "Scan"},
            {"key": "hv_from", "label": "Photon energy first (eV; empty = as it is, one raster)", "type": "number",
             "default": None, "group": "Photon energy and exposure"},
            {"key": "hv_to", "label": "Photon energy last (eV)", "type": "number", "default": None,
             "group": "Photon energy and exposure"},
            {"key": "hv_step", "label": "Photon energy step (eV)", "type": "number", "default": 25.0,
             "group": "Photon energy and exposure"},
            {"key": "exposure_first_ms", "label": "MCP exposure at the first energy (ms; empty = as it is)",
             "type": "number", "default": None, "group": "Photon energy and exposure"},
            {"key": "exposure_last_ms", "label": "MCP exposure at the last energy (ms)", "type": "number",
             "default": None, "group": "Photon energy and exposure"},
            {"key": "roi", "label": "ROI of the camera image: x, y, width, height (empty = whole image)",
             "type": "text", "default": "", "group": "Photon energy and exposure"},
            {"key": "optic", "label": "Focusing optic in use (anti-collision model)", "type": "choice",
             "choices": ["Capillary", "ZP"], "default": "Capillary", "group": "Scan"},
        ]

    def check(self, params, config):
        if params["x_axis"] == params["y_axis"]:
            raise ScanError("The X and Y axes must be different")
        for name, a in (("X", "x"), ("Y", "y")):
            for key in ("%s_from" % a, "%s_to" % a):
                if params[key] is None:
                    raise ScanError("%s: from and to are needed" % name)
                check_axis_value(config, params["%s_axis" % a], params[key], name)
        if (params["hv_from"] is None) != (params["hv_to"] is None):
            raise ScanError("Give both photon energies (first and last), or none")
        params["_roi"] = self._roi(params["roi"])

    @staticmethod
    def _roi(text):
        text = str(text or "").strip()
        if not text:
            return None
        try:
            x, y, w, h = [int(float(v)) for v in text.replace(";", ",").split(",")]
        except ValueError:
            raise ScanError("ROI: four numbers x, y, width, height (or empty)")
        if w <= 0 or h <= 0:
            raise ScanError("ROI: the width and the height must be positive")
        return x, y, w, h

    def _energies(self, params):
        if params["hv_from"] is None:
            return [None]
        return frange(params["hv_from"], params["hv_to"], params["hv_step"])

    def _exposure(self, params, k, n):
        first, last = params["exposure_first_ms"], params["exposure_last_ms"]
        if first is None:
            return None
        if last is None or n <= 1:
            return float(first)
        return float(first) + (float(last) - float(first)) * k / float(n - 1)

    def photon_energies(self, params, current):
        energies = [e for e in self._energies(params) if e is not None]
        return energies or super(SigRayMcpScan, self).photon_energies(params, current)

    def count(self, params):
        return len(self._energies(params)) * len(frange(params["x_from"], params["x_to"], params["x_step"])) * \
            len(frange(params["y_from"], params["y_to"], params["y_step"]))

    def preflight(self, gateway, config, params):
        from . import preflight
        stage, notes, now = _collision_stage(gateway, config, params["optic"])
        xs = frange(params["x_from"], params["x_to"], params["x_step"])
        ys = frange(params["y_from"], params["y_to"], params["y_step"])
        targets = preflight.extremes(params["x_axis"], xs, params["y_axis"], ys)
        states = [state for state, _ in preflight.path(targets, start=_model_start(now, targets))]
        return _check_states(config, stage, states, notes, "move", targets)

    @staticmethod
    def intensity(image, roi):
        """Sum of the camera image (or of the ROI x, y, w, h); a scalar is taken as it is."""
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

    def _frame(self, ctx, mcp, exposure_ms):
        """Wait for a frame taken entirely after the last move: two new frames (currentFrame), at most
        mcp.frame_timeout_s; without currentFrame, twice the exposure time."""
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
        return ctx.read_value(mcp["camera"], mcp["image_attribute"])

    def run(self, ctx, params):
        mcp = dict(DEFAULT_MCP, **(ctx.config.get("mcp") or {}))
        xs = frange(params["x_from"], params["x_to"], params["x_step"])
        ys = frange(params["y_from"], params["y_to"], params["y_step"])
        energies = self._energies(params)
        total, done = self.count(params), 0
        ctx.say("MCP: %s (image %s%s)" % (mcp["camera"], mcp["image_attribute"],
                                          ", ROI %s" % (params["_roi"],) if params["_roi"] else ""))
        if mcp.get("start_command") and ctx._act("start the MCP camera (%s %s)" % (mcp["camera"], mcp["start_command"])):
            state = ctx.gateway.read_state(mcp["camera"])
            if str(state).upper() not in [s.upper() for s in mcp.get("running_states", ["RUNNING"])]:
                ctx.gateway.command(mcp["camera"], mcp["start_command"])
        if energies != [None]:
            ctx.warn_beam(energies)
        for k, hv in enumerate(energies):
            if hv is not None:
                ctx.set_photon_energy(hv)
            exposure = self._exposure(params, k, len(energies))
            if exposure is not None and ctx._act("MCP exposure time %.4g ms   (%s/%s)" % (
                    exposure, mcp["camera"], mcp["exposure_attribute"])):
                ctx.gateway.write_attribute(mcp["camera"], mcp["exposure_attribute"], float(exposure))
            for ix, x in enumerate(xs):
                ctx.move(params["x_axis"], x)
                for iy, y in enumerate(ys):
                    ctx.move(params["y_axis"], y)
                    value = self.intensity(self._frame(ctx, mcp, exposure), params["_roi"])
                    done += 1
                    record = {"ix": ix, "iy": iy, "x": x, "y": y, "nx": len(xs), "ny": len(ys),
                              "x_label": params["x_axis"], "y_label": params["y_axis"],
                              "total": value if value is not None else 0.0, "mcp_intensity": value}
                    if hv is not None:
                        record.update(hv=hv, exposure_ms=exposure)
                    ctx.point(record, done, total)
        return "MCP intensity on %d x %d points%s" % (len(xs), len(ys), (" at %d photon energies" % len(energies))
                                                      if energies != [None] else "")


DEFAULT_MCP = {"camera": "i12-m-cx0/dt/vg.1-lima", "exposure_attribute": "exposureTime", "image_attribute": "image",
               "frame_attribute": "currentFrame", "start_command": "Start", "running_states": ["RUNNING"],
               "frame_timeout_s": 5.0, "settle_s": 0.1, "default_exposure_ms": 100.0}


ALL = [MotorScan(), RotationScan(), MapCutScan(), PhotonEnergyScan(), SpemScan(), FocusScan(), BeamlineAlignment(),
       SigRayMcpScan(), SetBeam(), AnalyserTest()]
