"""The Beamtime Assistant's main panel: the one window the program opens, with a card for each part.

    Data storage   Python Control's data connection: the project (proposal number and its password, or
                   com-antares) -> Connect -> the folder of the new files (the project folder on Ruche)

    Panels
    [Current optics] [Samples & devices] [Targets & positions] [ARPES viewer] [Data acquisition]
    [Motor positions] [AI assistant] ([Digital twin])

The parts:
* Data storage (the top) is the connection Data acquisition's scans use: Data acquisition runs in this process
  (ui/acquisition_host.py; it has no Data storage card of its own, and Python Control's main panel no Data
  acquisition card: this is the only place it is opened from).
* Until the project folder is connected, Samples & devices, ARPES viewer and Data acquisition are greyed (on the
  beamline servers, where the connection is required; elsewhere a local data folder is used instead).
* Current optics: Zone plate + OSA, Capillary or Macro mirror, ONE global setting (Python Control's
  config/current_optics.py) that every program reads when it needs the optic: Samples & devices, Targets &
  positions, Motor positions, and Data acquisition's anti-collision and scan forms.
* Samples & devices: a sample configuration prepared in QuickAlignment, chosen from the connected folder, shown
  (display only, Set SN by eye kept; ui/workbench.py); Samples and devices done -> Targets & positions.
* Targets & positions: QuickAlignment's own window with its Stage & Optics and Rotate sample tabs; ARPES viewer's
  buttons (Cursor -> Targets & positions, Line -> SRn, Cursor -> lens axis) put the next positions there (ui/targets.py); Go to
  position… sends them to the motors (safety checks, approved in the agent window; ui/move_measure.py). Without a
  sample configuration it opens with only QuickAlignment's Quick sample rotation (without pre-setup) tab.

Every card opens one window, a child of the main panel. ARPES viewer is a program of its own (viewer_app.py), started
and listed with the data; the AI assistant (ui/assistant_window.py) monitors all the cards; Motor positions is
Python Control's Main Chamber Positions (ui/chamber.py; with "python_control": {"launch": [...]}, the beamline
servers, Python Control's own program instead).

Closing the main panel closes all of them (ARPES viewer's process and Data acquisition included; a running scan is
stopped after a question), stops what they read and ends the program. There is only one main panel: starting the
program again brings the open one to the front (ui/single_instance.py).

The look of the cards (and the flow layout that wraps them) is Python Control's main panel's.
"""
from __future__ import annotations

import os
import threading

from ._qt import QtCore, QtGui, QtWidgets, Signal
from . import single_instance
from .workbench import ask_setup, choose_sample_config, heights_question, samples_window

TITLE = "ANTARES Beamtime Assistant — main panel"
CLOSE_TEXT = ("Closing the main panel closes everything opened from it: Samples & devices, Targets & positions, "
              "ARPES viewer with the AI assistant (datasets computed there and not saved are lost), Motor positions "
              "and Data acquisition with its windows.\n\n"
              "It sends nothing to the beamline.\n\n"
              "Close the main panel?")
PROJECT_TEXT = ("\n\nThe project folder %s:\n"
                "  Keep the project: the next start goes back to it (com-antares at once; a proposal when its "
                "password is typed: it is never stored).\n"
                "  Disconnect: the project is forgotten (as the Disconnect button of Data storage).")
SCAN_TEXT = ("\n\nA SCAN IS RUNNING in Data acquisition: closing stops the scan loop (the axes stay where they are, "
             "the analyser is asked to stop; the points measured stay in the file).")
RAISE_VIEWER = ("w = A.win\n"
                "w.showNormal() if w.isMinimized() else w.show()\n"
                "w.raise_()\n"
                "w.activateWindow()\n")
NEEDS_DATA = "Connect the project folder first (Data storage, at the top)."
GATED = ("samples", "viewer", "acquisition")          # greyed until the data are connected
NEEDS_CONFIG = "Choose a sample configuration first (Samples & devices)."
QUICK_ONLY = ("No sample configuration yet: Targets & positions has only the Quick sample rotation (without "
              "pre-setup); choose a sample configuration (Samples & devices) for Stage & Optics and Rotate sample.")


def optics_module():
    """Python Control's config/current_optics.py (the global optic in use)."""
    from .. import python_control
    python_control.ensure()
    from config import current_optics
    return current_optics


def qa_optic(name: str) -> str:
    """The optic of QuickAlignment's model for a global optic: the macro mirror has no model of its own there (no
    optic body near the sample; the zone plate's stage constants are used)."""
    from .._vendor.quickalignment.core.stage import OPTIC_TYPES
    co = optics_module()
    return {co.CAPILLARY: "capillary"}.get(name, OPTIC_TYPES[0])


class _Bus(QtCore.QObject):
    done = Signal(object, object, object)             # (callback, result, error) from a worker thread


