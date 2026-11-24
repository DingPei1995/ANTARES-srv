# -*- coding: utf-8 -*-
"""
The Data viewer: a program of its own (Data_Viewer.pyw).

It never talks to Tango. It reads files only:
  scan_results/_live/live.jsonl   the records of the running scan, test run or monitor (followed live)
  scan_results/_live/*.npy        the 2D analyser cuts named by those records (acquisition/livedata.py)
  scan_results/*.json (+ .npz)    saved results (button "Open a saved result...")

Because it is a separate process with its own memory, large data cannot slow the control windows
down; closing it never affects a scan.

Layout
  right   the analyser CUT of one point: angle (horizontal) x kinetic energy (vertical). While a point
          is integrating, the cut is reloaded about once a second and grows with the integration time.
          "always the last point" follows the running point; any other point can be chosen.
  left    depends on the scan ("view" in the start record):
          map     Map (DeflX) / photon-energy scan: CONSTANT-ENERGY map, angle x scanned value, at the
                  energy chosen with the spin box / slider (or by clicking on the cut), integrated over
                  the width. For an hv scan the energy can be taken relative to hv (E_kin - hv).
          raster  SPEM / focus scan: image of the total intensity of every point; click a pixel to see
                  its cut on the right.
          cut     analyser test run: the spectrum (sum over the angles).
          curve   other scans (beamline alignment...): the curves against the scanned value.
  below   progress, state and log of the running scan (they are not shown in the scan windows).
Under each image: Min% / Max% / Gamma / Clip of its colour scale, as in ARPES viewer (ui/imageview.py).
Right-click on the cut: the integrated EDC (the cut summed over all angles) instead, and back.

A scan window opens this program when it opens and closes it when it closes ("bound" window):
messages "bind:<id>|<title>" and "close:<id>" (runtime/single_instance.py).
"""
import json
import logging
import os

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                             QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider, QSpinBox, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)

from acquisition import livedata
from runtime import single_instance

from .imageview import COLOUR_TABLES, DEFAULT_TABLE, ImageView, LevelBar
from .plot import PlotWidget

np = livedata.np
log = logging.getLogger("antares.viewer")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "scan_results")
LIVE_DIR = os.path.join(RESULTS, "_live")
LIVE_FILE = os.path.join(LIVE_DIR, "live.jsonl")
VIEWS = ("curve", "map", "raster", "cut")
ENERGY_LABEL = "Kinetic energy (eV)"
ANGLE_LABEL = "Angle (deg)"


def guess_view(points):
    """View of a saved result written before the "view" key existed."""
    if any("ix" in p for p in points):
        return "raster"
    if any(p.get("cut") for p in points) and len({p.get("x") for p in points}) > 1:
        return "map"
    if any(p.get("show_spectrum") for p in points):
        return "cut"
    return "curve"


