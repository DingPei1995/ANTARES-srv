"""Go to position from Targets & positions.

The positions found in Targets & positions - an answer of ARPES viewer (Cursor -> Targets & positions, Line -> SRn,
Cursor -> lens axis), Bring target onto the beam in Stage && Optics, a new position of Rotate sample - are sent to the
motors with "Go to position…", under the three rows of the positions it goes to (GotoPanel): now (read from the motors
every second, green), go to (white), change; "Read the motors now" in each tab fills that tab's current position
from the motors. The move is planned by control/safety.py (a safe order of the axes, the limits, the anti-collision
model after every step), then shown in a confirmation box here (the steps in their order, now -> go to): it runs only
once the person presses Move there, never when the plan has a problem, while read only, or in manual mode (then the
positions are only shown, to be set by hand). Stop (beside the button, while it moves) stops the move and sends Stop
to the axes. It does NOT go through the agent window: the AI assistant is frozen (owner, 2026-12-03); every move
started by a person is confirmed where it is started. Measurements are started in Data acquisition itself.

Where the positions come from (`positions_of`): the Rotate sample tab when it is shown and has a new position, else
the motor and optic fields of Stage && Optics (where ARPES viewer's answers and Rotate sample's "Send to Stage &&
Optics tab" put theirs). Without a sample configuration (the window with only the Quick sample rotation (without
pre-setup) tab, `qa.quick`): the new position computed there (its step 4 if computed, else step 3), nothing before;
its "1. Current position" has the same "Read the motors now" and "From a previous scan…" buttons.
"""
from __future__ import annotations

import dataclasses
import threading

from ._qt import QtCore, QtWidgets, Signal

MOTORS = ("st", "sz", "sn", "srn", "srz", "pix", "piy")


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


def quick_positions(qa) -> dict | None:
    """The new position of Quick sample rotation (without pre-setup): its step 4 if computed, else step 3 (SN
    corrected or not as chosen there); None before it was computed."""
    quick = qa.quick_rotation
    piezo = getattr(quick.piezo, "result", None)
    if piezo is not None:
        motors, optic = piezo.new, piezo.optic_new
    else:
        r = quick.chosen()
        if r is None:
            return None
        motors, optic = r.new, r.optic_new
    out = {k: float(v) for k, v in dataclasses.asdict(motors).items() if k in MOTORS}
    if optic is not None:
        out["optic"] = float(optic)
    return out


def positions_of(qa) -> dict:
    """The positions Go to position sends: those shown in its table (the last operation of the tabs above, see
    GotoPanel); the macro mirror (no optic) moves no optic axis."""
    panel = getattr(qa, "goto", None)
    if panel is not None and panel.positions:
        out = dict(panel.positions)
    elif getattr(qa, "quick", False):
        out = quick_positions(qa) or {}
    else:
        out = stage_positions(qa)
    if getattr(qa, "no_optic", False):
        out.pop("optic", None)
    return out


class _Bus(QtCore.QObject):
    done = Signal(object, object)                       # (callback, result)


AXIS_NAMES = dict(AXES)


def confirm_text(steps_text, target, now) -> str:
    """The confirmation box: the steps in their order, then each axis now -> go to (change)."""
    rows = "".join(
        f"<tr><td>{AXIS_NAMES.get(k, k)}</td><td align=right>{'' if now.get(k) is None else f'{now[k]:.4f}'}</td>"
        f"<td align=right><b>{v:.4f}</b></td><td align=right>"
        f"{'' if now.get(k) is None else f'<b>{v - now[k]:+.4f}</b>'}</td></tr>"
        for k, v in target.items() if now.get(k) is None or abs(v - now[k]) >= 5e-5)
    return ("<b>Move the motors to these positions?</b><br>Checked: order, limits, anti-collision.<br><br>"
            "<b>Steps, in this order:</b><br>" + "<br>".join(f"{i}. {t}" for i, t in enumerate(steps_text, 1))
            + "<br><br><table cellpadding=3><tr><th>axis</th><th>now</th><th>go to</th><th>change</th></tr>"
            + rows + "</table>")


