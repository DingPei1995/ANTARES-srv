"""Backend "manual": a PC that reaches neither Tango nor the data acquisition (test version).

* Positions come from the files: the experiment info (motors) of the measurements in the data folder. The
  assistant keeps them in memory (`ManualBackend`) and updates them when the person says a move is done.
* A move is an instruction: the proposal lists every position to set by hand (COOX / Python Control on the
  beamline PC); the person sets them, then presses **Done** in the agent window. Nothing is sent.
* A scan is an instruction too: the proposal says what to measure; the person measures on the beamline PC and
  presses **Done**. This PC then looks ONCE in the (network) data folder for the new file of that kind. If it is
  not there (yet), nothing waits: the agent asks the person whether the new data are in the folder, and looks again
  (step check_new_data) only after "yes". The file found is read and judged.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import os

KIND_OF_SCAN = {"spem": "spem", "focus": "focus", "map_cut": "map"}


class ManualBackend:
    """A Tango backend (the interface of Python Control's backends) holding the positions in memory."""
    name = "manual"
    host = "by hand (no Tango)"
    host_source = "manual"
    writes_allowed = None

    def __init__(self, config: 'dict'):
        self.keys = {}
        for axis, spec in config["motors"]["axes"].items():
            self.keys[(spec["device"].lower(), spec["attribute"].lower())] = axis
        pe = config.get("photon_energy") or {}
        if pe.get("device"):
            self.keys[(pe["device"].lower(), pe["attribute"].lower())] = "hv"
        self.values: 'dict' = {}                       # axis name (or "hv") -> value
        self.source = "nothing read yet"

    def _key(self, device, attribute):
        return self.keys.get((str(device).lower(), str(attribute).lower()))

    def read_state(self, device):
        return "ON", "[manual] moved by hand"

    def read_attribute(self, device, attribute):
        key = self._key(device, attribute)
        value = self.values.get(key) if key else None
        return {"value": value, "quality": "VALID" if value is not None else "INVALID", "unit": "",
                "format": "%.4f", "label": attribute, "writable": True, "w_value": value}

    def write_attribute(self, device, attribute, value):
        key = self._key(device, attribute)
        if key is None:
            raise RuntimeError(f"Manual mode: {device}/{attribute} is not an axis of the stage or the optic.")
        self.values[key] = float(value)              # the person set it by hand (they pressed Done)

    def command(self, device, name, argument=None):
        return None                                  # nothing to send: the person stops by hand

    def list_attributes(self, device):
        return ["State", "Status"] + [a for (d, a) in self.keys if d == str(device).lower()]

    def list_commands(self, device):
        return [("State", "DevVoid"), ("Status", "DevVoid"), ("Stop", "DevVoid")]

    def read_property(self, device, name):
        return ""

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0

    def open_connections(self):
        return 0


def snapshot(data) -> 'dict':
    """The files of the data folder now, with their times: what is NOT new (no clock is compared: a network share
    has its own clock)."""
    out = {}
    for path in data.files(fresh=True):
        try:
            out[path] = os.path.getmtime(path)
        except OSError:
            pass
    return out


def find_new_file(data, kind: 'str | None', known: 'dict') -> 'dict':
    """ONE look at the data folder (no waiting): the newest measurement of `kind` that is not in `known` (a
    snapshot taken when the scan was proposed) or changed since, and reads as complete.
    {"state": "finished", "result_file", "dataset"} or {"state": "no_new_data"}."""
    for path in data.files(fresh=True):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if path in known and known[path] == mtime:
            continue
        guess = data.guess_kind(path)
        if kind and guess is not None and guess != kind:
            continue
        try:
            d = data.read(path)
        except Exception:                                # noqa: BLE001 (still being written, or not a measurement)
            continue
        if kind and d.kind != kind and not (kind == "map" and d.kind == "cut"):
            continue
        if getattr(d, "complete", True) is False:
            continue
        return {"state": "finished", "message": f"new file {os.path.basename(path)}", "result_file": path,
                "dataset": d}
    return {"state": "no_new_data", "result_file": None,
            "message": f"no new complete {kind or 'measurement'} file in {data.path} yet"}
