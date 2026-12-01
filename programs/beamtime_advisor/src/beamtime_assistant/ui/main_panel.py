"""The Beamtime Assistant's main panel: the one window the program opens, with a card for each part.

    Data folder  [..........................................] [Browse…]

    Panels
    [Samples & devices]  [ARPES viewer]  [AI assistant]  [Motor positions]  [Targets & positions]
    [Data acquisition]  ([Digital twin])

Every card opens one window, a child of the main panel:

* Samples & devices: QuickAlignment's plate and optic dialog, then its window with the Samples tab only (ui/workbench.py);
* ARPES viewer: the experimental version, a program of its own (viewer_app.py), started and listed with the data
  folder;
* AI assistant: a window of the main panel (ui/assistant_window.py), apart from ARPES viewer, that monitors all the
  cards: the prompt for an AI app, the agent's steps, what waits for approval, the journal;
* Motor positions: Python Control's Main Chamber Positions (ui/chamber.py); with "python_control": {"launch": [...]}
  (the beamline servers) Python Control's own program instead (one window for both programs);
* Targets & positions: the Beamtime Assistant's own window (ui/chamber.py);
* Data acquisition: Python Control's Data acquisition program, its own windows (ui/acquisition.py): read only on
  Tango, simulated devices otherwise.

Closing the main panel closes all of them (ARPES viewer's process included), stops what they read and ends the
program. There is only one main panel: starting the program again brings the open one to the front
(ui/single_instance.py). The data folder is set here, once for the whole beamtime.

The look of the cards (and the flow layout that wraps them) is Python Control's main panel's.
"""
from __future__ import annotations

import os
import threading

from ._qt import QtCore, QtWidgets, Signal
from .._vendor.quickalignment.core.stage import OPTIC_TYPES
from . import single_instance
from .workbench import ask_setup, heights_question, samples_window

TITLE = "ANTARES Beamtime Assistant — main panel"
CLOSE_TEXT = ("Closing the main panel closes everything opened from it: Samples & devices (marks not saved to the "
              "plate file are lost), ARPES viewer with the AI assistant (datasets computed there and not saved are "
              "lost), Motor positions, Targets & positions and Data acquisition (a running scan is stopped).\n\n"
              "It sends nothing to the beamline.\n\n"
              "Close the main panel?")
RAISE_VIEWER = ("w = A.win\n"
                "w.showNormal() if w.isMinimized() else w.show()\n"
                "w.raise_()\n"
                "w.activateWindow()\n")


class _Bus(QtCore.QObject):
    done = Signal(object, object, object)             # (callback, result, error) from a worker thread


class Card:
    """One card of the panel: a title, what it is, a line of facts and its button."""

    def __init__(self, key, title, text, button_text="Open", width=330, height=150):
        from widgets.device_card import label
        self.key = key
        self.widget = QtWidgets.QFrame()
        self.widget.setObjectName("card")
        self.widget.setFixedSize(width, height)
        box = QtWidgets.QVBoxLayout(self.widget)
        box.setContentsMargins(14, 12, 14, 12)
        box.addWidget(label(title, "sectionTitle"))
        body = label(text, "muted")
        body.setWordWrap(True)
        body.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        box.addWidget(body, 1)
        row = QtWidgets.QHBoxLayout()
        self.facts = label("", "device")
        row.addWidget(self.facts, 1)
        self.button = QtWidgets.QPushButton(button_text)
        self.button.setObjectName("command")
        row.addWidget(self.button)
        box.addLayout(row)

    def set_facts(self, text: str) -> None:
        if self.facts.text() != text:
            self.facts.setText(text)


