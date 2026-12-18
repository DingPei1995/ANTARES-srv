"""The Beamtime Assistant inside ARPES viewer's process (experimental version, started by viewer_app.py).

Nothing of ARPES viewer is edited; after its modules are imported and before its window is built:

* the launcher: no "Load data..." (Quick add, with Rename, Save and Remove beside it), one Tools column
  (viewer_app.py trims its table), the foot only "ARPES viewer — experimental version";
* no button sends positions to the Beamtime Assistant (2026-12-04): the cursor / line buttons of earlier versions are
  gone; Targets & positions reads the positions of an earlier scan itself ("From a previous scan…");
* no auto-saved copies of computed datasets (no session folder, no recovery offered); closing ARPES viewer asks
  first and tells the main panel (the other windows stay open; the main panel's closing closes ARPES viewer);
* no "AI assistant...", "Motor positions..." and "Targets & positions..." buttons: they are cards of the main panel
  (the AI assistant is a window of the main panel, ui/assistant_window.py, not of ARPES viewer).

Requests to the workbench (ui/workbench_link.py: the status, the closing) go through `ask`.
Only PyQt5 and the standard library are used here.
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
            import html
            self.note.setText("")
            self.text.setHtml(f"<span style='color:#c00'>{html.escape(str(reply.get('error', 'failed')))}</span>")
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
        "the folder of the data. Connected to a proposal: the project window (every folder of the project on Ruche, "
        "the files ARPES viewer reads in the folder chosen); the files chosen are fetched and listed (the fetched "
        "copies are deleted when ARPES viewer closes).")
    ui.BrowseFolderButton.setToolTip(
        "Connected to a proposal: the folders of the project on Ruche (the project window), not this computer's. "
        "Connected to com-antares (or not connected): the folder window, as always.")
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


READABLE_FALLBACK = ("*.nxs", "*.nx", "*.h5", "*.hdf5", "*.afig")
LAST_FOLDER: dict = {}                                  # project -> the folder of the project shown last


def readable_patterns() -> tuple:
    """The file patterns ARPES viewer reads (its loaders', as its own file dialog builds them) + its figures."""
    try:
        from arpes_viewer.loader import registry
        patterns = [p for loader in registry.loaders() for p in loader.patterns]
    except Exception:                                   # noqa: BLE001 (ARPES viewer not on the path: the tests)
        patterns = []
    return tuple(dict.fromkeys([p.lower() for p in patterns] + ["*.afig"])) if patterns else READABLE_FALLBACK


class ProjectFiles(QtWidgets.QDialog):
    """Folder... and Quick add... with a proposal connected (owner, 2026-12-14: "not a real file explorer, a path
    display"): this account cannot read the proposal's folder, so everything is asked from the data connection (the
    Beamtime Assistant; Python Control's ruche_link): the path line lists EVERY folder of the project (type to filter,
    choose one), the table shows the subfolders of the folder chosen (double-click to go in, Up to go out) and its
    files that ARPES viewer reads (one folder at a time: fast on a large project). Open fetches the files chosen to
    srv5 (deleted when ARPES viewer closes) and lists them. Starts where it was left (else the connected folder)."""

    def __init__(self, parent, state: dict, folder: str = "", refresh: bool = True):
        super().__init__(parent)
        self.state, self.folder, self.ask = state, (folder or "").strip("/"), refresh
        self.patterns = readable_patterns()
        root = (state.get("root") or "").rstrip("/")
        self.setWindowTitle(f"Project {state.get('project')} on Ruche")
        self.resize(820, 560)
        lay = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(f"<b>{root}/</b>"))
        self.path_box = QtWidgets.QComboBox()           # every folder of the project; typed text filters them
        self.path_box.setEditable(True)
        self.path_box.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.path_box.setMinimumWidth(360)
        self.path_box.setToolTip("Every folder of the project: choose one, or type part of its name")
        completer = self.path_box.completer()
        completer.setFilterMode(QtCore.Qt.MatchContains)
        completer.setCompletionMode(QtWidgets.QCompleter.PopupCompletion)
        self.path_box.activated.connect(lambda _i: self.show_folder(self.path_box.currentText()))
        self.path_box.lineEdit().returnPressed.connect(lambda: self.show_folder(self.path_box.currentText()))
        row.addWidget(self.path_box, 1)
        self.up_button = QtWidgets.QPushButton("Up")
        self.up_button.clicked.connect(self.up)
        refresh_button = QtWidgets.QPushButton("Refresh")
        refresh_button.clicked.connect(lambda: self.show_folder(self.folder))
        row.addWidget(self.up_button)
        row.addWidget(refresh_button)
        lay.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("filter (part of the name)")
        self.filter.textChanged.connect(self.fill)
        self.show_all = QtWidgets.QCheckBox("Every file")
        self.show_all.setToolTip("Also the files ARPES viewer does not read (%s)" % " ".join(self.patterns))
        self.show_all.toggled.connect(self.fill)
        row.addWidget(self.filter, 1)
        row.addWidget(self.show_all)
        lay.addLayout(row)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Size (MB)", "Date"])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.doubleClicked.connect(lambda index: self.activate(index.row()))
        lay.addWidget(self.table, 1)
        self.where = QtWidgets.QLabel()
        self.where.setWordWrap(True)
        lay.addWidget(self.where)
        row = QtWidgets.QHBoxLayout()
        self.open_button = QtWidgets.QPushButton("Open")
        self.open_button.setDefault(True)
        self.open_button.clicked.connect(self.open_selected)
        close = QtWidgets.QPushButton("Cancel")
        close.clicked.connect(self.reject)
        row.addWidget(self.open_button)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.dirs: list = []
        self.files: list = []
        self.rows: list = []                            # (kind "dir" / "file", relative path)
        self.listed = ""
        self.load_folders()
        self.show_folder(self.folder)

    # ---- the data connection -----------------------------------------------------------------------------------
    def _ask(self, op, **fields):
        if getattr(self, "_in_ask", False):
            raise RuntimeError("A Ruche request is already in progress.")
        self._in_ask = True
        self.setEnabled(False)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            return ruche_link().ask(self.state, op, timeout=120, tick=QtWidgets.QApplication.processEvents, **fields)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._in_ask = False
            try:
                self.setEnabled(True)
            except RuntimeError:                        # dialog closed while waiting
                pass

    def load_folders(self):
        """Every folder of the project into the path line (one request; folders only)."""
        try:
            folders = self._ask("folders").get("dirs") or []
        except Exception as exc:                        # noqa: BLE001 (the line keeps the folder shown)
            folders = []
            self.where.setText(f"The folders of the project were not read: {exc}")
        self.path_box.blockSignals(True)
        self.path_box.clear()
        self.path_box.addItems([""] + list(folders))   # "": the project folder itself
        self.path_box.blockSignals(False)

    def show_folder(self, folder: str):
        """One folder of the project read on Ruche (its subfolders and files), then shown."""
        folder = (folder or "").strip().strip("/")
        try:
            answer = self._ask("browse", folder=folder)
        except Exception as exc:                        # noqa: BLE001 (shown; the folder shown stays)
            QtWidgets.QMessageBox.warning(self, "Project folder", f"{folder or 'The project folder'} was not read: "
                                          f"{exc}")
            self.path_box.setEditText(self.folder)
            return
        import time as _time
        self.folder = answer.get("folder", folder)
        self.dirs = answer.get("dirs") or []
        self.files = answer.get("files") or []
        self.listed = _time.strftime("%H:%M:%S")
        LAST_FOLDER[self.state.get("project")] = self.folder
        self.path_box.setEditText(self.folder)
        self.up_button.setEnabled(bool(self.folder))
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.blockSignals(False)
        self.fill()

    # ---- the table ---------------------------------------------------------------------------------------------
    def readable(self, name: str) -> bool:
        import fnmatch
        low = name.lower()
        return any(fnmatch.fnmatch(low, p) for p in self.patterns)

    def entries(self):
        """The subfolders and the files of the folder shown: [(kind, rel, size, mtime)] (files newest first)."""
        out = [("dir", d, None, None) for d in self.dirs]
        return out + [("file", f[0], f[1], f[2]) for f in self.files]

    def fill(self, *_):
        import time as _time
        words = self.filter.text().strip().lower()
        every = self.show_all.isChecked()
        shown, hidden = [], 0
        for entry in self.entries():
            name = entry[1].rsplit("/", 1)[-1]
            if entry[0] == "file" and not every and not self.readable(name):
                hidden += 1
                continue
            if not words or words in name.lower():
                shown.append(entry)
        n_files = sum(1 for e in shown if e[0] == "file")
        self.where.setText(f"{len(self.dirs)} folders, {n_files} files ARPES viewer reads"
                           + (f" ({hidden} other files not shown: Every file)" if hidden else "")
                           + f" — read at {self.listed}")
        self.rows = [(kind, rel) for kind, rel, _s, _m in shown]
        self.table.setRowCount(len(shown))
        for i, (kind, rel, size, mtime) in enumerate(shown):
            name = rel.rsplit("/", 1)[-1] + ("/" if kind == "dir" else "")
            texts = (name, "" if size is None else f"{size / 1e6:.1f}",
                     _time.strftime("%Y-%m-%d %H:%M", _time.localtime(mtime)) if mtime else "")
            for j, text in enumerate(texts):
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
            rows = sorted({i.row() for i in self.table.selectedIndexes()})
            if rows and self.rows[rows[0]][0] == "dir":     # a folder chosen: go in
                self.show_folder(self.rows[rows[0]][1])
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
                QtWidgets.QMessageBox.warning(self, "Open", f"{name}: not fetched ({exc})")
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
    return project_files(state, parent)


