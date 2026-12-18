"""The monitor window: what the person sees and decides while the assistant works.

    +-----------------------------------------------------------------------------------------------+
    | backend · autonomy [L0|L1|L2] · can act · data folder      [Session…] [Photo…] [Panels…] [STOP] |
    +---------------------+------------------------------------------+------------------------------+
    | State machine       | Latest judgment: figure                  | Waiting for approval          |
    |  GOTO ...           |                                          |  P3 Move ... [Approve][Reject]|
    | Targets x states    | verdict, why                             | details                       |
    | Positions now       |                                          |                               |
    +---------------------+------------------------------------------+------------------------------+
    | Conversation with the agent (model words, tool calls, questions)        [Send] [Next step]     |
    +-----------------------------------------------------------------------------------------------+

Everything the assistant does from other threads (runner, MCP) reaches the window through a Qt signal. Only here
can a proposal be approved or rejected, and the autonomy level changed.
"""
from __future__ import annotations

import json
import os
import threading

from ._qt import QtCore, QtGui, QtWidgets, Signal, application
from ..loop.experiment import STATES, StepError

STATE_ROWS = STATES


class Bridge(QtCore.QObject):
    event = Signal(str, object)


class CornerDialog(QtWidgets.QDialog):
    """Click the four sample-area corners of the plate photo, in QuickAlignment's order."""
    ORDER = ("1 top left (tab side)", "2 top right", "3 bottom right", "4 bottom left")

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Plate photo: click the 4 corners of the sample area")
        self.points = []
        self.pix = QtGui.QPixmap(path)
        self.scale = min(1.0, 900.0 / max(1, self.pix.width()), 700.0 / max(1, self.pix.height()))
        self.label = QtWidgets.QLabel()
        self.label.setPixmap(self.pix.scaled(int(self.pix.width() * self.scale), int(self.pix.height() * self.scale)))
        self.label.mousePressEvent = self._click
        self.info = QtWidgets.QLabel(f"Click corner {self.ORDER[0]} (front view: sample side, tab up).")
        undo = QtWidgets.QPushButton("Undo")
        undo.clicked.connect(self._undo)
        self.ok = QtWidgets.QPushButton("OK")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(self.info)
        box.addWidget(self.label)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(undo)
        row.addStretch(1)
        row.addWidget(self.ok)
        box.addLayout(row)

    def _click(self, ev):
        if len(self.points) >= 4:
            return
        self.points.append([round(ev.pos().x() / self.scale, 1), round(ev.pos().y() / self.scale, 1)])
        self._show()

    def _undo(self):
        if self.points:
            self.points.pop()
        self._show()

    def _show(self):
        img = self.pix.scaled(int(self.pix.width() * self.scale), int(self.pix.height() * self.scale))
        p = QtGui.QPainter(img)
        p.setPen(QtGui.QPen(QtGui.QColor("lime"), 2))
        for i, (x, y) in enumerate(self.points):
            p.drawEllipse(QtCore.QPointF(x * self.scale, y * self.scale), 5, 5)
            p.drawText(QtCore.QPointF(x * self.scale + 7, y * self.scale - 7), str(i + 1))
        p.end()
        self.label.setPixmap(img)
        n = len(self.points)
        self.info.setText("Four corners marked: OK." if n == 4 else f"Click corner {self.ORDER[n]}.")
        self.ok.setEnabled(n == 4)


