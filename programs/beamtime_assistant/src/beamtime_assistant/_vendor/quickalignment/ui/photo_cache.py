"""Photos used while the program runs, kept in a temporary folder so they can be picked again without searching
for the files (plate photos with their registration: the corners clicked need not be clicked again).

The folder is made at the first photo and deleted when the program exits (atexit); folders left by a program that
did not exit normally are deleted at the next start once they are older than STALE_DAYS.

Saving a session (sample configuration) also keeps these photos, with the points clicked on them, in a subfolder
next to the session file (`<session name>_photos/`, see save_photos and core.session: the session file lists them by
relative path): opening the session again later brings them back among the recent photos (restore_photos), so
samples or devices can still be added from them after the program was closed. A folder saved by these windows is
kept KEEP_DAYS after its last save, then deleted (when a session of that folder is saved or opened); only such
folders (with MANIFEST) are ever deleted.
"""

from __future__ import annotations

import atexit
import json
import math
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.session import PHOTOS_SUFFIX, Session, SessionPhoto, photo_folder, store_photos

PREFIX = "quickalignment_photos_"
STALE_DAYS = 2.0
PLATE, DEVICE = "plate", "device"
KEEP_DAYS = 14.0  # photos saved with a session are kept two weeks after its last save
MANIFEST = "photos.json"
FORMAT = "quickalignment-session-photos"


@dataclass
class CachedPhoto:
    kind: str  # PLATE or DEVICE
    path: Path  # copy in the cache folder
    source: str  # original file
    plate: str | None = None  # plate key (plate photos)
    corners: list[tuple[float, float]] = field(default_factory=list)  # clicked points (plate photos)
    use_3d: bool = False
    two_corners: tuple[int, int] | None = None  # top view showing two neighbouring corners only (their indices)
    pairs: list = field(default_factory=list)  # photo at an angle: plate corners paired [(name, (u, v, w), (x, y))]
    h: np.ndarray | None = None  # plate -> photo homography of the sample-area plane (plate photos)
    camera: np.ndarray | None = None  # 3 x 4 camera matrix when registered in 3D (photo at an angle)

    @property
    def label(self) -> str:
        name = Path(self.source).name
        return f"{name} (registered)" if self.h is not None else name


