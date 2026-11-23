"""The Beamtime Assistant inside ARPES viewer's process (experimental version, started by viewer_app.py).

Nothing of ARPES viewer is edited; after its modules are imported and before its window is built:

* the launcher: no "Load data..." (Quick add, with Rename, Save and Remove beside it), one Tools column
  (viewer_app.py trims its table), the foot only "ARPES viewer — experimental version";
* the SPEM window (spatial map) gets "Go to the cursor", the map window (constant-energy contour) "Line →
  SRn" (a line drawn with Plot tools, along or across the slit) and "Cursor → lens axis", on a row of their own
  above ARPES viewer's top row;
* no auto-saved copies of computed datasets (no session folder, no recovery offered); closing ARPES viewer asks
  first and tells the main panel (the other windows stay open; the main panel's closing closes ARPES viewer);
* under "AI assistant...", two grey buttons bring up the workbench's windows: Motor positions and the
  Beamtime Assistant's window (targets and next positions);
* "AI assistant..." opens the Beamtime Assistant's panel: the prompt for an AI app (with options: experiment log,
  experiment update, ask before each target), and the agent's steps with the motors each one moved.

A button sends one request to the workbench (ui/workbench_link.py), which holds the plate, the stage model and
Motor positions; the answer (the next positions) is shown here and written into Motor positions.
Only PyQt5 and the standard library are used here: the workbench does the computing.
"""
from __future__ import annotations

import json
import math
import os
import socket

from PyQt5 import QtCore, QtWidgets

ENV = "BTA_WORKBENCH"
TITLE = "ARPES viewer — experimental version"
TIMEOUT_S = 60.0


# --------------------------------------------------------------------------------------------- the workbench
def ask(action: str, timeout: float = TIMEOUT_S, **fields) -> dict:
    """One request to the workbench; {"ok": False, "error": ...} when it cannot be reached."""
    where = os.environ.get(ENV, "")
    try:
        host, port, token = where.split(":", 2)
        port = int(port)
    except ValueError:
        return {"ok": False, "error": "Not connected to the Beamtime Assistant: start ARPES viewer from the "
                                      "workbench (Open ARPES viewer)."}
    request = dict(fields, action=action, token=token)
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(json.dumps(request).encode("utf-8") + b"\n")
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"The Beamtime Assistant did not answer ({exc}). Is the workbench open?"}
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()


class ResultDialog(QtWidgets.QDialog):
    """The next positions, beside the window they were asked from (one per window, reused)."""

    def __init__(self, parent):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle("Beamtime Assistant — next positions")
        self.resize(560, 520)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.text = QtWidgets.QTextBrowser()
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(self.note)
        box.addWidget(self.text, 1)

    def show_reply(self, reply: dict):
        if reply.get("ok"):
            self.note.setText(reply.get("summary") or "")
            self.text.setHtml(reply.get("html") or "")
        else:
            self.note.setText("")
            self.text.setHtml(f"<span style='color:#c00'>{reply.get('error', 'failed')}</span>")
        self.show()
        self.raise_()


def show_reply(window, reply: dict):
    dialog = getattr(window, "_bta_result", None)
    if dialog is None:
        dialog = window._bta_result = ResultDialog(window)
    dialog.show_reply(reply)
    return dialog


def _path(window):
    return getattr(window.data, "path", None) or ""


def _entry(window):
    return getattr(window.data, "entry", None)


# --------------------------------------------------------------------------------------------- SPEM window
def cursor_position(window) -> tuple[float, float]:
    """The SPEM window's cursor (the readout cursor of the spatial map), (x, y) in the scan's coordinates."""
    s = window.data.scan
    row, col = window._pixel
    return float(s.x[col]), float(s.y[row])


def goto_cursor(window):
    x, y = cursor_position(window)
    return show_reply(window, ask("goto", path=_path(window), entry=_entry(window), x=x, y=y))


# --------------------------------------------------------------------------------------------- map window
LINE_KINDS = ("vertical", "horizontal", "angled")


