"""Shared parts of the photo dialogs: a photo registered on the plate model.

PhotoRegistration shows the photo (left) and the plate model (right). The
reference points (corners of a plate rectangle: the sample area, or a
substrate) are numbered in the right view, the next one to click in red;
each click on the photo places that point. With four points a homography
maps the photo onto the plate model, the rectified photo is laid over it, and
the cursor shows plate coordinates in both views.

Two-corner mode (photo from above that does not show the whole sample area):
two neighbouring corners are clicked; the two side edges that start at them are
then drawn on the photo with a point on each (a, b, orange), which the user
drags onto the real edge if the outline does not follow it. Rotation, scale and
shift are fitted to the corners and the edge points (least squares).

Photo at an angle (use_3d): the four corners, then point pairs: a plate corner
clicked on the photo, then the same corner on the plate model (only the known
corners of the back plate, tab, chamfer, contact block can be picked there;
they are marked, each with its height). With at least two of them a pinhole
camera model is fitted to all the points; it corrects the perspective at every
height.
"""

from __future__ import annotations

from typing import Callable

import numpy as np

from ._qt import QtCore, QtGui, QtWidgets, Signal
from .plate_editor import cosmetic_pen, draw_plate_items
from ..core.geometry import PlateGeometry, Rect
from ..alignment.photo import (
    Rectified, adjacent_pair, apply_homography, camera_diagnostics, camera_matrix, check_corners, check_mirror_3d,
    edge_handle, homography, plane_homography, plate_view_bounds, rect_corners, rectify, reference_points_3d,
    side_edges, two_corner_transform,
)

Qt = QtCore.Qt

COLOR_CORNER = QtGui.QColor("#00b4ff")
COLOR_MODEL = QtGui.QColor("#00b4ff")
COLOR_NEXT = QtGui.QColor("#e00000")
COLOR_TODO = QtGui.QColor("#808080")
COLOR_EDGE = QtGui.QColor("#ff8c00")  # side edges of the two-corner mode, and their points on the photo
EDGE_LABELS = ("a", "b")
COLOR_PAIR = QtGui.QColor("#d000d0")  # photo at an angle: extra points marked on the photo and on the model
MIN_PAIRS_OFF_TOP = 2  # extra points not on the riser top needed for the camera model (with the 4 corners)
PICK_PX = 30  # a click on the model picks the plate corner within this distance (screen px)
PICK_MM = 1.5  # ... and at most this far (plate mm)
DRAG_PX = 4  # a left press moved less than this is a click
# the steps of a window (tabs, radio buttons): each in its own colour, in bold
STEP_COLORS = ("#0060c0", "#c05000", "#7a2ea0")


def step_style(step: int) -> str:
    """Style sheet of the label / button of step 1, 2, 3: bold, in the step's colour."""
    return f"font-weight: bold; color: {STEP_COLORS[(step - 1) % len(STEP_COLORS)]};"


def color_tabs(tabs: QtWidgets.QTabWidget) -> None:
    """Tabs named "Step 1 …", "Step 2 …": bold, each in its step's colour."""
    # a bold font on the tab bar itself (not a style sheet): the tabs are sized for the bold text, none is cut
    bar = tabs.tabBar()
    font = bar.font()
    font.setBold(True)
    bar.setFont(font)
    bar.setElideMode(Qt.ElideNone)
    for i in range(tabs.count()):
        tabs.tabBar().setTabTextColor(i, QtGui.QColor(STEP_COLORS[i % len(STEP_COLORS)]))


def qimage_to_array(image: QtGui.QImage) -> np.ndarray:
    image = image.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h, bpl = image.width(), image.height(), image.bytesPerLine()
    ptr = image.constBits()
    if hasattr(ptr, "setsize"):  # PyQt5
        ptr.setsize(bpl * h)
    data = np.frombuffer(ptr, np.uint8, count=bpl * h).reshape(h, bpl)
    return data[:, : 3 * w].reshape(h, w, 3).copy()


def array_to_qimage(arr: np.ndarray, fmt=QtGui.QImage.Format_RGB888) -> QtGui.QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QtGui.QImage(arr.data, w, h, arr.strides[0], fmt).copy()


def read_photo(path: str, parent=None) -> np.ndarray | None:
    reader = QtGui.QImageReader(path)
    reader.setAutoTransform(True)  # phone photos: EXIF orientation
    image = reader.read()
    if image.isNull():
        QtWidgets.QMessageBox.warning(parent, "Open photo", f"The photo could not be read:\n{path}\n\n"
                                      f"{reader.errorString()}")
        return None
    return qimage_to_array(image)


class ZoomView(QtWidgets.QGraphicsView):
    """Wheel = zoom, middle drag = pan, right click = fit; left click / drag reported in scene coordinates."""

    clicked = Signal(float, float)
    dragged = Signal(float, float, float, float)  # x0, y0, x1, y1 (only with drag_enabled)
    hovered = Signal(float, float)
    left = Signal()

    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.setMinimumSize(360, 360)
        self.drag_enabled = False
        self._zoomed = False  # the user zoomed: a resize (e.g. scroll bars appearing) must not refit
        self._pan: QtCore.QPoint | None = None
        self._press: QtCore.QPoint | None = None
        self._band: QtWidgets.QGraphicsRectItem | None = None

    def fit(self) -> None:
        self._zoomed = False
        if not self.sceneRect().isEmpty():
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._zoomed:
            self.fit()

    def wheelEvent(self, event):
        f = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        scale = self.transform().m11() * f
        view = self.viewport().rect()
        rect = self.sceneRect()
        fit_scale = min(view.width() / max(rect.width(), 1e-9), view.height() / max(rect.height(), 1e-9))
        if f < 1 and scale < fit_scale * 0.5:
            return
        self._zoomed = True
        self.scale(f, f)

    def _on_marker(self, pos) -> bool:
        return any(it.flags() & QtWidgets.QGraphicsItem.ItemIsMovable for it in self.items(pos))

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.RightButton:
            self.fit()
            return
        if event.button() == Qt.LeftButton and not self._on_marker(event.pos()):
            self._press = event.pos()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        p = self.mapToScene(event.pos())
        self.hovered.emit(p.x(), p.y())
        if self._pan is not None:
            d = event.pos() - self._pan
            self._pan = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        if self._press is not None:
            if self.drag_enabled and (event.pos() - self._press).manhattanLength() >= DRAG_PX:
                r = QtCore.QRectF(self.mapToScene(self._press), p).normalized()
                if self._band is None:
                    self._band = self.scene().addRect(r, cosmetic_pen("#18c418", 1.5, Qt.DashLine))
                    self._band.setZValue(50)
                self._band.setRect(r)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pan is not None and event.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            return
        if self._press is not None and event.button() == Qt.LeftButton:
            p0, p1 = self.mapToScene(self._press), self.mapToScene(event.pos())
            moved = (event.pos() - self._press).manhattanLength() >= DRAG_PX
            self._press = None
            if self._band is not None:
                self.scene().removeItem(self._band)
                self._band = None
            if moved and self.drag_enabled:
                self.dragged.emit(p0.x(), p0.y(), p1.x(), p1.y())
            elif not moved:
                self.clicked.emit(p1.x(), p1.y())
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        self.left.emit()
        super().leaveEvent(event)


