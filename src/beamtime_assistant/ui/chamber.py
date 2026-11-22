"""Main Chamber Positions of ANTARES Python Control, beside ARPES viewer.

Python Control's own panel (bundled in _apps/antares_control, unchanged), opened in this process on a gateway that
is forced read only. Until Python Control's writing is tested on the beamline the values do not come from Tango
but from the experiment info of the file shown in ARPES viewer (`FileInfoBackend`): the stage, the piezo, the
optic and the photon energy recorded with it. Two buttons beside the title open Python Control's Undulator and
Beamline optics panels (read from the same source).

The ANTARES dock of the window asks ARPES viewer (its agent bridge, only when a button is pressed) for the red
target of a SPEM window, the "Sample rotation" of a map's k conversion or a map's cursor, and gives the next
positions (stage/navigate.py). They are written into the panel's set-point fields ("new value"), ready for Set
once writing is allowed; now Set is refused (read only).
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
    """Beside Python Control's panel: ARPES viewer's cursor -> the next positions."""

    def __init__(self, assistant, chamber: Chamber, link):
        super().__init__()
        self.a, self.chamber, self.link = assistant, chamber, link
        self.windows = []
        self.last = None
        self.bus = Bus()
        self.bus.done.connect(self._done)
        self.status = QtWidgets.QLabel("ARPES viewer: not connected")
        self.status.setWordWrap(True)
        b_open = QtWidgets.QPushButton("Open ARPES viewer")
        b_open.clicked.connect(self.open_viewer)
        b_folder = QtWidgets.QPushButton("Data folder → ARPES viewer")
        b_folder.clicked.connect(self.add_folder)
        self.which = QtWidgets.QComboBox()
        self.which.currentIndexChanged.connect(self._chosen)
        b_read = QtWidgets.QPushButton("Read ARPES viewer")
        b_read.setToolTip("Which SPEM and map windows are open, where their cursors are")
        b_read.clicked.connect(self.read)
        self.b_goto = QtWidgets.QPushButton("Go to the red target (SPEM)")
        self.b_goto.setToolTip("The point under the SPEM window's red target at PIX = PIY = 150 µm, in focus")
        self.b_goto.clicked.connect(lambda: self.compute("goto"))
        self.b_rot = QtWidgets.QPushButton("Sample rotation → SRn (map)")
        self.b_rot.setToolTip("The 'Sample rotation' of the map's k conversion (Set rotation from contour...) "
                              "turned into SRn, and the positions after the turn")
        self.b_rot.clicked.connect(lambda: self.compute("rotation"))
        self.b_axis = QtWidgets.QPushButton("Map cursor → lens axis")
        self.b_axis.setToolTip("SRz (or SRn and SRz) that bring the point under the map cursor to the lens axis")
        self.b_axis.clicked.connect(lambda: self.compute("axis"))
        self.target = QtWidgets.QComboBox()
        self.target.addItems(assistant.stage.target_names())
        b_first = QtWidgets.QPushButton("First position…")
        b_first.setToolTip("SN and the optic first, then ST / SZ (piezo centred), then a PIX × PIY SPEM: asks whether "
                           "the sample height is known exactly, or the SN set by eye")
        b_first.clicked.connect(self.first_position)
        self.result = QtWidgets.QTextBrowser()
        self.twin = QtWidgets.QWidget()
        tg = QtWidgets.QGridLayout(self.twin)
        tg.setContentsMargins(0, 0, 0, 0)
        for i, (text, job) in enumerate((("Twin: move there", None), ("Twin: + coarse SPEM", "rough"),
                                          ("Twin: + PIX × PIY SPEM", "fine"), ("Twin: + map", "map"))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _=False, j=job: self.twin_do(j))
            tg.addWidget(b, i // 2, i % 2)
        self.twin.setVisible(assistant.world is not None)
        agent = QtWidgets.QPushButton("Agent…")
        agent.clicked.connect(self.open_agent)
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(QtWidgets.QLabel("<b>ANTARES</b> — next positions from ARPES viewer"))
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
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.which, 1)
        row.addWidget(b_read)
        box.addLayout(row)
        for b in (self.b_goto, self.b_rot, self.b_axis):
            box.addWidget(b)
        box.addWidget(self.result, 1)
        box.addWidget(self.twin)
        box.addWidget(agent)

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

    def read(self):
        try:
            self.windows = self.link.windows()
        except Exception as exc:                                 # noqa: BLE001
            self.status.setText(f"<span style='color:#c00'>{exc}</span>")
            return
        self.which.blockSignals(True)
        self.which.clear()
        for w in self.windows:
            if w["window"] == "spem":
                where = f"red target {w['x']:.4g}, {w['y']:.4g}"
            else:
                where = ("cursor off" if w.get("cursor") is None else
                         f"cursor {w['cursor'][0]:.3f}, {w['cursor'][1]:.3f}")
                if w.get("rotation") is not None:
                    where += f"; rotation {w['rotation']:.2f}°"
            self.which.addItem(f"{w['window'].upper()}  {os.path.basename(w['path'] or '')}  ({where})")
        self.which.blockSignals(False)
        self.status.setText(f"ARPES viewer: {len(self.windows)} SPEM / map window(s) open")
        if self.windows:
            self.which.setCurrentIndex(self._newest(None))
            self._chosen()

    def _newest(self, kind) -> int:
        """Index of the window (of this kind: "spem" / "map") whose file is the newest."""
        best, when = -1, -1.0
        for i, w in enumerate(self.windows):
            if kind and w["window"] != kind:
                continue
            try:
                t = os.path.getmtime(w["path"])
            except (OSError, TypeError):
                t = 0.0
            if t >= when:
                best, when = i, t
        return best

    def _current(self):
        i = self.which.currentIndex()
        return self.windows[i] if 0 <= i < len(self.windows) else None

    def _chosen(self):
        w = self._current()
        if not w or not w.get("path"):
            return
        try:
            d = dataset_module.read(w["path"])
        except Exception as exc:                                 # noqa: BLE001
            self.result.setHtml(f"<span style='color:#c00'>{exc}</span>")
            return
        self.chamber.show_file(d.motors, w["path"])
        kinds = {x["window"] for x in self.windows}
        self.b_goto.setEnabled("spem" in kinds)
        self.b_rot.setEnabled("map" in kinds)
        self.b_axis.setEnabled("map" in kinds)

    # ------------------------------------------------------------------ next positions
    def compute(self, what):
        from .results import result_html
        w = self._current()
        if w is None:
            self.read()
            w = self._current()
        if w is None:
            self.result.setHtml("Open a SPEM or a map in ARPES viewer, then Read ARPES viewer.")
            return
        need = "spem" if what == "goto" else "map"
        if w["window"] != need:                        # the newest window of the kind this button needs
            i = self._newest(need)
            if i < 0:
                self.result.setHtml(f"Open a {'SPEM' if need == 'spem' else 'map'} in ARPES viewer first.")
                return
            self.which.setCurrentIndex(i)
            self._chosen()
            w = self._current()
        try:
            d = dataset_module.read(w["path"])
            stage = self.a.stage
            if what == "goto":
                r = nav.spem_goto(stage, d, w["x"], w["y"])
            elif what == "rotation":
                if w.get("rotation") is None:
                    raise ValueError("Open the map's k conversion (k conversion (map)...) and set its Sample "
                                     "rotation, e.g. with 'Set rotation from contour...', then Read ARPES viewer.")
                r = nav.map_rotation(stage, d, w["rotation"])
            else:
                if w.get("cursor") is None:
                    raise ValueError("Switch on the map's cursor and put it on the point, then Read ARPES viewer.")
                r = nav.map_point_to_centre(stage, d, *w["cursor"])
        except Exception as exc:                                 # noqa: BLE001
            self.result.setHtml(f"<span style='color:#c00'>{exc}</span>")
            return
        self.last = r
        filled = self.chamber.fill_setpoints(r["target_positions"])
        html = result_html(r)
        if filled:
            html = ("<i>Written into the set-point fields of Main Chamber Positions (highlighted); Set is refused "
                    "while read only.</i><br>" + html)
        self.result.setHtml(html)
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "file", "target_positions")})

    def first_position(self, known=None, sn_by_eye=None):
        """The first positions of the target: is its height known exactly? (no: the SN set by eye)."""
        from .results import result_html
        name = self.target.currentText()
        if not name:
            return
        stage = self.a.stage
        sample = stage.sample_of(name)
        if known is None:
            answer = QtWidgets.QMessageBox.question(
                self, "Sample height", f"Is the height H = {sample.height:.3f} mm of {sample.name} known exactly "
                "(e.g. a wafer of known thickness)?\n\nYes: SN follows from H.\nNo: set SN by eye first.",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            known = answer == QtWidgets.QMessageBox.Yes
        if not known and sn_by_eye is None:
            value, ok = QtWidgets.QInputDialog.getDouble(
                self, "SN set by eye", "At SRn ref, SRz 0, move SN until the sample's top surface is on the camera "
                "reference line (the analyser focal plane). SN read there (mm):",
                sample.sn_checked if sample.sn_checked is not None else 0.0, -12.0, 65.0, 4)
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
        if self.a.world is None or not self.last:
            self.result.setHtml("Compute a position first.")
            return
        from ..control import safety
        target = {k: v for k, v in self.last["target_positions"].items() if v is not None}
        a = self.a
        plan = safety.plan_move(a.beamline.positions(), target, a.stage, a.beamline, a.settings)
        if not plan.ok:
            self.result.setHtml("Refused: " + "; ".join(plan.problems))
            return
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
    """Main Chamber Positions (Python Control) with the ANTARES dock."""
    chamber = Chamber(assistant)
    window = chamber.open()
    dock_widget = AntaresDock(assistant, chamber, link)
    dock = QtWidgets.QDockWidget("ANTARES", window)
    dock.setWidget(dock_widget)
    dock.setFeatures(QtWidgets.QDockWidget.DockWidgetMovable | QtWidgets.QDockWidget.DockWidgetFloatable)
    window.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
    window.resize(window.width() + 460, max(window.height(), 900))
    return chamber, window, dock_widget
