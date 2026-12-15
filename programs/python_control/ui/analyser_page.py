# -*- coding: utf-8 -*-
"""
The Analyser page of the Data acquisition program: the MBS analyser program GenAcqTE.vi as it is now,
in one window, aligned with its front panel, so that a reading test only has to compare this page with
LabVIEW.

    left   the sections of acquisition/analyser_readout.py (front-panel captions; the Tango attribute is
           in the tooltip): value read now | new value + Go (only where "settable"), and the commands
           Start / Stop / StartLD / DetectorOff
    right  the image E vs K: Image32 with energy vertical (EScale) and angle horizontal (LScale = XScale*),
           read about every second (analyser_page.image_period_s) while this window is open and "Live" is
           on; colour window as the Data viewer (Min% / Max% / Gamma / Clip). Right-click on it: the
           integrated EDC (the image summed over all angles) instead, and back, as in the Data viewer
    "Save readings" writes what the page shows now (and the image) to logs/analyser_readings/, to keep
    next to a screenshot of LabVIEW.

Numbers are shown in full (%.10g), not with the Tango display format, so that they can be compared
digit by digit with the LabVIEW front panel. The page only reads, except Set and the commands (each asks
for confirmation; all refused in read-only mode). Both acquisition modes: the device is the Tango device
(tango) or the TCP pseudo device (direct); ATK only in the tango mode.
"""
import json
import os
import threading
import time

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QMessageBox,
                             QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from acquisition import analyser_readout
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton, SetButton, SetEntry
from widgets.device_card import label
from widgets.indicators import StateChip, StatusText, ValueField

from .imageview import DEFAULT_TABLE, TABLE_NAMES, ImageView, LevelBar
from .plot import PlotWidget

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READINGS_DIR = os.path.join(ROOT, "logs", "analyser_readings")
RIGHT_SECTIONS = ("scales", "lists")                    # read-only sections drawn under the image


def full_text(value):
    """A value as LabVIEW would show it in full: numbers with up to 10 significant digits."""
    if value is None:
        return "-----"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "%.10g" % value
    if isinstance(value, (list, tuple)) or hasattr(value, "tolist"):
        items = value.tolist() if hasattr(value, "tolist") else value
        return ", ".join(str(v).strip() for v in items)
    return str(value)


class FullField(ValueField):
    """A ValueField that shows the whole value (see full_text), lists joined by commas."""

    def on_value(self, payload):
        super(FullField, self).on_value(payload)
        if payload.get("ok") and self.kind != "bool":
            text = full_text(payload.get("value"))
            need = self.fontMetrics().horizontalAdvance(text) + 16
            if self.kind != "list" and need > self.minimumWidth():      # the whole value, never "..."
                self.setMinimumWidth(min(need, 260))
            self.setText(self._fit(text) if self.kind != "list" else text)
            self.setToolTip("%s/%s = %s" % (self.device, self.attribute, text))


