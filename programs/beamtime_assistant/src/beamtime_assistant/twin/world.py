"""The digital twin: a fake ANTARES end station with a hidden truth, so that the whole loop can run offline.

The twin knows things the assistant does not, and the assistant has to find them by measuring:

* the plate sits `plate_offset_mm` higher in the holder than the configuration assumes (SZ off);
* every sample is shifted on the plate from where it was marked (`sample_shift_mm`, varied per sample);
* every sample's height is off by about `height_error_mm`;
* the optic is `optic_error_mm` off its calibrated focus position;
* every sample's crystal is turned in-plane by an azimuth (`azimuth_deg`, varied per sample).

What it measures follows the same stage model as QuickAlignment (copied), with the hidden values:

* SPEM: the brightness of the surface the beam lands on (samples carry bright "flakes", the photo shows the
  same flakes), blurred by the beam spot, whose size grows away from the optic focus;
* maps / cuts: a band structure (hexagonal: pockets at K; square: pockets at X and a circle at Gamma) seen through
  the analyser geometry of QuickAlignment (emission direction -> plate frame -> crystal frame).

It also writes what a user would bring to the beamtime: a QuickAlignment session (the samples as marked, with
the errors) and a photo of the plate (the samples where they really are), with the photo's corner pixels.
"""
from __future__ import annotations

import copy
import json
import math
import os
import threading
import time

import numpy as np

from .._vendor.quickalignment.agent.common import rounded
from .._vendor.quickalignment.alignment.photo import corner_points
from .._vendor.quickalignment.alignment.rotation import AnalyzerGeometry, emission_in_plate
from .._vendor.quickalignment.core.calibration import CalibrationStore
from .._vendor.quickalignment.core.geometry import PLATES, STANDARD_PLATE, Sample, SampleLayout
from .._vendor.quickalignment.core.session import Session
from .._vendor.quickalignment.core.stage import MotorPositions, StageModel, beam_on_layout
from .._vendor.quickalignment.agent.common import optic_type

WORK_FUNCTION = 4.5
K_FACTOR = 0.5123          # k (1/Å) = 0.5123 sqrt(E_kin / eV) sin(angle)
AXIS_MOTOR = {"S-T": "st", "S-Z": "sz", "S-N": "sn", "S-Rn": "srn", "S-Rz": "srz", "PI X": "pix", "PI Y": "piy",
              "CAP S": "cap", "ZP S": "zp"}

# the samples of the demo plate (as the user marked them in QuickAlignment): name, x, y, length, width, height
DEMO_SAMPLES = [("FlakeA", -2.6, 1.6, 3.0, 2.6, 0.40), ("FlakeB", 2.4, 1.2, 2.8, 3.0, 0.52),
                ("FlakeC", 0.0, -3.0, 4.0, 2.2, 0.30)]


