# -*- coding: utf-8 -*-
"""
Exclusive groups: among several options (HU60 / HU256), only the selected one
may receive commands and set-points from this program.

The groups are described in config/layout.json ("exclusive"). The selection is
kept in config/state.json, so it survives a restart and is shared by the
window, the HTTP API and the MCP server (the file is re-read when it changes).

The Gateway asks `blocked_reason(device)` before every command and write:
    - device of the selected option      -> allowed
    - device of another option           -> refused
    - nothing selected yet               -> every option is refused
Reading is never affected. Selecting sends nothing to the beamline.
"""
import fnmatch
import json
import os
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(ROOT, "config", "state.json")


class Interlock(object):
    def __init__(self, groups, state_file=STATE_FILE):
        self.groups = groups or {}
        self.state_file = state_file
        self._lock = threading.Lock()
        self._selection, self._mtime = {}, None
        self._listeners = []
        self._load()

    # ---- state file ------------------------------------------------------
    def _load(self):
        try:
            mtime = os.path.getmtime(self.state_file)
        except OSError:
            with self._lock:
                self._selection = {}
                self._mtime = None
            return
        if mtime == self._mtime:
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        with self._lock:
            self._selection = {k: v for k, v in (data.get("exclusive") or {}).items()
                               if k in self.groups and v in self.groups[k]["options"]}
            self._mtime = mtime

    def _save(self):
        import socket
        data = {}
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            pass
        data["exclusive"] = dict(self._selection)
        data["_comment"] = "Written by the program (selection of exclusive groups). See config/layout.json."
        data["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        tmp = "%s.%s.%d.tmp" % (self.state_file, socket.gethostname().split(".")[0], os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.replace(tmp, self.state_file)
        self._mtime = os.path.getmtime(self.state_file)

    # ---- questions -------------------------------------------------------
    def selected(self, group):
        self._load()
        with self._lock:
            return self._selection.get(group)

    def option_of(self, device):
        """(group, option) the device belongs to, or (None, None)."""
        d = str(device).lower()
        for gid, group in self.groups.items():
            for option, spec in group["options"].items():
                if any(fnmatch.fnmatch(d, p.lower()) for p in spec.get("devices", [])):
                    return gid, option
        return None, None

    def blocked_reason(self, device):
        """None when the device may be acted on, otherwise a sentence saying why not."""
        gid, option = self.option_of(device)
        if gid is None:
            return None
        chosen = self.selected(gid)
        title = self.groups[gid].get("title", gid)
        if chosen is None:
            return "%s: nothing selected yet. Select %s before acting on %s." % (
                title, " or ".join(self.groups[gid]["options"]), device)
        if chosen != option:
            return "%s is %s: %s belongs to %s and is locked." % (title, chosen, device, option)
        return None

    def describe(self):
        self._load()
        return [{"id": gid, "title": g.get("title", gid), "description": g.get("description", ""),
                 "options": {name: spec.get("devices", []) for name, spec in g["options"].items()},
                 "selected": self._selection.get(gid)} for gid, g in self.groups.items()]

    # ---- selection -------------------------------------------------------
    def select(self, group, option):
        if group not in self.groups:
            raise ValueError("Unknown exclusive group '%s'" % group)
        if option is not None and option not in self.groups[group]["options"]:
            raise ValueError("'%s' is not an option of %s (%s)" % (
                option, group, ", ".join(self.groups[group]["options"])))
        with self._lock:
            if option is None:
                self._selection.pop(group, None)
            else:
                self._selection[group] = option
            self._save()
        for callback in list(self._listeners):
            callback(group, option)

    def on_change(self, callback):
        self._listeners.append(callback)
