# -*- coding: utf-8 -*-
"""
The electron analyser, behind one interface.

The scans only use the `Analyser` methods below. Which implementation is
used is chosen in config/acquisition.json ("analyser": {"type": ...}):

    tango_mbs   "tango" mode (step 1, as COOX): the LabVIEW program GenAcqTE.vi is the Tango
                device i12-m-cx1/ex/mbs.
    direct_mbs  "direct" mode (step 2): the TCP server inside GenAcqTE.vi (acquisition/mbs_tcp.py),
                seen through the Gateway as the pseudo device of modes.direct.analyser_device, with
                the same attribute names: the same code as tango_mbs drives it.
    simulated   fake spectra, used automatically with the simulation backend
The type follows "acquisition_mode" (acquisition/modes.py).

To connect another analyser program: write a class with these five methods
and add it to `make_analyser`.

A *region* is a dict:
    lens_mode, pass_energy            text, as the analyser names them
    mode                              "Swept": sweep low_energy..high_energy by energy_step
                                      "Fixed": at fix_energy
    low_energy, high_energy, energy_step, fix_energy     eV
    step_time_ms                      how long one cut is exposed, ms (MBS: Frames)
    n_scans                           how many times the cut is repeated (MBS: No Scans)
                                      one cut lasts step_time_ms x n_scans
A *detector window* is a dict: first_x, last_x, first_y, last_y, slices.
"""
import math
import time

from . import comm, livedata


class AnalyserError(Exception):
    pass


MODES = ("fixed", "swept")


def region_mode(region):
    """'fixed' or 'swept'. Reads region["mode"]; older regions only have the bool "swept"."""
    mode = str(region.get("mode") or "").strip().lower()
    if mode in MODES:
        return mode
    return "swept" if region.get("swept") else "fixed"


class Analyser(object):
    name = "abstract"

    def describe(self):
        """Short text for logs and status."""
        return self.name

    def configure(self, region, detector=None):
        """Send the region (and detector window) to the analyser."""
        raise NotImplementedError

    def set_deflector_x(self, value):
        raise NotImplementedError

    def acquire(self, dwell_s=None, context=None):
        """Run one acquisition and wait for its end.
        Returns {"spectrum": [counts...], "axis": [eV...], "total": float} and, when the analyser
        gives a 2D cut, also "image" ([angle][energy]), "energies" and "angles" ([first, step, n]).
        context["on_frame"](image, energies, angles), if given, is called with the cut being
        integrated, about every `live_image_period_s` (config), so that the Data viewer can show it."""
        raise NotImplementedError

    def abort(self):
        """Stop the running acquisition, if any. Must not raise."""


