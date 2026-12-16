# -*- coding: utf-8 -*-
"""
The scans of the Data acquisition program:

    motor_scan          Motor scan          one or two axes (any motor, DeflX, hv*) x the analyser, as the ScanServer
                                            (sequences LineScan, Multi_LineScan, AzimuthalMBS); E vs K, EDC or total per
                                            point; an S-Rn / S-Rz axis keeps the sample point on the beam (QuickAlignment)
    sigray_mcp          SigRay vs MCP       capillary (SigRay) alignment: 2D scan (PI X x PI Z) x the MCP intensity of the
                                            CX0 camera, optionally at several photon energies (sequence SigRay_hv_MCP)
    map_cut             Map/Cut Scan        (COOX screen view_Multi_Arpes_DeflX, sequence Multi_Arpes_DeflX)
    photon_energy       Photon Energy Scan  (COOX screen view_PhD, sequence PhD)
    spem                SPEM                (COOX screen view_microscope, sequence SPEM)
    focus               Focus Scan          (COOX screen view_Align_ZP_OSA)
    beamline_alignment  Beamline Alignment  (COOX screen view_Beamline_Homing_Alig2: M1A scan on two diodes)
    set_beam            photon energy / polarisation step, only for the scan sequence (queue)

    * The scans that change the photon energy while measuring (photon_energy, the axis hv of motor_scan) are greyed
      "Waiting for calibration" and refused while config/acquisition.json energy_dependent_scans.available is false:
      nothing follows the ZP / capillary focus, HU60 / HU256 or the optics set-up yet (owner, 2026-12-02).

ALL OF THEM ARE THE SAME SCAN (acquisition/generic.py, as the ScanServer: 0-2 axes x a sensor, an optional outer
loop of positions or photon energies): each window here only turns its form into a generic Plan (plan()), and
generic.execute runs it; generic.check makes the checks before the start. The windows are quick forms for the
usual cases; the Motor scan is the general one.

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
from . import generic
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
                   "default": "All", "choices_from_rows": "positions"}     # the window offers only existing rows
DEFLX_FIXED = {"key": "deflx", "label": "DeflX (fixed during the scan; empty = leave as it is)", "type": "number",
               "default": None, "group": ANALYSER}
FIXED_MODE_FIELDS = [
    {"key": "lens_mode", "label": "Lens mode", "type": "option", "options": "lens_mode", "default": "L4Ang0d8",
     "group": ANALYSER},
    {"key": "pass_energy", "label": "Pass energy", "type": "option", "options": "pass_energy", "default": "PE050",
     "group": ANALYSER},
    {"key": "fix_energy", "label": "Centre energy (eV)", "type": "number", "default": 95.0, "group": ANALYSER},
    {"key": "step_time_ms", "label": "Step time (ms)", "type": "number", "default": 100.0, "group": ANALYSER},
    {"key": "n_scans", "label": "Nb scans", "type": "int", "default": 1, "group": ANALYSER},
    DEFLX_FIXED,
]
# The slices of each cut saved in the file (2D scans keeping the cuts): combined when the point is saved, so
# the file is smaller; the analyser's own detector settings are not changed for it. "All": as measured.
SAVED_SLICES_CHOICES = ["All", "400", "200", "100", "80", "50", "40", "20", "10"]
SAVED_SLICES = {"key": "saved_slices", "label": "Slices saved in the file", "type": "choice",
                "choices": SAVED_SLICES_CHOICES, "default": "All", "group": ANALYSER,
                "help": "The angle slices of each cut are combined (summed) to this number when the point is "
                        "saved, to keep the file small; the analyser itself measures as it is set."}

# SPEM / Focus: thousands of points, so 20 slices by default (the practice of COOX's SPEM images: about 260 MB for
# 4000 points instead of 10 GB); All can still be chosen for a small image.
RASTER_SAVED_SLICES = dict(SAVED_SLICES, default="20")


def saved_slices(params):
    """The number of slices to save (None: all), from the field "Slices saved in the file"."""
    value = str(params.get("saved_slices") or "All").strip()
    if value.lower() in ("", "all", "none"):
        return None
    try:
        number = int(float(value))
    except ValueError:
        raise ScanError("Slices saved in the file: a whole number, or All (got %s)" % value)
    if number < 1:
        raise ScanError("Slices saved in the file: at least 1 (got %s)" % value)
    return number


def detector_home(config):
    """The detector window set before every analyser scan (config "detector_home": StartX, EndX: the energy
    direction of the detector; StartY, EndY, NoSlices: the angle direction), so
    every point is measured on the whole detector, whatever was left on the analyser; {} when not configured."""
    home = config.get("detector_home") or {}
    return {k: home[k] for k in ("first_x", "last_x", "first_y", "last_y", "slices") if home.get(k) is not None}


# The analyser settings of the forms that the window fills from the analyser as it is now (block "analyser",
# "attributes" of config/acquisition.json) when it opens: form key -> key of "attributes".
FROM_ANALYSER = {"deflx": "defl_x", "mode": "acquisition", "lens_mode": "lens_mode", "pass_energy": "pass_energy",
                 "fix_energy": "center_ke", "low_energy": "start_ke", "high_energy": "end_ke",
                 "energy_step": "step_size", "step_time_ms": "step_time", "n_scans": "n_scans"}


def axis_row(axis, title, defaults=None, group="Scan limits"):
    """The from / to / step fields of one scanned axis, shown on ONE line named after the motor (axis "x" or "y")."""
    defaults = defaults or {}
    return [{"key": "%s_%s" % (axis, part), "label": "%s %s" % (title, part if part != "step" else "step size"),
             "type": "number", "default": defaults.get(part), "group": group, "axis": axis, "part": part}
            for part in ("from", "to", "step")]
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
    return {k: result[k] for k in ("image", "energies", "angles", "angle_name") if result.get(k) is not None}


def region_seconds(region):
    """How long one cut of the region lasts: Frames (ms) x NoScans, x the energy steps in Swept
    (generic.region_seconds)."""
    return generic.region_seconds(region)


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


KEEP_CHOICES = generic.KEEP_CHOICES



def _optic_default(config, fallback=None, choices=("ZP", "Capillary", "None")):
    """The default optic of a scan form: the global optic in use (config/current_optics.py, the Beamtime Assistant's
    Current optics) when it is set and offered, else collision_check.optic of the config, else `fallback`."""
    from config import current_optics
    given = (config.get("collision_check") or {}).get("optic", fallback or "ZP") if fallback is None else fallback
    optic = current_optics.collision_optic(None)
    return optic if optic in choices else given

ENERGY_OPTIC_TITLES = {"ZP": "zone plate", "Capillary": "capillary", "None": "macro mirror (no ZP / capillary)"}


def energy_scan_refusal(config, optic):
    """None when a scan that changes the photon energy while measuring may run with this focusing optic (ZP /
    Capillary / None = macro mirror); otherwise the text of the refusal ("Waiting for calibration: ...").
    config/acquisition.json "energy_dependent_scans": "available" true opens it for every optic; else
    "optics": {optic: {"available", "message", "reason"}} (owner, 2026-12-03: Capillary and macro mirror open, the
    zone plate waits for its calibration)."""
    spec = config.get("energy_dependent_scans") or {}
    if spec.get("available", False):
        return None
    per = (spec.get("optics") or {}).get(optic) or {}
    if per.get("available", False):
        return None
    return "%s: %s" % (per.get("message", spec.get("message", "Waiting for calibration")), per.get(
        "reason", spec.get("reason", "the photon energy dependence of the optics is not calibrated yet.")))


def energy_optics_open(config):
    """The optics (ZP / Capillary / None) with which the energy-dependent scans may run."""
    return [o for o in ("Capillary", "None", "ZP") if energy_scan_refusal(config, o) is None]


def energy_scans_waiting(config):
    """None when the scans that change the photon energy while measuring may run with at least one optic;
    otherwise the text the windows show ("Waiting for calibration: ..."), config/acquisition.json
    "energy_dependent_scans". Which optic may run: energy_scan_refusal()."""
    if energy_optics_open(config):
        return None
    return energy_scan_refusal(config, "ZP")


def energy_optic(params):
    """The focusing optic of an energy-dependent scan: its field "optic"; None (macro mirror) in the setups
    without ZP / capillary ("_no_optic")."""
    return "None" if params.get("_no_optic") else params.get("optic")


def fermi_calibration(config):
    """[(hv, kinetic energy of the gold Fermi edge), ...] sorted by hv: config/acquisition.json
    photon_energy_calibration.points (measured on gold; owner 2026-12-16)."""
    points = ((config or {}).get("photon_energy_calibration") or {}).get("points") or []
    return sorted((float(h), float(e)) for h, e in points)


def fermi_level_at(points, hv):
    """The Fermi edge's kinetic energy at hv: linear between the calibration points, straight lines beyond."""
    hv = float(hv)
    if len(points) == 1:
        return points[0][1] + hv - points[0][0]
    if hv <= points[0][0]:
        (h0, e0), (h1, e1) = points[0], points[1]
    elif hv >= points[-1][0]:
        (h0, e0), (h1, e1) = points[-2], points[-1]
    else:
        k = next(i for i in range(1, len(points)) if hv <= points[i][0])
        (h0, e0), (h1, e1) = points[k - 1], points[k]
    return e0 + (e1 - e0) * (hv - h0) / ((h1 - h0) or 1.0)


