# -*- coding: utf-8 -*-
"""
Print a page, or save it as PDF (owner, 2026-12-16: COOX printed the screen; "readings or data images, to keep").

Every page of Python Control has "Print / PDF..." (Ctrl+P) in its title bar (ui/windows.py Header); the Data viewer and
the Beamtime Assistant's windows call the same functions. What is printed (content(), or a page's print_content()):

    the picture of the page        what the window shows (a plot, the beamline map, a panel)
    the readings                   every value, state and valve the page shows, read from its widgets (ValueField,
                                   StateChip, ValveMark) with where the device is and its unit; green / yellow / red
                                   as on the page
    its tables                     every table of the page (scan lists, targets, limits...) as it is shown

Each page of paper starts with the page's name, the date and time, the server, the user, Tango or simulation and the
access (read only or write), and ends with "page n / N". The dialog (PrintDialog) chooses: picture and readings /
picture only / readings only; a printer (the default one if it exists, else the only one: srv12 2026-12-16 has one
queue, antares-printer1, and no usable default) or a PDF file (~/Prints/<page>_<date>_<time>.pdf), or both; the
orientation and black and white. The first page is previewed.

The printing itself only reads what the page already shows: nothing is sent to any device.
"""
import getpass
import math
import os
import re
import socket
import time

from PyQt5.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QTableView,
                             QTableWidget, QVBoxLayout, QWidget)

FOLDER = os.environ.get("ANTARES_PRINT_FOLDER") or os.path.join(os.path.expanduser("~"), "Prints")
PAGE_W, PAGE_H = 842.0, 595.0                           # A4 landscape in points; portrait swaps them
MARGIN = 28.0
GREEN, YELLOW, RED, GREY = "#1e7e34", "#8a5a00", "#b00020", "#555555"
LEVEL = {"good": GREEN, "ok": GREEN, "warning": YELLOW, "bad": RED, "alarm": RED, "unknown": GREY}
STATE = {"ON": GREEN, "OPEN": GREEN, "RUNNING": GREEN, "STANDBY": YELLOW, "CLOSE": YELLOW, "MOVING": YELLOW,
         "OFF": GREY, "FAULT": RED, "ALARM": RED, "UNKNOWN": GREY}
READINGS = ["Where", "Device", "Item", "Value", "Unit"]


# ---- what a page shows ------------------------------------------------------------------------------------------
def readings(page):
    """{"title", "columns", "rows", "colours"} of every value, state and valve the page shows (its widgets), in the
    page's order, once each; None when it shows none."""
    from widgets.indicators import PressureField, StateChip, ValueField, format_value
    try:
        from ui.synoptic import ValveMark
    except ImportError:                                 # noqa: BLE001
        ValveMark = ()
    try:
        from runtime.alarms import Namer
        namer = Namer()
    except Exception:                                   # noqa: BLE001
        namer = None
    rows, colours, seen = [], {}, set()

    def where(device):
        return namer.chamber(device, "en") if namer else ""

    def name(device):
        return namer.device(device, "en") if namer else device.split("/")[-1]

    for widget in page.findChildren(QWidget):
        if not widget.isVisibleTo(page) and widget is not page:
            continue
        if isinstance(widget, ValueField):
            key = (widget.device.lower(), widget.attribute.lower())
            if key in seen:
                continue
            seen.add(key)
            payload = widget.payload or {}
            value = format_value(payload) if payload.get("ok") else "no value"
            rows.append([where(widget.device), "%s  [%s]" % (name(widget.device), widget.device), widget.attribute,
                         value, str(payload.get("unit") or "")])
            level = getattr(widget, "level", None) if isinstance(widget, PressureField) else None
            colours[(len(rows) - 1, 3)] = LEVEL.get(level, GREY if not payload.get("ok") else "#000000")
        elif isinstance(widget, StateChip) or (ValveMark and isinstance(widget, ValveMark)):
            device = widget.device if isinstance(widget, StateChip) else widget.equipment["device"]
            key = (device.lower(), "state")
            if key in seen:
                continue
            seen.add(key)
            state = widget.text() if isinstance(widget, StateChip) else getattr(widget, "state_text", "")
            rows.append([where(device), "%s  [%s]" % (name(device), device),
                         "valve state" if not isinstance(widget, StateChip) else "state", state or "-", ""])
            colours[(len(rows) - 1, 3)] = STATE.get(str(state).upper(), "#000000")
    if not rows:
        return None
    return {"title": "Readings", "columns": READINGS, "rows": rows, "colours": colours}


