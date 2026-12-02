"""Go to position from Targets & positions (owner, 2026-12-02).

The positions found in Targets & positions - an answer of ARPES viewer (Go to the cursor, Line -> SRn, Cursor -> lens
axis), Bring target onto the beam in Stage && Optics, a new position of Rotate sample - are sent to the motors with
"Go to position…", under a table of the positions it goes to (now / go to / change) and where they come from (the
last operation of the tabs above: GotoPanel); "Read the motors now" in each tab fills that tab's current position
from the motors. The move is planned by control/safety.py (a safe order of the axes, the limits, the
anti-collision model after every step) and put in the approval queue (loop/proposals.py) like every move of the
Beamtime Assistant: it runs only once the person approves it in the agent window (it comes up by itself), and never
when the plan has a problem, while read only, or in manual mode (then the positions are only shown, to be set by
hand). Measurements are started in Data acquisition itself.

Where the positions come from (`positions_of`): the Rotate sample tab when it is shown and has a new position, else
the motor and optic fields of Stage && Optics (where ARPES viewer's answers and Rotate sample's "Send to Stage &&
Optics tab" put theirs).
"""
from __future__ import annotations

import dataclasses
import threading

from ._qt import QtCore, QtWidgets, Signal

MOTORS = ("st", "sz", "sn", "srn", "srz", "pix", "piy")
APPROVAL_WAIT_S = 3600.0


AXES = (("st", "ST"), ("sz", "SZ"), ("sn", "SN"), ("srn", "SRn"), ("srz", "SRz"), ("pix", "PIX"), ("piy", "PIY"),
        ("optic", "optic"))


def stage_positions(qa) -> dict:
    """The motor and optic fields of Stage && Optics."""
    motors = qa.stage.motors.value()
    out = {k: float(v) for k, v in dataclasses.asdict(motors).items() if k in MOTORS}
    out["optic"] = float(qa.stage.optic_pos.value())
    return out


def rotation_positions(qa) -> dict | None:
    """The new position of Rotate sample (its step 4 if computed, else step 3, SN corrected or not as chosen there);
    None before it was computed."""
    try:
        latest = qa.rotation._latest_new()
    except Exception:                                   # noqa: BLE001
        latest = None
    if latest is None:
        return None
    motors, optic = latest
    out = {k: float(v) for k, v in dataclasses.asdict(motors).items() if k in MOTORS}
    if optic is not None:
        out["optic"] = float(optic)
    return out


def positions_of(qa) -> dict:
    """The positions Go to position sends: those shown in its table (the last operation of the tabs above, see
    GotoPanel); the macro mirror (no optic) moves no optic axis."""
    panel = getattr(qa, "goto", None)
    out = dict(panel.positions) if panel is not None and panel.positions else stage_positions(qa)
    if getattr(qa, "no_optic", False):
        out.pop("optic", None)
    return out


class _Bus(QtCore.QObject):
    done = Signal(object, object)                       # (callback, result)