def energy_optic_field(config):
    """The field "optic" of the energy-dependent scans: only the optics whose photon energy dependence is
    calibrated (energy_dependent_scans of config/acquisition.json)."""
    choices = energy_optics_open(config) or ["Capillary", "None", "ZP"]
    closed = ["%s (%s)" % (ENERGY_OPTIC_TITLES[o], energy_scan_refusal(config, o))
              for o in ("Capillary", "None", "ZP") if o not in choices]
    return {"key": "optic", "label": "Focusing optic in use (None = macro mirror)", "type": "choice",
            "choices": choices, "default": _optic_default(config, choices[0], choices), "group": "Optic",
            "help": "Capillary: nothing moves with the photon energy (working distance unchanged, 70 / 95 eV, "
                    "2026-12-03). Macro mirror: no optic at the sample. The exit slit aperture (mono1/exitSlitAperture) follows the "
                    "photon energy (energy_dependent_scans.exit_slit)." +
                    ("   |   Not yet: " + "; ".join(closed) if closed else "")}


def check_energy_optic(params, config, what):
    """Raises ScanError when this scan may not change the photon energy with its optic."""
    optic = energy_optic(params)
    text = energy_scan_refusal(config, optic)
    if text:
        raise ScanError("%s with the %s: %s" % (what, ENERGY_OPTIC_TITLES.get(optic, optic), text))