def tables(page):
    """Every table the page shows ([{"title", "columns", "rows"}]), as it is shown (hidden columns left out)."""
    out = []
    for view in page.findChildren(QTableView):
        if not view.isVisibleTo(page) or view.model() is None:
            continue
        model = view.model()
        cols = [c for c in range(model.columnCount()) if not view.isColumnHidden(c)]
        if not cols or model.rowCount() == 0:
            continue
        head = [str(model.headerData(c, Qt.Horizontal) or "") for c in cols]
        rows = []
        for r in range(model.rowCount()):
            if view.isRowHidden(r):
                continue
            row = []
            for c in cols:
                value = model.data(model.index(r, c))
                if value is None:
                    check = model.data(model.index(r, c), Qt.CheckStateRole)
                    value = {Qt.Checked: "yes", Qt.Unchecked: "no"}.get(check, "")
                row.append(str(value))
            rows.append(row)
        title = view.accessibleName() or view.toolTip().split("\n")[0][:80] or "Table"
        out.append({"title": title, "columns": head, "rows": rows, "colours": {}})
    return out


def logs(page, last=60):
    """The read-only text boxes of the page (scan logs...): their last lines, one block each."""
    from PyQt5.QtWidgets import QPlainTextEdit
    out = []
    for box in page.findChildren(QPlainTextEdit):
        if not box.isVisibleTo(page) or not box.isReadOnly():
            continue
        lines = [l for l in box.toPlainText().splitlines() if l.strip()][-last:]
        if lines:
            out.append({"title": "Log (last %d lines)" % len(lines), "columns": ["Line"], "rows": [[l] for l in lines],
                        "colours": {}})
    return out


def content(window, title=None, page=None, picture=True):
    """What a window prints: its own print_content() when it has one; else the picture of its page, then what the
    window or its page add (print_extra(): e.g. the parameters of a scan, the curves of a trend), its readings, its
    tables and its logs."""
    for owner in (window, getattr(window, "page", None)):
        own = getattr(owner, "print_content", None)
        if callable(own):
            found = own()
            if found:
                return found
    page = page or (window.centralWidget() if hasattr(window, "centralWidget") and window.centralWidget() else window)
    extra = []
    for owner in (window, getattr(window, "page", None)):
        add = getattr(owner, "print_extra", None)
        if callable(add):
            extra += [b for b in (add() or []) if b]
    blocks = extra + [b for b in [readings(page)] + tables(page) + logs(page) if b]
    return {"title": title or window.windowTitle() or "ANTARES",
            "picture": window.grab().toImage() if picture else None, "tables": blocks}


def header_line(ctx=None, program="Python Control"):
    """Date and time, server, user, Tango or simulation, access."""
    parts = [time.strftime("%Y-%m-%d %H:%M:%S"), socket.gethostname().split(".")[0]]
    try:
        parts.append("user %s" % getpass.getuser())
    except Exception:                                   # noqa: BLE001
        pass
    gateway = getattr(ctx, "gateway", None)
    if gateway is not None:
        backend = gateway.backend
        parts.append("simulation" if backend.name == "simulation" else "Tango (%s)" % backend.host)
        parts.append("read only" if gateway.read_only else "write access")
    parts.append(program)
    return "   ".join(parts)


