"""
arpes_viewer/app_state.py
=========================
Encapsulates the launcher's application state behind :class:`AppController`
while staying live-synchronised with :mod:`arpes_viewer.app`'s module-level
attributes for backwards compatibility with existing callers and tests.
"""
from __future__ import annotations

from typing import Any

STATE_FIELDS = (
    "win",
    "ui",
    "current_data",
    "current_info_rows",
    "loaded_items",
    "current_key",
    "viewer_windows",
    "data_ops_dialog",
    "process_dialog",
    "info_window",
    "exp_log_keep_recording",
    "default_colormap",
    "default_flip",
    "session",
)


class AppController:
    """Controller object owning the launcher's runtime state.

    When constructed with ``namespace=app.__dict__``, attribute reads and
    writes on the controller map directly onto the launcher's state slots so
    both controller-based code and legacy module-global code share one single
    source of truth.
    """

    def __init__(self, namespace: dict[str, Any] | None = None):
        object.__setattr__(self, "_ns", {} if namespace is None else namespace)

    def __getattr__(self, name: str) -> Any:
        if name in STATE_FIELDS:
            return self._ns.get(name)
        raise AttributeError(f"{type(self).__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in STATE_FIELDS:
            self._ns[name] = value
        else:
            object.__setattr__(self, name, value)

    def open_viewer_windows(self) -> list:
        """Return currently visible viewer windows."""
        windows = self.viewer_windows or []
        out = []
        for w in list(windows):
            try:
                if w is not None and w.isVisible():
                    out.append(w)
            except RuntimeError:
                pass
        return out

    def referenced_datasets(self) -> set[int]:
        """Object IDs of datasets currently held by open viewer windows."""
        ids = set()
        for w in self.open_viewer_windows():
            data = getattr(w, "data", None)
            if data is not None:
                ids.add(id(data))
        return ids

    def clear_unreferenced_current_data(self) -> bool:
        """Close and clear ``current_data`` if no open viewer references it."""
        cur = self.current_data
        if cur is None or id(cur) in self.referenced_datasets():
            return False
        close = getattr(cur, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
        self.current_data = None
        return True

    def snapshot(self) -> dict[str, Any]:
        """Return a shallow dictionary of all tracked controller state fields."""
        return {k: self._ns.get(k) for k in STATE_FIELDS}
