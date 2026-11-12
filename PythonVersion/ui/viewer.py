# -*- coding: utf-8 -*-
"""
The Data viewer: a program of its own (Data_Viewer.pyw).

It never talks to Tango. It reads two kinds of files:
  scan_results/_live/live.jsonl   what the running scan or test run of the Data acquisition
                                  program produces, one JSON object per line (followed live)
  scan_results/*.json             saved results (button "Open a saved result...")

Because it is a separate process with its own memory, large data cannot slow the control
windows down; closing it never affects a scan.

Below the plots: the progress and the log of the running scan (they are not shown in the scan
windows). A scan window opens this program when it opens and closes it when it closes
("bound" window): messages "bind:<id>|<title>" and "close:<id>" (runtime/single_instance.py).
"""
import json
import logging
import os

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                             QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from runtime import single_instance

from .plot import PlotWidget

log = logging.getLogger("antares.viewer")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "scan_results")
LIVE_FILE = os.path.join(RESULTS, "_live", "live.jsonl")


class ViewerWindow(QMainWindow):
    def __init__(self):
        super(ViewerWindow, self).__init__()
        self.setWindowTitle("ANTARES - Data viewer")
        self.points, self.offset, self.rest = [], 0, b""
        self.owners = []                                # ids of the scan windows that opened this viewer
        self.closing = QTimer(self)                     # the bound scan window was closed: close a moment later,
        self.closing.setSingleShot(True)                # unless another scan window binds this viewer meanwhile
        self.closing.timeout.connect(self.close)
        page = QWidget()
        page.setObjectName("page")
        body = QVBoxLayout(page)
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(8)

        row = QHBoxLayout()
        self.follow = QCheckBox("Follow the running scan")
        self.follow.setChecked(True)
        self.follow.setToolTip("Shows what the Data acquisition program is measuring now (scan or test run).")
        self.follow.toggled.connect(self._follow_changed)
        row.addWidget(self.follow)
        open_file = QPushButton("Open a saved result...")
        open_file.clicked.connect(self._open)
        row.addWidget(open_file)
        row.addStretch(1)
        self.owner = QLabel("Not bound to a scan window")
        self.owner.setObjectName("badge")
        row.addWidget(self.owner)
        body.addLayout(row)
        self.header = QLabel("Waiting for a scan. Nothing is read from Tango by this program.")
        self.header.setObjectName("cardTitle")
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.header)

        split = QSplitter(Qt.Horizontal)
        left, right = QWidget(), QWidget()
        left_box, right_box = QVBoxLayout(left), QVBoxLayout(right)
        left_box.setContentsMargins(0, 0, 0, 0)
        right_box.setContentsMargins(0, 0, 0, 0)
        left_box.addWidget(self._caption("Scan: total counts (or diode currents) against the scanned value; "
                                         "image for SPEM and focus scans"))
        self.overview = PlotWidget()
        left_box.addWidget(self.overview, 1)
        right_box.addWidget(self._caption("Spectrum of one point (sum over the detector slices)"))
        self.spectrum = PlotWidget()
        right_box.addWidget(self.spectrum, 1)
        choose = QHBoxLayout()
        choose.addWidget(QLabel("Point"))
        self.number = QSpinBox()
        self.number.setRange(0, 0)
        self.number.valueChanged.connect(self._show_point)
        choose.addWidget(self.number)
        self.last = QCheckBox("always the last point")
        self.last.setChecked(True)
        choose.addWidget(self.last)
        self.detail = QLabel("")
        self.detail.setObjectName("muted")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        choose.addWidget(self.detail, 1)
        right_box.addLayout(choose)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([640, 640])
        body.addWidget(split, 3)

        # progress and log of the running scan (not shown in the scan windows)
        line = QHBoxLayout()
        self.state = QLabel("idle")
        self.state.setObjectName("cardTitle")
        self.state.setMinimumWidth(170)
        line.addWidget(self.state)
        self.progress = QProgressBar()
        self.progress.setFormat("%v of %m points")
        line.addWidget(self.progress, 1)
        body.addLayout(line)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.note)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(130)
        self.log.setMaximumBlockCount(2000)
        self.log.setStyleSheet("font-family:Consolas,'Courier New'; font-size:8.5pt; background:#ffffff;")
        body.addWidget(self.log, 1)
        self.setCentralWidget(page)
        self.resize(1320, 860)
        self.statusBar().showMessage("Live file: %s" % LIVE_FILE)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(500)

    @staticmethod
    def _caption(text):
        caption = QLabel(text)
        caption.setObjectName("muted")
        caption.setWordWrap(True)
        return caption

    # ---- messages from the scan windows ----------------------------------------
    def message(self, text):
        """ "bind:<id>|<title>": a scan window opened and owns this viewer; "close:<id>": it was closed;
        anything else: come to the front."""
        log.info("message: %s   (windows bound before: %s)", text, self.owners)
        if text.startswith("bind:"):
            ident, _, title = text[5:].partition("|")
            self.closing.stop()
            if ident not in self.owners:
                self.owners.append(ident)
            self.owner.setText("Bound to the window: %s" % (title or ident))
            self.setWindowTitle("ANTARES - Data viewer - %s" % (title or ident))
            if not self.follow.isChecked():
                self.follow.setChecked(True)
        elif text.startswith("close:"):
            if text[6:] in self.owners:
                self.owners.remove(text[6:])
                if not self.owners:                     # the last scan window that used this viewer is closed
                    self.closing.start(1200)
                else:
                    self.owner.setText("Bound to the window: %s" % self.owners[-1])
            return
        single_instance.bring_to_front(self)

    def closeEvent(self, event):
        log.info("viewer window closed (%s; windows still bound: %s)",
                 "its scan window was closed" if not self.owners and self.sender() is self.closing
                 else "by the user or the system", self.owners)
        super(ViewerWindow, self).closeEvent(event)

    def _set_state(self, state, message=None):
        self.state.setText(str(state).upper())
        if message is not None:
            self.note.setText(message)

    # ---- data ------------------------------------------------------------
    def _clear(self):
        self.points = []
        self.overview.clear()
        self.spectrum.clear()
        self.number.blockSignals(True)
        self.number.setRange(0, 0)
        self.number.blockSignals(False)
        self.detail.setText("")

    def _add(self, record):
        self.points.append(record)
        if not record.get("show_spectrum"):             # a test run is one spectrum, not a scan curve
            self.overview.add(record)
        self.number.blockSignals(True)
        self.number.setRange(1, len(self.points))
        self.number.blockSignals(False)
        if self.last.isChecked() or len(self.points) == 1:
            self.number.blockSignals(True)
            self.number.setValue(len(self.points))
            self.number.blockSignals(False)
            self._show_point(len(self.points))

    def _show_point(self, number):
        if not 1 <= number <= len(self.points):
            return
        record = self.points[number - 1]
        counts = record.get("spectrum") or []
        axis = record.get("axis") or []
        if len(axis) != len(counts):
            axis = list(range(len(counts)))
        self.spectrum.set_curve("counts", axis, counts, "Kinetic energy (eV)")
        parts = ["point %d of %d" % (number, len(self.points))]
        for key, text in (("position", "sample position %s"), ("region", "region %s"), ("x", "%s"), ("y", "y %s"),
                          ("total", "total %s")):
            if record.get(key) is not None:
                value = record[key]
                shown = "%.6g" % value if isinstance(value, float) else str(value)
                parts.append((record.get("x_label", "x") + " " + shown) if key == "x" else text % shown)
        if not counts:
            parts.append("no spectrum in this point")
        self.detail.setText("    ".join(parts))

    # ---- live file ---------------------------------------------------------
    def _follow_changed(self, on):
        if on:                                          # start again from the beginning of the live file
            self.offset, self.rest = 0, b""
            self._clear()
            self.header.setText("Waiting for a scan.")

    def _poll(self):
        if not self.follow.isChecked():
            return
        try:
            size = os.path.getsize(LIVE_FILE)
        except OSError:
            return
        if size < self.offset:                          # a new scan emptied the file
            self.offset, self.rest = 0, b""
        if size == self.offset:
            return
        try:
            with open(LIVE_FILE, "rb") as fh:
                fh.seek(self.offset)
                data = fh.read()
        except OSError:
            return
        self.offset += len(data)
        lines = (self.rest + data).split(b"\n")
        self.rest = lines.pop()                         # a line still being written
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            kind = record.pop("type", "point")
            if kind == "log":
                self.log.appendPlainText(str(record.get("line", "")))
            elif kind == "status":
                self._set_state(record.get("state", ""), record.get("message"))
            elif kind == "start":
                if record.get("step", 1) == 1:
                    self.log.clear()
                    self.progress.setMaximum(max(1, int(record.get("total") or 1)))
                    self.progress.setValue(0)
                self._set_state("running" + (" (dry run)" if record.get("dry_run") else ""), "")
                self._clear()
                self.header.setText("%s%s      started %s      %s%s" % (
                    record.get("title", ""), "  (DRY RUN: no data)" if record.get("dry_run") else "",
                    record.get("started", ""), "RUNNING",
                    "" if record.get("saved") or record.get("dry_run") else "      (test run: not saved)"))
            elif kind == "end":
                text = self.header.text().replace("RUNNING", str(record.get("state", "")).upper())
                if record.get("result_file"):
                    text += "      saved: %s" % record["result_file"]
                self.header.setText(text)
            else:
                done = record.pop("_done", None)
                if done is not None:
                    self.progress.setValue(int(done))
                self._add(record)

    # ---- saved results -------------------------------------------------------
    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a saved result", RESULTS, "Scan results (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            points = content["points"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Open a saved result", "Cannot read this file:\n%s" % exc)
            return
        self.follow.setChecked(False)
        self._clear()
        self.last.setChecked(False)
        for record in points:
            self._add(record)
        self.header.setText("%s      %s .. %s      %s      file: %s" % (
            content.get("title", ""), content.get("started", ""), content.get("finished", ""),
            str(content.get("state", "")).upper(), os.path.basename(path)))