def project_files(state, parent=None):
    """The project's folder window (ProjectFiles), where it was left, else in the connected folder."""
    folder = LAST_FOLDER.get(state.get("project"), state.get("sample"))
    dialog = ProjectFiles(parent if parent is not None else getattr(APP, "win", None), state, folder)
    dialog.exec_()
    return dialog


def browse_folder(original, parent=None):
    """ARPES viewer's Folder... in this version: connected to a proposal, the project's folder window (the folders of
    the project on Ruche, not this computer's); connected to com-antares, or not connected, its own folder window."""
    try:
        state = ruche_link().viewer_state()
    except Exception:                                   # noqa: BLE001
        state = {}
    if not state or state.get("direct"):
        return original()
    return project_files(state, parent)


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

    experiment_session(app_module, main_window_module)
    original_pick = getattr(app_module, "PickFiles", None)     # connected by name when its window is set up
    if original_pick is not None:
        app_module.PickFiles = lambda *args: quick_add(original_pick)
    original_browse = getattr(app_module, "BrowseFolder", None)
    if original_browse is not None:
        app_module.BrowseFolder = lambda *args: browse_folder(original_browse)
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
        import atexit
        import signal
        atexit.register(remove_fetched)

        def _on_term(_signum, _frame):
            remove_fetched()
            sys.exit(0)
        try:
            signal.signal(signal.SIGTERM, _on_term)
        except (OSError, ValueError):                           # not main thread / unsupported
            pass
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
