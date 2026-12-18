# -*- coding: utf-8 -*-
"""
Checks made before a scan starts (dry runs included), on the positions read NOW. Nothing is sent.

Anti-collision (config/acquisition.json "collision_check")
    The stage states of the scan are checked with the QuickAlignment model of ANTARES-stage-alignment
    (stage_model/: the newest calibration of the focusing optic in use, config/stage_alignment/; the standard
    plate, the bodies of that optic, the analyser cone), about 10 ms each:
      - translations only (S-T, S-N, S-Z, PI X, PI Y, ZP S / CAP S): the plate moves rigidly along straight
        lines and the bodies are much larger than a scan range, so the EXTREMES are checked: the two ends of a
        1D range, the four corners of a 2D one, each row of a position table, and the states on the way from
        the positions now to the first point (one axis after the other, as the scan moves);
      - rotations (S-Rn, S-Rz scans): ST, SN and SZ follow the angle (sine, cosine) to keep the sample point,
        so the closest approach can lie between the ends: EVERY angle is checked, with the state after each
        single-axis move between two angles.
    A collision refuses the scan before anything moves, with the point and the bodies named.
    Test setup without ZP / capillary (optic "None"): no optic body, the plate is checked against the analyser cone.
    Limits of the model: the standard plate WITHOUT samples (a tall sample is not seen: keep a margin), and
    only the axes of the model; other axes are checked against their limits only.

Same sample point during a rotation (S-Rn or S-Rz scans)
    The plate point at the focus of the optic now (QuickAlignment focus_point: the stage positions and the
    optic position read before the scan) is kept at the same place in the lab at every angle: ST, SN and SZ
    are recomputed for each angle (StageModel.motors_for_target), so the beam stays on the same spot of the
    sample and in focus without moving the optic.

File size of 2D scans (config "max_2d_file_mb")
    A 2D scan keeping the cut of every point: points x slices x energy channels x 4 bytes. Above the limit
    the scan is refused with the advice to save fewer slices (field "Slices saved in the file": the slices of
    each cut are combined when it is saved, the analyser is not changed) or to keep only the EDC / the total
    intensity.
"""
import math

STAGE_AXES = (("st", "S-T"), ("sn", "S-N"), ("sz", "S-Z"), ("srn", "S-Rn"), ("srz", "S-Rz"), ("pix", "PI X"),
              ("piy", "PI Y"))
OPTICS = {"ZP": ("zone plate + OSA", "ZP S"), "Capillary": ("capillary", "CAP S"),
          "None": ("no focusing optic", None)}   # test without ZP / capillary: the plate against the analyser only
MODEL_AXES = {name for _, name in STAGE_AXES} | {"ZP S", "CAP S"}
COMBINED_SLICES = 20


class PreflightError(Exception):
    pass


def settings(config):
    """collision_check of the config; its optic is the global optic in use (config/current_optics.py, set in the
    Beamtime Assistant's Current optics) when that is set."""
    from config import current_optics
    c = dict({"enabled": True, "optic": "ZP"}, **(config.get("collision_check") or {}))
    c["optic"] = current_optics.collision_optic(c["optic"])
    c["optic"] = c["optic"] if c["optic"] in OPTICS else "ZP"
    return c


# ---- positions read now ----------------------------------------------------------------------------------
def read_positions(gateway, config, axes=None):
    """{axis: value} read now for the axes of the model (and `axes`); an axis that cannot be read is left out."""
    out = {}
    spec = config["motors"]["axes"]
    for axis in sorted(set(MODEL_AXES) | set(axes or ())):
        if axis not in spec:
            continue
        try:
            value = gateway.read_attribute(spec[axis]["device"], spec[axis]["attribute"])["value"]
            if value is not None:
                out[axis] = float(value)
        except Exception:                               # noqa: BLE001 (a read that fails: the axis is not known)
            pass
    return out