class MainPanel(QtWidgets.QMainWindow):
    """`extra`: more cards, [{"key", "title", "text", "open": callable(panel) -> window}] (the twin's program adds
    its Digital twin window). `heights` (True / False): the answer to "are the heights accurate?" without asking
    (screenshots, tests). `confirm`: ask before closing. `guard`: the single-instance key (None: no guard)."""

    def __init__(self, assistant, extra=(), heights=None, confirm=True, guard="main"):
        super().__init__()
        from .acquisition import Acquisition
        from .chamber import Chamber, PositionsWindow
        from .viewer_link import ViewerLink
        from .workbench_link import WorkbenchServer
        self.a = assistant
        self.heights, self.confirm, self._closing = heights, confirm, False
        self.ask_setup = ask_setup                          # replaced in tests and screenshots (no dialog)
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, True)
        self.setWindowTitle(TITLE)
        st = assistant.settings
        self.plate_key, self.plate, self.optic = st["plate"], None, st["optic"]
        self.placed = False                                 # Samples and devices done once
        if not getattr(assistant.stage.session, "started", False):
            assistant.stage.start(self.plate_key, self.optic)
        self._set_optic(self.optic)
        self.samples = None
        self.assistant = None
        self.extra = {spec["key"]: spec for spec in extra}
        self.extra_windows: dict = {}
        self.link = ViewerLink(st)
        self.viewer_up, self._viewer_busy, self._after_start = False, False, []
        self.bus = _Bus()
        self.bus.done.connect(self._finished)
        self.chamber = Chamber(assistant)                   # Python Control's context, on the experiment info
        self.positions = PositionsWindow(assistant, self.chamber, self.link)
        self.acquisition = Acquisition(assistant)           # Python Control's Data acquisition, built when opened
        self.positions.on_viewer_closed = self._viewer_closed
        self.server = WorkbenchServer(self.positions.handle, self.positions)   # ARPES viewer's buttons, the agent
        from .assistant_prompt import write_opencode_files, write_settings_file
        write_settings_file()                               # mcp_settings.txt, for the AI app (set once)
        write_opencode_files(assistant.settings.get("llm"))   # opencode.json + agent_workflow.md (opencode CLI)
        self.guard = None
        if guard:
            self.guard = single_instance.Guard(guard, self)
            self.guard.show_requested.connect(self.bring_to_front)
        self._build()
        if self.chamber.note:
            self.say(f"<span style='color:#c00'>{self.chamber.note}</span>")
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()

    # ------------------------------------------------------------------ the window
    def _build(self):
        from widgets import style
        from widgets.device_card import label
        from widgets.flow_layout import FlowLayout
        self.setStyleSheet(style.SHEET)                     # Python Control's look, for this window only
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        body = QtWidgets.QVBoxLayout(page)
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(12)
        body.addWidget(label("ANTARES Beamtime Assistant", "pageTitle"))
        sub = label(f"Backend {self.a.settings['backend']} · autonomy {self.a.settings['autonomy']} · "
                    "a window per card; closing this window closes them all.", "muted")
        body.addWidget(sub)

        box = QtWidgets.QGroupBox("Data folder (SPEM, maps, focus scans; the plate and the journal are saved there)")
        row = QtWidgets.QHBoxLayout(box)
        self.folder_edit = QtWidgets.QLineEdit(self.a.data.path)
        self.folder_edit.setPlaceholderText("Folder of the beamtime's data")
        self.folder_edit.editingFinished.connect(lambda: self.set_data_folder(self.folder_edit.text()))
        browse = QtWidgets.QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder_edit, 1)
        row.addWidget(browse)
        body.addWidget(box)

        body.addWidget(label("Panels", "sectionTitle"))
        holder = QtWidgets.QWidget()
        flow = FlowLayout(holder, 0, 12)
        self.cards: dict[str, Card] = {}
        launch = self.launch_command()
        specs = [
            ("samples", "Samples & devices",
             "QuickAlignment: the plate and the optic, the plate photo, the samples and devices with their heights, "
             "Set SN by eye.", self.open_samples),
            ("viewer", "ARPES viewer",
             "SPEM images, maps and cuts (experimental version), with the Beamtime Assistant's buttons. A program "
             "of its own; it lists the data folder.", self.open_viewer),
            ("assistant", "AI assistant",
             "Monitors all the cards: the prompt for an AI app, the agent's steps with the motors each one moved, "
             "what waits for approval, the journal. Independent of ARPES viewer.", self.open_assistant),
            ("motors", "Motor positions",
             "Python Control's Main Chamber Positions: its own program, the same window as its launcher (reading and "
             "writing as that program)." if launch else
             "Python Control's Main Chamber Positions, read only: the beamline through PyTango, or the file in ARPES "
             "viewer (settings); the next positions in its set-point fields.", self.open_motors),
            ("positions", "Targets & positions",
             "The target and its first position, what to do next, the answers to the Beamtime Assistant's buttons "
             "of ARPES viewer.", self.open_positions),
            ("acquisition", "Data acquisition",
             "Python Control's Data acquisition: Analyser, Motor scan, Map/Cut, Photon energy, SPEM, Focus, Beamline "
             "alignment, SigRay vs MCP, Custom scan, Data storage, Data viewer. " + (
                 "Its own program, the same window as its launcher." if launch else "Read only on Tango."),
             self.open_acquisition),
        ]
        if not (self.a.settings.get("ui") or {}).get("ai_assistant", True):
            specs = [s for s in specs if s[0] != "assistant"]  # hidden until the AI assistant is opened to users
        for spec in self.extra.values():
            specs.append((spec["key"], spec["title"], spec["text"], lambda k=spec["key"]: self.open_extra(k)))
        for key, title, text, action in specs:
            card = Card(key, title, text)
            card.button.clicked.connect(lambda _=False, f=action: f())
            self.cards[key] = card
            flow.addWidget(card.widget)
        body.addWidget(holder)
        if self.a.beamline.manual:                          # this PC has no data acquisition: the person measures
            self.cards["acquisition"].button.setEnabled(False)
            self.cards["acquisition"].button.setToolTip("Manual mode: measure on the beamline PC; this PC reads the "
                                                        "new files of the data folder.")
        self.info = label("", "muted")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        body.addWidget(self.info)
        body.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.setCentralWidget(scroll)
        self.statusBar().setSizeGripEnabled(True)
        self.resize(1100, 600)

    def say(self, text: str) -> None:
        self.info.setText(text)

    def refresh(self):
        """The facts of the cards (cheap: nothing is asked from other programs)."""
        c = self.cards
        if self.link.proc is not None and self.link.proc.poll() is not None:
            self.viewer_up = False                          # ARPES viewer's process ended
        n = len(self.a.stage.session.layout.samples) if self.placed else 0
        c["samples"].set_facts(f"{self.plate_key} · {self.optic}" + (f" · {n} samples" if self.placed else ""))
        up = "starting …" if self._viewer_busy else "open" if self.viewer_up else "not started"
        c["viewer"].set_facts(up)
        agent = "paused" if self.positions.agent.paused else "ready"
        waiting = len(self.a.proposals.pending())
        if "assistant" in c:
            c["assistant"].set_facts(f"agent {agent}" + (f" · {waiting} waiting" if waiting else ""))
        if self.launch_command():
            c["motors"].set_facts("Python Control's program")
        else:
            c["motors"].set_facts("read only · " + ("Tango" if self.chamber.source == "tango" else "file"))
        c["positions"].set_facts(f"{len(self.a.stage.target_names())} targets")
        acq = self.acquisition
        if self.a.beamline.manual:
            c["acquisition"].set_facts("not on this PC (manual mode)")
        elif self.launch_command():
            c["acquisition"].set_facts("Python Control's program")
        else:
            c["acquisition"].set_facts(("read only · Tango" if acq.backend == "tango" else "simulation")
                                       + (" · scan running" if acq.busy() else ""))
        for key, spec in self.extra.items():
            c[key].set_facts(spec.get("facts", ""))
        self.statusBar().showMessage(f"Open windows: {self.open_count()}")

    def open_count(self) -> int:
        n = 1 + sum(1 for w in (self.samples, self.assistant, self.positions, *self.extra_windows.values())
                    if w is not None and w.isVisible())
        n += sum(1 for w in self.chamber.ctx.windows.values() if w is not None)
        n += self.acquisition.open_count()
        return n + (1 if self.viewer_up else 0)

    def bring_to_front(self):
        """Another start of the program asked for this panel."""
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()

    @staticmethod
    def raise_window(w):
        w.showNormal() if w.isMinimized() else w.show()
        w.raise_()
        w.activateWindow()
        return w

    # ------------------------------------------------------------------ the data folder
    def _browse(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Data folder", self.a.data.path)
        if path:
            self.set_data_folder(path)

    def set_data_folder(self, path: str) -> bool:
        """Use `path` as the beamtime's data folder (made if it does not exist); ARPES viewer lists it."""
        path = (path or "").strip()
        if not path or os.path.abspath(path) == self.a.data.path:
            self.folder_edit.setText(self.a.data.path)
            return False
        try:
            os.makedirs(path, exist_ok=True)
            self.a.data.set(path)
        except (OSError, ValueError) as exc:
            self.say(f"<span style='color:#c00'>Data folder: {exc}</span>")
            self.folder_edit.setText(self.a.data.path)
            return False
        self.folder_edit.setText(self.a.data.path)
        self.a.journal.add("data_folder", path=self.a.data.path, by="person")
        self.say(f"Data folder: {self.a.data.path}")
        if self.viewer_up:
            self._async(lambda: self.link.add([self.a.data.path]))
        return True

    # ------------------------------------------------------------------ Samples & devices
    def _set_optic(self, optic: str) -> None:
        axis = "CAP S" if "capillary" in optic else "ZP S"
        self.a.beamline.optic_axis = axis
        if hasattr(self, "chamber"):
            self.chamber.set_optic(axis)

    def open_samples(self):
        if self.samples is not None and self.samples.isVisible():
            return self.raise_window(self.samples)
        out = self.ask_setup(self.plate_key, self.optic, parent=self)
        if out is None:
            return None
        plate, optic = out
        same = self.placed and plate.key == self.plate_key and optic == self.optic
        self.plate, self.plate_key = plate, plate.key if plate.key != "custom" else "standard"
        self.optic = optic
        self.a.stage.start(self.plate_key, optic)
        self._set_optic(optic)
        qa = samples_window(self.a, plate, optic, self._samples_done,
                            heights_question if self.heights is None else (lambda _qa: self.heights))
        saved = os.path.join(self.a.work_path, "plate_session.json")
        if same and os.path.exists(saved):                  # reopened: the plate as it was saved
            from .._vendor.quickalignment.core.session import Session
            try:
                qa.set_session(Session.load(saved))
            except Exception as exc:                        # noqa: BLE001
                self.say(f"<span style='color:#c00'>The saved plate could not be read: {exc}</span>")
        qa.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        qa.destroyed.connect(lambda *_, w=qa: self.samples is w and setattr(self, "samples", None))
        self.samples = qa
        qa.show()
        return qa

    def _samples_done(self):
        self.placed = True
        self.positions.refresh_targets()
        n = len(self.a.stage.session.layout.samples)
        self.say(f"Samples and devices done: {n} samples and devices on the plate. Next: Targets & positions "
                 "and ARPES viewer.")

    # ------------------------------------------------------------------ ARPES viewer and its AI assistant
    def _async(self, work, then=None):
        """`work()` in a thread (a request to ARPES viewer may wait for this window's answer meanwhile);
        `then(result, error)` in the main thread."""
        def run():
            try:
                out, err = work(), None
            except Exception as exc:                        # noqa: BLE001
                out, err = None, exc
            try:
                self.bus.done.emit(then, out, err)
            except RuntimeError:                            # the panel was closed meanwhile
                pass
        threading.Thread(target=run, daemon=True).start()

    def _finished(self, then, out, err):
        if then is not None:
            then(out, err)

    def start_viewer(self, then=None):
        """ARPES viewer started with its bridge and the data folder listed (once); then `then()`."""
        if self.viewer_up:
            if then:
                then()
            return
        if then:
            self._after_start.append(then)
        if self._viewer_busy:
            return
        self._viewer_busy = True
        self.positions.status.setText("ARPES viewer: starting …")
        self.cards["viewer"].button.setEnabled(False)
        if "assistant" in self.cards:
            self.cards["assistant"].button.setEnabled(False)

        def work():
            message = self.link.start()
            self.link.add([self.a.data.path])
            return message

        def done(message, error):
            self._viewer_busy = False
            self.cards["viewer"].button.setEnabled(True)
            if "assistant" in self.cards:
                self.cards["assistant"].button.setEnabled(True)
            callbacks, self._after_start = self._after_start, []
            if error is not None:
                self.positions.status.setText(f"<span style='color:#c00'>{error}</span>")
                self.say(f"<span style='color:#c00'>ARPES viewer: {error}</span>")
                return
            self.viewer_up = True
            self.positions.status.setText(f"ARPES viewer: {self.a.data.path} listed")
            self.say(f"{message} {self.a.data.path} is listed.")
            for callback in callbacks:
                callback()
        self._async(work, done)

    def _viewer_closed(self):
        """ARPES viewer (and its AI assistant) was closed by the person: the rest stays open."""
        self.viewer_up = False
        self.say("ARPES viewer was closed. Open it again from its card.")

    def open_viewer(self):
        if self.viewer_up:
            self._async(lambda: self.link.python_code(RAISE_VIEWER))
        else:
            self.start_viewer()

    def open_assistant(self):
        """The AI assistant window: a window of the main panel, not of ARPES viewer."""
        if self.assistant is None or not self.assistant.isVisible():
            from .assistant_window import AssistantWindow
            w = AssistantWindow(self)
            w.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            w.destroyed.connect(lambda *_, x=w: self.assistant is x and setattr(self, "assistant", None))
            self.assistant = w
        return self.raise_window(self.assistant)

    # ------------------------------------------------------------------ the other windows
    def launch_command(self) -> list:
        return list((self.a.settings.get("python_control") or {}).get("launch") or [])

    def launch_control(self, module: str, title: str):
        """Python Control's own program for `module` (its single-instance rule: an open one comes to the front)."""
        import subprocess
        command = self.launch_command() + ["--module", module]
        try:
            subprocess.Popen(command, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.say(f"<span style='color:#c00'>{title}: Python Control could not be started ({exc})</span>")
            return None
        self.say(f"{title}: Python Control's own window (started, or brought to the front if open).")
        return command

    def open_motors(self):
        if self.launch_command():
            return self.launch_control("chamber", "Motor positions")
        return self.chamber.show()

    def open_positions(self):
        return self.raise_window(self.positions)

    def open_acquisition(self):
        if self.a.beamline.manual:
            self.say("Manual mode: no data acquisition on this PC. Measure on the beamline PC; the new files of the "
                     "data folder are read here.")
            return None
        if self.launch_command():
            return self.launch_control("acquisition", "Data acquisition")
        try:
            window = self.acquisition.open()
            if window is None and self.acquisition.note:     # the Data acquisition program came to the front
                self.say(self.acquisition.note)
            return window
        except Exception as exc:                            # noqa: BLE001 (no pytango, no TANGO_HOST ...)
            self.say(f"<span style='color:#c00'>Data acquisition: {exc}</span>")
            return None

    def open_extra(self, key):
        w = self.extra_windows.get(key)
        if w is None or not w.isVisible():
            w = self.extra[key]["open"](self)
            w.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            w.destroyed.connect(lambda *_, k=key, x=w: self.extra_windows.get(k) is x and self.extra_windows.pop(k))
            self.extra_windows[key] = w
        return self.raise_window(w)

    # ------------------------------------------------------------------ closing
    def children_open(self) -> bool:
        return self.open_count() > 1

    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        if self.confirm and self.children_open():
            answer = QtWidgets.QMessageBox.question(self, "Close", CLOSE_TEXT, QtWidgets.QMessageBox.Yes |
                                                    QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                event.ignore()
                return
        self.shutdown()
        event.accept()
        QtCore.QTimer.singleShot(0, QtWidgets.QApplication.quit)

    def shutdown(self):
        """Close every window opened from the panel, stop what they read, end ARPES viewer."""
        if self._closing:
            return
        self._closing = True
        self.timer.stop()
        for w in [self.samples, self.assistant, *self.extra_windows.values()]:
            if w is not None:
                try:
                    w.close()
                except RuntimeError:                        # already deleted
                    pass
        self.samples, self.assistant, self.extra_windows = None, None, {}
        self.chamber.close_all()                           # Motor positions and the panels opened from it
        self.acquisition.close_all()                       # Data acquisition: scan stopped, windows closed
        self.positions.shutdown()
        self.server.close()
        self.link.close()                                  # ARPES viewer's process, with its AI assistant
        self.viewer_up = False
        if self.guard is not None:
            self.guard.close()
        self.a.journal.add("end", reason="main panel closed")
