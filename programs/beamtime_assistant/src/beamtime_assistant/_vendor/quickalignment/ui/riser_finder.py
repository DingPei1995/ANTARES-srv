"""Find the riser corners on a plate photo from a box drawn around it (alignment.riser_edges).

Opened after a top-view plate photo is opened (Samples from a photo):
1. the user turns the photo until the plate is upright (tab up, its edges along x and y): a left drag on the photo
   turns it about its centre, as one turns a dial (Shift: 15° steps); the angle can also be typed;
2. "Draw box": the next left drag draws a box hugging the riser (the sample area) instead of turning the photo;
3. on release the program finds the four corners from the riser edges near the box sides and draws them; the drag
   turns the photo again and the button reads "Redraw box" (it removes the box and the corners, and the next drag
   draws a new box). "Use these corners" places them in the photo window (to be dragged or discarded there).
   A box going past the photo on one side: the riser is cut there; the two corners on the photo and the two side
   edges starting at them are found, and the photo window takes them in its two-corner mode (no choice to make).
"Cancel" closes the window without corners (the photo window is then in its usual hand-clicking mode).
"""

from __future__ import annotations

import numpy as np

from ._qt import QtCore, QtGui, QtWidgets
from .photo_widgets import ZoomView, array_to_qimage, step_style
from .plate_editor import cosmetic_pen
from ..alignment.photo import rect_corners
from ..alignment.riser_edges import Box, find_riser

Qt = QtCore.Qt

COLOR_BOX = QtGui.QColor("#e00000")
COLOR_FOUND = QtGui.QColor("#18c418")