# ---- the pages ----------------------------------------------------------------------------------------------------
class Layout(object):
    """Lays out a print content on pages of w x h points; draw(painter, n) draws page n (from 0)."""
    ROW, HEAD = 11.5, 14.0

    def __init__(self, job, info, what="both", portrait=None):
        """portrait None: the orientation is chosen from the content (auto_portrait)."""
        self.job, self.info, self.what = job, info, what
        self.picture = job.get("picture") if what in ("both", "picture") else None
        if self.picture is not None and self.picture.isNull():
            self.picture = None
        self.blocks = job.get("tables") or [] if what in ("both", "readings") else []
        self.device = None
        if portrait is None:
            portrait = auto_portrait(self)
        self._orient(portrait)

    def _orient(self, portrait):
        self.portrait = bool(portrait)
        self.w, self.h = (PAGE_H, PAGE_W) if self.portrait else (PAGE_W, PAGE_H)
        self.pages = self._paginate()

    def picture_area(self):
        rect = self.pages[0]["picture"] if self.pages else None
        return rect.width() * rect.height() if rect is not None else 0.0

    def _paginate(self):
        """[(picture_rect or None, [(block, first_row, last_row, rect)])] per page."""
        top, bottom = MARGIN + 52, self.h - MARGIN - 16
        pages, current, x0, width, y = [], {"picture": None, "parts": []}, MARGIN, self.w - 2 * MARGIN, top
        if self.picture is not None:
            width_pic = (self.w - 2 * MARGIN) * 0.55
            side = self._fit(QRectF(MARGIN, top, width_pic, bottom - top))
            stacked = self._fit(QRectF(MARGIN, top, self.w - 2 * MARGIN, (bottom - top) * 0.55))
            # landscape with readings: the picture beside the tables, or above them for a wide picture (the larger)
            beside = side.width() * side.height() >= stacked.width() * stacked.height()
            if self.blocks and not self.portrait and beside:
                current["picture"] = side
                x0, width = MARGIN + width_pic + 14, self.w - MARGIN - (MARGIN + width_pic + 14)
            else:
                share = 0.55 if self.blocks else 1.0
                rect = self._fit(QRectF(MARGIN, top, self.w - 2 * MARGIN, (bottom - top) * share))
                current["picture"] = rect
                y = rect.bottom() + 14
        for block in self.blocks:
            row = 0
            rows = block["rows"]
            while row < len(rows) or (row == 0 and not rows):
                room = int((bottom - y - self.HEAD - 4) // self.ROW)
                if room < 2:
                    pages.append(current)
                    current, x0, width, y = {"picture": None, "parts": []}, MARGIN, self.w - 2 * MARGIN, top
                    continue
                last = min(len(rows), row + room)
                height = self.HEAD + 4 + (last - row) * self.ROW
                current["parts"].append((block, row, last, QRectF(x0, y, width, height)))
                y += height + 12
                row = last
                if not rows:
                    break
        pages.append(current)
        return pages

    def _fit(self, box):
        size = QSizeF(self.picture.width(), self.picture.height())
        size.scale(box.size(), Qt.KeepAspectRatio)
        return QRectF(box.x(), box.y(), size.width(), size.height())

    def draw(self, painter, number):
        page = self.pages[number]
        self.device = painter.device()              # the fonts are sized for it (see _font)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setPen(QColor("#000000"))
        painter.setFont(self._font(15, True))
        painter.drawText(QRectF(MARGIN, MARGIN, self.w - 2 * MARGIN, 22), Qt.AlignLeft | Qt.AlignVCenter,
                         "ANTARES - %s" % self.job.get("title", ""))
        painter.setFont(self._font(7.5))
        painter.setPen(QColor(GREY))
        painter.drawText(QRectF(MARGIN, MARGIN + 22, self.w - 2 * MARGIN, 14), Qt.AlignLeft | Qt.AlignVCenter, self.info)
        painter.setPen(QPen(QColor("#999999"), 0.6))
        painter.drawLine(int(MARGIN), int(MARGIN + 42), int(self.w - MARGIN), int(MARGIN + 42))
        if page["picture"] is not None:
            painter.drawImage(page["picture"], self.picture)
            painter.setPen(QPen(QColor("#bbbbbb"), 0.6))
            painter.drawRect(page["picture"])
        for block, first, last, rect in page["parts"]:
            self._table(painter, block, first, last, rect)
        painter.setFont(self._font(7))
        painter.setPen(QColor(GREY))
        notes = "   ".join(self.job.get("notes") or [])
        painter.drawText(QRectF(MARGIN, self.h - MARGIN - 10, self.w - 2 * MARGIN, 12), Qt.AlignLeft | Qt.AlignVCenter,
                         ("%s   " % notes if notes else "") + "Values as shown on the page when printed.")
        painter.drawText(QRectF(MARGIN, self.h - MARGIN - 10, self.w - 2 * MARGIN, 12), Qt.AlignRight | Qt.AlignVCenter,
                         "page %d / %d" % (number + 1, len(self.pages)))

    def _table(self, painter, block, first, last, rect):
        columns = block["columns"]
        metrics = self._metrics()
        widths = _widths(block, rect.width(), metrics)
        painter.setFont(self._font(8, True))
        painter.setPen(QColor("#000000"))
        title = block.get("title", "")
        if first:
            title += " (continued)"
        painter.drawText(QRectF(rect.x(), rect.y(), rect.width(), 12), Qt.AlignLeft | Qt.AlignVCenter, title)
        y = rect.y() + self.HEAD
        painter.setFont(self._font(7, True))
        x = rect.x()
        for name, width in zip(columns, widths):
            painter.drawText(QRectF(x, y - 2, width - 3, self.ROW), Qt.AlignLeft | Qt.AlignVCenter,
                             _elide(name, width, metrics))
            x += width
        y += self.ROW
        painter.setFont(self._font(7))
        for index in range(first, last):
            if (index - first) % 2 == 0:
                painter.fillRect(QRectF(rect.x(), y - 1, rect.width(), self.ROW), QColor("#f1f4f7"))
            x = rect.x()
            for col, (cell, width) in enumerate(zip(block["rows"][index], widths)):
                painter.setPen(QColor(block.get("colours", {}).get((index, col), "#000000")))
                painter.drawText(QRectF(x, y - 1, width - 3, self.ROW), Qt.AlignLeft | Qt.AlignVCenter,
                                 _elide(str(cell), width - 3, metrics))
                x += width
            y += self.ROW


    def _font(self, size, bold=False):
        return _font(size, bold, self.device)

    def _metrics(self):
        """Text sizes in page points (the body font, 7 pt)."""
        font = self._font(7)
        return QFontMetricsF(font, self.device) if self.device is not None else QFontMetricsF(font)


def auto_portrait(layout):
    """The orientation for this content: with a picture, the one where the picture is the largest (fewer pages when
    both are within 10 %); without, the one with fewer pages (portrait when equal: tables read down the page)."""
    layout._orient(False)
    land_area, land_pages = layout.picture_area(), len(layout.pages)
    layout._orient(True)
    port_area, port_pages = layout.picture_area(), len(layout.pages)
    if layout.picture is not None and abs(land_area - port_area) > 0.1 * max(land_area, port_area):
        return port_area > land_area
    return port_pages <= land_pages


def _font(size, bold=False, device=None):
    """A font of `size` page points. A painter sizes a font by the dots per inch of its device, in the painter's
    coordinates: on a printer (1200 dpi) whose coordinates are already page points, a plain point size came out about
    17 times too large (owner, 2026-12-16: the giant cut-off header and footer). So the point size is set for 72 dpi."""
    font = QFont("Sans")
    dpi = float(device.logicalDpiY()) if device is not None and device.logicalDpiY() > 0 else 72.0
    font.setPointSizeF(size * 72.0 / dpi)
    font.setBold(bold)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def _widths(block, total, metrics):
    """Column widths from the longest texts (capped), filling `total` (metrics: Layout._metrics)."""
    want = []
    for c, name in enumerate(block["columns"]):
        texts = [name] + [str(r[c]) for r in block["rows"][:200] if c < len(r)]
        want.append(min(max(metrics.horizontalAdvance(t) for t in texts) + 8, total * 0.45))
    scale = total / max(1.0, sum(want))
    return [w * scale for w in want]


def _elide(text, width, metrics):
    return metrics.elidedText(text, Qt.ElideRight, max(10.0, width))


# ---- printer and PDF ------------------------------------------------------------------------------------------
def printers():
    """(names, the one to offer first): the default printer if it exists, else the only one, else the first."""
    from PyQt5.QtPrintSupport import QPrinterInfo
    names = list(QPrinterInfo.availablePrinterNames())
    default = QPrinterInfo.defaultPrinterName()
    first = default if default in names else (names[0] if names else "")
    return names, first


def _paint(layout, printer):
    printer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4),
                                      QPageLayout.Portrait if layout.portrait else QPageLayout.Landscape,
                                      QMarginsF(0, 0, 0, 0)))
    painter = QPainter()
    if not painter.begin(printer):
        return False
    rect = painter.viewport()
    for number in range(len(layout.pages)):
        if number:
            printer.newPage()
        render(layout, painter, rect, number)
    painter.end()
    return True