def drawn_line(window):
    """The line drawn on the contour with Plot tools: the one selected in Plot tools, else the last drawn.
    Returns two points (deflector, slit) in degrees, or None."""
    guides = [g for g in (getattr(window.view, "_plot_guides", None) or []) if g.kind in LINE_KINDS]
    dialog = getattr(window, "_plot_tools_dialog", None)
    picked = dialog.selected() if dialog is not None else None
    guide = picked if picked is not None and picked.kind in LINE_KINDS else (guides[-1] if guides else None)
    if guide is None:
        return None
    a = math.radians(guide.line_angle())
    x, y = float(guide.x), float(guide.y)
    return (x, y), (x + math.cos(a), y + math.sin(a))


def line_to_srn(window, across: bool = False):
    line = drawn_line(window)
    if line is None:
        return show_reply(window, {"ok": False, "error":
                                   "Draw a line on the contour first: Plot tools → Line at an angle (or a vertical "
                                   "/ horizontal line), along the high-symmetry direction to turn "
                                   f"{'across' if across else 'along'} the slit; then press again."})
    p1, p2 = line
    return show_reply(window, ask("direction", path=_path(window), entry=_entry(window), p1=list(p1),
                                  p2=list(p2), across=bool(across)))


def cursor_to_axis(window):
    pos = window.readout_position()
    if pos is None:
        return show_reply(window, {"ok": False, "error": "Switch on the contour's readout cursor and put it on the "
                                                         "point; then press again."})
    return show_reply(window, ask("axis", path=_path(window), entry=_entry(window), cursor=[pos[0], pos[1]]))


def beamline_buttons(window, windows_module) -> list:
    """The Beamtime Assistant's buttons of a viewer window (none for other windows)."""
    style = "font-weight: bold; color: #8a4b00;"
    if type(window) is windows_module.SpatialScanWindow:
        b = QtWidgets.QPushButton("Go to the cursor ▶")
        b.setStyleSheet(style)
        b.setToolTip("Beamtime Assistant: the point under the cursor at PIX = PIY = 150 µm, in focus. The "
                     "positions are written into Motor positions.")
        b.clicked.connect(lambda *_: goto_cursor(window))
        return [b]
    if isinstance(window, windows_module.ContourWindow):
        line = QtWidgets.QToolButton()
        line.setText("Line → SRn")
        line.setStyleSheet(style)
        line.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        line.setToolTip("Beamtime Assistant: the SRn that turns the line drawn with Plot tools (e.g. along Γ-K) "
                        "along or across the analyser slit, and the positions after the turn.")
        menu = QtWidgets.QMenu(line)
        menu.addAction("Turn the line along the slit", lambda: line_to_srn(window, False))
        menu.addAction("Turn the line across the slit", lambda: line_to_srn(window, True))
        line.setMenu(menu)
        axis = QtWidgets.QPushButton("Cursor → lens axis")
        axis.setStyleSheet(style)
        axis.setToolTip("Beamtime Assistant: SRz (or SRn and SRz) that bring the point under the readout cursor to "
                        "the lens axis.")
        axis.clicked.connect(lambda *_: cursor_to_axis(window))
        return [line, axis]
    return []