# --------------------------------------------------------------------------
class TangoMbsAnalyser(Analyser):
    """The MBS analyser. Its LabVIEW program (C:\\A1Soft\\GenAcqTE.vi on the analyser PC) IS the
    Tango device i12-m-cx1/ex/mbs (server MBSAcquisition/I12-M, SOLEIL Tango binding for LabVIEW):
    the device exists only while that VI runs. Interface: ..\\POGO\\MBSAcquisition.xmi.

    How a region is sent (names in config/acquisition.json, block "analyser"):
        mode              -> Acquisition   (Fixed / Swept, see "acquisition_values")
        lens_mode         -> LensMode      (one of LMList)
        pass_energy       -> PASSENERGY    (one of PEList)
        low/high/step     -> StartKE / EndKE / StepSize      (swept)
        fix_energy        -> CenterKE                        (fixed)
        step_time_ms      -> Frames    (COOX "Step time", ms: how long one cut is exposed)
        n_scans           -> NoScans   (COOX "Nb Scan": how many times the cut is repeated)
    One cut lasts Frames x NoScans ms. An acquisition is started with the command Start; the
    device is RUNNING during it and STANDBY when idle.

    The device accepts writes in every state (no state machine in the xmi), so this class itself
    refuses to configure or start while an acquisition is running.

    Checked on the real device, read only (tests, xmi and the monitor of a COOX measurement,
    2026-11-12): names and types; Acquisition is 'Fixed' or 'Swept'; State is RUNNING during an
    acquisition and STANDBY after it; ActScans counts the scans up to NoScans (one scan lasts
    Frames ms); Image32 is [slices][energy steps] and grows during the acquisition; energy axis =
    EScaleMin + i x EScaleMult.
    NOT VERIFIED: this class has never written a setting nor sent Start on the beamline.
    """
    name = "tango_mbs"
    NOT_RUNNING = ("The analyser program does not answer (%s). Open C:\\A1Soft\\GenAcqTE.vi on the "
                   "analyser PC and run it: the Tango device %s exists only while it runs.")

    def __init__(self, gateway, cfg):
        self.gateway, self.cfg = gateway, cfg
        self.device, self.attrs = cfg["device"], cfg["attributes"]
        self.readbacks = cfg.get("readbacks", {})
        self._mode = None
        self._warmup = False                            # the next acquisition is the first one after Fixed -> Swept
        self._last = None                               # (region, detector) of the last configure
        self.expected_s = None
        self._ran_once = False                          # an acquisition was started: later losses are waited for

    def describe(self):
        return "MBS analyser, LabVIEW program GenAcqTE.vi through Tango (%s)" % self.device

    # ---- reading ---------------------------------------------------------
    def state(self):
        try:
            state, self._status = self.gateway.read_state(self.device)
        except Exception as exc:
            raise AnalyserError(self.NOT_RUNNING % (str(exc).splitlines()[0][:120], self.device))
        return state

    def _read(self, key, default=None):
        """Value of a read-back or a setting; `default` if it cannot be read."""
        name = self.readbacks.get(key) or self.attrs.get(key)
        if not name:
            return default
        try:
            value = self.gateway.read_attribute(self.device, name)["value"]
        except Exception:
            return default
        return default if value is None else value

    def choices(self):
        """Lens modes and pass energies the analyser offers (LMList, PEList); empty lists if unreadable."""
        def clean(key):
            values = self._read(key, []) or []
            if isinstance(values, str):
                values = [values]
            return [str(v).strip() for v in values if str(v).strip()]
        return {"lens_mode": clean("lens_modes"), "pass_energy": clean("pass_energies")}

    def _grace(self):
        """How long a lost analyser is waited for during a scan (config analyser.comm_grace_s, default 30 s). Only
        once this scan has started an acquisition: before, an analyser program that does not run is said at once."""
        if not self._ran_once:
            return 0.0
        return float(self.cfg.get("comm_grace_s", comm.DEFAULT_GRACE_S))

    def _state_patiently(self, log=None, stop_asked=None):
        """The state; while it cannot be read (or is UNKNOWN: the TCP link of the direct mode), tried again for
        _grace() seconds. FAULT is returned at once; None when STOP is asked meanwhile."""
        grace, lost, why = self._grace(), None, ""
        while True:
            try:
                state = self.state()
            except AnalyserError as exc:
                state, why = None, str(exc).splitlines()[0][:200]
            if state is not None and state != "UNKNOWN":
                if lost is not None and log:
                    log("contact back: analyser %s after %.1f s" % (state, time.time() - lost))
                return state
            now = time.time()
            if lost is None:
                lost = now
                if grace and log:
                    log("CONTACT LOST: analyser %s; waiting up to %.0f s" % (why or state, grace))
            if stop_asked and stop_asked():
                return None
            if now - lost >= grace:
                if state == "UNKNOWN":
                    return state
                raise AnalyserError(why if not grace else "the analyser did not answer for %.0f s (%s)"
                                    % (now - lost, why))
            time.sleep(0.5)

    def _require_idle(self, what):
        state = self._state_patiently()
        if state in set(self.cfg.get("busy_states", ["RUNNING"])):
            raise AnalyserError("The analyser is acquiring (state %s): %s refused. Stop it first." % (state, what))
        if state in ("FAULT", "UNKNOWN"):
            status = str(getattr(self, "_status", "") or "").strip().splitlines()
            raise AnalyserError("Analyser state is %s: %s refused%s" % (state, what, " (%s)" % status[0][:300]
                                                                       if status else ""))

    # ---- writing ---------------------------------------------------------
    def _already(self, key, value):
        """True when the setting `key` (the attribute that is written, not a read-back) already has this value on the
        analyser. Every write makes the MBS LabVIEW program redraw (owner, 2026-12-04: its window flashed three times at
        the start of every scan), so a setting that is already right is not written again. An attribute that cannot
        be read, or a value that cannot be compared, is written."""
        try:
            now = self.gateway.read_attribute(self.device, self.attrs[key])["value"]
        except Exception:                                           # noqa: BLE001 (not readable: write it)
            return False
        if now is None or isinstance(now, (list, tuple)):
            return False
        try:
            return abs(float(now) - float(value)) <= 1e-4
        except (TypeError, ValueError):
            return str(now).strip().lower() == str(value).strip().lower()

    def _write(self, key, value):
        """Writes a setting unless the analyser has it already; True if it was written."""
        if value is None or value == "":
            return False
        if self.cfg.get("write_only_changes", True) and self._already(key, value):
            return False
        self.gateway.write_attribute(self.device, self.attrs[key], value)
        time.sleep(float(self.cfg.get("write_settle_s", 0.5)))      # the sequences wait 0.5 s between writes
        return True

    @staticmethod
    def _whole(value, what, minimum=1):
        if value is None or value == "":
            return None
        number = int(round(float(value)))
        if number < minimum:
            raise AnalyserError("%s must be at least %d (got %s)" % (what, minimum, value))
        return number

    def _check_choice(self, value, allowed, what):
        if value in (None, "") or not allowed:
            return value
        for item in allowed:
            if str(item).lower() == str(value).strip().lower():
                return item                                      # the analyser's own spelling
        raise AnalyserError("%s '%s' is not offered by the analyser. Possible: %s" % (what, value, ", ".join(allowed)))

    def configure(self, region, detector=None):
        self._require_idle("new settings")
        mode = region_mode(region)
        swept = mode == "swept"
        offered = self.choices()
        lens = self._check_choice(region.get("lens_mode"), offered["lens_mode"], "Lens mode")
        pass_energy = self._check_choice(region.get("pass_energy"), offered["pass_energy"], "Pass energy")
        frames = self._whole(region.get("step_time_ms"), "Step time (ms)")
        scans = self._whole(region.get("n_scans"), "Nb scans")
        modes = self.cfg.get("acquisition_values", {})
        before = self._mode or self._mode_now(modes)
        wrote = self._write("acquisition", modes.get(mode))
        if swept and before != "swept" and self.cfg.get("swept_warmup", True):
            self._warmup = True                         # the first Start after Fixed gives no data (2026-12-05)
        if wrote and self._mode is not None and self._mode != mode:
            time.sleep(float(self.cfg.get("mode_switch_settle_s", 5.0)))  # 5 s after a mode change
        self._mode = mode
        self._last = (region, detector)
        self._write("lens_mode", lens)
        self._write("pass_energy", pass_energy)
        if swept:
            self._write("start_ke", region.get("low_energy"))
            self._write("end_ke", region.get("high_energy"))
            self._write("step_size", region.get("energy_step"))
        else:
            self._write("center_ke", region.get("fix_energy"))
        self._write("step_time", frames)
        self._write("n_scans", scans)
        for key in ("first_x", "last_x", "first_y", "last_y", "slices"):
            self._write(key, self._whole((detector or {}).get(key), key, minimum=0))
        if frames is None:
            frames = self._read("step_time")
        if scans is None:
            scans = self._read("n_scans")
        steps = 1
        if swept:                                       # a sweep: every energy step for the step time
            from .generic import sweep_steps
            try:
                steps = int(self._read("tot_steps") or 0) or sweep_steps(region)
            except (TypeError, ValueError):
                steps = sweep_steps(region)
        self.expected_s = float(frames) * float(scans) * steps / 1000.0 if frames and scans else None

    def _mode_now(self, modes):
        """'fixed' / 'swept' as the analyser has it now (its Acquisition attribute), None when it cannot be read."""
        try:
            now = str(self.gateway.read_attribute(self.device, self.attrs["acquisition"])["value"]).strip().lower()
        except Exception:                                           # noqa: BLE001 (not readable)
            return None
        for name, text in (modes or {}).items():
            if text and str(text).strip().lower() == now:
                return name
        return None

    def set_deflector_x(self, value):
        self._require_idle("a new DeflX")
        self._write("defl_x", value)

    def axes(self):
        """(energies, angles) of the current image as [first, step, n]; None where unreadable.
        Energy: EScaleMin + i x EScaleMult; angle (slices): XScaleMin + j x XScaleMult (2026-11-12:
        -18.6 .. 17.6 deg over 800 slices, 'Y Angle(Degrees)')."""
        n_e, n_a = self._read("n_steps"), self._read("slices")
        energies = livedata.axis(self._read("energy_min"), self._read("energy_mult"), n_e)
        angles = livedata.axis(self._read("angle_min"), self._read("angle_mult"), n_a)
        return energies, angles

    def acquire(self, dwell_s=None, context=None):
        """One acquisition. The first Start after the analyser went from Fixed to Swept can give no data (Tango and
        MBS LabVIEW alike, COOX too; owner, 2026-12-05). It is started as usual; if nothing comes back (the analyser
        never ran, or the image is empty) the settings are checked against the analyser (what differs is written
        again) and the acquisition is started once more (config analyser.swept_warmup, default true). No scan is
        wasted: a first Start that gives data is the real one."""
        context = context or {}
        first, self._warmup = self._warmup, False
        result = self._run(context)
        if first and self._no_data(result) and not (context.get("stop_asked") or (lambda: False))():
            if context.get("log"):
                context["log"]("Analyser: no data after the first Start (Fixed -> Swept): checking the settings, "
                               "starting again")
            if self._last is not None:
                self.configure(*self._last)             # only the settings that differ are written
            result = self._run(context)
        result.pop("_ran", None)
        return result

    @staticmethod
    def _no_data(result):
        image = result.get("image")
        empty = image is None or getattr(image, "size", len(image) if hasattr(image, "__len__") else 1) == 0
        return not result.get("_ran") or empty or not result.get("total")

    def _run(self, context):
        """Start, wait until the analyser has finished, read the image."""
        self._require_idle("a new acquisition")
        busy = set(self.cfg.get("busy_states", ["RUNNING"]))
        grace = float(self.cfg.get("start_grace_s", 2.0))
        period = float(self.cfg.get("live_image_period_s", 1.0))
        on_frame = context.get("on_frame")
        self.gateway.command(self.device, self.cfg["start_command"])
        self._ran_once = True
        log = context.get("log")
        started = time.time()
        deadline = started + float(self.cfg.get("acquire_timeout_s", 3600))
        seen_busy, last_frame, axes = False, started, None
        frames, frames_s = 0, 0.0                                # the live frames read during it (timing)
        stop_asked = context.get("stop_asked") or (lambda: False)
        while True:
            if stop_asked():                                     # STOP of the scan: stop the analyser now
                self.abort()
                break
            state = self._state_patiently(log, stop_asked)
            if state is None:                                    # STOP asked while the analyser did not answer
                continue
            if state in ("FAULT", "UNKNOWN"):
                raise AnalyserError("Analyser state is %s during the acquisition" % state)
            if state in busy:
                seen_busy = True
                if on_frame and time.time() - last_frame >= period:   # the cut grows: show it
                    last_frame = time.time()
                    try:
                        if axes is None:
                            axes = self.axes()
                        on_frame(self.gateway.read_attribute(self.device, self.attrs["image"])["value"], *axes)
                    except Exception:
                        pass                                     # a missed frame never stops the scan
                    frames, frames_s = frames + 1, frames_s + time.time() - last_frame
            elif seen_busy or time.time() - started > grace:     # finished, or too short to be seen RUNNING
                break
            if time.time() > deadline:
                raise AnalyserError("Acquisition timeout")
            time.sleep(float(self.cfg.get("poll_s", 0.1)))
        measured = time.time()
        image = as_counts(self._read_image(log, patient=not stop_asked()))
        read = time.time()
        result = _reduce(image)
        energies, angles = axes or self.axes()
        n = len(result["spectrum"])
        if energies and n:
            result["axis"] = livedata.axis_values(energies, n)
        else:                                                    # older read-backs: min .. max
            low, high = self._read("energy_min"), self._read("energy_max")
            try:
                if n > 1 and float(high) > float(low):
                    low, high = float(low), float(high)
                    result["axis"] = [low + i * (high - low) / (n - 1) for i in range(n)]
            except (TypeError, ValueError):
                pass
        result.update(image=image, energies=energies, angles=angles, _ran=seen_busy)
        name = self._read("angle_name")                          # XScaleName: 'Y Angle(Degrees)', 'Y Position(mm)'
        if name:
            result["angle_name"] = str(name)
        shape = getattr(image, "shape", None)
        result["_timing"] = {"analyser_s": measured - started - frames_s, "image_s": read - measured,
                             "frames": frames, "frames_s": frames_s, "expected_s": self.expected_s,
                             "image_shape": list(shape) if shape is not None else None}
        return result

    def _read_image(self, log=None, patient=True):
        """The image at the end of an acquisition. The measurement is done: a read that fails (a timeout while the
        analyser program is busy, a TCP hiccup) is tried again for comm_grace_s before the point is given up
        (stability check, 2026-12-15: before, one failed read lost the point and ended the scan). After a STOP:
        one try more only."""
        grace = max(float(self.cfg.get("comm_grace_s", comm.DEFAULT_GRACE_S)), 0.0) if patient else 0.0
        tries = [0]

        def read():
            tries[0] += 1
            return self.gateway.read_attribute(self.device, self.attrs["image"])["value"]
        try:
            return comm.patient(read, "analyser image (%s)" % self.attrs["image"], grace, say=log,
                                retry=lambda exc: comm.errors.describe(exc)[0] != "ATTRIBUTE_NOT_FOUND")
        except comm.ContactLost as exc:
            raise AnalyserError("the image of the acquisition could not be read (%d tries in %.0f s): %s"
                                % (tries[0], exc.seconds, exc))

    def abort(self):
        try:
            self.gateway.command(self.device, self.cfg.get("stop_command", "Stop"))
        except Exception:
            pass


