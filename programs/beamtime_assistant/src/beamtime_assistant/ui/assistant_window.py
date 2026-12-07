"""The AI assistant: a window of the main panel (not of ARPES viewer) that monitors everything under it.

Left: the prompt for an AI app (with options) and where the MCP settings are (set once).
Right: the agent's steps as they run, each with the motors it moved (Pause / Resume, STOP), and the journal.
Top: one line per card of the main panel (Data storage, Current optics, Samples & devices, Targets & positions - the
positions its Go to position would send -, ARPES viewer, Data acquisition, Motor positions, what waits for approval),
refreshed every 1.5 s. The agent's moves and scans are not sent while Data acquisition measures or Go to position
moves (loop/experiment.py busy_elsewhere); the line "Agent" says so.

It asks `PositionsWindow.handle` (ui/chamber.py; the same requests ARPES viewer's buttons and
the MCP server send) in this process, so it does not depend on ARPES viewer being open.
"""
from __future__ import annotations

import json

from ._qt import QtCore, QtWidgets, Signal

TITLE = "AI assistant — Beamtime Assistant"


def goto_line(panel) -> str:
    """Targets & positions in one line: where its Go to position would go (the 'go to' row) and from which tab."""
    qa = getattr(panel, "targets", None)
    goto = getattr(qa, "goto", None) if qa is not None else None
    if goto is None:
        return "not opened yet"
    try:
        from .move_measure import AXIS_NAMES, positions_of
        target = positions_of(qa)
        text = goto.text
    except (RuntimeError, AttributeError):              # the window was closed meanwhile
        return "not opened yet"
    values = ", ".join(f"{AXIS_NAMES.get(k, k)} {v:.3f}" for k, v in target.items() if v is not None)
    return f"go to ({text}): {values}"


class _Bus(QtCore.QObject):
    entry = Signal(object)                              # a journal entry, from any thread