def render(layout, painter, rect, number):
    """Draw page `number` into the device rectangle `rect`, the page's proportions kept (centred)."""
    scale = min(rect.width() / layout.w, rect.height() / layout.h)
    painter.save()
    painter.translate(rect.x() + (rect.width() - layout.w * scale) / 2.0,
                      rect.y() + (rect.height() - layout.h * scale) / 2.0)
    painter.scale(scale, scale)
    layout.draw(painter, number)
    painter.restore()


def save_pdf(job, path, info, what="both", portrait=None, grey=False):
    """Write the print as a PDF file; its path."""
    from PyQt5.QtPrintSupport import QPrinter
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(path)
    printer.setColorMode(QPrinter.GrayScale if grey else QPrinter.Color)
    printer.setDocName("ANTARES - %s" % job.get("title", ""))
    if not _paint(Layout(job, info, what, portrait), printer):
        raise OSError("the PDF file could not be written: %s" % path)
    return path


def print_on(job, printer_name, info, what="both", portrait=None, grey=False):
    """Send the print to a printer (CUPS on the servers, the Windows printers on the analyser PC)."""
    from PyQt5.QtPrintSupport import QPrinter, QPrinterInfo
    info_printer = QPrinterInfo.printerInfo(printer_name)
    if info_printer.isNull():
        raise OSError("no printer called %s" % printer_name)
    printer = QPrinter(info_printer, QPrinter.HighResolution)
    printer.setColorMode(QPrinter.GrayScale if grey else QPrinter.Color)
    printer.setDocName("ANTARES - %s" % job.get("title", ""))
    if not _paint(Layout(job, info, what, portrait), printer):
        raise OSError("the printer %s could not be opened" % printer_name)
    return printer_name