class PointPair:
    """Photo at an angle: a point marked on the photo and the same point on the plate model (height w)."""

    def __init__(self, photo_item):
        self.photo_item = photo_item
        self.model_item = None
        self.name = ""
        self.w = 0.0

    @property
    def done(self) -> bool:
        return self.model_item is not None

    @property
    def px(self) -> tuple[float, float]:
        return (self.photo_item.pos().x(), self.photo_item.pos().y())

    @property
    def plate(self) -> tuple[float, float, float]:
        return (self.model_item.pos().x(), -self.model_item.pos().y(), self.w)


class CornerItem(QtWidgets.QGraphicsEllipseItem):
    """Draggable marker of a point clicked on the photo (constant size on screen)."""

    R = 7

    def __init__(self, index: int, on_moved: Callable[[], None], label: str | None = None, color=None):
        super().__init__(-self.R, -self.R, 2 * self.R, 2 * self.R)
        self.on_moved = on_moved
        color = COLOR_CORNER if color is None else QtGui.QColor(color)
        self.setFlags(QtWidgets.QGraphicsItem.ItemIsMovable | QtWidgets.QGraphicsItem.ItemSendsGeometryChanges
                      | QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        self.setPen(cosmetic_pen(color, 2))
        fill = QtGui.QColor(color)
        fill.setAlpha(60)
        self.setBrush(QtGui.QBrush(fill))
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(20)
        for x0, y0, x1, y1 in ((-self.R - 4, 0, self.R + 4, 0), (0, -self.R - 4, 0, self.R + 4)):
            QtWidgets.QGraphicsLineItem(x0, y0, x1, y1, self).setPen(cosmetic_pen(color, 1))
        label = QtWidgets.QGraphicsSimpleTextItem(str(index + 1) if label is None else label, self)
        label.setBrush(QtGui.QBrush(color))
        font = label.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 2)
        label.setFont(font)
        label.setPos(self.R + 2, -self.R - 16)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged:
            self.on_moved()
        return super().itemChange(change, value)


class RefMarker(QtWidgets.QGraphicsEllipseItem):
    """Numbered reference point in the plate view: red = click it next on the photo, blue = placed."""

    R = 9

    def __init__(self, index: int):
        super().__init__(-self.R, -self.R, 2 * self.R, 2 * self.R)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        self.setZValue(30)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.label = QtWidgets.QGraphicsSimpleTextItem(str(index + 1), self)
        font = self.label.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 3)
        self.label.setFont(font)
        rect = self.label.boundingRect()
        self.label.setPos(-rect.width() / 2, -rect.height() / 2)

    def set_state(self, state: str) -> None:
        color = {"next": COLOR_NEXT, "done": COLOR_CORNER}.get(state, COLOR_TODO)
        big = state == "next"
        r = self.R + (4 if big else 0)
        self.setRect(-r, -r, 2 * r, 2 * r)
        self.setPen(cosmetic_pen(color, 3 if big else 2))
        self.setBrush(QtGui.QBrush(QtGui.QColor(255, 255, 255, 220)))
        self.label.setBrush(QtGui.QBrush(color))