class AssistantWindow(QtWidgets.QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel, self.a = panel, panel.a
        self.setWindowTitle(TITLE)
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
        self.resize(1250, 820)
        self.seen, self.steps = 0, []

        # -- the cards, monitored ---------------------------------------------------
        mon = QtWidgets.QGroupBox("Main panel")
        grid = QtWidgets.QGridLayout(mon)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        self.monitor = {}
        for row, (key, title) in enumerate((("data", "Data storage"), ("optics", "Current optics"),
                                            ("samples", "Samples & devices"), ("positions", "Targets & positions"),
                                            ("viewer", "ARPES viewer"), ("acquisition", "Data acquisition"),
                                            ("motors", "Motor positions"), ("agent", "Agent"))):
            head = QtWidgets.QLabel(f"<b>{title}</b>")
            text = QtWidgets.QLabel()
            text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            text.setWordWrap(True)
            grid.addWidget(head, row, 0, QtCore.Qt.AlignTop)
            grid.addWidget(text, row, 1)
            self.monitor[key] = text
        grid.setColumnStretch(1, 1)
        self.approvals = QtWidgets.QPushButton("Waiting for approval …")
        self.approvals.setStyleSheet("font-weight: bold; background: #fff3b0; padding: 4px 10px;")
        self.approvals.setToolTip("Only in the agent window can a move or scan be approved.")
        self.approvals.clicked.connect(lambda: self.panel.positions.show_approvals())
        self.approvals.hide()
        grid.addWidget(self.approvals, len(self.monitor), 0, 1, 2)

        # -- left: the prompt -----------------------------------------------------
        intro = QtWidgets.QLabel(
            "Tick what you want, <b>Copy the prompt</b> and paste it into your AI app (Claude, LM Studio with a "
            "local model …). The agent then works on this experiment through the Beamtime Assistant's MCP server; "
            "every move waits for your approval in the agent window, which comes up by itself.")
        intro.setWordWrap(True)
        self.option_box = QtWidgets.QGroupBox("Options")
        self.option_layout = QtWidgets.QVBoxLayout(self.option_box)
        self.checks = {}
        self.prompt = QtWidgets.QPlainTextEdit()
        b_prompt = QtWidgets.QPushButton("Copy the prompt")
        b_prompt.setStyleSheet("font-weight: bold; padding: 6px 14px;")
        b_prompt.clicked.connect(lambda: self._copy(self.prompt.toPlainText()))
        self.mcp_note = QtWidgets.QLabel()
        self.mcp_note.setWordWrap(True)
        self.mcp_note.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.mcp_note.setStyleSheet("color: #666;")
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        left = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(left)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(intro)
        box.addWidget(self.option_box)
        box.addWidget(QtWidgets.QLabel("Prompt:"))
        box.addWidget(self.prompt, 1)
        box.addWidget(b_prompt)
        box.addWidget(self.mcp_note)
        box.addWidget(self.status)

        # -- right: the agent's steps and the journal ---------------------------------
        watch = QtWidgets.QGroupBox("The agent's steps")
        wl = QtWidgets.QVBoxLayout(watch)
        row = QtWidgets.QHBoxLayout()
        self.state = QtWidgets.QLabel("No step yet.")
        self.state.setWordWrap(True)
        self.pause_button = QtWidgets.QPushButton("Pause the agent")
        self.pause_button.setToolTip("Hold the agent's moves and scans (it may still read) to work by hand; "
                                     "Resume lets them through again.")
        self.pause_button.clicked.connect(self.toggle_pause)
        stop = QtWidgets.QPushButton("STOP")
        stop.setStyleSheet("font-weight: bold; color: white; background: #c62828; padding: 4px 14px;")
        stop.setToolTip("Stop the running scan and every axis now; what waits for approval is rejected.")
        stop.clicked.connect(lambda: self._do("stop"))
        row.addWidget(self.state, 1)
        row.addWidget(self.pause_button)
        row.addWidget(stop)
        wl.addLayout(row)
        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["time", "step", "target", "motors moved", "result"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        header = self.table.horizontalHeader()
        for col in (0, 1, 2):
            header.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.Interactive)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(3, 250)
        self.table.setWordWrap(True)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_step(r))
        self.detail = QtWidgets.QTextBrowser()
        self.journal = QtWidgets.QPlainTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setMaximumBlockCount(2000)
        self.journal.setPlaceholderText("The journal: everything that happens, as it happens.")
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self.detail, "Step in detail")
        tabs.addTab(self.journal, "Journal")
        split.addWidget(self.table)
        split.addWidget(tabs)
        split.setSizes([420, 220])
        wl.addWidget(split, 1)

        columns = QtWidgets.QHBoxLayout()
        columns.addWidget(left, 4)
        columns.addWidget(watch, 6)
        outer = QtWidgets.QVBoxLayout(self)
        outer.addWidget(mon)
        outer.addLayout(columns, 1)

        self._bus = _Bus()
        self._bus.entry.connect(self._journal_line)
        self._listener = lambda entry: self._bus.entry.emit(entry)
        self.a.journal.listeners.append(self._listener)
        for entry in self.a.journal.recent(40):
            self._journal_line(entry)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)

    # -- the workbench's answers, in this process ---------------------------------------
    def call(self, action: str, **fields) -> dict:
        try:
            out = self.panel.positions.handle(dict(fields, action=action))
            return dict(out, ok=out.get("ok", True))
        except Exception as exc:                          # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    # -- left ------------------------------------------------------------------------
    def options(self) -> list:
        return [k for k, c in self.checks.items() if c.isChecked()]

    def refresh(self):
        r = self.call("status")
        if not r.get("ok"):
            self.status.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
            return r
        if not self.checks:
            for o in r.get("options") or []:
                c = QtWidgets.QCheckBox(o["label"])
                c.setChecked(bool(o["on"]))
                c.toggled.connect(lambda _on: self._update_prompt())
                self.option_layout.addWidget(c)
                self.checks[o["key"]] = c
        self.prompt.setPlainText(r.get("prompt", ""))
        self._update_prompt()
        self.mcp_note.setText("MCP settings of the AI app (set once): " + str(r.get("mcp_file", "")))
        self.status.setText(f"Beamtime Assistant: {r.get('backend', '')}, data folder {r.get('data_folder', '')}.")
        return r

    def _update_prompt(self):
        r = self.call("prompt", options=self.options())
        if r.get("ok"):
            self.prompt.setPlainText(r["prompt"])
        if "log" in self.checks:
            self.call("log", on=self.checks["log"].isChecked())

    def _copy(self, text):
        QtWidgets.QApplication.clipboard().setText(text)
        self.status.setText("The prompt is on the clipboard: paste it into the AI app.")

    # -- the cards ---------------------------------------------------------------------
    def monitor_cards(self):
        p, a = self.panel, self.a
        st = a.stage
        m = self.monitor
        storage = ""
        if getattr(p, "acq", None) is not None and p.connection_required():
            storage = "connected · " if p.acq.connected() else "NOT connected · "
        m["data"].setText(storage + a.data.path)
        m["optics"].setText(p.optic + (" (no optic: ZP, OSA and capillary parked; no focus steps)"
                                       if getattr(st, "no_optic", False) else ""))
        n = len(st.session.layout.samples) if p.placed else 0
        m["samples"].setText(f"plate {p.plate_key}; " + (f"{p.config_label}; " if p.config_label else "") + (
            f"done: {n} samples and devices; heights {'accurate' if a.heights_exact else 'by eye'}" if p.placed
            else "not done yet") + ("; window open" if p.samples is not None and p.samples.isVisible() else ""))
        m["viewer"].setText("starting …" if p._viewer_busy else "open, bridge connected" if p.viewer_up
                            else "not started")
        m["motors"].setText("window open" if p.chamber.ctx.windows.get("panel:chamber") is not None
                            else "window closed" + "; source: " + p.chamber.backend.host)
        m["positions"].setText(f"{len(st.target_names())} targets; " + goto_line(p))
        acq = getattr(p, "acq", None)
        m["acquisition"].setText("not on this PC (manual mode)" if acq is None else acq.facts())
        waiting = a.proposals.pending()
        question = a.pending_question()
        agent = p.positions.agent
        last_step = self.steps[-1] if self.steps else None
        busy = a.exp.busy_elsewhere()
        m["agent"].setText(("paused; " if agent.paused else "") + (f"waits: {busy}; " if busy else "") + (
            f"last step {last_step['time']} {last_step.get('action') or last_step['tool']}" if last_step
            else "no step yet") + f"; autonomy {a.settings['autonomy']}")
        self.approvals.setVisible(bool(waiting or question))
        self.approvals.setText(f"Waiting for approval: {len(waiting)} move(s)/scan(s)" +
                               (", 1 question" if question else "") + " — open the agent window")

    def _journal_line(self, entry):
        keep = {k: v for k, v in entry.items() if k not in ("time", "type")}
        text = json.dumps(keep, default=str)
        self.journal.appendPlainText(f"{entry['time'][11:]}  {entry['type']}  {text[:300]}")

    # -- right -----------------------------------------------------------------------
    def poll(self):
        r = self.call("steps", since=self.seen)
        if not r.get("ok"):
            self.state.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
            return
        for step in r.get("steps") or []:
            self._add_row(step)
        self.seen = r.get("count", self.seen)
        paused = bool(r.get("paused"))
        self.pause_button.setText("Resume the agent" if paused else "Pause the agent")
        last = self.steps[-1] if self.steps else None
        words = "Paused: the agent's moves wait." if paused else "Running." if last else "No step yet."
        if last:
            words += f" Last: {last['time']} {last['action'] or last['tool']}."
        if r.get("log"):
            words += f" Log: {r.get('log_path')}"
        self.state.setText(words)
        self.monitor_cards()

    def _add_row(self, step):
        self.steps.append(step)
        row = self.table.rowCount()
        self.table.insertRow(row)
        motors = "\n".join(f"{k} {b:.4f} → {a:.4f}" for k, (b, a) in (step.get("moved") or {}).items())
        cells = (step["time"], step.get("action") or step["tool"], step.get("target") or "", motors or "–",
                 ("✓ " if step.get("ok") else "✗ ") + str(step.get("summary", "")))
        for col, text in enumerate(cells):
            item = QtWidgets.QTableWidgetItem(text)
            if col == 3 and motors:
                item.setForeground(QtCore.Qt.darkBlue)
            if col == 4 and not step.get("ok"):
                item.setForeground(QtCore.Qt.red)
            self.table.setItem(row, col, item)
        self.table.resizeRowToContents(row)
        self.table.scrollToBottom()

    def _show_step(self, row):
        if not 0 <= row < len(self.steps):
            return
        s = self.steps[row]
        motors = "".join(f"<tr><td>{k}</td><td align=right>{b:.4f}</td><td align=right>{a:.4f}</td>"
                         f"<td align=right>{a - b:+.4f}</td></tr>" for k, (b, a) in (s.get("moved") or {}).items())
        table = ("<table border=1 cellspacing=0 cellpadding=3><tr><th>motor</th><th>before</th><th>after</th>"
                 f"<th>change</th></tr>{motors}</table>" if motors else "No motor moved.")
        self.detail.setHtml(f"<b>{s['time']} — {s.get('action') or s['tool']}</b> ({s.get('seconds', 0)} s)<br>"
                            f"Arguments: <code>{json.dumps(s.get('args'), default=str)}</code><br>"
                            f"Result: {s.get('summary')}<br>State: {s.get('state')}, target {s.get('target')}"
                            f"<br><br>{table}")

    def toggle_pause(self):
        self._do("pause", paused=self.pause_button.text().startswith("Pause"))
        self.poll()

    def _do(self, action, **fields):
        r = self.call(action, **fields)
        self.status.setText(r.get("summary", "done") if r.get("ok") else
                            f"<span style='color:#c00'>{r.get('error')}</span>")
        return r

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.poll()
        self.timer.start(1500)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        if self._listener in self.a.journal.listeners:
            self.a.journal.listeners.remove(self._listener)
        super().closeEvent(event)
