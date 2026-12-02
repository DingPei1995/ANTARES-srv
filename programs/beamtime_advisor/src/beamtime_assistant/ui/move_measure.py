"""Go to position from Targets & positions (owner, 2026-12-02).

The positions found in Targets & positions - an answer of ARPES viewer (Go to the cursor, Line -> SRn, Cursor -> lens
axis), Bring target onto the beam in Stage && Optics, a new position of Rotate sample - are sent to the motors with
"Go to position…": the move is planned by control/safety.py (a safe order of the axes, the limits, the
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


def positions_of(qa) -> dict:
    """{st, sz, sn, srn, srz, pix, piy, optic} of Targets & positions: Rotate sample's new position when that tab is
    shown, else the fields of Stage && Optics."""
    motors, optic = None, None
    if qa.tabs.currentWidget() is qa.rotation:
        try:
            latest = qa.rotation._latest_new()
        except Exception:                               # noqa: BLE001
            latest = None
        if latest is not None:
            motors, optic = latest
    if motors is None:
        motors, optic = qa.stage.motors.value(), qa.stage.optic_pos.value()
    out = {k: float(v) for k, v in dataclasses.asdict(motors).items() if k in MOTORS}
    if optic is not None and not getattr(qa, "no_optic", False):     # macro mirror: no optic axis is moved
        out["optic"] = float(optic)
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


def action_bar(qa, actions: MoveMeasure):
    """The button of Targets & positions: Go to position."""
    bar = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(bar)
    row.setContentsMargins(0, 0, 0, 0)
    move = QtWidgets.QPushButton("Go to position…")
    move.setToolTip("The positions of Stage && Optics (or of Rotate sample when it is shown) to the beamline: planned "
                    "by the safety checks (order, limits, anti-collision), approved in the agent window")
    move.clicked.connect(lambda: actions.move(qa))
    row.addWidget(move)
    row.addStretch(1)
    qa.move_button = move
    qa.move_status = QtWidgets.QLabel("")
    qa.move_status.setWordWrap(True)
    return bar
