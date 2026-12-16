# -*- coding: utf-8 -*-
"""Test of ANTARES Snip (standalone): QT_QPA_PLATFORM=offscreen python test_snip.py"""
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="snip_test_")
os.environ["ANTARES_SNIP_FOLDER"] = os.path.join(TMP, "shots")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt                    # noqa: E402
from PyQt5.QtGui import QMouseEvent                                     # noqa: E402
from PyQt5.QtGui import QColor, QImage, QPixmap                         # noqa: E402
from PyQt5.QtTest import QTest                                          # noqa: E402
from PyQt5.QtWidgets import QApplication                                # noqa: E402

import antares_snip as snip                                             # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def drag(widget, points):
    """Press at the first point, move through the others with the button held, release at the last."""
    def event(kind, point, buttons):
        return QMouseEvent(kind, QPointF(point), Qt.LeftButton, buttons, Qt.NoModifier)
    widget.mousePressEvent(event(QEvent.MouseButtonPress, points[0], Qt.LeftButton))
    for point in points[1:]:
        widget.mouseMoveEvent(event(QEvent.MouseMove, point, Qt.LeftButton))
    widget.mouseReleaseEvent(event(QEvent.MouseButtonRelease, points[-1], Qt.NoButton))


def main():
    app = QApplication.instance() or QApplication([])
    window = snip.SnipWindow()
    window.show()
    image = QImage(400, 300, QImage.Format_ARGB32)
    image.fill(QColor("white"))
    pixmap = QPixmap.fromImage(image)
    window.show_capture(pixmap)
    check("a capture is shown in the window, which stays open; on the clipboard at once",
          window.isVisible() and window.canvas.image.size().width() == 400
          and not QApplication.clipboard().image().isNull() and window.save_action.isEnabled())
    canvas = window.canvas
    canvas.fit = False
    canvas.update_scale()
    window.set_tool("pen")
    window.set_colour("#e11d1d")
    window.width_box.setCurrentIndex(3)                  # 14 px
    drag(canvas, [QPoint(x, 150) for x in range(20, 210, 10)])
    result = canvas.result()
    red = result.pixelColor(100, 150)
    check("the pen draws in red, 14 px wide", red.red() > 200 and red.green() < 60 and len(canvas.marks) == 1
          and result.pixelColor(100, 145).red() > 200 and result.pixelColor(100, 170) == QColor("white"),
          (red.name(), result.pixelColor(100, 145).name()))
    window.set_tool("rect")
    window.set_colour("#1f5fe0")
    window.width_box.setCurrentIndex(0)                  # 2 px
    drag(canvas, [QPoint(250, 50), QPoint(350, 120)])
    result = canvas.result()
    edge, inside = result.pixelColor(300, 50), result.pixelColor(300, 85)
    check("a blue rectangle, 2 px, the inside left as it was", edge.blue() > 180 and edge.red() < 80
          and inside == QColor("white"), (edge.name(), inside.name()))
    window.set_tool("highlighter")
    window.set_colour("#ffd400")
    drag(canvas, [QPoint(20, 250), QPoint(200, 250)])
    marked = canvas.result().pixelColor(100, 250)
    check("the highlighter: yellow, transparent over the picture", marked.blue() < 255 and marked.red() > 200
          and marked.blue() > 50, marked.name())
    window.set_tool("arrow")
    drag(canvas, [QPoint(50, 50)])
    check("an arrow without length is not kept", len(canvas.marks) == 3)
    canvas.ask_text = lambda: ("Beam here", True)
    window.set_tool("text")
    drag(canvas, [QPoint(40, 40)])
    check("a text mark", len(canvas.marks) == 4 and canvas.marks[-1].text == "Beam here")
    canvas.undo()
    canvas.undo()
    check("Undo removes the last marks", len(canvas.marks) == 2)
    canvas.redo()
    check("Redo brings one back", len(canvas.marks) == 3)
    canvas.clear()
    cleared = len(canvas.marks)
    canvas.undo()
    check("Clear marks, then Undo brings them all back", cleared == 0 and len(canvas.marks) == 3, len(canvas.marks))
    path = os.path.join(TMP, "out", "a.png")
    check("save as PNG, with the marks", window.save_to(path) and os.path.exists(path)
          and QImage(path).pixelColor(100, 150).red() > 200)
    jpg = os.path.join(TMP, "out", "b.jpg")
    check("save as JPG", window.save_to(jpg) and QImage(jpg).width() == 400)
    window.quick_save()
    saved = os.listdir(os.environ["ANTARES_SNIP_FOLDER"])
    check("Quick save: into the screenshots folder, named by the date", len(saved) == 1
          and saved[0].startswith("snip_") and saved[0].endswith(".png"), saved)
    check("still open after saving, ready for the next one", window.isVisible())
    from PyQt5.QtPrintSupport import QPrinter
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    pdf = os.path.join(TMP, "out", "print.pdf")
    printer.setOutputFileName(pdf)
    check("Print: the capture with its marks on one page (here to PDF), landscape for a wide capture",
          window.print_action.isEnabled() and window.print_to(printer) and os.path.getsize(pdf) > 2000
          and printer.orientation() == QPrinter.Landscape, os.path.exists(pdf) and os.path.getsize(pdf))
    canvas.fit = True
    canvas.update_scale(window.scroll.viewport().size().__class__(200, 150))
    check("Fit: the capture shown smaller, the marks follow (saved full size)", abs(canvas.scale - 0.5) < 1e-6
          and canvas.result().width() == 400)
    canvas.scale = 0.5
    window.set_tool("pen")
    drag(canvas, [QPoint(10, 10)])
    check("marks drawn on a fitted view land at the right place in the picture",
          canvas.marks[-1].points[0] == (20.0, 20.0), canvas.marks[-1].points)

    shot = QPixmap.fromImage(image)
    picker = snip.RegionPicker(shot, QPoint(0, 0))
    got = []
    picker.picked.connect(got.append)
    picker.show()
    drag(picker, [QPoint(10, 20), QPoint(110, 70)])
    check("a rectangle dragged on the frozen screen gives that part", got and got[0].width() == 100
          and got[0].height() == 50, [g.size() for g in got if g is not None])
    picker = snip.RegionPicker(shot, QPoint(0, 0))
    got = []
    picker.picked.connect(got.append)
    picker.show()
    QTest.keyClick(picker, Qt.Key_Escape)
    check("Esc cancels", got == [None])
    whole, origin = snip.grab_screen()
    check("the screen can be grabbed", not whole.isNull())

    desktop, menu = os.path.join(TMP, "Desktop"), os.path.join(TMP, "menu")
    os.makedirs(desktop)
    env = dict(os.environ, SNIP_DESKTOP=desktop, SNIP_MENU=menu, SNIP_QUIET="1")
    env.pop("DISPLAY", None)
    out = subprocess.run([os.path.join(HERE, "Install_Snip.sh")], env=env, capture_output=True, text=True)
    icon = os.path.join(desktop, "ANTARES_Snip.desktop")
    text = open(icon).read() if os.path.exists(icon) else ""
    check("Install_Snip.sh: the icon on the desktop and in the menu, executable, starting Snip.sh",
          out.returncode == 0 and os.access(icon, os.X_OK) and 'Exec="%s"' % os.path.join(HERE, "Snip.sh") in text
          and os.path.exists(os.path.join(menu, "ANTARES_Snip.desktop")), out.stdout + out.stderr)
    window.close()
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
