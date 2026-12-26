# -*- coding: utf-8 -*-
"""
The Data acquisition program (Data_Acquisition.pyw): its own process, with its
own Gateway, poller and scan engine. Nothing is shared with the main panel.

Its launcher window has push buttons (cards); each opens its own window. Which cards, their order, texts, staff
only and the sections of the list on the left: config/acquisition_window.json. Today:
    1 Analyser (GenAcqTE.vi, ui/analyser_page.py)   2 SPEM   3 Focus Scan   4 Map/Cut Scan   5 Photon Energy Scan
    6 Scan sequence (combine the scans above, run one after the other)   7 Beamline Alignment
    8 Data viewer (starts the viewer program, ui/viewer.py)   9 Data format (what the NeXus file records about the
    beamline: at the start of each scan step and at every point; ui/data_format_page.py)
    staff mode only (the header's "Staff mode"): 10 Motor scan (any 1-2 axes, S-Rn / S-Rz keeping the sample point)
    11 SigRay vs MCP
The data connection (Data storage: the project folder on Ruche) is not a card of this launcher: it is set at the top
of the Beamtime Assistant's main panel, which runs this program in its own process (ctx.data_storage_host). The launcher shows its state in one line; started alone (the scan tests, another PC) the
line has a "Connect the data..." button that opens the same page (RecordingPage).
All the scans are the same generic scan (acquisition/generic.py); each window is a quick form for it.
A scan window does not open the Data viewer by itself: the viewer opens when its scan has the first data.
The "Current optics" line is the Beamtime Assistant's choice (Zone plate + OSA / Capillary / Macro mirror, one
setting for every program); it sets the scan setup (Macro mirror: beam without optic). The test setup without beam and
without ZP / capillary is chosen only at the start (--setup).

A window reads its devices only while it is open; closing the launcher closes them all.
"""
import json
import logging
import os
import time

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from acquisition.engine import ScanError
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton, set_control
from widgets.device_card import label
from widgets.indicators import StateChip, ValueField

from .scan_page import RunPanel, ScanPage, close_viewer, data_destination, open_viewer
from .windows import BaseWindow, confirm_close

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDING_MANAGER = "storage/management/recordingmanager.1"
# The cards, their order, staff only / analyser flags, texts and the sections on the left: config/acquisition_window.json
# (owner, 2026-12-17: changed without touching the code; config/acquisition_window.py reads it).
from config import acquisition_window as window_config            # noqa: E402

WINDOW = window_config.load()
# shown only in staff mode (the header's "Staff mode"), after the other cards
STAFF_ONLY = window_config.staff_only(WINDOW)
# The measurements that drive the analyser: only ONE of their windows can be open at a time,
# so that two forms can never send different settings to the analyser.
EXCLUSIVE = window_config.analyser_cards(WINDOW)
SEQUENCE_TITLE = next((c["title"] for c in WINDOW["cards"] if c["key"] == "@custom" and c["title"]),
                      "Scan sequence (combine scans)")
CARD_TEXT = {c["key"]: c["text"] for c in WINDOW["cards"] if c["text"]}


def summary_of(scan_id, params):
    """One line describing a step of the scan list."""
    def number(key):
        return params.get(key) if params.get(key) not in (None, "") else "?"
    if scan_id == "map_cut":
        regions = [r for r in params.get("regions", []) if r.get("enabled")]
        positions = params.get("positions", [])
        return "%d position(s) x %d region(s); DeflX %s" % (len(positions), len(regions), ", ".join(
            "%s..%s step %s" % (r.get("deflx_from"), r.get("deflx_to"), r.get("deflx_step")) for r in regions))
    if scan_id == "photon_energy":
        return "hv %s .. %s eV, step %s; %d region(s)" % (number("hv_start"), number("hv_end"), number("hv_step"),
                                                         len([r for r in params.get("regions", []) if r.get("enabled")]))
    if scan_id == "spem":
        from acquisition.scans import SpemScan
        spec = SpemScan.MODES.get(params.get("mode"), {})
        return "%s image: %s %s..%s step %s  x  %s %s..%s step %s; step time %s ms" % (
            params.get("mode"), spec.get("x", "X"), number("x_from"), number("x_to"), number("x_step"),
            spec.get("y", "Y"), number("y_from"), number("y_to"), number("y_step"), number("step_time_ms"))
    if scan_id == "focus":
        optics = {"ZP": "ZP S", "Capillary": "CAP S"}
        return "%s: %s %s..%s step %s  x  %s %s..%s step %s; step time %s ms" % (
            params.get("optic"), optics.get(params.get("optic"), "X"), number("x_from"), number("x_to"),
            number("x_step"), params.get("y_axis"), number("y_from"), number("y_to"), number("y_step"),
            number("step_time_ms"))
    if scan_id == "set_beam":
        parts = []
        if params.get("energy") not in (None, ""):
            parts.append("energy %s eV" % params["energy"])
        if params.get("polarisation"):
            parts.append("polarisation %s" % params["polarisation"])
        return ", ".join(parts)
    return ""


