"""Interactive FigureCanvas widget extracted from ui.panels.figure."""
from __future__ import annotations

import copy
import os
import time
import uuid

import numpy as np
from PyQt5.QtCore import Qt, QRectF, QPointF, QSize, pyqtSignal
from PyQt5.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QImage,
                         QKeySequence, QPainter, QPainterPath, QPen, QBrush,
                         QPolygonF, QPdfWriter, QPageSize)
from PyQt5.QtWidgets import (QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QComboBox, QCheckBox,
                             QDoubleSpinBox, QSpinBox, QLineEdit, QFormLayout,
                             QTabWidget, QDialog, QDialogButtonBox, QGroupBox,
                             QFileDialog, QMessageBox, QListWidget, QScrollArea,
                             QFrame, QApplication, QRadioButton, QInputDialog,
                             QSizePolicy, QColorDialog, QListWidgetItem,
                             QMenu, QShortcut, QSplitter, QGridLayout)

from arpes_viewer.tools.output import colormaps
from arpes_viewer.tools.output import export
from arpes_viewer.tools.output import figfile
import arpes_viewer.tools.output.figure as nf
from arpes_viewer.tools.output.figure import (Figure, FigureStyle, Panel, PanelData, Line,
                                 TextNote, Arrow, ScaleBar, Inset, Overlay,
                                 JOURNAL_PRESETS, parse_markup, pt_to_mm)

#: line styles, as the tools name them
from arpes_viewer.ui.panels.figure_painter import (
    PEN_STYLES, CORNERS, FigurePainter, QSizeF_mm, QMarginsF_zero,
)



