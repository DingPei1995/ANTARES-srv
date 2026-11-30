# -*- coding: utf-8 -*-
"""
"Stage schematic": push button beside the title of Main Chamber Positions, and the window it opens.

The window draws the QuickAlignment schematic of ANTARES-stage-alignment (stage_model/schematic.py:
top view + sample plane, at scale) from the LIVE positions of the stage. The drawing follows the
motors while the window is open (redrawn at most once a second, only when a value changed); nothing
is read when it is closed.

On top of the QuickAlignment drawing, this interface marks:
  top view       +ST and +SN (directions in which the sample moves when the motor value grows),
                 SRz, and the analyser entrance slit (along ST: the angle axis of the cuts lies in
                 the horizontal focal plane, Ding 2026-11-12)
  sample plane   +ST, +SZ (sample motion seen from the analyser), PIX / PIY of the piezo stage, and
                 the slit direction through the beam spot

Inputs (config/acquisition.json, motors.axes): S-T, S-N, S-Z, S-Rn, S-Rz, PI X, PI Y; the optic
position ZP S (zone plate + OSA) or CAP S (capillary), chosen in the window. The stage constants and
the optics reference are the newest configuration of that optic in config/stage_alignment/ (copied
from ANTARES-stage-alignment/configs). Plate: the standard plate, without samples (they belong to
QuickAlignment). The static figure of ANTARES-stage-alignment (axis definitions, geometry_draft_v2.png)
is one button away.

matplotlib is needed for the live drawing; without it the window shows the static figure.
"""
import json
import logging
import os
import time

from PyQt5.QtCore import QEvent, QObject, Qt, QTimer
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

log = logging.getLogger("antares.stage_schematic")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PICTURE = os.path.join(ROOT, "assets", "images", "stage_geometry.png")
# motor of the model -> axis name of config/acquisition.json
AXES = (("st", "S-T"), ("sn", "S-N"), ("sz", "S-Z"), ("srn", "S-Rn"), ("srz", "S-Rz"), ("pix", "PI X"),
        ("piy", "PI Y"))
OPTICS = (("zone plate + OSA", "ZP S"), ("capillary", "CAP S"))
SLIT = "#0f766e"
AXIS = "#15803d"


class SchematicLabel(QLabel):
    """A picture scaled to the window, proportions kept."""

    def __init__(self, pixmap):
        super(SchematicLabel, self).__init__()
        self.original = pixmap
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(400, 160)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setStyleSheet("background:#ffffff;")

    def resizeEvent(self, event):
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        super(SchematicLabel, self).resizeEvent(event)


