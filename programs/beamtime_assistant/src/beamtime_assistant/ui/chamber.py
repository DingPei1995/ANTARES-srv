"""Motor positions: ANTARES Python Control's Main Chamber Positions panel (renamed), beside ARPES viewer.

Python Control's own panel (programs/python_control, imported where it is), opened in this process on a gateway that
is forced read only. The values come from one of two sources (configs/assistant.json, "python_control":
{"positions_from": ...}, or `--motors file|tango`):

* "file" (default): the experiment info of the file shown in ARPES viewer (`FileInfoBackend`): the stage, the
  piezo, the optic and the photon energy recorded with it;
* "tango": the beamline itself, read through PyTango with Python Control's own backend (needs pytango and
  TANGO_HOST, or "tango.tango_host"). Reading only: the gateway is read only whatever the other settings say, so no
  write or command can leave this window.

Two buttons beside the title open Python Control's Undulator and
Beamline optics panels (read from the same source).

`PositionsWindow` answers the Beamtime Assistant's buttons of ARPES viewer's windows (viewer_side.py, through
workbench_link.py): the cursor of a SPEM window, a line drawn with Plot tools on a map, or a map's cursor -> the next
positions (stage/navigate.py). In the main panel its answers are shown in Targets & positions (ui/targets.py), not
in a window of its own; they are NOT written into the panel's set-point fields (since 2026-12-03: the motors move only
by Go to position… of Targets & positions, after the safety checks and a confirmation).
"""
from __future__ import annotations

import json
import os
import sys

from ._qt import QtCore, QtGui, QtWidgets, Signal
from ..data import dataset as dataset_module
from .assistant_prompt import prompt
from ..stage import navigate as nav
from .. import settings as settings_module

TITLE = "Motor positions"
AXIS_KEYS = {"S-T": "st", "S-Z": "sz", "S-N": "sn", "S-Rn": "srn", "S-Rz": "srz", "PI X": "pix", "PI Y": "piy",
             "CAP S": "cps", "ZP S": "zps"}


class FileInfoBackend:
    """A Python Control backend that reads the experiment info of one file (and never acts)."""
    name = "experiment info"
    host = "file"
    host_source = "file"
    writes_allowed = None

    def __init__(self, acquisition: dict, optic_axis: str):
        self.map = {}
        for axis, spec in acquisition["motors"]["axes"].items():
            key = AXIS_KEYS.get(axis)
            if key:
                self.map[(spec["device"].lower(), spec["attribute"].lower())] = key
        pe = acquisition.get("photon_energy") or {}
        if pe.get("device"):
            self.map[(pe["device"].lower(), pe["attribute"].lower())] = "hv"
        self.optic_key = "cps" if optic_axis == "CAP S" else "zps"
        self.values: dict = {}
        self.source = "no file yet"
        self.host = "experiment info of the file in ARPES viewer"

    def show(self, motors: dict, source: str) -> None:
        values = dict(motors)
        if "optic" in values:
            values.setdefault(self.optic_key, values["optic"])
        self.values, self.source = values, source
        self.host = "experiment info of " + os.path.basename(source)

    def _devices(self):
        return {d for (d, _a) in self.map}

    def read_state(self, device):
        d = str(device).lower()
        known = [k for (dev, _a), k in self.map.items() if dev == d and k in self.values]
        if known:
            return "ON", "[experiment info] %s" % self.source
        return "UNKNOWN", "not in the experiment info of %s" % self.source

    def read_attribute(self, device, attribute):
        key = self.map.get((str(device).lower(), str(attribute).lower()))
        value = self.values.get(key) if key else None
        return {"value": value, "quality": "VALID" if value is not None else "INVALID", "unit": "",
                "format": "%.4f", "label": attribute, "writable": True, "w_value": None}

    def list_attributes(self, device):
        return ["State", "Status"] + [a for (d, a) in self.map if d == str(device).lower()]

    def list_commands(self, device):
        return [("State", "DevVoid"), ("Status", "DevVoid")]

    def read_property(self, device, name):
        return ""

    def command(self, device, name, argument=None):
        raise RuntimeError("Display only: nothing is sent to the beamline.")

    def write_attribute(self, device, attribute, value):
        raise RuntimeError("Display only: nothing is sent to the beamline.")

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0

    def open_connections(self):
        return 0


