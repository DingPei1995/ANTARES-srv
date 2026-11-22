"""Main Chamber Positions of ANTARES Python Control, beside ARPES viewer.

Python Control's own panel (bundled in _apps/antares_control, unchanged), opened in this process on a gateway that
is forced read only. Until Python Control's writing is tested on the beamline the values do not come from Tango
but from the experiment info of the file shown in ARPES viewer (`FileInfoBackend`): the stage, the piezo, the
optic and the photon energy recorded with it. Two buttons beside the title open Python Control's Undulator and
Beamline optics panels (read from the same source).

The ANTARES dock of the window gives the first position of a target, and answers the Beamtime Assistant's buttons
of ARPES viewer's windows (viewer_side.py, through workbench_link.py): the red target of a SPEM window, a line
drawn with Plot tools on a map, or a map's cursor -> the next positions (stage/navigate.py); the agent's window and
the digital twin (ARPES viewer's AI assistant). The positions are written into the panel's set-point fields ("new
value"), ready for Set once writing is allowed; now Set is refused (read only).
"""
from __future__ import annotations

import json
import os
import sys
import threading

from ._qt import QtCore, QtGui, QtWidgets, Signal
from ..data import dataset as dataset_module
from ..stage import navigate as nav
from .. import settings as settings_module

APPS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_apps", "antares_control")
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


def control_path(settings: dict) -> str:
    return (settings.get("python_control") or {}).get("path") or APPS