def picture_window(parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle("ANTARES - stage geometry and axis definitions (ANTARES-stage-alignment)")
    box = QVBoxLayout(dialog)
    box.setContentsMargins(6, 6, 6, 6)
    pixmap = QPixmap(PICTURE)
    box.addWidget(SchematicLabel(pixmap) if not pixmap.isNull() else QLabel("Picture not found: %s" % PICTURE))
    dialog.resize(1300, 520)
    return dialog


def mark_directions(ax_top, ax_plane, m, analyser=None):
    """The marks of this interface on top of the QuickAlignment drawing (see the module text)."""
    import numpy as np
    kw = dict(arrowprops=dict(arrowstyle="-|>", color=AXIS, lw=1.6), xycoords="axes fraction",
              textcoords="axes fraction", fontsize=8, color=AXIS)
    # top view: lab x right, y up (beam); +ST = (1, -1)/sqrt2, +SN = (1, 1)/sqrt2
    o = (0.80, 0.16)
    ax_top.annotate("", xy=(o[0] + 0.09, o[1] - 0.09), xytext=o, **kw)
    ax_top.annotate("", xy=(o[0] + 0.09, o[1] + 0.09), xytext=o, **kw)
    ax_top.text(o[0] + 0.10, o[1] - 0.12, "+ST", transform=ax_top.transAxes, color=AXIS, fontsize=8)
    ax_top.text(o[0] + 0.10, o[1] + 0.10, "+SN", transform=ax_top.transAxes, color=AXIS, fontsize=8)
    ax_top.text(0.02, 0.98, "green arrows: the sample moves this way\nwhen the motor value grows; SRz: about Z",
                transform=ax_top.transAxes, color=AXIS, fontsize=7, va="top")
    if analyser is not None:                              # entrance slit, along ST, at the analyser front
        t = np.array([1.0, -1.0]) / np.sqrt(2.0)
        n = np.array([1.0, 1.0]) / np.sqrt(2.0)
        front = -n * float(analyser.distance)
        half = 1.2 * float(analyser.tip_radius) + 1.0
        a, b = front - half * t, front + half * t
        ax_top.plot([a[0], b[0]], [a[1], b[1]], color=SLIT, lw=3.0, solid_capstyle="butt")
        ax_top.annotate("analyser slit (along ST)", xy=(b[0], b[1]), xytext=(b[0] + 1.0, b[1] - 3.0),
                        color=SLIT, fontsize=7, arrowprops=dict(arrowstyle="-", color=SLIT, lw=0.8))
    # sample plane: seen from the analyser; +ST to the right, +SZ up (the plotted axes are the motor
    # values that bring a point onto the beam, so they run the other way)
    o = (0.05, 0.07)
    ax_plane.annotate("", xy=(o[0] + 0.14, o[1]), xytext=o, **kw)
    ax_plane.annotate("", xy=(o[0], o[1] + 0.14), xytext=o, **kw)
    ax_plane.text(o[0] + 0.15, o[1] - 0.01, "+ST", transform=ax_plane.transAxes, color=AXIS, fontsize=8,
                  va="center")
    ax_plane.text(o[0] - 0.01, o[1] + 0.16, "+SZ", transform=ax_plane.transAxes, color=AXIS, fontsize=8)
    ax_plane.text(0.97, 0.03, "piezo: PIX left -> right, PIY down -> up\n(0 .. 300 um, centre 150, 150)",
                  transform=ax_plane.transAxes, color="#8c564b", fontsize=7, ha="right", va="bottom")
    ax_plane.annotate("", xy=(m.st - 6.0, m.sz), xytext=(m.st + 6.0, m.sz),
                      arrowprops=dict(arrowstyle="<->", color=SLIT, lw=1.6, linestyle="--"))
    ax_plane.text(m.st - 6.2, m.sz - 0.5, "slit direction", color=SLIT, fontsize=7, ha="left", va="bottom")


class StageSchematicWindow(QDialog):
    def __init__(self, ctx, parent):
        super(StageSchematicWindow, self).__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("ANTARES - sample stage, live (QuickAlignment schematic)")
        self.values, self.dirty, self.last_draw, self.scope = {}, True, 0.0, None
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout()
        row.addWidget(QLabel("Focusing optic"))
        self.optic = QComboBox()
        self.optic.addItems([name for name, _ in OPTICS])
        self.optic.currentIndexChanged.connect(lambda _i: self._changed())
        row.addWidget(self.optic)
        self.config_text = QLabel("")
        self.config_text.setObjectName("muted")
        row.addWidget(self.config_text, 1)
        axes_button = QPushButton("Axis definitions (figure)")
        axes_button.clicked.connect(self._picture)
        row.addWidget(axes_button)
        box.addLayout(row)
        self.readout = QLabel("Waiting for the positions...")
        self.readout.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.readout)
        self.figure = self.canvas = None
        try:
            from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
            from matplotlib.figure import Figure
            self.figure = Figure(figsize=(11, 5), dpi=90)
            self.canvas = FigureCanvasQTAgg(self.figure)
            box.addWidget(self.canvas, 1)
        except ImportError as exc:
            log.warning("matplotlib missing: static figure only (%s)", exc)
            box.addWidget(QLabel("matplotlib is not installed: only the static figure can be shown."))
            pixmap = QPixmap(PICTURE)
            box.addWidget(SchematicLabel(pixmap), 1)
        self._picture_window = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.resize(1250, 640)

    # ---- readings: only while the window is open -------------------------------------
    def showEvent(self, event):
        super(StageSchematicWindow, self).showEvent(event)
        if self.scope is None:
            from widgets.base import Scope
            axes = self._axes()
            self.scope = Scope(self.ctx.gateway, self.ctx.poller, self, self)
            for key, name in AXES + tuple((name, name) for _, name in OPTICS):
                spec = axes.get(name)
                if spec:
                    self.scope.watch_attribute(spec["device"], spec["attribute"],
                                               lambda payload, k=key: self._value(k, payload))
            self.timer.start(1000)
            self._tick()

    def closeEvent(self, event):
        self._stop()
        super(StageSchematicWindow, self).closeEvent(event)

    def hideEvent(self, event):
        self._stop()
        super(StageSchematicWindow, self).hideEvent(event)

    def _stop(self):
        self.timer.stop()
        if self.scope is not None:
            self.scope.release()
            self.scope = None

    def _axes(self):
        try:
            with open(os.path.join(ROOT, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
                return json.load(fh)["motors"]["axes"]
        except (OSError, ValueError, KeyError):
            return {}

    def _value(self, key, payload):
        value = payload.get("value") if isinstance(payload, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and self.values.get(key) != value:
            self.values[key] = float(value)
            self._changed()

    def _changed(self):
        self.dirty = True

    def _tick(self):
        if self.dirty and time.time() - self.last_draw >= 0.9:
            self.draw()

    # ---- drawing -------------------------------------------------------------
    def motors(self):
        from stage_model.stage import MotorPositions
        defaults = MotorPositions()
        return MotorPositions(**{k: self.values.get(k, getattr(defaults, k)) for k, _ in AXES})

    def draw(self):
        self.dirty, self.last_draw = False, time.time()
        m = self.motors()
        missing = [name for key, name in AXES if key not in self.values]
        self.readout.setText("ST %.4f   SN %.4f   SZ %.4f mm   SRn %.3f   SRz %.3f deg   PIX %.1f   PIY %.1f um%s" % (
            m.st, m.sn, m.sz, m.srn, m.srz, m.pix, m.piy,
            ("      not read yet (default used): " + ", ".join(missing)) if missing else ""))
        if self.figure is None:
            return
        try:
            from stage_model.calibration import CalibrationStore
            from stage_model.collision import collisions
            from stage_model.geometry import SampleLayout
            from stage_model.schematic import draw_schematic
            from stage_model.stage import StageModel, focus_correction
            optic_type, optic_axis = OPTICS[self.optic.currentIndex()]
            record = CalibrationStore().latest(optic_type)
            layout = SampleLayout()
            # the stage constants for the plate drawn (a configuration made with another plate, e.g. the gating
            # plate, sits at another height in the holder: QuickAlignment's config_for)
            model = StageModel(record.config_for(layout.plate.key), layout.plate)
            cal = record.optics
            position = self.values.get(optic_axis)
            result = focus_correction(model, m, layout, cal, position)
            geo = record.collision_geometry()
            fixed_y = cal.reference_y(model)
            hits = collisions(model, m, layout, geo, [result.focus_y], fixed_y)
            ax_top, ax_plane = draw_schematic(self.figure, model, m, layout, result, optic_type, geo, tuple(hits),
                                              fixed_y)
            mark_directions(ax_top, ax_plane, m, geo.analyzer)
            plate_note = record.plate_note(layout.plate.key)
            self.config_text.setText("configuration: %s%s%s" % (
                record.label, ("   (%s)" % plate_note) if plate_note else "",
                "" if position is not None else "   (%s not read: its reference position used)"
                % optic_axis))
        except Exception as exc:                         # a drawing error never closes the window
            log.exception("stage schematic")
            self.figure.clear()
            self.figure.text(0.02, 0.5, "Cannot draw: %s: %s" % (type(exc).__name__, exc), color="#b91c1c")
        self.canvas.draw_idle()

    def _picture(self):
        if self._picture_window is None:
            self._picture_window = picture_window(self)
        self._picture_window.show()
        self._picture_window.raise_()


class _CloseWith(QObject):
    """Closes the schematic window (and ends its readings) when the panel window closes."""

    def __init__(self, parent_window, holder):
        super(_CloseWith, self).__init__(parent_window)
        self.holder = holder
        parent_window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Close and self.holder.get("window") is not None:
            self.holder["window"].close()
        return False


def schematic_button(ctx, parent_window):
    """The push button beside the title; its window is made once and closes with the panel."""
    button = QPushButton("Stage schematic")
    button.setToolTip("Live drawing of the sample stage (QuickAlignment of ANTARES-stage-alignment): positions, "
                      "axis directions, analyser slit")
    holder = {}
    button._close_with = _CloseWith(parent_window, holder)

    def show():
        window = holder.get("window")
        if window is None:
            window = holder["window"] = StageSchematicWindow(ctx, parent_window)
        window.show()
        window.raise_()
        window.activateWindow()
    button.clicked.connect(show)
    button.dialog = lambda: holder.get("window")
    return button
