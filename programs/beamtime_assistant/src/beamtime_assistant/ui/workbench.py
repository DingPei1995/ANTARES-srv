"""The Beamtime Assistant's Samples & devices window and its helpers; the main panel (main_panel.py) opens it.

Since 2026-12-02 (owner) the samples and devices are NOT marked here any more: they are prepared beforehand in
QuickAlignment (ANTARES-stage-alignment) and saved as a sample configuration (a QuickAlignment session, .json) in the
project folder. Samples & devices:

1. lists the sample configurations of the folder connected in Data storage (the Ruche project folder; a proposal's
   file is fetched through the data connection) - or, where no connection is needed (a development PC, the twin),
   of the data folder - and the person chooses one (`choose_sample_config`);
2. shows it in QuickAlignment's window with its Samples tab only, as a DISPLAY (`display_only`): no Add sample, From
   photo, devices, Delete, Default H, Save, Change plate, no drawing or dragging on the plate, no editing of the
   tables. Only the height corrections stay: Set SN by eye. "Samples and devices done", in the Set SN by eye box,
   asks whether the heights H are accurate (else SN is estimated from the SN set by eye), saves the plate to the
   work folder, closes this window and opens Targets & positions (ui/targets.py).

The focusing optic is the global one (Current optics card of the main panel, Python Control's
config/current_optics.py); the plate is the configuration's.
"""
from __future__ import annotations

import os

from ._qt import QtCore, QtWidgets, application
from .._vendor.quickalignment.core.calibration import CalibrationStore
from .._vendor.quickalignment.core.geometry import SampleLayout
from .._vendor.quickalignment.core.session import Session
from .._vendor.quickalignment.core.stage import OPTIC_TYPES
from .. import settings as settings_module

DONE = "Samples and devices done ▶"
# the buttons of QuickAlignment's Samples tab that change the samples, devices, their places or heights: hidden here
EDITING_BUTTONS = ("Add sample", "From photo…", "Add device", "Device from photo…", "Delete selected samples",
                   "Delete selected devices", "Samples placed → Stage")
DISPLAY_HELP = ("Sample plate, front view (sample side), tab up: the sample configuration as prepared in QuickAlignment "
                "(display only: the samples and devices are not changed here). Wheel = zoom, middle drag = pan, right "
                "click = whole plate. Height correction: Set SN by eye below, then Samples and devices done.")


def setup_dialog(plate="standard", optic=OPTIC_TYPES[0], parent=None):
    """QuickAlignment's plate and optic dialog (unchanged code). The data folder is set in the main panel."""
    from .._vendor.quickalignment.ui.plate_choice import PlateChoiceDialog
    dlg = PlateChoiceDialog(plate, parent, optic)
    dlg.setWindowTitle("Sample plate and focusing optic")
    return dlg


def ask_setup(plate="standard", optic=OPTIC_TYPES[0], parent=None):
    """(plate, optic), or None if cancelled."""
    dlg = setup_dialog(plate, optic, parent)
    if not dlg.exec_():
        return None
    return dlg.plate(), dlg.optic()


def heights_question(qa) -> bool | None:
    """Are the heights H of the samples accurate? True: SN from H. False: SN from the SN set by eye. None: cancel."""
    layout = qa.editor.layout_model
    by_eye = [s for s in layout.samples if s.sn_checked is not None]
    lines = "\n".join(f"  {s.name}: H = {s.height:.3f} mm" + (f", SN set by eye {s.sn_checked:.3f} mm"
                                                              if s.sn_checked is not None else "")
                      for s in layout.samples)
    others = [s.name for s in layout.samples if s.sn_checked is None]
    answer = QtWidgets.QMessageBox.question(
        qa, "Sample heights",
        f"Are these sample heights accurate (e.g. wafers of known thickness)?\n\n{lines}\n\n"
        "Yes: the start positions take SN from H.\n"
        "No: SN is estimated from the values of Set SN by eye"
        + (f" (not set for {', '.join(others)}: asked at First position…)" if others and by_eye else
           " (none set yet: asked at First position…)" if not by_eye else "") + ".\n"
        "Cancel: stay here.",
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No | QtWidgets.QMessageBox.Cancel,
        QtWidgets.QMessageBox.No)
    if answer == QtWidgets.QMessageBox.Cancel:
        return None
    return answer == QtWidgets.QMessageBox.Yes