def as_counts(image):
    """Image32 as one numpy array, its integer counts kept (the files need them exact), converted ONCE here: the
    Tango backend gives nested lists (800 x 1000 values with the whole detector), which every user of the point
    (the spectrum, the slices saved, the files, the Data viewer) would otherwise convert again. Anything else
    (no numpy, not numbers): as it was."""
    np = livedata.np
    if np is None or image is None:
        return image
    try:
        arr = np.asarray(image)
    except (TypeError, ValueError):
        return image
    return arr if arr.dtype.kind in "iuf" and arr.ndim in (1, 2) and arr.size else image


def _reduce(image):
    """2D image [slice][energy] (Image32: x = energy steps, y = slices) -> spectrum (sum over the
    slices), with the channel number as axis, and total counts. Lists or numpy arrays."""
    arr = livedata.as_image(image)
    if arr is not None:
        spectrum = [float(v) for v in arr.sum(axis=0)]
    elif image is None or len(image) == 0:
        return {"spectrum": [], "axis": [], "total": 0.0}
    elif not isinstance(image[0], (list, tuple)):
        spectrum = [float(v) for v in image]
    else:
        spectrum = [float(sum(col)) for col in zip(*image)]
    return {"spectrum": spectrum, "axis": list(range(len(spectrum))), "total": float(sum(spectrum))}


