# -*- coding: utf-8 -*-
"""
ANTARES Snip: a screenshot tool for srv11 / srv12, like the Windows Snipping Tool (owner, 2026-12-16: the servers'
own tool closes after each capture and must be opened again).

    New (Ctrl+N)         the window hides, the screen is frozen, drag a rectangle (Esc: cancel); "Full screen"
                         takes the whole screen; a delay (0, 3, 5, 10 s) leaves time to open a menu
    Preview              the capture in the window, which STAYS OPEN: take the next one with New
    Marks                Pen (colours, widths), Highlighter (transparent), Rectangle, Arrow, Text;
                         Undo (Ctrl+Z), Redo (Ctrl+Y), Clear marks
    Save (Ctrl+S)        PNG or JPG, by default ~/Pictures/Screenshots/snip_<date>_<time>.png
    Quick save           straight into that folder, no question
    Copy (Ctrl+C)        to the clipboard, to paste into an email or a logbook (the window must stay open for it)
    Print (Ctrl+P)       on a printer, or to a PDF file ("Print to File" in the print dialog); fitted to the page
    Zoom                 Fit to the window, or 100 %

A standalone program (owner, 2026-12-16): only PyQt5, nothing shared with the other ANTARES programs. Start:
Snip.sh; the desktop icon: Install_Snip.sh (double-click once). Test: python test_snip.py (offscreen).
"""
import math
import os
import sys
import time

from PyQt5.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QColor, QCursor, QFont, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPen,
                         QPixmap, QPolygonF)
from PyQt5.QtWidgets import (QAction, QApplication, QButtonGroup, QColorDialog, QComboBox, QFileDialog, QInputDialog,
                             QLabel, QMainWindow, QMessageBox, QScrollArea, QShortcut, QSizePolicy, QToolBar,
                             QToolButton, QWidget)

TITLE = "ANTARES Snip"
FOLDER = os.environ.get("ANTARES_SNIP_FOLDER") or os.path.join(os.path.expanduser("~"), "Pictures", "Screenshots")
COLOURS = [("Red", "#e11d1d"), ("Yellow", "#ffd400"), ("Green", "#18a340"), ("Blue", "#1f5fe0"),
           ("Black", "#000000"), ("White", "#ffffff")]
WIDTHS = [2, 4, 8, 14]
TOOLS = [("pen", "Pen"), ("highlighter", "Highlighter"), ("rect", "Rectangle"), ("arrow", "Arrow"), ("text", "Text")]


# ---- capture ---------------------------------------------------------------------------------------------------
def grab_screen():
    """The whole desktop (every screen) as a QPixmap, and its top-left corner in desktop coordinates."""
    screens = QGuiApplication.screens()
    area = QRect()
    for screen in screens:
        area = area.united(screen.geometry())
    whole = QPixmap(area.size())
    whole.fill(Qt.black)
    painter = QPainter(whole)
    for screen in screens:
        g = screen.geometry()
        painter.drawPixmap(g.topLeft() - area.topLeft(), screen.grabWindow(0, 0, 0, g.width(), g.height()))
    painter.end()
    return whole, area.topLeft()