class PanelDialog(QtWidgets.QDialog):
    """The Undulator / Beamline optics panels, read now (read only here: changes go through the agent and the
    approval queue)."""

    def __init__(self, assistant, parent=None):
        super().__init__(parent)
        self.a = assistant
        self.setWindowTitle("Undulator and Beamline optics")
        self.resize(900, 600)
        self.combo = QtWidgets.QComboBox()
        for p in assistant.panels.list():
            self.combo.addItem(p["title"], p["panel"])
        self.und = QtWidgets.QComboBox()
        groups = assistant.panels.undulator()
        g = next(iter(groups.values()), {"options": [], "selected": None})
        self.und.addItems(["(none)"] + g["options"])
        if g.get("selected"):
            self.und.setCurrentText(g["selected"])
        self.und.currentTextChanged.connect(self._select)
        refresh = QtWidgets.QPushButton("Read")
        refresh.clicked.connect(self.refresh)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Group", "Device", "State", "Values", "Set-points / commands"])
        self.table.horizontalHeader().setStretchLastSection(True)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.combo)
        top.addWidget(QtWidgets.QLabel("Undulator in use (given by the control room):"))
        top.addWidget(self.und)
        top.addStretch(1)
        top.addWidget(refresh)
        box = QtWidgets.QVBoxLayout(self)
        box.addLayout(top)
        box.addWidget(self.table)
        self.combo.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _select(self, text):
        if text == "(none)":
            return
        try:
            self.a.panels.select_undulator(text)
            self.a.journal.add("undulator", option=text, by="person")
        except Exception as exc:                               # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Undulator", str(exc))
        self.refresh()

    def refresh(self):
        data = self.a.panels.read(self.combo.currentData())
        self.table.setRowCount(len(data["devices"]))
        for i, d in enumerate(data["devices"]):
            vals = ", ".join(f"{k}={v}" for k, v in d["values"].items())
            acts = ", ".join(d["setpoints"]) + (" | " + ", ".join(d["commands"]) if d["commands"] else "")
            for k, text in enumerate((d["group"], f"{d['label']} ({d['device']})", d["state"], vals, acts)):
                self.table.setItem(i, k, QtWidgets.QTableWidgetItem(str(text)))
        self.table.resizeColumnsToContents()