# --------------------------------------------------------------------------
class DirectMbsAnalyser(TangoMbsAnalyser):
    """The MBS analyser through the TCP server of GenAcqTE.vi (no Tango). The Gateway routes the pseudo
    device (modes.direct.analyser_device) to acquisition/mbs_tcp.MbsTcpBackend, which answers with the
    attribute names of the Tango device; so the settings, Start / Stop, the state and the image go
    exactly as in TangoMbsAnalyser. Difference: GenAcqTE.vi itself refuses a SET while it acquires
    (error 5010), which this class refuses earlier anyway.
    NOT VERIFIED on the beamline (test list, ANTARES-srv docs/python_control/ACQUISITION_MODES.md)."""
    name = "direct_mbs"
    NOT_RUNNING = ("The TCP server of GenAcqTE.vi does not answer (%s). GenAcqTE.vi must run with its TCP "
                   "interface (*TangoInstance EPICS in HardwareDefinitions.txt, then restart the VI); "
                   "pseudo device %s.")

    def describe(self):
        backend = getattr(self.gateway.backend, "routed", lambda d: None)(self.device)
        where = getattr(backend, "host", "?") if backend is not None else "?"
        return "MBS analyser, LabVIEW program GenAcqTE.vi through its TCP server (%s, no Tango)" % where


