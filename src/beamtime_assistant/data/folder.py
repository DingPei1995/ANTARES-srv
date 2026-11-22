"""The data folder: where the judgments look for measurements.

The folder is set in configs/assistant.json ("data_folder") or in the window. Files in it and in its
sub-folders (one level: the assistant's own scans go to <data_folder>/assistant_scans) are listed newest first.
"""
from __future__ import annotations

import json
import os
import time

from . import dataset as ds

PATTERNS = (".json", ".nxs", ".h5", ".hdf5", ".nx5")
SCAN_KIND = {"spem": "spem", "focus": "focus", "map_cut": "map"}   # result "scan" -> dataset kind


class DataFolder:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)

    @property
    def own_scans(self) -> str:
        return os.path.join(self.path, "assistant_scans")

    def set(self, path: str) -> None:
        if not os.path.isdir(path):
            raise ValueError(f"No folder {path}")
        self.path = os.path.abspath(path)

    def files(self) -> list[str]:
        out = []
        if not os.path.isdir(self.path):
            return out
        for root in [self.path] + [os.path.join(self.path, d) for d in sorted(os.listdir(self.path))
                                   if os.path.isdir(os.path.join(self.path, d))]:
            for name in os.listdir(root):
                full = os.path.join(root, name)
                if os.path.isfile(full) and name.lower().endswith(PATTERNS) and not name.startswith("."):
                    out.append(full)
        out.sort(key=os.path.getmtime, reverse=True)
        return out

    @staticmethod
    def guess_kind(path: str) -> str | None:
        """Kind of a file without reading its data (result files: their "scan"; NeXus: None = unknown)."""
        if path.lower().endswith(".json"):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    head = json.load(fh)
                return SCAN_KIND.get(head.get("scan"))
            except (OSError, ValueError):
                return None
        return None

    def listing(self, limit: int = 20) -> list[dict]:
        rows = []
        for path in self.files():
            kind = self.guess_kind(path)
            if kind is None and path.lower().endswith(".json"):
                continue                                   # a json that is not a measurement (session, settings)
            if len(rows) >= limit:
                break
            rows.append({"file": os.path.relpath(path, self.path), "kind": kind or "nxs",
                         "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))})
        return rows

    def resolve(self, name: str) -> str:
        if os.path.isabs(name) and os.path.exists(name):
            return name
        for candidate in (os.path.join(self.path, name), os.path.join(self.own_scans, name)):
            if os.path.exists(candidate):
                return candidate
        matches = [p for p in self.files() if os.path.basename(p) == name]
        if matches:
            return matches[0]
        raise ValueError(f"No file {name!r} in {self.path}")

    def latest(self, kind: str, name: str | None = None) -> ds.Dataset:
        """The named file, or the newest file of this kind ("spem", "focus", "map")."""
        if name:
            d = ds.read(self.resolve(name))
            if kind and d.kind != kind and not (kind == "map" and d.kind == "cut"):
                raise ValueError(f"{d.name} is a {d.kind}, not a {kind}")
            return d
        errors = []
        for path in self.files():
            guess = self.guess_kind(path)
            if guess is not None and guess != kind:
                continue
            try:
                d = ds.read(path)
            except Exception as exc:                     # noqa: BLE001  (an unreadable file is skipped, said)
                errors.append(f"{os.path.basename(path)}: {exc}")
                continue
            if d.kind == kind:
                return d
        raise ValueError(f"No {kind} measurement in {self.path}" + (f" (unreadable: {errors[:3]})" if errors else ""))