# --------------------------------------------------------------------------
# The canvas
# --------------------------------------------------------------------------
class FigureCanvas(QWidget):
    """The page itself, edited with the mouse.

    The figure is drawn by :class:`FigurePainter`, the same call that
    writes the file, so the page on screen is the page in the PDF. On top
    of that picture this widget draws only what is not part of the figure:
    the selection's handles, the snapping guides, and the shape being
    drawn.

    The tools (``tool``):

    * ``select`` -- click a panel, an inset or a drawing to select it; drag
      it to move it, drag a handle to resize it. Panels snap to each
      other's edges, and to a 0.5 mm grid.
    * ``slot`` -- drag out a new empty panel (inside another panel: an
      inset).
    * ``zoom`` -- drag out a region of a panel: an inset magnifying it.
    * ``arrow``, ``line``, ``rect``, ``ellipse`` -- drag to draw one.
    * ``text`` -- click where a note goes.

    The page is laid out in millimetres; this widget only converts.
    """

    panelPicked = pyqtSignal(int)
    pointPicked = pyqtSignal(int, float, float)
    #: the selection changed (a panel, a drawing, or nothing)
    selectionChanged = pyqtSignal()
    #: about to change the figure: the window keeps an undo step
    aboutToChange = pyqtSignal()
    #: the figure was changed by the mouse or the keyboard
    changed = pyqtSignal()
    #: a drawing tool finished, and the canvas is back to ``select``
    toolFinished = pyqtSignal()
    #: a panel was double-clicked
    panelActivated = pyqtSignal(int)
    #: right click: (what, index, global position), what in panel/shape/page
    menuRequested = pyqtSignal(str, int, object)

    TOOLS = ("select", "slot", "zoom", "arrow", "line", "rect", "ellipse", "text")
    #: handles, by the edges of the frame each one moves
    HANDLES = {"nw": "lt", "n": "t", "ne": "rt", "e": "r",
               "se": "rb", "s": "b", "sw": "lb", "w": "l"}
    MARGIN_PX = 14

    def __init__(self, figure: Figure, parent=None):
        super().__init__(parent)
        self.figure = figure
        self.painter = FigurePainter(figure)
        self.painter.placeholders = True
        self.selection = None          # ("panel", index) / ("shape", index)
        #: more panels picked with Ctrl / Shift + click, for arranging
        self.extra = []
        self.tool = "select"
        self.snap = True
        #: None fits the page to the window; otherwise screen px per mm
        self.zoom = None
        self._image = None
        self._scale = 1.0
        self._origin = (0.0, 0.0)
        self._rect = None              # where the page sits: x, y, w, h (px)
        self._drag = None              # what the mouse is doing
        self._guides = []              # snapping guides: ("v"/"h", mm)
        self._draft = None             # the shape or box being drawn
        self.setMinimumSize(280, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    # -- the selection, as the tools see it ---------------------------------
    @property
    def selected(self) -> int:
        """The selected panel's index (the first panel when a drawing or
        nothing is selected), for the tools that work on one panel."""
        if self.selection and self.selection[0] == "panel":
            return self.selection[1]
        return 0

    @selected.setter
    def selected(self, index):
        if 0 <= int(index) < len(self.figure.panels):
            self.selection = ("panel", int(index))
        self.update()

    def selected_shape(self):
        if self.selection and self.selection[0] == "shape" \
                and 0 <= self.selection[1] < len(self.figure.shapes):
            return self.figure.shapes[self.selection[1]]
        return None

    def selected_panel(self):
        if self.selection and self.selection[0] == "panel" \
                and 0 <= self.selection[1] < len(self.figure.panels):
            return self.figure.panels[self.selection[1]]
        return None

    def selected_indices(self):
        """Every selected panel: the one clicked first, then those added
        with Ctrl or Shift."""
        first = [self.selection[1]] if self.selection and self.selection[0] == "panel" else []
        return first + [i for i in self.extra if i not in first
                        and 0 <= i < len(self.figure.panels)]

    def select(self, what, index=None):
        self.extra = []
        self.selection = None if what is None else (what, int(index))
        self.update()
        self.selectionChanged.emit()
        if what == "panel":
            self.panelPicked.emit(int(index))

    def set_tool(self, tool: str):
        if tool not in self.TOOLS:
            raise ValueError(f"unknown tool {tool!r}")
        self.tool = tool
        self._drag = self._draft = None
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.update()

    # -- rendering ---------------------------------------------------------
    def _update_minimum_size(self):
        width_mm, height_mm = self.painter.size_mm()
        scale = self._page_scale()
        if self.zoom:
            target_w = int(width_mm * scale) + 2 * self.MARGIN_PX
            target_h = int(height_mm * scale) + 2 * self.MARGIN_PX
        else:
            target_w, target_h = 280, 220
        if self.minimumWidth() != target_w or self.minimumHeight() != target_h:
            self.setMinimumSize(target_w, target_h)

    def refresh(self):
        self._image = None
        self._update_minimum_size()
        self.update()

    def _page_scale(self):
        width_mm, height_mm = self.painter.size_mm()
        if self.zoom:
            return float(self.zoom)
        available_w = max(self.width() - 2 * self.MARGIN_PX, 60)
        available_h = max(self.height() - 2 * self.MARGIN_PX, 60)
        return min(available_w / max(width_mm, 1.0),
                   available_h / max(height_mm, 1.0))

    def _ensure_image(self):
        if self._image is not None:
            return
        width_mm, height_mm = self.painter.size_mm()
        scale = self._page_scale()
        self._image = self.painter.preview(max(int(width_mm * scale), 60), None)
        self._scale = self._image.width() / max(width_mm, 1.0)
        x = max((self.width() - self._image.width()) // 2, self.MARGIN_PX)
        y = max((self.height() - self._image.height()) // 2, self.MARGIN_PX)
        self._origin = (float(x), float(y))
        self._rect = (x, y, self._image.width(), self._image.height())

    def to_mm(self, pos):
        return ((pos.x() - self._origin[0]) / self._scale,
                (pos.y() - self._origin[1]) / self._scale)

    def to_px(self, x_mm, y_mm):
        return QPointF(self._origin[0] + x_mm * self._scale,
                       self._origin[1] + y_mm * self._scale)

    def paintEvent(self, event):
        self._ensure_image()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#e9e6ef"))
        if self._image is not None:
            x, y, w, h = self._rect
            painter.fillRect(QRectF(x + 3, y + 3, w, h), QColor(0, 0, 0, 40))
            painter.drawImage(x, y, self._image)
        painter.setRenderHint(QPainter.Antialiasing, True)
        self._paint_draft(painter)
        self._paint_selection(painter)
        self._paint_guides(painter)
        painter.end()

    def _paint_draft(self, painter):
        draft = self._draft
        if draft is None:
            return
        if isinstance(draft, nf.Shape):
            painter.save()
            painter.translate(*self._origin)
            self.painter.paint_shape(painter, draft, self._scale)
            painter.restore()
            return
        x0, y0, x1, y1 = draft
        pen = QPen(QColor("#2ca6cd"))
        pen.setWidthF(1.5)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor(44, 166, 205, 40)))
        painter.drawRect(QRectF(self.to_px(x0, y0), self.to_px(x1, y1)).normalized())

    def _paint_selection(self, painter):
        if self.selection is None:
            return
        pen = QPen(QColor("#2ca6cd"))
        pen.setWidthF(1.2)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        shape = self.selected_shape()
        if shape is not None and shape.kind == "text":
            painter.drawRect(self.painter.text_box(shape, self._scale)
                             .translated(*self._origin).adjusted(-2, -2, 2, 2))
        elif shape is None:
            for index in self.selected_indices():
                frame = self._frame_of(self.figure.panels[index])
                if frame is not None:
                    x, y, w, h = frame
                    painter.drawRect(QRectF(self.to_px(x, y), self.to_px(x + w, y + h)))
        painter.setPen(QPen(QColor("#1d7fa0"), 1.0))
        painter.setBrush(QBrush(QColor("#ffffff")))
        for _name, point in self._handles():
            painter.drawRect(QRectF(point.x() - 4, point.y() - 4, 8, 8))

    def _paint_guides(self, painter):
        if not self._guides or self._rect is None:
            return
        pen = QPen(QColor("#e0389b"))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        x, y, w, h = self._rect
        for direction, value in self._guides:
            point = self.to_px(value, value)
            if direction == "v":
                painter.drawLine(QPointF(point.x(), y), QPointF(point.x(), y + h))
            else:
                painter.drawLine(QPointF(x, point.y()), QPointF(x + w, point.y()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._image = None

    # -- geometry ------------------------------------------------------------
    def _frame_of(self, panel):
        """A panel's data box in mm, whether the page is free or a grid."""
        if panel is None:
            return None
        if panel.frame is not None:
            return panel.frame
        _w, _h, rects = self.figure.layout()
        index = self.figure.panels.index(panel)
        for rect in rects:
            if rect["index"] == index:
                return (rect["x"], rect["y"], rect["w"], rect["h"])
        return None

    def _handles(self):
        """``[(name, point in px)]`` for the selection."""
        shape = self.selected_shape()
        if shape is not None:
            if shape.kind in ("arrow", "line"):
                return [("p0", self.to_px(shape.x0, shape.y0)),
                        ("p1", self.to_px(shape.x1, shape.y1))]
            if shape.kind in ("rect", "ellipse"):
                left, top, right, bottom = shape.bounds()
                return [("nw", self.to_px(left, top)), ("ne", self.to_px(right, top)),
                        ("se", self.to_px(right, bottom)), ("sw", self.to_px(left, bottom))]
            return []
        frame = self._frame_of(self.selected_panel())
        if frame is None:
            return []
        x, y, w, h = frame
        points = {"nw": (x, y), "n": (x + w / 2, y), "ne": (x + w, y),
                  "e": (x + w, y + h / 2), "se": (x + w, y + h),
                  "s": (x + w / 2, y + h), "sw": (x, y + h), "w": (x, y + h / 2)}
        return [(name, self.to_px(*xy)) for name, xy in points.items()]

    def _tolerance_mm(self):
        return 5.0 / max(self._scale, 1e-6)

    def _hit_shape(self, shape, x, y, tol) -> bool:
        if shape.kind == "text":
            box = self.painter.text_box(shape, self._scale)
            return QRectF(box.x() / self._scale - tol, box.y() / self._scale - tol,
                          box.width() / self._scale + 2 * tol,
                          box.height() / self._scale + 2 * tol).contains(QPointF(x, y))
        if shape.kind in ("arrow", "line"):
            return _segment_distance(x, y, shape.x0, shape.y0, shape.x1, shape.y1) <= tol
        left, top, right, bottom = shape.bounds()
        inside = left - tol <= x <= right + tol and top - tol <= y <= bottom + tol
        if not inside:
            return False
        if shape.fill:
            return True
        if shape.kind == "rect":
            return (min(abs(x - left), abs(x - right)) <= tol
                    or min(abs(y - top), abs(y - bottom)) <= tol)
        cx, cy = (left + right) / 2, (top + bottom) / 2
        rx, ry = max((right - left) / 2, 1e-6), max((bottom - top) / 2, 1e-6)
        radius = np.hypot((x - cx) / rx, (y - cy) / ry)
        return abs(radius - 1.0) * min(rx, ry) <= tol

    def item_at(self, pos):
        """``("handle", name)``, ``("shape", i)``, ``("panel", i)`` or None
        under a widget position: the selection's handles first, then the
        drawings, the insets and the panels, topmost first."""
        for name, point in self._handles():
            if abs(point.x() - pos.x()) <= 6 and abs(point.y() - pos.y()) <= 6:
                return ("handle", name)
        x, y = self.to_mm(pos)
        tol = self._tolerance_mm()
        for index in range(len(self.figure.shapes) - 1, -1, -1):
            if self._hit_shape(self.figure.shapes[index], x, y, tol):
                return ("shape", index)
        panels = self.figure.panels
        order = ([i for i, p in enumerate(panels) if p.role == "inset"][::-1]
                 + [i for i, p in enumerate(panels) if p.role != "inset"][::-1])
        for index in order:
            frame = self._frame_of(panels[index])
            if frame is None:
                continue
            fx, fy, fw, fh = frame
            if fx - tol <= x <= fx + fw + tol and fy - tol <= y <= fy + fh + tol:
                return ("panel", index)
        return None

    def _snap_value(self, value):
        return round(value * 2.0) / 2.0 if self.snap else value

    def _snap_frame(self, moving, frame, edges):
        """Snap ``frame``'s ``edges`` (some of "l", "r", "t", "b") to the
        other panels' edges within a few pixels, else to the 0.5 mm grid.
        Returns the frame, with the guides that apply."""
        x, y, w, h = frame
        self._guides = []
        if not self.snap:
            return frame
        threshold = max(6.0 / self._scale, 0.6)
        xs, ys = [0.0, self.figure.style.width_mm], [0.0]
        for panel in self.figure.panels:
            if panel is moving or panel.frame is None:
                continue
            if panel.role == "inset" and moving.role != "inset":
                continue          # they move with their panel
            px, py, pw, ph = panel.frame
            xs += [px, px + pw]
            ys += [py, py + ph]

        def best(value, candidates):
            near = [(abs(value - c), c) for c in candidates if abs(value - c) <= threshold]
            return min(near)[1] if near else None

        moving_whole = set(edges) == {"l", "r", "t", "b"}
        # x
        if moving_whole:
            left, right = best(x, xs), best(x + w, xs)
            if left is not None and (right is None or abs(left - x) <= abs(right - x - w)):
                x = left
                self._guides.append(("v", left))
            elif right is not None:
                x = right - w
                self._guides.append(("v", right))
            else:
                x = self._snap_value(x)
            top, bottom = best(y, ys), best(y + h, ys)
            if top is not None and (bottom is None or abs(top - y) <= abs(bottom - y - h)):
                y = top
                self._guides.append(("h", top))
            elif bottom is not None:
                y = bottom - h
                self._guides.append(("h", bottom))
            else:
                y = self._snap_value(y)
            return (x, y, w, h)
        left, top, right, bottom = x, y, x + w, y + h
        for edge in edges:
            if edge == "l":
                found = best(left, xs)
                left = found if found is not None else self._snap_value(left)
                if found is not None:
                    self._guides.append(("v", found))
            elif edge == "r":
                found = best(right, xs)
                right = found if found is not None else self._snap_value(right)
                if found is not None:
                    self._guides.append(("v", found))
            elif edge == "t":
                found = best(top, ys)
                top = found if found is not None else self._snap_value(top)
                if found is not None:
                    self._guides.append(("h", found))
            elif edge == "b":
                found = best(bottom, ys)
                bottom = found if found is not None else self._snap_value(bottom)
                if found is not None:
                    self._guides.append(("h", found))
        return (left, top, max(right - left, 2.0), max(bottom - top, 2.0))

    # -- the mouse -------------------------------------------------------------
    def _begin_change(self):
        """Before the first change of a gesture: an undo step, and a page
        laid out by hand from here on."""
        self.aboutToChange.emit()
        self.figure.freeze()

    def mousePressEvent(self, event):
        self.setFocus()
        self._ensure_image()
        if event.button() == Qt.RightButton:
            found = self.item_at(event.pos())
            if found is not None and found[0] in ("panel", "shape"):
                self.select(*found)
                self.menuRequested.emit(found[0], found[1], event.globalPos())
            else:
                self.menuRequested.emit("page", -1, event.globalPos())
            return
        if event.button() != Qt.LeftButton:
            return
        x, y = self.to_mm(event.pos())
        if self.tool == "select":
            found = self.item_at(event.pos())
            if found is None:
                self.select(None)
                return
            adding = event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)
            if (adding and found[0] == "panel" and self.selection
                    and self.selection[0] == "panel"):
                # Ctrl / Shift: add the panel to the selection (or take it out)
                index = int(found[1])
                if index in self.extra:
                    self.extra.remove(index)
                elif index != self.selection[1]:
                    self.extra.append(index)
                self.update()
                self.selectionChanged.emit()
                return
            if found[0] != "handle":
                self.select(*found)
            self._drag = {"kind": found[0], "name": found[1] if found[0] == "handle" else None,
                          "start": (x, y), "started": False,
                          "origin": self._origin_geometry()}
            return
        if self.tool == "text":
            self._place_text(self._snap_value(x), self._snap_value(y))
            return
        sx, sy = self._snap_value(x), self._snap_value(y)
        self._drag = {"kind": "draw", "start": (sx, sy), "started": True}
        if self.tool in ("arrow", "line", "rect", "ellipse"):
            self._draft = nf.Shape(kind=self.tool, x0=sx, y0=sy, x1=sx, y1=sy,
                                   color=self.default_colour())
        else:
            self._draft = (sx, sy, sx, sy)
        self.update()

    def default_colour(self) -> str:
        """Drawings start in the figure's axis colour."""
        return self.figure.style.axis_color

    def _origin_geometry(self):
        shape = self.selected_shape()
        if shape is not None:
            return (shape.x0, shape.y0, shape.x1, shape.y1)
        frame = self._frame_of(self.selected_panel())
        return frame

    def mouseMoveEvent(self, event):
        drag = self._drag
        x, y = self.to_mm(event.pos())
        if drag is None:
            if self.tool == "select":
                found = self.item_at(event.pos())
                if found and found[0] == "handle":
                    self.setCursor(_HANDLE_CURSORS.get(found[1], Qt.SizeAllCursor))
                elif found:
                    self.setCursor(Qt.SizeAllCursor)
                else:
                    self.setCursor(Qt.ArrowCursor)
            return
        dx, dy = x - drag["start"][0], y - drag["start"][1]
        if drag["kind"] == "draw":
            sx, sy = drag["start"]
            ex, ey = self._snap_value(x), self._snap_value(y)
            if isinstance(self._draft, nf.Shape):
                if event.modifiers() & Qt.ShiftModifier and self._draft.kind in ("arrow", "line"):
                    # Shift: horizontal, vertical or 45°
                    angle = np.arctan2(ey - sy, ex - sx)
                    step = np.pi / 4
                    angle = round(angle / step) * step
                    length = np.hypot(ex - sx, ey - sy)
                    ex, ey = sx + length * np.cos(angle), sy + length * np.sin(angle)
                self._draft.x1, self._draft.y1 = ex, ey
            else:
                self._draft = (sx, sy, ex, ey)
            self.update()
            return
        if not drag["started"]:
            if abs(dx) * self._scale < 3 and abs(dy) * self._scale < 3:
                return
            drag["started"] = True
            self._begin_change()
            drag["origin"] = self._origin_geometry()
        origin = drag["origin"]
        if origin is None:
            return
        shape = self.selected_shape()
        if shape is not None:
            x0, y0, x1, y1 = origin
            name = drag["name"]
            if drag["kind"] == "shape":
                sdx, sdy = self._snap_value(x0 + dx) - x0, self._snap_value(y0 + dy) - y0
                shape.x0, shape.y0, shape.x1, shape.y1 = x0 + sdx, y0 + sdy, x1 + sdx, y1 + sdy
            elif name == "p0":
                shape.x0, shape.y0 = self._snap_value(x), self._snap_value(y)
            elif name == "p1":
                shape.x1, shape.y1 = self._snap_value(x), self._snap_value(y)
            else:
                left, top, right, bottom = min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
                sx, sy = self._snap_value(x), self._snap_value(y)
                if "w" in name:
                    left = sx
                if "e" in name:
                    right = sx
                if "n" in name:
                    top = sy
                if "s" in name:
                    bottom = sy
                shape.x0, shape.y0, shape.x1, shape.y1 = left, top, right, bottom
        else:
            panel = self.selected_panel()
            if panel is None:
                return
            fx, fy, fw, fh = origin
            if drag["kind"] == "panel":
                frame = self._snap_frame(panel, (fx + dx, fy + dy, fw, fh),
                                         ("l", "r", "t", "b"))
            else:
                edges = self.HANDLES[drag["name"]]
                left, top, right, bottom = fx, fy, fx + fw, fy + fh
                if "l" in edges:
                    left = min(fx + dx, right - 2.0)
                if "r" in edges:
                    right = max(fx + fw + dx, left + 2.0)
                if "t" in edges:
                    top = min(fy + dy, bottom - 2.0)
                if "b" in edges:
                    bottom = max(fy + fh + dy, top + 2.0)
                if (event.modifiers() & Qt.ShiftModifier) and len(edges) == 2:
                    # Shift on a corner: keep the panel's shape
                    ratio = fh / fw if fw else 1.0
                    width = right - left
                    if "t" in edges:
                        top = bottom - width * ratio
                    else:
                        bottom = top + width * ratio
                frame = self._snap_frame(panel, (left, top, right - left, bottom - top),
                                         tuple(edges))
            self.figure.move_panel(panel, frame)
        self.refresh()
        self.changed.emit()

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        self._guides = []
        if drag is None:
            return
        if drag["kind"] == "draw":
            draft, self._draft = self._draft, None
            self._finish_drawing(draft)
            return
        if drag.get("started"):
            if drag["kind"] in ("panel", "handle") and self.selected_shape() is None:
                self.figure.auto_edge_labels()
            self.refresh()
            self.changed.emit()
        self.update()

    def _finish_drawing(self, draft):
        tool = self.tool
        if isinstance(draft, nf.Shape):
            if np.hypot(draft.x1 - draft.x0, draft.y1 - draft.y0) < 1.0:
                self.update()
                return
            self._begin_change()
            self.figure.shapes.append(draft)
            self._done(("shape", len(self.figure.shapes) - 1))
            return
        if draft is None:
            return
        x0, y0, x1, y1 = draft
        left, top = min(x0, x1), min(y0, y1)
        width, height = abs(x1 - x0), abs(y1 - y0)
        if width < 2.0 or height < 2.0:
            self.update()
            return
        if tool == "slot":
            self._begin_change()
            panel = Panel(data=nf.empty_data(), frame=(left, top, width, height))
            host = self._panel_containing(left + width / 2, top + height / 2)
            if host is not None and host.frame is not None \
                    and width < host.frame[2] and height < host.frame[3]:
                panel.role = "inset"
                panel.x_labels = panel.y_labels = False
            self.figure.panels.append(panel)
            if panel.role != "inset":
                self.figure.letter_panels()
            self._done(("panel", len(self.figure.panels) - 1))
        elif tool == "zoom":
            self._make_zoom(left, top, width, height)

    def _panel_containing(self, x, y, plots_only=False):
        for panel in self.figure.main_panels():
            frame = self._frame_of(panel)
            if frame is None or (plots_only and not panel.data.is_plot()):
                continue
            fx, fy, fw, fh = frame
            if fx <= x <= fx + fw and fy <= y <= fy + fh:
                return panel
        return None

    def _make_zoom(self, left, top, width, height):
        """An inset magnifying the region dragged out on a panel, placed in
        the panel's top right corner."""
        host = self._panel_containing(left + width / 2, top + height / 2,
                                      plots_only=True)
        if host is None:
            self.update()
            return None
        self._begin_change()
        fx, fy, fw, fh = host.frame
        (x0, x1), (y0, y1) = self.figure.panel_ranges(host)

        def data_x(mm):
            frac = (mm - fx) / fw
            frac = 1.0 - frac if host.invert_x else frac
            return x0 + frac * (x1 - x0)

        def data_y(mm):
            frac = 1.0 - (mm - fy) / fh
            frac = 1.0 - frac if host.invert_y else frac
            return y0 + frac * (y1 - y0)

        xs = sorted((data_x(left), data_x(left + width)))
        ys = sorted((data_y(top), data_y(top + height)))
        inset = copy.copy(host)
        for name in ("lines", "texts", "arrows", "overlays", "x_tick_labels"):
            setattr(inset, name, copy.deepcopy(getattr(host, name)))
        inset.uid = uuid.uuid4().hex[:10]
        inset.role, inset.zoom_of, inset.label = "inset", host.uid, ""
        inset.x_range, inset.y_range = tuple(xs), tuple(ys)
        inset.colorbar, inset.scale_bar, inset.inset = False, None, None
        inset.title = ""
        inset.top_axis, inset.right_axis = nf.SecondaryAxis(), nf.SecondaryAxis()
        inset.x_labels = inset.y_labels = False
        # The region's own shape, about 40 % of the panel, in its corner.
        size = 0.42 * fw
        aspect = (height / width) if width else 1.0
        w_in, h_in = size, min(size * aspect, 0.6 * fh)
        if h_in < size * aspect:
            w_in = h_in / max(aspect, 1e-6)
        inset.frame = (fx + fw - w_in - 0.04 * fw, fy + 0.04 * fh, w_in, h_in)
        self.figure.panels.append(inset)
        self._done(("panel", len(self.figure.panels) - 1))
        return inset

    def _place_text(self, x, y):
        text, ok = QInputDialog.getText(self, "Text", "Text (k_x, E_F, Å^-1 ...):")
        if not ok or not text.strip():
            return None
        self._begin_change()
        self.figure.shapes.append(nf.Shape(kind="text", x0=x, y0=y, x1=x, y1=y,
                                           text=text, color=self.default_colour()))
        self._done(("shape", len(self.figure.shapes) - 1))
        return self.figure.shapes[-1]

    def _done(self, selection):
        self.selection = selection
        self.set_tool("select")
        self.refresh()
        self.changed.emit()
        self.selectionChanged.emit()
        self.toolFinished.emit()

    def mouseDoubleClickEvent(self, event):
        found = self.item_at(event.pos())
        if found is None or found[0] == "handle":
            return
        if found[0] == "shape":
            shape = self.figure.shapes[found[1]]
            if shape.kind == "text":
                text, ok = QInputDialog.getText(self, "Text", "Text:", text=shape.text)
                if ok:
                    self.aboutToChange.emit()
                    shape.text = text
                    self.refresh()
                    self.changed.emit()
            return
        self.panelActivated.emit(found[1])

    # -- the keyboard -----------------------------------------------------------
    def delete_selection(self):
        if self.selection is None:
            return False
        what, index = self.selection
        self.aboutToChange.emit()
        if what == "shape" and 0 <= index < len(self.figure.shapes):
            self.figure.shapes.pop(index)
        elif what == "panel" and 0 <= index < len(self.figure.panels):
            panel = self.figure.panels[index]
            if len(self.figure.main_panels()) <= 1 and panel.role != "inset":
                return False              # a figure keeps one panel
            self.figure.freeze()
            self.figure.panels.pop(index)
            # Insets go with the panel they magnify.
            self.figure.panels = [p for p in self.figure.panels
                                  if p.zoom_of != panel.uid]
            if panel.role != "inset":
                self.figure.letter_panels()
        self.selection = None
        self.refresh()
        self.changed.emit()
        self.selectionChanged.emit()
        return True

    def nudge(self, dx, dy):
        if self.selection is None:
            return
        self._begin_change()
        shape = self.selected_shape()
        if shape is not None:
            shape.move(dx, dy)
        else:
            panel = self.selected_panel()
            x, y, w, h = panel.frame
            self.figure.move_panel(panel, (x + dx, y + dy, w, h))
        self.refresh()
        self.changed.emit()

    def keyPressEvent(self, event):
        key = event.key()
        step = 5.0 if event.modifiers() & Qt.ShiftModifier else 0.5
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
        elif key == Qt.Key_Escape:
            self._drag = self._draft = None
            self.set_tool("select")
            self.toolFinished.emit()
        elif key == Qt.Key_Left:
            self.nudge(-step, 0)
        elif key == Qt.Key_Right:
            self.nudge(step, 0)
        elif key == Qt.Key_Up:
            self.nudge(0, -step)
        elif key == Qt.Key_Down:
            self.nudge(0, step)
        else:
            super().keyPressEvent(event)


_HANDLE_CURSORS = {"nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor,
                   "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor,
                   "n": Qt.SizeVerCursor, "s": Qt.SizeVerCursor,
                   "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor,
                   "p0": Qt.CrossCursor, "p1": Qt.CrossCursor}


def _segment_distance(x, y, x0, y0, x1, y1) -> float:
    """Distance from a point to a line segment."""
    dx, dy = x1 - x0, y1 - y0
    length = dx * dx + dy * dy
    t = 0.0 if length <= 0 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length))
    return float(np.hypot(x - (x0 + t * dx), y - (y0 + t * dy)))