# --------------------------------------------------------------------------
class SimulatedAnalyser(Analyser):
    """Fake spectra that depend on the region, the deflector, the photon energy and
    the positions, so that maps and images show a structure. No hardware involved."""
    name = "simulated"

    def __init__(self, point_time_s=0.02):
        self.region, self.defl_x, self.point_time_s = {}, 0.0, point_time_s

    def describe(self):
        return "Simulated analyser"

    def configure(self, region, detector=None):
        self.region = dict(region)

    def set_deflector_x(self, value):
        self.defl_x = float(value)

    def acquire(self, dwell_s=None, context=None):
        """A fake ARPES cut: a parabolic band below a Fermi edge, shifted by the deflector (map) and
        the photon energy, brighter where the sample 'is' (SPEM). Three partial frames are sent
        while it 'integrates', like the real analyser."""
        context = context or {}
        r = self.region
        if region_mode(r) == "swept":
            low, high = float(r.get("low_energy") or 0), float(r.get("high_energy") or 1)
            step = abs(float(r.get("energy_step") or 0.05)) or 0.05
            n = max(2, min(400, int(round(abs(high - low) / step)) + 1))
            axis = [low + i * (high - low) / (n - 1) for i in range(n)]
        else:
            centre = float(r.get("fix_energy") or 0)
            axis = [centre - 1.0 + i * 2.0 / 119.0 for i in range(120)]
        hv = float(context.get("photon_energy") or 100.0)
        x, y = float(context.get("x") or 0.0), float(context.get("y") or 0.0)
        spot = math.exp(-((x - 0.3) ** 2 + (y + 0.2) ** 2) / 0.5) + 0.25 * (1 + math.sin(3 * x) * math.cos(2 * y))
        scale = (dwell_s or 1.0) * 100.0 * (0.3 + spot)
        n_a = 90
        angles = [-15.0, 30.0 / (n_a - 1), n_a]
        energies = [axis[0], (axis[-1] - axis[0]) / max(1, len(axis) - 1), len(axis)]
        e_f = axis[0] + 0.8 * (axis[-1] - axis[0]) + 0.02 * (hv - 100.0)
        width = max(0.02, (axis[-1] - axis[0]) / 40.0)
        ky = 0.3 * self.defl_x                                   # the deflector moves across the band
        image = []
        for j in range(n_a):
            k = angles[0] + j * angles[1]
            band = e_f - 0.004 * (k * k + 25 * ky * ky) * (axis[-1] - axis[0]) / 2.0
            row = []
            for e in axis:
                fermi = 1.0 / (1.0 + math.exp((e - e_f) / width))
                row.append(scale * fermi * (0.15 + math.exp(-((e - band) / (2 * width)) ** 2)))
            image.append(row)
        on_frame = context.get("on_frame")
        for part in (1, 2, 3):                                   # the cut "grows" during the integration
            time.sleep(self.point_time_s / 3.0)
            if on_frame and part < 3:
                on_frame([[v * part / 3.0 for v in row] for row in image], energies, angles)
        result = _reduce(image)
        result.update(axis=axis, image=image, energies=energies, angles=angles,
                      angle_name="Y Position(mm)" if livedata.is_spatial(r.get("lens_mode")) else "Y Angle(Degrees)")
        return result

def make_analyser(gateway, config):
    """The analyser named in the configuration. Simulation backend -> simulated analyser."""
    cfg = config["analyser"]
    kind = cfg.get("type", "tango_mbs")
    if gateway.backend.name == "simulation" or kind == "simulated":
        return SimulatedAnalyser()
    if kind == "direct_mbs":
        return DirectMbsAnalyser(gateway, cfg)
    if kind == "tango_mbs":
        return TangoMbsAnalyser(gateway, cfg)
    raise AnalyserError("Unknown analyser type '%s' in config/acquisition.json" % kind)