def sn_box(qa):
    """The Set SN by eye box of the Samples tab."""
    return next(b for b in qa.editor.findChildren(QtWidgets.QGroupBox) if b.title().startswith("Set SN by eye"))


class _DisplayOnly(QtCore.QObject):
    """Swallows what would change the plate: left clicks and drags on the plate (draw, move, resize), Delete."""

    def __init__(self, parent, plate):
        super().__init__(parent)
        self.plate = plate                              # the plate view's viewport: no left click there

    def eventFilter(self, obj, event):                  # noqa: N802 (Qt's name)
        kind = event.type()
        if obj is self.plate and kind in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease,
                                          QtCore.QEvent.MouseButtonDblClick, QtCore.QEvent.MouseMove):
            if event.buttons() & QtCore.Qt.LeftButton or getattr(event, "button", lambda: None)() == \
                    QtCore.Qt.LeftButton:
                return True
        if kind == QtCore.QEvent.KeyPress and event.key() in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            return True
        return False


def hide_tools(qa, keep=()):
    """Hide the buttons of QuickAlignment's toolbar (New, Open…, Save, Configuration…, Change plate…) except `keep`.
    A widget of a toolbar is hidden through its action (hiding the button itself does not last)."""
    for bar in qa.findChildren(QtWidgets.QToolBar):
        for action in bar.actions():
            widget = bar.widgetForAction(action)
            if isinstance(widget, QtWidgets.QToolButton) and widget.text() not in keep:
                action.setVisible(False)


def display_only(qa):
    """QuickAlignment's Samples tab as a display of the sample configuration: nothing that adds, deletes, moves or
    resizes samples and devices, or changes their heights (Default H, the tables), and no Save / Change plate; only
    Set SN by eye (the height correction by eye) stays."""
    editor = qa.editor
    for b in editor.findChildren(QtWidgets.QPushButton):
        if b.text() in EDITING_BUTTONS:
            b.hide()
    editor.height_box.hide()
    for lab in editor.findChildren(QtWidgets.QLabel):
        text = lab.text()
        if text in ("Default H", "(Si wafer substrate)"):
            lab.hide()
        elif text.startswith("Sample plate, front view"):
            lab.setText(DISPLAY_HELP)
    for table in (editor.table, editor.dev_table):
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
    hide_tools(qa)                                      # New, Open, Save, Configuration, Change plate
    qa.display_filter = _DisplayOnly(qa, editor.view.viewport())
    for widget in (editor.view.viewport(), editor.view, editor, editor.table, editor.dev_table):
        widget.installEventFilter(qa.display_filter)
    try:
        editor.view.sampleDrawn.disconnect()            # no sample drawn on the plate
    except TypeError:
        pass
    return qa


