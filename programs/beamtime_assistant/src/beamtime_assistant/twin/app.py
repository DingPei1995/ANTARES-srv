"""The digital twin's own program, for training and testing the agent (not part of the experiment's windows).

    python -m beamtime_assistant.twin.app        (or double-click BeamtimeTwin.pyw)

The main panel as at the beamtime (Current optics, Samples & devices, Targets & positions, ARPES viewer, Data
acquisition, Motor positions, AI assistant), always on the digital twin, plus a Digital twin card. Its window moves the
twin to the positions Go to position of Targets & positions would send (the "go to" row: the last operation of Stage &
Optics or Rotate sample, an answer of ARPES viewer included) and measures there; the new file opens in ARPES viewer.
Data acquisition, opened from the main panel, measures the same twin (ui/acquisition_host.py), and the twin follows
Current optics (the macro mirror: no optic, a large spot). The twin's plate photo and session are in
<data folder>/twin/.
"""
from __future__ import annotations

import os
import sys
import threading

from ..ui._qt import QtCore, QtWidgets, Signal, application

MEASURE = (("Coarse SPEM", "rough", "S-T × S-Z around the position, piezo centred"),
           ("Piezo SPEM", "fine", "PI X × PI Y, 0 … 300 µm"),
           ("Map", "map", "deflector map at E_F"))
AXES = (("ST", "st"), ("SZ", "sz"), ("SN", "sn"), ("SRn", "srn"), ("SRz", "srz"), ("optic", "optic"))
STYLE = """
QWidget#Twin { background: #f6f7f9; }
QLabel#Title { font-size: 18px; font-weight: bold; color: #1d2b3a; }
QLabel#Sub { color: #6b7785; }
QFrame#Card { background: white; border: 1px solid #dde2e8; border-radius: 6px; }
QLabel#Key { color: #6b7785; }
QLabel#Value { font-weight: bold; color: #1d2b3a; }
QPushButton { padding: 6px 12px; border: 1px solid #c4ccd6; border-radius: 4px; background: white; }
QPushButton:hover { background: #eef3fa; }
QPushButton#Primary { background: #2b6cb0; color: white; border-color: #2b6cb0; font-weight: bold; }
QPushButton#Primary:hover { background: #245a93; }
QPushButton:disabled { color: #a9b2bd; background: #f0f2f5; border-color: #dde2e8; }
"""


class Bus(QtCore.QObject):
    done = Signal(object)


def goto_positions(panel):
    """(the positions Go to position of Targets & positions would send, where they come from); ({}, "") before
    Targets & positions was opened."""
    qa = getattr(panel, "targets", None)
    if qa is None:
        return {}, ""
    from ..ui.move_measure import positions_of
    try:
        out = {k: float(v) for k, v in positions_of(qa).items() if v is not None}
    except (RuntimeError, AttributeError):                  # the window was closed meanwhile
        return {}, ""
    goto = getattr(qa, "goto", None)
    return out, (goto.text if goto is not None else "Stage & Optics")