class MoveMeasure:
    """Go to position of Targets & positions; `panel` is the main panel."""

    def __init__(self, panel):
        self.panel = panel
        self.a = panel.a
        self.bus = _Bus()
        self.bus.done.connect(lambda then, result: then(result))
        self.running = None                             # the move being run (a thread)

    def say(self, qa, text: str):
        try:
            qa.move_status.setText(text)
        except (AttributeError, RuntimeError):
            pass
        self.panel.say(text)

    def confirm(self, qa, html: str) -> bool:
        """The person's confirmation, here (no agent window). Tests replace it."""
        box = QtWidgets.QMessageBox(qa)
        box.setWindowTitle("Go to position")
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(html)
        move = box.addButton("Move", QtWidgets.QMessageBox.AcceptRole)
        box.addButton("Cancel", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(box.buttons()[-1])         # Enter does not move the motors
        box.exec_()
        return box.clickedButton() is move

    # ------------------------------------------------------------------ the move: planned, confirmed here, run
    def plan(self, target: dict):
        from ..control import safety
        pos = self.a.exp.positions()
        return pos, safety.plan_move(pos, target, self.a.stage, self.a.beamline, self.a.settings)

    def move(self, qa, then=None):
        """Plan the move to the positions of Targets & positions, ask the person, run it; `then(result)` once it has
        run. Returns True when the move was started."""
        if self.running is not None and self.running.is_alive():
            self.say(qa, "A move is running: wait for its end, or Stop.")
            return None
        target = positions_of(qa)
        if not target:
            self.say(qa, "Nothing to go to yet: compute the new position first (Locate the sample and compute the "
                     "new position).")
            return None
        if self.a.beamline.manual:
            self.say(qa, "Manual mode: nothing is sent from this PC; set these positions by hand on the beamline PC: "
                     + ", ".join(f"{k.upper()} {v:.4f}" for k, v in target.items()))
            return None
        busy = self.a.exp.busy_elsewhere()
        if busy:
            self.say(qa, f"<span style='color:#c00'>Not sent: {busy}.</span>")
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
        if not self.confirm(qa, confirm_text(details["steps"], target, pos)):
            self.say(qa, "Cancelled: nothing moved.")
            self.a.journal.add("person_move", status="cancelled", target=details["target_positions"])
            return None
        busy = self.a.exp.busy_elsewhere()
        if busy:
            self.say(qa, f"<span style='color:#c00'>Cancelled after confirmation: {busy}.</span>")
            return None
        try:
            _, plan = self.plan(target)
        except Exception as exc:                        # noqa: BLE001
            self.say(qa, f"<span style='color:#c00'>Cancelled after confirmation (re-check failed): {exc}</span>")
            return None
        if not plan.ok:
            self.say(qa, "<span style='color:#c00'>Refused after confirmation: "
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
        self.a.journal.add("person_move", status="confirmed", target=details["target_positions"],
                           steps=details["steps"])
        self.say(qa, f"Moving ({len(steps)} step(s)): " + "; ".join(details["steps"]))
        self._buttons(qa, moving=True)
        beamline = self.a.beamline

        def run():
            try:
                result = beamline.move(steps)
            except Exception as exc:                    # noqa: BLE001 (shown in the strip)
                result = {"state": "failed", "error": f"{type(exc).__name__}: {exc}"}
            self.a.journal.add("person_move", status=result.get("state", "finished"), result=result)
            self.bus.done.emit(lambda r: self._moved(qa, r, then), result)
        self.running = threading.Thread(target=run, daemon=True)
        self.running.start()
        return True

    def stop(self, qa):
        """Stop of the strip: the move stops, Stop sent to the stage and optic axes."""
        try:
            self.a.beamline.stop()
            self.say(qa, "<span style='color:#c00'>Stop sent.</span>")
        except Exception as exc:                        # noqa: BLE001
            self.say(qa, f"<span style='color:#c00'>Stop failed: {exc}</span>")

    def _buttons(self, qa, moving):
        panel = getattr(qa, "goto", None)
        if panel is not None:
            try:
                panel.button.setEnabled(not moving)
                panel.stop_button.setVisible(moving)
            except RuntimeError:                        # window closed
                pass

    def _moved(self, qa, result, then):
        self._buttons(qa, moving=False)
        state = (result or {}).get("state", "finished")
        if state in ("finished", "done"):
            self.say(qa, f"Moved ({len((result or {}).get('done', []))} axis/axes).")
            if then is not None:
                then(result)
        elif state == "stopped":
            self.say(qa, f"<span style='color:#c00'>Stopped after {len(result.get('done', []))} axis/axes.</span>")
        else:
            self.say(qa, f"<span style='color:#c00'>The move failed: {result.get('error') or result}</span>")


# the three rows above Go to position (owner, 2026-12-03): now = the motors, read live (green); go to = white; change =
# no frame, the window's background. The values that matter (go to, a change) in bold.
ROWS = (("now", "background: #c8e6c9; border: 1px solid #81c784; padding: 2px 4px;"),
        ("go to", "background: #ffffff; border: 1px solid #b0b0b0; padding: 2px 4px; font-weight: bold;"),
        ("change", "background: transparent; border: none; padding: 2px 4px;"))
LIVE_PERIOD_MS = 1000


class _Reader(QtCore.QObject):
    read = Signal(object)                               # the motors read (dict), from the reading thread


class GotoPanel(QtWidgets.QWidget):
    """The bottom of Targets & positions: WHERE Go to position goes. The positions of the last operation of the tabs
    above - the motor fields of Stage && Optics as they were last changed (Bring target onto the beam, Centre the
    piezo, Correct SN, Fine tunings, typed, Send to Stage && Optics tab, an ARPES viewer SPEM answer), or the new
    position Rotate sample computed last (with an ARPES viewer map answer: Line -> SRn, Cursor -> lens axis) - in
    three rows: now (read from the motors every second while shown, green), go to (white), change (no frame); then
    Go to position… (and Stop while it moves)."""

    def __init__(self, qa, actions, read_now):
        super().__init__()
        self.qa, self.actions, self.read_now = qa, actions, read_now
        self.kind, self.text, self.positions = "stage", "Stage & Optics (its motor fields)", {}
        self.now = {}
        self._reading = False
        qa.goto = self
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.title = QtWidgets.QLabel()
        self.title.setWordWrap(True)
        box.addWidget(self.title)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(3)
        for col, (_key, name) in enumerate(AXES, 1):
            head = QtWidgets.QLabel(name)
            head.setAlignment(QtCore.Qt.AlignCenter)
            head.setStyleSheet("font-weight: bold; color: #444;")
            grid.addWidget(head, 0, col)
            grid.setColumnStretch(col, 1)
        self.cells = []
        for r, (label, style) in enumerate(ROWS, 1):
            name = QtWidgets.QLabel(label)
            name.setStyleSheet("color: #444;" + (" font-weight: bold;" if label == "go to" else ""))
            grid.addWidget(name, r, 0)
            row = []
            for col in range(1, len(AXES) + 1):
                cell = QtWidgets.QLabel("")
                cell.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                cell.setStyleSheet(style)
                cell.setMinimumWidth(70)
                grid.addWidget(cell, r, col)
                row.append(cell)
            self.cells.append(row)
        box.addLayout(grid)
        row = QtWidgets.QHBoxLayout()
        self.button = QtWidgets.QPushButton("Go to position…")
        self.button.setToolTip("These 'go to' positions to the motors: planned by the safety checks (order, limits, "
                               "anti-collision), then confirmed in a box here")
        self.button.clicked.connect(lambda: actions.move(qa))
        row.addWidget(self.button)
        self.stop_button = QtWidgets.QPushButton("Stop")
        self.stop_button.setStyleSheet("font-weight: bold; color: #c00;")
        self.stop_button.setToolTip("Stops the move: Stop sent to the stage and optic axes (no confirmation)")
        self.stop_button.clicked.connect(lambda: actions.stop(qa))
        self.stop_button.hide()
        row.addWidget(self.stop_button)
        row.addStretch(1)
        box.addLayout(row)
        self.timer = QtCore.QTimer(self)                # one refresh after a burst of field changes
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self._reader = _Reader()
        self._reader.read.connect(self._got_now)
        self.live = QtCore.QTimer(self)                 # the now row: the motors, read in a thread
        self.live.setInterval(LIVE_PERIOD_MS)
        self.live.timeout.connect(self.read_live)
        self.live.start()
        if getattr(qa, "quick", False):                 # Quick sample rotation (without pre-setup) only
            self.text = QUICK_TEXT
            for b in qa.quick_rotation.findChildren(QtWidgets.QPushButton):   # compute, step 4
                if b.text() not in (READ_NOW, PREVIOUS):
                    b.clicked.connect(lambda *_: self.set_source("quick", QUICK_TEXT))
            qa.quick_rotation.correct_sn.toggled.connect(lambda *_: self.set_source("quick", QUICK_TEXT))
            self.set_source("quick", self.text)
            return
        for spin in list(qa.stage.motors.boxes.values()) + [qa.stage.optic_pos]:
            spin.valueChanged.connect(lambda *_: self.set_source("stage", "Stage & Optics (its motor fields)"))
        keep = ("From Stage tab", "Send to Stage && Optics tab", READ_NOW)
        for b in qa.rotation.findChildren(QtWidgets.QPushButton):      # Compute new position, steps 4 and 5
            if b.text() not in keep:
                b.clicked.connect(lambda *_: self.from_rotation("Rotate sample (new position)"))
        qa.rotation.correct_sn.toggled.connect(lambda *_: self.kind == "rotation" and self.from_rotation(self.text))
        self.set_source("stage", self.text)

    def cell(self, row: int, col: int) -> QtWidgets.QLabel:
        """row 0 now, 1 go to, 2 change; col in the order of AXES."""
        return self.cells[row][col]

    def from_rotation(self, text):
        if rotation_positions(self.qa) is not None:
            self.set_source("rotation", text)

    def set_source(self, kind, text):
        self.kind, self.text = kind, text
        if kind == "quick":
            self.positions = quick_positions(self.qa) or {}
        else:
            self.positions = (rotation_positions(self.qa) if kind == "rotation" else None) or stage_positions(self.qa)
        self.timer.start()

    def read_live(self):
        """The now row, read from the motors in a thread (never in the window's), one read at a time, while shown."""
        if self._reading or not self.isVisible():
            return
        self._reading = True

        def work():
            try:
                now = self.read_now() or {}
            except Exception:                           # noqa: BLE001 (not readable now: the row stays empty)
                now = {}
            try:
                self._reader.read.emit(now)
            except RuntimeError:                        # the window was closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()

    def _got_now(self, now):
        self._reading = False
        self.now = dict(now or {})
        self._draw()

    def refresh(self):
        """The three rows: now (from the background reader when visible), go to, change."""
        if self.isVisible():
            self._draw()
            self.read_live()
            return
        try:
            self.now = self.read_now() or {}
        except Exception:                               # noqa: BLE001 (not readable now)
            self.now = {}
        self._draw()

    def _draw(self):
        now, target = self.now, positions_of(self.qa)
        self.title.setText(f"<b>Go to</b> the positions of: <b>{self.text}</b>" +
                           ("  (macro mirror: no optic axis moved)" if getattr(self.qa, "no_optic", False) else ""))
        for col, (key, _name) in enumerate(AXES):
            a, b = now.get(key), target.get(key)
            moved = a is not None and b is not None and abs(b - a) >= 5e-5
            self.cells[0][col].setText("" if a is None else f"{a:.4f}")
            self.cells[1][col].setText("–" if b is None else f"{b:.4f}")
            change = self.cells[2][col]
            change.setText("" if a is None or b is None else (f"{b - a:+.4f}" if moved else "0"))
            change.setStyleSheet(ROWS[2][1] + (" color: #b00000; font-weight: bold;" if moved else " color: #777;"))


PREVIOUS = "From a previous scan…"
QUICK_TEXT = "Quick sample rotation (its new position)"
READ_NOW = "Read the motors now"


def previous_scans(data, limit: int = 30) -> list[dict]:
    """The earlier scans of the data folder with the positions of the stage (the same format as the fields of Stage &
    Optics and Rotate sample: ST, SZ, SN, SRn, SRz), newest first: [{"title", "positions"}]."""
    out = []
    for row in data.listing(limit * 3):
        try:
            d = data.read(data.resolve(row["file"]))
        except Exception:                               # noqa: BLE001 (an unreadable file is not offered)
            continue
        m = d.motors or {}
        if not all(isinstance(m.get(k), (int, float)) for k in ("st", "sz", "sn", "srn", "srz")):
            continue
        pos = {k: float(m[k]) for k in MOTORS + ("optic", "hv") if isinstance(m.get(k), (int, float))}
        shown = "  ".join(f"{k.upper()} {pos[k]:.3f}" for k in ("st", "sz", "sn", "srn", "srz") if k in pos)
        out.append({"title": f"{row['modified']}  {row['kind']}  {row['file']}\n      {shown}", "positions": pos})
        if len(out) >= limit:
            break
    return out


def choose_scan(parent, candidates):
    """The candidate (of previous_scans) the person picks from the list, or None."""
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle("From a previous scan")
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("Earlier scans with the stage positions (newest first). The positions where the "
                                      "stage was when it was measured go into the fields; nothing moves."))
    box = QtWidgets.QListWidget()
    for c in candidates:
        box.addItem(c["title"])
    box.setCurrentRow(0)
    box.itemDoubleClicked.connect(lambda _i: dialog.accept())
    layout.addWidget(box)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(720, 420)
    if dialog.exec_() != QtWidgets.QDialog.Accepted or box.currentRow() < 0:
        return None
    return candidates[box.currentRow()]


def add_read_buttons(qa, read_now, previous=None, choose=None):
    """A "Read the motors now" and a "From a previous scan..." button in each tab: the positions read from the motors,
    or those of a scan the person chooses (`previous()` -> candidates; `choose(candidates)`), into that tab's current
    position (Stage && Optics: its motor and optic fields; Rotate sample: 1. Current position)."""
    def read():
        try:
            return {k: v for k, v in (read_now() or {}).items() if v is not None}
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(qa, READ_NOW, f"The motors could not be read: {exc}")
            return None

    def earlier():
        try:
            candidates = previous() if previous is not None else []
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(qa, PREVIOUS, f"The scans could not be read: {exc}")
            return None
        if not candidates:
            QtWidgets.QMessageBox.information(qa, PREVIOUS, "No earlier scan with the stage positions in the data "
                                                            "folder.")
            return None
        picked = (choose or (lambda c: choose_scan(qa, c)))(candidates)
        return None if picked is None else dict(picked["positions"])

    def fill_stage(now, source):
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
            qa.goto.set_source("stage", source)

    def fill_rotation(now, rot=None):
        if not now:
            return
        rot = rot or qa.rotation
        rot.measured.set_value(dataclasses.replace(rot.measured.value(),
                                                   **{k: float(now[k]) for k in MOTORS if k in now}))
        if now.get("optic") is not None:
            rot.measured_optic.setValue(float(now["optic"]))

    def button(text, tip, action):
        b = QtWidgets.QPushButton(text)
        b.setToolTip(tip)
        b.clicked.connect(lambda *_: action())
        return b

    if getattr(qa, "quick", False):                     # Quick sample rotation (without pre-setup) only
        quick = qa.quick_rotation
        def read_quick():
            now = read()
            fill_rotation(now, quick)
            if now and getattr(qa, "on_found", None) is not None:   # the sample was found: keep its position?
                qa.on_found(qa)
        read_button = button(READ_NOW, "The stage and the optic as read from the beamline now, into 1. Current "
                             "position; then asks whether to save this sample position as a sample configuration",
                             read_quick)
        prev_button = button(PREVIOUS, "Choose an earlier scan: its stage positions go into 1. Current position "
                             "(nothing moves)", lambda: fill_rotation(earlier(), quick))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(read_button)
        row.addWidget(prev_button)
        quick.measured.parentWidget().layout().addLayout(row)
        qa.read_quick_button, qa.previous_quick_button = read_button, prev_button
        return

    stage_button = button(READ_NOW, "The stage, the optic and the photon energy as read from the beamline now, into "
                          "the fields", lambda: fill_stage(read(), "Stage & Optics (the motors as read now)"))
    stage_prev = button(PREVIOUS, "Choose an earlier scan: the positions of the stage when it was measured go into "
                        "the fields (nothing moves)",
                        lambda: fill_stage(earlier(), "Stage & Optics (positions of a previous scan)"))
    rotation_button = button(READ_NOW, "The stage and the optic as read from the beamline now, into 1. Current "
                             "position", lambda: fill_rotation(read()))
    rotation_prev = button(PREVIOUS, "Choose an earlier scan: its stage positions go into 1. Current position "
                           "(nothing moves)", lambda: fill_rotation(earlier()))
    for tab, buttons in ((qa.stage.motors, (stage_button, stage_prev)),
                         (qa.rotation.measured, (rotation_button, rotation_prev))):
        row = QtWidgets.QHBoxLayout()
        for b in buttons:
            row.addWidget(b)
        tab.parentWidget().layout().addLayout(row)
    qa.read_stage_button, qa.read_rotation_button = stage_button, rotation_button
    qa.previous_stage_button, qa.previous_rotation_button = stage_prev, rotation_prev


def action_bar(qa, actions: MoveMeasure, read_now=None):
    """The bottom of Targets & positions: the Go to panel (where, now / go to / change) and Go to position…."""
    panel = GotoPanel(qa, actions, read_now or actions.a.exp.positions)
    qa.move_button = panel.button
    qa.move_status = QtWidgets.QLabel("")
    qa.move_status.setWordWrap(True)
    return panel