class Card:
    """One card of the panel: a title, what it is, a line of facts and its button."""

    def __init__(self, key, title, text, button_text="Open", width=330, height=150, widget=None):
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
        row.addWidget(widget if widget is not None else self.button)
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
        from .acquisition_host import AcquisitionHost
        from .chamber import Chamber, PositionsWindow
        from .viewer_link import ViewerLink
        from .workbench_link import WorkbenchServer
        self.a = assistant
        self.heights, self.confirm, self._closing = heights, confirm, False
        self.ask_setup = ask_setup                          # (kept for the twin's tools; the plate is the config's)
        self.ask_config = self._ask_config                  # replaced in tests and screenshots (no dialog)
        self.ask_close = self._ask_close                    # closing with a project connected (keep / disconnect)
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, True)
        self.setWindowTitle(TITLE)
        st = assistant.settings
        co = optics_module()
        try:
            given = co.normalise(st.get("optic") or co.CAPILLARY)
        except ValueError:
            given = co.CAPILLARY
        self.optic = co.read(given)                         # the global optic in use (Current optics)
        self.plate_key, self.plate = st["plate"], None
        self.config_path = None                             # the sample configuration shown in Samples & devices
        self.config_label = ""                              # ... as '<sub folder>/<file>' (Targets & positions card)
        self._chosen = {}
        self.placed = False                                 # Samples and devices done once
        st["optic"] = qa_optic(self.optic)
        from .._vendor.quickalignment.agent.common import optic_type
        # the stage session is started by the Assistant with the optic of its settings (default capillary): started
        # again here when the global optic is another one, so that its configuration is the optic's (owner,
        # 2026-12-14: Zone plate + OSA chosen, Targets & positions opened with the capillary's configuration)
        if not getattr(assistant.stage.session, "started", False) or \
                getattr(assistant.stage.session, "optic", None) != optic_type(qa_optic(self.optic)):
            assistant.stage.start(self.plate_key, qa_optic(self.optic))
        self.samples = None
        self.targets = None                                 # Targets & positions (QuickAlignment's window)
        self.assistant = None
        self.extra = {spec["key"]: spec for spec in extra}
        self.extra_windows: dict = {}
        self.link = ViewerLink(st)
        self.viewer_up, self._viewer_busy, self._after_start = False, False, []
        self.bus = _Bus()
        self.bus.done.connect(self._finished)
        self.chamber = Chamber(assistant)                   # Python Control's context, on the experiment info
        self._set_optic(self.optic)
        self.positions = PositionsWindow(assistant, self.chamber, self.link)
        self.positions.on_viewer_closed = self._viewer_closed
        self.positions.on_reveal = self._reveal_positions
        self.server = WorkbenchServer(self.positions.handle, self.positions)   # ARPES viewer's buttons, the agent
        # Data acquisition in this process (not with backend "manual": this PC does not measure)
        self.acq = None if assistant.beamline.manual else AcquisitionHost(assistant, self.show_data_storage)
        if self.acq is not None:                            # Data acquisition's "Current optics" box: this panel's
            self.acq.optic_host = self.set_optic
        assistant.acquisition = self.acq                    # the AI agent's scans of Data acquisition (agent/tools.py)
        self.storage = None                                 # Python Control's Data storage card (top)
        from .move_measure import MoveMeasure
        self.move_measure = MoveMeasure(self)               # Targets & positions: Go to position
        assistant.busy_elsewhere = self.busy_elsewhere      # the AI agent waits while the person measures or moves
        self._was_connected = False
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
        title_row = QtWidgets.QHBoxLayout()
        title_row.addWidget(label("ANTARES Beamtime Assistant", "pageTitle"))
        title_row.addStretch(1)
        print_button = QtWidgets.QPushButton("Print / PDF...")      # owner 2026-12-16 (Python Control's printing)
        print_button.setToolTip("Print this panel (its picture and what its cards show), or save it as PDF  (Ctrl+P)")
        print_button.clicked.connect(self.print_page)
        title_row.addWidget(print_button)
        QtWidgets.QShortcut(QtGui.QKeySequence.Print, self, activated=self.print_page)
        body.addLayout(title_row)
        sub = label(f"Backend {self.a.settings['backend']} · autonomy {self.a.settings['autonomy']} · "
                    "a window per card; closing this window closes them all.", "muted")
        body.addWidget(sub)

        self.storage_box = QtWidgets.QGroupBox("Data storage: the project folder (connect first: Samples && devices, "
                                               "ARPES viewer and Data acquisition open then)")
        column = QtWidgets.QVBoxLayout(self.storage_box)
        self.folder_quick = None
        if self.acq is not None:
            try:
                self.storage = self.acq.connection_card()
                column.addWidget(self.storage)
            except Exception as exc:                        # noqa: BLE001 (Python Control not usable here)
                self.acq = None
                column.addWidget(label(f"Data storage not available: {exc}", "warn"))
        if self.storage is not None:                        # the folder of the new files and their prefix, changed
            quick = QtWidgets.QHBoxLayout()                 # at any time (no reconnection; not during a scan)
            self.folder_quick = QtWidgets.QPushButton("Change folder / prefix…")
            self.folder_quick.setObjectName("command")
            self.folder_quick.setToolTip("The subfolder of the project where the new files go, and the start of their "
                                         "names: chosen or made in the project, without connecting again")
            self.folder_quick.clicked.connect(self.change_folder)
            self.folder_line = label("", "cardTitle")
            self.folder_line.setWordWrap(True)
            self.folder_line.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            quick.addWidget(self.folder_line, 1)
            quick.addWidget(self.folder_quick)
            column.addLayout(quick)
            if hasattr(self.storage, "lock_also"):     # greyed out while a scan runs, with the card's inputs
                self.storage.lock_also(self.folder_quick)
        # where no connection is needed (development PC, the twin, manual mode): a local data folder
        self.folder_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.folder_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.folder_note = label("No connection needed on this computer: local data folder", "rowName")
        row.addWidget(self.folder_note)
        self.folder_edit = QtWidgets.QLineEdit(self.a.data.path)
        self.folder_edit.setPlaceholderText("Folder of the beamtime's data")
        self.folder_edit.editingFinished.connect(lambda: self.set_data_folder(self.folder_edit.text()))
        browse = QtWidgets.QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder_edit, 1)
        row.addWidget(browse)
        column.addWidget(self.folder_row)
        self.folder_row.setVisible(not self.connection_required())
        body.addWidget(self.storage_box)

        body.addWidget(label("Panels", "sectionTitle"))
        holder = QtWidgets.QWidget()
        flow = FlowLayout(holder, 0, 12)
        self.cards: dict[str, Card] = {}
        launch = self.launch_command()
        co = optics_module()
        self.optic_box = QtWidgets.QComboBox()
        for name in co.OPTICS:
            self.optic_box.addItem(co.TITLES[name], name)
        self.optic_box.setCurrentIndex(max(0, self.optic_box.findData(self.optic)))
        self.optic_box.setToolTip("The focusing optic in use, for every program (written to "
                                  f"{co.path()}): Samples & devices, Targets & positions, Motor positions, Data "
                                  "acquisition (anti-collision, scan forms)")
        self.optic_box.activated.connect(lambda _i: self.set_optic(self.optic_box.currentData()))
        specs = [
            ("optics", "Current optics",
             "The focusing optic in use: Zone plate + OSA, Capillary or Macro mirror (no optic: ZP, OSA and capillary "
             "parked). One setting for every program (QuickAlignment, Motor positions, Data acquisition).", None),
            ("samples", "Samples & devices",
             "A sample configuration prepared in QuickAlignment, chosen from the connected folder and shown (display "
             "only); Set SN by eye, then Samples and devices done.", self.open_samples),
            ("positions", "Targets & positions",
             "QuickAlignment's Stage & Optics and Rotate sample on the plate of Samples & devices; ARPES viewer's "
             "buttons (Cursor -> Targets & positions, Line → SRn, Cursor → lens axis) put the next positions there. "
             "Without a sample configuration: the quick sample rotation (without pre-setup) only.",
             self.open_positions),
            ("viewer", "ARPES viewer",
             "SPEM images, maps and cuts (experimental version), with the Beamtime Assistant's buttons. A program "
             "of its own; it lists the files of the project.", self.open_viewer),
            ("acquisition", "Data acquisition",
             "Python Control's Data acquisition: Analyser, SPEM, Focus, Map/Cut, Photon energy, Scan sequence, "
             "Beamline alignment, Data viewer (staff: Motor scan, SigRay vs MCP). In this program: its scans use "
             "the Data storage above.", self.open_acquisition),
            ("motors", "Motor positions",
             "Python Control's Main Chamber Positions: its own program, the same window as its launcher (reading and "
             "writing as that program)." if launch else
             "Python Control's Main Chamber Positions, read only: the beamline through PyTango, or the file in ARPES "
             "viewer (settings); the next positions in its set-point fields.", self.open_motors),
            ("assistant", "AI assistant",
             "Monitors all the cards: the prompt for an AI app, the agent's steps with the motors each one moved, "
             "what waits for approval, the journal. Independent of ARPES viewer.", self.open_assistant),
        ]
        if not (self.a.settings.get("ui") or {}).get("ai_assistant", True):
            specs = [s for s in specs if s[0] != "assistant"]  # hidden until the AI assistant is opened to users
        for spec in self.extra.values():
            specs.append((spec["key"], spec["title"], spec["text"], lambda k=spec["key"]: self.open_extra(k)))
        for key, title, text, action in specs:
            card = Card(key, title, text, widget=self.optic_box if key == "optics" else None)
            if action is not None:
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
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(page)
        self.setCentralWidget(self.scroll)
        self.statusBar().setSizeGripEnabled(True)
        self.resize(1100, 760)

    def say(self, text: str) -> None:
        self.info.setText(text)

    # ------------------------------------------------------------------ Data storage: the gate of the cards
    def connection_required(self) -> bool:
        return self.acq is not None and self.acq.required()

    def data_ready(self) -> bool:
        """The project folder is connected (or no connection is needed on this computer)."""
        if not self.connection_required():
            return True
        return self.acq.connected()

    def change_folder(self) -> bool:
        """The folder of the new files and the prefix of their names (Python Control's folder window), without
        connecting again; refused while a scan runs."""
        if self.storage is None or not self.acq.connected():
            self.say("Connect the project first (Data storage).")
            return False
        done = bool(self.storage._choose_folder())
        if done:
            link = self.acq.link()
            where = os.path.join(link.root, link.sample).rstrip("/")
            self.a.journal.add("data_folder_changed", folder=where, prefix=link.prefix, by="person")
            self.say(f"New files: {where}/{link.prefix or link.default_prefix()}_<time>.nxs")
        self.refresh()
        return done

    def _show_folder_line(self):
        if self.folder_quick is None:
            return
        link = self.acq.link() if self.acq is not None else None
        if link is not None and link.connected:
            where = os.path.join(link.root, link.sample).rstrip("/")
            text = f"New files: {where}/{link.prefix or link.default_prefix()}_<YYYY-MM-DD_HH-MM-SS>.nxs"
        else:
            text = "New files: connect the project first"
        if self.folder_line.text() != text:
            self.folder_line.setText(text)
        busy = self.scan_running()
        self.folder_quick.setEnabled(bool(link is not None and link.connected) and not busy)
        self.folder_quick.setToolTip("A scan is running: change the folder after its end." if busy else
                                     "The subfolder of the project where the new files go, and the start of their "
                                     "names: chosen or made in the project, without connecting again")

    def show_data_storage(self):
        """Data acquisition's "Show in the Beamtime Assistant": this panel with its Data storage to the front."""
        self.bring_to_front()
        self.scroll.ensureWidgetVisible(self.storage_box)
        if self.storage is not None:
            self.storage.project.setFocus()
        return self

    def _connection_changed(self, connected: bool):
        link = self.acq.link() if self.acq is not None else None
        if connected and link is not None:
            where = os.path.join(link.root, link.sample).rstrip("/")
            self.a.journal.add("data_connection", project=link.project, folder=where, by="person")
            if link.direct and os.path.isdir(where):        # com-antares: the files are readable here
                self.set_data_folder(where)
            self.say(f"Data storage connected: {where}. Samples & devices, ARPES viewer and Data acquisition can be "
                     "opened.")
        elif not connected:
            self.say("Data storage NOT connected: Samples & devices, ARPES viewer and Data acquisition are locked.")

    def refresh(self):
        """The facts of the cards and the gate of Data storage (cheap: nothing is asked from other programs)."""
        c = self.cards
        ready = self.data_ready()
        if self.acq is not None and self.connection_required():
            connected = self.acq.connected()
            if connected != self._was_connected:
                self._was_connected = connected
                self._connection_changed(connected)
        self._show_folder_line()
        for key in GATED:
            card = c[key]
            enabled = ready
            if key == "viewer":
                enabled = ready and not self._viewer_busy
            if key == "acquisition" and self.a.beamline.manual:
                enabled = False
            card.button.setEnabled(enabled)
            if not ready:
                card.button.setToolTip(NEEDS_DATA)
            elif card.button.toolTip() == NEEDS_DATA:
                card.button.setToolTip("")
        if self.link.proc is not None and self.link.proc.poll() is not None:
            self.viewer_up = False                          # ARPES viewer's process ended
        co = optics_module()
        c["optics"].set_facts("global · " + co.TITLES[self.optic])
        n = len(self.a.stage.session.layout.samples) if self.placed else 0
        lock = "" if ready else "locked · "
        c["samples"].set_facts(lock + f"{self.plate_key}" + (f" · {n} samples" if self.placed else ""))
        up = "starting …" if self._viewer_busy else "open" if self.viewer_up else "not started"
        c["viewer"].set_facts(lock + up)
        agent = "paused" if self.positions.agent.paused else "ready"
        waiting = len(self.a.proposals.pending())
        if "assistant" in c:
            c["assistant"].set_facts(f"agent {agent}" + (f" · {waiting} waiting" if waiting else ""))
        if self.launch_command():
            c["motors"].set_facts("Python Control's program")
        else:
            c["motors"].set_facts("read only · " + ("Tango" if self.chamber.source == "tango" else "file"))
        positions = c["positions"]
        if self.config_label:                               # which configuration, in blue (bottom left of the card)
            positions.set_facts(self.config_label)
            positions.facts.setStyleSheet("color: #1565c0;")
            positions.facts.setToolTip(f"Sample configuration: {self.config_path}\n"
                                       f"{len(self.a.stage.target_names())} targets")
        else:
            positions.set_facts("no sample configuration yet · quick rotation only")
            positions.facts.setStyleSheet("")
            positions.facts.setToolTip("")
        positions.button.setEnabled(True)
        positions.button.setToolTip("" if self.config_path else QUICK_ONLY)
        if self.a.beamline.manual:
            c["acquisition"].set_facts("not on this PC (manual mode)")
        else:
            c["acquisition"].set_facts(lock + (self.acq.facts() if self.acq is not None else "not available"))
        for key, spec in self.extra.items():
            c[key].set_facts(spec.get("facts", ""))
        self.statusBar().showMessage(f"Open windows: {self.open_count()}")

    def _windows(self):
        return (self.samples, self.targets, self.assistant, *self.extra_windows.values())

    def open_count(self) -> int:
        n = 1
        for w in self._windows():
            try:
                n += 1 if w is not None and w.isVisible() else 0
            except RuntimeError:                            # deleted
                pass
        n += sum(1 for w in self.chamber.ctx.windows.values() if w is not None)
        if self.acq is not None and self.acq.ctx is not None:
            n += len(self.acq.ctx.windows) + (1 if self.acq.is_open() else 0)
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

    # ------------------------------------------------------------------ the local data folder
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

    # ------------------------------------------------------------------ Current optics
    def _set_optic(self, name: str) -> None:
        """The optic in use for the Assistant's parts. Macro mirror = no optic: ZP, OSA and capillary parked (their
        bodies out of the anti-collision model, no optic axis moved by Go to position, Data acquisition's setup
        "Beam, no optic")."""
        co = optics_module()
        axis = co.AXIS.get(name) or "ZP S"                  # the macro mirror: ZP S shown (parked)
        self.a.beamline.optic_axis = axis
        self.chamber.set_optic(axis)
        no_optic = name == co.MACRO_MIRROR
        self.a.stage.no_optic = no_optic
        if self.a.world is not None:                        # the digital twin follows (its spot, its optic axis)
            self.a.world.set_optic(name)
        if getattr(self, "targets", None) is not None:
            self.targets.no_optic = no_optic
        if getattr(self, "acq", None) is not None and self.acq.ctx is not None:
            self.acq.follow_optic()

    def set_optic(self, name: str) -> str:
        """The global optic in use (for every program); QuickAlignment's model follows."""
        co = optics_module()
        name = co.normalise(name)
        if self.acq is not None and self.acq.ctx is not None and self.acq.ctx.scans.is_busy():
            self.say("<span style='color:#c00'>A scan is running: the optic is changed after it.</span>")
            self.optic_box.setCurrentIndex(max(0, self.optic_box.findData(self.optic)))
            return self.optic
        try:
            co.write(name, by="Beamtime Assistant")
        except OSError as exc:
            self.say(f"<span style='color:#c00'>Current optics not saved: {exc}</span>")
        old, self.optic = self.optic, name
        self.optic_box.setCurrentIndex(max(0, self.optic_box.findData(name)))
        model = qa_optic(name)
        self.a.settings["optic"] = model
        self._set_optic(name)
        if self.placed:                                     # the plate stays; the optic's configuration changes
            from .._vendor.quickalignment.core.calibration import CalibrationStore
            from .. import settings as settings_module
            store = CalibrationStore(str(settings_module.resolve(self.a.settings["stage_configs"])))
            record = store.latest(model)
            self.a.stage.adopt(self.a.stage.session.layout, record, model)
            if self.targets is not None:
                self.targets._on_record(record)
                self.targets.stage.goto_label.hide()        # computed with the old configuration
        else:
            self.a.stage.start(self.plate_key, model)
            if self.targets is not None:                    # the quick rotation without pre-setup: the new optic
                self.targets_window(rebuild=True, quick=bool(getattr(self.targets, "quick", False)))
        self.a.journal.add("optic", optic=name, before=old, by="person")
        note = (" = no optic: ZP, OSA and capillary parked (out of the anti-collision; QuickAlignment uses the zone "
                "plate's stage constants; Data acquisition: setup Beam, no optic)") if name == co.MACRO_MIRROR else ""
        self.say(f"Current optics: {co.TITLES[name]}, for every program{note}.")
        self.refresh()
        return name

    # ------------------------------------------------------------------ Samples & devices
    def _ask_config(self, parent):
        link = self.acq.link() if self.acq is not None and self.acq.connected() else None
        self._chosen = {}
        return choose_sample_config(parent, link, self.a.data.path, self._chosen)

    def _label_of(self, path: str) -> str:
        """'<sub folder>/<file>' of the configuration chosen (from the choice; else the path in the data folder)."""
        if self._chosen.get("label") and (self._chosen.get("path") in (None, path)):
            return self._chosen["label"]
        try:
            rel = os.path.relpath(path, self.a.data.path)
        except ValueError:
            rel = path
        return os.path.basename(path) if rel.startswith("..") else rel.replace(os.sep, "/")

    def open_samples(self):
        if self.samples is not None and self.samples.isVisible():
            return self.raise_window(self.samples)
        if not self.data_ready():
            self.say(NEEDS_DATA)
            return None
        path = self.ask_config(self)
        if not path:
            return None
        from .._vendor.quickalignment.core.session import Session
        try:
            session = Session.load(path)
        except Exception as exc:                            # noqa: BLE001
            self.say(f"<span style='color:#c00'>The sample configuration could not be read: {exc}</span>")
            return None
        plate = session.layout.plate
        model = qa_optic(self.optic)
        saved = os.path.join(self.a.work_path, "plate_session.json")
        if self.placed and path == self.config_path and os.path.exists(saved):
            try:                                            # reopened: with the SN set by eye meanwhile
                session = Session.load(saved)
            except Exception as exc:                        # noqa: BLE001
                self.say(f"<span style='color:#c00'>The saved plate could not be read: {exc}</span>")
        self.plate, self.plate_key = plate, plate.key if plate.key != "custom" else "standard"
        self.config_path = path
        self.config_label = self._label_of(path)
        self.a.stage.start(self.plate_key, model)
        qa = samples_window(self.a, plate, model, self._samples_done,
                            heights_question if self.heights is None else (lambda _qa: self.heights),
                            session=session)
        qa.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        qa.destroyed.connect(lambda *_, w=qa: self.samples is w and setattr(self, "samples", None))
        self.samples = qa
        # Targets & positions opens on this configuration from now on (Samples and devices done takes it over again,
        # with the SN set by eye and the answer about the heights)
        self.a.stage.adopt(qa.editor.layout_model, qa.stage.record, model)
        self.positions.refresh_targets(new_configuration=True)
        if self.targets is not None:
            self.targets_window(rebuild=True)
        self.a.journal.add("sample_configuration", path=path, label=self.config_label, plate=plate.name,
                           samples=[s.name for s in session.layout.samples])
        qa.show()
        self.say(f"Samples & devices: {os.path.basename(path)} ({len(session.layout.samples)} samples and devices).")
        return qa

    def _samples_done(self):
        """Samples and devices done: the targets of the plate; Samples & devices closed, Targets & positions shown."""
        self.placed = True
        self.positions.refresh_targets(new_configuration=True)
        n = len(self.a.stage.session.layout.samples)
        self.targets_window(rebuild=True)
        self.open_positions()
        self.say(f"Samples and devices done: {n} samples and devices on the plate. Next: Targets & positions "
                 "and ARPES viewer.")

    # ------------------------------------------------------------------ Targets & positions
    def targets_window(self, rebuild=False, quick=False):
        """QuickAlignment's Stage & Optics and Rotate sample with the targets page (made when first needed)."""
        from .targets import targets_window
        if self.targets is not None and not rebuild:
            return self.targets
        if self.targets is not None:
            old = self.targets
            old.close()
            old.deleteLater()
        motors = None
        try:
            now = self.chamber.current()
            if now:
                motors = self.a.stage.motors(now)
        except Exception:                                   # noqa: BLE001 (no positions known)
            motors = None
        self.targets = targets_window(self.a, qa_optic(self.optic), motors, self.move_measure,
                                      quick=quick, found=self.save_found_sample)
        try:                                                # Print / PDF..., attached from here (_vendor unchanged)
            from widgets import printing
            printing.attach(self.targets, "Targets & positions", program=self._print_program())
        except Exception:                                   # noqa: BLE001 (printing is a convenience)
            pass
        self.targets.no_optic = self.optic == optics_module().MACRO_MIRROR
        return self.targets

    def _print_program(self):
        return "Beamtime Assistant (backend %s)" % self.a.settings.get("backend", "?")

    def print_page(self):
        """Print / PDF of the main panel (widgets/printing.py of Python Control): its picture, and the readings and
        tables its cards show."""
        from widgets import printing
        return printing.print_window(self, None, "Beamtime Assistant - main panel", self._print_program())

    def _reveal_positions(self):
        """ARPES viewer's request answered (PositionsWindow.handle): into Targets & positions."""
        from .targets import show_answer
        p = self.positions
        result = p.last if p.fresh else None
        p.fresh = False
        html = p.result.toHtml() if result is not None else ""
        base = getattr(p, "last_file_motors", None) if result is not None else None
        if not self.config_path:                            # the quick rotation only: no Stage & Optics to fill
            window = self.raise_window(self._positions_window())
            self.say(p.status.text() if result is not None else QUICK_ONLY)
            return window
        return show_answer(self._positions_window(), result, html, p.status.text(), base)

    def open_positions(self):
        """Without a sample configuration: the Quick sample rotation (without pre-setup) tab only; the plate mounted is
        asked first, as QuickAlignment does at its start (owner, 2026-12-14)."""
        if not self.config_path:
            if self.targets is None or not getattr(self.targets, "quick", False):
                plate = self.ask_quick_plate(self, self.a.stage.session.layout.plate)
                if plate is None:
                    return None
                self.a.stage.session.layout.plate = plate
                self.plate_key = plate.key if plate.key != "custom" else "standard"
                self.a.journal.add("plate", plate=plate.name, by="person", why="quick rotation")
                if self.targets is not None:
                    self.targets_window(rebuild=True, quick=True)
            self.say(QUICK_ONLY)
        return self.raise_window(self._positions_window())

    def ask_quick_plate(self, parent, current):
        """The plate mounted, before the quick rotation (QuickAlignment's own plate question); None: cancelled. Tests
        replace it."""
        from .._vendor.quickalignment.ui.plate_choice import ask_plate
        return ask_plate(current, parent)

    # ------------------------------------------------------------------ a sample found without pre-setup
    def ask_found_sample(self, parent, default: str) -> str | None:
        """After Read the motors now in the quick rotation: the sample is found; save its position? The name of the
        sample, or None (not saved). Tests replace it."""
        answer = QtWidgets.QMessageBox.question(
            parent, "Save the sample position?",
            "The motors were read: the sample is found here (on the beam, in focus).\n\nSave this sample position as "
            "a sample configuration? Its position on the plate (x, y) and its height H come from the optic position in "
            "focus (an estimate, as the quick rotation). Saved, it is the sample configuration in use: Targets & "
            "positions then opens with Stage & Optics and Rotate sample on it.",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes)
        if answer != QtWidgets.QMessageBox.Yes:
            return None
        name, ok = QtWidgets.QInputDialog.getText(parent, "Save the sample position", "Name of the sample:",
                                                  text=default)
        name = name.strip() if ok else ""
        return name or None

    def save_found_sample(self, qa):
        """The quick rotation's 1. Current position (just read from the motors) as a sample configuration of one
        sample: located by the optic focus (QuickRotationPanel.locate), saved in <work folder>/sample_configs (and in
        the folder of the new files of the project when connected), then used as the configuration chosen."""
        import re
        import time
        from .._vendor.quickalignment.core.geometry import Sample, SampleLayout
        from .._vendor.quickalignment.core.session import Session
        quick = qa.quick_rotation
        name = self.ask_found_sample(qa, "Sample_1")
        if not name:
            return None
        try:
            u, v, w = quick.locate()
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(qa, "Save the sample position", f"Not saved: {exc}")
            return None
        plate = quick.model().plate
        layout = SampleLayout(plate=plate, samples=[Sample(name=name, u=u, v=v, height=w - plate.total_thickness)])
        session = Session(layout=layout, motors=quick.measured.value())
        folder = os.path.join(self.a.work_path, "sample_configs")
        safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", name)[:40] or "sample"
        path = os.path.join(folder, f"{safe}_{time.strftime('%Y-%m-%d_%H%M%S')}.json")
        try:
            os.makedirs(folder, exist_ok=True)
            session.save(path)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(qa, "Save the sample position", f"Not saved: {exc}")
            return None
        label, where = f"sample_configs/{os.path.basename(path)}", path
        link = self.acq.link() if self.acq is not None and self.acq.connected() else None
        if link is not None:                                # in the project too: offered in Samples & devices
            rel = "/".join(p for p in (getattr(link, "sample", ""), os.path.basename(path)) if p)
            try:
                link.access.put(path, rel)
                label, where = rel, f"{path} and the project ({rel})"
            except Exception as exc:                        # noqa: BLE001 (kept here; said)
                where = f"{path} (not copied to the project: {exc})"
        self.use_configuration(path, label, session, qa.stage.record)
        self.a.journal.add("sample_found_saved", path=path, sample=name, x=round(u, 4), y=round(v, 4),
                           height=round(w - plate.total_thickness, 4))
        self.say(f"Sample position saved: {name} at x = {u:.3f}, y = {v:.3f} mm, H = {w - plate.total_thickness:.3f} "
                 f"mm ({where}). It is the sample configuration in use: Targets & positions has Stage & Optics and "
                 "Rotate sample on it.")
        return path

    def use_configuration(self, path: str, label: str, session, record):
        """A sample configuration made here (not chosen in Samples & devices): in use as if chosen and done."""
        model = qa_optic(self.optic)
        plate = session.layout.plate
        self.plate, self.plate_key = plate, plate.key if plate.key != "custom" else "standard"
        self.config_path, self.config_label = path, label
        self._chosen = {"path": path, "label": label}
        self.a.stage.start(self.plate_key, model)
        self.a.stage.adopt(session.layout, record, model)
        self.placed = True
        self.positions.refresh_targets(new_configuration=True)
        self.a.journal.add("sample_configuration", path=path, label=label, plate=plate.name,
                           samples=[s.name for s in session.layout.samples])
        self.targets_window(rebuild=True)
        self.refresh()
        return self.raise_window(self.targets)

    def _positions_window(self):
        """The window of Targets & positions for the state: made again when it is the quick-rotation-only one and a
        sample configuration has been chosen meanwhile (or the reverse)."""
        quick = not self.config_path
        rebuild = self.targets is not None and bool(getattr(self.targets, "quick", False)) != quick
        return self.targets_window(rebuild=rebuild, quick=quick)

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
            self.cards["viewer"].button.setEnabled(self.data_ready())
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
        elif not self.data_ready():
            self.say(NEEDS_DATA)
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
        from .. import python_control
        command = python_control.launch(self.a.settings, module)
        try:
            from runtime import desktop                     # Python Control's: its window opens on this desktop
            env = desktop.environment(self)
        except Exception:                                   # noqa: BLE001 (not on X11, or Python Control not found)
            env = None
        try:
            subprocess.Popen(command, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=env)
        except OSError as exc:
            self.say(f"<span style='color:#c00'>{title}: Python Control could not be started ({exc})</span>")
            return None
        self.say(f"{title}: Python Control's own window (started, or brought to the front if open).")
        return command

    def open_motors(self):
        if self.launch_command():
            return self.launch_control("chamber", "Motor positions")
        return self.chamber.show()

    def open_acquisition(self, open_key=None):
        """Python Control's Data acquisition, in this process (its scans use the Data storage above)."""
        if self.a.beamline.manual or self.acq is None:
            self.say("Manual mode: no data acquisition on this PC. Measure on the beamline PC; the new files of the "
                     "data folder are read here.")
            return None
        if not self.data_ready():
            self.say(NEEDS_DATA)
            return None
        try:
            w = self.acq.open(open_key)
        except Exception as exc:                            # noqa: BLE001 (shown, the panel stays)
            self.say(f"<span style='color:#c00'>Data acquisition could not be opened: {exc}</span>")
            return None
        if w is None:
            self.say(f"<span style='color:#c00'>{self.acq.note}</span>")
        else:
            self.say("Data acquisition: Python Control's own window, in this program (its scans use the Data "
                     "storage above).")
        return w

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

    def scan_running(self) -> bool:
        return self.acq is not None and self.acq.ctx is not None and self.acq.ctx.scans.is_busy()

    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        link = self.acq.link() if self.acq is not None else None
        connected = bool(link is not None and link.connected)
        forget = False
        if connected and (self.confirm or self.scan_running()):
            # always asked while a project is connected (owner, 2026-12-07): keep it for the next start, or not
            answer = self.ask_close(os.path.join(link.root, link.sample).rstrip("/"))
            if answer not in ("keep", "disconnect"):
                event.ignore()
                return
            forget = answer == "disconnect"
        elif (self.confirm and self.children_open()) or self.scan_running():
            text = CLOSE_TEXT + (SCAN_TEXT if self.scan_running() else "")
            answer = QtWidgets.QMessageBox.question(self, "Close", text, QtWidgets.QMessageBox.Yes |
                                                    QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                event.ignore()
                return
        self.shutdown(forget=forget)
        event.accept()
        QtCore.QTimer.singleShot(0, QtWidgets.QApplication.quit)

    def _ask_close(self, where: str) -> str:
        """Close with a project connected: "keep" (the next start goes back to it), "disconnect" or "" (cancel)."""
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Close",
                                    CLOSE_TEXT + (SCAN_TEXT if self.scan_running() else "") + PROJECT_TEXT % where,
                                    parent=self)
        keep = box.addButton("Close, keep the project", QtWidgets.QMessageBox.AcceptRole)
        drop = box.addButton("Close and disconnect", QtWidgets.QMessageBox.DestructiveRole)
        cancel = box.addButton(QtWidgets.QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec_()
        return {id(keep): "keep", id(drop): "disconnect"}.get(id(box.clickedButton()), "")

    def busy_elsewhere(self) -> str:
        """What the person runs now that the AI agent must not cross: a scan of Data acquisition (in this program, or
        of another Data acquisition program on srv11 / srv12: the scan lock), a Go to position of Targets & positions;
        "" when free."""
        from .acquisition_host import scan_busy
        if self.acq is not None and scan_busy(self.acq):
            return "Data acquisition is measuring"
        other = self.other_scan()
        if other:
            return "a scan runs in another Data acquisition program (%s)" % other
        running = getattr(self.move_measure, "running", None)
        if running is not None and running.is_alive():
            return "Go to position is moving the motors"
        return ""

    def other_scan(self) -> str:
        """The scan of ANOTHER Data acquisition program (Python Control's scan lock, shared by srv11 and srv12), in
        words; "" when none. Only on the beamline (backend tango): the twin and the simulation take no lock."""
        if self.a.settings.get("backend") != "tango":
            return ""
        try:
            from acquisition import scan_lock
            owner = scan_lock.holder()
            mine = getattr(self.acq.ctx.scans, "_lock_token", None) if self.acq is not None and self.acq.ctx else None
            if owner is None or owner.get("token") == mine:
                return ""
            return scan_lock.describe(owner)
        except Exception:                                   # noqa: BLE001 (the lock file not readable: as no scan)
            return ""

    def shutdown(self, forget=False):
        """Close every window opened from the panel, stop what they read, end ARPES viewer and Data acquisition.
        forget: the person chose "Close and disconnect" (the project is not resumed at the next start)."""
        if self._closing:
            return
        self._closing = True
        self.timer.stop()
        if self.a.busy_elsewhere == self.busy_elsewhere:
            self.a.busy_elsewhere = None
        if getattr(self.a, "acquisition", None) is self.acq:
            self.a.acquisition = None
        for w in [self.samples, self.targets, self.assistant, *self.extra_windows.values()]:
            if w is not None:
                try:
                    w.close()
                except RuntimeError:                        # already deleted
                    pass
        self.samples, self.targets, self.assistant, self.extra_windows = None, None, None, {}
        self.chamber.close_all()                           # Motor positions and the panels opened from it
        if self.storage is not None:
            self.storage.timer.stop()
        if self.acq is not None:
            self.acq.shutdown(forget=forget)               # Data acquisition, its scan loop, the data connection
        if getattr(self, "move_measure", None) is not None and self.move_measure.running is not None \
                and self.move_measure.running.is_alive():
            try:
                self.a.beamline.stop()
            except Exception:                               # noqa: BLE001
                pass
        self.positions.shutdown()
        self.server.close()
        self.link.close()                                  # ARPES viewer's process, with its AI assistant
        self.viewer_up = False
        if self.guard is not None:
            self.guard.close()
        self.a.journal.add("end", reason="main panel closed", project_kept=not forget)