class QueuePage(QWidget):
    """Scan sequence: an editor of a list of scans (set up in their own windows), run in order."""

    def __init__(self, ctx, window):
        super(QueuePage, self).__init__()
        self.setObjectName("page")
        self.ctx, self.window_, self.manager = ctx, window, ctx.scans
        self.scope = Scope(ctx.gateway, ctx.poller, window, self)
        self.items = window.queue_items                 # the list lives in the launcher: [{"scan", "parameters"}]
        schemas = {s["id"]: s for s in self.manager.describe()}
        self.titles = {sid: s["title"] for sid, s in schemas.items()}
        body = QVBoxLayout(self)
        body.setContentsMargins(14, 10, 14, 12)
        sub = label("Steps run one after the other; a step that fails or is stopped ends the sequence.", "pageSub",
                    "'Add ...' opens the window of that measurement: set it up there, then press 'Add these settings "
                    "to the scan sequence' in that window; it is recorded here as the next step.")
        sub.setWordWrap(True)
        body.addWidget(sub)
        self.run = RunPanel("custom", "the scan sequence", ctx, self.scope,
                            lambda dry: self.manager.start_queue(self.items, dry_run=dry), summary=self._summary,
                            beam_scans=lambda: [item["scan"] for item in self.items],
                            viewer=("custom", SEQUENCE_TITLE), items=lambda: list(self.items))
        body.addWidget(self.run)                        # Start / Pause / Resume / STOP above the list
        columns = QHBoxLayout()
        left = QVBoxLayout()
        adds = QHBoxLayout()
        self.staff_buttons = []
        for scan_id in [k for k in EXCLUSIVE if k in schemas]:
            button = QPushButton("Add %s..." % self.titles[scan_id])
            button.setObjectName("command")
            button.setToolTip("Opens the %s window to set it up; its button 'Add these settings to the scan "
                              "sequence' records it here" % self.titles[scan_id])
            button.clicked.connect(lambda _=False, sid=scan_id: self.window_.open_key(sid))
            waiting = schemas[scan_id].get("waiting")
            if waiting:
                button.setEnabled(False)
                button.setToolTip(waiting)
            adds.addWidget(button)
            if scan_id in STAFF_ONLY:
                self.staff_buttons.append(button)
        beam = QPushButton("Add photon energy / polarisation...")
        beam.setObjectName("command")
        beam.clicked.connect(self.add_beam)
        adds.addWidget(beam)
        adds.addStretch(1)
        left.addLayout(adds)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["#", "Scan", "Parameters", "Points"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        left.addWidget(self.table, 1)
        edits = QHBoxLayout()
        for text, slot in (("Move up", lambda: self.move(-1)), ("Move down", lambda: self.move(1)),
                           ("Remove", self.remove), ("Clear list", self.clear),
                           ("Send back to its window", self.to_tab),
                           ("Save list...", self.save), ("Load list...", self.load)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            edits.addWidget(button)
        edits.addStretch(1)
        left.addLayout(edits)
        self.info = label("", "muted")
        left.addWidget(self.info)
        columns.addLayout(left, 1)
        body.addLayout(columns, 1)
        # the Data viewer (data, progress and log) opens when the sequence has its first data (RunPanel)
        self._staff_mode(getattr(ctx, "staff_mode", False))
        if hasattr(ctx, "on_staff_mode"):
            ctx.on_staff_mode(self._staff_mode)
            self.scope.on_release(lambda: ctx.off_staff_mode(self._staff_mode))

    def _staff_mode(self, flag):
        try:
            for button in self.staff_buttons:
                button.setVisible(bool(flag))
        except RuntimeError:
            pass

    def _summary(self):
        lines = ["%d step(s), run in this order:" % len(self.items)]
        for number, item in enumerate(self.items, 1):
            lines.append("   %d:  %s  -  %s" % (number, self.titles.get(item["scan"], item["scan"]),
                                               summary_of(item["scan"], item["parameters"])))
        lines.append(data_destination(self.manager))
        warnings = self.manager.beam_warnings(self.items)   # polarisation not reachable at an energy
        return "\n".join(warnings + [""] + lines if warnings else lines)

    def _check(self, item):
        """(points, problem text)."""
        scan = self.manager.scans[item["scan"]]
        try:
            return scan.count(scan.clean(item["parameters"], self.manager.config)), ""
        except ScanError as exc:
            return 0, str(exc)

    def _fill(self):
        self.table.setRowCount(len(self.items))
        total, problems = 0, 0
        for row, item in enumerate(self.items):
            points, problem = self._check(item)
            total += points
            problems += bool(problem)
            texts = [str(row + 1), self.titles.get(item["scan"], item["scan"]),
                     problem or summary_of(item["scan"], item["parameters"]), str(points) if not problem else "!"]
            for column, text in enumerate(texts):
                cell = QTableWidgetItem(text)
                if problem:
                    cell.setForeground(Qt.red)
                self.table.setItem(row, column, cell)
        self.info.setText("%d step(s), %d points%s" % (len(self.items), total,
                                                       ",  %d step(s) with a problem (in red)" % problems if problems else ""))

    def refresh(self):
        self._fill()

    def add_beam(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Photon energy / polarisation")
        form = QFormLayout(dialog)
        from PyQt5.QtWidgets import QComboBox
        energy, polarisation = QLineEdit(), QComboBox()
        form.addRow("Photon energy (eV, empty = unchanged)", energy)
        spec = self.manager.config.get("polarisation", {})
        undulators = spec.get("undulators", {})
        interlock = getattr(self.manager.gateway, "interlock", None)
        chosen = interlock.selected(spec.get("group", "undulator")) if interlock is not None else None
        names = list(undulators[chosen]["values"]) if chosen in undulators else \
            [n for u in undulators.values() for n in u.get("values", {})]
        names = list(dict.fromkeys(names))              # one each, in the order of the undulator
        known = {n.upper(): n for n in names}
        async_tango = chosen in undulators and getattr(self.manager.gateway.backend, "name", "") == "tango"
        now = None
        if chosen in undulators and not async_tango:
            now = known.get(str(self.manager.current_polarisation(chosen) or "").strip().upper())
        # the first item: the polarisation now (read from the undulator in use): choosing it changes nothing
        first_text = ("(reading current polarisation...) - unchanged" if async_tango
                      else ("%s (now)" % now if now else "(now: not read) - unchanged"))
        polarisation.addItem(first_text, "")
        for name in names:
            if name != now:
                polarisation.addItem(name, name)
        polarisation.setToolTip("The polarisations of the undulator in use (%s); greyed: no flux at the photon "
                                "energy typed above (the flux curves, polarisation.energy_ranges)" % (chosen or
                                                                                                    "none selected"))

        def grey(_text=None):
            """The polarisations without flux at the energy typed: greyed out, '(no flux at ... eV)' added."""
            try:
                hv = float(energy.text().strip())
            except ValueError:
                hv = None
            model = polarisation.model()
            for row in range(1, polarisation.count()):
                name = polarisation.itemData(row)
                ranges = (undulators.get(chosen) or {}).get("energy_ranges", {})
                limits = ranges.get(name)
                off = hv is not None and chosen in undulators and limits is not None and \
                    not float(min(limits)) <= hv <= float(max(limits))
                polarisation.setItemText(row, "%s  (no flux at %g eV)" % (name, hv) if off else name)
                model.item(row).setEnabled(not off)
            if not model.item(polarisation.currentIndex()).isEnabled():
                polarisation.setCurrentIndex(0)
        energy.textChanged.connect(grey)
        if async_tango:
            import threading
            from PyQt5.QtCore import QObject, pyqtSignal

            class _PolReader(QObject):
                ready = pyqtSignal(object)

            reader = _PolReader(dialog)

            def _apply_pol(raw_val):
                try:
                    found = known.get(str(raw_val or "").strip().upper())
                    polarisation.setItemText(0, "%s (now)" % found if found else "(now: not read) - unchanged")
                    if found:
                        idx = polarisation.findData(found)
                        if idx > 0 and polarisation.currentIndex() != idx:
                            polarisation.removeItem(idx)
                            grey()
                except RuntimeError:                    # dialog already closed
                    pass

            reader.ready.connect(_apply_pol)
            threading.Thread(target=lambda: reader.ready.emit(self.manager.current_polarisation(chosen)),
                             name="read-polarisation", daemon=True).start()
        form.addRow("Polarisation", polarisation)
        self.beam_dialog = (dialog, energy, polarisation)     # the tests reach the widgets here
        accepted = "undulator in use: %s" % (chosen or "NONE SELECTED (Beamline window): all names listed")
        note = QLabel("Energy: %s/%s.\nPolarisation: attribute '%s' of the undulator in use (selected in the Beamline "
                      "window); %s.\nWriting it has NOT been tried from this program yet." % (
                          self.manager.config["photon_energy"]["device"], self.manager.config["photon_energy"]["attribute"],
                          spec.get("attribute"), accepted))
        note.setObjectName("note")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec_() == QDialog.Accepted:
            item = {"scan": "set_beam", "parameters": {"energy": energy.text().strip(),
                                                       "polarisation": polarisation.currentData() or ""}}
            _points, problem = self._check(item)
            if problem:
                QMessageBox.warning(self, "Photon energy / polarisation", problem)
                return
            tag = "Step %d " % (len(self.items) + 1)
            warnings = [w for w in self.manager.beam_warnings(self.items + [item])
                        if w.startswith(tag) or len(self.items) == 0]
            if warnings and QMessageBox.warning(
                    self, "Photon energy / polarisation", "\n\n".join(warnings) + "\n\nAdd this step anyway?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            self.items.append(item)
            self._fill()

    def move(self, delta):
        row = self.table.currentRow()
        target = row + delta
        if 0 <= row < len(self.items) and 0 <= target < len(self.items):
            self.items[row], self.items[target] = self.items[target], self.items[row]
            self._fill()
            self.table.selectRow(target)

    def remove(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.items):
            del self.items[row]
            self._fill()

    def clear(self):
        del self.items[:]
        self._fill()

    def to_tab(self):
        """Copy the parameters of the selected step back into the tab of its scan, to look at or change them."""
        row = self.table.currentRow()
        if not 0 <= row < len(self.items) or self.items[row]["scan"] == "set_beam":
            return
        page = self.window_.ensure_page(self.items[row]["scan"])
        if page is not None:
            page.form.set_values(self.items[row]["parameters"])

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save scan list", "scan_list.json", "JSON (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"type": "antares-scan-list", "steps": self.items}, fh, indent=1)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load scan list", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            steps = content["steps"]
            unknown = [s["scan"] for s in steps if s["scan"] not in self.manager.scans]
            if unknown:
                raise ValueError("unknown scan(s): %s" % ", ".join(unknown))
            self.items[:] = [{"scan": s["scan"], "parameters": s.get("parameters", {})} for s in steps]
            self._fill()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Load scan list", "Cannot use this file:\n%s" % exc)

    def release(self):
        if getattr(self.ctx, "bind_viewer", True):
            close_viewer("custom")                      # a Data viewer it opened closes with it
        self.run.release()
        self.scope.release()


class RecordingPage(QWidget):
    """Data storage: the data connection (Ruche, acquisition/ruche_link.py) of the scans of this program; below it,
    only when asked, the SOLEIL data recorder (RecordingManager), as the Data Storage window of COOX."""

    def __init__(self, ctx, window):
        super(RecordingPage, self).__init__()
        self.setObjectName("page")
        self.ctx, self.manager = ctx, ctx.scans
        self.scope = scope = Scope(ctx.gateway, ctx.poller, window, self)
        body = QVBoxLayout(self)
        body.setContentsMargins(14, 10, 14, 12)
        body.setSpacing(10)
        self.connection = DataConnectionCard(ctx, self)
        body.addWidget(self.connection)
        self.show_soleil = QCheckBox("Show the SOLEIL data recorder of COOX (RecordingManager, TangoRecorder, ...): "
                                     "information only, the scans of this program do NOT use it")
        self.show_soleil.setToolTip("Its values are read from Tango (live) only while this is ticked.")
        self.show_soleil.toggled.connect(self._soleil_toggled)
        body.addWidget(self.show_soleil)
        self.soleil, self.body = None, body
        body.addStretch(1)

    def _soleil_toggled(self, flag):
        """The SOLEIL data recorder's part of the page, built (and read from Tango) only when asked."""
        if flag and self.soleil is None:
            self.soleil = QWidget()
            lay = QVBoxLayout(self.soleil)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            self._build_soleil(lay)
            self.body.insertWidget(self.body.count() - 1, self.soleil)
        elif self.soleil is not None:
            self.soleil.setVisible(flag)

    def _build_soleil(self, body):
        scope = self.scope
        note = QLabel("Information only: the scans of this program do not use the SOLEIL data recorder.")
        note.setToolTip(
            "The SOLEIL data recorder of COOX (device %s), as its Data Storage window: read from Tango. The scans of "
            "this program send it nothing: their NeXus file is written by this program into the folder of the data "
            "connection above." % RECORDING_MANAGER)
        note.setObjectName("note")
        note.setWordWrap(True)
        body.addWidget(note)
        self.direct = self.manager.mode()["storage"] == "local"
        if self.direct:
            warn = QLabel("acquisition_mode = direct: the scans of this program do NOT use the data storage below; "
                          "they save their data on this PC in %s. The page still shows the RecordingManager (read "
                          "only for the scans)." % self.manager.mode()["local_storage"]["folder"])
            warn.setObjectName("warn")
            warn.setWordWrap(True)
            body.addWidget(warn)
        row = QHBoxLayout()
        row.setSpacing(12)

        def card(title):
            frame = QFrame()
            frame.setObjectName("card")
            box = QVBoxLayout(frame)
            box.setContentsMargins(14, 10, 14, 12)
            box.addWidget(label(title, "sectionTitle"))
            return frame, box

        def line(box, text, device, attribute, kind="string", editable=False):     # information: read only
            holder = QHBoxLayout()
            name = label(text, "rowName", "%s / %s" % (device, attribute))
            name.setMinimumWidth(150)
            holder.addWidget(name)
            field = ValueField(device, attribute, scope, kind)
            field.setMinimumWidth(300)
            holder.addWidget(field, 1)
            if editable:
                holder.addWidget(set_control(field, scope))
            box.addLayout(holder)

        def state(box, text, device, commands=(), atk=True):
            holder = QHBoxLayout()
            name = label(text, "rowName", device)
            name.setMinimumWidth(150)
            holder.addWidget(name)
            holder.addWidget(StateChip(device, scope))
            holder.addStretch(1)
            for command, caption in commands:
                holder.addWidget(CommandButton(device, {"name": command, "label": caption, "argument": False,
                                                        "confirm": None}, scope))
            if atk:                                     # ATK only knows Tango devices
                holder.addWidget(AtkButton(device, scope))
            box.addLayout(holder)

        manager = RECORDING_MANAGER
        # the devices of the storage chain, as the coloured boxes of the Data Storage window
        chain = QFrame()
        chain.setObjectName("card")
        chips = QHBoxLayout(chain)
        chips.setContentsMargins(14, 8, 14, 8)
        chips.addWidget(label("ANTARES", "sectionTitle"))
        for device in [manager] + self._chain_devices():
            holder = QVBoxLayout()
            name = label(device.rsplit("/", 1)[-1], "rowName", device)
            name.setAlignment(Qt.AlignHCenter)
            holder.addWidget(name)
            chip = StateChip(device, scope)
            chip.setMinimumWidth(120)
            holder.addWidget(chip)
            chips.addLayout(holder)
        chips.addStretch(1)
        chips.addWidget(AtkButton(manager, scope))
        body.addWidget(chain)

        frame, box = card("Data storage")
        line(box, "Storage facility path", manager, "storageProjectPath", editable=False)
        line(box, "Spool path", manager, "spoolProjectPath", editable=False)
        line(box, "Sub directory", manager, "dataSubDirectory")
        line(box, "Root file name", manager, "rootFileName")
        line(box, "Last recorded file", manager, "lastFileName", editable=False)
        line(box, "Current file", manager, "currentFileName", editable=False)
        line(box, "Acquisition name", manager, "acqName")
        line(box, "Last start time", manager, "startTime", editable=False)
        line(box, "Recording configuration", manager, "currentRecordingConfiguration", editable=False)
        box.addStretch(1)
        row.addWidget(frame, 3)

        side = QVBoxLayout()
        frame, box = card("Project and counters")
        line(box, "Project", manager, "projectCode", editable=False)
        projects = (self.manager.config.get("soleil_recorder") or {}).get("project_manager")
        if projects:
            line(box, "Expiration", projects, "expiration", editable=False)
        line(box, "Recording now", manager, "recording", kind="bool", editable=False)
        for text, attribute in (("File counter", "fileCounter"), ("Session counter", "sessionCounter"),
                                ("User counter", "userCounter")):
            line(box, text, manager, attribute, kind="number", editable=False)
        side.addWidget(frame)

        frame, box = card("ScanServer and analyser (information)")
        scan_server = (self.manager.config.get("scanserver") or {}).get("device", "i12-m-c00/ex/scan.1")
        state(box, "ScanServer", scan_server)
        line(box, "Scan total time", scan_server, "scanDuration", editable=False)
        line(box, "Scan remaining", scan_server, "scanRemainingTime", editable=False)
        state(box, "MBS analyser" + (" (TCP)" if self.direct else ""),
              self.manager.config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs"), atk=not self.direct)
        box.addStretch(1)
        side.addWidget(frame, 1)
        row.addLayout(side, 2)
        body.addLayout(row)

        frame, box = card("Experimental frame")
        line(box, "Type", manager, "experimentalType")
        line(box, "Experimental conditions", manager, "experimentalConditions")
        line(box, "Sample", manager, "sampleConditions")
        missing = label("Other functions: ATK or COOX.", "muted",
                        "Not rebuilt here: Choose project, recording configuration editor, Apply of the session / "
                        "user counters, the tabs RecordingManager, TangoRecorder, File systems monitoring, Devices "
                        "read errors, Recording Reports, Recording definitions. Use the ATK button above, or the "
                        "Data Storage window of COOX, for these.")
        missing.setWordWrap(True)
        box.addWidget(missing)
        body.addWidget(frame)
        body.addStretch(1)

    def _chain_devices(self):
        """The recorder, file-system monitor and file-transfer devices behind the RecordingManager, found in
        the Tango database by their member name (their full names are not known to this program)."""
        listed = (self.manager.config.get("soleil_recorder") or {}).get("chain")
        if listed:                                      # config/acquisition.json, soleil_recorder.chain
            return list(listed)
        find = getattr(self.ctx.gateway.backend, "find_devices", None)
        found = []
        if find is None:
            return found
        for member in ("tangorecorder.1", "fsmonitor.1", "filetransfer.1"):
            try:
                names = find("*/*/%s" % member)
            except Exception:
                names = []
            if names:
                found.append(names[0])
        return found

    def release(self):
        self.scope.release()


class FolderDialog(QDialog):
    """After Connect: the folders of the project on Ruche; the person chooses (or makes) the folder of the new files,
    INSIDE the project (a relative path), and the start of their names. The full path is shown before OK."""

    def __init__(self, parent, link):
        super(FolderDialog, self).__init__(parent)
        from PyQt5.QtWidgets import QTreeWidget, QTreeWidgetItem
        self.link = link
        self.setWindowTitle("Folder of the new files - project %s" % link.project)
        self.resize(760, 560)
        box = QVBoxLayout(self)
        head = label("Project folder on Ruche: %s\nChoose the folder of the new files below, or type a new one "
                     "(a path INSIDE the project, e.g. 2026/Run5/Sample_A: made when you press OK)." % link.root,
                     "rowName")
        head.setWordWrap(True)
        box.addWidget(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Folders of the project (a level is read when it is opened)"])
        self._item = QTreeWidgetItem
        self._add_children(self.tree.invisibleRootItem(), sorted(d for d in link.dirs if "/" not in d))
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemSelectionChanged.connect(self._picked)
        box.addWidget(self.tree, 1)
        form = QFormLayout()
        self.folder = QLineEdit(link.sample)
        self.folder.setPlaceholderText("e.g. 2026/Run5/Sample_A (inside the project; empty = the project folder)")
        self.folder.textChanged.connect(self._preview)
        form.addRow("Folder (inside the project)", self.folder)
        self.prefix = QLineEdit(link.prefix)
        self.prefix.setPlaceholderText("default: the last part of the folder")
        self.prefix.textChanged.connect(self._preview)
        form.addRow("File name prefix", self.prefix)
        box.addLayout(form)
        self.full = label("", "cardTitle")
        self.full.setWordWrap(True)
        box.addWidget(self.full)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self._preview()

    def _add_children(self, parent, rels):
        for rel in rels:
            item = self._item(parent, [rel.rsplit("/", 1)[-1]])
            item.setData(0, Qt.UserRole, rel)
            self._item(item, ["..."]).setData(0, Qt.UserRole, None)     # placeholder: read when opened

    def _expand(self, item):
        """One level read when a folder is opened (one directory read: fast even with many folders)."""
        if item.childCount() != 1 or item.child(0).data(0, Qt.UserRole) is not None:
            return
        item.takeChild(0)
        from PyQt5.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            children = self.link.folders(item.data(0, Qt.UserRole))
        except Exception as exc:                        # noqa: BLE001 (shown in the tree)
            children = []
            self._item(item, ["(not read: %s)" % str(exc)[:80]]).setData(0, Qt.UserRole, None)
        finally:
            QApplication.restoreOverrideCursor()
        self._add_children(item, sorted(children))

    def _picked(self):
        items = self.tree.selectedItems()
        if items and items[0].data(0, Qt.UserRole):
            self.folder.setText(items[0].data(0, Qt.UserRole))
            self.prefix.clear()

    def values(self):
        return self.folder.text().strip().strip("/"), self.prefix.text().strip()

    def _preview(self):
        folder, prefix = self.values()
        prefix = prefix or self.link.default_prefix(folder)
        exists = not folder or os.path.isdir(os.path.join(self.link.root, folder)) if self.link.direct else True
        self.full.setText("New files: %s/%s_<YYYY-MM-DD_HH-MM-SS>.nxs%s" % (
            os.path.join(self.link.root, folder).rstrip("/"), prefix, "" if exists else "   (new folder: made at OK)"))


class DataConnectionCard(QFrame):
    """Data connection (acquisition/ruche_link.py): the proposal number and its password -> Connect -> the folder of
    the new files is chosen in the project (FolderDialog). The data then go ONLY to that folder on Ruche; the srv5
    spool keeps a file list and the copies the ARPES viewer fetches. The password is never stored: it goes once to
    su, which starts the helper as the proposal account. Nothing here reads or uses the SOLEIL data recorder."""

    def __init__(self, ctx, page):
        super(DataConnectionCard, self).__init__()
        from PyQt5.QtCore import QTimer
        from acquisition import ruche_link
        self.ctx, self.link, self.ruche_link = ctx, ruche_link.current(), ruche_link
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 12)
        box.addWidget(label("Data connection (Ruche)", "sectionTitle"))
        # the status light: what the data work is doing now (refreshed every second)
        row = QHBoxLayout()
        self.light = QLabel()
        self.light.setFixedSize(18, 18)
        row.addWidget(self.light)
        self.light_text = label("", "cardTitle")
        self.light_text.setWordWrap(True)
        row.addWidget(self.light_text, 1)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setToolTip("Clear the error message (it is also cleared when the same work succeeds)")
        self.clear_button.clicked.connect(self._clear_error)
        row.addWidget(self.clear_button)
        box.addLayout(row)
        self._scanserver, self._ticks = None, 0
        hint = ("1. Type the project: the proposal number with its password (used once, never stored), or "
                "com-antares (commissioning, no password).  2. Connect: the folders of the project open; choose "
                "or make the folder of the new files (inside the project).  The data of the scans are then kept "
                "ONLY there, on Ruche; until connected, the scans are locked. The ARPES viewer lists the files "
                "of the project (Quick add).")       # in the user guide (Data storage): a tooltip, not a text
        self.setToolTip(hint)
        row = QHBoxLayout()
        self.project = QLineEdit()
        self.project.setPlaceholderText("proposal number (e.g. 20262169), or com-antares")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("password of the proposal account (not for com-antares)")
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._connect)
        self.password.returnPressed.connect(self._connect)
        self.project.returnPressed.connect(self._connect)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.clicked.connect(self._disconnect)
        for widget, stretch in ((label("Project", "rowName"), 0), (self.project, 1), (label("Password", "rowName"), 0),
                                (self.password, 1), (self.connect_button, 0), (self.disconnect_button, 0)):
            row.addWidget(widget, stretch)
        box.addLayout(row)
        row = QHBoxLayout()
        self.folder_button = QPushButton("Choose the folder of the new files ...")
        self.folder_button.clicked.connect(self._choose_folder)
        self.refresh_button = QPushButton("Refresh the file list")
        self.refresh_button.clicked.connect(self._refresh)
        row.addWidget(self.folder_button)
        row.addWidget(self.refresh_button)
        row.addStretch(1)
        box.addLayout(row)
        self.state = label("", "cardTitle")
        self.state.setWordWrap(True)
        box.addWidget(self.state)
        self.chooser = FolderDialog                     # replaced in tests (no dialog waits there)
        self._shown = None
        self.timer = QTimer(self)                       # the helper may stop at any time (thread): read the state
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._show()
        self._light()
        QTimer.singleShot(0, self._resume_quietly)      # back to the last project (com-antares; else its password)

    def _resume_quietly(self):
        try:
            if self.timer.isActive():                   # not when the card was closed already (program closing)
                self.resume_last()
        except RuntimeError:                            # the card closed already
            pass

    COLOURS = {"red": "#d32f2f", "orange": "#f39c12", "blue": "#1e88e5", "green": "#2e7d32", "grey": "#9e9e9e"}

    def lock_also(self, *widgets):
        """Widgets outside this card that change the data connection (the Beamtime Assistant's "Change folder /
        prefix..."): greyed out with the card's own inputs while a scan runs."""
        self._lock_also = getattr(self, "_lock_also", []) + list(widgets)
        self._scan_lock(force=True)

    def scan_running(self):
        """A scan of this program, or of another Data acquisition program (srv11 / srv12 / the Assistant)."""
        try:
            return bool(self.ctx.scans.is_busy() or self.ctx.scans.other_scan() is not None)
        except Exception:                               # noqa: BLE001 (home folder not readable a moment)
            return False

    def _scan_lock(self, force=False):
        """While a scan runs the project, the password, Connect, Disconnect and the folder of the new files are greyed
        out (owner, 2026-12-14): the file of the scan goes to the folder it started with."""
        locked = self.scan_running()
        if not force and locked == getattr(self, "_scan_locked", None):
            return
        self._scan_locked = locked
        tip = "Locked while a scan runs: change it after the end of the scan." if locked else ""
        for widget in [self.project, self.password, self.connect_button, self.disconnect_button,
                       self.folder_button] + getattr(self, "_lock_also", []):
            try:
                widget.setEnabled(not locked)
                if locked:
                    widget.setToolTip(tip)
                elif widget.toolTip() == "Locked while a scan runs: change it after the end of the scan.":
                    widget.setToolTip("")
            except RuntimeError:                        # a widget of the Assistant closed
                pass

    def _tick(self):
        self._show()
        self._scan_lock()
        self._ticks += 1
        if self._ticks % 2 == 1:                        # the ScanServer (Tango) read every 2 s only
            try:
                self._scanserver = self.ctx.scans.beamline_scan()
            except Exception:                           # noqa: BLE001
                self._scanserver = None
        self._light()

    def status(self):
        """(colour, text) of the status light, the most important first: an error; the ScanServer or another
        Data acquisition program busy; the work now (writing, moving to Ruche, fetching, listing); files waiting on
        srv5; connected and idle; not connected."""
        link, scans = self.link, self.ctx.scans
        if link.error:
            kind, text, when = link.error
            return "red", "ERROR at %s (%s): %s" % (when, kind, text)
        server = self._scanserver or {}
        if server.get("busy"):
            return "orange", ("ScanServer %s busy: a scan NOT started by this program runs (COOX?) - %s. Scans "
                              "wait for its end." % (server.get("device"), server.get("run_name") or server.get(
                                  "state")))
        try:
            other = scans.other_scan()
        except Exception:                               # noqa: BLE001
            other = None
        if other:
            from acquisition import scan_lock
            return "orange", "Another Data acquisition program is scanning: %s" % scan_lock.describe(other)
        if link.activity:
            kind, text, since = link.activity
            return "blue", "%s (for %.0f s)" % (text[0].upper() + text[1:], time.time() - since)
        if scans.is_busy():
            return "blue", "Scan running (%s)" % scans.status().get("state")
        if not link.connected:
            return "grey", "Not connected"
        waiting = link.pending() if not link.direct else []
        if waiting:
            return "orange", "%d file(s) on srv5 waiting to be moved to Ruche (moved at the next scan or " \
                             "connection): %s" % (len(waiting), ", ".join(waiting[:3]))
        return "green", "Connected, idle: every file is on Ruche (%s)" % os.path.join(link.root, link.sample).rstrip(
            "/")

    def _light(self):
        colour, text = self.status()
        self.light.setStyleSheet("border-radius: 9px; border: 1px solid #555; background: %s;" % self.COLOURS[colour])
        self.light.setToolTip(colour)
        self.light_text.setText(text)
        self.clear_button.setVisible(colour == "red")
        self.light_colour = colour

    def _clear_error(self):
        self.link.clear_error()
        self._light()

    def _busy(self, function, *args):
        from PyQt5.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return function(*args), None
        except Exception as exc:                        # noqa: BLE001 (LinkError, OSError: shown to the person)
            return None, str(exc)
        finally:
            QApplication.restoreOverrideCursor()

    def _connect(self):
        if self.link.connected:
            return
        if self.ctx.scans.is_busy():
            QMessageBox.information(self, "Data connection", "A scan is running: connect after its end.")
            return
        self.link.say = self.ctx.scans._log
        project, password = self.project.text().strip(), self.password.text()
        self.password.clear()                           # not kept in the window either
        last = self.link.last()
        if last and last.get("project") == project and last.get("sample") is not None:
            result, error = self._busy(self.link.resume, password)     # straight back into the last folder
            password = None
            if not error:
                self.ctx.gateway.log_action("DATA CONNECTION %s (the last project, again)" % result)
                self._show(force=True)
                return
            if self.link.connected:                      # connected, but the last folder is gone: choose one
                error = None
            else:
                QMessageBox.warning(self, "Data connection", "Not connected: %s" % error)
                self._show(force=True)
                return
        if not self.link.connected:
            result, error = self._busy(self.link.connect, project, password)
            password = None
            if error:
                QMessageBox.warning(self, "Data connection", "Not connected: %s" % error)
                self._show(force=True)
                return
            self.ctx.gateway.log_action("DATA CONNECTION %s" % result)
        if not self._choose_folder():                   # the folder of the new files, confirmed by the person
            self.link.disconnect()
            QMessageBox.information(self, "Data connection", "No folder chosen: not connected.")
        self._show(force=True)

    def _choose_folder(self):
        """The folder of the new files (FolderDialog). True when chosen and made. No reconnection needed; refused
        while a scan runs (its file goes to the folder it started with)."""
        if self.ctx.scans.is_busy():
            QMessageBox.information(self, "Folder of the new files", "A scan is running: change the folder after its "
                                    "end.")
            return False
        while True:
            dialog = self.chooser(self, self.link)
            if not dialog.exec_():
                return False
            folder, prefix = dialog.values()
            _result, error = self._busy(self.link.set_sample, folder, prefix or None)
            if not error:
                self.ctx.gateway.log_action("DATA FOLDER %s/%s (prefix %s)" % (self.link.root, folder,
                                                                                self.link.prefix))
                self._show(force=True)
                return True
            QMessageBox.warning(self, "Folder of the new files", error)

    def _disconnect(self):
        if self.ctx.scans.is_busy():
            QMessageBox.information(self, "Data connection", "A scan is running: disconnect after its end.")
            return
        self.link.disconnect(forget=True)               # the person's Disconnect: not resumed at the next start
        self._show(force=True)

    def resume_last(self):
        """At start: back to the last project not disconnected by the person (ruche_link.RucheLink.resume):
        com-antares at once; a proposal waits for its password (the project typed in, the password field ready).
        Returns True when connected."""
        last = self.link.last()
        if self.link.connected or not last:
            return False
        self.project.setText(last["project"])
        if last["project"] != self.ruche_link.COMMISSIONING:
            self.password.setFocus()
            return False
        if not self.ruche_link.required(self.ctx.scans.config, self.ctx.gateway.backend.name) \
                and not os.path.isdir(last.get("root") or ""):
            return False
        self.link.say = self.ctx.scans._log
        result, error = self._busy(self.link.resume)
        if error:
            self.ctx.scans._log("the last project %s was not connected again: %s" % (last["project"], error))
            self._show(force=True)
            return False
        self.ctx.gateway.log_action("DATA CONNECTION %s (the last project, at start)" % result)
        self._show(force=True)
        return True

    def _refresh(self):
        _result, error = self._busy(self.link.refresh)
        if error:
            QMessageBox.warning(self, "File list", error)
        self._show(force=True)

    def _show(self, force=False):
        link = self.link
        connected = link.connected
        key = (connected, link.project, link.sample, link.prefix, link.listed)
        if key == self._shown and not force:
            return
        self._shown = key
        for widget in (self.project, self.password, self.connect_button):
            widget.setEnabled(not connected)
        for widget in (self.disconnect_button, self.folder_button, self.refresh_button):
            widget.setEnabled(connected)
        if connected:
            self.project.setText(link.project)
            self.state.setText("CONNECTED to %s\nNew files: %s/%s_<YYYY-MM-DD_HH-MM-SS>.nxs\n"
                               "%d file(s) %s (list of %s)" % (link.root, os.path.join(link.root, link.sample).rstrip("/"),
                                  link.prefix or link.default_prefix(), len(link.files),
                                  "in this folder and its subfolders", link.listed or "?"))
        else:
            required = self.ruche_link.required(self.ctx.scans.config, self.ctx.gateway.backend.name)
            last = self.link.last()
            back = ""
            if last:
                back = ("\nLast project %s, folder of the new files %s: %sConnect to go straight back there "
                        "(Disconnect forgets it)." % (last["project"], os.path.join(
                            last.get("root") or last["project"], last.get("sample") or "").rstrip("/"),
                            "" if last["project"] == self.ruche_link.COMMISSIONING else "type its password and "))
            self.state.setText("NOT connected." + (" The scans are locked until the data are connected." if required
                                                   else " (Not required here: the files go where they always went.)")
                               + back)
        self.state.setObjectName("cardTitle" if connected else "warn")
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)


def mode_banner_text(mode):
    """(text, warning?) of the acquisition mode line of the launcher window."""
    if mode["storage"] == "local":
        text = ("Acquisition mode: DIRECT (GenAcqTE.vi TCP %s:%s); data on this PC in %s" % (
            mode["direct"]["host"], mode["direct"]["ports"].get("command", 1234), mode["local_storage"]["folder"]))
    else:
        text = "Acquisition mode: TANGO (GenAcqTE.vi = %s); data in the project folder on Ruche" % mode["analyser_device"]
    a1 = mode.get("a1soft") or {}
    warning = False
    if a1.get("matches_mode") is False:
        warning = True
        text += ("\nWARNING: %s says *TangoInstance %s, so GenAcqTE.vi starts its %s interface; this mode needs %s. "
                 "Change it there and restart GenAcqTE.vi." % (a1.get("file"), a1.get("tango_instance"),
                                                               a1.get("interface"), mode["a1soft_interface_needed"]))
    if not mode.get("verified"):
        text += "  (not verified on the beamline yet)"
    return text, warning


class AcquisitionWindow(BaseWindow):
    """The launcher of the Data acquisition program: push buttons, each opens its own
    window (a child: closing this window closes them). A window reads its devices only while
    it is open. The parameters typed in a scan window are kept when it is closed and come
    back when it is opened again (until the program is closed)."""

    def __init__(self, ctx):
        super(AcquisitionWindow, self).__init__(ctx, "Data acquisition", "acquisition", None, standalone=True)
        self.schemas = {s["id"]: s for s in ctx.scans.describe()}
        # the cards, in order (config/acquisition_window.json); a scan's title and description come from scans.py
        defaults = {"@analyser": ("Analyser (GenAcqTE.vi)", "The MBS analyser program as on its front panel: "
                                  "region parameters, deflectors, detector window and parameters, scales, Start / "
                                  "Stop, and the image E vs K. Compare it with LabVIEW; Set here."),
                    "@custom": (SEQUENCE_TITLE, "Combine the scans above into one sequence, run one after the other."),
                    "@viewer": ("Data viewer", "Curves, images and spectra of the running scan and of saved results. "
                                "A separate program with its own memory: large data cannot slow the control windows "
                                "down. It also opens by itself when a scan has its first data."),
                    "@format": ("Data format", "What the NeXus file records about the beamline: at the start of each "
                                "scan (as COOX's files) and at every point. Default: the configuration; edit and Save "
                                "for the next scans.")}
        self.card_config = {}
        self.entries = []
        for card in WINDOW["cards"]:
            key = card["key"]
            if key in defaults:
                title, text = defaults[key]
            elif key in self.schemas and not self.schemas[key].get("queue_only"):
                title, text = self.schemas[key]["title"], self.schemas[key]["description"]
            else:
                logging.getLogger(__name__).warning("config/acquisition_window.json: no scan %r: card left out", key)
                continue
            self.card_config[key] = card
            self.entries.append((key, card["title"] or title, card["text"] or text))
        # the windows of this program; Data storage (the data connection) has no card: the Beamtime Assistant
        # shows it, or, started alone, the button of the data line
        self.keys = [e[0] for e in self.entries if e[0] != "@viewer"] + ["@recording"]
        self.titles_by_key = {"@recording": "Data storage"}
        from .scan_page import remembered
        self.saved = remembered()                       # scan id -> parameters last used (kept between sessions)
        self.queue_items = []                           # the scan sequence (shown by 'Scan sequence')
        page = QWidget()
        page.setObjectName("page")
        body = QVBoxLayout(page)
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(6)
        sub = label("", "pageSub")                     # the use of this window: the user guide (README, Data acquisition)
        sub.setWordWrap(True)
        sub.hide()
        body.addWidget(sub)
        body.addWidget(self._mode_banner())
        setup_line = QHBoxLayout()                      # Setup and the beam loss watch side by side
        setup_line.setSpacing(6)
        setup_line.addWidget(self._setup_row(), 0)
        beam_row = self._beam_row()
        if beam_row is not None:
            setup_line.addWidget(beam_row, 1)
        body.addLayout(setup_line)
        body.addWidget(self._data_row())
        from widgets.flow_layout import FlowLayout
        from .windows import panel_card
        holder = QWidget()
        flow = FlowLayout(holder, 0, 12)
        self.buttons = {}
        for key, title, text in self.entries:
            facts = self.card_config[key]["facts"] or ""
            if key in STAFF_ONLY:
                facts = "staff only" + (" · " + facts if facts else "")
            waiting = (self.schemas.get(key) or {}).get("waiting")
            if waiting:                                 # e.g. Photon Energy Scan: "Waiting for calibration: ..."
                facts = waiting.split(":")[0]
            card, button = panel_card(title, text, facts, "Open", 330, 110)
            button.clicked.connect(lambda _=False, k=key: self.open_key(k))
            if waiting:
                button.setEnabled(False)                # stays disabled when the card is enabled again
                button.setText(waiting.split(":")[0])
                card.setStyleSheet("QLabel { color: #9ca3af; }")
                card.setToolTip(waiting)
            self.buttons[key] = button
            self.cards = getattr(self, "cards", {})
            self.cards[key] = card
            self.titles_by_key[key] = title
            flow.addWidget(card)
        from .windows import equal_heights
        equal_heights([c for k, c in self.cards.items() if k not in STAFF_ONLY])     # the staff row: its own
        equal_heights([c for k, c in self.cards.items() if k in STAFF_ONLY])
        body.addWidget(holder)
        self.cards_holder = holder
        card = QFrame()
        card.setObjectName("card")
        line = QHBoxLayout(card)
        line.setContentsMargins(14, 10, 14, 10)
        self.state = label("No scan running", "cardTitle")
        self.state.setWordWrap(True)
        line.addWidget(self.state, 1)
        self.stop = QPushButton("STOP SCAN")
        self.stop.setObjectName("stop")
        self.stop.setToolTip("Stops the running scan or scan list, whichever window started it, also when another "
                             "Data acquisition program (srv11, srv12, the Assistant) runs it")
        self.stop.clicked.connect(ctx.scans.stop)
        line.addWidget(self.stop)
        from .scan_input_lock import ScanInputLock, mark_safe
        mark_safe(self.stop, *[b for k, b in self.buttons.items()])     # STOP SCAN; the cards only open windows
        # during a scan every input of every Data acquisition window is greyed out, STOP stays (owner, 2026-12-03)
        self.input_lock = ScanInputLock(ctx, self)
        body.addWidget(card)
        body.addStretch(1)
        self.shell = None
        from .shell import tab_layout
        if tab_layout(ctx):
            self._tab_layout(page, body, sub, setup_line, card)
        else:
            self.scroll.setWidget(page)
            self.fit_to_page(1430, 700, max_width=1450)        # four cards a row
        if WINDOW.get("problem"):                       # a broken config/acquisition_window.json: said, not fatal
            self.statusBar().showMessage(WINDOW["problem"], 60000)
        # a scan on the beamline that this program did not start (COOX, through the ScanServer): its state is read
        # while this window is open (real system only; the ScanServer is not simulated)
        self.beamline_scan = None
        self.other_scan = None                          # the scan of another Data acquisition program (scan_lock)
        self.data_locked = self._data_locked()          # the data are not connected (ruche_link): scans locked
        self.launcher_scope = None
        if ctx.gateway.backend.name != "simulation":
            self.launcher_scope = Scope(ctx.gateway, ctx.poller, self, self)
            device = (ctx.scans.config.get("scanserver") or {}).get("device", "i12-m-c00/ex/scan.1")
            self.launcher_scope.watch_state(device, self._beamline_state)
        ctx.bridge.event.connect(self._on_event)
        from PyQt5.QtCore import QTimer
        self.other_timer = QTimer(self)                 # srv11 / srv12 / the Assistant: who scans (shared home)
        self.other_timer.timeout.connect(self._other_state)
        self.other_timer.start(2000)
        self._show(ctx.scans.status())
        self._staff_mode(getattr(ctx, "staff_mode", False))
        if hasattr(ctx, "on_staff_mode"):
            ctx.on_staff_mode(self._staff_mode)

    def _tab_layout(self, page, body, sub, setup_line, state_card):
        """The tab layout (ui/shell.py): the acquisition mode, Setup, beam loss and Data storage above, the list of
        pages on the left, the page on the right, the scan state and STOP SCAN below (on every page)."""
        from .shell import Shell, fill_window
        top = QWidget()
        strip = QVBoxLayout(top)
        strip.setContentsMargins(10, 6, 10, 4)
        strip.setSpacing(4)
        for widget in (self.mode_banner, self.data_row_frame):
            body.removeWidget(widget)
        body.removeItem(setup_line)
        setup_line.setParent(None)
        strip.addWidget(self.mode_banner)
        strip.addLayout(setup_line)
        strip.addWidget(self.data_row_frame)
        body.removeWidget(state_card)
        bottom = QWidget()
        line = QVBoxLayout(bottom)
        line.setContentsMargins(10, 4, 10, 6)
        line.addWidget(state_card)
        home = QScrollArea()
        home.setWidgetResizable(True)
        home.setWidget(page)
        self.shell = self.ctx.shell = Shell(self, home, "Overview")
        # windows of their own (owner, 2026-12-14): the Analyser page beside a scan page, Data format
        self.shell.own_windows.update(("acq:@analyser", "acq:@format"))
        from .shell import PAGE_WIDTH
        self.shell.page_width = PAGE_WIDTH              # the scan pages no wider than they need; the window fits them
        self.shell.scale_cards(self.cards_holder)
        groups = [(section["title"], section["keys"], section["staff"]) for section in WINDOW["sections"]]
        shown = set()
        self.staff_nav = []
        titles = {e[0]: e for e in self.entries}
        for section, keys, staff in groups:
            keys = [k for k in keys if k in titles and k not in shown]
            if not keys:
                continue
            title = self.shell.add_section(section)
            if staff:
                self.staff_nav.append(title)
            for key in keys:
                shown.add(key)
                name = self.card_config[key]["nav"] or titles[key][1]
                if len(name) > 24:                      # e.g. "SigRay vs MCP (capillary alignment)": the card has it all
                    name = name.split(" (")[0]
                self.shell.add_card(name, self.cards[key], self.buttons[key],
                                    None if key == "@viewer" else "acq:" + key, titles[key][2])
        rest = [e for e in self.entries if e[0] not in shown]
        if rest:
            self.shell.add_section("Other")
            for key, title, text in rest:
                self.shell.add_card(title, self.cards[key], self.buttons[key], "acq:" + key, text)
        self.outer.removeWidget(self.scroll)
        self.scroll.hide()
        self.outer.addWidget(top)
        self.outer.addWidget(self.shell, 1)
        self.outer.addWidget(bottom)
        self._staff_mode(getattr(self.ctx, "staff_mode", False))
        # as wide as its pages (at most PAGE_WIDTH; the four cards of a row of the overview), not the whole screen:
        # a page that needs more widens the window when it is shown (Shell._fit)
        from .shell import NAV_WIDTH, PAGE_WIDTH
        fill_window(self, NAV_WIDTH + PAGE_WIDTH + 40)

    # ---- staff mode: Motor scan and SigRay vs MCP ----------------------------------------------
    def _staff_mode(self, flag):
        try:
            for key in STAFF_ONLY:
                if key in self.cards:
                    self.cards[key].setVisible(bool(flag))
            for title in getattr(self, "staff_nav", []):
                title.setVisible(bool(flag))
        except RuntimeError:
            self.ctx.off_staff_mode(self._staff_mode)

    # ---- the optic in use, as the Beamtime Assistant's "Current optics" (owner 2026-12-16: the same choice) --------
    def _setup_row(self):
        """"Current optics": Zone plate + OSA / Capillary / Macro mirror, ONE global setting for every program
        (config/current_optics.py; the Beamtime Assistant's card of the same name). It sets the scan setup as the
        Assistant does: Macro mirror (ZP, OSA, capillary parked) -> "Beam, no optic", otherwise normal. The test
        setup without beam (--setup no_beam_no_optic, the server scan tests) is shown, and left by choosing an optic."""
        from PyQt5.QtWidgets import QComboBox
        from config import current_optics as co
        frame = QFrame()
        frame.setObjectName("card")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 4, 10, 4)
        row.addWidget(label("Current optics", "sectionTitle"))
        self.setup = QComboBox()
        for name in co.OPTICS:
            self.setup.addItem(co.TITLES[name], name)
        self.setup.setToolTip("The focusing optic in use, for every program (written to %s): the anti-collision "
                              "model and the scan forms; Macro mirror = no optic (ZP, OSA and capillary parked). The "
                              "same choice as the Beamtime Assistant's 'Current optics'." % co.path())
        self.setup.activated.connect(self._setup_chosen)
        row.addWidget(self.setup)
        self.setup_note = label("", "muted")
        self.setup_note.setWordWrap(True)
        row.addWidget(self.setup_note, 1)
        self.follow_optic()
        return frame

    def follow_optic(self):
        """The box shows the optic in use (the global setting); the scan setup follows it, unless a scan runs or the
        test setup without beam was chosen at the start."""
        from config import current_optics as co
        manager = self.ctx.scans
        optic = co.read()
        if optic is None:                               # never set: from the scan setup
            optic = co.MACRO_MIRROR if manager.setup == "beam_no_optic" else co.ZONE_PLATE
        elif not manager.is_busy() and manager.setup != "no_beam_no_optic":
            want = "beam_no_optic" if optic == co.MACRO_MIRROR else "normal"
            if manager.setup != want:
                manager.set_setup(want)
        self.setup.setCurrentIndex(max(0, self.setup.findData(optic)))
        self._setup_shown()

    def _setup_chosen(self, _index):
        from config import current_optics as co
        name = self.setup.currentData()
        manager = self.ctx.scans
        try:
            if manager.is_busy():
                raise ScanError("A scan is running: the optic is changed after it")
            host = getattr(self.ctx, "optic_host", None)
            if host is not None:                        # in the Beamtime Assistant: its own Current optics
                host(name)
            else:
                co.write(name, by="Data acquisition")
            manager.set_setup("beam_no_optic" if name == co.MACRO_MIRROR else "normal")
            self.ctx.gateway.log_action("Data acquisition: current optics %s" % co.TITLES[name])
        except (ScanError, OSError) as exc:
            QMessageBox.information(self, "Current optics", str(exc))
        self.follow_optic()

    def _setup_shown(self):
        test, no_optic = self.ctx.scans.no_beam(), self.ctx.scans.no_optic()
        self.setup_note.setText(
            "TEST SETUP: no beam, no ZP / capillary (chosen at the start). Choose the optic to leave it." if test else
            "ZP, OSA and capillary must be parked." if no_optic else "")
        self.setup_note.setObjectName("warn" if no_optic else "muted")
        self.setup_note.style().unpolish(self.setup_note)
        self.setup_note.style().polish(self.setup_note)

    # ---- beam loss: restart the scan when the beam is back (acquisition/beam_watch.py) --------------------------
    def _beam_row(self):
        """The check box "Restart the scan after a beam loss": off at every start; ticked, a real scan measuring the
        beam watches the front end (closes VS.10 and pauses at a beam loss, opens again, goes back and goes on)."""
        from acquisition import beam_watch
        spec = beam_watch.config_of(self.ctx.scans.config)
        frame = QFrame()
        frame.setObjectName("card")
        lines = QVBoxLayout(frame)
        lines.setContentsMargins(10, 4, 10, 4)
        lines.setSpacing(2)
        row = QHBoxLayout()                             # one row (owner 2026-12-16: short names, details in tooltips)
        row.setSpacing(14)
        lines.addLayout(row)
        row.addWidget(label("During scans", "sectionTitle"))
        notes = QHBoxLayout()
        lines.addLayout(notes)
        if not spec.get("enabled", True):
            self._lock_rows(row, notes)
            return frame
        self.beam_restart = QCheckBox("Restart after beam loss")
        self.beam_restart.setChecked(bool(self.ctx.scans.beam_restart))
        fe = spec["front_end"]
        self.beam_restart.setToolTip(
            "Restart the scan after a beam loss.\n"
            "Ticked: during a scan measuring the beam (analyser or MCP), the front end %s is read every %g s.\n"
            "Beam loss = the front end goes to %s (closed by the machine; closed by hand is NOT a beam loss):\n"
            "  %s is closed at once and the scan is paused.\n"
            "Beam back: the front end is opened (%s), then %s, the scan goes back %d points (they are measured\n"
            "again) and goes on. If something does not open, the scan stays paused: open by hand, then Resume.\n"
            "Not ticked: nothing is watched (as before). Off at every start of the program; greyed out during a scan.\n"
            "Config: 'beam_loss' in config/acquisition.json%s." % (
                fe["device"], float(spec["poll_s"]), "/".join(fe["down_states"]), self.ctx.scans.shutter_config()["label"],
                fe["open_command"], self.ctx.scans.shutter_config()["label"], int(spec["rewind_points"]),
                "" if spec.get("verified") else " (NOT VERIFIED on the beamline yet)"))
        self.beam_restart.toggled.connect(self._beam_restart_toggled)
        row.addWidget(self.beam_restart)
        self.beam_note = label("", "muted")
        self.beam_note.setWordWrap(True)
        notes.addWidget(self.beam_note, 1)
        self._beam_restart_toggled(self.beam_restart.isChecked())
        self._lock_rows(row, notes)
        return frame

    # ---- the automatic corrections during long scans (acquisition/position_lock.py), under the beam loss box ----
    def _lock_rows(self, row, notes):
        """Two check boxes, OFF at every start: M1A from the photodiode, and the drift with a reference SPEM (ticking
        it asks for the reference: ui/position_lock_dialog.py). Greyed out during a scan (a run keeps what it
        started with); the Start of a scan longer than position_lock.ask_above_h asks about them too."""
        from PyQt5.QtCore import QTimer
        from acquisition import position_lock
        spec = position_lock.config_of(self.ctx.scans.config)
        m1a, drift = spec["m1a"], spec["drift"]
        self.m1a_lock = QCheckBox(position_lock.M1A_LABEL)
        self.m1a_lock.setToolTip(
            position_lock.M1A_TITLE + ".\n"
            "Ticked: at the first point the photodiode %s (read without moving it, divided by the ring current) is the\n"
            "reference. Every %g min it is read again; when it changed by more than %g %% (up or down), after the point\n"
            "being measured is saved, a short M1A scan (%d x %g) brings the diode back to the REFERENCE (a constant\n"
            "intensity, not the maximum). At most %g per correction, %g from the M1A of the start. Noted in the data (between\n"
            "which two points). Not in a scan that moves M1A or the photon energy.%s" % (
                m1a["diode"], float(m1a["check_every_s"]) / 60.0, 100 * float(m1a["tolerance"]),
                int(m1a["probe_points"]), float(m1a["probe_step"]), float(m1a["max_change"]), float(m1a["max_total_change"]),
                "" if m1a.get("verified") else "\nNOT VERIFIED on the beamline yet (config position_lock.m1a)."))
        self.m1a_lock.setChecked(bool(self.ctx.scans.m1a_lock))
        self.m1a_lock.toggled.connect(self._m1a_lock_toggled)
        row.addWidget(self.m1a_lock)
        self.drift_sep = QFrame()
        self.drift_sep.setFrameShape(QFrame.VLine)
        self.drift_sep.setFixedSize(1, 22)
        self.drift_sep.setStyleSheet("background: #cbd5e1; border: none;")
        row.addWidget(self.drift_sep)
        self.drift_group = QFrame()
        self.drift_group.setObjectName("driftGroup")
        self.drift_group.setStyleSheet(
            "QFrame#driftGroup { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; }"
        )
        drift_row = QHBoxLayout(self.drift_group)
        drift_row.setContentsMargins(8, 2, 6, 2)
        drift_row.setSpacing(8)
        self.drift_lock = QCheckBox(position_lock.DRIFT_LABEL)
        self.drift_lock.setToolTip(
            position_lock.DRIFT_TITLE + ".\n"
            "Ticked: asks for a reference: a fine SPEM WITH CONTRAST, the measurement point marked on it, optional\n"
            "perpendicular reference boundary lines (e.g. two edges of a gold pad), and how the sample reacts to\n"
            "the beam (Normal: stay on the same point; Beam clean: mask bright spot and stay on this cleaned point;\n"
            "Beam damage: mask dark spot(s) and hop to a fresh neighbor when local intensity drops).\n"
            "At the first point a baseline check is recorded; every few minutes (after the point being measured is\n"
            "saved) the check is repeated and compared: a reliable shift moves PI X / PI Y to compensate drift.\n"
            "Noted in the data (between which two points). Only in scans that stay on one point with the analyser\n"
            "(Map/Cut, Photon energy...); stops when the sample stage moves.%s" % (
                "" if drift.get("verified") else "\nNOT VERIFIED on the beamline yet (config position_lock.drift)."))
        self.drift_lock.setChecked(bool(self.ctx.scans.drift_lock))
        self.drift_lock.toggled.connect(self._drift_lock_toggled)
        drift_row.addWidget(self.drift_lock)
        self.drift_change = QPushButton("Reference SPEM ...")
        self.drift_change.setToolTip("Choose or change the reference SPEM, boundary lines, beam-effect mode, and measurement point (drift)")
        self.drift_change.clicked.connect(self._drift_reference)
        drift_row.addWidget(self.drift_change)
        row.addWidget(self.drift_group)
        offered = position_lock.drift_offered(self.ctx.scans.config)
        self.drift_sep.setVisible(offered)
        self.drift_group.setVisible(offered)
        self.drift_lock.setVisible(offered)
        self.drift_change.setVisible(offered)
        row.addStretch(1)
        self.lock_note = label("", "muted")
        self.lock_note.setWordWrap(True)
        notes.addWidget(self.lock_note, 1)
        self._lock_shown()
        self._lock_timer = QTimer(self)                 # the Start of a long scan may change them; greyed in a scan
        self._lock_timer.timeout.connect(self._lock_shown)
        self._lock_timer.start(1000)

    def _lock_shown(self):
        from acquisition import position_lock
        try:
            manager = self.ctx.scans
            busy = manager.is_busy()
            for box, on in ((self.m1a_lock, bool(manager.m1a_lock)), (self.drift_lock, bool(manager.drift_lock))):
                if box.isChecked() != on:
                    box.blockSignals(True)
                    box.setChecked(on)
                    box.blockSignals(False)
                box.setEnabled(not busy)
            self.drift_change.setEnabled(not busy)
            text = (position_lock.describe(manager.drift_lock, position_lock.config_of(manager.config)["drift"])
                    if position_lock.drift_offered(manager.config) else "")
            self.lock_note.setText("Drift: " + text if text else "")
            self.lock_note.setVisible(bool(text))
        except RuntimeError:                            # the window closed
            pass

    def _m1a_lock_toggled(self, on):
        self.ctx.scans.m1a_lock = bool(on)
        self._lock_log("M1A correction from the photodiode %s" % ("ON" if on else "OFF"))

    def _drift_lock_toggled(self, on):
        if on and not self.ctx.scans.drift_lock:
            self._drift_reference()
            if not self.ctx.scans.drift_lock:           # cancelled: not ticked
                self.drift_lock.blockSignals(True)
                self.drift_lock.setChecked(False)
                self.drift_lock.blockSignals(False)
                return
        elif not on:
            self.ctx.scans.drift_lock = None
        self._lock_log("drift correction with a reference SPEM %s" % ("ON" if on else "OFF"))
        self._lock_shown()

    def _drift_reference(self):
        from .position_lock_dialog import choose_reference
        settings = choose_reference(self, self.ctx.scans)
        if settings is not None:
            self.ctx.scans.drift_lock = settings
            self._lock_log("drift correction: reference %s" % settings.get("reference"))
        self._lock_shown()

    def _lock_log(self, text):
        try:
            self.ctx.gateway.log_action("Data acquisition: %s" % text)
        except Exception:                               # noqa: BLE001
            pass

    def _beam_restart_toggled(self, on):
        from acquisition import beam_watch
        self.ctx.scans.beam_restart = bool(on)
        if hasattr(self, "beam_note"):
            back = int(beam_watch.config_of(self.ctx.scans.config)["rewind_points"])
            self.beam_note.setText("On: a beam loss pauses the scan; beam back: it goes back %d points and goes on."
                                   % back if on else "")
            self.beam_note.setVisible(bool(on))
        try:
            self.ctx.gateway.log_action("Data acquisition: restart the scan after a beam loss %s" % ("ON" if on else "OFF"))
        except Exception:                               # noqa: BLE001
            pass

    # ---- the data connection: its state; set in the Beamtime Assistant (or, started alone, by the button) ----
    def _data_row(self):
        frame = QFrame()
        frame.setObjectName("card")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 4, 10, 4)
        row.addWidget(label("Data storage", "sectionTitle"))
        self.data_text = label("", "muted")
        self.data_text.setWordWrap(True)
        row.addWidget(self.data_text, 1)
        host = getattr(self.ctx, "data_storage_host", None)
        self.data_button = QPushButton("Show in the Beamtime Assistant" if host else "Connect the data ...")
        self.data_button.setToolTip("The data connection (the project folder on Ruche) is set at the top of the "
                                    "Beamtime Assistant's main panel" if host else
                                    "This program was started alone: the data connection (Data storage page)")
        self.data_button.clicked.connect(lambda: host() if host else self.open_key("@recording"))
        row.addWidget(self.data_button)
        self._data_shown = None
        self._show_data()
        self.data_row_frame = frame
        return frame

    def connect_hint(self):
        """Where the person connects the data."""
        if getattr(self.ctx, "data_storage_host", None):
            return "connect the project in Data storage at the top of the Beamtime Assistant's main panel"
        return "press 'Connect the data ...' (Data storage line) and connect the project"

    def _show_data(self):
        try:
            from acquisition import ruche_link
            link = ruche_link.current()
            required = ruche_link.required(self.ctx.scans.config, self.ctx.gateway.backend.name)
            key = (link.connected, link.root, link.sample, link.prefix, required)
        except Exception as exc:                        # noqa: BLE001
            key, link, required = ("error", str(exc)), None, False
        if key == getattr(self, "_data_shown", None):
            return
        self._data_shown = key
        if link is None:
            text = "Data connection not readable: %s" % key[1]
        elif link.connected:
            text = "CONNECTED: new files in %s/%s_<time>.nxs" % (os.path.join(link.root, link.sample).rstrip("/"),
                                                                 link.prefix or link.default_prefix())
        elif required:
            text = "NOT connected: the measurements are locked; %s." % self.connect_hint()
        else:
            text = "Not connected (not required here: the files go where they always went)."
        self.data_text.setText(text)
        self.data_text.setObjectName("warn" if (link is not None and not link.connected and required) else "muted")
        self.data_text.style().unpolish(self.data_text)
        self.data_text.style().polish(self.data_text)

    # ---- one scan at a time: the other measurement cards are locked while a scan runs ----------
    def _beamline_state(self, payload):
        busy = bool(payload.get("ok")) and payload.get("state") in ("MOVING", "RUNNING")
        new =("ScanServer %s" % payload.get("state")) if busy else None
        if new != self.beamline_scan:
            self.beamline_scan = new
            self._show(self.ctx.scans.status())

    def _other_state(self):
        try:
            owner = self.ctx.scans.other_scan()
        except Exception:                               # noqa: BLE001 (home folder not readable a moment)
            owner = None
        from acquisition import scan_lock
        new = scan_lock.describe(owner) if owner else None
        locked = self._data_locked()
        self._show_data()
        if new != self.other_scan or locked != self.data_locked:
            self.other_scan, self.data_locked = new, locked
            self._show(self.ctx.scans.status())
            pending = getattr(self, "_pending_open", None)
            if pending and not locked and not self.is_locked(pending):     # --open waited for the data connection
                self._pending_open = None
                self.open_key(pending)

    def _data_locked(self):
        """True while the data must be connected first (acquisition/ruche_link.py: on the beamline servers)."""
        try:
            from acquisition import ruche_link
            return ruche_link.required(self.ctx.scans.config, self.ctx.gateway.backend.name) \
                and not ruche_link.current().connected
        except Exception:                               # noqa: BLE001
            return False

    def running_keys(self, status):
        """The cards that stay open while a scan runs: the running scan's window (for a test run: the analyser
        window that is open), and the pages that are not measurements. None = no scan runs (all open)."""
        busy = status["state"] in ("running", "paused", "stopping")
        if not busy and not self.beamline_scan and not getattr(self, "other_scan", None) \
                and not getattr(self, "data_locked", False):
            return None
        keep = {"@analyser", "@recording", "@viewer"}   # not Data format: no change of the file during a scan (owner)
        if busy:
            scan = status.get("scan")
            if scan in self.cards and not scan.startswith("@"):     # a scan with a card: its own window
                keep.add(scan)
            elif scan == "custom":
                keep.add("@custom")
            else:                                       # analyser test run: from the analyser window that is open
                keep.update(k for k in EXCLUSIVE if "acq:" + k in self.ctx.windows)
        return keep

    def _lock_cards(self, status):
        keep = self.running_keys(status)
        busy = status["state"] in ("running", "paused", "stopping")
        if busy:
            what = self.schemas.get(status.get("scan"), {}).get("title") or (
                "the scan sequence" if status.get("scan") == "custom" else "an analyser test run")
            why = "%s is running in this program" % what
        elif getattr(self, "other_scan", None):
            why = "another Data acquisition program is scanning (%s)" % self.other_scan
        elif getattr(self, "data_locked", False) and not self.beamline_scan:
            why = "the data are not connected: %s" % self.connect_hint()
        else:
            why = "a scan runs on the beamline (%s, not started by this program, e.g. from COOX)" % self.beamline_scan
        for key, card in getattr(self, "cards", {}).items():
            locked = keep is not None and key not in keep
            card.setEnabled(not locked)
            card.setToolTip("Locked: %s. Only %s the Analyser page and the Data viewer can be opened until then."
                            % (why, "its window," if busy else "") if locked else "")
        self.locked_reason = why if keep is not None else ""

    def is_locked(self, key):
        keep = self.running_keys(self.ctx.scans.status())
        return keep is not None and key not in keep

    # ---- the seven windows ----------------------------------------------------
    def _factory(self, key):
        def build(window):
            if key == "@custom":
                return QueuePage(self.ctx, self)
            if key == "@recording":
                return RecordingPage(self.ctx, window)
            if key == "@format":
                from .data_format_page import DataFormatPage
                return DataFormatPage(self.ctx, window)
            if key == "@analyser":
                from .analyser_page import AnalyserPage
                return AnalyserPage(self.ctx, window)
            page = ScanPage(self.schemas[key], self.ctx, window, on_add=self.add_to_queue,
                            open_analyser=lambda: self.open_key("@analyser"))
            if key in self.saved:
                page.form.set_values(self.saved[key])
                page.fill_tables = False                # the remembered regions stay; fields: the analyser now
            release = page.release

            def keep_and_release():                     # remember the parameters of the closed window
                from .scan_page import remember
                self.saved[key] = page.values()
                remember(key, self.saved[key])
                release()
            page.release = keep_and_release
            return page
        return build

    def add_to_queue(self, scan_id, values):
        """Called by 'Add these settings to the scan sequence' of a measurement window."""
        scan = self.ctx.scans.scans[scan_id]
        try:
            points = scan.count(scan.clean(values, self.ctx.scans.config))
            if points <= 0:
                raise ScanError("no point in this measurement (check the enabled rows and the ranges)")
        except ScanError as exc:
            QMessageBox.warning(self.ctx.windows.get("acq:" + scan_id) or self, "Scan sequence",
                                "Not added: %s" % exc)
            return False
        self.queue_items.append({"scan": scan_id, "parameters": json.loads(json.dumps(values))})
        queue = self.open_key("@custom")                # show the list with its new step
        if queue is not None and queue.page is not None:
            queue.page.refresh()
        source = self.ctx.windows.get("acq:" + scan_id)
        if source is not None:
            source.statusBar().showMessage("Added to the scan sequence as step %d (%d points)" % (
                len(self.queue_items), points), 8000)
        return True

    def _mode_banner(self):
        """One line: which acquisition mode (tango / direct) and where the data go; red if GenAcqTE.vi is set to
        the other interface (read from the A1Soft files when they are on this PC)."""
        try:
            text, warning = mode_banner_text(self.ctx.scans.mode())
        except Exception as exc:                        # a bad configuration must not stop the window
            text, warning = "Acquisition mode not understood: %s" % exc, True
        banner = QLabel(text)
        banner.setToolTip("Change: 'acquisition_mode' in config/acquisition.json, then restart this program "
                          "(README, Data acquisition).")
        banner.setObjectName("warn" if warning else "note")
        banner.setWordWrap(True)
        self.mode_banner = banner
        return banner

    def open_key(self, key):
        from .pages import make_window
        if self.is_locked(key):                         # a scan runs: only its window and the settings
            title = self.titles_by_key.get(key, key)
            self.statusBar().showMessage("%s cannot be opened now: %s." % (title, self.locked_reason), 10000)
            return self.ctx.windows.get("acq:" + key)   # an already open window is still shown
        waiting = (self.schemas.get(key) or {}).get("waiting")
        if waiting:
            self.statusBar().showMessage("%s: %s" % (self.titles_by_key.get(key, key), waiting), 15000)
            return None
        if key == "@viewer":                            # not a window of this program: its own process
            open_viewer(self, self.ctx)
            self.statusBar().showMessage("Data viewer: a separate program (brought to the front if already open)",
                                         8000)
            return None
        if key in EXCLUSIVE and "acq:" + key not in self.ctx.windows:
            others = [k for k in EXCLUSIVE if k != key and "acq:" + k in self.ctx.windows]
            if others:
                status = self.ctx.scans.status()
                if self.ctx.scans.is_busy() and status["scan"] in others:
                    QMessageBox.information(self, "One measurement at a time",
                                            "%s is running. Stop it, or wait for its end, before opening another "
                                            "analyser measurement." % self.schemas[status["scan"]]["title"])
                    return self.ctx.windows["acq:" + status["scan"]]
                for other in others:                    # only one analyser measurement window at a time
                    window = self.ctx.windows["acq:" + other]
                    window.force_close = True
                    window.close()
                self.statusBar().showMessage("%s was closed (its settings are kept): only one analyser measurement "
                                             "can be open at a time" % ", ".join(
                                                 self.schemas[o]["title"] for o in others), 10000)
        title = self.titles_by_key.get(key, key)
        # one window per key: a second open (card, or the button of a scan window for the Analyser page)
        # raises the window already open (AppContext.open_window, unique)
        return self.ctx.open_window("acq:" + key, lambda parent: make_window(
            self.ctx, title, self._factory(key), parent, width=1100, height=640,
            emergency=key not in ("@recording", "@analyser", "@format")), self)

    # ---- messages from the other programs (runtime/single_instance.py) -----------------------------------------
    def message(self, text):
        """A message to the running Data acquisition: "stop" (the Data viewer's STOP: as STOP SCAN), "goto:{json}"
        from the Data viewer's cursor, else "show"."""
        from runtime import single_instance
        if text == "stop":
            self.ctx.scans.stop()
            return
        single_instance.bring_to_front(self)
        if text.startswith("goto:"):
            try:
                request = json.loads(text[5:])
            except ValueError:
                return
            self.goto_request(request)
        elif text.startswith("range:"):
            try:
                request = json.loads(text[6:])
            except ValueError:
                return
            self.range_request(request)

    def range_request(self, request):
        """A range drawn on the Data viewer's image: {"kind": "spem" | "focus", "values": {...}, "origin"}. The form
        of that window is filled (opened if needed); nothing moves, nothing starts."""
        key = request.get("kind")
        values = request.get("values") or {}
        if key not in ("spem", "focus") or not values:
            return None
        if self.ctx.scans.is_busy():
            self.statusBar().showMessage("A scan is running: the range from the Data viewer is NOT put in the %s "
                                         "window (draw it again after the scan)" % self.titles_by_key.get(key, key),
                                         15000)
            return None
        page = self.ensure_page(key)
        if page is None:
            return None
        page.form.set_values(values)
        text = ", ".join("%s %s" % (k, v) for k, v in values.items())
        self.statusBar().showMessage("%s: filled from %s (%s). Check it, then Start." % (
            self.titles_by_key.get(key, key), request.get("origin") or "the Data viewer", text), 20000)
        try:
            self.ctx.gateway.log_action("%s: range from the Data viewer: %s" % (key, text))
        except Exception:                               # noqa: BLE001
            pass
        return page

    def goto_request(self, request):
        """Go to the position of the Data viewer's cursor: {"moves": [[axis, value], ...], "origin": text}. Asked
        here (the viewer never moves anything), then run as the scan step "Go to position": limits,
        anti-collision on the positions read now, read-only switch, scan lock and STOP as every scan."""
        moves = [(str(a), float(v)) for a, v in request.get("moves") or []]
        if not moves:
            return
        origin = str(request.get("origin") or "Data viewer cursor")
        manager = self.ctx.scans
        lines = []
        for axis, value in moves:
            now = None
            spec = manager.config["motors"]["axes"].get(axis)
            if spec is not None:
                try:
                    now = float(self.ctx.gateway.read_attribute(spec["device"], spec["attribute"])["value"])
                except Exception:                       # noqa: BLE001 (shown as not read)
                    now = None
            unit = (spec or {}).get("unit", "")
            lines.append("%s:  %s  ->  %.6g %s" % (axis, "not read" if now is None else "%.6g" % now, value, unit))
        text = ("Go to the position of the cursor?\n(%s)\n\n%s\n\nLimits and anti-collision are checked first, as "
                "for a scan; STOP SCAN stops the move." % (origin, "\n".join(lines)))
        if manager.is_busy():
            QMessageBox.warning(self, "Go to position", "A scan is running: nothing moved.\n\n" + "\n".join(lines))
            return
        if QMessageBox.question(self, "Go to position", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            manager.start("goto_position", {"moves": "; ".join("%s=%r" % m for m in moves), "origin": origin})
        except Exception as exc:                        # noqa: BLE001 (limits, anti-collision, read-only ...)
            QMessageBox.warning(self, "Go to position", "Nothing moved:\n%s" % exc)
            return
        self.statusBar().showMessage("Go to position: %s (follow it in the scan log; STOP SCAN stops it)"
                                     % ", ".join("%s %.6g" % m for m in moves), 15000)

    def open_start(self, name):
        """The window asked on the command line (--open): spem, focus, map_cut, photon_energy, sequence, analyser,
        recording, beamline_alignment, motor_scan, sigray_mcp. Staff-only windows open too (the tests)."""
        key = {"analyser": "@analyser", "sequence": "@custom", "custom": "@custom", "recording": "@recording",
               "viewer": "@viewer", "format": "@format", "data_format": "@format"}.get(name, name)
        if key not in self.keys + ["@viewer"]:
            self.statusBar().showMessage("--open %s: unknown window (%s)" % (name, ", ".join(self.keys)), 15000)
            return None
        if getattr(self, "data_locked", False) and self.is_locked(key):     # connect first, then that window
            self._pending_open = key
            self.statusBar().showMessage("Connect the data first (%s); %s opens then by itself"
                                         % (self.connect_hint(), self.titles_by_key.get(key, key)), 30000)
            host = getattr(self.ctx, "data_storage_host", None)
            return host() if host else self.open_key("@recording")
        return self.open_key(key)

    def ensure_page(self, key):
        """The page of a scan, its window opened now if it was not."""
        window = self.open_key(key)
        return window.page if window is not None else None

    def show_scan(self, key):
        self.open_key(key)

    def page_of(self, key):
        window = self.ctx.windows.get("acq:" + key)
        return window.page if window is not None else None

    # ---- running scan ------------------------------------------------------------
    def _on_event(self, event, payload):
        if event != "point":
            try:
                self._show(payload)
            except RuntimeError:
                pass

    def _show(self, status):
        busy = status["state"] in ("running", "paused", "stopping")
        other = getattr(self, "other_scan", None)
        self.stop.setEnabled(busy or bool(other))
        self._lock_cards(status)
        if other and not busy:
            self.state.setText("Another Data acquisition program is scanning: %s. The measurement windows are locked "
                               "until it ends; STOP SCAN here stops it." % other)
            return
        if getattr(self, "data_locked", False) and not busy and not self.beamline_scan:
            self.state.setText("The data are NOT connected: the measurement windows are locked. To measure, %s "
                               "(proposal number and its password)." % self.connect_hint())
            return
        if self.beamline_scan and not busy:
            self.state.setText("A scan runs on the beamline (%s, not started by this program, e.g. from COOX). The "
                               "measurement windows are locked until it ends." % self.beamline_scan)
            return
        if status["scan"] is None:
            self.state.setText("No scan running")
            return
        title = self.schemas.get(status["scan"], {}).get("title", "Scan sequence")
        text = "%s: %s%s    %d / %d points" % (title, status["state"].upper(), "  (dry run)" if status["dry_run"] else "",
                                             status["done"], status["total"])
        if status.get("queue") and status["queue"]["index"]:
            text += "    step %d of %d (%s)" % (status["queue"]["index"], status["queue"]["count"],
                                                status["queue"]["title"])
        if not busy and status["message"]:
            text += "\n" + status["message"]
        if busy:
            text += "\nThe other measurement windows are locked until it ends (the settings stay open)."
        self.state.setText(text)

    def may_close(self):
        return confirm_close(self, self.ctx, "the Data acquisition program and all its windows")

    def release(self):
        try:
            self.ctx.bridge.event.disconnect(self._on_event)
        except TypeError:
            pass
        if self.launcher_scope is not None:
            self.launcher_scope.release()
        if hasattr(self.ctx, "off_staff_mode"):
            self.ctx.off_staff_mode(self._staff_mode)
        self.header.release()
        if getattr(self, "shell", None) is not None and getattr(self.ctx, "shell", None) is self.shell:
            self.ctx.shell = None
