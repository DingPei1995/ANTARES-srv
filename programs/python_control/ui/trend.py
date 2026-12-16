# -*- coding: utf-8 -*-
"""
Trend: record values against time and draw them as lines.

- Several trend windows can be open at the same time (each click on "Trend").
- Two value axes, Y1 (left) and Y2 (right), e.g. a temperature and a pressure.
  Any number of devices on each axis, as long as their unit is the unit of
  that axis (the first curve put on an axis fixes its unit).
- Interval, time span, linear / log scale, colour and width of each line.
- "Save config": the curves and every setting go to a JSON file
  (config/trends/); "Load config" brings them back.
- "Save data": the recorded values as CSV (trend_data/).

Each window has its own reader thread (TrendSampler); it reads only the
curves of that window, at that window's interval, and stops when the window
closes. Reading never passes the read-only switch (reading is always allowed).
"""
import csv
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PyQt5.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from tango_access import errors
from widgets import style
from widgets.device_card import label

from .windows import BaseWindow, confirm_close

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(ROOT, "config", "trends")
DATA_DIR = os.path.join(ROOT, "trend_data")
COLOURS = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#be185d", "#4d7c0f", "#475569",
           "#b45309"]
MAX_POINTS = 200000                 # per curve; the oldest points are dropped beyond this


class Curve(object):
    def __init__(self, device, attribute, axis="y1", label_="", color=None, width=2.0, enabled=True):
        self.device, self.attribute, self.axis = device, attribute, axis
        self.label = label_ or "%s/%s" % (device.rsplit("/", 1)[-1], attribute)
        self.color, self.width, self.enabled = color or COLOURS[0], float(width), bool(enabled)
        self.unit, self.times, self.values, self.error = None, [], [], ""

    @property
    def key(self):
        return "%s/%s" % (self.device.lower(), self.attribute.lower())

    def to_dict(self):
        return {"device": self.device, "attribute": self.attribute, "label": self.label, "axis": self.axis,
                "color": self.color, "width": self.width, "enabled": self.enabled}

    def add(self, t, value):
        self.times.append(t)
        self.values.append(value)
        if len(self.times) > MAX_POINTS:
            del self.times[:MAX_POINTS // 10], self.values[:MAX_POINTS // 10]


class TrendSampler(QObject):
    """Reads the curves of one window every `interval` seconds, in its own thread."""
    sample = pyqtSignal(float, object)          # time, {curve key: (value or None, unit, error)}

    def __init__(self, gateway):
        super(TrendSampler, self).__init__()
        self.gateway = gateway
        self.interval = 2.0
        self._targets = []                      # [(key, device, attribute)]
        self._lock = threading.Lock()
        self._stop, self._wake = threading.Event(), threading.Event()
        self._running = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=4)
        self._thread = threading.Thread(target=self._loop, name="trend", daemon=True)
        self._thread.start()

    def set_targets(self, curves):
        with self._lock:
            self._targets = [(c.key, c.device, c.attribute) for c in curves if c.enabled]

    def set_running(self, flag):
        if flag:
            self._running.set()
        else:
            self._running.clear()
        self._wake.set()

    def is_running(self):
        return self._running.is_set()

    def close(self):
        self._stop.set()
        self._wake.set()
        self._pool.shutdown(wait=False)

    def _read(self, target):
        key, device, attribute = target
        try:
            payload = self.gateway.read_attribute(device, attribute)
            value = payload.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return key, (None, payload.get("unit") or "", "not a number: %r" % (value,))
            return key, (float(value), payload.get("unit") or "", "")
        except Exception as exc:
            return key, (None, None, errors.short(exc))

    def _loop(self):
        while not self._stop.is_set():
            if not self._running.is_set():
                self._wake.wait(0.5)
                self._wake.clear()
                continue
            started = time.time()
            with self._lock:
                targets = list(self._targets)
            try:
                results = dict(self._pool.map(self._read, targets)) if targets else {}
            except RuntimeError:                # pool shut down: the window is closing
                return
            if self._stop.is_set():
                return
            try:
                self.sample.emit(started, results)
            except RuntimeError:
                return
            self._wake.wait(max(0.05, self.interval - (time.time() - started)))
            self._wake.clear()