class PhotoRegistration(QtWidgets.QWidget):
    """Photo (left) registered on the plate model (right) by four reference points."""

    changed = Signal()  # photo, points or registration changed
    plateClicked = Signal(float, float)  # u, v: click on the right view, or on the registered photo
    plateDragged = Signal(float, float, float, float)  # u0, v0, u1, v1 (right view, with drag_enabled)

    def __init__(self, plate: PlateGeometry, ref_rect: Rect, ref_label: str, view_bounds: Rect, px_per_mm: float,
                 parent=None):
        super().__init__(parent)
        self.plate = plate
        self.photo: np.ndarray | None = None
        self.corners: list[CornerItem] = []
        self.rectified: Rectified | None = None
        self.h: np.ndarray | None = None  # plate -> photo (the plane of the reference points)
        self.camera: np.ndarray | None = None  # 3 x 4 camera matrix (3D correction), None: one plane only
        self.camera_rms = 0.0  # px, residual of the clicked points with the camera model
        self.camera_diag: dict | None = None  # tilt_deg, px_per_mm, height_shift_per_mm, ...
        self.use_3d = False  # 3D correction: points at several heights (optional, sample area of the plate only)
        self.two_corners: tuple[int, int] | None = None  # two-corner mode: indices of rect_corners (neighbours)
        self.edge_items: list[CornerItem | None] = []  # two-corner mode: the point on each side edge (None: off photo)
        self.fit_rms = 0.0  # mm, two-corner mode: residual of the corners and edge points
        self.fit_residuals: np.ndarray | None = None
        self._placing = False  # edge points being placed by the program (not dragged by the user)
        self._edge_model_items: list[QtWidgets.QGraphicsItem] = []  # side edges in the plate view
        self.ref_heights: list[float] = []
        self.pairs: list[PointPair] = []  # photo at an angle: extra points marked on the photo and on the model
        self.pair_residuals: list[float] = []  # px, of each pair with the camera model
        self.camera_note = ""  # photo at an angle: why there is no camera model yet
        self._choice_items: list[QtWidgets.QGraphicsItem] = []  # photo at an angle: the corners that can be paired
        self.error = ""
        self.cursor_text: Callable[[float, float], str] | None = None  # extra text for the cursor read-out
        self._photo_overlay: list[QtWidgets.QGraphicsItem] = []
        self._overlay_shapes: list = []
        self._corner_lines: list[QtWidgets.QGraphicsItem] = []  # lines joining the clicked points
        self._rubber: list[QtWidgets.QGraphicsLineItem] = []  # dashed: last point -> cursor while picking
        self._cursor: tuple[float, float] | None = None

        self.photo_scene = QtWidgets.QGraphicsScene(self)
        self.photo_view = ZoomView(self.photo_scene)
        self.photo_view.clicked.connect(self._on_photo_click)
        self.photo_view.hovered.connect(self._on_photo_hover)
        self.photo_view.left.connect(self._on_photo_leave)
        self.photo_item =QtWidgets.QGraphicsPixmapItem()
        self.photo_item.setTransformationMode(Qt.SmoothTransformation)
        self.photo_scene.addItem(self.photo_item)

        self.plate_scene = QtWidgets.QGraphicsScene(self)
        draw_plate_items(self.plate_scene, plate)
        for it in self.plate_scene.items():
            it.setAcceptedMouseButtons(Qt.NoButton)
        self.rect_item = QtWidgets.QGraphicsPixmapItem()
        self.rect_item.setTransformationMode(Qt.SmoothTransformation)
        self.rect_item.setZValue(5)
        self.rect_item.setOpacity(0.8)
        self.plate_scene.addItem(self.rect_item)
        self._model_items = []
        u0, v0, u1, v1 = plate_view_bounds(plate, 1.0)
        self.plate_scene.setSceneRect(QtCore.QRectF(u0, -v1, u1 - u0, v1 - v0))
        self.plate_view = ZoomView(self.plate_scene)
        self.plate_view.clicked.connect(lambda x, y: self._on_plate_view_click(x, -y))
        self.plate_view.dragged.connect(lambda x0, y0, x1, y1: self.plateDragged.emit(
            min(x0, x1), -max(y0, y1), max(x0, x1), -min(y0, y1)))
        self.plate_view.hovered.connect(lambda x, y: self._show_cursor(x, -y))
        self.plate_view.left.connect(lambda: self.cursor_label.setText(self._idle_cursor_text()))
        self.ref_markers: list[RefMarker] = []
        self.set_reference(ref_rect, ref_label, view_bounds, px_per_mm)

        self.photo_title = QtWidgets.QLabel()
        self.cursor_label = QtWidgets.QLabel()
        self.cursor_label.setStyleSheet("font-family: monospace;")
        self.opacity = QtWidgets.QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(80)
        self.opacity.setMaximumWidth(120)
        self.opacity.setToolTip("Opacity of the photo over the plate model")
        self.opacity.valueChanged.connect(lambda v: self.rect_item.setOpacity(v / 100))

        left = QtWidgets.QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.photo_title)
        left.addWidget(self.photo_view, 1)
        left_w = QtWidgets.QWidget()
        left_w.setLayout(left)
        right = QtWidgets.QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        title = QtWidgets.QHBoxLayout()
        title.addWidget(QtWidgets.QLabel("<b>Plate model</b> (front view, tab up)"))
        title.addStretch(1)
        title.addWidget(QtWidgets.QLabel("photo opacity"))
        title.addWidget(self.opacity)
        right.addLayout(title)
        right.addWidget(self.plate_view, 1)
        right_w = QtWidgets.QWidget()
        right_w.setLayout(right)
        split = QtWidgets.QSplitter()
        split.addWidget(left_w)
        split.addWidget(right_w)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(split, 1)
        box.addWidget(self.cursor_label)
        self._update_markers()

    # -- reference -----------------------------------------------------------------
    def set_reference(self, ref_rect: Rect, ref_label: str, view_bounds: Rect, px_per_mm: float) -> None:
        """Reference rectangle whose corners are clicked, and the plate rectangle the photo is mapped on
        (view_bounds, at px_per_mm); clears the clicked points."""
        self.ref_rect, self.ref_label, self.view_bounds, self.px_per_mm = ref_rect, ref_label, view_bounds, px_per_mm
        self._make_ref_points()
        for it in self._model_items:
            self.plate_scene.removeItem(it)
        pen = cosmetic_pen(COLOR_MODEL, 1.2)
        outline = QtGui.QPolygonF([QtCore.QPointF(u, -v) for u, v in self.plate.outline()])
        self._model_items = [self.plate_scene.addPolygon(outline, pen)]
        for u0, v0, u1, v1 in self.model_rects():
            self._model_items.append(self.plate_scene.addRect(QtCore.QRectF(u0, -v1, u1 - u0, v1 - v0), pen))
        for it in self._model_items:
            it.setZValue(8)
            it.setAcceptedMouseButtons(Qt.NoButton)
        if self.corners:
            self.clear_corners()

    def set_3d(self, enabled: bool) -> None:
        """Photo at an angle (3D correction) on / off: with it the four corners are followed by point pairs marked on
        the photo and on the plate model, at least two of them off the riser top. Clears the points."""
        self.use_3d = bool(enabled)
        if self.use_3d:
            self.two_corners = None
        self._make_ref_points()
        self.clear_corners()

    def set_two_corners(self, pair: tuple[int, int] | None) -> None:
        """Two-corner mode (photo from above that does not show the whole sample area): `pair` = two neighbouring
        corners of the reference rectangle (indices of rect_corners: 0 top left, 1 top right, 2 bottom right,
        3 bottom left); None: back to the four corners. Clears the points."""
        self.two_corners = None if pair is None else adjacent_pair(*pair)
        if self.two_corners is not None:
            self.use_3d = False
        self._make_ref_points()
        self.clear_corners()

    def side_edges(self):
        return side_edges(self.ref_rect, self.two_corners) if self.two_corners is not None else []

    def _make_ref_points(self) -> None:
        top = self.plate.total_thickness
        corners = rect_corners(self.ref_rect)
        self.ref_points = corners if self.two_corners is None else [corners[i] for i in self.two_corners]
        self.ref_heights = [top] * len(self.ref_points)
        for m in self.ref_markers + self._edge_model_items:
            self.plate_scene.removeItem(m)
        self.ref_markers = [RefMarker(i) for i in range(len(self.ref_points))]
        for marker, (_, (u, v)) in zip(self.ref_markers, self.ref_points):
            marker.setPos(u, -v)
            self.plate_scene.addItem(marker)
        self._edge_model_items = []
        if hasattr(self, "_choice_items"):
            self._draw_corner_choices()
        for e, label in zip(self.side_edges(), EDGE_LABELS):  # the side edges, with the letter of their point
            (u, v), (du, dv) = e.corner, e.direction
            line = self.plate_scene.addLine(u, -v, u + e.length * du, -(v + e.length * dv),
                                            cosmetic_pen(COLOR_EDGE, 3))
            text = QtWidgets.QGraphicsSimpleTextItem(label)
            text.setBrush(QtGui.QBrush(COLOR_EDGE))
            font = text.font()
            font.setBold(True)
            font.setPointSize(font.pointSize() + 3)
            text.setFont(font)
            text.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            text.setPos(u + 0.75 * e.length * du, -(v + 0.75 * e.length * dv))
            self.plate_scene.addItem(text)
            for it in (line, text):
                it.setZValue(25)
                it.setAcceptedMouseButtons(Qt.NoButton)
                self._edge_model_items.append(it)
        if hasattr(self, "cursor_label"):
            self._update_markers()

    def model_rects(self) -> list[Rect]:
        rects = [self.plate.riser_bounds()] + ([self.plate.contact_block] if self.plate.contact_block else [])
        return rects + ([self.ref_rect] if self.ref_rect not in rects else [])

    def _update_markers(self) -> None:
        n = len(self.corners)
        for i, m in enumerate(self.ref_markers):
            m.set_state("done" if i < n else "next" if i == n else "todo")

    def corner_instruction(self) -> str | None:
        """What to click next, or None when the four points are placed."""
        if self.photo is None:
            return None
        n = len(self.corners)
        if n >= len(self.ref_points):
            return self.pair_instruction() if self.use_3d else None
        name, (u, v) = self.ref_points[n]
        what = f"{name} corner of {self.ref_label} (x = {u:g}, y = {v:g} mm)"
        if self.two_corners is not None and n == 1:
            what += " (the dashed line from point 1 should follow the edge between the two corners)"
        return (f"Click on the photo the point {n + 1} shown in red in the right view: {what}. Wheel = zoom, middle drag = pan, right click = "
                "whole view; markers can be dragged afterwards.")

    def pairs_off_top(self) -> int:
        top = self.plate.total_thickness
        return sum(1 for p in self.pairs if p.done and abs(p.w - top) >= 1.5)

    def pair_instruction(self) -> str | None:
        """Photo at an angle, once the four corners are placed: what to do with the point pairs (None: enough)."""
        k = len(self.pairs) + 4
        if self.pairs and not self.pairs[-1].done:
            return (f"Now click the same corner {k} on the plate model (right view): one of the grey circles. A wrong "
                    "point on the photo: click it again elsewhere, or Undo last point.")
        missing = MIN_PAIRS_OFF_TOP - self.pairs_off_top()
        if missing <= 0:
            return None if self.camera is not None else self.camera_note or None
        if missing > 0:
            return (f"Point {k + 1}: click on the photo a corner of the plate at another height (back plate, tab, "
                    "chamfer, contact block: the grey circles in the right view), then the same corner on the plate "
                    f"model. {missing} more needed for the 3D correction. Wheel = zoom, middle drag = pan.")
        return None

    # -- photo and points ----------------------------------------------------------
    def load_photo(self, path: str) -> bool:
        rgb = read_photo(path, self)
        if rgb is None:
            return False
        self.set_photo(rgb)
        return True

    def set_photo(self, rgb: np.ndarray) -> None:
        self.photo = rgb
        self.photo_item.setPixmap(QtGui.QPixmap.fromImage(array_to_qimage(rgb)))
        h, w = rgb.shape[:2]
        m = 0.15 * max(w, h)  # margin: points at the photo edge can be centred when zoomed in
        self.photo_scene.setSceneRect(QtCore.QRectF(-m, -m, w + 2 * m, h + 2 * m))
        self.clear_corners()
        self.photo_view.fit()

    def clear_corners(self) -> None:
        for c in self.corners:
            self.photo_scene.removeItem(c)
        self.corners = []
        self._clear_edge_items()
        self._clear_pairs()
        self._registration_changed()

    def undo_corner(self) -> bool:
        """Remove the last point clicked (the others stay): the point of an unfinished pair, else the model point of
        the last pair (its photo point then waits for a new model click), else the last corner. False if none."""
        if self.pairs:
            last = self.pairs[-1]
            if last.done:
                self.plate_scene.removeItem(last.model_item)
                last.model_item = None
            else:
                self.photo_scene.removeItem(last.photo_item)
                self.pairs.pop()
            self._registration_changed()
            return True
        if not self.corners:
            return False
        self.photo_scene.removeItem(self.corners.pop())
        self._clear_edge_items()
        self._registration_changed()
        return True

    def set_corners(self, points) -> None:
        """Place all the points (photo pixel coordinates). Two-corner mode: the two corners, optionally followed by
        the point of each side edge (None: that edge is not on the photo); missing ones are placed by the program."""
        for c in self.corners:
            self.photo_scene.removeItem(c)
        self.corners = []
        self._clear_edge_items()
        points = list(points)
        n = len(self.ref_points)
        self._placing = True  # no registration until all are placed
        try:
            for x, y in points[:n]:
                self._add_corner(x, y)
            if self.two_corners is not None and len(points) > n:
                for k, p in enumerate(points[n:n + 2]):
                    self.edge_items.append(None if p is None else self._add_edge_item(k, *p, moved=True))
        finally:
            self._placing = False
        self._registration_changed()

    def corner_positions(self) -> list[tuple[float, float]]:
        return [(c.pos().x(), c.pos().y()) for c in self.corners]

    # -- photo at an angle: point pairs (photo <-> plate model) ---------------------------------------------------
    def set_pairs(self, pairs) -> None:
        """Place point pairs: [(plate corner (u, v, w) mm, as in reference_points_3d, (x, y) photo px), …]."""
        self._clear_pairs()
        self._placing = True
        try:
            for (u, v, w), (x, y) in pairs:
                self._set_model_point(self._new_pair(x, y), self._corner_name(u, v, w), u, v, w)
        finally:
            self._placing = False
        self._registration_changed()

    def pair_list(self) -> list[tuple[str, tuple[float, float, float], tuple[float, float]]]:
        """The finished pairs: (corner name, (u, v, w) plate mm, (x, y) photo px)."""
        return [(p.name, p.plate, p.px) for p in self.pairs if p.done]

    def corner_choices(self) -> list[tuple[str, tuple[float, float, float]]]:
        """The plate corners that can be paired (not the sample-area corners: those are clicked first)."""
        return reference_points_3d(self.plate)[4:]

    def _corner_name(self, u: float, v: float, w: float) -> str:
        for name, (cu, cv, cw) in self.corner_choices():
            if np.allclose((cu, cv, cw), (u, v, w), atol=1e-6):
                return name
        return f"x = {u:g}, y = {v:g}, w = {w:g} mm"

    def pick_corner(self, u: float, v: float) -> tuple[str, tuple[float, float, float]] | None:
        """The plate corner nearest a click on the model (within PICK_PX on screen) not used yet; None if none."""
        used = {p.name for p in self.pairs if p.done}
        free = [c for c in self.corner_choices() if c[0] not in used]
        if not free:
            return None
        name, xyz = min(free, key=lambda c: np.hypot(c[1][0] - u, c[1][1] - v))
        scale = self.plate_view.transform().m11()
        tol = min(PICK_PX / scale if scale > 0 else PICK_MM, PICK_MM)
        return (name, xyz) if np.hypot(xyz[0] - u, xyz[1] - v) <= tol else None
    def _clear_pairs(self) -> None:
        for p in self.pairs:
            self.photo_scene.removeItem(p.photo_item)
            if p.model_item is not None:
                self.plate_scene.removeItem(p.model_item)
        self.pairs = []

    def _new_pair(self, x: float, y: float) -> PointPair:
        k = len(self.pairs) + 5
        item = CornerItem(k - 1, lambda: None, str(k), COLOR_PAIR)
        item.on_moved = self._on_pair_moved
        item.setToolTip("Point on the photo; the same point is marked on the plate model (right)")
        pair = PointPair(item)
        self.pairs.append(pair)
        self.photo_scene.addItem(item)
        item.setPos(x, y)
        return pair

    def _set_model_point(self, pair: PointPair, name: str, u: float, v: float, w: float) -> None:
        k = self.pairs.index(pair) + 5
        item = CornerItem(k - 1, lambda: None, str(k), COLOR_PAIR)
        item.setFlag(QtWidgets.QGraphicsItem.ItemIsMovable, False)  # fixed on its corner: Undo to change it
        item.setAcceptedMouseButtons(Qt.NoButton)
        item.setCursor(Qt.ArrowCursor)
        item.setToolTip(f"{name} ({w:g} mm above the back face)")
        pair.model_item, pair.name, pair.w = item, name, w
        self.plate_scene.addItem(item)
        item.setPos(u, -v)

    def _draw_corner_choices(self) -> None:
        """Photo at an angle: grey circles on the plate corners that can be paired (with their names as tips)."""
        for it in self._choice_items:
            self.plate_scene.removeItem(it)
        self._choice_items = []
        if not self.use_3d:
            return
        r = 6
        for name, (u, v, w) in self.corner_choices():
            item = QtWidgets.QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
            item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            item.setPen(cosmetic_pen(COLOR_TODO, 1.5))
            item.setBrush(QtGui.QBrush(QtGui.QColor(255, 255, 255, 160)))
            item.setToolTip(f"{name} ({w:g} mm above the back face)")
            item.setZValue(19)
            item.setPos(u, -v)
            self.plate_scene.addItem(item)
            self._choice_items.append(item)

    def _on_plate_view_click(self, u: float, v: float) -> None:
        pending = self.pairs[-1] if self.pairs and not self.pairs[-1].done else None
        if self.use_3d and pending is not None:
            corner = self.pick_corner(u, v)
            if corner is None:
                self.camera_note = "Click on a plate corner (grey circle) not used yet."
                self.changed.emit()
                return
            name, (cu, cv, cw) = corner
            self._set_model_point(pending, name, cu, cv, cw)
            self._registration_changed()
            return
        self.plateClicked.emit(u, v)

    def _on_pair_moved(self) -> None:
        if not self._placing:
            self._registration_changed()

    def edge_positions(self) -> list[tuple[float, float] | None]:
        """Two-corner mode: the point on each side edge (None: that edge is not on the photo)."""
        return [None if it is None else (it.pos().x(), it.pos().y()) for it in self.edge_items]

    def all_positions(self) -> list:
        """Everything set_corners takes back: the clicked points, then (two-corner mode) the edge points."""
        return self.corner_positions() + (self.edge_positions() if self.two_corners is not None else [])

    def _add_edge_item(self, k: int, x: float, y: float, moved: bool = False) -> CornerItem:
        item = CornerItem(k, lambda: None, EDGE_LABELS[k], COLOR_EDGE)
        item.on_moved = lambda: self._on_edge_moved(item)
        item.moved = moved  # dragged by the user (kept) or placed by the program (follows the corners)
        item.setToolTip("Point on a side edge: drag it onto the real edge of the riser (anywhere along it)")
        self.photo_scene.addItem(item)
        item.setPos(x, y)
        return item

    def _clear_edge_items(self) -> None:
        for it in self.edge_items:
            if it is not None:
                self.photo_scene.removeItem(it)
        self.edge_items = []

    def _on_edge_moved(self, item) -> None:
        if self._placing:
            return
        item.moved = True
        self._registration_changed()

    def _place_edge_items(self, h0: np.ndarray, edges) -> None:
        """Put the point of each side edge where the two corners alone predict it (those the user dragged stay)."""
        self._placing = True
        try:
            if len(self.edge_items) != len(edges):
                self._clear_edge_items()
                self.edge_items = [None] * len(edges)
            for k, e in enumerate(edges):
                item = self.edge_items[k]
                if item is not None and item.moved:
                    continue
                p = edge_handle(h0, e, self.photo.shape)
                if p is None:
                    if item is not None:
                        self.photo_scene.removeItem(item)
                    self.edge_items[k] = None
                elif item is None:
                    self.edge_items[k] = self._add_edge_item(k, *p)
                else:
                    item.setPos(*p)
        finally:
            self._placing = False

    def _two_corner_registration(self, pts, ref) -> np.ndarray:
        """Plate -> photo from the two corners and the side-edge points (placing those not yet dragged)."""
        edges = self.side_edges()
        t0 = two_corner_transform(pts, ref)[0]
        self._place_edge_items(np.linalg.inv(t0), edges)
        used = [(p, e) for p, e in zip(self.edge_positions(), edges) if p is not None]
        t, self.fit_rms, self.fit_residuals = two_corner_transform(pts, ref, [p for p, _ in used],
                                                                   [e for _, e in used])
        h = np.linalg.inv(t)
        return h / h[2, 2]

    def _add_corner(self, x: float, y: float) -> None:
        item = CornerItem(len(self.corners), self._on_corner_moved)
        self.corners.append(item)
        self.photo_scene.addItem(item)
        item.setPos(x, y)

    def _on_corner_moved(self) -> None:
        if self._placing:
            return
        if len(self.corners) == len(self.ref_points):
            self._registration_changed()
        else:
            self._redraw_corner_lines()

    # -- lines joining the clicked points: the user sees whether they follow the plate edges --
    def _corner_groups(self) -> list[tuple[list[int], bool]]:
        """Point indices joined by lines, and whether the group closes: the four sample-area corners (a closed
        outline); in 3D mode also the back plate top edge and the tab top edge."""
        if self.two_corners is not None:
            return [([0, 1], False)]
        return [([0, 1, 2, 3], True)]

    def _redraw_corner_lines(self) -> None:
        for it in self._corner_lines:
            self.photo_scene.removeItem(it)
        self._corner_lines = []
        pts = self.corner_positions()
        pen = cosmetic_pen(COLOR_CORNER, 1.5)
        for group, closed in self._corner_groups():
            placed = [pts[i] for i in group if i < len(pts)]
            if len(placed) < 2:
                continue
            if closed and len(placed) == len(group):
                placed.append(placed[0])
            path = QtGui.QPainterPath(QtCore.QPointF(*placed[0]))
            for p in placed[1:]:
                path.lineTo(QtCore.QPointF(*p))
            item = self.photo_scene.addPath(path, pen)
            item.setZValue(15)
            item.setAcceptedMouseButtons(Qt.NoButton)
            self._corner_lines.append(item)
        if self.two_corners is not None and len(pts) == 2:  # each side edge: from its corner through its point
            for corner, item in zip(pts, self.edge_items):
                if item is None:
                    continue
                line = self.photo_scene.addLine(corner[0], corner[1], item.pos().x(), item.pos().y(),
                                                cosmetic_pen(COLOR_EDGE, 1.5, Qt.DashLine))
                line.setZValue(15)
                line.setAcceptedMouseButtons(Qt.NoButton)
                self._corner_lines.append(line)
        self._redraw_rubber()

    def _redraw_pair_labels(self) -> None:
        """Pairs with the camera model: each photo point shows its mismatch (px) in its tooltip, red when large."""
        for p, r in zip([p for p in self.pairs if p.done], self.pair_residuals + [None] * len(self.pairs)):
            p.photo_item.setToolTip("Point on the photo; the same point is marked on the plate model (right)"
                                    + ("" if r is None else f"\nmismatch with the camera model: {r:.1f} px"))

    def _redraw_rubber(self) -> None:
        """Dashed line(s) from the last point of the group being clicked to the cursor (and back to its first point
        before the last corner of a closed outline), so the next edge can be followed before clicking."""
        for it in self._rubber:
            self.photo_scene.removeItem(it)
        self._rubber = []
        n = len(self.corners)
        if self._cursor is None or self.photo is None or n >= len(self.ref_points):
            return
        cx, cy = self._cursor
        pts = self.corner_positions()
        pen = cosmetic_pen(COLOR_NEXT, 1.2, Qt.DashLine)
        for group, closed in self._corner_groups():
            if n not in group or group.index(n) == 0:
                continue
            ends = [pts[n - 1]] + ([pts[group[0]]] if closed and n == group[-1] else [])
            for x, y in ends:
                item = self.photo_scene.addLine(x, y, cx, cy, pen)
                item.setZValue(15)
                item.setAcceptedMouseButtons(Qt.NoButton)
                self._rubber.append(item)

    def _on_photo_leave(self) -> None:
        self._cursor = None
        self._redraw_rubber()
        self.cursor_label.setText(self._idle_cursor_text())

    def _on_photo_click(self, x: float, y: float) -> None:
        if self.photo is None:
            return
        if len(self.corners) < len(self.ref_points):
            self._add_corner(x, y)
            self._registration_changed()
        elif self.use_3d:  # a point pair: on the photo first (a second click moves it until it is on the model)
            if self.pairs and not self.pairs[-1].done:
                self.pairs[-1].photo_item.setPos(x, y)
            else:
                self._new_pair(x, y)
            self._registration_changed()
        elif self.h is not None:
            u, v = self.photo_to_plate(x, y)
            self.plateClicked.emit(u, v)

    # -- registration --------------------------------------------------------------
    def _registration_changed(self) -> None:
        self.rectified, self.h, self.camera, self.error = None, None, None, ""
        self.camera_diag = None
        self.fit_rms, self.fit_residuals = 0.0, None
        self.pair_residuals, self.camera_note = [], ""
        if len(self.corners) < len(self.ref_points):
            self._clear_edge_items()
        if self.photo is not None and len(self.corners) == len(self.ref_points):
            pts = self.corner_positions()
            ref = [p for _, p in self.ref_points]
            try:
                if self.two_corners is not None:
                    self.h = self._two_corner_registration(pts, ref)
                else:
                    check_corners(ref[:4], pts[:4])
                    self.h = homography(ref, pts)  # the sample-area plane (the riser top)
                    if self.use_3d:
                        self._fit_camera(ref, pts)
                self.rectified = rectify(self.photo, self.h, self.view_bounds, self.px_per_mm)
            except ValueError as exc:
                self.h, self.error = None, str(exc)
        self._update_markers()
        self._redraw_corner_lines()
        self._redraw_pair_labels()
        if self.rectified is None:
            self.rect_item.setPixmap(QtGui.QPixmap())
        else:
            r = self.rectified
            self.rect_item.setPixmap(QtGui.QPixmap.fromImage(array_to_qimage(r.pixels)))
            self.rect_item.setScale(1 / r.px_per_mm)
            self.rect_item.setPos(r.u0, -r.v1)
        self._redraw_photo_overlay()
        self.cursor_label.setText(self._idle_cursor_text())
        self.changed.emit()

    def _fit_camera(self, ref, pts) -> None:
        """Photo at an angle: the 7-DOF zoom-invariant camera model from the corners and the finished pairs
        (when at least MIN_PAIRS_OFF_TOP of them are >= 1.5 mm off the riser top); otherwise the corners' plane only."""
        if self.pairs_off_top() < MIN_PAIRS_OFF_TOP:
            self.camera_note = (f"3D correction: {self.pairs_off_top()} of {MIN_PAIRS_OFF_TOP} plate corners paired so "
                                "far (at least 1.5 mm below the riser top, e.g. back plate or riser base); until then "
                                "the riser top plane only (other heights are not corrected).")
            return
        pairs = self.pair_list()
        xyz = [(u, v, w) for (u, v), w in zip(ref, self.ref_heights)] + [p for _, p, _ in pairs]
        px = list(pts) + [x for _, _, x in pairs]
        size = (int(self.photo.shape[1]), int(self.photo.shape[0])) if self.photo is not None else None
        try:
            self.camera, self.camera_rms, res = camera_matrix(xyz, px, image_size=size)
            check_mirror_3d(self.camera, self.ref_heights[0])
        except ValueError as exc:
            self.camera = None
            self.camera_diag = None
            self.camera_note = f"3D correction not possible: {exc} Until then the riser top plane only."
            return
        self.pair_residuals = [float(r) for r in res[len(ref):]]
        self.camera_diag = camera_diagnostics(self.camera, xyz, px, w_ref=self.ref_heights[0])
        self.h = plane_homography(self.camera, self.ref_heights[0])  # the sample-area plane

    def plane_homography_at(self, height: float = 0.0) -> np.ndarray | None:
        """Plate (u, v) at `height` mm above the riser top -> photo pixels (equals `self.h` when 2D)."""
        if self.camera is not None:
            return plane_homography(self.camera, self.ref_heights[0] + float(height))
        return self.h

    def photo_to_plate(self, x: float, y: float, height: float = 0.0) -> tuple[float, float]:
        h = self.plane_homography_at(height)
        u, v = apply_homography(np.linalg.inv(h), [(x, y)])[0]
        return float(u), float(v)

    # -- photo overlay: plate model + shapes given by the dialog --------------------
    def set_photo_overlay(self, shapes) -> None:
        """Shapes drawn on the photo: [(plate points, colour, width), …] or [(plate points, colour, width, height_mm), …]
        to draw 3D prisms when the camera model is active."""
        self._overlay_shapes = list(shapes)
        self._redraw_photo_overlay()

    def _redraw_photo_overlay(self) -> None:
        for it in self._photo_overlay:
            self.photo_scene.removeItem(it)
        self._photo_overlay = []
        if self.h is None:
            return
        # with the 3D correction the back plate outline is drawn at its own height (its top face, plus faint bottom)
        base = (plane_homography(self.camera, self.plate.base_thickness) if self.camera is not None else self.h)
        model = [(self.plate.outline(), COLOR_MODEL, 1.5, base, Qt.SolidLine)]
        if self.camera is not None:
            bottom = plane_homography(self.camera, 0.0)
            model.append((self.plate.outline(), QtGui.QColor(0, 180, 255, 110), 1.0, bottom, Qt.DashLine))
        model += [([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], COLOR_MODEL, 1.5, self.h, Qt.SolidLine)
                  for u0, v0, u1, v1 in self.model_rects()]
        for points, color, width, h, style in model:
            q = apply_homography(h, points)
            item = self.photo_scene.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in q]),
                                               cosmetic_pen(color, width, style))
            item.setZValue(10)
            item.setAcceptedMouseButtons(Qt.NoButton)
            self._photo_overlay.append(item)
        for s in self._overlay_shapes:
            if len(s) == 4:
                points, color, width, height = s
            else:
                points, color, width = s
                height = 0.0
            if self.camera is not None and abs(height) > 1e-4:
                q_base = apply_homography(self.h, points)
                q_top = apply_homography(self.plane_homography_at(height), points)
                # Base footprint dashed, top surface solid, vertical edges connecting corners
                base_item = self.photo_scene.addPolygon(
                    QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in q_base]),
                    cosmetic_pen(color, max(1.0, width * 0.6), Qt.DashLine))
                top_item = self.photo_scene.addPolygon(
                    QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in q_top]),
                    cosmetic_pen(color, width, Qt.SolidLine))
                for it in (base_item, top_item):
                    it.setZValue(10)
                    it.setAcceptedMouseButtons(Qt.NoButton)
                    self._photo_overlay.append(it)
                for (bx, by), (tx, ty) in zip(q_base, q_top):
                    edge = self.photo_scene.addLine(bx, by, tx, ty, cosmetic_pen(color, max(1.0, width * 0.6)))
                    edge.setZValue(10)
                    edge.setAcceptedMouseButtons(Qt.NoButton)
                    self._photo_overlay.append(edge)
            else:
                q = apply_homography(self.h, points)
                item = self.photo_scene.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in q]),
                                                   cosmetic_pen(color, width))
                item.setZValue(10)
                item.setAcceptedMouseButtons(Qt.NoButton)
                self._photo_overlay.append(item)

    # -- cursor read-out -----------------------------------------------------------
    def _idle_cursor_text(self) -> str:
        return "cursor: x = –, y = – (plate mm)"

    def _show_cursor(self, u: float, v: float) -> None:
        extra = self.cursor_text(u, v) if self.cursor_text else ""
        self.cursor_label.setText(f"cursor: x = {u:7.3f} mm, y = {v:7.3f} mm on the plate" + (f"   {extra}" if extra else ""))

    def _on_photo_hover(self, x: float, y: float) -> None:
        self._cursor = (x, y)
        if self.photo is not None and len(self.corners) < len(self.ref_points):
            self._redraw_rubber()
        if self.h is not None:
            self._show_cursor(*self.photo_to_plate(x, y))