class ViewerWindow(QMainWindow):
    def __init__(self):
        super(ViewerWindow, self).__init__()
        self.setWindowTitle("ANTARES - Data viewer")
        self.points, self.offset, self.rest, self.head = [], 0, b"", b""
        self.view, self.npz, self.cache = "curve", None, {}
        self.frame_point = None                         # number of the point whose full-size frame is shown
        self.owners = []                                # ids of the scan windows that opened this viewer
        self.closing = QTimer(self)                     # the bound scan window was closed: close a moment later,
        self.closing.setSingleShot(True)                # unless another scan window binds this viewer meanwhile
        self.closing.timeout.connect(self.close)
        self.map_timer = QTimer(self)                   # the constant-energy map is rebuilt at most ~3 times a second
        self.map_timer.setSingleShot(True)
        self.map_timer.timeout.connect(self._draw_left)
        page = QWidget()
        page.setObjectName("page")
        body = QVBoxLayout(page)
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(8)

        row = QHBoxLayout()
        self.follow = QCheckBox("Follow the running scan")
        self.follow.setChecked(True)
        self.follow.setToolTip("Shows what the Data acquisition program (or the monitor) is measuring now.")
        self.follow.toggled.connect(self._follow_changed)
        row.addWidget(self.follow)
        self.beamline = QCheckBox("Follow the beamline scan (COOX)")
        self.beamline.setToolTip("Shows the scan running NOW on the beamline (a Map or a SPEM image started from "
                                 "COOX, made by the ScanServer; or single analyser acquisitions). A separate "
                                 "read-only program (tools/beamline_follow.py) reads it: nothing is sent, nothing "
                                 "saved here. It pauses while the Data acquisition program runs a scan of its own.")
        self.beamline.toggled.connect(self._beamline_toggled)
        row.addWidget(self.beamline)
        self.beamline_state = QLabel("")
        self.beamline_state.setObjectName("muted")
        row.addWidget(self.beamline_state)
        open_file = QPushButton("Open a saved result...")
        open_file.clicked.connect(self._open)
        row.addWidget(open_file)
        row.addSpacing(16)
        row.addWidget(QLabel("Colours"))
        self.table = QComboBox()
        self.table.addItems(list(COLOUR_TABLES))
        self.table.setCurrentText(DEFAULT_TABLE)
        self.table.currentTextChanged.connect(self._set_table)
        row.addWidget(self.table)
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
        split.addWidget(self._left_panel())
        split.addWidget(self._right_panel())
        split.setSizes([660, 660])
        body.addWidget(split, 4)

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
        self.log.setMinimumHeight(110)
        self.log.setMaximumBlockCount(2000)
        self.log.setStyleSheet("font-family:Consolas,'Courier New'; font-size:8.5pt; background:#ffffff;")
        body.addWidget(self.log, 1)
        self.setCentralWidget(page)
        self.resize(1360, 920)
        self.statusBar().showMessage("Live file: %s" % LIVE_FILE)
        if np is None:
            self.header.setText("numpy is not installed: the 2D cuts cannot be shown (curves only).")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(500)

    # ---- layout ---------------------------------------------------------------
    @staticmethod
    def _caption(text):
        caption = QLabel(text)
        caption.setObjectName("muted")
        caption.setWordWrap(True)
        return caption

    def _left_panel(self):
        left = QWidget()
        box = QVBoxLayout(left)
        box.setContentsMargins(0, 0, 0, 0)
        self.left_caption = self._caption("")
        box.addWidget(self.left_caption)
        self.stack = QStackedWidget()
        self.curve = PlotWidget()                       # curve / cut views
        self.stack.addWidget(self.curve)
        map_page = QWidget()                            # map view
        map_box = QVBoxLayout(map_page)
        map_box.setContentsMargins(0, 0, 0, 0)
        self.map = ImageView("The constant-energy map appears when the first cuts arrive.")
        self.map.clicked.connect(self._map_clicked)
        map_box.addWidget(self.map, 1)
        map_box.addWidget(LevelBar(self.map))
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Energy"))
        self.energy = QDoubleSpinBox()
        self.energy.setDecimals(3)
        self.energy.setRange(-10000.0, 10000.0)
        self.energy.setSuffix(" eV")
        self.energy.setKeyboardTracking(False)
        self.energy.valueChanged.connect(self._energy_changed)
        controls.addWidget(self.energy)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.valueChanged.connect(self._slider_moved)
        controls.addWidget(self.slider, 1)
        controls.addWidget(QLabel("width"))
        self.width = QDoubleSpinBox()
        self.width.setDecimals(3)
        self.width.setRange(0.0, 50.0)
        self.width.setSingleStep(0.01)
        self.width.setValue(0.05)
        self.width.setSuffix(" eV")
        self.width.setToolTip("Energy window integrated around the chosen energy (0 = the nearest energy step).")
        self.width.valueChanged.connect(lambda _v: self._schedule_map())
        controls.addWidget(self.width)
        self.scale = QComboBox()
        self.scale.addItems(["E kinetic", "E kinetic - hv"])
        self.scale.setToolTip("Photon energy scan: take the energy relative to hv, so that a band at a fixed "
                              "binding energy stays at the same value for every hv.")
        self.scale.currentIndexChanged.connect(self._scale_changed)
        controls.addWidget(self.scale)
        self.group = QComboBox()
        self.group.setToolTip("Several sample positions or regions: the map is made of one of them.")
        self.group.currentIndexChanged.connect(lambda _i: self._schedule_map())
        controls.addWidget(self.group)
        map_box.addLayout(controls)
        self.stack.addWidget(map_page)
        raster_page = QWidget()                         # raster view
        raster_box = QVBoxLayout(raster_page)
        raster_box.setContentsMargins(0, 0, 0, 0)
        self.raster = ImageView("The image appears when the first points arrive.")
        self.raster.clicked.connect(self._raster_clicked)
        raster_box.addWidget(self.raster, 1)
        raster_box.addWidget(LevelBar(self.raster))
        self.stack.addWidget(raster_page)
        box.addWidget(self.stack, 1)
        return left

    def _right_panel(self):
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._caption("Analyser cut of one point: angle x kinetic energy. While a point is "
                                    "measured the cut grows with the integration time. Click on the cut to "
                                    "choose the energy of the map. Right-click: integrated EDC / cut."))
        self.right = QStackedWidget()
        cut_page = QWidget()
        cut_box = QVBoxLayout(cut_page)
        cut_box.setContentsMargins(0, 0, 0, 0)
        self.cut = ImageView("The cut of the running point appears here.")
        self.cut.clicked.connect(self._cut_clicked)
        cut_box.addWidget(self.cut, 1)
        cut_box.addWidget(LevelBar(self.cut))
        self.right.addWidget(cut_page)
        self.edc = PlotWidget()                         # the cut summed over all angles
        self.right.addWidget(self.edc)
        for widget in (self.cut, self.edc):
            widget.setContextMenuPolicy(Qt.CustomContextMenu)
            widget.customContextMenuRequested.connect(lambda pos, w=widget: self._right_menu(w, pos))
        box.addWidget(self.right, 1)
        choose = QHBoxLayout()
        choose.addWidget(QLabel("Point"))
        self.number = QSpinBox()
        self.number.setRange(0, 0)
        self.number.valueChanged.connect(self._number_changed)
        choose.addWidget(self.number)
        self.last = QCheckBox("always the last point")
        self.last.setChecked(True)
        self.last.toggled.connect(lambda on: on and self.points and self._select(len(self.points)))
        choose.addWidget(self.last)
        self.detail = QLabel("")
        self.detail.setObjectName("muted")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        choose.addWidget(self.detail, 1)
        box.addLayout(choose)
        return right

    def _set_table(self, name):
        for view in (self.cut, self.map, self.raster):
            view.set_table(name)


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
        if self.beamline.isChecked():
            self._stop_follower()
        super(ViewerWindow, self).closeEvent(event)

    # ---- the beamline follower (a separate read-only process) -------------------
    def _follower_status(self):
        try:
            with open(os.path.join(LIVE_DIR, "follower.json"), "r", encoding="utf-8") as fh:
                status = json.load(fh)
        except (OSError, ValueError):
            return None
        if status.get("state") != "error" and not livedata.pid_alive(status.get("pid")):
            return None
        return status

    def _beamline_toggled(self, on):
        if on:
            self.follow.setChecked(True)                # its records arrive through the live file
            status = self._follower_status()
            if status is None or status.get("state") == "error":
                self._start_follower()
            self.beamline_state.setText("starting...")
        else:
            self._stop_follower()
            self.beamline_state.setText("")

    def _start_follower(self):
        import subprocess
        import sys
        try:
            os.remove(os.path.join(LIVE_DIR, "follower.json"))
        except OSError:
            pass
        args = [sys.executable, os.path.join(ROOT, "tools", "beamline_follow.py"), "--until-pid", str(os.getpid())]
        flags = 0x08000000 if os.name == "nt" else 0           # CREATE_NO_WINDOW
        try:
            subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags)
            log.info("beamline follower started")
        except OSError as exc:
            self.beamline_state.setText("not started: %s" % exc)

    def _stop_follower(self):
        try:
            os.makedirs(LIVE_DIR, exist_ok=True)
            with open(os.path.join(LIVE_DIR, "follower.stop"), "w") as fh:
                fh.write("stop")
            log.info("beamline follower asked to stop")
        except OSError:
            pass

    def _show_follower(self):
        if not self.beamline.isChecked():
            return
        status = self._follower_status()
        if status is None:
            self.beamline_state.setText("starting...")
            return
        text = {"following": "following", "paused": "PAUSED", "waiting": "waiting for a scan",
                "error": "ERROR"}.get(status.get("state"), str(status.get("state")))
        self.beamline_state.setText("%s  (%s)" % (text, status.get("updated", "")))
        self.beamline_state.setToolTip(str(status.get("message", "")))
        if status.get("state") == "error":
            self.note.setText("Beamline follower: %s" % status.get("message"))

    def _set_state(self, state, message=None):
        self.state.setText(str(state).upper())
        if message is not None:
            self.note.setText(message)

    # ---- data ------------------------------------------------------------------
    def _set_view(self, view):
        self.view = view if view in VIEWS else "curve"
        self.stack.setCurrentIndex({"curve": 0, "cut": 0, "map": 1, "raster": 2}[self.view])
        self.left_caption.setText({
            "curve": "Scan: the measured values against the scanned value.",
            "cut": "Test run: the spectrum (sum of the cut over the angles).",
            "map": "Constant-energy map: angle x scanned value at the chosen energy (integrated over the width).",
            "raster": "Image: total intensity of every point (X slow, horizontal / Y fast, vertical). "
                      "Click a pixel to see its cut."}[self.view])
        self._hv = False
        self.scale.setVisible(False)

    def _clear(self):
        self.points, self.cache, self.frame_point = [], {}, None
        if self.npz is not None:
            try:
                self.npz.close()
            except Exception:
                pass
        self.npz = None
        self.curve.clear()
        self.map.clear()
        self.raster.clear()
        self.cut.clear()
        self.group.blockSignals(True)
        self.group.clear()
        self.group.blockSignals(False)
        self.group.setVisible(False)
        self.number.blockSignals(True)
        self.number.setRange(0, 0)
        self.number.blockSignals(False)
        self.detail.setText("")
        self._energy_ready = False

    def _load_cut(self, record):
        """The (binned) cut of a point, or None. Cached: a map needs them all again at every redraw."""
        name = record.get("cut")
        if not name or np is None:
            return None
        if name in self.cache:
            return self.cache[name]
        arr = None
        if self.npz is not None:
            try:
                arr = self.npz[name[:-4]]
            except (KeyError, ValueError, OSError):
                arr = None
        else:
            arr = livedata.load_array(os.path.join(LIVE_DIR, name))
        if arr is not None:
            self.cache[name] = arr
        return arr

    def _add(self, record):
        self.points.append(record)
        if self.view in ("curve", "cut"):
            self.curve.add(record)
        number = len(self.points)
        self.number.blockSignals(True)
        self.number.setRange(1, number)
        self.number.blockSignals(False)
        if self.view == "map":
            self._update_groups(record)
            self._schedule_map()
        elif self.view == "raster":
            self._draw_raster()
        if self.last.isChecked() or number == 1:
            self._select(number, from_live=True)

    @staticmethod
    def _group_key(record):
        return (record.get("position"), record.get("region"))

    def _update_groups(self, record):
        key = self._group_key(record)
        keys = [self.group.itemData(i) for i in range(self.group.count())]
        if key not in keys:
            label = "  ".join(t % v for t, v in (("position %s", key[0]), ("region %s", key[1])) if v is not None) \
                or "all points"
            self.group.blockSignals(True)
            self.group.addItem(label, key)
            if self.last.isChecked():
                self.group.setCurrentIndex(self.group.count() - 1)
            self.group.blockSignals(False)
            self.group.setVisible(self.group.count() > 1)
            self._energy_ready = False

    # ---- right: the cut --------------------------------------------------------------
    def _number_changed(self, number):
        if self.last.isChecked() and number != len(self.points):
            self.last.blockSignals(True)
            self.last.setChecked(False)
            self.last.blockSignals(False)
        self._select(number)

    def _select(self, number, from_live=False):
        if not 1 <= number <= len(self.points):
            return
        if self.number.value() != number:
            self.number.blockSignals(True)
            self.number.setValue(number)
            self.number.blockSignals(False)
        record = self.points[number - 1]
        # the last point of a live scan is already shown at full size (its final frame)
        if not (from_live and self.frame_point == number):
            arr = self._load_cut(record)
            if arr is not None:
                self._show_cut(arr, record.get("angles"), record.get("energies"), "point %d" % number)
            elif not record.get("cut"):
                self.cut.clear("No 2D cut for this point" if self.view != "curve" else "This scan has no analyser cut.")
        self._mark_cut(record)
        parts = ["point %d of %d" % (number, len(self.points))]
        for key, text in (("position", "sample position %s"), ("region", "region %s"), ("x", "%s"), ("y", "y %s"),
                          ("total", "total %s")):
            if record.get(key) is not None:
                value = record[key]
                shown = "%.6g" % value if isinstance(value, float) else str(value)
                parts.append((record.get("x_label", "x") + " " + shown) if key == "x" else text % shown)
        self.detail.setText("    ".join(parts))
        if self.view == "map" and self.group.count() > 1:   # the map follows the group of the chosen point
            index = self.group.findData(self._group_key(record))
            if index >= 0 and index != self.group.currentIndex():
                self.group.setCurrentIndex(index)

    def _show_cut(self, arr, angles, energies, title):
        arr = livedata.as_image(arr)
        if arr is None:
            return
        # the array is [angle][energy]: energy goes up, angle goes right
        self.cut.set_data(arr.T, angles, energies, ANGLE_LABEL, ENERGY_LABEL, title)
        self._shown = (energies, title)
        if self.right.currentIndex() == 1:
            self._draw_edc()

    def _draw_edc(self):
        """The cut shown on the right, summed over all its angles (integrated EDC)."""
        data = self.cut.data                            # [energy][angle]
        if data is None or np is None:
            self.edc.clear()
            return
        energies, title = getattr(self, "_shown", (None, ""))
        counts = np.nansum(data, axis=1)
        self.edc.set_curve("EDC, sum over %d angles  (%s)" % (data.shape[1], title),
                           livedata.axis_values(energies, data.shape[0]), [float(v) for v in counts], ENERGY_LABEL)

    def show_edc(self, on):
        """Right panel: True = integrated EDC, False = the 2D cut (also: right-click on it)."""
        self.right.setCurrentIndex(1 if on else 0)
        if on:
            self._draw_edc()

    def _right_menu(self, widget, position):
        menu = QMenu(widget)
        edc = self.right.currentIndex() == 1
        action = menu.addAction("Show the 2D cut" if edc else "Show the integrated EDC (sum over the angles)")
        if menu.exec_(widget.mapToGlobal(position)) is action:
            self.show_edc(not edc)

    def _mark_cut(self, record):
        """Line on the cut at the energy of the map (in the kinetic energy of that point)."""
        if self.view != "map":
            self.cut.set_marker()
            return
        shift = self._shift(record)
        self.cut.set_marker(y=self.energy.value() - shift)

    def _frame(self, record):
        """A frame of the point being measured (or its final full-size image)."""
        number = int(record.get("point") or 0)
        if not self.last.isChecked() and number != self.number.value():
            return                                      # the user looks at another point
        arr = livedata.load_array(os.path.join(LIVE_DIR, record.get("frame") or "frame.npy"))
        if arr is None:
            return
        state = "final" if record.get("final") else "integrating"
        self._show_cut(arr, record.get("angles"), record.get("energies"),
                       "point %d (%s)   total %.4g" % (number, state, record.get("total") or 0.0))
        self.frame_point = number if record.get("final") else None
        if self.view == "map":
            self.cut.set_marker(y=self.energy.value() - (self._shift(self.points[-1]) if self.points else 0.0))

    # ---- left: constant-energy map ---------------------------------------------------
    def _shift(self, record):
        """Energy offset of the map scale for this point: E shown = E kinetic + shift."""
        if getattr(self, "_hv", False) and self.scale.currentIndex() == 1 and record.get("x") is not None:
            return -float(record["x"])
        return 0.0

    def _group_points(self):
        key = self.group.currentData() if self.group.count() else None
        return [p for p in self.points if p.get("cut") and (key is None or self._group_key(p) == tuple(key))]

    def _schedule_map(self, reset_energy=False):
        if reset_energy:
            self._energy_ready = False
        if not self.map_timer.isActive():
            self.map_timer.start(300)

    def _scale_changed(self, _index):
        self._energy_ready = False
        self._schedule_map()

    def _energy_range(self, points):
        """Lowest and highest energy (in the map scale) of the cuts of the group, and the finest step."""
        low = high = step = None
        for p in points:
            spec = p.get("energies")
            if not spec:
                continue
            shift = self._shift(p)
            a, b = spec[0] + shift, spec[0] + spec[1] * (spec[2] - 1) + shift
            low = min(a, b) if low is None else min(low, a, b)
            high = max(a, b) if high is None else max(high, a, b)
            step = abs(spec[1]) if step is None else min(step, abs(spec[1]))
        return low, high, step

    def _draw_left(self):
        if self.view == "map":
            self._draw_map()

    def _draw_map(self):
        if np is None:
            return
        points = self._group_points()
        if not points:
            return
        is_hv = "photon" in str(points[-1].get("x_label", "")).lower()
        if getattr(self, "_hv", False) != is_hv:
            self._hv = is_hv
            self.scale.setVisible(is_hv)
            if is_hv:
                self.scale.blockSignals(True)
                self.scale.setCurrentIndex(1)
                self.scale.blockSignals(False)
        low, high, step = self._energy_range(points)
        if low is None:
            return
        if not getattr(self, "_energy_ready", False) or not low <= self.energy.value() <= high:
            self.energy.blockSignals(True)
            self.energy.setSingleStep(step or 0.01)
            self.energy.setValue(low + 0.8 * (high - low))     # near the Fermi level for a usual window
            self.energy.blockSignals(False)
            self._energy_ready = True
        self._map_range = (low, high)
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(1000 * (self.energy.value() - low) / ((high - low) or 1))))
        self.slider.blockSignals(False)
        energy, half = self.energy.value(), self.width.value() / 2.0
        rows, xs, angles = [], [], None
        for p in sorted(points, key=lambda r: float(r.get("x") or 0.0)):
            arr = self._load_cut(p)
            spec = p.get("energies")
            if arr is None or not spec:
                continue
            arr = livedata.as_image(arr)
            if angles is None:
                angles = p.get("angles") or [0.0, 1.0, arr.shape[0]]
                n_a = arr.shape[0]
            if arr.shape[0] != n_a:
                continue                                # another detector window: not in the same map
            e = np.asarray(livedata.axis_values(spec, arr.shape[1])) + self._shift(p)
            inside = np.abs(e - energy) <= max(half, 1e-9)
            if not inside.any():
                nearest = int(np.argmin(np.abs(e - energy)))
                if abs(e[nearest] - energy) > abs(spec[1]):
                    rows.append(np.full(n_a, np.nan, dtype=np.float32))   # this energy is not in this cut
                    xs.append(float(p.get("x") or 0.0))
                    continue
                inside[nearest] = True
            rows.append(arr[:, inside].mean(axis=1))
            xs.append(float(p.get("x") or 0.0))
        if not rows:
            return
        y_step = (xs[-1] - xs[0]) / (len(xs) - 1) if len(xs) > 1 else 1.0
        label = points[-1].get("x_label") or "scanned value"
        scale = "E - hv" if self._hv and self.scale.currentIndex() == 1 else "E kin"
        self.map.set_data(np.vstack(rows), angles, [xs[0], y_step or 1.0, len(xs)], ANGLE_LABEL, label,
                          "%s = %.3f eV  (width %.3f eV),  %d cuts" % (scale, energy, 2 * half, len(rows)))
        if self.points:
            self._mark_cut(self.points[self.number.value() - 1] if self.number.value() else self.points[-1])

    def _energy_changed(self, _value):
        self._energy_ready = True
        self._schedule_map()

    def _slider_moved(self, value):
        low, high = getattr(self, "_map_range", (None, None))
        if low is None:
            return
        self.energy.setValue(low + (high - low) * value / 1000.0)

    def _map_clicked(self, angle, value):
        points = self._group_points()
        if points:
            best = min(points, key=lambda p: abs(float(p.get("x") or 0.0) - value))
            self.last.setChecked(False)
            self._select(self.points.index(best) + 1)

    def _cut_clicked(self, angle, energy):
        if self.view == "map" and self.points:
            record = self.points[self.number.value() - 1] if self.number.value() else self.points[-1]
            self.energy.setValue(energy + self._shift(record))

    # ---- left: raster image --------------------------------------------------------
    def _draw_raster(self):
        if np is None:
            return
        pts = [p for p in self.points if "ix" in p]
        if not pts:
            return
        nx, ny = int(pts[-1].get("nx") or 1), int(pts[-1].get("ny") or 1)
        image = np.full((ny, nx), np.nan, dtype=np.float32)
        xs, ys = {}, {}
        for p in pts:
            ix, iy = int(p["ix"]), int(p["iy"])
            if 0 <= ix < nx and 0 <= iy < ny:
                image[iy, ix] = float(p.get("total") or 0.0)
                xs[ix], ys[iy] = float(p.get("x") or ix), float(p.get("y") or iy)

        def spec(values, n):
            if len(values) > 1:
                a, b = min(values), max(values)
                step = (values[b] - values[a]) / (b - a)
                return [values[a] - a * step, step or 1.0, n]
            only = list(values)[0]
            return [values[only], 1.0, n]
        self.raster.set_data(image, spec(xs, nx), spec(ys, ny), pts[-1].get("x_label", "X"),
                             pts[-1].get("y_label", "Y"), "total intensity, %d of %d points" % (len(pts), nx * ny))
        self._raster_specs = (spec(xs, nx), spec(ys, ny))

    def _raster_clicked(self, x, y):
        pts = [p for p in self.points if "ix" in p]
        if not pts:
            return
        best = min(pts, key=lambda p: (float(p.get("x") or 0) - x) ** 2 + (float(p.get("y") or 0) - y) ** 2)
        self.last.setChecked(False)
        self._select(self.points.index(best) + 1)
        self.raster.set_marker(x=best.get("x"), y=best.get("y"))

    # ---- live file -------------------------------------------------------------
    def _follow_changed(self, on):
        if on:                                          # start again from the beginning of the live file
            self.offset, self.rest, self.head = 0, b"", b""
            self._clear()
            self.header.setText("Waiting for a scan.")

    def _poll(self):
        self._poll_count = getattr(self, "_poll_count", 0) + 1
        if self._poll_count % 4 == 0:                   # every 2 s: the state of the beamline follower
            self._show_follower()
        if not self.follow.isChecked():
            return
        try:
            size = os.path.getsize(LIVE_FILE)
        except OSError:
            return
        try:
            with open(LIVE_FILE, "rb") as fh:
                head = fh.read(160)                     # the start record of the scan (with its start time)
                if size < self.offset or head[:len(self.head)] != self.head:
                    self.offset, self.rest = 0, b""     # a new scan rewrote the file (it may already be longer)
                if size == self.offset:
                    return
                fh.seek(self.offset)
                data = fh.read()
        except OSError:
            return
        if self.offset == 0:
            self.head = head
        self.offset += len(data)
        lines = (self.rest + data).split(b"\n")
        self.rest = lines.pop()                         # a line still being written
        frame = None
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            kind = record.pop("type", "point")
            if kind == "frame":
                frame = record                          # only the newest frame of this batch is drawn
                continue
            if frame is not None and kind == "point":   # a point closes the frames before it
                self._frame(frame)
                frame = None
            self._handle(kind, record)
        if frame is not None:
            self._frame(frame)

    def _handle(self, kind, record):
        if kind == "log":
            self.log.appendPlainText(str(record.get("line", "")))
        elif kind == "status":
            self._set_state(record.get("state", ""), record.get("message"))
        elif kind == "start":
            if record.get("step", 1) == 1:
                self.log.clear()
                self.progress.setMaximum(max(1, int(record.get("total") or 1)))
                self.progress.setValue(0)
            self._set_state("running" + (" (dry run)" if record.get("dry_run") else ""),
                            "This is a dry run (an old one: dry runs no longer come here): it has no data. To see "
                            "the scan running on the beamline, tick 'Follow the beamline scan (COOX)'."
                            if record.get("dry_run") else "")
            self._clear()
            self._set_view(record.get("view") or "curve")
            self.last.setChecked(True)                  # a new scan: follow its running point
            self.header.setText("%s%s      started %s      %s%s" % (
                record.get("title", ""), "  (DRY RUN: no data)" if record.get("dry_run") else "",
                record.get("started", ""), "RUNNING",
                "" if record.get("saved") or record.get("dry_run") else
                "      (followed from the beamline, read only: the data are saved by COOX / the ScanServer, not "
                "here)" if record.get("followed") else
                "      (read-only monitor: nothing saved here)" if record.get("scan") == "monitor"
                else "      (test run: not saved)"))
        elif kind == "end":
            text = self.header.text().replace("RUNNING", str(record.get("state", "")).upper())
            if record.get("result_file"):
                text += "      saved: %s" % record["result_file"]
            self.header.setText(text)
        else:
            done = record.pop("_done", None)
            if done is not None:
                if int(done) > self.progress.maximum():    # the monitor does not know the number of points
                    self.progress.setMaximum(int(done))
                self.progress.setValue(int(done))
            self._add(record)

    # ---- saved results -------------------------------------------------------
    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a saved result", RESULTS, "Scan results (*.json)")
        if path:
            self.open_result(path)

    def open_result(self, path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            points = content["points"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Open a saved result", "Cannot read this file:\n%s" % exc)
            return
        self.follow.blockSignals(True)
        self.follow.setChecked(False)
        self.follow.blockSignals(False)
        self._clear()
        if content.get("cuts_file") and np is not None:
            try:
                self.npz = np.load(os.path.join(os.path.dirname(path), content["cuts_file"]), allow_pickle=False)
            except (OSError, ValueError):
                self.npz = None
        self._set_view(content.get("view") or guess_view(points))
        self.last.setChecked(False)
        for record in points:
            self._add(record)
        if points:
            self._select(len(points))
        self._draw_left()
        self.header.setText("%s      %s .. %s      %s      file: %s%s" % (
            content.get("title", ""), content.get("started", ""), content.get("finished", ""),
            str(content.get("state", "")).upper(), os.path.basename(path),
            "" if self.npz is not None or not any(p.get("cut") for p in points) else "   (2D cuts not found)"))