def samples_window(assistant, plate, optic, on_done, ask=heights_question, session=None):
    """QuickAlignment's window (unchanged code) with only its Samples tab, as a display of the sample configuration
    `session` (display_only), and the Done button in its Set SN by eye box. `ask(qa)`: are the heights accurate
    (True / False, None: stay)."""
    from .._vendor.quickalignment.ui.main_window import MainWindow
    store = CalibrationStore(str(settings_module.resolve(assistant.settings["stage_configs"])))
    qa = MainWindow(session or Session(layout=SampleLayout(plate=plate)), store=store, optic=optic)
    qa.setWindowTitle("ANTARES Beamtime Assistant — samples and devices (QuickAlignment)")
    while qa.tabs.count() > 1:                     # Samples only: the stage is computed by the assistant
        qa.tabs.removeTab(1)
    for b in qa.editor.findChildren(QtWidgets.QPushButton):
        if "Stage" in b.text():                    # "Samples placed -> Stage": no Stage tab here
            b.hide()
    done = QtWidgets.QPushButton(DONE)
    done.setStyleSheet("font-weight: bold; padding: 4px 14px;")
    done.setToolTip("Asks whether the heights H are accurate (else SN is estimated from Set SN by eye), saves the "
                    "plate to the work folder, closes this window and opens Targets & positions.")

    def finish():
        layout = qa.editor.layout_model
        if not layout.samples:
            QtWidgets.QMessageBox.information(qa, "Samples", "This sample configuration has no sample: choose "
                                              "another one (Samples & devices).")
            return
        if getattr(qa.editor, "_check_sn_typed", False) and not qa.editor.confirm_sn_by_eye():
            return                                 # an SN typed but not set: QuickAlignment's own question
        exact = ask(qa)
        if exact is None:
            return
        path = os.path.join(assistant.work_path, "plate_session.json")
        try:
            qa.session().save(path)
        except OSError:
            path = None
        assistant.stage.adopt(layout, qa.stage.record, optic)
        assistant.exp.session_loaded = True
        assistant.heights_exact = bool(exact)
        assistant.journal.add("setup", plate=layout.plate.name, optic=optic, samples=[s.name for s in layout.samples],
                              heights_exact=bool(exact), sn_by_eye={s.name: s.sn_checked for s in layout.samples
                                                                   if s.sn_checked is not None}, session=path)
        qa.close()
        on_done()
    done.clicked.connect(finish)
    grid = sn_box(qa).layout()
    grid.addWidget(done, grid.rowCount(), 0, 1, grid.columnCount(), QtCore.Qt.AlignRight)
    qa.done_button = done
    display_only(qa)
    qa.statusBar().showMessage("The sample configuration (display only). Set SN by eye if H is not known exactly, "
                               "then: Samples and devices done (in the Set SN by eye box).")
    return qa


# ---------------------------------------------------------------------------------------- the sample configurations
def is_sample_config(name: str) -> bool:
    low = name.lower()
    base = os.path.basename(low)
    return low.endswith(".json") and not base.startswith(".") and base not in ("file_list.json",)


def sample_configs(link=None, folder: str | None = None) -> list[dict]:
    """The sample configurations (.json) offered. Connected (`link`, Python Control's ruche_link): a proposal, every
    .json of the WHOLE project, in whatever subfolder (looked for now on Ruche: users keep their sample
    configurations and their data in different subfolders); com-antares, those of the folder of the new files (its
    file list; years of commissioning data elsewhere). Not connected: those of `folder` (two levels). Newest first:
    [{"name", "where" (the subfolder), "time", "rel" (in the project) or "path" (local)}]."""
    import time as _time
    out = []
    if link is not None and getattr(link, "connected", False):
        entries = list(link.files) if getattr(link, "direct", False) else link.find_files((".json",))
        for rel, size, mtime in entries:
            if is_sample_config(rel) and size < 5e6:
                out.append({"name": os.path.basename(rel), "where": os.path.dirname(rel) or ".", "rel": rel,
                            "time": float(mtime)})
    elif folder and os.path.isdir(folder):
        for root, dirs, names in os.walk(folder):
            depth = os.path.relpath(root, folder).count(os.sep)
            dirs[:] = [d for d in dirs if not d.startswith(".")] if depth < 1 else []
            for name in names:
                path = os.path.join(root, name)
                if is_sample_config(name):
                    try:
                        out.append({"name": name, "where": os.path.relpath(root, folder), "path": path,
                                    "time": os.path.getmtime(path)})
                    except OSError:
                        pass
    out.sort(key=lambda c: c["time"], reverse=True)
    for c in out:
        c["when"] = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(c["time"]))
    return out


def local_copy(config: dict, link=None) -> str:
    """The local path of a sample configuration (fetched through the data connection when it is on Ruche)."""
    if config.get("path"):
        return config["path"]
    return link.fetch(config["rel"])


