"""The Beamtime Assistant inside ARPES viewer's process (experimental version, started by viewer_app.py).

Nothing of ARPES viewer is edited; after its modules are imported and before its window is built:

* the launcher: no "Load data..." (Quick add, with Rename, Save and Remove beside it), one Tools column
  (viewer_app.py trims its table), the foot only "ARPES viewer — experimental version";
* the SPEM window (spatial map) gets "Cursor → Targets & positions", the map window (constant-energy contour) "Line →
  SRn" (a line drawn with Plot tools, along or across the slit) and "Cursor → lens axis", on a row of their own
  above ARPES viewer's top row;
* no auto-saved copies of computed datasets (no session folder, no recovery offered); closing ARPES viewer asks
  first and tells the main panel (the other windows stay open; the main panel's closing closes ARPES viewer);
* no "AI assistant...", "Motor positions..." and "Targets & positions..." buttons: they are cards of the main panel
  (the AI assistant is a window of the main panel, ui/assistant_window.py, not of ARPES viewer).

A button sends one request to the workbench (ui/workbench_link.py), which holds the plate, the stage model and
Motor positions; the answer (the next positions) is shown here and written into Motor positions.
Only PyQt5 and the standard library are used here: the workbench does the computing.
"""
from __future__ import annotations

import json
import math
import os
import socket
import sys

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
                                      "main panel (ARPES viewer card)."}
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
        return {"ok": False, "error": f"The Beamtime Assistant did not answer ({exc}). Is the main panel open?"}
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
        b = QtWidgets.QPushButton("Cursor → Targets & positions ▶")
        b.setStyleSheet(style)
        b.setToolTip("Beamtime Assistant: the positions that bring the point under the cursor to PIX = PIY = 150 µm, "
                     "in focus, computed from this file's data and sent to Targets & positions. Nothing moves: "
                     "Go to position… there moves the motors (safety checks, confirmation).")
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
    # Quick add opens the files of the connected project
    ui.PickFilesButton.setToolTip(
        "Add data files to the list. Connected to com-antares (or not connected): the file window, as always, in "
        "the folder of the data. Connected to a proposal: the file list of the connected folder on Ruche is read "
        "again, choose the files: they are fetched and listed (the fetched copies are deleted when ARPES viewer "
        "closes).")
    ui.AboutLabel.setText(f"<b>{TITLE}</b>")
    ui.AboutLabel.setToolTip("")
    if ui.ToolTabs.count() == 1:
        ui.ToolTabs.tabBar().hide()
    ui.AssistantButton.hide()                         # the AI assistant is a window of the main panel


APP = None                                              # ARPES viewer's app module (install)
FETCHED: list = []                                      # the copies fetched by this ARPES viewer (deleted at close)


def ruche_link():
    """Python Control's data connection module (programs/python_control/acquisition/ruche_link.py)."""
    from . import python_control
    python_control.ensure()
    from acquisition import ruche_link as module
    return module