class MoveMeasure:
    """Go to position of Targets & positions; `panel` is the main panel."""

    def __init__(self, panel):
        self.panel = panel
        self.a = panel.a
        self.bus = _Bus()
        self.bus.done.connect(lambda then, result: then(result))
        self.running = None                             # the proposal being waited for

    def say(self, qa, text: str):
        try:
            qa.move_status.setText(text)
        except (AttributeError, RuntimeError):
            pass
        self.panel.say(text)

    # ------------------------------------------------------------------ the move, through the approval queue
    def plan(self, target: dict):
        from ..control import safety
        pos = self.a.exp.positions()
        return pos, safety.plan_move(pos, target, self.a.stage, self.a.beamline, self.a.settings)

    def move(self, qa, then=None):
        """Propose the move to the positions of Targets & positions; `then(result)` once it has run."""
        from ..loop.proposals import Proposal
        if self.running is not None and self.running.status in ("pending", "approved", "running"):
            self.say(qa, f"{self.running.id} is still {self.running.status}: decide it in the agent window first.")
            return None
        target = positions_of(qa)
        if self.a.beamline.manual:
            self.say(qa, "Manual mode: nothing is sent from this PC; set these positions by hand on the beamline PC: "
                     + ", ".join(f"{k.upper()} {v:.4f}" for k, v in target.items()))
            return None
        ok, why = self.a.beamline.can_act()
        if not ok:
            self.say(qa, f"<span style='color:#c00'>Not sent: {why}.</span>")
            return None
        try:
            pos, plan = self.plan(target)
        except Exception as exc:                        # noqa: BLE001
            self.say(qa, f"<span style='color:#c00'>The move could not be planned: {exc}</span>")
            return None
        if not plan.ok:
            self.say(qa, "<span style='color:#c00'>Refused before anything was sent: "
                     + "; ".join(plan.problems) + "</span>")
            return None
        if not plan.steps:
            self.say(qa, "Already there: nothing to move.")
            if then is not None:
                then({"state": "finished", "done": []})
            return None
        steps = [(axis, value) for axis, value, _ in plan.steps]
        details = dict(plan.describe(), source="Targets & positions",
                       target_positions={k: round(v, 4) for k, v in target.items()})
        beamline = self.a.beamline

        def run():
            r = beamline.move(steps)
            self.a.exp.positions()
            return r
        p = Proposal("move", "Go to the position of Targets & positions", details, run)
        self.a.proposals.add(p)                         # the agent window comes up: only there is it approved
        self.running = p
        self.a.journal.add("person_move", id=p.id, target=details["target_positions"], steps=details["steps"])
        self.say(qa, f"{p.id}: approve the move in the agent window ({len(steps)} step(s): "
                 + "; ".join(details["steps"]) + ").")

        def wait():
            status = self.a.proposals.wait(p, APPROVAL_WAIT_S)
            if status == "approved":
                self.a.proposals.execute(p)
            self.bus.done.emit(lambda _r: self._moved(qa, p, then), None)
        threading.Thread(target=wait, daemon=True).start()
        return p

    def _moved(self, qa, p, then):
        if p.status == "done":
            self.say(qa, f"{p.id}: moved ({len((p.result or {}).get('done', []))} axis/axes).")
            if then is not None:
                then(p.result)
        elif p.status == "rejected":
            self.say(qa, f"{p.id}: rejected{(': ' + p.reason) if p.reason else ''}. Nothing moved.")
        elif p.status == "pending":
            self.say(qa, f"{p.id}: not decided within {APPROVAL_WAIT_S / 60:.0f} min; still in the agent window.")
        else:
            self.say(qa, f"<span style='color:#c00'>{p.id}: {p.status} {p.result or ''}</span>")


class GotoPanel(QtWidgets.QWidget):
    """The bottom of Targets & positions: WHERE Go to position goes. The positions of the last operation of the tabs
    above - the motor fields of Stage && Optics as they were last changed (Bring target onto the beam, Centre the
    piezo, Correct SN, Fine tunings, typed, Send to Stage && Optics tab, an ARPES viewer SPEM answer), or the new
    position Rotate sample computed last (with an ARPES viewer map answer: Line -> SRn, Cursor -> lens axis) - in a
    table: now (read from the motors), go to, change; then Go to position…."""

    def __init__(self, qa, actions, read_now):
        super().__init__()
        self.qa, self.actions, self.read_now = qa, actions, read_now
        self.kind, self.text, self.positions = "stage", "Stage & Optics (its motor fields)", {}
        qa.goto = self
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.title = QtWidgets.QLabel()
        self.title.setWordWrap(True)
        box.addWidget(self.title)
        self.table = QtWidgets.QTableWidget(3, len(AXES))
        self.table.setVerticalHeaderLabels(["now", "go to", "change"])
        self.table.setHorizontalHeaderLabels([name for _, name in AXES])
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + 3 * self.table.verticalHeader().defaultSectionSize() + 6)
        box.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        self.button = QtWidgets.QPushButton("Go to position…")
        self.button.setToolTip("These 'go to' positions to the motors: planned by the safety checks (order, limits, "
                               "anti-collision), approved in the agent window")
        self.button.clicked.connect(lambda: actions.move(qa))
        row.addWidget(self.button)
        row.addStretch(1)
        box.addLayout(row)
        self.timer = QtCore.QTimer(self)                # one refresh after a burst of field changes
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        for spin in list(qa.stage.motors.boxes.values()) + [qa.stage.optic_pos]:
            spin.valueChanged.connect(lambda *_: self.set_source("stage", "Stage & Optics (its motor fields)"))
        keep = ("From Stage tab", "Send to Stage && Optics tab", READ_NOW)
        for b in qa.rotation.findChildren(QtWidgets.QPushButton):      # Compute new position, steps 4 and 5
            if b.text() not in keep:
                b.clicked.connect(lambda *_: self.from_rotation("Rotate sample (new position)"))
        qa.rotation.correct_sn.toggled.connect(lambda *_: self.kind == "rotation" and self.from_rotation(self.text))
        self.set_source("stage", self.text)

    def from_rotation(self, text):
        if rotation_positions(self.qa) is not None:
            self.set_source("rotation", text)

    def set_source(self, kind, text):
        self.kind, self.text = kind, text
        self.positions = (rotation_positions(self.qa) if kind == "rotation" else None) or stage_positions(self.qa)
        self.timer.start()

    def refresh(self):
        """The table: now (read from the motors), go to, change."""
        try:
            now = self.read_now() or {}
        except Exception:                               # noqa: BLE001 (not readable now)
            now = {}
        target = positions_of(self.qa)
        self.title.setText(f"<b>Go to</b> the positions of: <b>{self.text}</b>" +
                           ("  (macro mirror: no optic axis moved)" if getattr(self.qa, "no_optic", False) else ""))
        for col, (key, _name) in enumerate(AXES):
            a, b = now.get(key), target.get(key)
            cells = ("" if a is None else f"{a:.4f}", "–" if b is None else f"{b:.4f}",
                     "" if a is None or b is None else ("0" if abs(b - a) < 5e-5 else f"{b - a:+.4f}"))
            for r, text in enumerate(cells):
                item = QtWidgets.QTableWidgetItem(text)
                item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if r == 2 and text and abs(b - a) > 1e-4:
                    item.setForeground(QtCore.Qt.darkRed)
                self.table.setItem(r, col, item)