class PhotoCache:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else Path(tempfile.gettempdir())
        self.folder: Path | None = None
        self.photos: list[CachedPhoto] = []

    def _folder(self) -> Path:
        if self.folder is None or not self.folder.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            remove_stale(self.root)
            self.folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=self.root))
        return self.folder

    def find(self, kind: str, source: str) -> CachedPhoto | None:
        source = str(Path(source).resolve())
        return next((p for p in self.photos if p.kind == kind and p.source == source), None)

    def add(self, kind: str, source: str, copy_from: str | Path | None = None) -> CachedPhoto | None:
        """Keep a copy of the photo file (once per file and kind); returns its entry (None if it cannot be copied:
        the photo is then simply not remembered). `copy_from`: the file to copy if not `source` itself (a photo
        saved with a session: `source` is the original file, which may be gone)."""
        source = str(Path(source).resolve())
        found = self.find(kind, source)
        if found is not None:
            self.photos.remove(found)
            self.photos.insert(0, found)  # newest first
            return found
        try:
            folder = self._folder()
            target = folder / f"{len(self.photos) + 1:03d}_{Path(source).name}"
            shutil.copy2(copy_from or source, target)
        except OSError:
            return None
        entry = CachedPhoto(kind, target, source)
        self.photos.insert(0, entry)
        return entry

    def remember_registration(self, source: str, plate: str | None, corners, use_3d: bool,
                              h: np.ndarray | None, two_corners: tuple[int, int] | None = None,
                              pairs=(), camera: np.ndarray | None = None) -> CachedPhoto | None:
        """A plate photo and the points clicked on it (with the registration they give). Two-corner mode: the two
        corners, then the point of each side edge (None: that edge is not on the photo)."""
        entry = self.add(PLATE, source)
        if entry is not None:
            entry.plate, entry.use_3d = plate, bool(use_3d)
            entry.corners = [None if c is None else tuple(map(float, c)) for c in corners]
            entry.two_corners = None if two_corners is None else tuple(two_corners)
            entry.pairs = [(str(n), tuple(map(float, xyz)), tuple(map(float, px))) for n, xyz, px in pairs]
            entry.h = None if h is None else np.array(h, float)
            entry.camera = None if camera is None else np.array(camera, float)
        return entry

    def of_kind(self, kind: str, plate: str | None = None, registered: bool = False) -> list[CachedPhoto]:
        return [p for p in self.photos if p.kind == kind and p.path.exists()
                and (plate is None or p.plate in (None, plate) or kind != PLATE)
                and (not registered or p.h is not None)]

    def save_photos(self, session_path: str | Path, plate: str | None = None) -> list[SessionPhoto]:
        """Keep the photos of this run (plate photos of `plate` with their points, device photos) in the folder
        `<session name>_photos` next to the session file (core.session.store_photos), marked for deletion KEEP_DAYS
        after this save. Returns their entries, for the session file ([] if there is no photo to keep: a folder saved
        earlier is then left as it is). Raises OSError if it cannot be written."""
        keep = set(map(id, self.of_kind(PLATE, plate) + self.of_kind(DEVICE)))
        photos = [p for p in self.photos if id(p) in keep]  # newest first, as in the cache
        session_path = Path(session_path)
        remove_old_photo_folders(session_path.parent)
        entries = store_photos(session_path, [(c.path, SessionPhoto(
            c.kind, "", source=c.source, plate=c.plate, h=None if c.h is None else np.array(c.h, float),
            camera=None if c.camera is None else np.array(c.camera, float),
            corners=list(c.corners), use_3d=c.use_3d, two_corners=c.two_corners, pairs=list(c.pairs)))
            for c in photos])
        if entries:
            # the mark of QuickAlignment's windows: this folder is deleted KEEP_DAYS after its last save (folders
            # saved by the agent API, e.g. the Beamtime Assistant, have no mark and are kept)
            manifest = {"format": FORMAT, "version": 2, "saved": time.time(), "session": session_path.name,
                        "keep_days": KEEP_DAYS, "photos": [e.to_dict() for e in entries]}
            (photo_folder(session_path) / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return entries

    def restore_photos(self, session_path: str | Path, session: Session | None = None) -> int:
        """Bring back the photos saved with a session among the recent photos, with their points: those the session
        file lists (its "photos", checked by sha256), else those of the folder's own list (sessions saved before the
        list went into the file). A marked folder older than KEEP_DAYS is deleted instead. Returns the number of
        photos brought back."""
        session_path = Path(session_path)
        remove_old_photo_folders(session_path.parent)
        if session is not None and session.photos:
            usable = session.usable_photos(session_path)
        else:
            manifest = read_manifest(photo_folder(session_path))
            usable = []
            for d in (manifest or {}).get("photos", []):
                try:
                    e = SessionPhoto.from_dict({**d, "file": f"{photo_folder(session_path).name}/{d['file']}"}
                                               if "/" not in str(d.get("file", "")) else d)
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if e.path(session_path).is_file():
                    usable.append((e, e.path(session_path)))
        n = 0
        for e, file in reversed(usable):  # oldest first: the cache keeps the newest first
            source = e.source or str(file)
            if self.find(e.kind, source) is not None:  # already in this run (same original file)
                continue
            entry = self.add(e.kind, source, copy_from=file)
            if entry is None:
                continue
            if e.kind == PLATE:
                entry.plate, entry.use_3d = e.plate, e.use_3d
                entry.corners = list(e.corners)
                entry.two_corners = e.two_corners
                entry.pairs = list(e.pairs)
                entry.h = None if e.h is None else np.array(e.h, float)
                entry.camera = None if e.camera is None else np.array(e.camera, float)
            n += 1
        return n

    def clear(self) -> None:
        """Delete the folder and forget the photos (at exit)."""
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
        self.folder, self.photos = None, []


def remove_stale(root: Path, days: float = STALE_DAYS) -> None:
    """Cache folders left by runs that did not exit normally (older than `days`)."""
    limit = time.time() - days * 86400
    try:
        for d in root.glob(PREFIX + "*"):
            try:
                if d.is_dir() and d.stat().st_mtime < limit:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue
    except OSError:
        pass


def read_manifest(folder: Path) -> dict | None:
    """The list of a photo folder saved with a session; None if it is not one (or cannot be read)."""
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return None
    return data


def _saved_time(folder: Path, manifest: dict) -> float:
    try:
        t = float(manifest.get("saved"))
        if math.isfinite(t):
            return t
    except (TypeError, ValueError):
        pass
    return (folder / MANIFEST).stat().st_mtime


def remove_old_photo_folders(directory: str | Path, days: float = KEEP_DAYS) -> list[Path]:
    """Delete the photo folders saved with sessions in `directory` whose last save is older than `days` (only
    folders with their list of photos: nothing else is touched). Returns the folders deleted."""
    limit, removed = time.time() - days * 86400, []
    try:
        candidates = list(Path(directory).glob("*" + PHOTOS_SUFFIX))
    except OSError:
        return removed
    for d in candidates:
        try:
            manifest = read_manifest(d) if d.is_dir() else None
            if manifest is not None and _saved_time(d, manifest) < limit:
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d)
        except OSError:
            continue
    return removed


_cache: PhotoCache | None = None


def photo_cache() -> PhotoCache:
    """The cache of this run (deleted at exit)."""
    global _cache
    if _cache is None:
        _cache = PhotoCache()
        atexit.register(_cache.clear)
    return _cache