class RegionPicker(QWidget):
    """The frozen screen over the whole desktop: drag a rectangle; Esc cancels; a click without dragging takes the
    whole screen."""
    picked = pyqtSignal(object)                          # a QPixmap, or None (cancelled)

    def __init__(self, shot, origin):
        super(RegionPicker, self).__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.shot, self.start, self.end = shot, None, None
        self.setGeometry(QRect(origin, shot.size()))
        self.setCursor(QCursor(Qt.CrossCursor))
        self.setMouseTracking(True)

    def selection(self):
        """The rectangle dragged, exactly from the press to the release (no pixel more)."""
        if self.start is None or self.end is None:
            return QRect()
        return QRect(QPoint(min(self.start.x(), self.end.x()), min(self.start.y(), self.end.y())),
                     QSize(abs(self.end.x() - self.start.x()), abs(self.end.y() - self.start.y())))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.shot)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        sel = self.selection()
        if not sel.isEmpty():
            p.drawPixmap(sel, self.shot, sel)
            p.setPen(QPen(QColor("#1f5fe0"), 2))
            p.drawRect(sel.adjusted(0, 0, -1, -1))
            p.setPen(Qt.white)
            p.drawText(sel.bottomRight() + QPoint(-90, 16), "%d x %d" % (sel.width(), sel.height()))
        else:
            p.setPen(Qt.white)
            p.setFont(QFont("Sans", 14))
            p.drawText(self.rect().adjusted(0, 40, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                       "Drag a rectangle.   Click: whole screen.   Esc: cancel.")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start = self.end = event.pos()
            self.update()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.end = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.start is None:
            return
        self.end = event.pos()
        sel = self.selection()
        result = self.shot.copy(sel) if sel.width() > 4 and sel.height() > 4 else self.shot.copy()
        self.close()
        self.picked.emit(result)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            self.picked.emit(None)


# ---- the marks -------------------------------------------------------------------------------------------------
class Mark(object):
    """One mark: a tool, a colour, a width and its points (image coordinates); text marks have a text."""

    def __init__(self, tool, colour, width, points, text=""):
        self.tool, self.colour, self.width, self.points, self.text = tool, QColor(colour), width, list(points), text

    def draw(self, p):
        colour = QColor(self.colour)
        if self.tool == "highlighter":
            colour.setAlpha(90)
        width = self.width * (3 if self.tool == "highlighter" else 1)
        pen = QPen(colour, width, Qt.SolidLine, Qt.FlatCap if self.tool == "highlighter" else Qt.RoundCap,
                   Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        pts = [QPointF(x, y) for x, y in self.points]
        if self.tool in ("pen", "highlighter"):
            if len(pts) == 1:
                p.drawPoint(pts[0])
            else:
                path = QPainterPath(pts[0])
                for q in pts[1:]:
                    path.lineTo(q)
                p.drawPath(path)
        elif self.tool == "rect" and len(pts) >= 2:
            p.drawRect(QRectF(pts[0], pts[-1]).normalized())
        elif self.tool == "arrow" and len(pts) >= 2:
            a, b = pts[0], pts[-1]
            p.drawLine(a, b)
            angle = math.atan2(b.y() - a.y(), b.x() - a.x())
            size = 6 + 3 * self.width
            head = QPolygonF([b, QPointF(b.x() - size * math.cos(angle - 0.45), b.y() - size * math.sin(angle - 0.45)),
                              QPointF(b.x() - size * math.cos(angle + 0.45), b.y() - size * math.sin(angle + 0.45))])
            p.setBrush(colour)
            p.drawPolygon(head)
        elif self.tool == "text" and pts and self.text:
            font = QFont("Sans")
            font.setPixelSize(10 + 4 * self.width)
            font.setBold(True)
            p.setFont(font)
            p.drawText(pts[0], self.text)


class Canvas(QWidget):
    """The capture with its marks; draws with the current tool; zoom = fit or 100 %."""
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super(Canvas, self).__init__(parent)
        self.image = None                                # QImage of the capture
        self.marks, self.redo_stack, self.current, self.cleared = [], [], None, None
        self.tool, self.colour, self.width = "pen", QColor(COLOURS[0][1]), WIDTHS[1]
        self.scale, self.fit = 1.0, True
        self.ask_text = lambda: QInputDialog.getText(self, "Text", "Text of the mark:")
        self.setMouseTracking(False)

    def set_image(self, image):
        self.image = image
        self.marks, self.redo_stack, self.current, self.cleared = [], [], None, None
        self.update_scale()
        self.changed.emit()

    def update_scale(self, available=None):
        if self.image is None:
            self.setFixedSize(QSize(1, 1))
            return
        if self.fit and available is not None and available.width() > 10 and available.height() > 10:
            self.scale = min(1.0, available.width() / float(self.image.width()),
                             available.height() / float(self.image.height()))
        elif not self.fit:
            self.scale = 1.0
        self.setFixedSize(QSize(max(1, int(self.image.width() * self.scale)),
                                max(1, int(self.image.height() * self.scale))))
        self.update()

    def to_image(self, pos):
        return (pos.x() / self.scale, pos.y() / self.scale)

    def paintEvent(self, _event):
        if self.image is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.scale(self.scale, self.scale)
        p.drawImage(0, 0, self.image)
        for mark in self.marks + ([self.current] if self.current else []):
            mark.draw(p)

    def mousePressEvent(self, event):
        if self.image is None or event.button() != Qt.LeftButton:
            return
        point = self.to_image(event.pos())
        if self.tool == "text":
            text, ok = self.ask_text()
            if ok and text.strip():
                self.add(Mark("text", self.colour, self.width, [point], text.strip()))
            return
        self.current = Mark(self.tool, self.colour, self.width, [point])
        self.update()

    def mouseMoveEvent(self, event):
        if self.current is None:
            return
        point = self.to_image(event.pos())
        if self.current.tool in ("pen", "highlighter"):
            self.current.points.append(point)
        else:
            self.current.points[1:] = [point]
        self.update()

    def mouseReleaseEvent(self, event):
        if self.current is not None and event.button() == Qt.LeftButton:
            mark, self.current = self.current, None
            if mark.tool in ("rect", "arrow") and len(mark.points) < 2:
                self.update()
                return
            self.add(mark)

    def add(self, mark):
        self.marks.append(mark)
        self.redo_stack, self.cleared = [], None
        self.update()
        self.changed.emit()

    def undo(self):
        if self.cleared:                                 # the last action was Clear marks: they all come back
            self.marks, self.cleared = self.cleared, None
            self.update()
            self.changed.emit()
            return
        if self.marks:
            self.redo_stack.append(self.marks.pop())
            self.update()
            self.changed.emit()

    def redo(self):
        if self.redo_stack:
            self.marks.append(self.redo_stack.pop())
            self.update()
            self.changed.emit()

    def clear(self):
        if self.marks:
            self.cleared, self.marks, self.redo_stack = self.marks, [], []
            self.update()
            self.changed.emit()

    def result(self):
        """The capture with its marks, full size (QImage)."""
        if self.image is None:
            return None
        out = self.image.convertToFormat(QImage.Format_ARGB32)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        for mark in self.marks:
            mark.draw(p)
        p.end()
        return out


# ---- the window ------------------------------------------------------------------------------------------------
class SnipWindow(QMainWindow):
    def __init__(self):
        super(SnipWindow, self).__init__()
        self.setWindowTitle(TITLE)
        self.picker = None
        self.saved_as = None
        self.canvas = Canvas()
        self.canvas.changed.connect(self._show_state)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setWidget(self.canvas)
        self.scroll.setStyleSheet("QScrollArea { background: #3a3a3a; }")
        self.setCentralWidget(self.scroll)
        self.hint = QLabel("New (Ctrl+N): drag a rectangle on the screen. The window stays open for the next one.")
        self.statusBar().addWidget(self.hint, 1)
        self._toolbars()
        self.resize(1120, 680)

    def _button(self, bar, text, slot, tip="", key=None):
        action = QAction(text, self)
        action.setToolTip(tip + ("  (%s)" % key if key else ""))
        if key:
            action.setShortcut(QKeySequence(key))
        action.triggered.connect(slot)
        bar.addAction(action)
        return action

    def _toolbars(self):
        bar = QToolBar("Capture")
        bar.setMovable(False)
        self.addToolBar(bar)
        self._button(bar, "New", self.new_capture, "Drag a rectangle on the screen", "Ctrl+N")
        self._button(bar, "Full screen", lambda: self.new_capture(full=True), "The whole screen")
        self.delay = QComboBox()
        for s in (0, 3, 5, 10):
            self.delay.addItem("no delay" if not s else "%d s delay" % s, s)
        self.delay.setToolTip("Wait before the capture (to open a menu first)")
        bar.addWidget(self.delay)
        bar.addSeparator()
        self.save_action = self._button(bar, "Save...", self.save_as, "Save as PNG or JPG", "Ctrl+S")
        self.quick_action = self._button(bar, "Quick save", self.quick_save, "Into %s, no question" % FOLDER,
                                         "Ctrl+Shift+S")
        self.copy_action = self._button(bar, "Copy", self.copy, "To the clipboard (paste in an email or a logbook)",
                                        "Ctrl+C")
        self.print_action = self._button(bar, "Print...", self.print_dialog,
                                         "On a printer (or to a PDF file: 'Print to File' in the dialog)", "Ctrl+P")
        bar.addSeparator()
        self.fit_action = self._button(bar, "Fit", self.toggle_fit, "Fit to the window / 100 %")
        self.fit_action.setCheckable(True)
        self.fit_action.setChecked(True)

        marks = QToolBar("Marks")
        marks.setMovable(False)
        self.addToolBarBreak()
        self.addToolBar(marks)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for name, title in TOOLS:
            button = QToolButton()
            button.setText(title)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, n=name: self.set_tool(n))
            self.tool_group.addButton(button)
            self.tool_buttons[name] = button
            marks.addWidget(button)
        self.tool_buttons["pen"].setChecked(True)
        marks.addSeparator()
        self.colour_group = QButtonGroup(self)
        self.colour_buttons = {}
        for name, colour in COLOURS:
            button = QToolButton()
            button.setCheckable(True)
            button.setToolTip(name)
            button.setFixedSize(26, 26)
            button.setStyleSheet("QToolButton { background: %s; border: 1px solid #888; border-radius: 4px; } "
                                 "QToolButton:checked { border: 3px solid #1f5fe0; }" % colour)
            button.clicked.connect(lambda _=False, c=colour: self.set_colour(c))
            self.colour_group.addButton(button)
            self.colour_buttons[colour] = button
            marks.addWidget(button)
        self.colour_buttons[COLOURS[0][1]].setChecked(True)
        more = QToolButton()
        more.setText("Other...")
        more.clicked.connect(self.pick_colour)
        marks.addWidget(more)
        marks.addSeparator()
        marks.addWidget(QLabel(" Width "))
        self.width_box = QComboBox()
        for w in WIDTHS:
            self.width_box.addItem("%d px" % w, w)
        self.width_box.setCurrentIndex(1)
        self.width_box.currentIndexChanged.connect(lambda i: self.set_width(self.width_box.itemData(i)))
        marks.addWidget(self.width_box)
        marks.addSeparator()
        self._button(marks, "Undo", self.canvas.undo, "Undo the last mark", "Ctrl+Z")
        self._button(marks, "Redo", self.canvas.redo, "Redo", "Ctrl+Y")
        self._button(marks, "Clear marks", self.canvas.clear, "Remove every mark (Undo brings them back)")
        self._show_state()

    # -- tools --
    def set_tool(self, name):
        self.canvas.tool = name
        self.tool_buttons[name].setChecked(True)

    def set_colour(self, colour):
        self.canvas.colour = QColor(colour)
        if colour in self.colour_buttons:
            self.colour_buttons[colour].setChecked(True)

    def pick_colour(self):
        colour = QColorDialog.getColor(self.canvas.colour, self, "Colour of the marks")
        if colour.isValid():
            self.canvas.colour = colour
            for button in self.colour_buttons.values():
                button.setChecked(False)

    def set_width(self, width):
        self.canvas.width = int(width)

    def toggle_fit(self):
        self.canvas.fit = self.fit_action.isChecked()
        self.canvas.update_scale(self.scroll.viewport().size())

    def resizeEvent(self, event):
        super(SnipWindow, self).resizeEvent(event)
        self.canvas.update_scale(self.scroll.viewport().size())

    def _show_state(self):
        has = self.canvas.image is not None
        for action in (self.save_action, self.quick_action, self.copy_action, self.print_action):
            action.setEnabled(has)
        if has:
            self.hint.setText("%d x %d px, %d mark(s)%s" % (
                self.canvas.image.width(), self.canvas.image.height(), len(self.canvas.marks),
                ("   saved: %s" % self.saved_as) if self.saved_as else ""))

    # -- capture --
    def new_capture(self, full=False):
        self.hide()
        delay = int(self.delay.currentData() or 0)
        QTimer.singleShot(400 + 1000 * delay, lambda: self._grab(full))   # the window and its shadow gone first

    def _grab(self, full):
        shot, origin = grab_screen()
        if full:
            self.show_capture(shot)
            return
        self.picker = RegionPicker(shot, origin)
        self.picker.picked.connect(self.show_capture)
        self.picker.showFullScreen() if len(QGuiApplication.screens()) == 1 else self.picker.show()
        self.picker.activateWindow()
        self.picker.raise_()

    def show_capture(self, pixmap):
        self.show()
        self.raise_()
        self.activateWindow()
        if pixmap is None:
            return
        self.saved_as = None
        self.canvas.set_image(pixmap.toImage())
        self.canvas.update_scale(self.scroll.viewport().size())
        self.copy(quiet=True)                           # as Windows does: the capture is on the clipboard at once

    # -- save / copy --
    def default_name(self):
        return os.path.join(FOLDER, "snip_%s.png" % time.strftime("%Y-%m-%d_%H%M%S"))

    def save_to(self, path):
        image = self.canvas.result()
        if image is None:
            return False
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if not os.path.splitext(path)[1]:
            path += ".png"
        if path.lower().endswith((".jpg", ".jpeg")):
            image = image.convertToFormat(QImage.Format_RGB32)
        ok = image.save(path)
        if ok:
            self.saved_as = path
            self._show_state()
        return ok

    def save_as(self):
        if self.canvas.image is None:
            return
        os.makedirs(FOLDER, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save the screenshot", self.default_name(),
                                              "PNG (*.png);;JPG (*.jpg)")
        if path and not self.save_to(path):
            QMessageBox.warning(self, TITLE, "Not saved: %s" % path)

    def quick_save(self):
        path = self.default_name()
        if not self.save_to(path):
            QMessageBox.warning(self, TITLE, "Not saved: %s" % path)

    def print_to(self, printer):
        """The capture with its marks on one page of `printer`, as large as it fits, centred, landscape when wide."""
        image = self.canvas.result()
        if image is None:
            return False
        from PyQt5.QtPrintSupport import QPrinter
        if image.width() > image.height():
            printer.setOrientation(QPrinter.Landscape)
        painter = QPainter()
        if not painter.begin(printer):
            return False
        area = painter.viewport()
        size = image.size()
        size.scale(area.size(), Qt.KeepAspectRatio)
        painter.setViewport(area.x() + (area.width() - size.width()) // 2,
                            area.y() + (area.height() - size.height()) // 2, size.width(), size.height())
        painter.setWindow(image.rect())
        painter.drawImage(0, 0, image)
        painter.end()
        return True

    def print_dialog(self):
        if self.canvas.image is None:
            return
        from PyQt5.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName("ANTARES Snip %s" % time.strftime("%Y-%m-%d %H:%M"))
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("Print the screenshot")
        if dialog.exec_() == QPrintDialog.Accepted:
            if self.print_to(printer):
                self.statusBar().showMessage("Sent to %s" % (printer.outputFileName() or printer.printerName()), 6000)
            else:
                QMessageBox.warning(self, TITLE, "Not printed: the printer could not be opened.")

    def copy(self, quiet=False):
        image = self.canvas.result()
        if image is not None:
            QApplication.clipboard().setImage(image)
            if not quiet:
                self.statusBar().showMessage("Copied to the clipboard (with the marks)", 4000)


def main(argv=None):
    app = QApplication(list(sys.argv if argv is None else argv))
    app.setApplicationName(TITLE)
    window = SnipWindow()
    window.show()
    if "--new" in (argv or sys.argv):
        QTimer.singleShot(300, window.new_capture)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