def preview(job, info, what="both", portrait=None, width=420):
    """The first page as a picture (the dialog's preview)."""
    layout = Layout(job, info, what, portrait)
    scale = width / layout.w
    image = QImage(int(layout.w * scale * 2), int(layout.h * scale * 2), QImage.Format_RGB32)
    image.fill(Qt.white)
    painter = QPainter(image)
    painter.scale(scale * 2, scale * 2)
    layout.draw(painter, 0)
    painter.end()
    return image.scaledToWidth(width, Qt.SmoothTransformation), len(layout.pages)


def default_path(job, folder=FOLDER):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", job.get("title", "page")).strip("_")[:60] or "page"
    return os.path.join(folder, "%s_%s.pdf" % (safe, time.strftime("%Y-%m-%d_%H%M%S")))


# ---- the dialog -------------------------------------------------------------------------------------------------
class PrintDialog(QDialog):
    def __init__(self, job, info, parent=None):
        super(PrintDialog, self).__init__(parent)
        self.job, self.info, self.done_text = job, info, ""
        self.setWindowTitle("Print or save as PDF: %s" % job.get("title", ""))
        self.resize(940, 540)
        row = QHBoxLayout(self)
        left = QVBoxLayout()
        row.addLayout(left, 1)
        what = QGroupBox("What")
        box = QVBoxLayout(what)
        has_picture, has_tables = job.get("picture") is not None, bool(job.get("tables"))
        self.choices = {}
        for key, text in (("both", "The picture of the page and its readings / tables"),
                          ("picture", "The picture of the page only"), ("readings", "The readings / tables only")):
            radio = QRadioButton(text)
            radio.setEnabled(key == "picture" and has_picture or key == "readings" and has_tables
                             or key == "both" and has_picture and has_tables)
            radio.toggled.connect(self._refresh)
            self.choices[key] = radio
            box.addWidget(radio)
        first = "both" if has_picture and has_tables else ("picture" if has_picture else "readings")
        self.choices[first].setChecked(True)
        left.addWidget(what)
        where = QGroupBox("Where")
        grid = QGridLayout(where)
        names, chosen = printers()
        self.to_printer = QRadioButton("Printer")
        self.printer = QComboBox()
        self.printer.addItems(names or ["(no printer found)"])
        if chosen:
            self.printer.setCurrentText(chosen)
        self.to_pdf = QRadioButton("PDF file only")
        self.path = QLineEdit(default_path(job))
        browse = QPushButton("...")
        browse.clicked.connect(self._browse)
        self.keep_pdf = QCheckBox("When printing, also keep a PDF copy (in %s)" % FOLDER)
        self.keep_pdf.setChecked(True)
        (self.to_printer if names else self.to_pdf).setChecked(True)
        self.to_printer.setEnabled(bool(names))
        grid.addWidget(self.to_printer, 0, 0)
        grid.addWidget(self.printer, 0, 1, 1, 2)
        grid.addWidget(self.to_pdf, 1, 0)
        grid.addWidget(self.path, 1, 1)
        grid.addWidget(browse, 1, 2)
        grid.addWidget(self.keep_pdf, 2, 0, 1, 3)
        left.addWidget(where)
        page = QGroupBox("Page")
        line = QHBoxLayout(page)
        line.addWidget(QLabel("Orientation"))
        self.orientation = QComboBox()
        self.orientation.addItems(["Automatic", "Landscape", "Portrait"])
        self.orientation.setToolTip("Automatic: the orientation where the page's picture is the largest "
                                    "(without a picture: the fewer pages). The picture is always scaled to fit.")
        self.orientation.currentIndexChanged.connect(self._refresh)
        line.addWidget(self.orientation)
        line.addWidget(QLabel("Colour"))
        self.colour = QComboBox()
        self.colour.addItems(["Colour", "Black and white"])
        line.addWidget(self.colour)
        line.addStretch(1)
        left.addWidget(page)
        note = QLabel("Each page: the page's name, date and time, server, user, Tango or simulation, access.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        left.addWidget(note)
        left.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.go = QPushButton("Print")
        self.go.setObjectName("go")
        self.go.setDefault(True)
        self.go.clicked.connect(self.run)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.go)
        buttons.addWidget(cancel)
        left.addLayout(buttons)
        right = QVBoxLayout()
        row.addLayout(right, 1)
        self.pages_label = QLabel("")
        right.addWidget(self.pages_label)
        self.picture = QLabel()
        self.picture.setStyleSheet("border:1px solid #bbb; background:white;")
        self.picture.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        right.addWidget(self.picture)
        right.addStretch(1)
        for radio in (self.to_printer, self.to_pdf):
            radio.toggled.connect(self._refresh)
        self._refresh()

    def what(self):
        return next(k for k, r in self.choices.items() if r.isChecked())

    def portrait(self):
        """None = automatic."""
        return (None, False, True)[self.orientation.currentIndex()]

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save as PDF", self.path.text(), "PDF (*.pdf)")
        if path:
            self.path.setText(path if path.lower().endswith(".pdf") else path + ".pdf")

    def _refresh(self, *_):
        if not hasattr(self, "picture"):                 # still being built
            return
        portrait = self.portrait()
        if portrait is None:
            portrait = Layout(self.job, self.info, self.what()).portrait
        image, pages = preview(self.job, self.info, self.what(), portrait)
        self.picture.setPixmap(QPixmap.fromImage(image))
        self.pages_label.setText("Preview: page 1 of %d (%s)" % (pages, "portrait" if portrait else "landscape"))
        self.go.setText("Print" if self.to_printer.isChecked() else "Save PDF")
        self.keep_pdf.setEnabled(self.to_printer.isChecked())

    def run(self):
        what, portrait, grey = self.what(), self.portrait(), self.colour.currentIndex() == 1
        done = []
        try:
            if self.to_printer.isChecked():
                done.append("sent to %s" % print_on(self.job, self.printer.currentText(), self.info, what, portrait,
                                                    grey))
                if self.keep_pdf.isChecked():
                    done.append("PDF %s" % save_pdf(self.job, default_path(self.job), self.info, what, portrait, grey))
            else:
                done.append("PDF %s" % save_pdf(self.job, self.path.text(), self.info, what, portrait, grey))
        except OSError as exc:
            QMessageBox.warning(self, "Print", "Not done: %s" % exc)
            return
        self.done_text = "; ".join(done)
        self.accept()


