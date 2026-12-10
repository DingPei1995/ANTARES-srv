"""Save / load what belongs to an experiment: the plate layout and the motor positions.

Calibration constants are beamline state and live in dated configuration
files (see calibration.py), not in sessions.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .fileio import read_json, write_json
from .geometry import PLATES, SampleLayout
from .stage import MotorPositions


@dataclass
class Session:
    layout: SampleLayout = field(default_factory=SampleLayout)
    motors: MotorPositions = field(default_factory=MotorPositions)

    def to_dict(self) -> dict:
        return {"layout": self.layout.to_dict(), "motors": asdict(self.motors)}

    @classmethod
    def from_dict(cls, data: dict) -> Session:
        """Session from a file's dictionary; wrong values raise ValueError."""
        if not isinstance(data, dict):
            raise ValueError("Not a session: expected a JSON object.")
        if "layout" not in data:  # plain layout file
            return cls(layout=SampleLayout.from_dict(data))
        raw = data.get("motors", {})
        if not isinstance(raw, dict):
            raise ValueError("motors: expected a JSON object.")
        motors = {}
        for f in fields(MotorPositions):
            if f.name in raw:
                try:
                    value = float(raw[f.name])
                except (TypeError, ValueError):
                    value = math.nan
                if not math.isfinite(value) or isinstance(raw[f.name], bool):
                    raise ValueError(f"motors: {f.name} = {raw[f.name]!r} is not a number.")
                motors[f.name] = value
        return cls(layout=SampleLayout.from_dict(data["layout"]), motors=MotorPositions(**motors))

    def save(self, path: str | Path) -> None:
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> Session:
        return cls.from_dict(read_json(path))


@dataclass(frozen=True)
class SessionFeature:
    """A sample centre or device of a session, as RealSampleCalibration takes its reference feature: the plate
    (key), plate x, y (mm) and the height H above the plate surface (mm)."""

    label: str  # "S1" or "S1/D1", as in QuickAlignment's target list
    plate: str
    x: float
    y: float
    height: float


def session_features(layout: SampleLayout) -> list[SessionFeature]:
    """The targets of a layout (samples, devices of substrates) as reference features for RealSampleCalibration, so
    their position is not typed in by hand. ValueError for a custom plate (not usable for the calibration) or a
    layout without samples."""
    if layout.plate.key not in PLATES:
        raise ValueError("The session uses a custom plate: a calibration needs the standard or the gating plate.")
    out = [SessionFeature(label, layout.plate.key, float(u), float(v), float(h))
           for label, u, v, h in layout.targets()]
    if not out:
        raise ValueError("The session has no sample or device.")
    return out


def plate_offset_note(layout: SampleLayout) -> str:
    """One line when the session's plate sits off its usual height (plate offset from Fine tunings), "" otherwise:
    the offset is not carried over to the calibration."""
    if not layout.plate_offset_v:
        return ""
    return (f"The session's plate sits {layout.plate_offset_v:+.3f} mm off its usual height (Fine tunings in "
            "QuickAlignment). It is not used here: the expected positions are for the usual height, and the fit "
            "takes the plate as it sits now.")
