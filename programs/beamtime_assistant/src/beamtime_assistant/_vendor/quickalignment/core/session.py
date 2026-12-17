"""Save / load what belongs to an experiment: the plate layout, the motor positions and the photos.

Calibration constants are beamline state and live in dated configuration
files (see calibration.py), not in sessions.

Photos (optional): the plate and device photos are copied into the folder `<session name>_photos` next to the
session file (store_photos), and the session lists them ("photos") with their path RELATIVE to the session file's
folder ("/" separators), a sha256 of the file and their registration. The pair session file + folder can so be moved
or copied anywhere (another computer, Windows or Linux) and still be read. The session also holds the plate photo
resampled on the riser ("riser_photo", a small PNG inside the file, RiserPhoto): it goes wherever the session file
goes, even without the folder. Older readers ignore both keys.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
import shutil
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path, PurePosixPath

import numpy as np

from .fileio import read_json, write_json
from .geometry import PLATES, SampleLayout
from .stage import MotorPositions


PHOTOS_SUFFIX = "_photos"
PLATE_PHOTO, DEVICE_PHOTO = "plate", "device"


def photo_folder(session_path: str | Path) -> Path:
    """Folder of the photos saved with a session file: `<session name>_photos` next to it."""
    session_path = Path(session_path)
    return session_path.parent / (session_path.stem + PHOTOS_SUFFIX)


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matrix(value, shape, name):
    if value is None:
        return None
    m = np.array(value, float)
    if m.shape != shape or not np.all(np.isfinite(m)):
        raise ValueError(f"{name}: expected a {shape[0]} x {shape[1]} matrix.")
    return m


def _point(p):
    return None if p is None else (float(p[0]), float(p[1]))


@dataclass
class SessionPhoto:
    """A photo saved with a session: where it is (relative to the session file's folder) and how it was registered.

    Plate photos: `h` maps plate (u, v) mm to photo pixels (x right, y down, pixel (r, c) centred at x = c + 0.5,
    y = r + 0.5; after the EXIF rotation), in the plane of the registration (the sample-area surface); `camera` (3 x 4)
    when a 3D correction was made. Device photos: `to_plate` maps photo pixels to plate mm."""

    kind: str  # PLATE_PHOTO or DEVICE_PHOTO
    file: str  # relative to the session file's folder, "/" separators
    sha256: str = ""
    source: str = ""  # the original file (shown to the user only; it may be gone)
    plate: str | None = None
    h: np.ndarray | None = None
    to_plate: np.ndarray | None = None
    camera: np.ndarray | None = None
    corners: list = field(default_factory=list)  # points clicked on the photo (None: not on it)
    use_3d: bool = False
    two_corners: tuple[int, int] | None = None
    pairs: list = field(default_factory=list)  # [(name, (u, v, w), (x, y))]

    def path(self, session_path: str | Path) -> Path:
        """Where the file is for the session file at `session_path`."""
        return Path(session_path).parent.joinpath(*PurePosixPath(self.file).parts)

    def check(self, session_path: str | Path) -> str:
        """"" if the file is there and is the one saved (same sha256), else why it cannot be used."""
        path = self.path(session_path)
        if not path.is_file():
            return f"{self.file} is missing"
        if self.sha256:
            try:
                if file_sha256(path) != self.sha256:
                    return f"{self.file} is not the photo saved with the session (changed since)"
            except OSError as exc:
                return f"{self.file} cannot be read ({exc})"
        return ""

    def to_dict(self) -> dict:
        out = {"kind": self.kind, "file": self.file, "sha256": self.sha256, "source": self.source}
        if self.plate is not None:
            out["plate"] = self.plate
        for name in ("h", "to_plate", "camera"):
            m = getattr(self, name)
            if m is not None:
                out[name] = np.asarray(m, float).tolist()
        if self.corners:
            out["corners"] = [None if p is None else [float(p[0]), float(p[1])] for p in self.corners]
        if self.use_3d:
            out["use_3d"] = True
        if self.two_corners is not None:
            out["two_corners"] = [int(k) for k in self.two_corners]
        if self.pairs:
            out["pairs"] = [[str(n), [float(x) for x in xyz], [float(x) for x in px]] for n, xyz, px in self.pairs]
        return out

    @classmethod
    def from_dict(cls, d: dict) -> SessionPhoto:
        if not isinstance(d, dict):
            raise ValueError("photo: expected a JSON object.")
        kind, file = d.get("kind"), d.get("file")
        if kind not in (PLATE_PHOTO, DEVICE_PHOTO) or not isinstance(file, str) or not file:
            raise ValueError("photo: kind (plate / device) and file are needed.")
        rel = PurePosixPath(file.replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts or ":" in rel.parts[0]:
            raise ValueError(f"photo: {file!r} is not a path inside the session's folder.")
        tc = d.get("two_corners")
        return cls(kind, str(rel), str(d.get("sha256", "")), str(d.get("source", "")),
                   None if d.get("plate") is None else str(d["plate"]),
                   _matrix(d.get("h"), (3, 3), "h"), _matrix(d.get("to_plate"), (3, 3), "to_plate"),
                   _matrix(d.get("camera"), (3, 4), "camera"),
                   [_point(p) for p in d.get("corners", [])], bool(d.get("use_3d", False)),
                   None if tc is None else (int(tc[0]), int(tc[1])),
                   [(str(n), tuple(float(x) for x in xyz), tuple(float(x) for x in px))
                    for n, xyz, px in d.get("pairs", [])])


@dataclass
class RiserPhoto:
    """The plate photo resampled on the plate grid over the riser (alignment.photo.rectify), kept inside the session
    file as a PNG: pixel (row, col) has its centre at u = u0 + (col + 0.5) / px_per_mm, v = v1 - (row + 0.5) /
    px_per_mm (plate mm, the frame of the samples' x, y); alpha 0 where the photo shows nothing."""

    plate: str
    u0: float
    v1: float
    px_per_mm: float
    rgba: np.ndarray  # (rows, cols, 4) uint8
    source: str = ""

    @classmethod
    def from_rectified(cls, plate: str, pixels, valid, u0: float, v1: float, px_per_mm: float,
                       source: str = "") -> RiserPhoto:
        alpha = np.where(np.asarray(valid, bool), 255, 0).astype(np.uint8)
        return cls(plate, float(u0), float(v1), float(px_per_mm), np.dstack([np.asarray(pixels, np.uint8), alpha]),
                   source)

    @property
    def rgb(self) -> np.ndarray:
        return self.rgba[..., :3]

    @property
    def valid(self) -> np.ndarray:
        return self.rgba[..., 3] > 0

    def plate_to_pixels(self) -> np.ndarray:
        """3 x 3: plate (u, v) mm -> pixel coordinates of the image (as SessionPhoto.h)."""
        k = self.px_per_mm
        return np.array([[k, 0.0, -self.u0 * k], [0.0, -k, self.v1 * k], [0.0, 0.0, 1.0]])

    def to_dict(self) -> dict:
        from PIL import Image  # only to write / read the PNG
        buf = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(self.rgba), "RGBA").save(buf, format="PNG", optimize=True)
        rows, cols = self.rgba.shape[:2]
        return {"plate": self.plate, "u0": self.u0, "v1": self.v1, "px_per_mm": self.px_per_mm,
                "width": cols, "height": rows, "source": self.source,
                "png_base64": base64.b64encode(buf.getvalue()).decode("ascii")}

    @classmethod
    def from_dict(cls, d: dict) -> RiserPhoto:
        from PIL import Image
        if not isinstance(d, dict):
            raise ValueError("riser_photo: expected a JSON object.")
        try:
            with Image.open(io.BytesIO(base64.b64decode(d["png_base64"], validate=True))) as im:
                rgba = np.asarray(im.convert("RGBA"))
            out = cls(str(d["plate"]), float(d["u0"]), float(d["v1"]), float(d["px_per_mm"]), rgba,
                      str(d.get("source", "")))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise ValueError(f"riser_photo: {exc}") from None
        if not all(math.isfinite(x) for x in (out.u0, out.v1)) or not out.px_per_mm > 0:
            raise ValueError("riser_photo: u0, v1, px_per_mm are not valid numbers.")
        return out


def store_photos(session_path: str | Path, items) -> list[SessionPhoto]:
    """Copy photos into the folder `<session name>_photos` next to the session file, replacing what was there;
    `items`: (file to copy, SessionPhoto with its kind and registration). Returns the entries with their relative
    path and sha256 (to put in Session.photos). Nothing is written without items. Raises OSError."""
    items = list(items)
    if not items:
        return []
    session_path = Path(session_path)
    folder = photo_folder(session_path)
    tmp = Path(tempfile.mkdtemp(prefix=f".{folder.name}.", dir=session_path.parent))
    out = []
    try:
        for i, (src, entry) in enumerate(items, 1):  # copied before the old folder goes: src may be in it
            name = f"{i:03d}_{entry.kind}_{Path(entry.source or src).name}"
            shutil.copy2(src, tmp / name)
            entry.file = f"{folder.name}/{name}"
            entry.sha256 = file_sha256(tmp / name)
            out.append(entry)
        if folder.exists():
            shutil.rmtree(folder)
        tmp.rename(folder)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return out


@dataclass
class Session:
    layout: SampleLayout = field(default_factory=SampleLayout)
    motors: MotorPositions = field(default_factory=MotorPositions)
    photos: list[SessionPhoto] = field(default_factory=list)  # in the `<name>_photos` folder (store_photos)
    riser_photo: RiserPhoto | None = None  # the plate photo on the riser, inside the file
    warnings: list[str] = field(default_factory=list)  # parts of the file left out when it was read

    def to_dict(self) -> dict:
        out = {"layout": self.layout.to_dict(), "motors": asdict(self.motors)}
        if self.photos:
            out["photos"] = [p.to_dict() for p in self.photos]
        if self.riser_photo is not None:
            out["riser_photo"] = self.riser_photo.to_dict()
        return out

    def usable_photos(self, session_path: str | Path) -> list[tuple[SessionPhoto, Path]]:
        """The photos whose file is there and unchanged, with their path; the others go to `warnings`."""
        out = []
        for p in self.photos:
            why = p.check(session_path)
            if why:
                self.warnings.append(f"Photo not used: {why}.")
            else:
                out.append((p, p.path(session_path)))
        return out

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
        session = cls(layout=SampleLayout.from_dict(data["layout"]), motors=MotorPositions(**motors))
        # photos: a wrong entry is left out (with a warning), the session itself is still read
        raw_photos = data.get("photos", [])
        for d in raw_photos if isinstance(raw_photos, list) else []:
            try:
                session.photos.append(SessionPhoto.from_dict(d))
            except (ValueError, TypeError, IndexError, KeyError) as exc:
                session.warnings.append(f"Photo entry left out: {exc}")
        if data.get("riser_photo") is not None:
            try:
                session.riser_photo = RiserPhoto.from_dict(data["riser_photo"])
            except (ValueError, ImportError) as exc:
                session.warnings.append(f"Riser photo left out: {exc}")
        return session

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