class TwinWindow(QtWidgets.QWidget):
    """Move the twin to the positions of Targets & positions, measure there."""

    def __init__(self, panel):
        super().__init__()
        self.setObjectName("Twin")
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Digital twin — agent training")
        self.panel, self.a = panel, panel.a
        self.bus = Bus()
        self.bus.done.connect(self._done)
        self._shown = None

        title = QtWidgets.QLabel("Digital twin")
        title.setObjectName("Title")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        sub = QtWidgets.QLabel("For training the agent · nothing real moves")
        sub.setObjectName("Sub")

        card = QtWidgets.QFrame()
        card.setObjectName("Card")
        cl = QtWidgets.QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 12)
        cl.setSpacing(8)
        self.source = QtWidgets.QLabel()
        self.source.setObjectName("Sub")
        self.source.setWordWrap(True)
        cl.addWidget(self.source)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(2)
        self.values = {}
        for i, (label, key) in enumerate(AXES):
            k = QtWidgets.QLabel(label)
            k.setObjectName("Key")
            v = QtWidgets.QLabel("–")
            v.setObjectName("Value")
            grid.addWidget(k, 0, i, QtCore.Qt.AlignCenter)
            grid.addWidget(v, 1, i, QtCore.Qt.AlignCenter)
            self.values[key] = v
        cl.addLayout(grid)

        self.buttons = []
        move = QtWidgets.QPushButton("Move there")
        move.setObjectName("Primary")
        move.setToolTip("Move the twin to these positions (axis by axis, as the safety rules order them): the "
                        "'go to' row of Targets & positions")
        move.clicked.connect(lambda: self.press(None))
        self.buttons.append(move)
        measure = QtWidgets.QHBoxLayout()
        measure.addWidget(QtWidgets.QLabel("Move and measure:"))
        for text, job, tip in MEASURE:
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, j=job: self.press(j))
            measure.addWidget(b)
            self.buttons.append(b)

        self.status = QtWidgets.QLabel("Ready.")
        self.status.setObjectName("Sub")
        self.status.setWordWrap(True)

        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        box.addWidget(title)
        box.addWidget(sub)
        box.addWidget(card)
        box.addWidget(move)
        box.addLayout(measure)
        box.addWidget(self.status)
        box.addStretch(1)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()
        self.setMinimumWidth(560)
        self.adjustSize()

    def refresh(self):
        """Show the positions of Targets & positions' "go to" row (they change with its tabs and ARPES viewer's
        answers)."""
        shown = goto_positions(self.panel)
        if shown == self._shown:
            return
        self._shown = shown
        target, where = shown
        busy = self.status.text().endswith("…")
        for b in self.buttons:
            b.setEnabled(bool(target) and not busy)
        if not target:
            self.source.setText("No positions yet: open Targets & positions (after Samples and devices done); its "
                                "'go to' row is what the twin moves to.")
            for v in self.values.values():
                v.setText("–")
            return
        no_optic = " · macro mirror: no optic axis" if getattr(self.a.stage, "no_optic", False) else ""
        self.source.setText(f"Targets & positions, go to · {where}{no_optic}")
        for key, v in self.values.items():
            value = target.get(key)
            v.setText("–" if value is None else f"{float(value):.3f}")

    def press(self, job):
        try:
            self.twin_do(job)
        except Exception as exc:                                 # noqa: BLE001
            self.status.setText(f"<span style='color:#c00'>{exc}</span>")

    def twin_do(self, job):
        if self.a.world is None:
            raise ValueError("No digital twin: the backend is " + self.a.settings["backend"] + ".")
        target, _where = goto_positions(self.panel)
        if not target:
            raise ValueError("No positions yet: open Targets & positions (its 'go to' row).")
        acq = getattr(self.panel, "acq", None)
        if acq is not None and acq.ctx is not None and acq.ctx.scans.is_busy():
            raise ValueError("Data acquisition is measuring: wait for its scan to end.")
        from ..control import safety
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
                    a.beamline.move([(axis, float(before[k])) for axis, k in back if before.get(k) is not None])
                    nxs = os.path.splitext(out.get("result_file") or "")[0] + ".nxs"
                    if os.path.exists(nxs):
                        out["nxs"] = nxs
                self.bus.done.emit(out)
            except Exception as exc:                             # noqa: BLE001
                self.bus.done.emit({"state": "failed", "message": str(exc)})
        self.status.setText("Moving" + (" and measuring" if scan else "") + " …")
        for b in self.buttons:
            b.setEnabled(False)
        threading.Thread(target=work, daemon=True).start()
        return "Twin: moving" + (" and measuring" if scan else "") + " …; the file opens in ARPES viewer when done."

    def _done(self, out):
        for b in self.buttons:
            b.setEnabled(True)
        self.status.setText(f"Twin: {out.get('state')} {out.get('message', '')}")
        if out.get("nxs"):
            try:
                self.panel.link.open_newest(out["nxs"])
                self.status.setText(f"Twin: {out.get('state')}; opened in ARPES viewer: "
                                    f"{os.path.basename(out['nxs'])}")
            except Exception as exc:                             # noqa: BLE001
                self.status.setText(f"Twin: measured, but ARPES viewer: {exc}")


TWIN_CARD = {"key": "twin", "title": "Digital twin",
             "text": "For training the agent, nothing real moves: moves the twin to the 'go to' positions of "
                     "Targets & positions and measures there; the new file opens in ARPES viewer.",
             "facts": "separate from the experiment", "open": lambda panel: TwinWindow(panel)}


def main(argv=None) -> int:
    from .. import settings as settings_module
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--settings")
    parser.add_argument("--data-folder")
    args = parser.parse_args(argv)
    app = application(sys.argv)
    from ..ui import single_instance
    if single_instance.show_running("twin"):             # its main panel is open already: it comes to the front
        return 0
    from ..assistant import Assistant
    from ..ui.workbench import main_window_app
    overrides = {"backend": "twin"}
    if args.data_folder:
        overrides["data_folder"] = args.data_folder
    a = Assistant(settings_module.load(args.settings, overrides))
    return main_window_app(a, extra=[TWIN_CARD], guard="twin")


if __name__ == "__main__":
    sys.exit(main())