def positions_source(settings: dict) -> str:
    """Where Motor positions reads: "file" (experiment info of the file in ARPES viewer) or "tango"."""
    source = str((settings.get("python_control") or {}).get("positions_from") or "file").lower()
    if source not in ("file", "tango"):
        raise ValueError(f"python_control.positions_from must be 'file' or 'tango', not {source!r}")
    return source


def control_path(settings: dict) -> str:
    """Python Control's own folder (programs/python_control; no copy inside the assistant)."""
    from .. import python_control
    return python_control.path(settings)


def styled(ctx):
    """Python Control's look (its style sheet, which its own programs set for the whole application) on every
    window opened from `ctx`, and only on those: the other windows of the assistant keep theirs."""
    from widgets import style
    opened = ctx.open_window

    def open_window(*args, **kwargs):
        window = opened(*args, **kwargs)
        if window is not None and not window.styleSheet():
            window.setStyleSheet(style.SHEET)
        return window
    ctx.open_window = open_window
    return ctx


class Chamber:
    """Python Control's context on the file backend or on Tango (read only), and its Motor positions window."""

    def __init__(self, assistant):
        self.a = assistant
        path = control_path(assistant.settings)
        if path not in sys.path:
            sys.path.append(path)                       # Python Control's own top-level modules (config, ui ...)
        from tango_access import gateway as gw_module
        from tango_access.gateway import Gateway
        from tango_access.interlock import Interlock
        from tango_access.poller import Poller
        from config import layout as layout_config
        from config import settings as pc_settings
        from ui.app import AppContext, _load_data
        gw_module.ROOT = assistant.settings["data_folder"]      # its logs/ go to the data folder
        settings = pc_settings.DEFAULTS.copy()
        with open(os.path.join(path, "config", "settings.json"), "r", encoding="utf-8") as fh:
            settings.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
        settings.update(read_only=True, allow_unlock_in_ui=False, agent_control_enabled=False, api_enabled=False)
        with open(os.path.join(path, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
            acquisition = json.load(fh)
        self.map = {}                                    # (device, attribute) -> axis key, from acquisition.json
        for axis, spec in acquisition["motors"]["axes"].items():
            if AXIS_KEYS.get(axis):
                self.map[(spec["device"].lower(), spec["attribute"].lower())] = AXIS_KEYS[axis]
        pe = acquisition.get("photon_energy") or {}
        if pe.get("device"):
            self.map[(pe["device"].lower(), pe["attribute"].lower())] = "hv"
        self.optic_key = "cps" if assistant.beamline.optic_axis == "CAP S" else "zps"
        self.note = ""                                   # why Tango could not be used, if so
        self.source = positions_source(assistant.settings)
        self.backend = None
        if self.source == "tango":
            try:
                from tango_access.backend_tango import TangoBackend
                t = assistant.settings["tango"]
                self.backend = TangoBackend(t.get("tango_host") or None, int(t.get("timeout_ms", 3000)))
            except Exception as exc:                     # noqa: BLE001 (no pytango, no TANGO_HOST ...)
                self.note = f"Motor positions: Tango not available ({exc}); showing the experiment info of the file."
                self.source = "file"
        if self.backend is None:
            self.backend = FileInfoBackend(acquisition, assistant.beamline.optic_axis)
        gateway = Gateway(self.backend, read_only=True, allow_unlock=False)
        gateway.interlock = Interlock(layout_config.load_layout_file().get("exclusive", {}),
                                      state_file=str(settings_module.CONFIGS / "state.json"))
        gateway.add_rule(gateway.interlock.blocked_reason)
        poller = Poller(gateway, 1.0, 4, 5.0, 60.0)
        self.ctx = styled(AppContext(settings, _load_data(), gateway, poller, None))
        self.window = None

    def open(self):
        self.window = self.ctx.open_panel("chamber", None, standalone=True)
        self.window.setWindowTitle(TITLE)                       # Python Control's Main Chamber Positions, renamed
        title = self.window.header.row.itemAt(0).widget()
        if isinstance(title, QtWidgets.QLabel):
            title.setText(TITLE)
        for text, panel in (("Undulator", "source"), ("Beamline optics", "optics")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(f"Python Control's {text} panel (read from the same source)")
            b.clicked.connect(lambda _=False, p=panel: self.ctx.open_panel(p, self.window))
            self.window.header.add_beside_title(b)
        return self.window

    def show(self):
        """Motor positions, raised if open, else opened again."""
        w = self.ctx.windows.get("panel:chamber")
        if w is None:
            return self.open()
        w.showNormal() if w.isMinimized() else w.show()
        w.raise_()
        w.activateWindow()
        return w

    def ensure_open(self):
        """Motor positions open (not raised if it is): the next positions are written into its fields."""
        if self.ctx.windows.get("panel:chamber") is None:
            self.open()

    def close_all(self):
        """Close Motor positions and every panel opened from it, and stop the readings."""
        for w in list(self.ctx.windows.values()):
            try:
                w.force_close = True
                w.close()
            except RuntimeError:                             # already deleted
                pass
        self.window = None
        self.ctx.poller.stop()

    def set_optic(self, axis: str):
        """The optic in use (Current optics): its axis (CAP S or ZP S) is the one shown as the optic."""
        self.optic_key = "cps" if axis == "CAP S" else "zps"
        if self.source == "file":
            self.backend.optic_key = self.optic_key

    def current(self) -> dict:
        """The positions now: the values of the file shown (file source), or read from Tango (read only)."""
        if self.source == "file":
            return dict(self.backend.values)
        out = {}
        by_key = {v: k for k, v in self.map.items()}
        for key in ("st", "sz", "sn", "srn", "srz", "pix", "piy", "hv", self.optic_key):
            dev_attr = by_key.get(key)
            if dev_attr is None:
                continue
            try:
                value = self.backend.read_attribute(*dev_attr)["value"]
            except Exception:                            # noqa: BLE001
                value = None
            if value is not None:
                out["optic" if key == self.optic_key else key] = float(value)
        return out

    def show_file(self, motors: dict, source: str):
        if self.source == "file":                       # with Tango the panel shows the beamline, not the file
            self.backend.show(motors, source)

    def fill_setpoints(self, target: dict) -> list[str]:
        """Write positions into the panel's set-point fields (highlighted); returns what was filled."""
        from widgets.controls import SetEntry
        by_key = {v: k for k, v in self.map.items()}
        filled = []
        windows = [w for w in self.ctx.windows.values() if w is not None]
        for key, value in target.items():
            k = self.optic_key if key == "optic" else key
            dev_attr = by_key.get(k)
            if dev_attr is None or value is None:
                continue
            for w in windows:
                for entry in w.findChildren(SetEntry):
                    if (entry.field.device.lower(), entry.field.attribute.lower()) == dev_attr:
                        entry.edit.setText(f"{float(value):.4f}")
                        entry.edit.setStyleSheet("background: #fff3b0;")
                        entry.edit.setToolTip("Next position from the ANTARES dock (Set is refused while read only)")
                        filled.append(f"{key} {float(value):.4f}")
        return filled


class _Bus(QtCore.QObject):
    waiting = Signal()                                     # a proposal or a question waits for the person
    by_hand = Signal(object)                               # manual mode: a move to make by hand


class PositionsWindow(QtWidgets.QWidget):
    """The answers to ARPES viewer's buttons (and the agent's requests): the target, its first position, the next
    positions. A window of its own only without the main panel; there `on_reveal` shows them in Targets &
    positions."""

    def __init__(self, assistant, chamber: Chamber, link):
        super().__init__()
        self.setWindowTitle("Beamtime Assistant — targets and next positions")
        self.a, self.chamber, self.link = assistant, chamber, link
        self.last = None
        self.on_viewer_closed = None                        # called when ARPES viewer was closed (main panel)
        self.on_reveal = None       # shows the answer (main panel: in Targets & positions, QuickAlignment's window)
        self.fresh = False          # positions computed since the answer was last shown
        self._closed = False
        from .agent_service import AgentService
        self.agent = AgentService(assistant)                # the AI app's tools, through the MCP server
        self._approvals = None
        self._bus = _Bus()
        self._bus.waiting.connect(self.show_approvals)
        self._bus.by_hand.connect(self.show_by_hand)
        assistant.proposals.listeners.append(lambda p: self._bus.waiting.emit())
        if assistant.beamline.manual:                       # the positions to set by hand, shown here
            assistant.proposals.listeners.append(
                lambda p: getattr(p, "status", "") == "pending" and self._bus.by_hand.emit(p))
        assistant.listeners.append(lambda kind, payload: kind == "question" and self._bus.waiting.emit())
        self.status = QtWidgets.QLabel("ARPES viewer: starting …")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #555;")
        self.target = QtWidgets.QComboBox()
        self.target.addItems(assistant.stage.target_names())
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, False)    # the main panel ends the program
        self.target.currentTextChanged.connect(lambda _t: self.target_changed())
        b_first = QtWidgets.QPushButton("First position…")
        b_first.setToolTip("SN and the optic first, then ST / SZ (piezo centred), then a PIX × PIY SPEM: SN from H "
                           "if the heights are accurate (as answered at Samples and devices done), else the SN set "
                           "by eye")
        b_first.clicked.connect(lambda: self.first_position())
        self.about = QtWidgets.QLabel()
        self.about.setWordWrap(True)
        hint = QtWidgets.QLabel(
            "<b>Next:</b> measure, look at the file in ARPES viewer, and ask from its windows: "
            "<b>Cursor → Targets & positions</b> (SPEM window), <b>Line → SRn</b> (a line drawn with Plot tools on a map), "
            "<b>Cursor → lens axis</b> (map). The positions appear here and in Targets & positions, not in the set-point fields of Main "
            "Chamber Positions. The agent: ARPES viewer's <b>AI assistant…</b>.")
        hint.setWordWrap(True)
        hint.setStyleSheet("background: #eef3fa; padding: 6px; border-radius: 4px;")
        self.result = QtWidgets.QTextBrowser()
        box = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("<b>Target</b>"))
        row.addWidget(self.target, 1)
        row.addWidget(b_first)
        box.addLayout(row)
        box.addWidget(self.about)
        box.addWidget(hint)
        box.addWidget(self.result, 1)
        box.addWidget(self.status)
        self.resize(560, 820)
        self.show_target()

    def reveal(self):
        """The answer to the front: in Targets & positions (QuickAlignment's window: the positions into Stage &
        Optics, the answer in its strip "From ARPES viewer") when the main panel shows it there, else in this
        window of its own. Returns the window shown."""
        if self.on_reveal is not None:
            return self.on_reveal()
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()
        return self

    def show_target(self):
        name = self.target.currentText()
        if not name:
            self.about.setText("No target: mark the samples in the Samples tab.")
            return
        sample = self.a.stage.sample_of(name)
        exact = getattr(self.a, "heights_exact", None)
        if sample.sn_checked is not None and not exact:
            sn = f"SN from Set SN by eye ({sample.sn_checked:.3f} mm)"
        elif exact:
            sn = "SN from H (heights accurate)"
        else:
            sn = "SN by eye: asked at First position…"
        self.about.setText(f"{sample.name}: H = {sample.height:.3f} mm; {sn}.")

    def clear_answer(self, why: str = ""):
        """The computed positions belong to another target or sample configuration: forget them (they are neither
        shown in Targets & positions any more nor taken from `last`)."""
        self.last, self.fresh = None, False
        self.result.clear()
        if why:
            self.status.setText(why)

    def target_changed(self):
        name = self.target.currentText()
        last = self.last or {}
        if last.get("target") and last.get("target") != name:   # the start plan of the previous target
            self.clear_answer(f"Target {name}: the positions of {last['target']} are dropped; press First position… "
                              "again.")
        self.show_target()

    def refresh_targets(self, new_configuration: bool = False):
        """The targets of the plate as marked in Samples & devices. A new sample configuration: the answers
        computed for the old one are dropped."""
        if new_configuration:
            self.clear_answer("New sample configuration: the earlier positions are dropped.")
        current = self.target.currentText()
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItems(self.a.stage.target_names())
        if current:
            self.target.setCurrentText(current)
        self.target.blockSignals(False)
        self.show_target()

    def shutdown(self):
        """The main panel closes: this window, the agent's window and the link with ARPES viewer end."""
        self._closed = True
        if self._approvals is not None:
            self._approvals.close()
            self._approvals = None
        self.close()
        self.deleteLater()

    # ------------------------------------------------------------------ ARPES viewer's requests (workbench_link)
    def handle(self, request: dict) -> dict:
        """A button of ARPES viewer (viewer_side.py): the next positions, the agent, a window shown, the status."""
        action = request.get("action")
        if action == "status":
            return self.status_reply()
        if action == "prompt":
            return {"prompt": prompt(self.a, request.get("options"))}
        if action == "tool_list":                     # the MCP server (agent/server.py, started by the AI app)
            from ..agent.workflow import INSTRUCTIONS
            return {"tools": self.agent.specs(), "instructions": INSTRUCTIONS}
        if action == "tool":
            from .workbench_link import Slow
            name, args = request.get("name"), request.get("arguments") or {}
            return Slow(lambda: self.agent.call(name, args))
        if action == "steps":                         # ARPES viewer's AI assistant: the agent's steps
            return self.agent.since(int(request.get("since") or 0))
        if action == "pause":
            self.agent.paused = bool(request.get("paused"))
            self.a.journal.add("agent_paused" if self.agent.paused else "agent_resumed")
            return {"summary": "Agent paused: its moves wait." if self.agent.paused else "Agent resumed."}
        if action == "log":
            self.agent.log = bool(request.get("on"))
            return {"summary": f"Experiment log {'on' if self.agent.log else 'off'}: {self.agent.log_path()}"}
        if action == "stop":
            return {"summary": "STOP sent.", "stop": self.a.stop()}
        if action == "viewer_closed":               # ARPES viewer was closed: the other windows stay open
            self.a.journal.add("viewer_closed")
            if self.on_viewer_closed is not None:
                self.on_viewer_closed()
            return {"summary": "ARPES viewer closed; the main panel stays open."}
        if action == "show":
            which = request.get("window")
            if which not in ("chamber", "positions"):
                raise ValueError(f"no window {which!r}")
            if which == "chamber":
                w = self.chamber.show()
            else:
                w = self.reveal()
            return {"summary": f"{w.windowTitle()} shown."}
        if action in ("goto", "direction", "axis"):
            return self.compute(action, request)
        raise ValueError(f"unknown request {action!r}")

    def status_reply(self) -> dict:
        from .assistant_prompt import OPTIONS, SETTINGS_FILE, write_settings_file
        last = None
        if self.last:
            last = f"{self.last.get('from', '')} {os.path.basename(str(self.last.get('file') or self.last.get('target') or ''))}"
        return {"backend": self.a.settings["backend"], "data_folder": self.a.data.path, "last": last,
                "mcp_file": write_settings_file() or SETTINGS_FILE,
                "options": [{"key": k, "label": label, "on": on} for k, label, on, _t in OPTIONS],
                "prompt": prompt(self.a)}

    def compute(self, what: str, request: dict) -> dict:
        """The next positions from a SPEM's cursor (goto), a line drawn on a map (direction) or a map's cursor
        (axis), computed from the file's data; shown in Targets & positions (nothing is moved)."""
        from .results import result_html
        path = request.get("path")
        if not path or not os.path.exists(path):
            raise ValueError("This window's data have no file (a computed dataset?): open the measured file.")
        d = dataset_module.read(path)
        self.last_file_motors = dict(d.motors or {})        # where it was measured (Rotate sample's start)
        self.chamber.show_file(d.motors, path)
        stage = self.a.stage
        if what == "goto":
            r = nav.spem_goto(stage, d, float(request["x"]), float(request["y"]))
        elif what == "direction":
            r = nav.map_direction(stage, d, tuple(request["p1"]), tuple(request["p2"]),
                                  across=bool(request.get("across")))
        else:
            r = nav.map_point_to_centre(stage, d, *map(float, request["cursor"]))
        self.last = r
        # into Targets & positions only (owner, 2026-12-03): no longer into the set-point fields of Motor positions,
        # from where one Set moved the motor without the safety checks; Go to position… there moves them
        html = result_html(r)
        summary = (f"From {os.path.basename(path)}. Sent to Targets & positions; nothing moved (Go to position… "
                   "there moves the motors).")
        self.result.setHtml(f"<i>{summary}</i><br>" + html)
        self.status.setText(f"ARPES viewer asked: {r.get('from', what)} ({os.path.basename(path)})")
        self.fresh = True                                   # new positions: into Stage & Optics when shown
        self.reveal()
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "file", "target_positions")})
        return {"html": html, "summary": summary}

    def first_position(self, known=None, sn_by_eye=None):
        """The first positions of the target. SN from H if the heights are accurate (asked at Samples and devices
        done), else from the SN set by eye (Set SN by eye, or asked here)."""
        from .results import result_html
        name = self.target.currentText()
        if not name:
            return
        stage = self.a.stage
        sample = stage.sample_of(name)
        if known is None:
            known = getattr(self.a, "heights_exact", None)
        if known is None:
            answer = QtWidgets.QMessageBox.question(
                self, "Sample height", f"Is the height H = {sample.height:.3f} mm of {sample.name} known exactly "
                "(e.g. a wafer of known thickness)?\n\nYes: SN follows from H.\nNo: set SN by eye first.",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            known = answer == QtWidgets.QMessageBox.Yes
        if not known and sn_by_eye is None:
            sn_by_eye = sample.sn_checked
        if not known and sn_by_eye is None:
            value, ok = QtWidgets.QInputDialog.getDouble(
                self, "SN set by eye", "At SRn ref, SRz 0, move SN until the sample's top surface is on the camera "
                "reference line (the analyser focal plane). SN read there (mm):", 0.0, -12.0, 65.0, 4)
            if not ok:
                return
            sn_by_eye = value
        if known:
            sample.sn_checked = None
        pos = {k: v for k, v in self.chamber.current().items() if k in ("st", "sz", "sn", "srn", "srz", "pix",
                                                                           "piy", "optic", "hv")}
        if any(pos.get(k) is None for k in ("st", "sz", "sn", "srn", "srz")):
            m = stage.session._base_motors()
            pos.update(st=m.st, sz=m.sz, sn=m.sn, srn=m.srn, srz=m.srz, pix=m.pix, piy=m.piy)
        try:
            r = nav.start_plan(stage, name, pos, known, sn_by_eye)
        except Exception as exc:                                 # noqa: BLE001
            self.result.setHtml(f"<span style='color:#c00'>{exc}</span>")
            return
        r["from"] = "start plan"
        self.last = r
        self.chamber.ensure_open()
        self.chamber.fill_setpoints(r["target_positions"])
        self.result.setHtml("<i>Written into the set-point fields (highlighted).</i><br>" + result_html(r))
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "target", "target_positions",
                                                                              "sn_source")})

    def show_by_hand(self, p):
        """Manual mode: a move waits for the person. Its target positions here and in the set-point fields of Motor
        positions (highlighted), to be set by hand on the beamline PC."""
        if self._closed:
            return
        tp = (p.details or {}).get("target_positions")
        if not tp:
            return
        now = self.a.beamline.positions()
        rows = "".join(
            f"<tr><td>{k.upper()}</td><td align=right>{'' if now.get(k) is None else f'{now[k]:.4f}'}</td>"
            f"<td align=right><b>{v:.4f}</b></td><td align=right>"
            f"{'' if now.get(k) is None else f'{v - now[k]:+.4f}'}</td></tr>" for k, v in tp.items())
        self.chamber.ensure_open()
        self.chamber.fill_setpoints(tp)
        self.result.setHtml(f"<b>{p.id} {p.title}</b><br>Set by hand on the beamline PC, then press <b>Done</b> in "
                            "the agent window.<table cellpadding=3><tr><th>axis</th><th>now</th><th>set to</th>"
                            f"<th>change</th></tr>{rows}</table>")
        self.status.setText(f"{p.id}: positions to set by hand (also in Motor positions, highlighted)")
        self.last, self.fresh = {"target_positions": tp, "from": p.id}, True
        self.reveal()

    def show_approvals(self):
        """The agent's window (no model of its own): where its moves and questions wait for the person. It comes up
        by itself when something waits; only there can a move be approved."""
        if self._closed or not (self.a.proposals.pending() or self.a.pending_question()):
            return
        from .monitor import MonitorWindow
        if self._approvals is None:
            self._approvals = MonitorWindow(self.a)
        self._approvals.show()
        self._approvals.raise_()
        self._approvals.activateWindow()