class Scan(object):
    id, title, description, source = "", "", "", ""
    fields, tables = [], []
    uses_analyser = True

    @property
    def needs_beam(self):
        """Measures the beam with the analyser or the MCP: VS.10 (CX0) must be open (config "beam_shutter")."""
        return self.uses_analyser
    queue_only = False                  # True: no tab of its own, only a step of the scan sequence
    save_result = True                  # False: a test run, no result file
    in_queue = False                    # True: can be added to the scan sequence
    view = "curve"                      # what the Data viewer draws on the left: curve | map | raster | cut
    live_view = True                    # False: not shown in the Data viewer (it keeps the scan it shows)


    def schema(self, config):
        return {"id": self.id, "title": self.title, "description": self.description, "coox_screen": self.source,
                "fields": self._fields(config), "tables": self.tables, "uses_analyser": self.uses_analyser,
                "queue_only": self.queue_only, "in_queue": self.in_queue, "axis_names": self.axis_names(config),
                "units": {k: v.get("unit", "") for k, v in config.get("motors", {}).get("axes", {}).items()},
                "waiting": self.waiting(config)}

    def waiting(self, config):
        """Text when this scan is greyed out (e.g. 'Waiting for calibration: ...'), else None."""
        return None

    def refuse(self, params, config):
        """Raises ScanError when these parameters may not run now (checked first by clean())."""
        return None

    def axis_names(self, config):
        """How the form names its scanned axes after the motors: {"x": {"field": key, "map": {value: motor}},
        "y": ...} ("map" None: the value of the field is the motor itself); {} for no scanned motor axis."""
        return {}

    def _fields(self, config):
        return self.fields

    def clean(self, params, config):
        """Fill defaults, convert types, check. Returns a new dict."""
        self.refuse(params, config)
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

    def plan(self, params, config, now):
        """The plan of this scan for the generic scan (acquisition/generic.py); `now`: the positions read before it
        (only those needs_positions asks for). None: a scan with its own run() (SetBeam, AnalyserTest)."""
        return None

    def needs_positions(self, params):
        """True when the plan needs the positions read before the start (a rotation keeping the sample point)."""
        return False

    def preflight(self, gateway, config, params):
        """Checks on the positions read now, before anything moves (dry runs too): limits, anti-collision, size of
        2D scans (generic.check). Returns notes for the scan log; raises preflight.PreflightError."""
        from . import preflight
        now = preflight.read_positions(gateway, config)
        plan = self.plan_for(params, config, now)
        return [] if plan is None else generic.check(gateway, config, plan, now)

    def plan_for(self, params, config, now):
        """self.plan, with the setup of the end station: in the test without beam and without ZP / capillary
        (params "_no_optic", set by the ScanManager) the anti-collision model has no optic body."""
        plan = self.plan(params, config, now)
        if plan is not None and params.get("_no_optic"):
            plan.optic = "None"
        return plan

    def photon_energies(self, params, current):
        """Photon energies (eV) this scan uses, for the polarisation warnings; current: the energy now."""
        return [current] if current is not None else []

    def count(self, params):
        raise NotImplementedError

    def acquisition_seconds(self, params, config):
        """Time spent measuring (analyser cuts: step time x Nb scans, dwell times) for these parameters, without
        the moves; None when not known."""
        try:
            plan = self.plan_for(params, config, {})
        except Exception:                               # noqa: BLE001 (a plan needing the positions now)
            return None
        return None if plan is None else plan.acquisition_seconds()

    def run(self, ctx, params):
        """The generic scan, with the plan of this scan window."""
        from . import preflight
        now = preflight.read_positions(ctx.gateway, ctx.config) if self.needs_positions(params) else {}
        return generic.execute(ctx, self.plan_for(params, ctx.config, now))

    @staticmethod
    def detector(params, config=None):
        """The detector window set before the scan, with the analyser settings: the whole detector
        (config "detector_home"), whatever was left on the analyser, so every scan measures on the same window;
        a value the scan's parameters name (API) instead of it. Without detector_home: left as it is."""
        window = dict(detector_home(config or {}))
        window.update({k: params.get(k) for k in ("first_x", "last_x", "first_y", "last_y", "slices")
                       if params.get(k) is not None})
        return window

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
    description = ("For every enabled energy region, at its sample position(s): step the analyser "
                   "deflector DeflX and record one spectrum per DeflX value. DeflX from = to gives a single cut; "
                   "a range gives a map.")
    ROUGH = ("S-N", "S-Z", "S-T")
    fields = []
    tables = [
        {"key": "regions", "label": "Energy regions. 'Sample position' = the row number of the table 'Sample "
                                     "positions' where this region is measured (All = at every position of the table). "
                                     "DeflX from = to: one cut; a range: a map.", "max_rows": 4, "group": ANALYSER,
         "columns": REGION_COLUMNS[:1] + [POSITION_COLUMN] + REGION_COLUMNS[1:] + [
             {"key": "deflx_from", "label": "DeflX from", "type": "number", "default": -1.0},
             {"key": "deflx_to", "label": "DeflX to", "type": "number", "default": 1.0},
             {"key": "deflx_step", "label": "DeflX step", "type": "number", "default": 0.5}],
         "default_rows": [{"enabled": True, "fix_energy": 95.0}]},
        {"key": "positions", "label": "Sample positions (empty cell = do not move that axis). The row number on "
                                       "the left is the one chosen in the column 'Sample position' of the energy "
                                       "regions (only the positions chosen there are measured). 'Rough': move "
                                       "S-N, S-Z, S-T to this row (off: they stay, only PI X / PI Y move).",
         "max_rows": 20, "group": "Sample positions", "monitor": True,
         "columns": [{"key": "rough", "label": "Rough", "type": "bool", "default": True},
                     {"key": "S-N", "label": "S-N", "type": "number", "default": None},
                     {"key": "S-Z", "label": "S-Z", "type": "number", "default": None},
                     {"key": "S-T", "label": "S-T", "type": "number", "default": None},
                     {"key": "PI X", "label": "PI X", "type": "number", "default": None},
                     {"key": "PI Y", "label": "PI Y", "type": "number", "default": None}],
         "default_rows": [{"rough": True}]},
    ]
    AXES = ("S-N", "S-Z", "S-T", "PI X", "PI Y")

    def check(self, params, config):
        self.check_regions(params["regions"])
        positions = params["positions"]
        for i, position in enumerate(positions, 1):
            for axis in self.moved_axes(position):
                check_axis_value(config, axis, position.get(axis), "Sample position %d" % i)
        for i, r in enumerate(params["regions"], 1):
            where = str(r.get("position") or "All").strip()
            if not r["enabled"] or where.lower() == "all":
                continue
            if not where.isdigit() or not 1 <= int(where) <= len(positions):
                raise ScanError("Region %d: sample position '%s' is not a row of the table 'Sample positions' "
                                "(%d row(s))" % (i, where, len(positions)))

    def moved_axes(self, position):
        """The axes of a row of 'Sample positions' that are moved: PI X / PI Y, and S-N / S-Z / S-T when its
        switch 'Rough' is on."""
        return [a for a in self.AXES if position.get("rough", True) or a not in self.ROUGH]

    def view_for(self, params):
        """One cut per region and position (DeflX from = to everywhere): no map on the left of the viewer."""
        regions = [r for r in params.get("regions") or [] if r.get("enabled")]
        if regions and all(len(frange(r["deflx_from"], r["deflx_to"], r["deflx_step"])) == 1 for r in regions):
            return "single_cut"
        return self.view

    def _positions(self, params):
        """[(row number of the position, position, [(row number of the region, region), ...]), ...]"""
        plan = []
        for p_index, position in enumerate(params["positions"], 1):
            regions = [(r_index, r) for r_index, r in enumerate(params["regions"], 1) if r["enabled"]
                       and str(r.get("position") or "All").strip().lower() in ("all", str(p_index))]
            if regions:                                  # a position without any region is not visited
                plan.append((p_index, position, regions))
        return plan

    def count(self, params):
        return sum(len(frange(r["deflx_from"], r["deflx_to"], r["deflx_step"]))
                   for _, _, regions in self._positions(params) for _, r in regions)

    def plan(self, params, config, now):
        """Outer loop: the sample positions (with their regions); regions OUTSIDE the DeflX points (order of
        Multi_ARPES_DeflX.moml); on the beamline the ScanServer may step DeflX (scanserver.py)."""
        outer = [{"say": "sample position %d: region(s) %s%s" % (
                      p_index, ", ".join(str(i) for i, _ in regions),
                      "" if position.get("rough", True) else "; rough motors S-N, S-Z, S-T NOT moved (switch 'Rough' "
                                                             "off): only PI X / PI Y"),
                  "moves": [(axis, position.get(axis)) for axis in self.moved_axes(position)],
                  "record": {"position": p_index}, "regions": regions, "skip_if_there": True}
                 for p_index, position, regions in self._positions(params)]
        deflx = generic.Axis("DeflX", lambda region: frange(region["deflx_from"], region["deflx_to"],
                                                            region["deflx_step"]))
        return generic.Plan(self.id, [deflx], regions=[], detector=self.detector(params, config), region_loop="outside",
                            outer=outer)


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
        {"key": "follow_hv", "label": "Window follows hv", "type": "bool", "default": True,
         "group": "Energy scan range",
         "help": "The energy regions are set for hv initial; at each hv they move by hv - hv initial (off: the same "
                 "kinetic energies at every hv, as before)."},
        {"key": "fermi_calibration", "label": "Gold E_F calibration", "type": "bool", "default": False,
         "group": "Energy scan range",
         "help": "The window moves by E_F(hv) - E_F(hv initial) from the gold Fermi-edge calibration "
                 "(photon_energy_calibration.points): the Fermi edge stays at the same place on the analyser's "
                 "energy axis at every hv. Refused while the calibration is not measured."},
        DEFLX_FIXED,
    ]
    tables = [{"key": "regions", "label": "Energy regions", "max_rows": 4, "columns": REGION_COLUMNS,
               "group": ANALYSER, "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]

    def _fields(self, config):
        return self.fields + [energy_optic_field(config)]

    def waiting(self, config):
        return energy_scans_waiting(config)

    def refuse(self, params, config):
        text = energy_scans_waiting(config)
        if text:
            raise ScanError("Photon Energy Scan: %s" % text)
        optic = params.get("optic") or energy_optic_field(config)["default"]
        check_energy_optic(dict(params, optic=optic), config, "Photon Energy Scan")

    def check(self, params, config):
        self.check_regions(params["regions"])
        if params["hv_start"] is None or params["hv_end"] is None:
            raise ScanError("The initial and final photon energies are needed")
        if params.get("fermi_calibration"):
            points = fermi_calibration(config)
            if len(points) < 2:
                raise ScanError("Gold Fermi-edge calibration: not measured yet (photon_energy_calibration.points in "
                                "config/acquisition.json has %d point(s), 2 at least are needed). Measure it first: "
                                "the kinetic energy of the gold Fermi edge at several photon energies over the range "
                                "of your scans; or untick 'Gold E_F calibration' (the window then "
                                "follows hv - hv initial)." % len(points))

    @staticmethod
    def window_shift(params, config, hv):
        """(the shift of the energy window at hv, eV; the gold Fermi edge's kinetic energy at hv or None). Not
        following hv: 0. With the calibration: E_F(hv) - E_F(hv initial), so the Fermi edge stays at the same place
        on the detector; else hv - hv initial (the work function taken as constant)."""
        if not params.get("follow_hv", True):
            return 0.0, None
        start = float(params["hv_start"])
        if params.get("fermi_calibration"):
            points = fermi_calibration(config)
            fermi = fermi_level_at(points, hv)
            return fermi - fermi_level_at(points, start), fermi
        return float(hv) - start, None

    def photon_energies(self, params, current):
        return frange(params["hv_start"], params["hv_end"], params["hv_step"])

    def count(self, params):
        return len(frange(params["hv_start"], params["hv_end"], params["hv_step"])) * \
            len([r for r in params["regions"] if r["enabled"]])

    def plan(self, params, config, now):
        """hv x the regions INSIDE (at every energy each region; set once with one region), as PhD.moml."""
        regions = list(enumerate([r for r in params["regions"] if r["enabled"]], 1))
        hv = frange(params["hv_start"], params["hv_end"], params["hv_step"])
        def region_at(region, x):
            shift, fermi = self.window_shift(params, config, x)
            moved = dict(region)
            for key in ("low_energy", "high_energy", "fix_energy"):
                if moved.get(key) is not None:
                    moved[key] = round(float(moved[key]) + shift, 6)
            extra = {"energy_shift": round(shift, 6)}
            if fermi is not None:
                extra["fermi_level_ke"] = round(fermi, 6)
            return moved, extra
        says = [generic.exit_slit_says(config, hv)]
        if params.get("follow_hv", True):
            points = fermi_calibration(config)
            says.append("energy window: set for hv initial %g eV, moved at each hv by %s" % (
                float(params["hv_start"]), "the gold Fermi-edge calibration E_F(hv) - E_F(hv initial) (%d points, "
                "%g .. %g eV)" % (len(points), points[0][0], points[-1][0]) if params.get("fermi_calibration")
                else "hv - hv initial"))
            if params.get("fermi_calibration") and (min(hv) < points[0][0] or max(hv) > points[-1][0]):
                says.append("WARNING: the scan goes outside the calibrated hv range (%g .. %g eV): the calibration "
                            "is extended in straight lines there" % (points[0][0], points[-1][0]))
        else:
            says.append("energy window: the same kinetic energies at every hv (not following hv)")
        return generic.Plan(self.id, [generic.Axis("hv", hv)], regions=regions, detector=self.detector(params, config),
                            deflx=params["deflx"], warn_energies=hv, follow_energy=True,
                            says=[s for s in says if s], region_at=region_at if params.get("follow_hv", True) else None)


# --------------------------------------------------------------------------
class RasterScan(Scan):
    """2D raster with the analyser in fixed mode: X is the SLOW axis (outer loop), Y the FAST axis."""
    tables = []
    view = "raster"

    def _axes(self, params, config):
        raise NotImplementedError

    def _range_fields(self):
        """X: slow axis (outer loop), Y: fast axis. The time per point is the step time of the analyser
        settings."""
        return axis_row("x", "X (slow)", {"from": -1.0, "to": 1.0, "step": 0.2}) + \
            axis_row("y", "Y (fast)", {"from": -1.0, "to": 1.0, "step": 0.2})

    def clean(self, params, config):
        params = dict(params or {})
        if params.get("step_time_ms") in (None, "") and params.get("dwell_s") not in (None, ""):
            params["step_time_ms"] = float(params["dwell_s"]) * 1000.0     # parameters saved before 2026-12-01
        return super(RasterScan, self).clean(params, config)

    def check(self, params, config):
        x_axis, y_axis = self._axes(params, config)
        if x_axis == y_axis:
            raise ScanError("The X and Y axes must be different")
        for axis in (x_axis, y_axis):
            if axis not in config["motors"]["axes"]:
                raise ScanError("Axis '%s' is not defined in config/acquisition.json" % axis)
        for key in ("x_from", "x_to", "y_from", "y_to"):
            if params[key] is None:
                raise ScanError("The scan limits are needed (%s: from and to)" % (x_axis if key[0] == "x" else y_axis))
        if params.get("step_time_ms") is None or params["step_time_ms"] < 0 or \
                (params.get("n_scans") is not None and params["n_scans"] < 1):
            raise ScanError("Analyser settings: a step time (ms, not negative) is needed, and at least 1 scan")
        for axis, keys in ((x_axis, ("x_from", "x_to")), (y_axis, ("y_from", "y_to"))):
            for key in keys:                            # motor limits: refused before anything moves
                check_axis_value(config, axis, params[key], "%s (%s)" % (axis, "X, slow" if key[0] == "x"
                                                                          else "Y, fast"))
        params["_x_axis"], params["_y_axis"] = x_axis, y_axis

    def count(self, params):
        return len(frange(params["x_from"], params["x_to"], params["x_step"])) * \
            len(frange(params["y_from"], params["y_to"], params["y_step"]))

    def before_moves(self, params):
        """The moves made once before the first point (SPEM rough image: the piezo stage to its centre)."""
        return dict(params.get("_before") or {})

    def plan(self, params, config, now):
        """2D raster, X slow, Y fast, the analyser in fixed mode: the total intensity and the cut of every point."""
        x_axis, y_axis = params["_x_axis"], params["_y_axis"]
        region = {"mode": "Fixed", "fix_energy": params["fix_energy"], "lens_mode": params["lens_mode"],
                  "pass_energy": params["pass_energy"], "n_scans": params["n_scans"],
                  "step_time_ms": params.get("step_time_ms") or 0.0}
        axes = [generic.Axis(x_axis, frange(params["x_from"], params["x_to"], params["x_step"]), x_axis),
                generic.Axis(y_axis, frange(params["y_from"], params["y_to"], params["y_step"]), y_axis)]
        return generic.Plan(self.id, axes, regions=[(1, region)], keep=generic.TOTAL_AND_CUT,
                            detector=self.detector(params, config), saved_slices=saved_slices(params),
                            region_loop="outside", before=self.before_moves(params),
                            deflx=params.get("deflx"), optic=params.get("optic"), acquire_xy=True,
                            says=["X (slow) = %s, Y (fast) = %s" % (x_axis, y_axis)],
                            size_regions=[{"mode": "Fixed", "fix_energy": params.get("fix_energy")}])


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
            texts.append("%s: %s (slow) %s .. %s %s, %s (fast) %s .. %s %s" % (
                mode, spec["x"], x0, x1, xu, spec["y"], y0, y1, yu))
        first = "rough" if "rough" in modes else list(modes)[0]
        fields = [{"key": "mode", "label": "Image", "type": "choice", "choices": list(modes), "default": first,
                   "group": "Scan limits", "sets": sets, "help": "   |   ".join(texts)}]
        for field in self._range_fields():
            if field["key"] in sets[first] and sets[first][field["key"]] is not None:
                field = dict(field, default=sets[first][field["key"]])
            fields.append(field)
        return fields + FIXED_MODE_FIELDS + [RASTER_SAVED_SLICES]

    def axis_names(self, config):
        modes = self.modes(config)
        return {"x": {"field": "mode", "map": {m: spec["x"] for m, spec in modes.items()}},
                "y": {"field": "mode", "map": {m: spec["y"] for m, spec in modes.items()}}}

    def _axes(self, params, config):
        spec = self.modes(config)[params["mode"]]
        params["_before"] = dict(spec.get("before") or {})
        return spec["x"], spec["y"]


class FocusScan(RasterScan):
    id, title, source, in_queue = "focus", "Focus Scan", "view_Align_ZP_OSA", True
    description = ("Find the focus: step the focusing optic along the beam (X, slow) and, at each step, scan the "
                   "sample across the beam (Y, fast). Zone plate: X = ZP S. Capillary: X = CAP S (CAP-MT-TS). The piezo axis "
                   "not scanned: Set PI X / PI Y now... (the scan leaves the piezo where it is).")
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
            {"key": "optic", "label": "Focusing optic", "type": "choice", "choices": list(optics),
             "default": _optic_default(config, "ZP", list(optics)),
             "group": "Scan limits",
             "help": "   |   ".join("%s: slow axis %s" % (k, v) for k, v in optics.items())},
            {"key": "y_axis", "label": "Fast axis (across the beam)", "type": "choice", "choices": y_axes,
             "default": y_axes[0], "group": "Scan limits"},
            {"key": "pix_fixed", "label": "PI X fixed", "type": "number", "default": None, "group": "Scan limits",
             "new_row": True},                  # PI X and PI Y fixed on one row (owner, 2026-12-14)
            {"key": "piy_fixed", "label": "PI Y fixed", "type": "number", "default": None, "group": "Scan limits"},
        ] + ranges + FIXED_MODE_FIELDS + [RASTER_SAVED_SLICES]

    PIEZO_FIELDS = (("PI X", "pix_fixed"), ("PI Y", "piy_fixed"))

    @classmethod
    def fixed_piezo(cls, params):
        """The piezo axes NOT scanned and the values to set them to (owner, 2026-12-03: scanning PI X, PI Y is set to
        a fixed value, and the other way round; scanning S-Z, both): {axis: value}; an empty value: left out. Used by
        the window's button "Set PI X / PI Y now..." only: the scan itself does not move the piezo (a default value
        would take the beam off the point found by the SPEM before)."""
        out = {}
        for axis, key in cls.PIEZO_FIELDS:
            if axis != params.get("y_axis") and params.get(key) not in (None, ""):
                out[axis] = float(params[key])
        return out


    def axis_names(self, config):
        return {"x": {"field": "optic", "map": dict(config.get("focus_optics") or self.OPTICS)},
                "y": {"field": "y_axis", "map": None}}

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
        {"key": "m1a_from", "label": "M1A from (window: M1A now - 500)", "type": "number", "default": None,
         "group": "M1A scan"},
        {"key": "m1a_to", "label": "M1A to (window: M1A now + 500)", "type": "number", "default": None,
         "group": "M1A scan"},
        {"key": "n_steps", "label": "Nb steps", "type": "int", "default": 50, "group": "M1A scan"},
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

    def plan(self, params, config, now):
        """M1A x the two photodiodes (read after the integration time); the peak of the chosen diode reported."""
        n, start, end = int(params["n_steps"]), params["m1a_from"], params["m1a_to"]
        diodes = {k: v for k, v in config["diodes"].items() if isinstance(v, dict)}
        chosen = "CX0" if params["use_cx0_diode"] else "C05"

        def peak(points, ctx):
            if ctx.dry:
                return None
            curve = [(p["x"], p["total"]) for p in points]
            best = max(curve, key=lambda c: c[1])
            base = min(c[1] for c in curve)
            weight = sum(c[1] - base for c in curve)
            centre = sum(c[0] * (c[1] - base) for c in curve) / weight if weight > 0 else best[0]
            return "Diode %s maximum %.4g at M1A = %.6g  (weighted centre %.6g). M1A was left at %.6g." % (
                chosen, best[1], best[0], centre, end)
        values = [start + (end - start) * i / float(n) for i in range(n + 1)]
        return generic.Plan(self.id, [generic.Axis("M1A", values, "M1A position")], sensor="attributes",
                            recording="commands", dwell_s=params["integration_s"], post=peak,
                            attributes={"items": diodes, "prefix": "diode_", "series_label": "Diode %s",
                                        "result": "diode_" + chosen},
                            says=["diode used for the result: %s (%s)" % (chosen, diodes[chosen].get("label", "")),
                                  "M1A to the start position %g" % start])


# --------------------------------------------------------------------------
class SetBeam(Scan):
    """A step of the scan sequence: change the photon energy and / or the polarisation."""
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
        ctx.configure(params, detector_home(ctx.config))      # the whole detector, as before every scan
        result = ctx.acquire(dwell_s=(params["step_time_ms"] or 0) / 1000.0)
        ctx.point(dict({"x": 0.0, "x_label": "test run", "total": result["total"], "spectrum": result["spectrum"],
                        "axis": result["axis"], "show_spectrum": True}, **cut_of(result)), 1, 1)
        return "total counts %.6g, %d channels" % (result["total"], len(result["spectrum"]))


# --------------------------------------------------------------------------
SPECIAL_AXES = generic.SPECIAL_AXES             # the analyser deflector and the photon energy


class MotorScan(Scan):
    """As the ScanServer: one or two actuators (any motor of config/acquisition.json, the analyser deflector DeflX,
    the photon energy hv) x the analyser. X is the slow axis, Y the fast one."""
    id, title, source, in_queue = "motor_scan", "Motor scan", "LineScan / Multi_LineScan (ScanServer)", True
    description = ("One or two axes x the analyser, as the ScanServer: any motor of the beamline, the deflector "
                   "DeflX or the photon energy hv (hv: only once the photon energy calibrations exist). At every "
                   "point each enabled region is acquired (2D: one region). "
                   "Kept per point: the E vs K cut, the EDC, or only the total intensity. An S-Rn or S-Rz axis "
                   "(azimuth / rotation scan, AzimuthalMBS) keeps the sample point on the beam and in focus: S-T, S-N, "
                   "S-Z follow the angle (QuickAlignment, newest calibration of the optic in use). Before the start: "
                   "limits and anti-collision (the extremes of translations, every angle of a rotation); a 2D scan "
                   "keeping the cuts is limited in size (save fewer slices: Slices saved in the file).")
    tables = [{"key": "regions", "label": "Energy regions (a 2D scan uses one region)", "max_rows": 4,
               "columns": REGION_COLUMNS, "group": ANALYSER, "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]

    def _fields(self, config):
        axes = list(config["motors"]["axes"]) + [a for a in SPECIAL_AXES
                                                 if a != "hv" or not energy_scans_waiting(config)]
        rng = axis_row("x", "X (slow)", group="Axes") + axis_row("y", "Y (fast)", group="Axes")
        return ([{"key": "x_axis", "label": "X axis (slow)", "type": "choice", "choices": axes, "default": "S-T",
                  "group": "Axes"},
                 {"key": "y_axis", "label": "Y axis (fast; none = 1D scan)", "type": "choice",
                  "choices": ["none"] + axes, "default": "none", "group": "Axes"}] + rng +
                [{"key": "keep", "label": "Kept per point", "type": "choice", "choices": KEEP_CHOICES,
                  "default": "E vs K (image)", "group": ANALYSER}, SAVED_SLICES,
                 {"key": "keep_point", "label": "S-Rn / S-Rz axis: keep the same sample point on the beam "
                  "(S-T, S-N, S-Z follow the angle; QuickAlignment)", "type": "bool", "default": True,
                  "group": "Axes"},
                 {"key": "optic", "label": "Focusing optic in use (anti-collision model, sample point)",
                  "type": "choice", "choices": ["ZP", "Capillary", "None"],
                  "default": _optic_default(config), "group": "Axes"},
                 DEFLX_FIXED])

    def axis_names(self, config):
        return {"x": {"field": "x_axis", "map": None}, "y": {"field": "y_axis", "map": None}}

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
        rotation = self._rotation(params)
        if rotation and self.two_d(params):
            other = params["y_axis"] if params["x_axis"] == rotation else params["x_axis"]
            if other in ("S-T", "S-N", "S-Z", "S-Rn", "S-Rz"):
                raise ScanError("Keeping the sample point during %s: the other axis cannot be %s (it moves with "
                                "the rotation); choose another axis or switch the option off" % (rotation, other))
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

    def refuse(self, params, config):
        if "hv" not in (params.get("x_axis"), params.get("y_axis")):
            return
        text = energy_scans_waiting(config)
        if text:
            raise ScanError("Motor scan on hv (photon energy): %s" % text)
        optic = params.get("optic") or _optic_default(config)
        check_energy_optic(dict(params, optic=optic), config, "Motor scan on hv (photon energy)")

    def photon_energies(self, params, current):
        if "hv" in (params["x_axis"], params["y_axis"]):
            return self._values(params, "x" if params["x_axis"] == "hv" else "y")
        return super(MotorScan, self).photon_energies(params, current)

    def _rotation(self, params):
        """The rotation axis whose sample point is kept, or None."""
        axes = [params["x_axis"]] + ([params["y_axis"]] if self.two_d(params) else [])
        rotations = [a for a in axes if a in generic.ROTATIONS]
        # no focusing optic (test setup): no focus, so no sample point to keep; the angle alone moves
        return rotations[0] if rotations and params["keep_point"] and params.get("optic") != "None" \
            and not params.get("_no_optic") else None

    def needs_positions(self, params):
        return self._rotation(params) is not None

    def plan(self, params, config, now):
        """1 or 2 axes x the analyser: 1D: regions INSIDE (every region at every point); 2D: one region OUTSIDE.
        An S-Rn / S-Rz axis keeps the sample point on the beam (generic.Tracking)."""
        regions = [(i, r) for i, r in enumerate(params["regions"], 1) if r["enabled"]]
        axes = [generic.Axis(params["x_axis"], self._values(params, "x"))]
        if self.two_d(params):
            axes.append(generic.Axis(params["y_axis"], self._values(params, "y")))
        rotation = self._rotation(params)
        tracking = None
        if rotation:
            angles = self._values(params, "x" if params["x_axis"] == rotation else "y")
            tracking = generic.Tracking(rotation, angles, params["optic"], now)
        # NeXus names: those of AzimuthalMBS (config recording.names.rotation) when an S-Rn / S-Rz axis is scanned
        scan_id = "rotation" if any(a.name in generic.ROTATIONS for a in axes) else self.id
        hv = "hv" in [a.name for a in axes]             # the photon energy scanned: the exit slit follows it
        return generic.Plan(scan_id, axes, regions=regions[:1] if self.two_d(params) else regions,
                            keep=params["keep"], detector=self.detector(params, config), saved_slices=saved_slices(params),
                            region_loop="outside" if self.two_d(params) else "inside", tracking=tracking,
                            optic=params["optic"], deflx=params.get("deflx"), acquire_xy=self.two_d(params),
                            says=(["same sample point kept: %s" % tracking.stage.describe()] if tracking else []) +
                            ([generic.exit_slit_says(config, self.photon_energies(params, None))] if hv else []),
                            follow_energy=hv)


class SigRayMcpScan(Scan):
    """Alignment of the capillary (SigRay), as SigRay_hv_MCP.moml: a 2D scan (X slow, Y fast; PI X x PI Z) and, at every
    point, the intensity of the MCP seen by the CX0 camera (config/acquisition.json "mcp"); optionally repeated at
    several photon energies, the exposure time going linearly from its first to its last value with the energy."""
    id, title, source, in_queue = "sigray_mcp", "SigRay vs MCP (capillary alignment)", "SigRay_hv_MCP", True
    uses_analyser = False
    needs_beam = True                          # the MCP sees the beam through VS.10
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
            {"key": "y_axis", "label": "Y axis (fast)", "type": "choice", "choices": axes,
             "default": "PI Z" if "PI Z" in axes else axes[-1], "group": "Scan"}] + \
            axis_row("x", "X (slow)", {"from": 110.0, "to": 190.0, "step": 1.0}, "Scan") + \
            axis_row("y", "Y (fast)", {"from": 50.0, "to": 250.0, "step": 10.0}, "Scan") + [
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
             "choices": ["Capillary", "ZP", "None"], "default": _optic_default(config, "Capillary"),
             "group": "Scan"},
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

    intensity = staticmethod(generic.intensity)

    def axis_names(self, config):
        return {"x": {"field": "x_axis", "map": None}, "y": {"field": "y_axis", "map": None}}

    def plan(self, params, config, now):
        """Outer loop: the photon energies (with the exposure time of each); PI X x PI Z x the MCP intensity."""
        mcp = dict(DEFAULT_MCP, **(config.get("mcp") or {}))
        energies = self._energies(params)
        outer = []
        for k, hv in enumerate(energies):
            exposure = self._exposure(params, k, len(energies))
            outer.append({"hv": hv, "exposure_ms": exposure,
                          "record": {"hv": hv, "exposure_ms": exposure} if hv is not None else {}})
        axes = [generic.Axis(params["x_axis"], frange(params["x_from"], params["x_to"], params["x_step"]),
                             params["x_axis"]),
                generic.Axis(params["y_axis"], frange(params["y_from"], params["y_to"], params["y_step"]),
                             params["y_axis"])]
        xs, ys = axes[0].values(), axes[1].values()

        def summary(points, ctx):
            return "MCP intensity on %d x %d points%s" % (len(xs), len(ys), (" at %d photon energies" % len(energies))
                                                          if energies != [None] else "")
        return generic.Plan(self.id, axes, sensor="mcp", outer=outer, recording=None, mcp=mcp, roi=params["_roi"],
                            optic=params["optic"], post=summary,
                            warn_energies=[e for e in energies if e is not None] or None,
                            says=["MCP: %s (image %s%s)" % (mcp["camera"], mcp["image_attribute"],
                                                            ", ROI %s" % (params["_roi"],) if params["_roi"] else "")])


DEFAULT_MCP = {"camera": "i12-m-cx0/dt/vg.1-lima", "exposure_attribute": "exposureTime", "image_attribute": "image",
               "frame_attribute": "currentFrame", "start_command": "Start", "stop_command": "Stop", "running_states": ["RUNNING"],
               "frame_timeout_s": 5.0, "settle_s": 0.1, "default_exposure_ms": 100.0}


# in the order of the launcher of the Data acquisition program (Motor scan and SigRay last: staff mode only)
class BeamlineScan(Scan):
    """Staff (owner, 2026-12-11): any one or two axes - the motors of the beamline optics (M1, slits, monochromator,
    Wolter mirrors), of the main chamber, DeflX, the photon energy hv - x any detectors read at every point: the
    analyser, the MCP of the CX0 camera, the photodiodes C05 / CX0, any Tango attribute. As the ScanServer of COOX,
    for the checks of the beamline optics. The undulators are not axes: they follow the photon energy (hv)."""
    id, title, source, in_queue = "beamline_scan", "Beamline scan (staff)", "LineScan / Multi_LineScan (ScanServer)", True
    description = ("Staff: one or two axes (any motor of the beamline optics or the main chamber, DeflX, hv) x the "
                   "detectors ticked, read at every point: the analyser (its energy regions; a 2D scan: one), the MCP "
                   "of the CX0 camera (sum of its image or of a ROI), the photodiodes C05 / CX0, any Tango attribute "
                   "(device/attribute, comma between them). Without the analyser the detectors are read after the "
                   "dwell time. The undulators are not axes: they follow the photon energy (hv). Moving the beamline "
                   "optics changes the beam of everything downstream: at the end the axes go back to their start "
                   "(or stay, or go to the maximum of the detector drawn).")
    tables = [{"key": "regions", "label": "Analyser energy regions (used when 'Analyser' is ticked; 2D: one region)",
               "max_rows": 4, "columns": REGION_COLUMNS, "group": ANALYSER,
               "default_rows": [{"enabled": True, "fix_energy": 95.0}]}]
    DETECTORS = ("Analyser (total)", "MCP (CX0)", "Diode C05", "Diode CX0", "First other attribute")
    AT_END = ("Back to the start", "Stay at the end", "Go to the maximum")

    @staticmethod
    def axes_of(config):
        axes = list(config["motors"]["axes"])
        return axes + [a for a in SPECIAL_AXES if a != "hv" or not energy_scans_waiting(config)]

    def _fields(self, config):
        axes = self.axes_of(config)
        rng = axis_row("x", "X (slow)", group="Axes") + axis_row("y", "Y (fast)", group="Axes")
        return ([{"key": "x_axis", "label": "X axis (slow)", "type": "choice", "choices": axes,
                  "default": "M1A" if "M1A" in axes else axes[0], "group": "Axes"},
                 {"key": "y_axis", "label": "Y axis (fast; none = 1D scan)", "type": "choice",
                  "choices": ["none"] + axes, "default": "none", "group": "Axes"}] + rng +
                [{"key": "use_analyser", "label": "Analyser (its energy regions below)", "type": "bool",
                  "default": False, "group": "Detectors"},
                 {"key": "keep", "label": "Analyser: kept per point", "type": "choice", "choices": KEEP_CHOICES,
                  "default": "Total intensity", "group": "Detectors"}, SAVED_SLICES,
                 {"key": "use_mcp", "label": "MCP of the CX0 camera (sum of its image)", "type": "bool",
                  "default": False, "group": "Detectors"},
                 {"key": "mcp_exposure_ms", "label": "MCP exposure (ms; empty = as it is)", "type": "number",
                  "default": None, "group": "Detectors"},
                 {"key": "roi", "label": "MCP ROI: x, y, width, height (empty = whole image)", "type": "text",
                  "default": "", "group": "Detectors"},
                 {"key": "diode_c05", "label": "Photodiode C05 (after the monochromator)", "type": "bool",
                  "default": True, "group": "Detectors"},
                 {"key": "diode_cx0", "label": "Photodiode CX0 (after the Wolter mirrors)", "type": "bool",
                  "default": True, "group": "Detectors"},
                 {"key": "attributes", "label": "Other Tango attributes (device/attribute, comma between them)",
                  "type": "text", "default": "", "group": "Detectors"},
                 {"key": "dwell_s", "label": "Dwell time before reading (s; without the analyser)", "type": "number",
                  "default": 0.5, "group": "Detectors"},
                 {"key": "image_of", "label": "Drawn as the image / used for the maximum", "type": "choice",
                  "choices": list(self.DETECTORS), "default": "Diode CX0", "group": "Detectors"},
                 {"key": "at_end", "label": "At the end", "type": "choice", "choices": list(self.AT_END),
                  "default": self.AT_END[0], "group": "Axes"}])

    def axis_names(self, config):
        return {"x": {"field": "x_axis", "map": None}, "y": {"field": "y_axis", "map": None}}

    def two_d(self, params):
        return params["y_axis"] != "none"

    def view_for(self, params):
        if self.two_d(params):
            return "raster"
        return "map" if params.get("use_analyser") and params.get("keep") == "E vs K (image)" else "curve"

    @staticmethod
    def parse_attributes(text):
        """'dev/ice/name/attr, ...' -> [(device, attribute)]; ScanError for a malformed name."""
        out = []
        for part in str(text or "").replace(";", ",").replace("\n", ",").split(","):
            name = part.strip()
            if not name:
                continue
            pieces = name.split("/")
            if len(pieces) < 4 or not all(pieces):
                raise ScanError("Other attributes: '%s' is not device/attribute (domain/family/member/attribute)"
                                % name)
            out.append(("/".join(pieces[:-1]), pieces[-1]))
        return out

    def detectors(self, params, config):
        """{label: Tango name} of the detectors ticked, in order; the labels as in DETECTORS (the other attributes:
        their own names)."""
        mcp = dict(DEFAULT_MCP, **(config.get("mcp") or {}))
        diodes = config.get("diodes") or {}
        out = {}
        if params.get("use_analyser"):
            out["Analyser (total)"] = "analyser"
        if params.get("use_mcp"):
            out["MCP (CX0)"] = "%s/%s" % (mcp["camera"], mcp["image_attribute"])
        for key, name in (("diode_c05", "C05"), ("diode_cx0", "CX0")):
            spec = diodes.get(name)
            if params.get(key) and isinstance(spec, dict):
                out["Diode %s" % name] = "%s/%s" % (spec["device"], spec["attribute"])
        for device, attribute in self.parse_attributes(params.get("attributes")):
            out["%s/%s" % (device, attribute)] = "%s/%s" % (device, attribute)
        return out

    def primary(self, params, config):
        """The label of the detector drawn as the image (and used for the maximum)."""
        found = self.detectors(params, config)
        wanted = params.get("image_of")
        if wanted == "First other attribute":
            others = [k for k in found if k not in self.DETECTORS]
            return others[0] if others else None
        return wanted if wanted in found else None

    def check(self, params, config):
        found = self.detectors(params, config)
        if not found:
            raise ScanError("Tick at least one detector (analyser, MCP, a photodiode or another attribute)")
        if self.primary(params, config) is None:
            raise ScanError("'Drawn as the image' (%s) is not among the detectors ticked" % params.get("image_of"))
        if params.get("use_analyser"):
            self.check_regions(params["regions"])
            regions = [r for r in params["regions"] if r["enabled"]]
            if not regions:
                raise ScanError("Analyser: enable at least one energy region")
            if self.two_d(params) and len(regions) > 1:
                raise ScanError("A 2D scan with the analyser uses one energy region (%d enabled)" % len(regions))
        axes = [("X", params["x_axis"], "x")] + ([("Y", params["y_axis"], "y")] if self.two_d(params) else [])
        if self.two_d(params) and params["x_axis"] == params["y_axis"]:
            raise ScanError("The X and Y axes must be different")
        for name, axis, a in axes:
            if params["%s_from" % a] is None or params["%s_to" % a] is None:
                raise ScanError("%s (%s): from and to are needed" % (name, axis))
            if axis in config["motors"]["axes"]:
                for key in ("%s_from" % a, "%s_to" % a):
                    check_axis_value(config, axis, params[key], name)
        params["_roi"] = SigRayMcpScan._roi(params.get("roi"))

    def refuse(self, params, config):
        if "hv" not in (params.get("x_axis"), params.get("y_axis")):
            return
        text = energy_scans_waiting(config)
        if text:
            raise ScanError("Beamline scan on hv (photon energy): %s" % text)

    def _values(self, params, a):
        return frange(params["%s_from" % a], params["%s_to" % a], params["%s_step" % a])

    def count(self, params):
        if self.two_d(params):
            return len(self._values(params, "x")) * len(self._values(params, "y"))
        regions = len([r for r in params["regions"] if r["enabled"]]) if params.get("use_analyser") else 1
        return len(self._values(params, "x")) * max(1, regions)

    def photon_energies(self, params, current):
        if "hv" in (params["x_axis"], params["y_axis"]):
            return self._values(params, "x" if params["x_axis"] == "hv" else "y")
        return super(BeamlineScan, self).photon_energies(params, current)

    def needs_positions(self, params):
        return True

    def run(self, ctx, params):
        """The generic scan; the positions of the scanned axes read first (for 'Back to the start')."""
        from . import preflight
        names = [params["x_axis"]] + ([params["y_axis"]] if self.two_d(params) else [])
        now = preflight.read_positions(ctx.gateway, ctx.config, axes=names)
        return generic.execute(ctx, self.plan_for(params, ctx.config, now))

    def plan(self, params, config, now):
        found = self.detectors(params, config)
        primary = self.primary(params, config)
        mcp = dict(DEFAULT_MCP, **(config.get("mcp") or {}))
        diodes = config.get("diodes") or {}
        attributes = {}
        for label, name in found.items():
            if label in ("Analyser (total)", "MCP (CX0)"):
                continue
            device, attribute = name.rsplit("/", 1)
            attributes[label] = {"device": device, "attribute": attribute}
        extras = {"mcp": bool(params.get("use_mcp")), "mcp_label": "MCP (CX0)", "attributes": attributes,
                  "names": {label: name for label, name in found.items() if label != "Analyser (total)"},
                  "primary": primary, "analyser_label": "Analyser (total)"}
        axes = [generic.Axis(params["x_axis"], self._values(params, "x"))]
        if self.two_d(params):
            axes.append(generic.Axis(params["y_axis"], self._values(params, "y")))
        regions = [(i, r) for i, r in enumerate(params["regions"], 1) if r["enabled"]] \
            if params.get("use_analyser") else []
        hv = "hv" in [a.name for a in axes]
        motors = config["motors"]["axes"]
        optics = [a.name for a in axes if (motors.get(a.name) or {}).get("group") == "Beamline optics"]
        says = ["detectors: %s; drawn: %s" % (", ".join("%s (%s)" % (k, v) for k, v in found.items()), primary)]
        if optics:
            says.append("moves the beamline optics (%s): the beam changes for everything downstream"
                        % ", ".join(optics))
        if hv:
            says.append(generic.exit_slit_says(config, self.photon_energies(params, None)))
        start = {a.name: now.get(a.name) for a in axes if a.is_motor}
        at_end = params.get("at_end") or self.AT_END[0]

        def finish(points, ctx):
            """'Back to the start' / 'Go to the maximum' of the detector drawn; the line of the result."""
            text = "%d points" % len(points)
            values = [(p, (p.get("series") or {}).get(primary)) for p in points]
            values = [(p, v) for p, v in values if isinstance(v, (int, float))]
            best = max(values, key=lambda pv: pv[1]) if values else None
            if best is not None:
                where = ", ".join("%s = %.6g" % (a.name, best[0].get(k)) for a, k in zip(axes, ("x", "y"))
                                  if best[0].get(k) is not None)
                text += "; %s maximum %.4g at %s" % (primary, best[1], where)
            if at_end == "Back to the start":
                moved = [(name, value) for name, value in start.items() if value is not None]
                for name, value in moved:
                    ctx.move(name, value)
                text += "; back to the start (%s)" % ", ".join("%s %.6g" % m for m in moved) if moved else \
                    "; start positions not read: left at the end"
            elif at_end == "Go to the maximum" and best is not None:
                for a, k in zip(axes, ("x", "y")):
                    if a.is_motor and best[0].get(k) is not None:
                        ctx.move(a.name, best[0][k])
                text += "; moved to the maximum"
            return text
        outer = [{"exposure_ms": params["mcp_exposure_ms"]}] if params.get("use_mcp") and \
            params.get("mcp_exposure_ms") is not None else None
        two_d = self.two_d(params)
        return generic.Plan(self.id, axes, sensor="mbs" if params.get("use_analyser") else "detectors",
                            regions=regions[:1] if two_d else regions, keep=params["keep"],
                            detector=self.detector(params, config) if params.get("use_analyser") else None,
                            saved_slices=saved_slices(params), region_loop="outside" if two_d else "inside",
                            optic=_optic_default(config), acquire_xy=two_d, outer=outer, mcp=mcp,
                            roi=params.get("_roi"), dwell_s=params.get("dwell_s") or 0.0, extras=extras,
                            post=finish, says=says, follow_energy=hv, recording=None,
                            warn_energies=self.photon_energies(params, None) if hv else None)


# --------------------------------------------------------------------------
class GoToPosition(Scan):
    """Go to a position chosen on the Data viewer's cursor: the best focus of a Focus scan (ZP S / CAP S), the best
    point of a SPEM (S-T, S-Z or PI X, PI Y). Started by the Data acquisition program after its own question, as a
    scan of one step: the same limits, anti-collision (on the positions read now), read-only switch, scan lock and
    STOP as every scan; nothing measured, nothing saved, the Data viewer keeps the scan it shows."""
    id, title, source = "goto_position", "Go to position", "Data viewer (cursor)"
    uses_analyser, queue_only, in_queue, save_result = False, True, False, False
    live_view = False                    # not written to the viewer's live file: it keeps showing the scan
    description = ("Move one or two axes to the position of the Data viewer's cursor (e.g. the best focus, the best "
                   "SPEM point). Limits and anti-collision are checked first, as for every scan.")
    fields = [
        {"key": "moves", "label": "Moves (axis=value; axis=value)", "type": "text", "default": ""},
        {"key": "optic", "label": "Focusing optic in use (anti-collision model)", "type": "choice",
         "choices": ["ZP", "Capillary", "None"], "default": None},
        {"key": "origin", "label": "Where the position comes from", "type": "text", "default": ""},
    ]
    tables = []

    def _fields(self, config):
        fields = [dict(f) for f in self.fields]
        fields[1]["default"] = _optic_default(config)
        return fields

    @staticmethod
    def parse(text):
        """[(axis, value), ...] of "S-T=1.25; S-Z=40.1" (also a dict). ScanError when it cannot be read."""
        if isinstance(text, dict):
            items = list(text.items())
        else:
            items = []
            for part in str(text or "").replace("\n", ";").split(";"):
                if part.strip():
                    if "=" not in part:
                        raise ScanError("Go to position: '%s' is not axis=value" % part.strip())
                    axis, value = part.split("=", 1)
                    items.append((axis.strip(), value.strip()))
        out = []
        for axis, value in items:
            try:
                out.append((axis, float(str(value).replace(",", ".") if isinstance(value, str) else value)))
            except (TypeError, ValueError):
                raise ScanError("Go to position: %s = %r is not a number" % (axis, value))
        return out

    def check(self, params, config):
        moves = self.parse(params["moves"])
        if not moves:
            raise ScanError("Go to position: no axis to move")
        for axis, value in moves:
            if axis not in config["motors"]["axes"]:
                raise ScanError("Go to position: '%s' is not a motor of config/acquisition.json" % axis)
            if config["motors"]["axes"][axis].get("staff"):
                raise ScanError("Go to position: '%s' is a staff axis (beamline optics): move it in its panel "
                                "or with the Beamline scan (staff)" % axis)
            check_axis_value(config, axis, value, "Go to position")

    def count(self, params):
        return 1

    def plan(self, params, config, now):
        """For the checks only (limits, anti-collision of the way there): the target as the state "before"."""
        return generic.Plan(self.id, axes=(), sensor="none", regions=(), before=dict(self.parse(params["moves"])),
                            optic=params.get("optic"))

    def run(self, ctx, params):
        moves = self.parse(params["moves"])
        for axis, value in moves:                       # in the order checked by the anti-collision (path)
            ctx.move(axis, value)
        return "moved to %s%s" % (", ".join("%s %g" % m for m in moves),
                                  " (from %s)" % params["origin"] if params.get("origin") else "")


ALL = [SpemScan(), FocusScan(), MapCutScan(), PhotonEnergyScan(), BeamlineAlignment(), MotorScan(),
       SigRayMcpScan(), BeamlineScan(), SetBeam(), AnalyserTest(), GoToPosition()]
