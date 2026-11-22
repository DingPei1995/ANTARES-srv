"""The Beamtime Assistant inside ARPES viewer's process (experiment version, started by viewer_app.py).

Nothing of ARPES viewer is edited; after its modules are imported and before its window is built:

* the launcher: no "Load data..." (Quick add only), the foot says this is the experiment version, one Tools
  column (viewer_app.py trims its table);
* the SPEM window (spatial map) gets "Go to the red target", the map window (constant-energy contour) "Line →
  SRn" (a line drawn with Plot tools, along or across the slit) and "Cursor → lens axis";
* "AI assistant..." opens the Beamtime Assistant's panel: the agent's window, the digital twin, and the prompt /
  MCP settings for an AI app.

A button sends one request to the workbench (ui/workbench_link.py), which holds the plate, the stage model and
Main Chamber Positions; the answer (the next positions) is shown here and written into Main Chamber Positions.
Only PyQt5 and the standard library are used here: the workbench does the computing.
"""
from __future__ import annotations

import json
import math
import os
import socket

from PyQt5 import QtCore, QtWidgets

ENV = "BTA_WORKBENCH"
TITLE = "ARPES viewer — experiment version"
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
def red_target(window) -> tuple[float, float]:
    """The SPEM window's red target, (x, y) in the scan's coordinates."""
    s = window.data.scan
    row, col = window._pixel
    return float(s.x[col]), float(s.y[row])


def goto_red_target(window):
    x, y = red_target(window)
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
    """The Beamtime Assistant's buttons for a viewer window's top row (none for other windows)."""
    style = "font-weight: bold; color: #8a4b00;"
    if type(window) is windows_module.SpatialScanWindow:
        b = QtWidgets.QPushButton("Go to the red target ▶")
        b.setStyleSheet(style)
        b.setToolTip("Beamtime Assistant: the point under the red target at PIX = PIY = 150 µm, in focus. The "
                     "positions are written into Main Chamber Positions.")
        b.clicked.connect(lambda *_: goto_red_target(window))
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
    """The Beamtime Assistant's AI assistant: the agent, the digital twin, and an AI app (MCP)."""

    def __init__(self, parent=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle("AI assistant — Beamtime Assistant")
        self.resize(660, 860)
        intro = QtWidgets.QLabel(
            "The agent runs the alignment loop (go to a target, coarse and piezo SPEM, focus, orientation, "
            "measure). Every move and scan waits for approval in the agent's window.")
        intro.setWordWrap(True)

        agent_box = QtWidgets.QGroupBox("Agent — state machine and the local model")
        b_agent = QtWidgets.QPushButton("Open the agent's window…")
        b_agent.setToolTip("The workbench's agent window: state machine, judgments, approvals, the conversation "
                           "with the local model.")
        b_agent.clicked.connect(lambda: self._do("agent"))
        lay = QtWidgets.QVBoxLayout(agent_box)
        lay.addWidget(b_agent)

        self.twin_box = QtWidgets.QGroupBox("Digital twin — the last next positions")
        tg = QtWidgets.QGridLayout(self.twin_box)
        note = QtWidgets.QLabel("Moves the twin to the last next positions (a button of a SPEM or map window, or "
                                "First position…), then measures; the new file opens here.")
        note.setWordWrap(True)
        tg.addWidget(note, 0, 0, 1, 2)
        for i, (text, job) in enumerate((("Move there", ""), ("Move + coarse SPEM", "rough"),
                                          ("Move + PIX × PIY SPEM", "fine"), ("Move + map", "map"))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _=False, j=job: self._do("twin", job=j))
            tg.addWidget(b, 1 + i // 2, i % 2)

        app_box = QtWidgets.QGroupBox("An AI app (Claude, an MCP app …) — the Beamtime Assistant's MCP server")
        self.mcp = QtWidgets.QPlainTextEdit()
        self.mcp.setReadOnly(True)
        self.mcp.setMaximumHeight(170)
        self.prompt = QtWidgets.QPlainTextEdit()
        b_mcp = QtWidgets.QPushButton("Copy the MCP settings")
        b_mcp.clicked.connect(lambda: self._copy(self.mcp.toPlainText(), "MCP settings"))
        b_prompt = QtWidgets.QPushButton("Copy the prompt")
        b_prompt.clicked.connect(lambda: self._copy(self.prompt.toPlainText(), "prompt"))
        al = QtWidgets.QVBoxLayout(app_box)
        al.addWidget(QtWidgets.QLabel("1. Add the server to the AI app's MCP settings:"))
        al.addWidget(self.mcp)
        al.addWidget(b_mcp)
        al.addWidget(QtWidgets.QLabel("2. Paste this prompt into the AI app:"))
        al.addWidget(self.prompt, 1)
        al.addWidget(b_prompt)

        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(intro)
        box.addWidget(agent_box)
        box.addWidget(self.twin_box)
        box.addWidget(app_box, 1)
        box.addWidget(self.status)
        self.refresh()

    def refresh(self):
        r = ask("status", timeout=10)
        if not r.get("ok"):
            self.status.setText(f"<span style='color:#c00'>{r.get('error')}</span>")
            self.twin_box.setVisible(False)
            return r
        self.twin_box.setVisible(bool(r.get("twin")))
        self.mcp.setPlainText(r.get("mcp", ""))
        if not self.prompt.toPlainText().strip():
            self.prompt.setPlainText(r.get("prompt", ""))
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


def open_assistant(parent=None):
    if not _PANEL:
        _PANEL.append(AssistantPanel(parent))
    panel = _PANEL[0]
    panel.show()
    panel.raise_()
    panel.activateWindow()
    return panel


# --------------------------------------------------------------------------------------------- the launcher
def about_text(version: str) -> str:
    return (f"<b>{TITLE}</b> (from ARPES viewer {version})<br>A simplified ARPES viewer, bundled with the ANTARES "
            "Beamtime Assistant for the experiment itself: Quick add, the tools used while measuring, and the "
            "beamline buttons of the SPEM and map windows (Go to the red target, Line → SRn, Cursor → lens "
            "axis). The AI assistant is the Beamtime Assistant's.")


def adapt_launcher(ui, window, version: str):
    """The launcher, once built: Quick add only, one Tools column, the experiment version's foot."""
    window.setWindowTitle(TITLE)
    ui.LoadDataButton.hide()
    ui.AboutLabel.setText(about_text(version))
    ui.AboutLabel.setToolTip("")
    if ui.ToolTabs.count() == 1:
        ui.ToolTabs.tabBar().hide()
    ui.AssistantButton.setText("AI assistant...")
    ui.AssistantButton.setToolTip("The Beamtime Assistant's agent, its digital twin, and the prompt and MCP "
                                  "settings for an AI app.")


def install(main_window_module, app_module, windows_module, version: str):
    """Patch ARPES viewer's modules (in memory) before its window is built."""
    setup = main_window_module.Ui_MainWindow.setupUi

    def setupUi(self, window):
        setup(self, window)
        adapt_launcher(self, window, version)
    main_window_module.Ui_MainWindow.setupUi = setupUi
    app_module.open_assistant = lambda *_: open_assistant(getattr(app_module, "win", None))

    build = windows_module.ViewerWindow.build_toolbar

    def build_toolbar(self, extra_widgets=()):
        return build(self, tuple(extra_widgets) + tuple(beamline_buttons(self, windows_module)))
    windows_module.ViewerWindow.build_toolbar = build_toolbar