class ProjectFiles(QtWidgets.QDialog):
    """Quick add with a proposal connected: the files of a folder of the project on Ruche, as a file
    window. This account cannot read the proposal's folder, so the list is asked from the data connection (the
    Beamtime Assistant; Python Control's ruche_link, "refresh" of that folder) each time a folder is shown, and the
    chosen files are fetched to srv5 (deleted when ARPES viewer closes) and listed. Starts in the connected folder;
    double-click a folder to go in, "Up" to go out."""

    def __init__(self, parent, state: dict, folder: str = "", refresh: bool = True):
        super().__init__(parent)
        self.state, self.folder, self.ask = state, (folder or "").strip("/"), refresh
        self.setWindowTitle(f"Quick add — project {state.get('project')} on Ruche")
        self.resize(780, 540)
        lay = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        self.up_button = QtWidgets.QPushButton("Up")
        self.up_button.clicked.connect(self.up)
        self.where = QtWidgets.QLabel()
        self.where.setWordWrap(True)
        row.addWidget(self.up_button)
        row.addWidget(self.where, 1)
        lay.addLayout(row)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("filter (part of the name)")
        self.filter.textChanged.connect(self.fill)
        lay.addWidget(self.filter)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Size (MB)", "Date"])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(lambda index: self.activate(index.row()))
        lay.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        self.open_button = QtWidgets.QPushButton("Open")
        self.open_button.clicked.connect(self.open_selected)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(lambda: self.show_folder(self.folder))
        close = QtWidgets.QPushButton("Cancel")
        close.clicked.connect(self.reject)
        for b in (self.open_button, refresh):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.files: list = []
        self.rows: list = []                            # (kind "dir" / "file", relative path)
        self.listed = ""
        self.show_folder(self.folder)

    def show_folder(self, folder: str):
        """The list of `folder` read again on Ruche (through the data connection), then shown."""
        folder = (folder or "").strip("/")
        if self.ask:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            try:
                ruche_link().ask_fetch(self.state, "", timeout=120, op="refresh", folder=folder,
                                       tick=QtWidgets.QApplication.processEvents)
            except Exception as exc:                    # noqa: BLE001 (shown; the last list stays)
                QtWidgets.QApplication.restoreOverrideCursor()
                QtWidgets.QMessageBox.warning(self, "Quick add", f"The file list of {folder or 'the project'} was "
                                              f"not read: {exc}")
            else:
                QtWidgets.QApplication.restoreOverrideCursor()
        try:
            with open(self.state["file_list"], "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, KeyError) as exc:
            data = {"files": [], "time": f"not read ({exc})"}
        self.folder, self.files, self.listed = folder, data.get("files") or [], data.get("time", "")
        self.up_button.setEnabled(bool(folder))
        self.filter.clear()
        self.fill()

    def entries(self):
        """The subfolders and the files directly in the folder shown: [(kind, rel, size, mtime)]."""
        prefix = self.folder + "/" if self.folder else ""
        dirs, files = {}, []
        for f in self.files:
            path = f["path"]
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):]
            if "/" in rest:
                name = rest.split("/", 1)[0]
                d = dirs.setdefault(name, [0, 0.0])
                d[0] += f.get("size", 0)
                d[1] = max(d[1], f.get("mtime", 0.0))
            else:
                files.append(("file", path, f.get("size", 0), f.get("mtime", 0.0)))
        out = [("dir", prefix + name, size, mtime) for name, (size, mtime) in sorted(dirs.items())]
        return out + sorted(files, key=lambda e: e[3], reverse=True)

    def fill(self, *_):
        import time as _time
        words = self.filter.text().strip().lower()
        shown = [e for e in self.entries() if not words or words in e[1].rsplit("/", 1)[-1].lower()]
        root = (self.state.get("root") or "").rstrip("/")
        self.where.setText(f"<b>{root}/{self.folder}</b>".replace("//", "/") +
                           f" — list of {self.listed}" + ("" if shown else " — no file here"))
        self.rows = [(kind, rel) for kind, rel, _s, _m in shown]
        self.table.setRowCount(len(shown))
        for i, (kind, rel, size, mtime) in enumerate(shown):
            name = rel.rsplit("/", 1)[-1] + ("/" if kind == "dir" else "")
            for j, text in enumerate((name, f"{size / 1e6:.1f}",
                                      _time.strftime("%Y-%m-%d %H:%M", _time.localtime(mtime)) if mtime else "")):
                item = QtWidgets.QTableWidgetItem(text)
                if j == 1:
                    item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if kind == "dir" and j == 0:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(i, j, item)

    def activate(self, row: int):
        kind, rel = self.rows[row]
        if kind == "dir":
            self.show_folder(rel)
        else:
            self.open_selected()

    def up(self):
        self.show_folder(self.folder.rsplit("/", 1)[0] if "/" in self.folder else "")

    def chosen(self) -> list:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[r][1] for r in rows if self.rows[r][0] == "file"]

    def open_selected(self):
        names = self.chosen()
        if not names:
            return
        module, paths = ruche_link(), []
        progress = QtWidgets.QProgressDialog("Fetching from Ruche ...", "Cancel", 0, len(names), self)
        progress.setWindowModality(QtCore.Qt.WindowModal)
        progress.setMinimumDuration(300)

        def tick():
            QtWidgets.QApplication.processEvents()
            return not progress.wasCanceled()
        for n, name in enumerate(names):
            progress.setLabelText(f"Fetching {name} from Ruche ...")
            progress.setValue(n)
            try:
                path = module.ask_fetch(self.state, name, timeout=1800, tick=tick)
            except Exception as exc:                    # noqa: BLE001 (not connected, cancelled, refused)
                progress.close()
                QtWidgets.QMessageBox.warning(self, "Quick add", f"{name}: not fetched ({exc})")
                break
            cache = os.path.abspath(self.state.get("cache") or "/nonexistent")
            if os.path.abspath(path).startswith(cache + os.sep):
                FETCHED.append(path)                    # a copy: deleted when ARPES viewer closes
            paths.append(path)
        progress.close()
        if paths and APP is not None:
            APP.ui.FilePathLE.setText(os.path.dirname(paths[0]))
            APP.add_files(paths)
        if paths:
            self.accept()