class RiserFinderDialog(QtWidgets.QDialog):
    def __init__(self, photo: np.ndarray, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find the riser corners")
        self.resize(1100, 860)
        self.photo = photo
        self.corners: np.ndarray | None = None  # found: photo pixels, plate click order (4, or the 2 of `pair`)
        self.pair: tuple[int, int] | None = None  # riser cut by the photo border: the two corners found
        self.edge_points: np.ndarray | None = None  # ... and a point on each side edge starting there (a, b)
        self.box: Box | None = None
        self._box_item = None
        self._found_item = None
        self._marks: list = []
        self._grid: list = []
        self._angle = 0.0
        self._turning: tuple[float, float] | None = None  # (angle at the press, direction of the press point)

        self.instruction = QtWidgets.QLabel()
        self.instruction.setWordWrap(True)
        self.instruction.setStyleSheet(step_style(1))

        self.scene = QtWidgets.QGraphicsScene(self)
        self.view = ZoomView(self.scene)
        self.view.dragged.connect(self._on_box)
        self.view.viewport().installEventFilter(self)  # a left drag turns the photo (out of the box mode)
        self.item = QtWidgets.QGraphicsPixmapItem(QtGui.QPixmap.fromImage(array_to_qimage(photo)))
        self.item.setTransformationMode(Qt.SmoothTransformation)
        h, w = photo.shape[:2]
        self.item.setTransformOriginPoint(w / 2, h / 2)
        self.scene.addItem(self.item)
        # one scene rect for every turn (the circle holding the photo): turning never moves the view under the mouse
        radius = 0.5 * np.hypot(w, h) * 1.03
        self.scene.setSceneRect(QtCore.QRectF(w / 2 - radius, h / 2 - radius, 2 * radius, 2 * radius))

        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setRange(-180.0, 180.0)
        self.spin.setDecimals(1)
        self.spin.setSingleStep(0.5)
        self.spin.setSuffix(" °")
        self.spin.setToolTip("Turn of the photo (clockwise on screen): drag on the photo, or type the angle")
        self.spin.valueChanged.connect(self.set_angle)
        self.box_btn = QtWidgets.QPushButton("Draw box")
        self.box_btn.setCheckable(True)
        self.box_btn.setStyleSheet("font-weight: bold;")
        self.box_btn.setToolTip("Then drag a box close around the riser (instead of turning the photo)")
        self.box_btn.toggled.connect(self._on_box_mode)
        self.use_btn = QtWidgets.QPushButton("Use these corners")
        self.use_btn.setStyleSheet("font-weight: bold;")
        self.use_btn.setToolTip("Place the corners found on the photo (they can still be dragged there)")
        self.use_btn.clicked.connect(self.accept)
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setToolTip("Close this window without corners")
        self.cancel_btn.clicked.connect(self.reject)
        for b in (self.box_btn, self.use_btn, self.cancel_btn):
            b.setAutoDefault(False)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("<b>1. Turn the photo upright:</b> drag on it (Shift: 15° steps), or type the "
                                       "angle"))
        row.addWidget(self.spin)
        row.addSpacing(24)
        row.addWidget(QtWidgets.QLabel("<b>2.</b>"))
        row.addWidget(self.box_btn)
        row.addStretch(1)
        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.use_btn)
        bottom.addWidget(self.cancel_btn)
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(self.instruction)
        box.addLayout(row)
        box.addWidget(self.view, 1)
        box.addLayout(bottom)
        self._on_box_mode(False)
        self._turn()

    # -- turning -----------------------------------------------------------------------------------------------------
    def angle(self) -> float:
        """Rotation of the photo on screen, degrees (clockwise)."""
        return self._angle

    def set_angle(self, degrees: float) -> None:
        """Turn the photo (degrees, clockwise on screen; brought into -180 .. 180, 0.1° steps)."""
        a = round(((float(degrees) + 180.0) % 360.0 - 180.0) * 10.0) / 10.0
        if a == self._angle and self.item.rotation() == a:
            return
        self._angle = a
        self.spin.blockSignals(True)
        self.spin.setValue(a)
        self.spin.blockSignals(False)
        self._turn()

    def _turn(self, *_) -> None:
        self.item.setRotation(self.angle())
        self.clear_box()
        self._draw_grid()
        self._update_instruction()

    def _centre(self) -> QtCore.QPointF:
        return self.item.mapToScene(self.item.transformOriginPoint())

    def _direction(self, pos) -> float:
        """Direction (degrees) of a viewport point seen from the photo centre."""
        p, c = self.view.mapToScene(pos), self._centre()
        return float(np.degrees(np.arctan2(p.y() - c.y(), p.x() - c.x())))

    def eventFilter(self, obj, event):
        """Out of the box mode, a left drag on the photo turns it about its centre, as one turns a dial: by the angle
        the mouse goes round the centre (Shift: the result in 15° steps). Wheel, middle drag and right click are left
        to the view (zoom, pan, whole photo)."""
        if obj is self.view.viewport() and not self.box_btn.isChecked():
            t = event.type()
            if t == QtCore.QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._turning = (self.angle(), self._direction(event.pos()))
                self.view.viewport().setCursor(Qt.ClosedHandCursor)
                return True
            if t == QtCore.QEvent.MouseMove and self._turning is not None:
                start, d0 = self._turning
                a = start + (self._direction(event.pos()) - d0)
                if event.modifiers() & Qt.ShiftModifier:
                    a = 15.0 * round(a / 15.0)
                self.set_angle(a)
                return True
            if t == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._turning is not None:
                self._turning = None
                self.view.viewport().setCursor(Qt.OpenHandCursor)
                return True
        return super().eventFilter(obj, event)

    def _draw_grid(self) -> None:
        """Dashed lines along x and y over the photo, to judge when the plate is upright."""
        for it in self._grid:
            self.scene.removeItem(it)
        r = self.item.sceneBoundingRect()
        pen = cosmetic_pen(QtGui.QColor(255, 255, 255, 140), 1, Qt.DashLine)
        self._grid = []
        for k in range(1, 8):
            x = r.left() + k * r.width() / 8
            y = r.top() + k * r.height() / 8
            self._grid.append(self.scene.addLine(x, r.top(), x, r.bottom(), pen))
            self._grid.append(self.scene.addLine(r.left(), y, r.right(), y, pen))
        for it in self._grid:
            it.setZValue(5)
            it.setAcceptedMouseButtons(Qt.NoButton)

    # -- the box -----------------------------------------------------------------------------------------------------
    def _on_box_mode(self, on: bool) -> None:
        """Box mode: a left drag draws the box (pressing "Redraw box" also removes the box drawn before)."""
        if on and self._box_item is not None:
            self.clear_box()
        self.view.drag_enabled = on
        self.view.viewport().setCursor(Qt.CrossCursor if on else Qt.OpenHandCursor)
        if on:
            self.status.setText("Drag a box close around the riser: each side a few pixels outside its edge.")
            self.status.setStyleSheet("color: #c05000; font-weight: bold;")
        self._update_buttons()

    def clear_box(self) -> None:
        for it in [self._box_item, self._found_item] + self._marks:
            if it is not None:
                self.scene.removeItem(it)
        self._box_item = self._found_item = None
        self._marks = []
        self.box = self.corners = self.pair = self.edge_points = None
        if hasattr(self, "use_btn"):
            self._update_buttons()

    def _update_buttons(self) -> None:
        self.use_btn.setEnabled(self.corners is not None)
        self.box_btn.setText("Redraw box" if self._box_item is not None else "Draw box")

    def box_from_scene(self, x0: float, y0: float, x1: float, y1: float) -> Box:
        """The box drawn on the turned photo (scene coordinates) as a Box on the original photo."""
        c = self.item.mapFromScene(QtCore.QPointF((x0 + x1) / 2, (y0 + y1) / 2))
        o = self.item.mapFromScene(QtCore.QPointF(0.0, 0.0))
        e = self.item.mapFromScene(QtCore.QPointF(1.0, 0.0))
        angle = float(np.arctan2(e.y() - o.y(), e.x() - o.x()))
        return Box(c.x(), c.y(), abs(x1 - x0), abs(y1 - y0), angle)

    def _on_box(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """A box drawn (box mode): find the corners; the drag turns the photo again."""
        self.clear_box()
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        self._box_item = self.scene.addRect(QtCore.QRectF(x0, y0, x1 - x0, y1 - y0), cosmetic_pen(COLOR_BOX, 2))
        self._box_item.setZValue(10)
        self.box_btn.setChecked(False)
        self.find(self.box_from_scene(x0, y0, x1, y1))

    def find(self, box: Box) -> bool:
        """Find the corners for a box and draw them (the user then confirms with "Use these corners"); not found:
        say why."""
        self.box = box
        if box.w < 20 or box.h < 20:
            self.status.setText("The box is too small: “Redraw box” and drag a box around the whole riser.")
            self.status.setStyleSheet("color: #c00000;")
            self._update_buttons()
            return False
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = find_riser(self.photo, box)
        except ValueError as exc:
            self.corners = None
            self.status.setText(f"No riser found in this box: {exc}. Is the plate upright (tab up)? “Redraw box” close "
                                "around the riser (each side a few pixels outside its edge).")
            self.status.setStyleSheet("color: #c00000;")
            self._update_buttons()
            return False
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.corners, self.pair, self.edge_points = found.corners, found.pair, found.edge_points
        pts = [self.item.mapToScene(QtCore.QPointF(x, y)) for x, y in self.corners]
        if self.pair is None:
            self._found_item = self.scene.addPolygon(QtGui.QPolygonF(pts), cosmetic_pen(COLOR_FOUND, 2))
            numbers = [1, 2, 3, 4]
        else:  # the edge between the two corners, and the side edges from them to the points a, b
            ends = [self.item.mapToScene(QtCore.QPointF(x, y)) for x, y in self.edge_points]
            path = QtGui.QPainterPath(ends[0])
            for p in (pts[0], pts[1], ends[1]):
                path.lineTo(p)
            self._found_item = self.scene.addPath(path, cosmetic_pen(COLOR_FOUND, 2))
            numbers = [k + 1 for k in self.pair]
            for label, p in zip("ab", ends):
                self._marks.append(self._mark(p, label))
        self._found_item.setZValue(11)
        for k, p in zip(numbers, pts):  # the corners, numbered in the plate's click order
            self._marks.append(self._mark(p, str(k)))
        if self.pair is None:
            text = "Corners found (green)."
        else:
            names = [rect_corners((0, 0, 1, 1))[k][0].split(" (")[0] for k in self.pair]
            text = (f"Only two corners of the riser are on the photo (the box goes past it): {names[0]} and "
                    f"{names[1]} found, with the two side edges (points a, b): the photo window takes them in its "
                    "two-corner mode.")
        self.status.setText(text + " Check them against the riser edges (wheel = zoom), then “Use these corners”, or "
                            "“Redraw box”. A substrate covering more than half of an edge can be taken for it: "
                            "check that edge.")
        self.status.setStyleSheet("color: #18802a; font-weight: bold;")
        self._update_buttons()
        return True

    def _mark(self, p, label: str):
        r = 6
        mark = self.scene.addEllipse(-r, -r, 2 * r, 2 * r, cosmetic_pen(COLOR_FOUND, 2))
        mark.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        mark.setPos(p)
        text = QtWidgets.QGraphicsSimpleTextItem(label, mark)
        text.setBrush(QtGui.QBrush(COLOR_FOUND))
        text.setPos(r + 1, -r - 14)
        mark.setZValue(12)
        return mark

    def _update_instruction(self) -> None:
        self.instruction.setText(
            "Find the corners of the riser (sample area) from its edges. 1. Turn the photo until the plate is upright "
            "(tab up, its edges along the dashed lines): drag on the photo, as one turns a dial (Shift: 15° steps), "
            "or type the angle. 2. Press “Draw box” and drag a box close around the riser: each side a few pixels "
            "outside its edge (the edge is looked for just inside the box line). The corners found are drawn in "
            "green: check them, then “Use these corners” (they can still be dragged on the photo). Wheel = zoom, "
            "middle drag = pan, right click = whole photo.")