class ChoiceEntry(QWidget):
    """New value from a drop-down list (AcqMode, Lens Mode, PASS ENERGY) + Go. The list comes from the
    analyser (LMList, PEList) or from the configuration. Nothing is sent before the confirmation."""

    def __init__(self, field, scope, choices, device, fallback=None):
        super(ChoiceEntry, self).__init__()
        self.field, self.scope = field, scope
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(110)
        self.button = QPushButton("Go")
        self.button.setFixedWidth(40)
        self.button.clicked.connect(self.send)
        row.addWidget(self.combo)
        row.addWidget(self.button)
        text = "%s/%s  ->  choose, then Go (asks for confirmation)" % (field.device, field.attribute)
        scope.register_control(self.combo, text, field.device)
        scope.register_control(self.button, text, field.device)
        self.touched = False                            # the drop-down shows the analyser's value until chosen
        self.combo.activated.connect(self._chosen)
        if isinstance(choices, str):                    # the name of the list attribute (LMList / PEList)
            self._set_items(list(fallback or []))       # until the analyser answers (analyser.choices_fallback)
            scope.watch_attribute(device, choices, self._fill)
        else:
            self._set_items(list(choices or []))
        scope.watch_attribute(device, field.attribute, self._follow)

    def _chosen(self, _index):
        self.touched = True

    def _follow(self, payload=None):
        """Show the value the analyser has now, as long as the operator has not chosen another one."""
        payload = payload if payload is not None else (self.field.payload or {})
        value = payload.get("value") if payload.get("ok") else None
        if self.touched or value is None:
            return
        index = self.combo.findText(str(value).strip())
        if index >= 0 and index != self.combo.currentIndex():
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(index)
            self.combo.blockSignals(False)

    def _fill(self, payload):
        value = payload.get("value") if payload.get("ok") else None
        if hasattr(value, "tolist"):
            value = value.tolist()
        if isinstance(value, (list, tuple)):
            self._set_items([str(v).strip() for v in value if str(v).strip()])

    def _set_items(self, items):
        if items == [self.combo.itemText(i) for i in range(self.combo.count())]:
            return
        current = self.combo.currentText()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItems(items)
        if current in items:
            self.combo.setCurrentText(current)
        self.combo.blockSignals(False)
        self._follow()

    def send(self):
        value = self.combo.currentText().strip()
        if not value:
            return
        payload = self.field.payload or {}
        if self.scope.write(self, self.field.device, self.field.attribute, value,
                            current=payload.get("value") if payload.get("ok") else None):
            self.touched = False                        # sent: follow the analyser again


def _binned_axes(read, angles, energies, image):
    """Axes of a binned copy of the image (simulation snapshot): same range, fewer, wider steps."""
    def scaled(axis, n_full, n_now):
        try:
            factor = float(n_full) / float(n_now)
        except (TypeError, ValueError, ZeroDivisionError):
            return axis
        return [axis[0] + (factor - 1) * axis[1] / 2.0, axis[1] * factor] if axis and factor > 1 else axis
    return (scaled(angles, read("NoSlices"), len(image)), scaled(energies, read("NoSteps"), len(image[0])))


class ImageReader(QObject):
    """Reads Image32 and its scales in a thread (never in the window's thread). One read at a time."""
    ready = pyqtSignal(object)

    def __init__(self, gateway, device, spec, simulated):
        super(ImageReader, self).__init__()
        self.gateway, self.device, self.spec, self.simulated = gateway, device, spec, simulated
        self.busy = False

    def read(self):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._run, name="analyser-image", daemon=True).start()

    def _value(self, attribute):
        try:
            return self.gateway.read_attribute(self.device, attribute).get("value")
        except Exception:
            return None

    def _run(self):
        started = time.time()
        out = {}
        try:
            image = None
            if self.simulated:                          # simulation: the beamline image of the snapshot, if any
                image = self._value(self.spec["image_attribute"])
                if not (isinstance(image, list) and image and isinstance(image[0], list)):
                    image = None
            if self.simulated and image is None:        # no snapshot image: a fake cut, so the page can be checked
                from acquisition.analyser import SimulatedAnalyser
                fake = SimulatedAnalyser(0.0)
                fake.configure({"mode": "Fixed", "fix_energy": 95.0})
                result = fake.acquire()
                out.update(image=result["image"], angles=result["angles"][:2], energies=result["energies"][:2],
                           angle_label="Angle (deg) [simulated]", energy_label="Kinetic energy (eV) [simulated]")
            else:
                out["image"] = image if image is not None else \
                    self.gateway.read_attribute(self.device, self.spec["image_attribute"]).get("value")
                angles, energies, a_name, e_name = analyser_readout.image_axes(self._value)
                if image is not None:                   # the snapshot image is binned: stretch the steps to match
                    angles, energies = _binned_axes(self._value, angles, energies, image)
                out.update(angles=angles, energies=energies, angle_label=a_name, energy_label=e_name)
            out["act_scans"], out["n_scans"] = self._value("ActScans"), self._value("NoScans")
        except Exception as exc:
            out["error"] = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        out["elapsed"] = time.time() - started
        self.busy = False
        try:
            self.ready.emit(out)
        except RuntimeError:                            # the window is gone
            pass