def ask(window, job, ctx=None, program="Python Control"):
    """The dialog for a print content; the text of what was done ("" when cancelled)."""
    dialog = PrintDialog(job, header_line(ctx, program), window)
    if dialog.exec_() == QDialog.Accepted:
        return dialog.done_text
    return ""


def print_window(window, ctx=None, title=None, program="Python Control", status_window=None):
    """What the "Print / PDF..." buttons call: the window's content, the dialog, a message in the status bar."""
    job = content(window, title)
    job["title"] = re.sub(r"^ANTARES\s*[-:]\s*", "", job.get("title") or "")   # the page says "ANTARES - " itself
    shown = status_window or window
    text = ask(shown, job, ctx, program)
    if text and hasattr(shown, "statusBar"):
        shown.statusBar().showMessage("Printed: %s" % text, 10000)
    return text


def attach(window, title, ctx=None, program="Beamtime Assistant"):
    """Give a window that is not Python Control's (e.g. QuickAlignment's Targets & positions, which is not edited
    here) a "Print / PDF..." toolbar button and Ctrl+P. Returns the function they call."""
    from PyQt5.QtGui import QKeySequence
    from PyQt5.QtWidgets import QAction, QMainWindow, QShortcut

    def run():
        return print_window(window, ctx, title, program)
    if isinstance(window, QMainWindow):
        bar = window.addToolBar("Print")
        bar.setObjectName("antaresPrintBar")
        bar.setMovable(False)
        action = QAction("Print / PDF...", window)
        action.setToolTip("Print what this window shows, or save it as PDF  (Ctrl+P)")
        action.triggered.connect(run)
        bar.addAction(action)
    QShortcut(QKeySequence.Print, window, activated=run)
    window._antares_print = run
    return run