# --------------------------------------------------------------------------------------------- AI assistant
class AssistantPanel(QtWidgets.QDialog):
    """The Beamtime Assistant's AI assistant. Left: the prompt for the AI app (with options) and where the MCP
    settings are (set once). Right: the agent's steps as the workbench runs them, each with the motors it moved;
    Pause / Resume, STOP."""

    def __init__(self, app_module=None, parent=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle("AI assistant — Beamtime Assistant")
        self.resize(1180, 760)
        self.seen = 0
        self.steps = []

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

        # -- right: the agent's steps ------------------------------------------------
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
        split.addWidget(self.table)
        split.addWidget(self.detail)
        split.setSizes([460, 200])
        wl.addWidget(split, 1)

        columns = QtWidgets.QHBoxLayout(self)
        columns.addWidget(left, 4)
        columns.addWidget(watch, 6)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)

    # -- left ------------------------------------------------------------------------
    def options(self) -> list:
        return [k for k, c in self.checks.items() if c.isChecked()]

    def refresh(self):
        r = ask("status", timeout=10)
        if not r.get("ok"):
            self.status.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
            return r
        if not self.checks:
            for o in r.get("options") or []:
                c = QtWidgets.QCheckBox(o["label"])
                c.setChecked(bool(o["on"]))
                c.toggled.connect(lambda _on, key=o["key"]: self._option_changed(key))
                self.option_layout.addWidget(c)
                self.checks[o["key"]] = c
        self.prompt.setPlainText(r.get("prompt", ""))
        self._update_prompt()
        self.mcp_note.setText("MCP settings of the AI app (set once): " + str(r.get("mcp_file", "")))
        self.status.setText(f"Beamtime Assistant: {r.get('backend', '')}, data folder {r.get('data_folder', '')}.")
        return r

    def _option_changed(self, key):
        self._update_prompt()

    def _update_prompt(self):
        r = ask("prompt", options=self.options(), timeout=10)
        if r.get("ok"):
            self.prompt.setPlainText(r["prompt"])
        if "log" in self.checks:
            ask("log", on=self.checks["log"].isChecked(), timeout=10)

    def _copy(self, text):
        QtWidgets.QApplication.clipboard().setText(text)
        self.status.setText("The prompt is on the clipboard: paste it into the AI app.")

    # -- right -----------------------------------------------------------------------
    def poll(self):
        r = ask("steps", since=self.seen, timeout=5)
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
        paused = self.pause_button.text().startswith("Pause")
        self._do("pause", paused=paused)
        self.poll()

    def _do(self, action, **fields):
        r = ask(action, **fields)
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


_PANEL = []


def open_assistant(app_module=None):
    if not _PANEL:
        _PANEL.append(AssistantPanel(app_module, getattr(app_module, "win", None)))
    panel = _PANEL[0]
    panel.show()
    panel.raise_()
    panel.activateWindow()
    return panel


# --------------------------------------------------------------------------------------------- the launcher
def _layout_of(widget, layout):
    """The layout (inside `layout`) that holds `widget`."""
    for i in range(layout.count()):
        inner = layout.itemAt(i).layout()
        if inner is None:
            continue
        if inner.indexOf(widget) >= 0:
            return inner
        found = _layout_of(widget, inner)
        if found is not None:
            return found
    return None


WINDOWS = (("chamber", "Motor positions...",
            "Python Control's Motor positions (read only): the positions of the file, and the next ones in "
            "its set-point fields."),
           ("positions", "Targets && positions...",
            "The Beamtime Assistant's window: the target and its first position, what to do next, the last answer."))


def add_window_buttons(ui):
    """Under AI assistant..., in its format but always grey: the workbench's two windows."""
    from arpes_viewer.ui.common.assistant import light_style
    layout = ui.ToolPanel.layout()
    at = layout.indexOf(ui.AssistantButton)
    ui.WorkbenchButtons = {}
    for i, (which, text, tip) in enumerate(WINDOWS):
        b = QtWidgets.QPushButton(text, ui.ToolPanel)
        b.setStyleSheet(light_style("idle"))
        b.setToolTip(tip)
        b.clicked.connect(lambda _=False, w=which, button=b: show_workbench_window(w, button))
        layout.insertWidget(at + 1 + i, b)
        ui.WorkbenchButtons[which] = b


def show_workbench_window(which: str, button=None):
    r = ask("show", window=which, timeout=10)
    if not r.get("ok") and button is not None:
        QtWidgets.QMessageBox.information(button.window(), "Beamtime Assistant", r.get("error", "failed"))
    return r


def adapt_launcher(ui, window):
    """The launcher, once built: Quick add (with Rename, Save, Remove beside it), one Tools column, a short foot."""
    window.setWindowTitle(TITLE)
    ui.LoadDataButton.hide()
    ui.OpenAutosaveButton.hide()                      # no auto-saved copies in this version
    row = _layout_of(ui.PickFilesButton, ui.MainPanel.layout())
    if row is not None:
        at = row.indexOf(ui.ClearListButton)
        for i, name in enumerate(("rename", "save", "remove")):
            button = ui.DatasetButtons[name]
            row.insertWidget(at + i, button)
    ui.AboutLabel.setText(f"<b>{TITLE}</b>")
    ui.AboutLabel.setToolTip("")
    if ui.ToolTabs.count() == 1:
        ui.ToolTabs.tabBar().hide()
    add_window_buttons(ui)
    ui.AssistantButton.setText("AI assistant...")
    ui.AssistantButton.setToolTip("The prompt for an AI app (the Beamtime Assistant's agent) and the agent's "
                                  "steps, with the motors each one moved.")