class TwinWorld:
    """The hidden truth and the state of the motors."""

    def __init__(self, settings: dict, stage_configs: str, folder: str):
        p = settings["twin"]
        self.p = p
        self.rng = np.random.default_rng(int(p.get("seed", 7)))
        self.folder = os.path.abspath(folder)
        self.optic = optic_type(settings.get("optic", "capillary"))
        self.plate_key = str(settings.get("plate", "standard"))
        plate = PLATES.get(self.plate_key, STANDARD_PLATE)
        self.record = CalibrationStore(stage_configs).latest(self.optic)
        self.geometry = AnalyzerGeometry()
        self.lock = threading.RLock()
        # ---- the plate as the user marked it, and as it really is
        self.marked = SampleLayout(plate=plate)
        for name, u, v, length, width, h in DEMO_SAMPLES:
            self.marked.samples.append(Sample(name=name, u=u, v=v, length=length, width=width, height=h))
        self.truth = copy.deepcopy(self.marked)
        self.truth.plate_offset_v = float(p["plate_offset_mm"])
        su, sv = (float(x) for x in p["sample_shift_mm"])
        self.textures = {}
        self.azimuth = {}
        for i, s in enumerate(self.truth.samples):
            s.u += su * (1.0 + 0.3 * i)
            s.v += sv * (1.0 - 0.25 * i)
            s.height = max(0.0, s.height + float(p["height_error_mm"]) * (1 if i % 2 == 0 else -0.5))
            self.textures[s.name] = self._flakes(s)
            self.azimuth[s.name] = float(p["azimuth_deg"]) + 11.0 * i
        self.stage_configs = stage_configs
        self.no_optic = False                   # the macro mirror (Current optics): no optic near the sample
        self.true_model = StageModel(self.record.config_for(plate.key, self.truth.plate_offset_v), plate)
        self._true_optics()
        # ---- the motors now: the plate centre at the calibrated reference, the optic where the configuration was
        c = self.true_model.config
        self.state = {"st": c.st0, "sn": c.sn_f + 0.5, "sz": c.sz0, "srn": c.srn_ref, "srz": 0.0, "pix": 150.0,
                      "piy": 150.0, "cap": self.record.optics.current_position,
                      "zp": self.record.optics.current_position, "hv": 100.0, "deflx": 0.0}
        self.moving_until = {}

    def _true_optics(self) -> None:
        """The optic as it really is: its calibrated focus off by `optic_error_mm` (hidden)."""
        self.true_optics = copy.deepcopy(self.record.optics)
        self.true_optics.optic_position = self.record.optics.optic_position + float(self.p["optic_error_mm"])
        self.true_optics.last_position = None

    def set_optic(self, name: str) -> None:
        """The optic in use follows Current optics (the main panel's card): "capillary", "zone plate + OSA", or
        "macro mirror" (no optic at the sample: ZP, OSA and capillary parked; the spot is the mirror's,
        `macro_spot_um`, the same at every height). The plate, the samples and the motors stay; the capillary or
        zone plate gets its own calibration (and the same hidden focus error)."""
        no_optic = str(name).strip().lower() in ("macro mirror", "mirror")
        with self.lock:
            self.no_optic = no_optic
            if no_optic:
                return
            optic = optic_type(name)
            if optic == self.optic:
                return
            self.optic = optic
            self.record = CalibrationStore(self.stage_configs).latest(optic)
            self._true_optics()
            key = "cap" if optic == "capillary" else "zp"
            self.state[key] = self.record.optics.current_position

    # ------------------------------------------------------------------ the hidden sample
    def _flakes(self, s: Sample) -> list[tuple]:
        """Bright flakes on a sample: (u, v, a, b, angle, amplitude), plate mm, inside the sample."""
        out = []
        n = 6
        for _ in range(n):
            a = self.rng.uniform(0.15, 0.55)
            b = self.rng.uniform(0.08, 0.3)
            out.append((s.u + self.rng.uniform(-0.38, 0.38) * s.length, s.v + self.rng.uniform(-0.38, 0.38) * s.width,
                        a, b, self.rng.uniform(0, math.pi), self.rng.uniform(0.6, 1.2)))
        return out

    def brightness(self, u, v) -> np.ndarray:
        """Brightness of the plate surface at plate points (arrays): what both the photo and the SPEM show."""
        u = np.asarray(u, float)
        v = np.asarray(v, float)
        out = np.full(u.shape, 0.04)
        plate = self.truth.plate
        out[(np.abs(u) <= plate.width / 2) & (np.abs(v) <= plate.height / 2)] = 0.18
        r0, s0, r1, s1 = plate.riser_bounds()
        out[(u >= r0) & (u <= r1) & (v >= s0) & (v <= s1)] = 0.25
        for s in self.truth.samples:
            a0, b0, a1, b1 = s.bounds()
            inside = (u >= a0) & (u <= a1) & (v >= b0) & (v <= b1)
            val = np.full(u.shape, 0.45)
            for (fu, fv, a, b, ang, amp) in self.textures[s.name]:
                du, dv = u - fu, v - fv
                x = du * math.cos(ang) + dv * math.sin(ang)
                y = -du * math.sin(ang) + dv * math.cos(ang)
                val = val + amp * ((x / a) ** 2 + (y / b) ** 2 <= 1.0)
            out = np.where(inside, val, out)
        return out

    def motors(self) -> MotorPositions:
        s = self.state
        return MotorPositions(st=s["st"], sn=s["sn"], sz=s["sz"], srn=s["srn"], srz=s["srz"], pix=s["pix"],
                              piy=s["piy"])

    def optic_position(self) -> float:
        return self.state["cap"] if self.optic == "capillary" else self.state["zp"]

    def spot(self, m: MotorPositions):
        """(sample name or surface, plate uv, spot sigma mm) where the beam lands now."""
        hit, uv, w, name = beam_on_layout(self.true_model, m, self.truth)
        if hit is None:
            return name, None, None
        if self.no_optic:                                       # the macro mirror: a large spot, no focus to find
            return name, uv, float(self.p.get("macro_spot_um", 120.0)) / 1000.0
        focus_y = self.true_optics.focus_for_position(self.true_model, self.optic_position())
        delta = float(hit[1]) - focus_y
        sigma = self.p["spot_um"] / 1000.0 * math.sqrt(1.0 + (delta / self.p["rayleigh_mm"]) ** 2)
        return name, uv, sigma

    def spem_value(self) -> float:
        m = self.motors()
        name, uv, sigma = self.spot(m)
        if uv is None:
            return 0.02
        # the spot: a 5 x 5 Gaussian quadrature in the plate plane
        nodes = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
        weights = np.exp(-0.5 * nodes ** 2)
        U, V = np.meshgrid(uv[0] + nodes * sigma, uv[1] + nodes * sigma, indexing="ij")
        W = np.outer(weights, weights)
        return float((self.brightness(U, V) * W).sum() / W.sum())

    # ------------------------------------------------------------------ ARPES
    def bands(self, kx, ky, e) -> np.ndarray:
        """Spectral weight at crystal-frame momenta (1/Å) and E - E_F (eV)."""
        a = float(self.p.get("lattice_a", 2.46))
        width = 0.025
        out = np.zeros(np.broadcast(kx, ky, e).shape)
        if self.p.get("lattice", "hexagonal") == "hexagonal":
            gk = 4 * math.pi / (3 * a)
            v_f, e_d = 5.0, -0.35                                   # Dirac cones, doped: pockets at K
            for j in range(6):
                ang = math.radians(60 * j)
                r = np.hypot(kx - gk * math.cos(ang), ky - gk * math.sin(ang))
                out = out + 1.0 / (1 + ((np.abs(e - e_d) / v_f - r) / width) ** 2)
            gm = 2 * math.pi / (math.sqrt(3) * a)                    # weaker features at M (saddle points)
            for j in range(6):
                ang = math.radians(30 + 60 * j)
                r = np.hypot(kx - gm * math.cos(ang), ky - gm * math.sin(ang))
                out = out + 0.25 * np.exp(-(r / 0.08) ** 2) * np.exp(-((e + 0.2) / 0.3) ** 2)
        else:
            gx = math.pi / a
            for (px, py) in ((gx, 0), (-gx, 0), (0, gx), (0, -gx)):
                r = np.hypot(kx - px, ky - py)
                out = out + 1.0 / (1 + ((r - (0.25 + 0.4 * np.maximum(-e, 0))) / width) ** 2)
            r = np.hypot(kx, ky)
            out = out + 0.6 / (1 + ((r - 0.35 * gx + 0.3 * e) / width) ** 2)
        return out

    def arpes_image(self, deflx: float, angles: np.ndarray, energies: np.ndarray) -> np.ndarray:
        """Cut [angle, energy] at deflector `deflx` with the stage and photon energy now."""
        m = self.motors()
        name, uv, sigma = self.spot(m)
        sample = next((s for s in self.truth.samples if s.name == name.split("/")[0]), None)
        hv = self.state["hv"]
        e_f = hv - WORK_FUNCTION
        base = 0.05 * np.ones((len(angles), len(energies)))
        if sample is None:
            return base * (1 + 0.1 * self.rng.random(base.shape))
        az = math.radians(self.azimuth[sample.name])
        ca, sa = math.cos(az), math.sin(az)
        img = np.zeros((len(angles), len(energies)))
        ek = np.asarray(energies, float)
        for i, phi in enumerate(angles):
            d = emission_in_plate(self.true_model, self.geometry, m, deflx, float(phi))
            k0 = K_FACTOR * np.sqrt(np.maximum(ek, 0.1))
            ku, kv = k0 * d[0], k0 * d[1]
            kx = ku * ca + kv * sa                                   # plate -> crystal frame (turned by azimuth)
            ky = -ku * sa + kv * ca
            e = ek - e_f
            fermi = 1.0 / (1.0 + np.exp(e / 0.012))
            img[i] = (self.bands(kx, ky, e) + 0.15) * fermi
        img = img * 100.0 + 2.0
        return img + self.rng.normal(0, 1.0, img.shape) * np.sqrt(img) * 0.2

    # ------------------------------------------------------------------ what the user brings
    def write_inputs(self) -> dict:
        """The QuickAlignment session (marked samples), the plate photo (true samples) and its corner pixels."""
        os.makedirs(self.folder, exist_ok=True)
        session_path = os.path.join(self.folder, "plate_session.json")
        Session(layout=self.marked, motors=MotorPositions()).save(session_path)
        photo_path = os.path.join(self.folder, "plate_photo.png")
        corners = self._write_photo(photo_path)
        info = {"session": session_path, "photo": photo_path, "corners_px": corners,
                "note": "Digital twin: the session holds the samples as marked (with errors), the photo shows them "
                        "where they are."}
        with open(os.path.join(self.folder, "twin_inputs.json"), "w", encoding="utf-8") as fh:
            json.dump(info, fh, indent=1)
        return info

    def _write_photo(self, path: str) -> list:
        from PIL import Image
        scale, margin, turn = 45.0, 60.0, math.radians(2.0)
        plate = self.truth.plate
        wpx = int(plate.width * scale + 2 * margin)
        hpx = int(plate.height * scale + 2 * margin)

        def to_px(u, v):
            x = u * math.cos(turn) - v * math.sin(turn)
            y = u * math.sin(turn) + v * math.cos(turn)
            return wpx / 2 + x * scale, hpx / 2 - y * scale

        rows, cols = np.mgrid[0:hpx, 0:wpx].astype(float)
        x = (cols - wpx / 2) / scale
        y = (hpx / 2 - rows) / scale
        u = x * math.cos(turn) + y * math.sin(turn)
        v = -x * math.sin(turn) + y * math.cos(turn)
        grey = self.brightness(u, v)
        grey = np.clip(grey / 1.6, 0, 1)
        rgb = np.stack([grey * 0.95, grey * 0.9, grey * 0.85], axis=-1)
        rgb = rgb + self.rng.normal(0, 0.01, rgb.shape)
        Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).save(path)
        return [[round(c, 1) for c in to_px(*p)] for _, p in corner_points(plate)]

    # ------------------------------------------------------------------ for tests and the report
    def truth_summary(self) -> dict:
        return rounded({"plate_offset_mm": self.truth.plate_offset_v,
                        "samples": {s.name: {"x": s.u, "y": s.v, "H": s.height, "azimuth_deg": self.azimuth[s.name]}
                                    for s in self.truth.samples},
                        "optic_reference": self.true_optics.optic_position}, 4)