def _nice_ticks(low, high, count=6):
    if not (math.isfinite(low) and math.isfinite(high)) or high <= low:
        return [low]
    raw = (high - low) / max(1, count)
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 5, 10) if m * power >= raw)
    first = math.ceil(low / step) * step
    return [first + i * step for i in range(int((high - first) / step + 1e-9) + 1)]


class TrendPlot(QWidget):
    """Lines against time with a left (Y1) and a right (Y2) axis."""

    def __init__(self, window):
        super(TrendPlot, self).__init__()
        self.window_ = window
        self.setMinimumSize(520, 320)

    def _range(self, axis, t0, t1):
        cfg = self.window_.axes[axis]
        values = []
        for curve in self.window_.curves:
            if curve.axis == axis and curve.enabled:
                values += [v for t, v in zip(curve.times, curve.values) if v is not None and t0 <= t <= t1
                           and (v > 0 or not cfg["log"])]
        if not cfg["auto"] and cfg["max"] > cfg["min"] and (not cfg["log"] or cfg["min"] > 0):
            return cfg["min"], cfg["max"], bool(values)
        if not values:
            return (1e-10, 1e-6, False) if cfg["log"] else (0.0, 1.0, False)
        low, high = min(values), max(values)
        if cfg["log"]:
            return 10 ** math.floor(math.log10(low)), 10 ** math.ceil(math.log10(high) + 1e-12), True
        if high == low:
            pad = abs(high) * 0.05 or 1.0
        else:
            pad = (high - low) * 0.08
        return low - pad, high + pad, True

    def paintEvent(self, event):
        w = self.window_
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#ffffff"))
        area = QRectF(self.rect()).adjusted(78, 30, -78, -44)
        p.setPen(QPen(QColor(style.BORDER)))
        p.drawRect(area)
        now = time.time()
        all_times = [c.times[0] for c in w.curves if c.times] + [c.times[-1] for c in w.curves if c.times]
        if not all_times:
            p.setPen(QColor(style.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "No data yet. Add a curve, then Start.")
            p.end()
            return
        t1 = max(all_times) if not w.sampler.is_running() else max(max(all_times), now)
        t0 = min(all_times) if not w.span_s else t1 - w.span_s
        if t1 <= t0:
            t1 = t0 + 1.0

        def x_of(t):
            return area.left() + area.width() * (t - t0) / (t1 - t0)

        # time axis
        p.setPen(QColor(style.MUTED))
        for i in range(7):
            t = t0 + (t1 - t0) * i / 6.0
            x = x_of(t)
            p.setPen(QPen(QColor("#eef0f3")))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            p.setPen(QColor(style.MUTED))
            fmt = "%H:%M:%S" if (t1 - t0) < 86400 else "%d/%m %H:%M"
            p.drawText(QRectF(x - 50, area.bottom() + 4, 100, 16), Qt.AlignCenter, time.strftime(fmt, time.localtime(t)))
        p.drawText(QRectF(area.left(), area.bottom() + 22, area.width(), 16), Qt.AlignCenter,
                   "%s   -   %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
                                    time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t1))))
        # value axes
        for axis, left in (("y1", True), ("y2", False)):
            cfg = w.axes[axis]
            curves = [c for c in w.curves if c.axis == axis and c.enabled]
            if not curves:
                continue
            low, high, _ = self._range(axis, t0, t1)
            log = cfg["log"]

            def y_of(v, low=low, high=high, log=log):
                if log:
                    if v <= 0:
                        return None
                    return area.bottom() - area.height() * (math.log10(v) - math.log10(low)) / (
                        math.log10(high) - math.log10(low))
                return area.bottom() - area.height() * (v - low) / (high - low)

            ticks = [10 ** e for e in range(int(round(math.log10(low))), int(round(math.log10(high))) + 1)] \
                if log else _nice_ticks(low, high)
            if log and len(ticks) > 9:
                ticks = ticks[::int(math.ceil(len(ticks) / 9.0))]
            for tick in ticks:
                y = y_of(tick)
                if y is None or y < area.top() - 1 or y > area.bottom() + 1:
                    continue
                if left:
                    p.setPen(QPen(QColor("#eef0f3")))
                    p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
                p.setPen(QColor(style.TEXT))
                text = "%.0e" % tick if log else "%.4g" % tick
                rect = QRectF(2, y - 8, 70, 16) if left else QRectF(area.right() + 6, y - 8, 70, 16)
                p.drawText(rect, (Qt.AlignRight if left else Qt.AlignLeft) | Qt.AlignVCenter, text)
            title = "%s  [%s]%s" % (axis.upper(), cfg["unit"] or "-", "  log" if log else "")
            p.setPen(QColor(style.TEXT))
            p.drawText(QRectF(4 if left else area.right() - 150, 6, 226, 18),
                       Qt.AlignLeft if left else Qt.AlignRight, title)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setClipRect(area.adjusted(0, -1, 0, 1))
            for curve in curves:
                p.setPen(QPen(QColor(curve.color), curve.width))
                polygon = QPolygonF()
                step = max(1, len(curve.times) // 4000)         # keep the drawing fast with long records
                for index in range(0, len(curve.times), step):
                    t, v = curve.times[index], curve.values[index]
                    y = None if v is None or t < t0 else y_of(v)
                    if y is None:
                        if polygon.size() > 1:
                            p.drawPolyline(polygon)
                        elif polygon.size() == 1:
                            p.drawPoint(polygon.at(0))
                        polygon = QPolygonF()
                        continue
                    polygon.append(QPointF(x_of(t), y))
                if polygon.size() > 1:
                    p.drawPolyline(polygon)
                elif polygon.size() == 1:
                    p.setPen(QPen(QColor(curve.color), max(4.0, curve.width * 2)))
                    p.drawPoint(polygon.at(0))
            p.setClipping(False)
            p.setRenderHint(QPainter.Antialiasing, False)
        # legend
        x = area.left() + 150
        for curve in w.curves:
            if not curve.enabled:
                continue
            p.setPen(QPen(QColor(curve.color), 3))
            p.drawLine(QPointF(x, 15), QPointF(x + 18, 15))
            p.setPen(QColor(style.TEXT))
            text = "%s (%s)" % (curve.label, curve.axis.upper())
            width = p.fontMetrics().horizontalAdvance(text) + 12
            p.drawText(QRectF(x + 22, 6, width, 18), Qt.AlignLeft | Qt.AlignVCenter, text)
            x += 26 + width
            if x > area.right() - 200:
                break
        p.end()


class AddCurveDialog(QDialog):
    """Choose a device and an attribute from the interface, or type them."""

    def __init__(self, ctx, parent=None):
        super(AddCurveDialog, self).__init__(parent)
        self.setWindowTitle("Add a curve")
        self.resize(560, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Pick a numeric value of the interface, or type a Tango device and attribute.", "muted"))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("filter: pressure, cx1, temperature, sample...")
        self.filter.textChanged.connect(self._filter)
        layout.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Device / attribute", "Name"])
        self.tree.setColumnWidth(0, 330)
        labels = {k.lower(): v for k, v in ctx.layout_file.get("labels", {}).items()}
        order = [s["id"] for s in ctx.data["sections"]]
        by_section = {}
        for key, entry in ctx.data["devices"].items():
            numbers = [a["name"] for a in entry["attrs"] if a["kind"] == "number"]
            if numbers:
                by_section.setdefault(entry["section"], []).append((key, entry, numbers))
        for section in sorted(by_section, key=lambda s: order.index(s) if s in order else 99):
            top = QTreeWidgetItem(self.tree, [section, ""])
            for key, entry, numbers in sorted(by_section[section]):
                node = QTreeWidgetItem(top, [entry["device"], labels.get(key, entry["title"])])
                for name in numbers:
                    leaf = QTreeWidgetItem(node, [name, ""])
                    leaf.setData(0, Qt.UserRole, (entry["device"], name, labels.get(key, entry["title"])))
        self.tree.itemClicked.connect(self._picked)
        self.tree.itemDoubleClicked.connect(lambda item, _: item.data(0, Qt.UserRole) and self.accept())
        layout.addWidget(self.tree, 1)
        form = QFormLayout()
        self.device, self.attribute, self.name = QLineEdit(), QLineEdit(), QLineEdit()
        self.axis = QComboBox()
        self.axis.addItems(["Y1 (left)", "Y2 (right)"])
        form.addRow("Device", self.device)
        form.addRow("Attribute", self.attribute)
        form.addRow("Name on the plot", self.name)
        form.addRow("Axis", self.axis)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _picked(self, item, _column):
        data = item.data(0, Qt.UserRole)
        if data:
            self.device.setText(data[0])
            self.attribute.setText(data[1])
            self.name.setText("%s %s" % (data[2], data[1]))

    def _filter(self, text):
        words = text.lower().split()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            any_device = False
            for j in range(top.childCount()):
                node = top.child(j)
                hay = (node.text(0) + " " + node.text(1) + " " + " ".join(
                    node.child(k).text(0) for k in range(node.childCount()))).lower()
                show = all(word in hay for word in words)
                node.setHidden(not show)
                node.setExpanded(bool(words) and show)
                any_device = any_device or show
            top.setHidden(not any_device)
            top.setExpanded(bool(words) and any_device)

    def result_curve(self):
        return (self.device.text().strip(), self.attribute.text().strip(), self.name.text().strip(),
                "y1" if self.axis.currentIndex() == 0 else "y2")


class TrendWindow(BaseWindow):
    def __init__(self, ctx, parent_window=None, standalone=False, config_path=None, entry=None):
        super(TrendWindow, self).__init__(ctx, "Trend", None, parent_window, standalone, emergency=False)
        self.curves = []
        self.axes = {a: {"log": False, "auto": True, "min": 0.0, "max": 1.0, "unit": ""} for a in ("y1", "y2")}
        self.span_s = 0.0
        self.config_path = None
        self.sampler = TrendSampler(ctx.gateway)
        self.sampler.sample.connect(self._on_sample)
        self._building = False

        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)
        bar = QHBoxLayout()
        self.start = QPushButton("Start")
        self.start.setObjectName("go")
        self.start.clicked.connect(self.toggle)
        bar.addWidget(self.start)
        bar.addWidget(label("Interval (s)"))
        self.interval = QDoubleSpinBox()
        self.interval.setRange(0.2, 3600.0)
        self.interval.setDecimals(1)
        self.interval.setValue(2.0)
        self.interval.valueChanged.connect(self._settings_changed)
        bar.addWidget(self.interval)
        bar.addWidget(label("Shown span (min, 0 = all)"))
        self.span = QDoubleSpinBox()
        self.span.setRange(0.0, 100000.0)
        self.span.setDecimals(1)
        self.span.valueChanged.connect(self._settings_changed)
        bar.addWidget(self.span)
        bar.addWidget(label("Saved trend"))
        self.saved = QComboBox()                        # owner 2026-12-16: the saved trends, no folder to look for
        self.saved.setToolTip("The saved trends of config/trends/library/ (the ATK Trend's files and the attribute "
                              "lists): choosing one replaces the curves")
        self.saved.setMinimumWidth(260)
        self._saved_entries = []
        self._fill_saved()
        self.saved.activated.connect(self._saved_chosen)
        bar.addWidget(self.saved)
        bar.addStretch(1)
        for text, slot, tip in (("Load config...", self.load_config, "Curves and settings from a JSON file"),
                                ("Save config...", self.save_config, "Curves and every setting to a JSON file"),
                                ("Save data...", self.save_data, "The recorded values as a CSV file"),
                                ("Clear data", self.clear_data, "Forget the recorded values (the curves stay)"),
                                ("Open in ATK Trend", self.open_in_atk,
                                 "The curves of this window in the Trends window of the Tango Java tools (ATK):\n"
                                 "written to config/trends/atk/ (ATK's own format), then opened. Real Tango only.")):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            bar.addWidget(button)
            if slot == self.open_in_atk:
                self.atk_button = button
                button.setEnabled(ctx.gateway.backend.name == "tango")
        outer.addLayout(bar)

        splitter = QSplitter(Qt.Vertical)
        self.plot = TrendPlot(self)
        splitter.addWidget(self.plot)
        lower = QWidget()
        low = QHBoxLayout(lower)
        low.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        buttons = QHBoxLayout()
        add = QPushButton("Add curve...")
        add.setObjectName("command")
        add.clicked.connect(self.add_curve_dialog)
        remove = QPushButton("Remove selected curve")
        remove.clicked.connect(self.remove_selected)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        self.message = label("", "muted")
        buttons.addWidget(self.message)
        left.addLayout(buttons)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["On", "Name", "Device / attribute", "Axis", "Colour", "Width",
                                              "Unit", "Last value"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.itemChanged.connect(self._item_changed)
        self.table.setMinimumHeight(150)
        left.addWidget(self.table)
        low.addLayout(left, 1)
        low.addWidget(self._axis_box("y1", "Y1 (left)"))
        low.addWidget(self._axis_box("y2", "Y2 (right)"))
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        outer.addWidget(splitter, 1)
        self.page_widget = page
        self.scroll.setWidget(page)
        self.resize(1180, 760)
        self._show_title()
        if config_path:
            self._load(config_path)
        elif entry is not None:
            self.use_entry(entry)

    # ---- axis settings -----------------------------------------------------
    def _axis_box(self, axis, title):
        box = QFrame()
        box.setObjectName("card")
        grid = QGridLayout(box)
        grid.setContentsMargins(10, 8, 10, 8)
        grid.addWidget(label(title, "cardTitle"), 0, 0, 1, 2)
        unit = label("unit: -", "muted")
        grid.addWidget(unit, 1, 0, 1, 2)
        log = QCheckBox("Log scale")
        auto = QCheckBox("Auto range")
        auto.setChecked(True)
        low, high = QLineEdit("0"), QLineEdit("1")
        for field in (low, high):
            field.setMaximumWidth(90)
            field.setEnabled(False)
        grid.addWidget(log, 2, 0, 1, 2)
        grid.addWidget(auto, 3, 0, 1, 2)
        grid.addWidget(label("Min"), 4, 0)
        grid.addWidget(low, 4, 1)
        grid.addWidget(label("Max"), 5, 0)
        grid.addWidget(high, 5, 1)
        grid.setRowStretch(6, 1)
        widgets = {"unit": unit, "log": log, "auto": auto, "min": low, "max": high}
        setattr(self, "_axis_" + axis, widgets)

        def changed(*_):
            if self._building:
                return
            cfg = self.axes[axis]
            cfg["log"], cfg["auto"] = log.isChecked(), auto.isChecked()
            low.setEnabled(not cfg["auto"])
            high.setEnabled(not cfg["auto"])
            try:
                cfg["min"], cfg["max"] = float(low.text()), float(high.text())
            except ValueError:
                pass
            self.plot.update()

        log.toggled.connect(changed)
        auto.toggled.connect(changed)
        low.editingFinished.connect(changed)
        high.editingFinished.connect(changed)
        return box

    def _show_axes(self):
        self._building = True
        for axis in ("y1", "y2"):
            cfg, widgets = self.axes[axis], getattr(self, "_axis_" + axis)
            widgets["unit"].setText("unit: %s" % (cfg["unit"] or "- (set by the first curve)"))
            widgets["log"].setChecked(cfg["log"])
            widgets["auto"].setChecked(cfg["auto"])
            widgets["min"].setText("%g" % cfg["min"])
            widgets["max"].setText("%g" % cfg["max"])
            widgets["min"].setEnabled(not cfg["auto"])
            widgets["max"].setEnabled(not cfg["auto"])
        self._building = False

    def _settings_changed(self, *_):
        if self._building:
            return
        self.sampler.interval = self.interval.value()
        self.span_s = self.span.value() * 60.0
        self.plot.update()

    def _show_title(self):
        name = os.path.basename(self.config_path) if self.config_path else "new"
        self.setWindowTitle("ANTARES - Trend - %s" % name)

    # ---- curves ------------------------------------------------------------
    def axis_unit(self, axis, ignore=None):
        for curve in self.curves:
            if curve is not ignore and curve.axis == axis and curve.unit is not None:
                return curve.unit
        return None

    def add_curve(self, device, attribute, axis="y1", name="", color=None, width=2.0, enabled=True, check=True):
        """Returns the curve, or None with a message when it is refused (unit of the axis)."""
        if not device or not attribute or device.count("/") != 2:
            self.message.setText("A Tango device (a/b/c) and an attribute are needed.")
            return None
        curve = Curve(device, attribute, axis, name, color or COLOURS[len(self.curves) % len(COLOURS)], width, enabled)
        if any(c.key == curve.key for c in self.curves):
            self.message.setText("%s/%s is already in this trend." % (device, attribute))
            return None
        if check:
            try:
                payload = self.ctx.gateway.read_attribute(device, attribute)
                curve.unit = payload.get("unit") or ""
            except Exception as exc:
                curve.error = errors.short(exc)
            wanted = self.axis_unit(axis)
            if curve.unit is not None and wanted is not None and curve.unit != wanted:
                other = "y2" if axis == "y1" else "y1"
                QMessageBox.warning(self, "Unit of the axis",
                                    "%s/%s is in '%s' but %s is in '%s'.\n\nA curve can only join an axis that has "
                                    "its unit. Put it on %s, or on a new trend." % (
                                        device, attribute, curve.unit or "no unit", axis.upper(),
                                        wanted or "no unit", other.upper()))
                return None
        self.curves.append(curve)
        self._refresh_units()
        self._fill_table()
        self.sampler.set_targets(self.curves)
        self.message.setText("" if not curve.error else "%s cannot be read now: %s" % (curve.label, curve.error))
        return curve

    def add_curve_dialog(self):
        dialog = AddCurveDialog(self.ctx, self)
        if dialog.exec_() == QDialog.Accepted:
            device, attribute, name, axis = dialog.result_curve()
            self.add_curve(device, attribute, axis, name)

    def remove_selected(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.curves):
            del self.curves[row]
            self._refresh_units()
            self._fill_table()
            self.sampler.set_targets(self.curves)
            self.plot.update()

    def _refresh_units(self):
        for axis in ("y1", "y2"):
            self.axes[axis]["unit"] = self.axis_unit(axis) or ""
        self._show_axes()

    def _fill_table(self):
        self._building = True
        self.table.setRowCount(len(self.curves))
        for row, curve in enumerate(self.curves):
            on = QTableWidgetItem()
            on.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            on.setCheckState(Qt.Checked if curve.enabled else Qt.Unchecked)
            self.table.setItem(row, 0, on)
            self.table.setItem(row, 1, QTableWidgetItem(curve.label))
            source = QTableWidgetItem("%s / %s" % (curve.device, curve.attribute))
            source.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(row, 2, source)
            axis = QComboBox()
            axis.addItems(["Y1", "Y2"])
            axis.setCurrentIndex(0 if curve.axis == "y1" else 1)
            axis.currentIndexChanged.connect(lambda index, c=curve, box=axis: self._axis_changed(c, index, box))
            self.table.setCellWidget(row, 3, axis)
            colour = QPushButton()
            colour.setStyleSheet("background:%s; border:1px solid #94a3b8; min-width:44px;" % curve.color)
            colour.clicked.connect(lambda _=False, c=curve: self._pick_colour(c))
            self.table.setCellWidget(row, 4, colour)
            width = QDoubleSpinBox()
            width.setRange(0.5, 8.0)
            width.setSingleStep(0.5)
            width.setValue(curve.width)
            width.valueChanged.connect(lambda value, c=curve: (setattr(c, "width", value), self.plot.update()))
            self.table.setCellWidget(row, 5, width)
            for column, text in ((6, curve.unit if curve.unit is not None else "?"), (7, "")):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(row, column, item)
        self._building = False

    def _item_changed(self, item):
        if self._building or item.row() >= len(self.curves):
            return
        curve = self.curves[item.row()]
        if item.column() == 0:
            curve.enabled = item.checkState() == Qt.Checked
            self.sampler.set_targets(self.curves)
        elif item.column() == 1:
            curve.label = item.text().strip() or curve.label
        self.plot.update()

    def _axis_changed(self, curve, index, box):
        axis = "y1" if index == 0 else "y2"
        wanted = self.axis_unit(axis, ignore=curve)
        if curve.unit is not None and wanted is not None and wanted != curve.unit:
            QMessageBox.warning(self, "Unit of the axis", "%s is in '%s' but %s is in '%s'." % (
                curve.label, curve.unit or "no unit", axis.upper(), wanted or "no unit"))
            box.blockSignals(True)
            box.setCurrentIndex(0 if curve.axis == "y1" else 1)
            box.blockSignals(False)
            return
        curve.axis = axis
        self._refresh_units()
        self.plot.update()

    def _pick_colour(self, curve):
        colour = QColorDialog.getColor(QColor(curve.color), self, "Colour of %s" % curve.label)
        if colour.isValid():
            curve.color = colour.name()
            self._fill_table()
            self.plot.update()

    # ---- recording ---------------------------------------------------------
    def toggle(self):
        running = not self.sampler.is_running()
        if running and not any(c.enabled for c in self.curves):
            self.message.setText("Add a curve first.")
            return
        self.sampler.interval = self.interval.value()
        self.sampler.set_targets(self.curves)
        self.sampler.set_running(running)
        self.start.setText("Pause" if running else "Start")
        self.statusBar().showMessage("Recording every %.1f s" % self.interval.value() if running else "Paused", 6000)

    def _on_sample(self, t, results):
        if self.closed:
            return
        units_changed = False
        for row, curve in enumerate(self.curves):
            if curve.key not in results:
                continue
            value, unit, problem = results[curve.key]
            curve.error = problem
            if unit is not None and curve.unit is None:
                wanted = self.axis_unit(curve.axis, ignore=curve)
                curve.unit = unit
                units_changed = True
                if wanted is not None and wanted != unit:      # the unit was unknown when the curve was added
                    curve.enabled = False
                    self.message.setText("%s switched off: its unit '%s' is not the unit of %s ('%s')." % (
                        curve.label, unit, curve.axis.upper(), wanted))
                    self.sampler.set_targets(self.curves)
                    self._fill_table()
                    continue
            curve.add(t, value)
            if row < self.table.rowCount():
                self._building = True
                self.table.item(row, 7).setText("%.6g" % value if value is not None else "no value")
                self.table.item(row, 7).setToolTip(problem)
                self.table.item(row, 6).setText(curve.unit if curve.unit is not None else "?")
                self._building = False
        if units_changed:
            self._refresh_units()
        self.plot.update()

    def clear_data(self):
        for curve in self.curves:
            curve.times, curve.values = [], []
        self.plot.update()

    def open_in_atk(self):
        """The curves of this window in the ATK Trend (runtime/atk_trend.py)."""
        from runtime import atk, atk_trend
        if not any(c.enabled for c in self.curves):
            self.message.setText("Add a curve first.")
            return
        name = os.path.splitext(os.path.basename(self.config_path))[0] if self.config_path else "trend"
        text = atk_trend.settings_text([c.to_dict() for c in self.curves], self.interval.value(), self.axes,
                                       "ANTARES %s" % name)
        path = atk_trend.write_settings(text, "%s_%s.txt" % (name, time.strftime("%Y%m%d_%H%M%S")))
        try:
            self.statusBar().showMessage(atk_trend.start(self.ctx.gateway, self.ctx.settings, path), 10000)
        except (atk.AtkError, OSError) as exc:
            QMessageBox.warning(self, "ATK Trend", "The ATK Trend could not be started:\n%s\n\nSettings written: %s"
                                % (exc, path))

    # ---- files ---------------------------------------------------------------
    def _fill_saved(self):
        from runtime import trend_library
        try:
            self._saved_entries = trend_library.catalogue()
        except OSError:
            self._saved_entries = []
        self.saved.clear()
        self.saved.addItem("- choose -", None)
        for entry in self._saved_entries:
            self.saved.addItem("%s%s (%d)" % ("" if entry["kind"] == "atk" else "list: ", entry["title"],
                                              len(entry["curves"])), entry["id"])

    def _saved_chosen(self, index):
        entry_id = self.saved.itemData(index)
        entry = next((e for e in self._saved_entries if e["id"] == entry_id), None)
        if entry is not None:
            self.use_entry(entry)

    def use_entry(self, entry):
        """Show a saved trend (runtime/trend_library.py): its curves and axes replace the ones shown."""
        from runtime import trend_library
        self.apply_config(trend_library.trend_config(entry))
        index = self.saved.findData(entry["id"])
        if index >= 0:
            self.saved.setCurrentIndex(index)
        self.statusBar().showMessage("Saved trend: %s (%d curves)" % (entry["title"], len(entry["curves"])), 8000)

    def print_extra(self):
        """Printed with the picture (widgets/printing.py): each curve, its axis, its last, lowest and highest value."""
        rows = []
        for c in self.curves:
            values = [v for v in c.values if v is not None]
            fmt = (lambda v: "%.3g" % v) if any(abs(v) < 1e-3 or abs(v) >= 1e5 for v in values if v) else \
                (lambda v: "%.4g" % v)
            rows.append([c.label, "%s/%s" % (c.device, c.attribute), {"y1": "left", "y2": "right"}.get(c.axis, c.axis),
                         fmt(values[-1]) if values else "-", fmt(min(values)) if values else "-",
                         fmt(max(values)) if values else "-", c.unit or "", str(len(values))])
        return [{"title": "Curves", "columns": ["Curve", "Attribute", "Axis", "Last", "Lowest", "Highest", "Unit",
                                                "Points"], "rows": rows, "colours": {}}] if rows else []

    def config(self):
        return {"type": "antares-trend", "version": 1, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                "interval_s": self.interval.value(), "span_min": self.span.value(),
                "axes": {a: dict(self.axes[a]) for a in ("y1", "y2")},
                "curves": [c.to_dict() for c in self.curves]}

    def apply_config(self, config):
        if config.get("type") != "antares-trend":
            raise ValueError("this is not a trend configuration file")
        was_running = self.sampler.is_running()
        self.sampler.set_running(False)
        self.curves = []
        self._building = True
        self.interval.setValue(float(config.get("interval_s", 2.0)))
        self.span.setValue(float(config.get("span_min", 0.0)))
        self._building = False
        for axis in ("y1", "y2"):
            self.axes[axis].update({k: v for k, v in config.get("axes", {}).get(axis, {}).items()
                                    if k in ("log", "auto", "min", "max")})
            self.axes[axis]["unit"] = ""
        for c in config.get("curves", []):
            self.add_curve(c["device"], c["attribute"], c.get("axis", "y1"), c.get("label", ""), c.get("color"),
                           c.get("width", 2.0), c.get("enabled", True), check=False)
        self._settings_changed()
        self._refresh_units()
        self._fill_table()
        self.sampler.set_targets(self.curves)
        self.sampler.set_running(was_running)
        self.plot.update()

    def save_config(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save trend configuration",
                                              self.config_path or os.path.join(CONFIG_DIR, "trend.json"), "JSON (*.json)")
        if path:
            self._save(path)

    def _save(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.config(), fh, indent=1)
        self.config_path = path
        self._show_title()
        self.statusBar().showMessage("Configuration saved: %s" % path, 8000)

    def load_config(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path, _ = QFileDialog.getOpenFileName(self, "Load trend configuration", CONFIG_DIR, "JSON (*.json)")
        if path:
            self._load(path)

    def _load(self, path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                self.apply_config(json.load(fh))
        except (OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(self, "Load trend configuration", "Cannot use this file:\n%s" % exc)
            return
        self.config_path = path
        self._show_title()
        self.statusBar().showMessage("Configuration loaded: %s. Press Start to record." % path, 8000)

    def save_data(self):
        if not any(c.times for c in self.curves):
            self.message.setText("No data to save yet.")
            return
        os.makedirs(DATA_DIR, exist_ok=True)
        default = os.path.join(DATA_DIR, "trend_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
        path, _ = QFileDialog.getSaveFileName(self, "Save trend data", default, "CSV (*.csv)")
        if path:
            self.write_data(path)
            self.statusBar().showMessage("Data saved: %s" % path, 8000)

    def write_data(self, path):
        """One line per sample time; an empty cell = no value at that time. The settings are in the header."""
        times = sorted({t for c in self.curves for t in c.times})
        columns = [dict(zip(c.times, c.values)) for c in self.curves]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write("# ANTARES trend data, saved %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            fh.write("# config: %s\n" % json.dumps(self.config()))
            writer = csv.writer(fh)
            writer.writerow(["time", "epoch_s"] + ["%s [%s] (%s/%s)" % (c.label, c.unit or "", c.device, c.attribute)
                                                   for c in self.curves])
            for t in times:
                row = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + (".%03d" % int((t % 1) * 1000)),
                       "%.3f" % t]
                for column in columns:
                    value = column.get(t)
                    row.append("" if value is None else repr(value))
                writer.writerow(row)

    # ---- closing ---------------------------------------------------------------
    def may_close(self):
        if any(c.times for c in self.curves) and self.ctx.settings.get("confirm_on_close", True):
            return QMessageBox.question(self, "Close trend", "Close this trend?\n\nThe recorded values that were "
                                        "not saved with 'Save data' are lost.", QMessageBox.Yes | QMessageBox.No,
                                        QMessageBox.No) == QMessageBox.Yes
        return not self.standalone or confirm_close(self, self.ctx, "the trend")

    def release(self):
        self.sampler.close()
        try:
            self.sampler.sample.disconnect(self._on_sample)
        except TypeError:
            pass
        self.curves = []
        self.header.release()
