"""The AI assistant: a window of the main panel (not of ARPES viewer) that monitors everything under it.

Left: the prompt for an AI app (with options) and where the MCP settings are (set once).
Right: the agent's steps as they run, each with the motors it moved (Pause / Resume, STOP), and the journal.
Top: one line per card of the main panel (Data storage with the project connected, Current optics, Samples & devices,
Targets & positions - the positions its Go to position would send, or its quick sample rotation only -, ARPES viewer,
Data acquisition with a scan of another Data acquisition program (the scan lock of srv11 / srv12), Motor positions,
what waits for approval), refreshed every 1.5 s. The agent's moves and scans are not sent while Data acquisition
measures (here or on the other server) or Go to position moves (loop/experiment.py busy_elsewhere); the line "Agent"
says so.

The look is Python Control's (ui/look.py): page title, cards, the blue main button, the red STOP (owner, 2026-12-15).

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
    quick = "quick sample rotation only (no sample configuration); " if getattr(qa, "quick", False) else ""
    return f"{quick}go to ({text}): {values}" if values else f"{quick}go to: nothing yet"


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

        from . import look
        look.apply(self, self)

        # -- the cards, monitored ---------------------------------------------------
        mon, mon_box = look.card("Main panel", "Every card of the main panel, read every 1.5 s. The agent's moves and "
                                 "scans wait while Data acquisition measures or Go to position moves.")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(3)
        self.monitor = {}
        for row, (key, title) in enumerate((("data", "Data storage"), ("optics", "Current optics"),
                                            ("samples", "Samples & devices"), ("positions", "Targets & positions"),
                                            ("viewer", "ARPES viewer"), ("acquisition", "Data acquisition"),
                                            ("motors", "Motor positions"), ("agent", "Agent"))):
            head = look.label(title, "rowName")
            text = QtWidgets.QLabel()
            text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            text.setWordWrap(True)
            grid.addWidget(head, row, 0, QtCore.Qt.AlignTop)
            grid.addWidget(text, row, 1)
            self.monitor[key] = text
        grid.setColumnStretch(1, 1)
        mon_box.addLayout(grid)
        self.approvals = look.button("Waiting for approval …", "go",
                                     "Only in the agent window can a move or scan be approved.")
        self.approvals.clicked.connect(lambda: self.panel.positions.show_approvals())
        self.approvals.hide()
        mon_box.addWidget(self.approvals)

        # -- left: the prompt -----------------------------------------------------
        left, box = look.card("Prompt for an AI app",
                              "Tick what you want, Copy the prompt and paste it into your AI app (Claude, LM Studio "
                              "with a local model …). The agent then works on this experiment through the Beamtime "
                              "Assistant's MCP server; every move waits for your approval in the agent window, which "
                              "comes up by itself.")
        self.option_box = QtWidgets.QWidget()
        self.option_layout = QtWidgets.QVBoxLayout(self.option_box)
        self.option_layout.setContentsMargins(0, 0, 0, 0)
        self.option_layout.setSpacing(2)
        self.checks = {}
        self.prompt = QtWidgets.QPlainTextEdit()
        b_prompt = look.button("Copy the prompt", "go", "Copy it, then paste it into the AI app.")
        b_prompt.clicked.connect(lambda: self._copy(self.prompt.toPlainText()))
        self.mcp_note = look.label("", "muted")
        self.mcp_note.setWordWrap(True)
        self.mcp_note.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.status = look.label("", "muted")
        self.status.setWordWrap(True)
        box.addWidget(look.label("Options", "cardTitle"))
        box.addWidget(self.option_box)
        box.addWidget(look.label("Prompt", "cardTitle"))
        box.addWidget(self.prompt, 1)
        box.addWidget(b_prompt)
        box.addWidget(self.mcp_note)
        box.addWidget(self.status)

        # -- right: the agent's steps and the journal ---------------------------------
        watch, wl = look.card("The agent's steps", "Every step of the agent with the motors it moved; a click on a "
                                                   "row shows it in detail. The journal: everything, as it happens.")
        row = QtWidgets.QHBoxLayout()
        self.state = QtWidgets.QLabel("No step yet.")
        self.state.setWordWrap(True)
        self.pause_button = look.button("Pause the agent", "command",
                                        "Hold the agent's moves and scans (it may still read) to work by hand; "
                                        "Resume lets them through again.")
        self.pause_button.clicked.connect(self.toggle_pause)
        stop = look.button("STOP", "stop", "Stop the running scan and every axis now; what waits for approval is "
                                           "rejected.")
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
        columns.setSpacing(12)
        columns.addWidget(left, 4)
        columns.addWidget(watch, 6)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(12)
        outer.addWidget(look.title_bar("AI assistant", "Monitors every card of the main panel · moves and scans are "
                                       "approved in the agent window only"))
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
            self.status.setText(f"<span style='color:#b91c1c'>{r.get('error')}</span>")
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
            storage = "NOT connected · "
            if p.acq.connected():
                link = p.acq.link() if hasattr(p.acq, "link") else None
                storage = "connected (%s) · " % link.describe() if link is not None else "connected · "
        m["data"].setText(storage + a.data.path)
        m["optics"].setText(p.optic + (" (no optic: ZP, OSA and capillary parked; no focus steps)"
                                       if getattr(st, "no_optic", False) else ""))
        n = len(st.session.layout.samples) if p.placed else 0
        m["samples"].setText(f"plate {p.plate_key}; " + (f"{p.config_label}; " if p.config_label else "") + (
            f"done: {n} samples and devices; heights {'accurate' if a.heights_exact else 'by eye'}" if p.placed
            else "not done yet") + ("; window open" if p.samples is not None and p.samples.isVisible() else ""))
        m["viewer"].setText("starting …" if p._viewer_busy else "open, bridge connected" if p.viewer_up
                            else "not started")
        m["motors"].setText(("window open" if p.chamber.ctx.windows.get("panel:chamber") is not None
                             else "window closed") + "; source: " + p.chamber.backend.host)
        m["positions"].setText(f"{len(st.target_names())} targets; " + goto_line(p))
        acq = getattr(p, "acq", None)
        other = p.other_scan() if hasattr(p, "other_scan") else ""
        m["acquisition"].setText(("not on this PC (manual mode)" if acq is None else acq.facts()) +
                                 (f"; another program scans: {other}" if other else ""))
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
        import html
        r = self.call("steps", since=self.seen)
        if not r.get("ok"):
            self.state.setText(f"<span style='color:#c00'>{html.escape(str(r.get('error')))}</span>")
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
        import html
        if not 0 <= row < len(self.steps):
            return
        s = self.steps[row]
        motors = "".join(f"<tr><td>{html.escape(str(k))}</td><td align=right>{b:.4f}</td><td align=right>{a:.4f}</td>"
                         f"<td align=right>{a - b:+.4f}</td></tr>" for k, (b, a) in (s.get("moved") or {}).items())
        table = ("<table border=1 cellspacing=0 cellpadding=3><tr><th>motor</th><th>before</th><th>after</th>"
                 f"<th>change</th></tr>{motors}</table>" if motors else "No motor moved.")
        title = html.escape(f"{s['time']} — {s.get('action') or s['tool']}")
        args_html = html.escape(json.dumps(s.get("args"), default=str))
        summary_html = html.escape(str(s.get("summary")))
        state_html = html.escape(str(s.get("state")))
        target_html = html.escape(str(s.get("target")))
        self.detail.setHtml(f"<b>{title}</b> ({s.get('seconds', 0)} s)<br>"
                            f"Arguments: <code>{args_html}</code><br>"
                            f"Result: {summary_html}<br>State: {state_html}, target {target_html}"
                            f"<br><br>{table}")

    def toggle_pause(self):
        self._do("pause", paused=self.pause_button.text().startswith("Pause"))
        self.poll()

    def _do(self, action, **fields):
        import html
        r = self.call(action, **fields)
        self.status.setText(r.get("summary", "done") if r.get("ok") else
                            f"<span style='color:#c00'>{html.escape(str(r.get('error')))}</span>")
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