class SampleConfigDialog(QtWidgets.QDialog):
    """Choose the sample configuration of the plate (prepared in QuickAlignment) from the connected folder."""

    def __init__(self, configs: list[dict], where: str, parent=None, browse_folder: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Sample configuration")
        self.resize(720, 460)
        self.configs, self.browsed = configs, None
        box = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(f"Sample configurations (QuickAlignment sessions, .json) in <b>{where}</b>, newest "
                                "first. Prepare them in QuickAlignment (samples, devices, heights) and save them "
                                "there; here they are only shown and used.")
        head.setWordWrap(True)
        box.addWidget(head)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels(["File", "Sub folder", "Saved"])
        self.list.setRootIsDecorated(False)
        for c in configs:
            item = QtWidgets.QTreeWidgetItem([c["name"], c["where"], c["when"]])
            self.list.addTopLevelItem(item)
        if configs:
            self.list.setCurrentItem(self.list.topLevelItem(0))
        for col in range(3):
            self.list.resizeColumnToContents(col)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        box.addWidget(self.list, 1)
        if not configs:
            none = QtWidgets.QLabel("No .json file there yet: save the sample configuration from QuickAlignment into "
                                    "this folder (then press Refresh the file list in Data storage).")
            none.setWordWrap(True)
            none.setStyleSheet("color: #c00;")
            box.addWidget(none)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        if browse_folder is not None:
            other = buttons.addButton("Other file…", QtWidgets.QDialogButtonBox.ActionRole)
            other.clicked.connect(lambda: self._browse(browse_folder))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _browse(self, folder):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Sample configuration", folder, "Session (*.json)")
        if path:
            self.browsed = path
            self.accept()

    def chosen(self) -> dict | None:
        if self.browsed:
            return {"name": os.path.basename(self.browsed), "path": self.browsed}
        item = self.list.currentItem()
        return self.configs[self.list.indexOfTopLevelItem(item)] if item is not None else None


def config_label(config: dict) -> str:
    """'<sub folder>/<file>' of a sample configuration (the file alone at the top of the folder)."""
    where = str(config.get("where") or "").strip("/")
    return config.get("name", "") if where in ("", ".") else f"{where}/{config.get('name', '')}"


def choose_sample_config(parent, link=None, folder: str | None = None, out: dict | None = None) -> str | None:
    """The local path of the sample configuration chosen by the person (None: cancelled). From the connected project
    folder when `link` is connected, else from `folder` (with "Other file…")."""
    connected = link is not None and getattr(link, "connected", False)
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        configs = sample_configs(link if connected else None, folder)
    except Exception as exc:                            # noqa: BLE001 (shown; nothing to choose)
        configs = []
        QtWidgets.QMessageBox.warning(parent, "Sample configuration", f"The sample configurations were not read: {exc}")
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()
    if not connected:
        where = folder or "?"
    elif getattr(link, "direct", False):
        where = os.path.join(link.root, link.sample).rstrip("/")
    else:
        where = f"{link.root} (every subfolder)"
    while True:
        dlg = SampleConfigDialog(configs, where, parent, None if connected else (folder or ""))
        if not dlg.exec_():
            return None
        chosen = dlg.chosen()
        if chosen is None:
            continue
        try:
            path = local_copy(chosen, link)
            Session.load(path)                          # a QuickAlignment session (or a plain layout)?
            if out is not None:                         # which one, for the main panel (its sub folder)
                out.update(chosen, label=config_label(chosen))
            return path
        except Exception as exc:                        # noqa: BLE001 (shown to the person)
            QtWidgets.QMessageBox.warning(parent, "Sample configuration",
                                          f"{chosen['name']} is not a sample configuration of QuickAlignment:\n{exc}")


def main_window_app(assistant, extra=(), guard="main") -> int:
    """The main panel, until it is closed (closing it closes everything opened from it)."""
    from .main_panel import MainPanel
    app = application()
    panel = MainPanel(assistant, extra=extra, guard=guard)
    panel.show()
    return app.exec_()
