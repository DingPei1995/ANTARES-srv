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
          map     Map (DeflX) / photon-energy scan: CONSTANT-ENERGY map, scanned value (across) x angle (up),
                  as ARPES viewer's constant-energy contour, at the
                  energy chosen with the spin box / slider (or by clicking on the cut), integrated over
                  the width. For an hv scan the energy can be taken relative to hv (E_kin - hv).
          raster  SPEM / focus scan: image of the total intensity of every point; click a pixel to see
                  its cut on the right. Drawn as ARPES viewer draws ANTARES spatial scans
                  (spatial_orientation()): ST / PIX across, SZ / PIY up; ST, SZ and PIX reversed; a Focus scan
                  with its optic (ZP S / CAP S) vertical.
          cut     analyser test run: the spectrum (sum over the angles).
          curve   other scans (beamline alignment...): the curves against the scanned value; a Beamline scan
                  (staff): one curve per detector ("series").
          A 2D Beamline scan draws one of its detectors (the "Image of" box under the image; the scan's choice first).
  below   progress, state and log of the running scan (they are not shown in the scan windows).
Under each image: Min% / Max% / Gamma / Clip of its colour scale, as in ARPES viewer (ui/imageview.py).
Right-click on the cut: the integrated EDC (the cut summed over all angles) instead, and back.
The detector axis along the slit is labelled as the analyser names it (XScaleName, in the point record as
"angle_label"): "Angle (deg)", or "Position along slit (mm)" in a spatial lens mode (L4MSpat5).

A scan window opens this program when it opens and closes it when it closes ("bound" window):
messages "bind:<id>|<title>" and "close:<id>" (runtime/single_instance.py).
"""
import json
import logging
import os
import time

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                             QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider, QSpinBox, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)

from acquisition import livedata
from runtime import single_instance

from .imageview import DEFAULT_TABLE, TABLE_NAMES, ImageView, LevelBar
from .plot import PlotWidget

np = livedata.np
log = logging.getLogger("antares.viewer")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "scan_results")
LIVE_DIR = os.environ.get("ANTARES_LIVE_DIR") or os.path.join(RESULTS, "_live")   # as acquisition/engine.py
LIVE_FILE = os.path.join(LIVE_DIR, "live.jsonl")
VIEWS = ("curve", "map", "raster", "cut", "single_cut")
ENERGY_LABEL = "Kinetic energy (eV)"
ANGLE_LABEL = livedata.ANGLE_AXIS      # the detector axis along the slit; "Position along slit (mm)" in a spatial
#                                       lens mode (the record's "angle_label", livedata.slit_axis_label)


#: As ARPES viewer (loader/beamlines/antares.py, ANTARES_REVERSED), which draws ANTARES spatial scans the way the
#: beamline's own software does: ST and PIX run large to small left to right, SZ small to large going down, PIY up.
REVERSED = {"st": True, "sz": True, "pix": True, "piy": False}
HORIZONTAL, VERTICAL = ("st", "pix"), ("sz", "piy")
FOCUS_OPTICS = ("ZP S", "CAP S")                        # a Focus scan's slow axis: drawn VERTICAL (owner 2026-12-16)


def stage_of(label):
    """"st" / "sz" / "pix" / "piy" for the axis label of a scan ("S-T", "PI X", "PI Y (um)" ...), else None."""
    text = str(label or "").split("(")[0].strip().lower()
    for ch in " -_./":
        text = text.replace(ch, "")
    return text if text in REVERSED else None


def spatial_orientation(x_label, y_label=None):
    """(swap, invert_x, invert_y) for a scan of x_label (and y_label), as ARPES viewer's
    antares_spatial_orientation: swap when x is the vertical stage; inversions of the screen axes. A line scan
    (no y) along ST / PIX is drawn reversed. Anything else: (False, False, False)."""
    if y_label is not None and str(x_label or "").split("(")[0].strip() in FOCUS_OPTICS:
        return True, False, False                       # a Focus scan: the optic (ZP S / CAP S) drawn vertical
    s1, s2 = stage_of(x_label), stage_of(y_label)
    if y_label is None:
        return False, bool(s1 in HORIZONTAL and REVERSED[s1]), False
    if s1 in HORIZONTAL and s2 in VERTICAL:
        return False, REVERSED[s1], REVERSED[s2]
    if s1 in VERTICAL and s2 in HORIZONTAL:
        return True, REVERSED[s2], REVERSED[s1]
    return False, False, False


_MOTORS = None
GOTO_TIP = ("Move the motors to the point chosen on the image (click a pixel; e.g. the best focus: ZP S / CAP S, the "
            "best SPEM point: S-T, S-Z or PI X, PI Y). Data acquisition asks first and checks limits and "
            "anti-collision; this viewer moves nothing itself. Not while a scan runs.")


def _scan_config():
    try:
        with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def drag_requests(x_label, y_label, a, b, config=None):
    """What a rectangle drawn on a SPEM image can fill in a scan window (owner, 2026-12-16): [(menu text, request)].
    a, b: the corners (scan x, scan y). request {"kind": "spem", "values": {...}} - the SPEM of the same image type
    (fine: PI X x PI Y, rough: S-T x S-Z) over the rectangle; {"kind": "focus", "values": {...}} - a Focus scan along
    the longer side of the drag (its fast axis, a Focus 'Fast axis' choice), the other piezo axis fixed at the middle.
    Nothing moves: Data acquisition fills its form."""
    config = config if config is not None else _scan_config()
    out = []
    span = {x_label: sorted((float(a[0]), float(b[0]))), y_label: sorted((float(a[1]), float(b[1])))}
    modes = config.get("spem") or {"rough": {"x": "S-T", "y": "S-Z"}, "fine": {"x": "PI X", "y": "PI Y"}}
    for mode, spec in modes.items():
        if {spec.get("x"), spec.get("y")} == {x_label, y_label}:
            values = {"mode": mode}
            for key in ("x", "y"):
                values[key + "_from"] = float("%.6g" % span[spec[key]][0])
                values[key + "_to"] = float("%.6g" % span[spec[key]][1])
            out.append(("SPEM (%s) over this rectangle: %s %.6g .. %.6g, %s %.6g .. %.6g" % (
                mode, spec["x"], values["x_from"], values["x_to"], spec["y"], values["y_from"], values["y_to"]),
                {"kind": "spem", "values": values}))
    axes = list(config.get("focus_y_axes") or ["S-Z", "PI X", "PI Y"])
    order = sorted((x_label, y_label), key=lambda n: -(span[n][1] - span[n][0]))   # the longer side first
    line = next((n for n in order if n in axes), None)
    if line is not None:
        other = y_label if line == x_label else x_label
        values = {"y_axis": line, "y_from": float("%.6g" % span[line][0]), "y_to": float("%.6g" % span[line][1])}
        text = "Focus scan along %s %.6g .. %.6g" % (line, values["y_from"], values["y_to"])
        fixed = {"PI X": "pix_fixed", "PI Y": "piy_fixed"}.get(other)
        if fixed:
            values[fixed] = float("%.6g" % ((span[other][0] + span[other][1]) / 2.0))
            text += " (%s fixed at %.6g)" % (other, values[fixed])
        else:
            text += " (%s stays where it is)" % other
        out.append((text, {"kind": "focus", "values": values}))
    return out


def box_request(scan_id, x_label, y_label, a, b, config=None):
    """The next region of the same scan from a box (owner 2026-12-16: SPEM and Focus alike): {"kind", "values"} or
    None. A SPEM: its image type (fine PI X x PI Y / rough S-T x S-Z) over the box; a Focus scan: the optic's range
    (X) and the range across the beam (Y)."""
    config = config if config is not None else _scan_config()
    lo_x, hi_x = sorted((float(a[0]), float(b[0])))
    lo_y, hi_y = sorted((float(a[1]), float(b[1])))
    if scan_id == "focus":
        values = {"x_from": float("%.6g" % lo_x), "x_to": float("%.6g" % hi_x), "y_from": float("%.6g" % lo_y),
                  "y_to": float("%.6g" % hi_y)}
        if y_label in (config.get("focus_y_axes") or ["S-Z", "PI X", "PI Y"]):
            values["y_axis"] = y_label
        return {"kind": "focus", "values": values}
    for text, request in drag_requests(x_label, y_label, a, b, config):
        if request["kind"] == "spem":
            return request
    return None


def line_request(x_label, y_label, a, b, config=None):
    """A Focus scan along a line drawn on a SPEM (owner 2026-12-16: its two ends; the line horizontal or vertical,
    ImageView): the axis along it is the fast axis, from the first end to the second; the other piezo axis fixed at
    the line's value (its middle, for a line not quite straight). None: not possible."""
    config = config if config is not None else _scan_config()
    ends = {x_label: (float(a[0]), float(b[0])), y_label: (float(a[1]), float(b[1]))}
    axes = list(config.get("focus_y_axes") or ["S-Z", "PI X", "PI Y"])
    order = sorted((x_label, y_label), key=lambda n: -abs(ends[n][1] - ends[n][0]))
    line = next((n for n in order if n in axes), None)
    if line is None:
        return None
    other = y_label if line == x_label else x_label
    values = {"y_axis": line, "y_from": float("%.6g" % ends[line][0]), "y_to": float("%.6g" % ends[line][1])}
    fixed = {"PI X": "pix_fixed", "PI Y": "piy_fixed"}.get(other)
    if fixed:
        values[fixed] = float("%.6g" % ((ends[other][0] + ends[other][1]) / 2.0))
    return {"kind": "focus", "values": values}


def _motor_axes():
    """The motors of config/acquisition.json (read once): the axes a "Go to" may name."""
    global _MOTORS
    if _MOTORS is None:
        try:
            with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
                _MOTORS = set(json.load(fh)["motors"]["axes"])
        except (OSError, ValueError, KeyError):
            _MOTORS = set()
    return _MOTORS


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
    def print_page(self):
        """Print / PDF of what the viewer shows (widgets/printing.py), titled with the scan or file shown."""
        from widgets import printing
        shown = (self.header.text() if hasattr(self, "header") and hasattr(self.header, "text") else "") or "Data viewer"
        return printing.print_window(self, None, "Data viewer - %s" % shown.split("\n")[0][:80], "Data viewer")

    def __init__(self):
        super(ViewerWindow, self).__init__()
        self.setWindowTitle("ANTARES - Data viewer")
        self.points, self.offset, self.rest, self.head = [], 0, b"", b""
        self._skip_dry = False                          # inside an old dry run of the live file: not shown
        self.view, self.npz, self.cache = "curve", None, {}
        self.frame_point = None                         # number of the point whose full-size frame is shown
        self.owners = []                                # ids of the scan windows that opened this viewer
        self.closing = QTimer(self)                     # the bound scan window was closed: close a moment later,
        self.closing.setSingleShot(True)                # unless another scan window binds this viewer meanwhile
        self.closing.timeout.connect(self.close)
        self.raster_timer = QTimer(self)                # SPEM / Focus image: redrawn at most ~3 times a second
        self.raster_timer.setSingleShot(True)
        self.raster_timer.setInterval(350)
        self.raster_timer.timeout.connect(self._raster_tick)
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
        open_file = QPushButton("Open a saved result...")
        open_file.clicked.connect(self._open)
        row.addWidget(open_file)
        print_button = QPushButton("Print / PDF...")       # owner 2026-12-16 (widgets/printing.py)
        print_button.setToolTip("Print the image and the curves shown, with the scan's information and log, or save "
                                "them as PDF  (Ctrl+P)")
        print_button.clicked.connect(self.print_page)
        row.addWidget(print_button)
        from PyQt5.QtGui import QKeySequence
        from PyQt5.QtWidgets import QShortcut
        QShortcut(QKeySequence.Print, self, activated=self.print_page)
        row.addSpacing(16)
        row.addWidget(QLabel("Colours"))
        self.table = QComboBox()
        self.table.addItems(TABLE_NAMES)                # ours, then every colour map of ARPES viewer
        self.table.setMaxVisibleItems(20)
        self.table.setCurrentText(DEFAULT_TABLE)
        self.table.currentTextChanged.connect(self._set_table)
        row.addWidget(self.table)
        self.flip = QCheckBox("Flip")
        self.flip.setToolTip("The colour map reversed (as Flip in ARPES viewer).")
        self.flip.toggled.connect(lambda _on: self._set_table(self.table.currentText()))
        row.addWidget(self.flip)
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
        self.left_widget = self._left_panel()
        split.addWidget(self.left_widget)
        self.right_widget = self._right_panel()
        split.addWidget(self.right_widget)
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
        self.stop_button = QPushButton("STOP SCAN")
        self.stop_button.setObjectName("stop")
        self.stop_button.setToolTip("Stops the running scan, as STOP SCAN of the Data acquisition program (axes stay "
                                    "where they are, the analyser is asked to stop).")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop_scan)
        line.addWidget(self.stop_button)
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

    def _aspect_box(self, view):
        """"Fix axis ratio 1:1" of the left image (map / raster): the two checkboxes follow each other."""
        box = QCheckBox("Fix axis ratio 1:1")
        box.setToolTip("A unit of the horizontal axis as long on the screen as a unit of the vertical axis (the "
                       "picture keeps its true shape). Off: the picture fills the window.")
        boxes = self.__dict__.setdefault("aspect_boxes", [])
        boxes.append(box)

        def toggled(on):
            for other in boxes:
                if other.isChecked() != on:
                    other.setChecked(on)
            for image in (self.map, self.raster):
                image.set_equal_aspect(on)
        box.toggled.connect(toggled)
        return box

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
        self.map_goto = self._goto_button()
        controls.addWidget(self.map_goto)
        controls.addWidget(self._aspect_box(self.map))
        map_box.addLayout(controls)
        self.stack.addWidget(map_page)
        raster_page = QWidget()                         # raster view
        raster_box = QVBoxLayout(raster_page)
        raster_box.setContentsMargins(0, 0, 0, 0)
        self.raster = ImageView("The image appears when the first points arrive.")
        self.raster.clicked.connect(self._raster_clicked)
        self.raster.dragged.connect(self._drawn)       # a box / a line, drawn only with its button (below)
        raster_box.addWidget(self.raster, 1)
        raster_row = QHBoxLayout()
        self.image_of = QComboBox()                     # Beamline scan: which detector is drawn
        self.image_of.setToolTip("Several detectors were read at every point (Beamline scan): the one drawn. "
                                 "The scan's choice first.")
        self.image_of.setVisible(False)
        self.image_of.currentIndexChanged.connect(lambda _i: self._draw_raster())
        raster_row.addWidget(self.image_of)
        raster_row.addWidget(LevelBar(self.raster), 1)
        # the next scan from the image (owner 2026-12-16): one button per tool, never hidden in a menu; a click on the
        # image stays the cursor unless a tool is chosen. Draw -> "Send parameters to scan" -> the scan window
        self.box_button = QPushButton("Next region (box)")
        self.box_button.setToolTip("Draw a box on the image: the next scan of the same kind (SPEM: its X / Y ranges; "
                                   "Focus: the optic's range and the range across the beam). Then 'Send parameters "
                                   "to scan' fills that window in Data acquisition and shows it (nothing moves).")
        self.box_button.clicked.connect(lambda: self._tool_clicked("box"))
        raster_row.addWidget(self.box_button)
        self.line_button = QPushButton("Focus line")
        self.line_button.setToolTip("Draw a line, horizontal or vertical, between two points of the SPEM: a Focus "
                                    "scan along it (that axis is the fast axis, from the first point to the second; "
                                    "the other piezo axis fixed at the line). Then 'Send parameters to scan'.")
        self.line_button.clicked.connect(lambda: self._tool_clicked("line"))
        raster_row.addWidget(self.line_button)
        self._tool, self._pending = None, None
        self.find_focus = QPushButton("Find the focus")
        self.find_focus.setToolTip("Focus scan: the optic position where the profile across the beam is the sharpest\n"
                                   "(the smallest edge width: range / steepest slope, so the brightness does not count),\n"
                                   "between the steps by a parabola. The cursor goes there; 'Go to' moves the optic to it.\n"
                                   "Done by itself at the end of a Focus scan (acquisition/focus_finder.py).")
        self.find_focus.clicked.connect(lambda: self._recommend_focus())
        self.find_focus.setVisible(False)
        raster_row.addWidget(self.find_focus)
        self.refine_focus = QPushButton("Refine around the focus")
        self.refine_focus.setToolTip("The optic's steps were coarser than its precision (0.01): fills the Focus scan\n"
                                     "of Data acquisition with +-2 of those steps around the focus found, at a fifth\n"
                                     "of the step (at least 0.01). Nothing moves; check it and Start.")
        self.refine_focus.clicked.connect(self._refine_focus)
        self.refine_focus.setVisible(False)
        raster_row.addWidget(self.refine_focus)
        self.raster_goto = self._goto_button()
        raster_row.addWidget(self.raster_goto)
        raster_row.addWidget(self._aspect_box(self.raster))
        raster_box.addLayout(raster_row)
        self.focus_note = QLabel("")
        self.focus_note.setWordWrap(True)
        self.focus_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.focus_note.setVisible(False)
        raster_box.addWidget(self.focus_note)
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
            view.set_table(name, self.flip.isChecked())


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
        self.running = str(state).lower() in ("running", "paused", "stopping")
        self.stop_button.setEnabled(self.running and getattr(self, "scan_id", "") != "monitor"
                                    and self.follow.isChecked())
        self._update_goto()                             # nothing moves from here while a scan runs
        if message is not None:
            self.note.setText(message)

    # ---- data ------------------------------------------------------------------
    def _set_view(self, view):
        self.view = view if view in VIEWS else "curve"
        self.left_widget.setVisible(self.view != "single_cut")    # one cut per region: only the cut, on the right
        self.right_widget.setVisible(self.view != "curve")         # curves (beamline alignment): no cut, full width
        self.stack.setCurrentIndex({"curve": 0, "cut": 0, "map": 1, "raster": 2, "single_cut": 0}[self.view])
        self.left_caption.setText({
            "single_cut": "",
            "curve": "Scan: the measured values against the scanned value. Move the mouse over the curves to read "
                     "every series at a measured point; click to keep the cursor there. Max / min of each series "
                     "above the curves.",
            "cut": "Test run: the spectrum (sum of the cut over the angles).",
            "map": "Constant-energy map: angle x scanned value at the chosen energy (integrated over the width).",
            "raster": "Image: total intensity of every point (X slow, horizontal / Y fast, vertical), one pixel per "
                      "point at its exact position (nothing interpolated). Click a pixel to see its cut."}[self.view])
        self._hv = False
        self.scale.setVisible(False)

    def _clear(self):
        self.points, self.cache, self.frame_point = [], {}, None
        self._focus_pick = None
        if hasattr(self, "focus_note"):
            self.focus_note.setText("")
        if hasattr(self, "box_button"):                 # a new scan: a tool left armed (or a box drawn) is dropped
            self._reset_tool()
            self.raster.clear_drawing()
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
        self.image_of.blockSignals(True)
        self.image_of.clear()
        self.image_of.blockSignals(False)
        self.image_of.setVisible(False)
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
        elif self.view == "raster":                     # redrawn a few times a second, not at every point (a
            if not self.raster_timer.isActive():        # big SPEM: every redraw goes over all its points)
                self.raster_timer.start()
            if self.last.isChecked() and number > 1:
                return                                  # the newest point is selected when the timer fires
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

    # ---- go to the cursor's position (asked to the Data acquisition program) -------------------------------------
    def _goto_button(self):
        button = QPushButton("Go to cursor...")
        button.setEnabled(False)
        button.setToolTip(GOTO_TIP)
        button.clicked.connect(self._goto)
        return button

    def goto_moves(self, record=None):
        """[(axis, value), ...] of the chosen point: both scanned motors (SPEM, 2D motor scan); a Focus scan only the
        optic (ZP S / CAP S); a 1D scan its motor. Only motors of config/acquisition.json."""
        if record is None:
            if not self.points:
                return []
            record = self.points[self.number.value() - 1] if self.number.value() else self.points[-1]
        keys = ("x",) if getattr(self, "scan_id", "") == "focus" or "y" not in record else ("x", "y")
        motors = _motor_axes()
        pick = getattr(self, "_focus_pick", None)
        out = []
        for key in keys:
            axis = str(record.get(key + "_label") or "").strip()
            if axis in motors and isinstance(record.get(key), (int, float)):
                value = float(record[key])
                if key == "x" and pick is not None and pick[0] is record:   # the recommended focus (to 0.01)
                    value = float(pick[1])
                out.append((axis, value))
        return out

    # ---- Focus scan: the recommended focus (acquisition/focus_finder.py) -------------------------------------------
    def _focus_shown(self):
        on = getattr(self, "scan_id", "") == "focus"
        self.find_focus.setVisible(on)
        self.focus_note.setVisible(on)
        if not on:
            self.refine_focus.setVisible(False)

    def _recommend_focus(self):
        """The sharpest optic position: the cursor on it (the nearest measured point, at the edge), the line under the
        image says it, the log lists the edge width of every step; 'Go to' moves the optic to the fitted value."""
        from acquisition import focus_finder
        label = next((p.get("x_label") for p in self.points if p.get("x_label")), "")
        precision = float((_scan_config().get("focus_precision") or {}).get(label, focus_finder.PRECISION))
        result = focus_finder.find_focus(self.points, precision=precision)
        self._focus_pick, self._focus_refine = None, result.get("refine")
        self.refine_focus.setVisible(bool(result.get("refine")))
        if not result["ok"]:
            self.focus_note.setText(focus_finder.describe(result))
            self.focus_note.setStyleSheet("color:#d32f2f;")
            return result
        record = next((p for p in self.points if p.get("ix") is not None and int(p["ix"]) == result["ix"]
                       and int(p["iy"]) == result["iy"]), None)
        if record is None:
            self.focus_note.setText("Focus: the recommended point was not measured.")
            return result
        self._focus_pick = (record, result["x"])
        self.last.setChecked(False)
        self._select(self.points.index(record) + 1)
        if getattr(self, "_raster_swap", False):
            self.raster.set_marker(x=record.get("y"), y=record.get("x"))
        else:
            self.raster.set_marker(x=record.get("x"), y=record.get("y"))
        self.focus_note.setText(focus_finder.describe(result))
        self.focus_note.setStyleSheet("color:#2e7d32; font-weight:bold;" if not result["warnings"] else
                                      "color:#e65100; font-weight:bold;")
        self.log.appendPlainText("Focus: edge width (%s) at each %s: %s" % (
            result["y_label"], result["x_label"], ",  ".join(
                "%.6g: %s" % (x, "%.3g" % w if w is not None else "-") for x, w in result["widths"])))
        self.log.appendPlainText(focus_finder.describe(result))
        return result

    def _refine_focus(self):
        """The Focus scan again around the focus found, finer (focus_finder: refine); Data acquisition fills it."""
        refine = getattr(self, "_focus_refine", None)
        if refine:
            self.send_range({"kind": "focus", "values": dict(refine)})

    def _write_cursor(self, record, number):
        """The chosen point for the scan windows (Map/Cut: "Add the Data viewer's cursor (SPEM)"):
        livedata.write_cursor next to the live folder."""
        livedata.write_cursor(LIVE_DIR, {"view": self.view, "scan": getattr(self, "scan_id", ""),
                                         "title": getattr(self, "scan_title", ""), "point": number,
                                         "moves": [[a, v] for a, v in self.goto_moves(record)],
                                         "time": time.strftime("%Y-%m-%d %H:%M:%S")})

    def _stop_scan(self):
        """STOP of the running scan: told to the Data acquisition program (as its STOP SCAN); if it does not answer,
        through the scan lock (the program that holds it stops at its next beat)."""
        from acquisition import scan_lock
        if single_instance.ask("acquisition", "stop"):
            self.note.setText("STOP sent to the Data acquisition program.")
            return
        owner = scan_lock.request_stop(by="Data viewer")
        self.note.setText("STOP asked to %s." % scan_lock.describe(owner) if owner else
                          "No Data acquisition program answered: STOP it there.")

    def _update_goto(self):
        if not hasattr(self, "raster_goto"):
            return
        if getattr(self, "running", False) and self.follow.isChecked():
            for button in (self.raster_goto, self.map_goto):
                button.setEnabled(False)
                button.setToolTip("A scan is running: nothing moves until it ends (STOP SCAN stops it).")
            return
        moves = self.goto_moves()
        text = ", ".join("%s %.6g" % m for m in moves)
        for button in (self.raster_goto, self.map_goto):
            button.setEnabled(bool(moves))
            button.setToolTip(GOTO_TIP)
            button.setText("Go to %s..." % text if moves else "Go to cursor...")

    def _goto(self):
        moves = self.goto_moves()
        if not moves:
            return
        record = self.points[self.number.value() - 1] if self.number.value() else self.points[-1]
        from runtime import desktop
        request = {"moves": moves, "origin": "Data viewer: %s, point %s" % (
            getattr(self, "scan_title", "") or "scan", record.get("point") or self.number.value())}
        if not single_instance.ask("acquisition", "goto:" + json.dumps(request), desktop=desktop.of(self)):
            QMessageBox.warning(self, "Go to position", "The Data acquisition program is not running: it moves the "
                                "motors (after its checks). Open it, then press this button again.")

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
                self._show_cut(arr, record.get("angles"), record.get("energies"), "point %d" % number,
                               record.get("angle_label"))
            elif not record.get("cut"):
                self.cut.clear("No 2D cut for this point" if self.view != "curve" else "This scan has no analyser cut.")
        self._mark_cut(record)
        self._update_goto()
        self._write_cursor(record, number)
        parts = ["point %d of %d" % (number, len(self.points))]
        for key, text in (("position", "sample position %s"), ("region", "region %s"), ("x", "%s"), ("y", "%s"),
                          ("total", "total %s")):
            if record.get(key) is not None:
                value = record[key]
                shown = "%.6g" % value if isinstance(value, float) else str(value)
                if key in ("x", "y"):
                    shown = "%s %s" % (record.get(key + "_label", key), shown)
                    if isinstance(record.get(key + "_read"), (int, float)):
                        shown += " (read %.6g)" % record[key + "_read"]
                parts.append(text % shown)
        self.detail.setText("    ".join(parts))
        if self.view == "map" and self.group.count() > 1:   # the map follows the group of the chosen point
            index = self.group.findData(self._group_key(record))
            if index >= 0 and index != self.group.currentIndex():
                self.group.setCurrentIndex(index)

    def _show_cut(self, arr, angles, energies, title, angle_label=None):
        arr = livedata.as_image(arr)
        if arr is None:
            return
        # the array is [angle][energy]: energy goes up, angle (position along the slit in a spatial mode) goes right
        self.cut.set_data(arr.T, angles, energies, angle_label or ANGLE_LABEL, ENERGY_LABEL, title)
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
                       "point %d (%s)   total %.4g" % (number, state, record.get("total") or 0.0),
                       record.get("angle_label"))
        self.frame_point = number if record.get("final") else None
        if self.view == "map":
            self.cut.set_marker(y=self.energy.value() - (self._shift(self.points[-1]) if self.points else 0.0))

    # ---- left: constant-energy map ---------------------------------------------------
    def _shift(self, record):
        """Energy offset of the map scale for this point: E shown = E kinetic + shift."""
        if getattr(self, "_hv", False) and self.scale.currentIndex() == 1 and record.get("x") is not None:
            if record.get("fermi_level_ke") is not None:     # the gold calibration: E - E_F measured at this hv
                return -float(record["fermi_level_ke"])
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
        label = points[-1].get("x_label") or "scanned value"
        scale = ("E - E_F (gold calibration)" if all(p.get("fermi_level_ke") is not None for p in points) else
                 "E - hv") if self._hv and self.scale.currentIndex() == 1 else "E kin"
        grid = points[-1].get("x_grid")
        if grid and int(grid[2]) > 1 and float(grid[1]) and all(p.get("x_grid") == grid for p in points):
            # the whole map from the first cut (its final size: it does not rescale with every new cut); every cut
            # in the row of its own scanned value, the rows not measured yet empty
            first, step, n = float(grid[0]), float(grid[1]), int(grid[2])
            image = np.full((n, len(rows[0])), np.nan, dtype=np.float32)
            for x, row in zip(xs, rows):
                i = int(round((x - first) / step))
                if 0 <= i < n:
                    image[i] = row
            y_spec = [first, step, n]
        else:
            ordered = sorted(zip(xs, range(len(rows))))
            xs, image = [x for x, _ in ordered], np.vstack([rows[i] for _, i in ordered])
            y_spec = [xs[0], ((xs[-1] - xs[0]) / (len(xs) - 1) if len(xs) > 1 else 1.0) or 1.0, len(xs)]
        # scanned value across, angle up: as ARPES viewer's constant-energy contour (scan axis x slit angle)
        self.map.set_inverted(spatial_orientation(label)[1], False)
        self.map.set_data(image.T, y_spec, angles, label, points[-1].get("angle_label") or ANGLE_LABEL,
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

    def _map_clicked(self, value, angle):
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
        drawn = self._image_series(pts)

        def value_of(p):
            if drawn is None:
                return float(p.get("total") or 0.0)
            value = (p.get("series") or {}).get(drawn)
            return float(value) if isinstance(value, (int, float)) else np.nan
        for p in pts:
            ix, iy = int(p["ix"]), int(p["iy"])
            if 0 <= ix < nx and 0 <= iy < ny:
                image[iy, ix] = value_of(p)
                xs[ix], ys[iy] = float(p.get("x") or ix), float(p.get("y") or iy)

        def spec(values, n):
            if len(values) > 1:
                a, b = min(values), max(values)
                step = (values[b] - values[a]) / (b - a)
                return [values[a] - a * step, step or 1.0, n]
            only = list(values)[0]
            return [values[only], 1.0, n]
        x_label, y_label = pts[-1].get("x_label", "X"), pts[-1].get("y_label", "Y")
        swap, invert_x, invert_y = spatial_orientation(x_label, y_label)
        self._raster_swap = swap
        title = "%s, %d of %d points" % (drawn or "total intensity", len(pts), nx * ny)
        self.raster.set_inverted(invert_x, invert_y)
        if swap:                                        # the first scanned axis is SZ / PIY: drawn up, not across
            self.raster.set_data(image.T, spec(ys, ny), spec(xs, nx), y_label, x_label, title)
        else:
            self.raster.set_data(image, spec(xs, nx), spec(ys, ny), x_label, y_label, title)
        self._raster_specs = (spec(xs, nx), spec(ys, ny))
        by_pixel = {(int(p["ix"]), int(p["iy"])): p for p in pts}

        def describe(ix, iy):
            """The point of a pixel (of the picture): its exact scanned values and the positions read back there."""
            p = by_pixel.get((iy, ix) if swap else (ix, iy))
            if p is None:
                return None
            text = []
            for key in ("x", "y"):
                part = "%s %.6g" % (p.get(key + "_label", key), float(p.get(key) or 0.0))
                if isinstance(p.get(key + "_read"), (int, float)):
                    part += " (read %.6g)" % p[key + "_read"]
                text.append(part)
            if drawn is not None:
                return "   ".join(text) + "   " + "   ".join(
                    "%s %s" % (k, "%.4g" % v if isinstance(v, (int, float)) else "-")
                    for k, v in (p.get("series") or {}).items())
            return "   ".join(text) + "   total %.4g" % float(p.get("total") or 0.0)
        self.raster.describe = describe

    def _image_series(self, pts):
        """The detector drawn in the raster when the points carry several (Beamline scan: "series", the scan's choice
        "image_of" first); None: the total intensity, as before."""
        names = []
        for p in pts:
            for name in (p.get("series") or {}):
                if name not in names:
                    names.append(name)
        if not names or not any(p.get("image_of") for p in pts):
            self.image_of.setVisible(False)
            return None
        chosen = pts[-1].get("image_of")
        if chosen in names:
            names.remove(chosen)
            names.insert(0, chosen)
        current = [self.image_of.itemText(i) for i in range(self.image_of.count())]
        if current != names:
            keep = self.image_of.currentText()
            self.image_of.blockSignals(True)
            self.image_of.clear()
            self.image_of.addItems(names)
            self.image_of.setCurrentIndex(names.index(keep) if keep in names else 0)
            self.image_of.blockSignals(False)
        self.image_of.setVisible(True)
        return self.image_of.currentText() or names[0]

    def _raster_tick(self):
        self._draw_raster()
        self._tools_shown()
        if self.last.isChecked() and self.points:
            self._select(len(self.points), from_live=True)

    # ---- the next scan from the image: a box (next region) or a line (Focus scan) --------------------------------
    def _image_axes(self):
        pts = [p for p in self.points if "ix" in p]
        return (pts[-1].get("x_label", ""), pts[-1].get("y_label", "")) if pts else (None, None)

    def _tools_shown(self):
        """Next region: SPEM and Focus images; Focus line: SPEM images whose axes a Focus scan can take."""
        if not hasattr(self, "box_button"):
            return
        sid = getattr(self, "scan_id", "")
        x_label, y_label = self._image_axes()
        box = self.view == "raster" and x_label is not None and (sid == "focus" or bool(box_request(
            "spem", x_label, y_label, (0, 0), (1, 1))))
        line = self.view == "raster" and sid != "focus" and x_label is not None and line_request(
            x_label, y_label, (0, 0), (1, 1)) is not None
        self.box_button.setVisible(bool(box))
        self.line_button.setVisible(bool(line))
        if not (box or line) and self._tool:
            self._reset_tool()

    def _reset_tool(self):
        self._tool, self._pending = None, None
        self.raster.set_draw(None)
        self.box_button.setText("Next region (box)")
        self.line_button.setText("Focus line")
        self.box_button.setEnabled(True)
        self.line_button.setEnabled(True)

    def _tool_clicked(self, tool):
        """First click: draw (the image's clicks no longer move the cursor); after drawing: 'Send parameters to
        scan' sends them; clicked while drawing: cancelled."""
        if self._tool == tool and self._pending is not None:
            request = self._pending
            self._reset_tool()
            self.raster.clear_drawing()
            self.send_range(request)
            return
        if self._tool == tool:                          # cancelled
            self._reset_tool()
            self.raster.clear_drawing()
            self.note.setText("")
            return
        self._reset_tool()
        self._tool = tool
        self.raster.set_draw(tool)
        button, other = (self.box_button, self.line_button) if tool == "box" else (self.line_button, self.box_button)
        button.setText("Cancel (%s)" % tool)
        other.setEnabled(False)
        self.note.setText("Draw a %s on the image%s." % (
            "box" if tool == "box" else "line between two points", "" if tool == "box" else
            " (horizontal or vertical; from the first point to the second)"))

    def _drawn(self, x0, y0, x1, y1):
        """The box / line drawn: its parameters wait for 'Send parameters to scan'."""
        if not self._tool:
            return
        if getattr(self, "_raster_swap", False):           # picture axes = (scan y, scan x)
            x0, y0, x1, y1 = y0, x0, y1, x1
        x_label, y_label = self._image_axes()
        if self._tool == "box":
            request = box_request(getattr(self, "scan_id", ""), x_label, y_label, (x0, y0), (x1, y1))
        else:
            request = line_request(x_label, y_label, (x0, y0), (x1, y1))
        if request is None:
            self.note.setText("This image (%s x %s) gives no scan range." % (x_label, y_label))
            return
        self._pending = request
        button = self.box_button if self._tool == "box" else self.line_button
        button.setText("Send parameters to scan")
        self.note.setText("%s: %s. 'Send parameters to scan' fills the %s window (or draw again)." % (
            "Next region" if self._tool == "box" else "Focus line", ", ".join(
                "%s %s" % (k, v) for k, v in request["values"].items()),
            "SPEM" if request["kind"] == "spem" else "Focus scan"))

    def send_range(self, request):
        """The range to Data acquisition, which fills the form (it asks nothing: nothing moves)."""
        from runtime import desktop
        request = dict(request, origin="Data viewer: %s" % (getattr(self, "scan_title", "") or "image"))
        if single_instance.ask("acquisition", "range:" + json.dumps(request), desktop=desktop.of(self)):
            self.note.setText("Sent to Data acquisition: the %s window is filled and shown (check it, then Start)."
                              % ("SPEM" if request["kind"] == "spem" else "Focus scan"))
        else:
            QMessageBox.warning(self, "Scan range", "The Data acquisition program is not running: open it, then "
                                "draw the rectangle again.")

    def _raster_clicked(self, x, y):
        pts = [p for p in self.points if "ix" in p]
        if not pts:
            return
        best = self.raster.pixel_of(x, y)                  # the pixel clicked, not the nearest in axis units
        if getattr(self, "_raster_swap", False):           # picture axes = (scan y, scan x)
            x, y = y, x
            best = (best[1], best[0]) if best else None
        best = next((p for p in pts if (int(p["ix"]), int(p["iy"])) == best), None) if best else None
        if best is None:
            best = min(pts, key=lambda p: (float(p.get("x") or 0) - x) ** 2 + (float(p.get("y") or 0) - y) ** 2)
        self.last.setChecked(False)
        self._select(self.points.index(best) + 1)
        if getattr(self, "_raster_swap", False):
            self.raster.set_marker(x=best.get("y"), y=best.get("x"))
        else:
            self.raster.set_marker(x=best.get("x"), y=best.get("y"))

    # ---- live file -------------------------------------------------------------
    def _follow_changed(self, on):
        if on:                                          # start again from the beginning of the live file
            self.offset, self.rest, self.head = 0, b"", b""
            self._clear()
            self.header.setText("Waiting for a scan.")

    def _poll(self):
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
            if kind == "start":                         # an old dry run left in the live file (older versions
                self._skip_dry = bool(record.get("dry_run"))    # wrote them here) is not shown: it is no scan
            if self._skip_dry:
                continue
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
                self.progress.setFormat("%v of %m points")
                self.progress.setMaximum(max(1, int(record.get("total") or 1)))
                self.progress.setValue(0)
            self._set_state("running", "")
            self.scan_id, self.scan_title = record.get("scan", ""), record.get("title", "")
            self._clear()
            self._set_view(record.get("view") or "curve")
            self._focus_shown()
            self.last.setChecked(True)                  # a new scan: follow its running point
            self.header.setText("%s      started %s      %s%s" % (
                record.get("title", ""), record.get("started", ""), "RUNNING",
                "" if record.get("saved") else
                "      (read-only monitor: nothing saved here)" if record.get("scan") == "monitor"
                else "      (test run: not saved)"))
        elif kind == "rewind":                          # beam loss: these points are measured again
            self._rewind(int(record.get("drop") or 0))
            if record.get("_done") is not None:
                self.progress.setValue(int(record["_done"]))
        elif kind == "end":
            text = self.header.text().replace("RUNNING", str(record.get("state", "")).upper())
            if record.get("result_file"):
                text += "      saved: %s" % record["result_file"]
            self.header.setText(text)
            if getattr(self, "scan_id", "") == "focus" and self.view == "raster" and self.points:
                self._raster_tick()
                self._recommend_focus()                 # the cursor on the best focus: 'Go to' moves there
        else:
            eta, ends = record.pop("_eta_s", None), record.pop("_ends_at", None)
            if eta is not None:
                from .scan_page import hms
                self.progress.setFormat("%%v of %%m points   -   about %s left (ends ~%s)" % (hms(eta), ends or "?"))
            done = record.pop("_done", None)
            if done is not None:
                if int(done) > self.progress.maximum():    # the monitor does not know the number of points
                    self.progress.setMaximum(int(done))
                self.progress.setValue(int(done))
            self._add(record)

    def _rewind(self, drop):
        """After a beam loss the scan goes back: its last `drop` points leave the pictures (measured again)."""
        if drop <= 0 or not self.points:
            return
        keep, view, last = self.points[:max(0, len(self.points) - drop)], self.view, self.last.isChecked()
        self._clear()
        self._set_view(view)
        for record in keep:
            self._add(record)
        if self.view == "raster" and keep:
            self._raster_tick()
        self.last.setChecked(last)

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
        self.scan_id, self.scan_title = content.get("scan", ""), content.get("title", "")
        self._focus_shown()
        self.last.setChecked(False)
        for record in points:
            self._add(record)
        if points:
            self._select(len(points))
        self._draw_left()
        if self.scan_id == "focus" and self.view == "raster" and points:
            self._recommend_focus()
        self.header.setText("%s      %s .. %s      %s      file: %s%s" % (
            content.get("title", ""), content.get("started", ""), content.get("finished", ""),
            str(content.get("state", "")).upper(), os.path.basename(path),
            "" if self.npz is not None or not any(p.get("cut") for p in points) else "   (2D cuts not found)"))
