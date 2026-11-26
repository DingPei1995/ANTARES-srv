"""The journal: every action, judgment, approval and message of a session, one JSON object per line.

<data_folder>/assistant_journal/<date>_<time>.jsonl. Figures of the judgments go to
<data_folder>/assistant_figures/. Numbers are written by json ("." always).
"""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import os
import threading
import time


def _plain(value):
    try:
        import numpy as np
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, np.ndarray):
            return value.tolist()
    except ImportError:                                    # pragma: no cover
        pass
    return str(value)


class Journal:
    def __init__(self, data_folder: 'str'):
        self.folder = os.path.join(data_folder, "assistant_journal")
        self.figures = os.path.join(data_folder, "assistant_figures")
        os.makedirs(self.folder, exist_ok=True)
        os.makedirs(self.figures, exist_ok=True)
        self.path = os.path.join(self.folder, time.strftime("%Y%m%d_%H%M%S") + ".jsonl")
        self._lock = threading.Lock()
        self.entries: 'list[dict]' = []
        self.listeners = []

    def add(self, entry_type: 'str', **data) -> 'dict':
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "type": entry_type, **data}
        with self._lock:
            self.entries.append(entry)
            try:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, default=_plain) + "\n")
            except OSError:
                pass
        for callback in list(self.listeners):
            try:
                callback(entry)
            except Exception:                              # noqa: BLE001 (a window closing must not stop the loop)
                pass
        return entry

    def figure_path(self, name: 'str') -> 'str':
        return os.path.join(self.figures, time.strftime("%Y%m%d_%H%M%S_") + name + ".png")

    def recent(self, n: 'int' = 12, kinds=None) -> 'list[dict]':
        with self._lock:
            rows = [e for e in self.entries if kinds is None or e["type"] in kinds]
        return rows[-n:]