class MonitorWindow(QtWidgets.QMainWindow):
    def __init__(self, assistant, runner=None):
        super().__init__()
        self.a = assistant
        self.runner = runner
        self.setWindowTitle("ANTARES Beamtime Assistant")
        self.resize(1500, 950)
        self.bridge = Bridge()
        self.bridge.event.connect(self._on_event)
        self._listeners = [
            (assistant.listeners, lambda kind, payload: self.bridge.event.emit(kind, payload)),
            (assistant.proposals.listeners, lambda p: self.bridge.event.emit("proposal", p)),
            (assistant.journal.listeners, lambda e: self.bridge.event.emit("journal", e)),
        ]
        for target_list, cb in self._listeners:
            target_list.append(cb)
        if runner is not None:
            runner.on_event = lambda kind, text: self.bridge.event.emit("runner_" + kind, text)
        self._build()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._refresh_status)
        self.timer.start(1500)
        self._refresh_all()

    # ------------------------------------------------------------------ layout
    def _build(self):
        from . import look
        a = self.a
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        self.info = look.label("", "muted")
        self.autonomy = QtWidgets.QComboBox()
        self.autonomy.addItems(["L0", "L1", "L2"])
        self.autonomy.setCurrentText(a.settings["autonomy"])
        self.autonomy.setToolTip("L0: advise only; L1: approve every move and scan; L2: automatic inside the "
                                 "envelope (configs/assistant.json), approve the rest")
        self.autonomy.currentTextChanged.connect(self._set_autonomy)
        b_folder = QtWidgets.QPushButton("Data folder…")
        b_folder.clicked.connect(self._choose_folder)
        b_session = QtWidgets.QPushButton("Session…")
        b_session.setToolTip("A plate prepared in QuickAlignment (File > Save)")
        b_session.clicked.connect(self._load_session)
        b_photo = QtWidgets.QPushButton("Photo…")
        b_photo.clicked.connect(self._register_photo)
        b_panels = QtWidgets.QPushButton("Undulator / optics…")
        b_panels.clicked.connect(lambda: PanelDialog(self.a, self).exec_())
        stop = look.button("STOP", "stop", "Stop the running scan and every axis now; what waits for approval is "
                                           "rejected.")
        stop.clicked.connect(self._stop)
        heading = QtWidgets.QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(look.label("Agent", "pageTitle", "Where the agent's moves, scans and questions wait for you: "
                                     "only here can they be approved, and the autonomy changed."))
        heading.addWidget(self.info)
        top.addLayout(heading)
        top.addSpacing(12)
        top.addWidget(look.label("Autonomy", "rowName"))
        top.addWidget(self.autonomy)
        top.addStretch(1)
        for b in (b_folder, b_session, b_photo, b_panels, stop):
            top.addWidget(b)

        # left: state machine, targets, positions
        self.states = QtWidgets.QListWidget()
        for s in STATE_ROWS:
            self.states.addItem(s)
        self.states.setMaximumWidth(260)
        self.states.setMinimumHeight(len(STATE_ROWS) * 22 + 8)
        self.state_text = QtWidgets.QLabel()
        self.state_text.setWordWrap(True)
        self.targets = QtWidgets.QTableWidget(0, 2)
        self.targets.setHorizontalHeaderLabels(["Target", "Done"])
        self.targets.horizontalHeader().setStretchLastSection(True)
        self.positions = QtWidgets.QLabel()
        self.positions.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.positions.setObjectName("mono")
        lw, left = look.card("State machine", "The steps of the experiment, the current one highlighted; then the "
                                              "targets with what is done, and the positions now.")
        left.addWidget(self.states)
        left.addWidget(self.state_text)
        left.addWidget(look.label("Targets", "cardTitle"))
        left.addWidget(self.targets)
        left.addWidget(look.label("Now", "cardTitle"))
        left.addWidget(self.positions)
        lw.setMaximumWidth(330)

        # centre: the latest judgment
        self.figure = QtWidgets.QLabel("No judgment yet.")
        self.figure.setAlignment(QtCore.Qt.AlignCenter)
        self.figure.setMinimumSize(600, 380)
        self.verdict = QtWidgets.QLabel()
        self.verdict.setWordWrap(True)
        self.figure.setObjectName("muted")
        cw, centre = look.card("Latest judgment", "The last image the agent judged, with its verdict.")
        centre.addWidget(self.figure, 1)
        centre.addWidget(self.verdict)

        # right: approvals
        self.pending = QtWidgets.QListWidget()
        self.pending.currentRowChanged.connect(self._show_proposal)
        self.detail = QtWidgets.QTextBrowser()
        self.reason = QtWidgets.QLineEdit()
        self.reason.setPlaceholderText("reason (optional, told to the agent)")
        manual = self.a.beamline.manual
        approve = QtWidgets.QPushButton("Done (I did it by hand)" if manual else "Approve")
        if manual:
            approve.setToolTip("Manual mode: press when the positions are set (or the scan is measured) on the "
                               "beamline PC. Nothing is sent from this PC.")
        approve.setObjectName("go")
        approve.clicked.connect(lambda: self._decide(True))
        reject = QtWidgets.QPushButton("Not done (reject)" if manual else "Reject")
        reject.clicked.connect(lambda: self._decide(False))
        rw, right = look.card("To do by hand, then Done" if manual else "Waiting for approval",
                              "A click on a line shows what it would do; Approve sends it (through the safety checks), "
                              "Reject tells the agent, with the reason if one is typed.")
        right.addWidget(self.pending, 1)
        right.addWidget(self.detail, 2)
        right.addWidget(self.reason)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(approve)
        row.addWidget(reject)
        right.addLayout(row)
        rw.setMaximumWidth(420)

        mid = QtWidgets.QSplitter()
        mid.setHandleWidth(10)
        mid.addWidget(lw)
        mid.addWidget(cw)
        mid.addWidget(rw)
        mid.setStretchFactor(1, 1)

        # bottom: conversation
        self.chat = QtWidgets.QTextBrowser()
        self.input = QtWidgets.QLineEdit()
        self.input.setPlaceholderText("Talk to the agent, or answer its question …")
        self.input.returnPressed.connect(self._send)
        send = QtWidgets.QPushButton("Send")
        send.clicked.connect(self._send)
        self.auto = QtWidgets.QCheckBox("auto-continue")
        self.auto.setToolTip("When the model stops while the loop is not finished and nothing waits for you, tell "
                             "it to continue.")
        self.auto.toggled.connect(lambda f: setattr(self.runner, "auto_continue", f) if self.runner else None)
        self.pause = QtWidgets.QCheckBox("pause agent")
        self.pause.toggled.connect(lambda f: self.runner.pause(f) if self.runner else None)
        step = QtWidgets.QPushButton("Next step (no model)")
        step.setToolTip("Run the first suggestion of the state machine yourself (works without a model)")
        step.clicked.connect(self._next_step)
        bw, bottom = look.card("Conversation", "The model's words, its tool calls and its questions; type to talk "
                                               "to the agent or to answer it.")
        bottom.addWidget(self.chat, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(send)
        row.addWidget(self.auto)
        row.addWidget(self.pause)
        row.addWidget(step)
        bottom.addLayout(row)

        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        split.setHandleWidth(10)
        split.addWidget(mid)
        split.addWidget(bw)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        box = QtWidgets.QVBoxLayout()
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(12)
        box.addLayout(top)
        box.addWidget(split, 1)
        w = QtWidgets.QWidget()
        w.setLayout(box)
        look.apply(self, w)
        self.setCentralWidget(w)
        if self.runner is None:
            self.auto.setEnabled(False)
            self.pause.setEnabled(False)

    # ------------------------------------------------------------------ events
    def _on_event(self, kind, payload):
        if kind in ("state", "stop"):
            self._refresh_all()
            if kind == "stop":
                self._say("system", "STOP sent: " + json.dumps(payload))
        elif kind == "judgment":
            self._show_judgment(payload)
            self._refresh_all()
        elif kind == "proposal":
            self._refresh_pending()
            if payload.status == "pending":
                self.raise_()
                self.activateWindow()
        elif kind == "question":
            choices = f"  [{' / '.join(payload.choices)}]" if payload.choices else ""
            self._say("question", payload.text + choices)
            self.input.setFocus()
        elif kind == "runner_assistant":
            self._say("agent", payload)
        elif kind == "runner_tool":
            self._say("tool", payload)
        elif kind == "runner_error":
            self._say("error", payload)
        elif kind == "positions":
            self._reading_pos = False
            self._show_positions(payload)

    def _say(self, who, text):
        colours = {"agent": "#03c", "you": "#000", "tool": "#777", "error": "#c00", "question": "#b50",
                   "system": "#555"}
        esc = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
        self.chat.append(f"<span style='color:{colours.get(who, '#000')}'><b>{who}:</b> {esc}</span>")

    # ------------------------------------------------------------------ refresh
    def _show_positions(self, pos):
        a = self.a
        ok, why = a.beamline.can_act()
        self.info.setText(f"<b>{a.beamline.backend_name}</b> · {'can act' if ok else 'read only: ' + why} · "
                          f"data: {a.data.path}")
        self.positions.setText("\n".join(f"{k:6s} {v:10.4f}" if isinstance(v, float) else f"{k:6s} {v}"
                                         for k, v in (pos or {}).items()))

    def _refresh_status(self):
        if getattr(self, "_reading_pos", False):
            return
        self._reading_pos = True

        def _work():
            try:
                pos = self.a.beamline.positions()
            except Exception:                                  # noqa: BLE001
                pos = {}
            try:
                self.bridge.event.emit("positions", pos)
            except RuntimeError:
                pass
        import threading
        threading.Thread(target=_work, name="monitor-positions", daemon=True).start()

    def _refresh_all(self):
        exp = self.a.exp
        for i, s in enumerate(STATE_ROWS):
            item = self.states.item(i)
            item.setBackground(QtGui.QColor("#dbeafe") if s == exp.state else QtGui.QColor("white"))
        snap = exp.snapshot()
        self.state_text.setText(f"<b>{exp.state}</b> {snap['target'] or ''} — {snap['state_means']} "
                                f"(tries {snap['tries_in_this_state']}/{snap['max_tries']})")
        targets = self.a.stage.targets
        self.targets.setRowCount(len(targets))
        for i, t in enumerate(targets):
            mark = "▶ " if t == exp.target else ""
            self.targets.setItem(i, 0, QtWidgets.QTableWidgetItem(mark + t))
            self.targets.setItem(i, 1, QtWidgets.QTableWidgetItem(", ".join(exp.done.get(t, []))))
        self._refresh_pending()
        self._refresh_status()

    def _refresh_pending(self):
        self.pending.clear()
        self._pending = self.a.proposals.pending()
        for p in self._pending:
            self.pending.addItem(f"{p.id}  {p.title}")
        if self._pending:
            self.pending.setCurrentRow(0)
        else:
            self.detail.clear()

    def _show_proposal(self, row):
        if 0 <= row < len(getattr(self, "_pending", [])):
            p = self._pending[row]
            d = dict(p.details)
            head = ""
            if d.get("by_hand"):                        # manual mode: the instruction and the table first
                head = d.pop("by_hand") + "\n\n"
                tp = d.pop("target_positions", None)
                if tp:
                    head += "Set these positions:\n" + "\n".join(f"  {k.upper():6s} {v:.4f}" for k, v in tp.items()) \
                        + "\n\n"
            self.detail.setPlainText(f"{p.title}\n\n{head}" + json.dumps(d, indent=1, default=str))

    def _show_judgment(self, j):
        if j.get("figure") and os.path.exists(j["figure"]):
            pix = QtGui.QPixmap(j["figure"])
            self.figure.setPixmap(pix.scaled(self.figure.size(), QtCore.Qt.KeepAspectRatio,
                                             QtCore.Qt.SmoothTransformation))
        self.verdict.setText(f"<b>{j.get('judgment')}</b> of {j.get('target')}: <b>{j.get('verdict')}</b> — "
                             f"{j.get('why')}")

    # ------------------------------------------------------------------ actions of the person
    def _decide(self, approve: bool):
        row = self.pending.currentRow()
        if not (0 <= row < len(self._pending)):
            return
        p = self._pending[row]
        try:
            self.a.proposals.decide(p.id, approve, "person", self.reason.text().strip())
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Approval", str(exc))
        self.reason.clear()
        self._refresh_pending()

    def _set_autonomy(self, level):
        self.a.settings["autonomy"] = level
        self.a.journal.add("autonomy", level=level, by="person")

    def _stop(self):
        self.a.stop()
        if self.runner:
            self.pause.setChecked(True)

    def _send(self):
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._say("you", text)
        q = self.a.pending_question()
        if q is not None:
            self.a.answer(q.id, text)
            return
        self.a.journal.add("person", text=text)
        if self.runner is not None:
            self.runner.send(text)
        else:
            self._say("system", "No model runner in this window (MCP mode, or no model): the client talks to the "
                                "assistant. Use 'Next step' to run the state machine yourself.")

    def _next_step(self):
        acts = self.a.exp.next_actions()
        if not acts:
            return
        act = acts[0]
        args = {k: v for k, v in act["args"].items() if not str(v).startswith("<")}
        if act["action"] in ("ask_user", "set_orientation_goal", "load_session", "register_photo"):
            self._say("system", f"Next step needs you: {act['why']}")
            return
        self._say("system", f"running {act['action']} — {act['why']}")

        def work():
            try:
                out = self.a.exp.run(act["action"], **args)
                self.bridge.event.emit("runner_tool", f"{act['action']} -> {json.dumps(out, default=str)[:400]}")
            except StepError as exc:
                self.bridge.event.emit("runner_error", str(exc))
            except Exception as exc:                            # noqa: BLE001
                self.bridge.event.emit("runner_error", f"{type(exc).__name__}: {exc}")
        threading.Thread(target=work, daemon=True).start()

    def _choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Data folder", self.a.data.path)
        if path:
            self.a.data.set(path)
            self.a.journal.add("data_folder", path=path, by="person")
            self._refresh_status()

    def _load_session(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "QuickAlignment session", "", "Session (*.json)")
        if path:
            try:
                out = self.a.exp.run("load_session", path=path)
                self._say("system", f"Session loaded: samples {out.get('samples')}")
            except Exception as exc:                            # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Session", str(exc))
            self._refresh_all()

    def _register_photo(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Plate photo", "", "Images (*.png *.jpg *.jpeg *.tif)")
        if not path:
            return
        dlg = CornerDialog(path, self)
        if dlg.exec_() and len(dlg.points) == 4:
            try:
                out = self.a.exp.run("register_photo", path=path, corners_px=dlg.points)
                self._say("system", f"Photo registered: {out.get('pixels_per_mm')} px/mm {out.get('warnings')}")
            except Exception as exc:                            # noqa: BLE001
                QtWidgets.QMessageBox.warning(self, "Photo", str(exc))

    def closeEvent(self, ev):
        self.timer.stop()
        for target_list, cb in getattr(self, "_listeners", ()):
            try:
                target_list.remove(cb)
            except ValueError:
                pass
        self._listeners = []
        if self.runner:
            self.runner.stop()
        super().closeEvent(ev)


def run_window(assistant, with_runner: bool = True) -> int:
    app = application()
    runner = None
    if with_runner:
        from ..agent.runner import Runner
        runner = Runner(assistant)
    win = MonitorWindow(assistant, runner)
    if runner is not None:
        runner.start()
    win.show()
    return app.exec_()