class AgentLight:
    """The AI assistant button's colour, from the Beamtime agent's steps (ARPES viewer's own light followed its own
    agent): grey no step for 2 minutes, green working, yellow paused, red its last step failed."""

    def __init__(self, button):
        from arpes_viewer.ui.common.assistant import light_style
        self.button, self.style, self.state = button, light_style, None
        self.timer = QtCore.QTimer(button)
        self.timer.timeout.connect(self.update)
        self.timer.start(2000)
        self.update()

    def update(self):
        r = ask("steps", since=10 ** 9, timeout=3) if os.environ.get(ENV) else {}
        state, words = "idle", "the agent has not run a step for a while"
        if r.get("ok"):
            last = r.get("last") or {}
            if r.get("paused"):
                state, words = "paused", "paused: its moves wait, you work by hand"
            elif last and last.get("age_s", 1e9) < 120:
                state, words = ("running", "working") if last.get("ok") else ("error", "its last step failed")
        if state != self.state:
            self.button.setStyleSheet(self.style(state))
            self.state = state
        self.button.setToolTip("The prompt for an AI app and the agent's steps, with the motors each one moved."
                               f"\n\nThe agent: {words}.")
        return state


def install(main_window_module, app_module, windows_module):
    """Patch ARPES viewer's modules (in memory) before its window is built."""
    setup = main_window_module.Ui_MainWindow.setupUi

    def setupUi(self, window):
        setup(self, window)
        adapt_launcher(self, window)
    main_window_module.Ui_MainWindow.setupUi = setupUi
    app_module.open_assistant = lambda *_: open_assistant(app_module)
    from arpes_viewer.ui.common import assistant as viewer_assistant
    viewer_assistant.install_status_light = lambda app, button: setattr(app, "_status_light", AgentLight(button))

    build = windows_module.ViewerWindow.build_toolbar

    def build_toolbar(self, extra_widgets=()):
        out = build(self, extra_widgets)
        buttons = beamline_buttons(self, windows_module)
        if buttons:                                   # a row of their own, above ARPES viewer's top row
            row = QtWidgets.QWidget()
            row.setObjectName("BeamtimeRow")
            lay = QtWidgets.QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 2)
            lay.addWidget(QtWidgets.QLabel("<b>Beamtime Assistant:</b>"))
            for b in buttons:
                lay.addWidget(b)
            lay.addStretch(1)
            self.root.insertWidget(0, row)
            self.beamtime_buttons = buttons
        return out
    windows_module.ViewerWindow.build_toolbar = build_toolbar
    experiment_session(app_module, main_window_module)


CLOSE_TEXT = ("Closing ARPES viewer closes its windows and the AI assistant. The main panel, Motor positions and "
              "Targets & positions stay open (ARPES viewer opens again from the main panel).\n\nClose ARPES viewer?")


def experiment_session(app_module, main_window_module):
    """This version keeps no auto-saved copies (nothing is written to a session folder, no recovery is offered),
    and closing it is asked first (then the main panel is told)."""
    app_module.autosave = lambda data, name: None
    app_module.offer_recovery = lambda: None
    confirm = app_module.confirm_close

    def confirm_close() -> bool:
        answer = QtWidgets.QMessageBox.question(
            getattr(app_module, "win", None), "Close ARPES viewer", CLOSE_TEXT,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if answer != QtWidgets.QMessageBox.Yes:
            return False
        if not confirm():                             # computed datasets not saved: ARPES viewer's own question
            return False
        ask("viewer_closed", timeout=5)
        return True
    app_module.confirm_close = confirm_close