class GuardedScope(Scope):
    """While a scan of this program runs, the page sends nothing to the analyser except a stop: two
    sources of settings would fight (the scan configures the analyser itself)."""

    def __init__(self, gateway, poller, navigator, owner, busy):
        super(GuardedScope, self).__init__(gateway, poller, navigator, owner)
        self.busy = busy

    def _scan_running(self, parent, what):
        if self.busy():
            QMessageBox.information(parent, "A scan is running", "A scan of this program is running: %s was NOT "
                                    "sent. Stop the scan first (STOP SCAN), or use the Stop button." % what)
            return True
        return False

    def write(self, parent, device, attribute, value, confirm=None, current=None, unit=""):
        if self._scan_running(parent, "%s = %s" % (attribute, value)):
            return False
        return super(GuardedScope, self).write(parent, device, attribute, value, confirm, current, unit)

    def run_command(self, parent, device, name, argument=None, confirm=None, ask=True, show_errors=True):
        if not str(name).lower().startswith("stop") and self._scan_running(parent, "command %s" % name):
            return False
        return super(GuardedScope, self).run_command(parent, device, name, argument, confirm, ask, show_errors)


class AnalyserPage(QWidget):
    def __init__(self, ctx, window):
        super(AnalyserPage, self).__init__()
        self.setObjectName("page")
        self.ctx, self.manager = ctx, ctx.scans
        self.config = self.manager.config
        self.spec = analyser_readout.page_config(self.config)
        self.device = self.config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs")
        self.direct = self.config.get("_mode", {}).get("mode") == "direct"
        self.scope = scope = GuardedScope(ctx.gateway, ctx.poller, window, self, self.manager.is_busy)
        self.fields = {}                                # attribute -> FullField
        self.last_image = None

        body = QVBoxLayout(self)
        body.setContentsMargins(10, 6, 10, 8)
        body.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(label("GenAcqTE.vi", "cardTitle", self.device))
        chip = StateChip(self.device, scope)
        chip.setMinimumWidth(100)
        head.addWidget(chip)
        if self.direct:
            d = self.config.get("direct", {})
            where = "TCP server %s:%s (direct mode, no Tango)" % (d.get("host", "127.0.0.1"),
                                                                   (d.get("ports") or {}).get("command", 1234))
        else:
            where = "Tango device %s (as COOX)" % self.device
        head.addWidget(label(where, "muted"))
        head.addStretch(1)
        save = QPushButton("Save readings")
        save.setToolTip("Write every value shown here, and the image, to logs/analyser_readings/ (reads only)")
        save.clicked.connect(self.save_readings)
        head.addWidget(save)
        if not self.direct:
            head.addWidget(AtkButton(self.device, scope))
        body.addLayout(head)
        head.itemAt(0).widget().setToolTip(        # in the user guide (README, Analyser page): a tooltip, not a text
            "The same items as the front panel of GenAcqTE.vi (captions of LabVIEW; the Tango name is in the tooltip). "
            "Numbers are shown in full to compare them with LabVIEW. Set and the commands ask for confirmation and are "
            "refused in read-only mode. Green = a value read from the analyser; items without Go ('settable = false') "
            "are changed in GenAcqTE.vi (config/acquisition.json, analyser_page).")

        # left: the settings; right: the image, then the read-only scales and lists (the whole page on one screen)
        columns = QHBoxLayout()
        columns.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self._acquisition_card())
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(self._image_card(window))
        pair = None                                     # two short sections side by side (Deflectors, Detector window)
        for section in self.spec["sections"]:
            if section["key"] == "acquisition":
                continue
            card = self._section_card(section)
            if section["key"] in RIGHT_SECTIONS:
                right.addWidget(card)
            elif len(section["fields"]) <= 6 and section["key"] != "lists":
                if pair is None:
                    pair = QHBoxLayout()
                    pair.setSpacing(6)
                    pair.addWidget(card, 1)
                    left.addLayout(pair)
                else:
                    pair.addWidget(card, 1)
                    pair = None
            else:
                left.addWidget(card)
        left.addStretch(1)
        right.addStretch(1)                             # the image keeps its size, at the top
        columns.addLayout(left, 5)
        columns.addLayout(right, 5)
        body.addLayout(columns, 1)

        self.reader = ImageReader(ctx.gateway, self.device, self.spec, ctx.gateway.backend.name == "simulation")
        self.reader.ready.connect(self._show_image)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(int(1000 * max(0.2, float(self.spec.get("image_period_s", 1.0)))))
        QTimer.singleShot(200, self.reader.read)

    # ---- the left column --------------------------------------------------
    def _field(self, grid, line, col, caption, attribute, kind, settable):
        name = label(caption, "rowName", "%s / %s" % (self.device, attribute))
        name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(name, line, col)
        shown = "string" if kind in ("choice", "list") else kind
        field = FullField(self.device, attribute, self.scope, "list" if kind == "list" else shown)
        field.setMinimumWidth(96 if kind != "list" else 240)
        self.fields[attribute] = field
        if kind == "list":
            field.setFixedHeight(24)
            grid.addWidget(field, line, col + 1, 1, 2)
            return
        grid.addWidget(field, line, col + 1)
        if not settable:
            return
        if kind == "choice":
            fallback = (self.config.get("analyser", {}).get("choices_fallback") or {}).get(
                {"LensMode": "lens_mode", "PASSENERGY": "pass_energy"}.get(attribute, ""))
            control = ChoiceEntry(field, self.scope, self.spec["choices"].get(attribute), self.device, fallback)
        elif kind == "bool":
            control = SetButton(field, self.scope)
        else:
            field.integer = kind == "int"
            control = SetEntry(field, self.scope)
        grid.addWidget(control, line, col + 2)

    def _card(self, title):
        frame = QFrame()
        frame.setObjectName("card")
        box = QVBoxLayout(frame)
        box.setContentsMargins(10, 5, 10, 6)
        box.setSpacing(3)
        box.addWidget(label(title, "cardTitle"))
        return frame, box

    def _section_card(self, section):
        frame, box = self._card(section["title"])
        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(2)
        items = section["fields"]
        per_column = len(items) if len(items) <= 4 or section["key"] == "lists" else -(-len(items) // 2)
        for index, item in enumerate(items):
            col = 0 if index < per_column else 4
            self._field(grid, index % per_column, col, item[0], item[1], item[2],
                        bool(item[3]) if len(item) > 3 else False)
        grid.setColumnStretch(3, 1)
        grid.setColumnStretch(7, 1)
        box.addLayout(grid)
        return frame

    def _acquisition_card(self):
        section = next((s for s in self.spec["sections"] if s["key"] == "acquisition"),
                       {"title": "Acquisition", "fields": []})
        frame, box = self._card(section["title"])
        line = QHBoxLayout()
        line.setSpacing(6)
        for name, caption in self.spec["commands"]:
            confirm = None if name.lower().startswith("stop") else (
                "%s in GenAcqTE.vi with the settings it has now. Nothing is saved by this program." % caption)
            line.addWidget(CommandButton(self.device, {"name": name, "label": caption, "argument": False,
                                                       "confirm": confirm}, self.scope))
        self.progress = QProgressBar()
        self.progress.setFormat("scan %v of %m")
        self.progress.setMinimumWidth(160)
        self.progress.setValue(0)
        line.addWidget(self.progress, 1)
        box.addLayout(line)
        box.addWidget(StatusText(self.device, self.scope))
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(3)
        for index, item in enumerate(section["fields"]):
            self._field(grid, index // 3, 3 * (index % 3), item[0], item[1], item[2], False)
        box.addLayout(grid)
        self.scope.watch_attribute(self.device, "ActScans", lambda p: self._progress(p, "value"))
        self.scope.watch_attribute(self.device, "NoScans", lambda p: self._progress(p, "maximum"))
        return frame

    def _progress(self, payload, which):
        try:
            number = int(payload.get("value")) if payload.get("ok") else 0
        except (TypeError, ValueError):
            number = 0
        if which == "maximum":
            self.progress.setMaximum(max(1, number))
        else:
            self.progress.setValue(min(number, self.progress.maximum()))

    # ---- the image ---------------------------------------------------------
    def _image_card(self, window):
        frame, box = self._card("Image  E vs K  (%s)   right-click: integrated EDC / image"
                                % self.spec["image_attribute"])
        controls = QHBoxLayout()
        self.live = QCheckBox("Live (every %g s)" % float(self.spec.get("image_period_s", 1.0)))
        self.live.setChecked(True)
        self.live.setToolTip("Read the image again and again while this window is open (reading only)")
        controls.addWidget(self.live)
        now = QPushButton("Read now")
        now.clicked.connect(self.reader_read)
        controls.addWidget(now)
        controls.addWidget(QLabel("Colours"))
        tables = QComboBox()
        tables.addItems(TABLE_NAMES)
        tables.setCurrentText(DEFAULT_TABLE)
        controls.addWidget(tables)
        controls.addStretch(1)
        box.addLayout(controls)
        self.image = ImageView("No image read yet")
        self.image.setMinimumSize(420, 400)
        self.image.setMaximumHeight(700)
        tables.currentTextChanged.connect(self.image.set_table)
        self.right = QStackedWidget()                   # 0: the image, 1: its integrated EDC (right-click)
        image_page = QWidget()
        image_box = QVBoxLayout(image_page)
        image_box.setContentsMargins(0, 0, 0, 0)
        image_box.addWidget(self.image, 1)
        image_box.addWidget(LevelBar(self.image))
        self.right.addWidget(image_page)
        self.edc = PlotWidget()                         # the image summed over all angles
        self.edc.setMinimumSize(420, 400)
        self.right.addWidget(self.edc)
        for widget in (self.image, self.edc):
            widget.setContextMenuPolicy(Qt.CustomContextMenu)
            widget.customContextMenuRequested.connect(lambda pos, w=widget: self._right_menu(w, pos))
        box.addWidget(self.right, 1)
        self.image_info = label("", "muted")
        self.image_info.setWordWrap(True)
        box.addWidget(self.image_info)
        return frame

    def _draw_edc(self):
        """The image shown, summed over all its angles (integrated EDC), as in the Data viewer."""
        data = self.image.data                          # [energy][angle]
        if data is None:
            self.edc.clear()
            return
        from acquisition import livedata
        energies, title, energy_label = getattr(self, "_shown", (None, "", ""))
        counts = livedata.np.nansum(data, axis=1)
        self.edc.set_curve("EDC, sum over %d angles  (%s)" % (data.shape[1], title),
                           livedata.axis_values(energies, data.shape[0]), [float(v) for v in counts],
                           energy_label or "Kinetic energy (eV)")

    def show_edc(self, on):
        """Right side: True = integrated EDC, False = the image (also: right-click on it)."""
        self.right.setCurrentIndex(1 if on else 0)
        if on:
            self._draw_edc()

    def _right_menu(self, widget, position):
        menu = QMenu(widget)
        edc = self.right.currentIndex() == 1
        action = menu.addAction("Show the image" if edc else "Show the integrated EDC (sum over the angles)")
        if menu.exec_(widget.mapToGlobal(position)) is action:
            self.show_edc(not edc)

    def reader_read(self):
        self.reader.read()

    def _tick(self):
        if self.live.isChecked() and self.isVisible():
            if self._scan_running():
                return
            self.reader.read()

    def _scan_running(self):
        """A scan runs (this program's, or another Data acquisition program's: the scan lock). Live then pauses: the
        scan reads the image itself and the Data viewer shows it; a second reader of the whole image (about 3 MB)
        every second only loads GenAcqTE.vi (stability check, 2026-12-15). Read now still reads."""
        try:
            running = self.manager.is_busy() or self.manager.other_scan() is not None
        except Exception:                               # noqa: BLE001 (the lock file not readable: as no scan)
            running = False
        text = "Live (every %g s)" % float(self.spec.get("image_period_s", 1.0))
        self.live.setText(text + ("  - paused during the scan" if running else ""))
        return running

    def _show_image(self, out):
        try:
            if out.get("error"):
                self.image.clear("Image not read: %s" % out["error"])
                self.image_info.setText(out["error"])
                if self.right.currentIndex() == 1:
                    self._draw_edc()
                return
            from acquisition import livedata
            arr = livedata.as_image(out.get("image"))
            if arr is None:
                self.image.clear("No image from %s / %s" % (self.device, self.spec["image_attribute"]))
                self.image_info.setText("")
                if self.right.currentIndex() == 1:
                    self._draw_edc()
                return
            self.last_image = (arr, out)
            angles = out.get("angles") + [arr.shape[0]] if out.get("angles") else None
            energies = out.get("energies") + [arr.shape[1]] if out.get("energies") else None
            title = "%d slices x %d energy steps   scan %s / %s" % (arr.shape[0], arr.shape[1],
                                                                  out.get("act_scans"), out.get("n_scans"))
            self.image.set_data(arr.T, angles, energies, out.get("angle_label", ""), out.get("energy_label", ""),
                                title)
            self._shown = (energies, title, out.get("energy_label", ""))
            if self.right.currentIndex() == 1:
                self._draw_edc()
            self.image_info.setText("total %.6g counts, max %.6g;  angle %s;  energy %s;  read in %.2f s  (%s)" % (
                float(arr.sum()), float(arr.max()),
                "%.4g .. %.4g" % (angles[0], angles[0] + angles[1] * (angles[2] - 1)) if angles else "index",
                "%.4g .. %.4g eV" % (energies[0], energies[0] + energies[1] * (energies[2] - 1)) if energies
                else "index", out.get("elapsed", 0.0), time.strftime("%H:%M:%S")))
        except RuntimeError:                            # window closed meanwhile
            pass

    # ---- readings file -------------------------------------------------------
    def readings(self):
        """What the page shows now: {section key: [{label, attribute, value | error}]}."""
        out = {"device": self.device, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
               "mode": self.config.get("_mode", {}).get("mode"), "sections": {}}
        for key, caption, attribute, kind, settable in analyser_readout.fields(self.config):
            payload = (self.fields.get(attribute).payload if self.fields.get(attribute) is not None else None) or {}
            value = payload.get("value") if payload.get("ok") else None
            if hasattr(value, "tolist"):
                value = value.tolist()
            row = {"label": caption, "attribute": attribute, "value": value}
            if payload and not payload.get("ok"):
                row["error"] = payload.get("error")
            out["sections"].setdefault(key, []).append(row)
        return out

    def save_readings(self):
        data = self.readings()
        stamp = time.strftime("%Y%m%d_%H%M%S")
        try:
            os.makedirs(READINGS_DIR, exist_ok=True)
            base = os.path.join(READINGS_DIR, "analyser_%s" % stamp)
            with open(base + ".json", "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1, default=str)
            lines = ["GenAcqTE.vi readings %s  (%s, mode %s)" % (data["time"], self.device, data["mode"]), ""]
            for section in self.spec["sections"]:
                lines.append("[%s]" % section["title"])
                for row in data["sections"].get(section["key"], []):
                    lines.append("  %-24s %-14s %s" % (row["label"], row["attribute"],
                                                       row.get("error") and "ERROR " + row["error"]
                                                       or full_text(row["value"])))
                lines.append("")
            if self.last_image is not None:
                from acquisition import livedata
                arr, out = self.last_image
                livedata.np.save(base + "_image.npy", arr)
                lines.append("[Image] %s  shape %s (slices x energy steps), total %.6g, saved as %s" % (
                    self.spec["image_attribute"], list(arr.shape), float(arr.sum()),
                    os.path.basename(base) + "_image.npy"))
            with open(base + ".txt", "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError as exc:
            QMessageBox.warning(self, "Save readings", "Not written: %s" % exc)
            return None
        self.scope.status("Readings saved: %s.txt / .json" % base)
        return base

    def release(self):
        self.timer.stop()
        try:
            self.reader.ready.disconnect(self._show_image)
        except TypeError:
            pass
        self.scope.release()