# ---- the QuickAlignment model -----------------------------------------------------------------------------
class Stage(object):
    """The stage model of the optic in use, with the positions read now."""

    def __init__(self, optic, now):
        from stage_model.calibration import CalibrationStore
        from stage_model.geometry import SampleLayout
        from stage_model.stage import MotorPositions, StageModel
        self.optic = optic if optic in OPTICS else "ZP"
        self.optic_type, self.optic_axis = OPTICS[self.optic]
        # no optic: the stage constants of the newest ZP configuration, and no optic body in the model
        self.record = CalibrationStore().latest(self.optic_type if self.optic_axis else OPTICS["ZP"][0])
        self.layout = SampleLayout()
        self.model = StageModel(self.record.config_for(self.layout.plate.key), self.layout.plate)
        self.cal = self.record.optics
        self.geo = self.record.collision_geometry()
        if self.optic_axis is None:
            import dataclasses
            self.geo = dataclasses.replace(self.geo, optics=())
        self.fixed_y = self.cal.reference_y(self.model)
        self.now = dict(now)
        defaults = MotorPositions()
        self.missing = [name for key, name in STAGE_AXES if name not in now]
        if self.optic_axis and self.optic_axis not in now:
            self.missing.append(self.optic_axis)
        self.m0 = MotorPositions(**{key: now.get(name, getattr(defaults, key)) for key, name in STAGE_AXES})
        self.optic0 = now.get(self.optic_axis, self.cal.current_position) if self.optic_axis \
            else self.cal.current_position

    def motors(self, state):
        """MotorPositions of a state {axis: value} (the other axes as read now)."""
        from stage_model.stage import MotorPositions
        values = dict(self.now, **state)
        return MotorPositions(**{key: values.get(name, getattr(self.m0, key)) for key, name in STAGE_AXES})

    def focus_y(self, state):
        return self.cal.focus_for_position(self.model, state.get(self.optic_axis, self.optic0))

    def collisions(self, state):
        from stage_model.collision import collisions
        return collisions(self.model, self.motors(state), self.layout, self.geo, [self.focus_y(state)], self.fixed_y)

    # ---- the same sample point at every angle -------------------------------------------------------------
    def sample_point(self):
        """Plate point (u, v, w) at the optic focus now, and where it is in the lab."""
        from stage_model.stage import focus_point
        uvw = focus_point(self.model, self.m0, self.cal, self.optic0)
        return uvw, self.model.plate_to_lab(self.m0, *uvw)

    def tracking(self, axis, angles):
        """For S-Rn or S-Rz scans: [{"S-Rn" or "S-Rz": angle, "S-T", "S-N", "S-Z"}, ...] keeping the sample
        point of now at the same lab place at every angle."""
        from stage_model.stage import N_HAT, T_HAT, Z_HAT
        (u, v, w), place = self.sample_point()
        out = []
        for angle in angles:
            srn = angle if axis == "S-Rn" else self.m0.srn
            srz = angle if axis == "S-Rz" else self.m0.srz
            m = self.model.motors_for_target(u, v, w, srn, srz, self.m0.pix, self.m0.piy)   # the point at the origin
            out.append({axis: float(angle), "S-T": float(m.st + place @ T_HAT), "S-N": float(m.sn + place @ N_HAT),
                        "S-Z": float(m.sz + place @ Z_HAT)})
        return out

    def describe(self):
        if self.optic_axis is None:
            return ("no focusing optic (test without ZP / capillary): the plate against the analyser only; stage "
                    "configuration %s%s" % (self.record.label, ("; not read, defaults used: " + ", ".join(self.missing))
                                             if self.missing else ""))
        (u, v, w), place = self.sample_point()
        return ("%s, configuration %s; sample point u %.3f v %.3f w %.3f mm (plate), %.3f mm along the beam%s"
                % (self.optic_type, self.record.label, u, v, w, place[1],
                   ("; not read, defaults used: " + ", ".join(self.missing)) if self.missing else ""))


# ---- the states a scan passes through -----------------------------------------------------------------------
def path(states, start=None, order=None):
    """The states after each single-axis move, from `start` through `states` (moves made in `order` when given,
    else in the key order of each state). Returns [(state, is_target), ...]."""
    current, out = dict(start or {}), []
    for target in states:
        keys = [k for k in (order(current, target) if order else target) if target.get(k) is not None]
        for i, key in enumerate(keys):
            if current.get(key) == target[key]:
                continue
            current = dict(current, **{key: target[key]})
            out.append((dict(current), i == len(keys) - 1))
        out.append((dict(current), True))
    return out