class TwinBackend:
    """A Tango backend (the interface of Python Control's backends) on the twin's motors."""
    name = "twin"
    host = "digital twin"
    host_source = "twin"
    writes_allowed = None

    def __init__(self, world: TwinWorld, config: dict, move_time_s: float = 0.0):
        from .. import python_control
        python_control.ensure()
        from tango_access.backend_sim import SimBackend
        self.other = SimBackend(snapshot=False)   # every other device: Python Control's invented values (not its
        #                                           snapshot of the beamline, where the ScanServer may be MOVING)
        self.world = world
        self.move_time_s = move_time_s
        self.devices = {}
        for axis, spec in config["motors"]["axes"].items():
            if axis in AXIS_MOTOR:
                self.devices[(spec["device"].lower(), spec["attribute"].lower())] = AXIS_MOTOR[axis]
        pe = config.get("photon_energy") or {}
        if pe.get("device"):
            self.devices[(pe["device"].lower(), pe["attribute"].lower())] = "hv"

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0

    def open_connections(self):
        return 0

    def _key(self, device, attribute):
        return self.devices.get((str(device).lower(), str(attribute).lower()))

    def _ours(self, device) -> bool:
        d = str(device).lower()
        return any(k[0] == d for k in self.devices)

    def read_state(self, device):
        if not self._ours(device):
            return self.other.read_state(device)
        d = str(device).lower()
        with self.world.lock:
            if self.world.moving_until.get(d, 0) > time.time():
                return "MOVING", "[twin] moving"
        return "STANDBY", "[twin] %s ready" % device

    def read_attribute(self, device, attribute):
        key = self._key(device, attribute)
        if key is None:
            return self.other.read_attribute(device, attribute)
        with self.world.lock:
            value = float(self.world.state[key])
        return {"value": value, "quality": "VALID", "unit": "", "format": "%.4f", "label": attribute,
                "writable": True, "w_value": value}

    def list_attributes(self, device):
        if not self._ours(device):
            return self.other.list_attributes(device)
        return ["State", "Status"] + [a for (d, a) in self.devices if d == str(device).lower()]

    def list_commands(self, device):
        return [("State", "DevVoid"), ("Status", "DevVoid"), ("Stop", "DevVoid")]

    def read_property(self, device, name):
        return "[twin] %s" % name

    def command(self, device, name, argument=None):
        if not self._ours(device):
            return self.other.command(device, name, argument)
        if name.lower() in ("stop", "stopall"):
            with self.world.lock:
                self.world.moving_until.pop(str(device).lower(), None)
        return None

    def write_attribute(self, device, attribute, value):
        key = self._key(device, attribute)
        if key is None:
            return self.other.write_attribute(device, attribute, value)
        with self.world.lock:
            self.world.state[key] = float(value)
            if self.move_time_s > 0:
                self.world.moving_until[str(device).lower()] = time.time() + self.move_time_s