class TwoCornerChooser(QtWidgets.QDialog):
    """Which two neighbouring corners of the sample area are on the photo (top view that does not show it all).

    The riser is drawn as seen on the plate model (tab up); a click on a corner selects it (again: deselects).
    OK once two neighbouring corners are selected; `pair` is then their indices in rect_corners order."""

    R = 11  # px, corner circles

    def __init__(self, ref_rect: Rect, pair: tuple[int, int] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Riser not all on the photo")
        self.ref_rect = ref_rect
        self.names = [name for name, _ in rect_corners(ref_rect)]
        self.selected: list[int] = list(pair or [])
        intro = QtWidgets.QLabel(
            "The photo is taken from above but does not show the whole riser (sample area).<br>"
            "Click the <b>two neighbouring corners</b> of the riser that <b>are</b> on the photo (both ends of one "
            "edge).<br>Then click them on the photo in the order 1, 2; the two side edges are drawn for you and can "
            "be adjusted.")
        intro.setWordWrap(True)
        self.canvas = _CornerCanvas(self)
        self.canvas.setMinimumSize(320, 360)
        self.setMinimumWidth(460)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        box = QtWidgets.QVBoxLayout(self)
        box.addWidget(intro)
        box.addWidget(self.canvas, 1)
        box.addWidget(self.note)
        box.addWidget(self.buttons)
        self.resize(480, 640)
        self._update()

    @property
    def pair(self) -> tuple[int, int] | None:
        if len(self.selected) != 2:
            return None
        try:
            return adjacent_pair(*self.selected)
        except ValueError:
            return None

    def toggle(self, index: int) -> None:
        if index in self.selected:
            self.selected.remove(index)
        else:
            self.selected = (self.selected + [index])[-2:]  # a third click replaces the oldest
        self._update()

    def _update(self) -> None:
        ok = self.pair is not None
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(ok)
        if ok:
            i, j = self.pair
            self.note.setText(f"On the photo: <b>1</b> = {self.names[i]}, <b>2</b> = {self.names[j]}.")
            self.note.setStyleSheet("")
        elif len(self.selected) == 2:
            self.note.setText("These two corners are opposite: choose two neighbouring corners (one edge).")
            self.note.setStyleSheet(f"color: {COLOR_NEXT.name()};")
        else:
            self.note.setText(f"Select {2 - len(self.selected)} more corner(s).")
            self.note.setStyleSheet("")
        self.canvas.update()


class _CornerCanvas(QtWidgets.QWidget):
    """The riser outline with its four clickable corners (TwoCornerChooser)."""

    def __init__(self, chooser: TwoCornerChooser):
        super().__init__(chooser)
        self.chooser = chooser
        self.setCursor(Qt.PointingHandCursor)

    def _corner_px(self) -> list[QtCore.QPointF]:
        u0, v0, u1, v1 = self.chooser.ref_rect
        m = 45
        w, h = self.width() - 2 * m, self.height() - 2 * m - 20
        s = min(w / (u1 - u0), h / (v1 - v0))
        cx, cy = self.width() / 2, 20 + m + h / 2
        return [QtCore.QPointF(cx + s * (u - (u0 + u1) / 2), cy - s * (v - (v0 + v1) / 2))
                for _, (u, v) in rect_corners(self.chooser.ref_rect)]

    def paintEvent(self, _event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        pts = self._corner_px()
        p.setPen(QtGui.QPen(COLOR_TODO, 1))
        p.drawText(QtCore.QRectF(0, 0, self.width(), 18), Qt.AlignCenter, "tab side ↑")
        sel = self.chooser.selected
        pair = self.chooser.pair
        for k in range(4):  # edges; the chosen one thick, its side edges orange
            a, b = pts[k], pts[(k + 1) % 4]
            color, width = COLOR_TODO, 2
            if pair is not None:
                i, j = pair
                if (k, (k + 1) % 4) == (i, j):
                    color, width = COLOR_CORNER, 4
                elif k == j or (k + 1) % 4 == i:
                    color, width = COLOR_EDGE, 3
            p.setPen(QtGui.QPen(color, width))
            p.drawLine(a, b)
        r = TwoCornerChooser.R
        font = p.font()
        font.setBold(True)
        p.setFont(font)
        for k, c in enumerate(pts):
            on = k in sel
            p.setPen(QtGui.QPen(COLOR_CORNER if on else COLOR_TODO, 3 if on else 2))
            p.setBrush(QtGui.QBrush(COLOR_CORNER if on else QtGui.QColor(255, 255, 255)))
            p.drawEllipse(c, r, r)
            if pair is not None and k in pair:
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255)))
                p.drawText(QtCore.QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignCenter,
                           str(pair.index(k) + 1))
        if pair is not None:  # letters of the side edges
            p.setPen(QtGui.QPen(COLOR_EDGE))
            i, j = pair
            centre = sum(pts, QtCore.QPointF()) / 4
            for label, (a, b) in zip(EDGE_LABELS, ((pts[i], pts[(i - 1) % 4]), (pts[j], pts[(j + 1) % 4]))):
                m = a + 0.6 * (b - a)
                if abs(b.x() - a.x()) < abs(b.y() - a.y()):  # vertical edge: the letter left / right of it
                    m += QtCore.QPointF(14 if m.x() > centre.x() else -14, 0)
                else:
                    m += QtCore.QPointF(0, 14 if m.y() > centre.y() else -14)
                p.drawText(QtCore.QRectF(m.x() - 10, m.y() - 10, 20, 20), Qt.AlignCenter, label)
        p.end()

    def mousePressEvent(self, event):
        pos = event.pos()
        for k, c in enumerate(self._corner_px()):
            if (pos.x() - c.x()) ** 2 + (pos.y() - c.y()) ** 2 <= (2 * TwoCornerChooser.R) ** 2:
                self.chooser.toggle(k)
                return