def check_collisions(stage, entries, label=lambda i: "point %d" % (i + 1)):
    """Raise PreflightError at the first state that collides. entries: [state, ...]. Returns the number checked."""
    if not any(axis in MODEL_AXES for state in entries for axis in state):
        return 0
    if stage.missing:
        raise PreflightError("ANTI-COLLISION: cannot verify safety because these axes could not be read: %s.\n"
                             "The motion was NOT started; nothing moved." % ", ".join(stage.missing))
    for i in range(len(entries)):
        hits = stage.collisions(entries[i])
        if hits:
            shown = ", ".join("%s %.4g" % (k, v) for k, v in sorted(entries[i].items()) if k in MODEL_AXES)
            raise PreflightError("ANTI-COLLISION: at %s (%s) the sample plate would touch: %s.\nThe scan was NOT "
                                 "started; nothing moved. Model: %s." % (label(i), shown, ", ".join(hits),
                                                                         stage.describe()))
    return len(entries)


def extremes(x_axis, xs, y_axis=None, ys=None, before=None):
    """The extremes of a 1D / 2D range of translations: its two ends, or its four corners (first point first)."""
    out = []
    for x in (xs[0], xs[-1]):
        for y in ((ys[0], ys[-1]) if y_axis else (None,)):
            state = dict(before or {})
            state[x_axis] = x
            if y_axis:
                state[y_axis] = y
            if state not in out:
                out.append(state)
    return out


# ---- file size of 2D scans ------------------------------------------------------------------------------------
def detector_now(gateway, config):
    """(slices, energy channels) read on the analyser now, or None where unknown. On the MBS detector Y
    (StartY..EndY, divided into NoSlices) is the angle direction and X (StartX..EndX) the energy direction (owner,
    2026-12-03); the energy channels are NoSteps, the energy steps of the last image (a scan that sets the X window
    itself: EndX - StartX + 1, generic.prepare)."""
    if (config.get("analyser") or {}).get("type") == "simulated":
        return None, None
    mode = config.get("_mode") or {}
    device = mode.get("analyser_device") or (config.get("modes", {}).get(config.get("acquisition_mode"), {})
                                             .get("analyser_device"))
    values = {}
    for name in ("NoSlices", "NoSteps"):
        try:
            values[name] = gateway.read_attribute(device, name)["value"]
        except Exception:                               # noqa: BLE001
            values[name] = None
    slices = int(values["NoSlices"]) if values["NoSlices"] else None
    channels = int(values["NoSteps"]) if values["NoSteps"] else None
    return slices, channels


def energy_channels(region, channels):
    """Energy channels of one cut: the swept steps, else the fixed-mode channels read now (NoSteps; 1000 when
    unknown)."""
    if str(region.get("mode") or "").lower() == "swept" and region.get("energy_step"):
        step = float(region["energy_step"])
        if step > 0:
            return int(abs(float(region["high_energy"]) - float(region["low_energy"])) / step) + 1
    return channels or 1000


def check_size(config, points, regions, slices, channels_now, keeps_image=True):
    """Refuse a 2D scan whose cuts would exceed max_2d_file_mb. Returns the estimate in MB."""
    if not keeps_image or not points:
        return 0.0
    limit = float(config.get("max_2d_file_mb", 2000))
    used_slices = slices or 800
    channels = max(energy_channels(r, channels_now) for r in regions) if regions else (channels_now or 1000)
    mb = points * max(1, len(regions)) * used_slices * channels * 4 / 1e6
    if mb <= limit:
        return mb
    combined = points * max(1, len(regions)) * COMBINED_SLICES * channels * 4 / 1e6
    advice = ("Save fewer slices (field \"Slices saved in the file\" = %d: the slices of each cut combined when "
              "it is saved, the analyser unchanged; then about %.0f MB)" % (COMBINED_SLICES, combined)) if used_slices > COMBINED_SLICES and \
        combined <= limit else "Reduce the number of points"
    raise PreflightError("2D scan too large: %d points x %d slices x %d energy channels = about %.0f MB of cuts, "
                         "more than %.0f MB (max_2d_file_mb).\n%s, or keep only the EDC / the total intensity."
                         "\nThe scan was NOT started." % (points, used_slices, channels, mb, limit, advice))


def angles(start, stop, step):
    start, stop, step = float(start), float(stop), abs(float(step or 0))
    if not step or start == stop:
        return [start]
    n = int(math.floor(abs(stop - start) / step + 1e-9)) + 1
    sign = 1.0 if stop > start else -1.0
    return [start + sign * i * step for i in range(n)]