class TwinAnalyser:
    """The analyser of the twin (the five methods of Python Control's Analyser)."""
    name = "twin"

    def __init__(self, world: TwinWorld, point_time_s: float = 0.0):
        self.world = world
        self.region = {}
        self.point_time_s = point_time_s

    def describe(self):
        return "Analyser of the digital twin"

    def configure(self, region, detector=None):
        self.region = dict(region)

    def set_deflector_x(self, value):
        with self.world.lock:
            self.world.state["deflx"] = float(value)

    def abort(self):
        pass

    def acquire(self, dwell_s=None, context=None):
        context = context or {}
        if context.get("photon_energy"):
            self.world.state["hv"] = float(context["photon_energy"])
        if self.point_time_s:
            time.sleep(self.point_time_s)
        r = self.region
        dwell = float(dwell_s or 0.1)
        fixed = str(r.get("mode", "Fixed")).lower() != "swept"
        with self.world.lock:
            if context.get("x") is not None and context.get("y") is not None:      # a raster point (SPEM, focus)
                value = self.world.spem_value() * dwell * 2.0e5
                value = float(self.world.rng.poisson(max(value, 0.0)))
                n_a, n_e = 4, 10
                image = np.full((n_a, n_e), value / (n_a * n_e), dtype=np.float32)
                angles, energies = [-15.0, 10.0, n_a], [float(r.get("fix_energy") or 90.0) - 1.0, 0.2, n_e]
            else:                                                                    # a cut
                centre = float(r.get("fix_energy") or (self.world.state["hv"] - WORK_FUNCTION - 0.3))
                if fixed:
                    ek = centre - 0.9 + np.arange(90) * (1.2 / 89)
                else:
                    lo, hi = float(r.get("low_energy") or centre - 1), float(r.get("high_energy") or centre + 0.2)
                    step = abs(float(r.get("energy_step") or 0.02)) or 0.02
                    ek = np.arange(lo, hi + step / 2, step)
                ang = -15.0 + np.arange(61) * 0.5
                image = self.world.arpes_image(self.world.state["deflx"], ang, ek).astype(np.float32) * dwell * 10
                angles = [float(ang[0]), 0.5, len(ang)]
                energies = [float(ek[0]), float(ek[1] - ek[0]), len(ek)]
        spectrum = image.sum(axis=0)
        axis = [energies[0] + i * energies[1] for i in range(int(energies[2]))]
        return {"spectrum": [float(v) for v in spectrum], "axis": axis, "total": float(image.sum()),
                "image": image, "energies": energies, "angles": angles}