def quick_add(original, parent=None):
    """ARPES viewer's Quick add in this version: connected to a proposal, the files of the connected folder on Ruche
    (ProjectFiles); connected to com-antares, or not connected, its own file window as always (it starts in the
    folder of the data)."""
    try:
        state = ruche_link().viewer_state()
    except Exception:                                   # noqa: BLE001
        state = {}
    if not state or state.get("direct"):
        folder = beamline_data_folder()                 # com-antares: start in the connected folder on Ruche
        line = getattr(getattr(APP, "ui", None), "FilePathLE", None)
        if folder and line is not None:
            now = line.displayText()
            if not os.path.abspath(now or "/").startswith(os.path.abspath(folder) + os.sep):
                line.setText(folder)
        return original()
    dialog = ProjectFiles(parent if parent is not None else getattr(APP, "win", None), state, state.get("sample"))
    dialog.exec_()
    return dialog


def remove_fetched():
    """The copies this ARPES viewer fetched (only those, only in the cache folder) are deleted."""
    state = {}
    try:
        state = ruche_link().viewer_state()
    except Exception:                                   # noqa: BLE001
        pass
    for path in list(FETCHED):
        try:
            os.remove(path)
        except OSError:
            pass
        FETCHED.remove(path)
        cache = os.path.abspath(state.get("cache") or os.path.dirname(path))
        folder = os.path.dirname(os.path.abspath(path))
        while folder.startswith(cache + os.sep):        # empty sample folders of the cache
            try:
                os.rmdir(folder)
            except OSError:
                break
            folder = os.path.dirname(folder)


def install(main_window_module, app_module, windows_module):
    """Patch ARPES viewer's modules (in memory) before its window is built."""
    global APP
    APP = app_module
    from arpes_viewer.ui.common import platform_style
    apply_style = platform_style.apply_style

    def apply_style_yes_first(app):                     # its dialogs: Yes / OK left, No / Cancel right
        apply_style(app)
        from .ui._qt import yes_first
        yes_first(app)
    platform_style.apply_style = apply_style_yes_first
    setup = main_window_module.Ui_MainWindow.setupUi

    def setupUi(self, window):
        setup(self, window)
        adapt_launcher(self, window)
    main_window_module.Ui_MainWindow.setupUi = setupUi
    from arpes_viewer.ui.common import assistant as viewer_assistant
    viewer_assistant.install_status_light = lambda app, button: None     # its AI assistant button is hidden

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
    original_pick = getattr(app_module, "PickFiles", None)     # connected by name when its window is set up
    if original_pick is not None:
        app_module.PickFiles = lambda *args: quick_add(original_pick)
    start_in_beamline_data(app_module)
    one_viewer(app_module)


VIEWER_KEY = "arpes-viewer"


def one_viewer(app_module):
    """One ARPES viewer per server and user: a second start (its icon, or run.sh arpes) brings the open one to the
    front and ends, before its window is shown (ui/single_instance.py, as the main panel)."""
    initialise = app_module.InitializeUIWidgets

    def initialise_once(*args, **kwargs):
        from .ui import single_instance
        if single_instance.show_running(VIEWER_KEY):
            sys.exit(0)                                 # the open ARPES viewer comes to the front
        guard = single_instance.Guard(VIEWER_KEY, app_module.app)
        guard.show_requested.connect(lambda: bring_to_front(getattr(app_module, "win", None)))
        app_module._single_guard = guard
        app_module.app.aboutToQuit.connect(remove_fetched)      # the fetched copies go when ARPES viewer closes
        return initialise(*args, **kwargs)
    app_module.InitializeUIWidgets = initialise_once


def bring_to_front(window):
    if window is None:
        return
    window.setWindowState((window.windowState() & ~QtCore.Qt.WindowMinimized) | QtCore.Qt.WindowActive)
    window.show()
    window.raise_()
    window.activateWindow()


def beamline_data_folder() -> str:
    """The folder of the beamline's data now: the data connection of Data acquisition (Python Control's
    acquisition/ruche_link.py): the folder of the new files (com-antares, on Ruche) or the private folder of the
    fetched copies (a proposal); "" without a connection. The SOLEIL data recorder is not used."""
    try:
        state = ruche_link().viewer_state()
    except Exception:                                   # noqa: BLE001
        state = {}
    if state:
        folder = os.path.join(state["root"], state.get("sample") or "") if state.get("direct") else state.get("cache")
        if folder and os.path.isdir(folder):
            return folder.rstrip(os.sep)
    return ""


def start_in_beamline_data(app_module):
    """ARPES viewer's folder (its 'File path' line, where Browse / Pick files start) is the beamline's data folder
    of this beamtime when one is reachable, unless the folder it remembers is already inside it."""
    initialise = app_module.InitializeUIWidgets

    def initialise_in_data(*args, **kwargs):
        values = initialise(*args, **kwargs)
        folder = beamline_data_folder()
        if folder:
            now = app_module.ui.FilePathLE.displayText()
            inside = os.path.abspath(now or "/").startswith(os.path.abspath(folder) + os.sep)
            if not inside:
                app_module.ui.FilePathLE.setText(folder)
        return values
    app_module.InitializeUIWidgets = initialise_in_data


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