READ_NOW = "Read the motors now"


def add_read_buttons(qa, read_now):
    """A "Read the motors now" button in each tab: the positions read from the motors into that tab's current
    position (Stage && Optics: its motor and optic fields; Rotate sample: 1. Current position)."""
    def read():
        try:
            return {k: v for k, v in (read_now() or {}).items() if v is not None}
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(qa, READ_NOW, f"The motors could not be read: {exc}")
            return None

    def to_stage():
        now = read()
        if not now:
            return
        qa.stage.motors.set_value(dataclasses.replace(qa.stage.motors.value(),
                                                      **{k: float(now[k]) for k in MOTORS if k in now}))
        if now.get("optic") is not None:
            qa.stage.optic_pos.setValue(float(now["optic"]))
        if now.get("hv"):
            qa.stage.hv_box.setValue(float(now["hv"]))
        try:
            qa.stage.update_view()
        except Exception:                               # noqa: BLE001
            pass
        if getattr(qa, "goto", None) is not None:
            qa.goto.set_source("stage", "Stage & Optics (the motors as read now)")

    def to_rotation():
        now = read()
        if not now:
            return
        rot = qa.rotation
        rot.measured.set_value(dataclasses.replace(rot.measured.value(),
                                                   **{k: float(now[k]) for k in MOTORS if k in now}))
        if now.get("optic") is not None:
            rot.measured_optic.setValue(float(now["optic"]))

    stage_button = QtWidgets.QPushButton(READ_NOW)
    stage_button.setToolTip("The stage, the optic and the photon energy as read from the beamline now, into the fields")
    stage_button.clicked.connect(to_stage)
    qa.stage.motors.parentWidget().layout().addWidget(stage_button)
    rotation_button = QtWidgets.QPushButton(READ_NOW)
    rotation_button.setToolTip("The stage and the optic as read from the beamline now, into 1. Current position")
    rotation_button.clicked.connect(to_rotation)
    qa.rotation.measured.parentWidget().layout().addWidget(rotation_button)
    qa.read_stage_button, qa.read_rotation_button = stage_button, rotation_button


def action_bar(qa, actions: MoveMeasure, read_now=None):
    """The bottom of Targets & positions: the Go to panel (where, now / go to / change) and Go to position…."""
    panel = GotoPanel(qa, actions, read_now or actions.a.exp.positions)
    qa.move_button = panel.button
    qa.move_status = QtWidgets.QLabel("")
    qa.move_status.setWordWrap(True)
    return panel
