"""The Beamtime Assistant inside ARPES viewer's process (experimental version, started by viewer_app.py).

Nothing of ARPES viewer is edited; after its modules are imported and before its window is built:

* the launcher: no "Load data..." (Quick add, with Rename, Save and Remove beside it), one Tools column
  (viewer_app.py trims its table), the foot only "ARPES viewer — experimental version";
* the SPEM window (spatial map) gets "Go to the cursor", the map window (constant-energy contour) "Line →
  SRn" (a line drawn with Plot tools, along or across the slit) and "Cursor → lens axis", on a row of their own
  above ARPES viewer's top row;
* no auto-saved copies of computed datasets (no session folder, no recovery offered); closing ARPES viewer asks
  first, and ends the experiment's assistance (the workbench closes with it);
* under "AI assistant...", two grey buttons bring up the workbench's windows: Motor positions and the
  Beamtime Assistant's window (targets and next positions);
* "AI assistant..." opens the Beamtime Assistant's panel: the agent's window, the prompt / MCP settings for an AI
  app, and ARPES viewer's own monitor of the agent's steps.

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
    """The Beamtime Assistant's AI assistant: on the left the agent and an AI app (MCP); on the right ARPES viewer's
    own monitor of the agent's steps ("Watch and step in" of its AI assistant, the same widgets)."""

    def __init__(self, app_module=None, parent=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle("AI assistant — Beamtime Assistant")
        self.resize(1180, 760)
        intro = QtWidgets.QLabel(
            "The agent runs the alignment loop (go to a target, coarse and piezo SPEM, focus, orientation, "
            "measure). Every move and scan waits for approval in the agent's window.")
        intro.setWordWrap(True)

        agent_box = QtWidgets.QGroupBox("1. The agent — state machine and the local model")
        b_agent = QtWidgets.QPushButton("Open the agent's window…")
        b_agent.setToolTip("The workbench's agent window: state machine, judgments, approvals, the conversation "
                           "with the local model.")
        b_agent.clicked.connect(lambda: self._do("agent"))
        lay = QtWidgets.QVBoxLayout(agent_box)
        lay.addWidget(b_agent)

        app_box = QtWidgets.QGroupBox("2. An AI app (Claude, an MCP app …) — the Beamtime Assistant's MCP server")
        self.mcp = QtWidgets.QPlainTextEdit()
        self.mcp.setReadOnly(True)
        self.mcp.setMaximumHeight(170)
        self.prompt = QtWidgets.QPlainTextEdit()
        b_mcp = QtWidgets.QPushButton("Copy the MCP settings")
        b_mcp.clicked.connect(lambda: self._copy(self.mcp.toPlainText(), "MCP settings"))
        b_prompt = QtWidgets.QPushButton("Copy the prompt")
        b_prompt.clicked.connect(lambda: self._copy(self.prompt.toPlainText(), "prompt"))
        al = QtWidgets.QVBoxLayout(app_box)
        al.addWidget(QtWidgets.QLabel("Add the server to the AI app's MCP settings:"))
        al.addWidget(self.mcp)
        al.addWidget(b_mcp)
        al.addWidget(QtWidgets.QLabel("Paste this prompt into the AI app:"))
        al.addWidget(self.prompt, 1)
        al.addWidget(b_prompt)

        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        left = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(left)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(intro)
        box.addWidget(agent_box)
        box.addWidget(app_box, 1)
        box.addWidget(self.status)

        columns = QtWidgets.QHBoxLayout(self)
        columns.addWidget(left, 5)
        self.watch = self._monitor(app_module)
        if self.watch is not None:
            columns.addWidget(self.watch, 6)
        self.refresh()

    def _monitor(self, app_module):
        """ARPES viewer's own monitor: its AI assistant window is built (not shown) and its "Watch and step in"
        box moved here; the window keeps refreshing it (agent state, steps, Pause, the steps as a script)."""
        if app_module is None:
            return None
        try:
            from arpes_viewer.ui.common.assistant import AssistantDialog
            self._viewer_assistant = AssistantDialog(app_module, self)
            self._viewer_assistant.hide()
            box = next(b for b in self._viewer_assistant.findChildren(QtWidgets.QGroupBox)
                       if "Watch" in b.title())
        except Exception:                                    # noqa: BLE001
            return None
        box.setTitle("3. Watch and step in")
        box.setParent(None)
        return box

    def refresh(self):
        r = ask("status", timeout=10)
        if not r.get("ok"):
            self.status.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
            return r
        self.mcp.setPlainText(r.get("mcp", ""))
        if not self.prompt.toPlainText().strip():
            self.prompt.setPlainText(r.get("prompt", ""))
        viewer = getattr(self, "_viewer_assistant", None)
        if viewer is not None and r.get("data_folder") and not viewer.results_edit.text().strip():
            viewer.results_edit.setText(os.path.join(r["data_folder"], "agent_results"))   # "Open results"
        self.status.setText(f"Beamtime Assistant: {r.get('backend', '')}, data folder {r.get('data_folder', '')}. "
                            f"Last next positions: {r.get('last') or 'none yet'}.")
        return r

    def _do(self, action, **fields):
        r = ask(action, **fields)
        if r.get("ok"):
            self.status.setText(r.get("summary", "done"))
        else:
            self.status.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
        return r

    def _copy(self, text, what):
        QtWidgets.QApplication.clipboard().setText(text)
        self.status.setText(f"The {what} are on the clipboard." if what.endswith("s") else
                            f"The {what} is on the clipboard.")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()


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
    ui.AssistantButton.setToolTip("The Beamtime Assistant's agent, the prompt and MCP settings for an AI app, and "
                                  "the agent's steps.")


def install(main_window_module, app_module, windows_module):
    """Patch ARPES viewer's modules (in memory) before its window is built."""
    setup = main_window_module.Ui_MainWindow.setupUi

    def setupUi(self, window):
        setup(self, window)
        adapt_launcher(self, window)
    main_window_module.Ui_MainWindow.setupUi = setupUi
    app_module.open_assistant = lambda *_: open_assistant(app_module)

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


CLOSE_TEXT = ("Closing ARPES viewer stops this experiment's assistance: the Beamtime Assistant (Motor positions, "
              "Targets & positions, the agent) closes with it.\n\nClose ARPES viewer?")


def experiment_session(app_module, main_window_module):
    """This version keeps no auto-saved copies (nothing is written to a session folder, no recovery is offered),
    and closing it ends the experiment's assistance (asked first; then the workbench is told to close)."""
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
        ask("quit", timeout=5)
        return True
    app_module.confirm_close = confirm_close