class Chamber:
    """Python Control's context on the file backend, and its Main Chamber Positions window."""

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
        self.backend = FileInfoBackend(acquisition, assistant.beamline.optic_axis)
        gateway = Gateway(self.backend, read_only=True, allow_unlock=False)
        gateway.interlock = Interlock(layout_config.load_layout_file().get("exclusive", {}),
                                      state_file=str(settings_module.CONFIGS / "state.json"))
        gateway.add_rule(gateway.interlock.blocked_reason)
        poller = Poller(gateway, 1.0, 4, 5.0, 60.0)
        self.ctx = AppContext(settings, _load_data(), gateway, poller, None)
        self.window = None

    def open(self):
        self.window = self.ctx.open_panel("chamber", None, standalone=True)
        for text, panel in (("Undulator", "source"), ("Beamline optics", "optics")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(f"Python Control's {text} panel (read from the same source)")
            b.clicked.connect(lambda _=False, p=panel: self.ctx.open_panel(p, self.window))
            self.window.header.add_beside_title(b)
        return self.window

    def show_file(self, motors: dict, source: str):
        self.backend.show(motors, source)

    def fill_setpoints(self, target: dict) -> list[str]:
        """Write positions into the panel's set-point fields (highlighted); returns what was filled."""
        from widgets.controls import SetEntry
        by_key = {v: k for k, v in self.backend.map.items()}
        filled = []
        windows = [w for w in self.ctx.windows.values() if w is not None]
        for key, value in target.items():
            k = self.backend.optic_key if key == "optic" else key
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


class Bus(QtCore.QObject):
    done = Signal(object)


class AntaresDock(QtWidgets.QWidget):
    """Beside Python Control's panel: the first position of a target, and the answers to ARPES viewer's buttons."""

    def __init__(self, assistant, chamber: Chamber, link):
        super().__init__()
        self.a, self.chamber, self.link = assistant, chamber, link
        self.last = None
        self.bus = Bus()
        self.bus.done.connect(self._done)
        self.status = QtWidgets.QLabel("ARPES viewer: not connected")
        self.status.setWordWrap(True)
        b_open = QtWidgets.QPushButton("Open ARPES viewer")
        b_open.clicked.connect(self.open_viewer)
        b_folder = QtWidgets.QPushButton("Data folder → ARPES viewer")
        b_folder.clicked.connect(self.add_folder)
        self.target = QtWidgets.QComboBox()
        self.target.addItems(assistant.stage.target_names())
        b_first = QtWidgets.QPushButton("First position…")
        b_first.setToolTip("SN and the optic first, then ST / SZ (piezo centred), then a PIX × PIY SPEM: SN from H "
                           "if the heights are accurate (as answered at Samples and devices done), else the SN set "
                           "by eye")
        b_first.clicked.connect(lambda: self.first_position())
        hint = QtWidgets.QLabel(
            "<i>From the data, in ARPES viewer's windows:</i> <b>Go to the red target</b> (SPEM window), "
            "<b>Line → SRn</b> (a line drawn with Plot tools on a map) and <b>Cursor → lens axis</b> (map). "
            "The agent and the digital twin: ARPES viewer's <b>AI assistant</b>.")
        hint.setWordWrap(True)
        self.result = QtWidgets.QTextBrowser()
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(QtWidgets.QLabel("<b>ANTARES</b> — next positions"))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(b_open)
        row.addWidget(b_folder)
        box.addLayout(row)
        box.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Target"))
        row.addWidget(self.target, 1)
        row.addWidget(b_first)
        box.addLayout(row)
        box.addWidget(hint)
        box.addWidget(self.result, 1)

    # ------------------------------------------------------------------ ARPES viewer
    def open_viewer(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.status.setText(self.link.start())
            self.add_folder()
        except Exception as exc:                                 # noqa: BLE001
            self.status.setText(f"<span style='color:#c00'>{exc}</span>")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def add_folder(self):
        try:
            self.link.add([self.a.data.path])
            self.status.setText(f"ARPES viewer: {self.a.data.path} listed")
        except Exception as exc:                                 # noqa: BLE001
            self.status.setText(f"<span style='color:#c00'>{exc}</span>")

    # ------------------------------------------------------------------ ARPES viewer's requests (workbench_link)
    def handle(self, request: dict) -> dict:
        """A button of ARPES viewer (viewer_side.py): the next positions, the agent, the twin, the status."""
        action = request.get("action")
        if action == "status":
            return self.status_reply()
        if action == "agent":
            self.open_agent()
            return {"summary": "The agent's window is open (beside Main Chamber Positions)."}
        if action == "twin":
            return {"summary": self.twin_do(request.get("job") or None)}
        if action in ("goto", "direction", "axis"):
            return self.compute(action, request)
        raise ValueError(f"unknown request {action!r}")

    def status_reply(self) -> dict:
        from .assistant_prompt import mcp_settings, prompt
        last = None
        if self.last:
            last = f"{self.last.get('from', '')} {os.path.basename(str(self.last.get('file') or self.last.get('target') or ''))}"
        return {"twin": self.a.world is not None, "backend": self.a.settings["backend"],
                "data_folder": self.a.data.path, "last": last, "mcp": mcp_settings(self.a),
                "prompt": prompt(self.a)}

    def compute(self, what: str, request: dict) -> dict:
        """The next positions from a SPEM's red target (goto), a line drawn on a map (direction) or a map's cursor
        (axis); written into Main Chamber Positions and shown here."""
        from .results import result_html
        path = request.get("path")
        if not path or not os.path.exists(path):
            raise ValueError("This window's data have no file (a computed dataset?): open the measured file.")
        d = dataset_module.read(path)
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
        filled = self.chamber.fill_setpoints(r["target_positions"])
        html = result_html(r)
        summary = (f"From {os.path.basename(path)}. Written into the set-point fields of Main Chamber Positions "
                   "(highlighted); Set is refused while read only." if filled else f"From {os.path.basename(path)}.")
        self.result.setHtml(f"<i>{summary}</i><br>" + html)
        self.status.setText(f"ARPES viewer asked: {r.get('from', what)} ({os.path.basename(path)})")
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
        pos = {k: v for k, v in self.chamber.backend.values.items() if k in ("st", "sz", "sn", "srn", "srz", "pix",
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
        self.chamber.fill_setpoints(r["target_positions"])
        self.result.setHtml("<i>Written into the set-point fields (highlighted).</i><br>" + result_html(r))
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "target", "target_positions",
                                                                              "sn_source")})

    # ------------------------------------------------------------------ the twin
    def twin_do(self, job):
        if self.a.world is None:
            raise ValueError("No digital twin: the backend is " + self.a.settings["backend"] + ".")
        if not self.last:
            raise ValueError("No next positions yet: press a button of a SPEM or map window, or First position….")
        from ..control import safety
        target = {k: v for k, v in self.last["target_positions"].items() if v is not None}
        a = self.a
        plan = safety.plan_move(a.beamline.positions(), target, a.stage, a.beamline, a.settings)
        if not plan.ok:
            raise ValueError("Refused: " + "; ".join(plan.problems))
        tpl = a.settings["scan_templates"]
        an = a.settings["scan_templates"]["analyser"]
        hv = a.beamline.positions().get("hv") or 100.0

        def analyser(binding):
            return {"lens_mode": an["lens_mode"], "pass_energy": an["pass_energy"], "n_scans": an["n_scans"],
                    "fix_energy": round(hv - an["work_function_eV"] - an[binding], 4)}
        scan = None
        if job == "rough":
            h, st, sz = tpl["spem_rough"]["half_range_mm"], target["st"], target["sz"]
            scan = ("spem", dict(analyser("spem_binding_eV"), mode="rough", x_from=round(st - h, 4),
                                 x_to=round(st + h, 4), x_step=tpl["spem_rough"]["step_mm"], y_from=round(sz - h, 4),
                                 y_to=round(sz + h, 4), y_step=tpl["spem_rough"]["step_mm"], dwell_s=0.05))
        elif job == "fine":
            scan = ("spem", dict(analyser("spem_binding_eV"), mode="fine", x_from=0, x_to=300, x_step=10, y_from=0,
                                 y_to=300, y_step=10, dwell_s=0.05))
        elif job == "map":
            m = tpl["map"]
            scan = ("map_cut", {"regions": [dict(analyser("map_binding_eV"), enabled=True, mode="Fixed",
                                                 position="All", step_time_ms=m["step_time_ms"],
                                                 deflx_from=m["deflx_from"], deflx_to=m["deflx_to"],
                                                 deflx_step=m["deflx_step"])], "positions": [{"enabled": True}]})

        def work():
            try:
                a.beamline.move([(axis, v) for axis, v, _ in plan.steps])
                out = {"state": "moved"}
                if scan:
                    before = a.beamline.positions()
                    a.beamline.start_scan(*scan)
                    out = a.beamline.wait_scan(600)
                    back = [("PI X", "pix"), ("PI Y", "piy")]
                    if scan[0] == "spem" and scan[1].get("mode") == "rough":
                        back += [("S-T", "st"), ("S-Z", "sz")]
                    a.beamline.move([(axis, float(before[k])) for axis, k in back])
                    nxs = os.path.splitext(out.get("result_file") or "")[0] + ".nxs"
                    if os.path.exists(nxs):
                        out["nxs"] = nxs
                self.bus.done.emit(out)
            except Exception as exc:                             # noqa: BLE001
                self.bus.done.emit({"state": "failed", "message": str(exc)})
        self.status.setText("Twin: moving / measuring …")
        threading.Thread(target=work, daemon=True).start()
        return "Twin: moving" + (" and measuring" if scan else "") + " …; the file opens in ARPES viewer when done."

    def _done(self, out):
        self.status.setText(f"Twin: {out.get('state')} {out.get('message', '')}")
        if out.get("nxs"):
            try:
                self.link.open_newest(out["nxs"])
                self.status.setText(f"Twin: {out.get('state')}; opened in ARPES viewer: "
                                    f"{os.path.basename(out['nxs'])}")
            except Exception as exc:                             # noqa: BLE001
                self.status.setText(f"Twin: measured, but ARPES viewer: {exc}")

    def open_agent(self):
        from .monitor import MonitorWindow
        from ..agent.runner import Runner
        if getattr(self, "_monitor", None) is None:
            runner = Runner(self.a)
            self._monitor = MonitorWindow(self.a, runner)
            runner.start()
        self._monitor.show()
        self._monitor.raise_()


def open_operation(assistant, link):
    """Main Chamber Positions (Python Control) with the ANTARES dock, answering ARPES viewer's buttons."""
    from .workbench_link import WorkbenchServer
    chamber = Chamber(assistant)
    window = chamber.open()
    dock_widget = AntaresDock(assistant, chamber, link)
    dock_widget.server = WorkbenchServer(dock_widget.handle, dock_widget)
    dock = QtWidgets.QDockWidget("ANTARES", window)
    dock.setWidget(dock_widget)
    dock.setFeatures(QtWidgets.QDockWidget.DockWidgetMovable | QtWidgets.QDockWidget.DockWidgetFloatable)
    window.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
    window.resize(window.width() + 420, max(window.height(), 900))
    return chamber, window, dock_widget
