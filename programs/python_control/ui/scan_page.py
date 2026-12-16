# -*- coding: utf-8 -*-
"""
Pieces of the Data acquisition program.

RunPanel     the control bar: Start / Pause / Resume / STOP and one line of state. Start first shows
             the settings and asks whether they are complete.
             Data, progress and log are shown by the Data viewer, a separate program (ui/viewer.py)
             that opens with the scan window and closes with it
AnalyserStrip  one read-only line with the analyser state and main settings, and a button to the
             Analyser page (ui/analyser_page.py), where everything of GenAcqTE.vi is shown and set
ScanForm     the parameter form of one scan, built from its schema
             (acquisition/scans.py): a new parameter there appears here
ScanPage     one window, from top to bottom: the control bar; AnalyserStrip; the box "Analyser
             Setting" (what the scan will send, and the test run); the stage as it is now; the
             stage / scan range part of the form
"""
import json
import os

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                             QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from acquisition.engine import ScanError, check_axis_value
from acquisition.scans import ANALYSER
from runtime import programs
from tango_access.gateway import ReadOnlyError
from widgets import style
from widgets.base import Scope
from widgets.controls import AtkButton, StopButton, set_control
from widgets.device_card import label
from widgets.indicators import StateChip, ValueField

TEST_SCAN = "analyser_test"                # acquisition/scans.py, AnalyserTest
GREY, WHITE = "#d1d5db", "#ffffff"         # cell that cannot / can be filled in the chosen mode
TEXT_ATTRIBUTES = ("acquisition", "lensmode", "passenergy")


def analyser_options(ctx):
    """Lists of the drop-downs: {"lens_mode": (values, editable), "pass_energy": (...)}.
    From the analyser itself (LMList, PEList) when it answers; else the fallback lists of
    config/acquisition.json, and the drop-down then also accepts a typed value."""
    cfg = ctx.scans.config.get("analyser", {})
    fallback = cfg.get("choices_fallback", {})
    out = {}
    for key, readback in (("lens_mode", "lens_modes"), ("pass_energy", "pass_energies")):
        values = []
        name = cfg.get("readbacks", {}).get(readback)
        if name and cfg.get("device") and ctx.gateway.backend.name != "simulation":
            try:
                raw = ctx.gateway.read_attribute(cfg["device"], name)["value"]
                if isinstance(raw, (list, tuple)):
                    values = [str(v).strip() for v in raw if str(v).strip()]
            except Exception:
                values = []
        out[key] = (values, False) if values else (list(fallback.get(key, [])), True)
    return out


def open_viewer(parent, ctx, bind=None):
    """Start the Data viewer program, or bring it to the front. bind = (id, title): the scan window that
    owns the viewer (the viewer shows its name and closes when close_viewer(id) is called)."""
    import logging
    from runtime import desktop, single_instance
    text = "%s|%s" % bind if bind else None
    try:
        if single_instance.ask("viewer", "bind:" + text if text else "show", desktop=desktop.of(parent)):
            logging.getLogger("antares.viewer").info("Data viewer already running: message sent (%s)", text)
            return                                      # already running: bound and brought to the front
        logging.getLogger("antares.viewer").info("Data viewer not running: started (%s)", text)
        programs.start("Data_Viewer.pyw", ["--bind=" + text] if text else [],
                       env=desktop.environment(parent))  # opens on the desktop of the scan window
    except OSError as exc:
        QMessageBox.warning(parent, "Data viewer", "Could not start Data_Viewer.pyw:\n%s" % exc)


def close_viewer(ident):
    """The scan window `ident` is closed: its Data viewer closes too (if it is still bound to it)."""
    import logging
    from runtime import single_instance
    try:
        logging.getLogger("antares.viewer").info("scan window %s closed: its Data viewer is told", ident)
        single_instance.ask("viewer", "close:%s" % ident, timeout_ms=200)
    except Exception:
        pass


def data_destination(manager):
    """Lines for the Start confirmation: the setup (test without beam), the acquisition mode, where the data go."""
    if getattr(manager, "no_beam", lambda: False)():
        return ("SETUP: TEST without beam and without ZP / capillary (VS.10 not asked, anti-collision against the "
                "analyser only, no sample point kept).\n" + data_destination_mode(manager))
    if getattr(manager, "no_optic", lambda: False)():
        return ("SETUP: beam without focusing optic, ZP and capillary parked (anti-collision against the analyser "
                "only, no sample point kept).\n" + data_destination_mode(manager))
    return data_destination_mode(manager)


def data_destination_mode(manager):
    mode = manager.mode()
    if mode["storage"] == "local":
        return ("Acquisition mode DIRECT (GenAcqTE.vi through its TCP server, no Tango for the analyser).\n"
                "Data saved on this PC: %s (one full cut per point)" % mode["local_storage"]["folder"])
    text = "Acquisition mode TANGO. "
    from acquisition import ruche_link
    link = ruche_link.current()
    if link.connected:
        return text + "NeXus file (one per scan, written by this program): %s/%s_<YYYY-MM-DD_HH-MM-SS>.nxs%s" % (
            os.path.join(link.root, link.sample).rstrip("/"), link.prefix or link.default_prefix(),
            "" if link.direct else " (written on srv5 first, moved there at the end of the scan)")
    if ruche_link.required(manager.config, manager.gateway.backend.name):
        return text + "The data are NOT connected (Data storage): a real scan is refused."
    from acquisition import nexus_file
    return text + "No data connection here: the NeXus file goes to the local folder %s" % (
        nexus_file.local_folder(manager.config))


def hms(seconds):
    """1 h 05 min, 3 min 20 s, 45 s."""
    seconds = int(round(max(0.0, float(seconds))))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return "%d h %02d min" % (h, m)
    return "%d min %02d s" % (m, s) if m else "%d s" % s


def parameters_file():
    """The parameters last used in every scan window (remembered between sessions)."""
    return os.environ.get("ANTARES_SCAN_PARAMETERS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                           ".antares_scan_parameters.json")


def remembered():
    try:
        with open(parameters_file(), "r", encoding="utf-8") as fh:
            content = json.load(fh)
        return content if isinstance(content, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(scan_id, values):
    """Keep the parameters of a scan window (at Start and when the window closes); errors are ignored."""
    content = remembered()
    content[scan_id] = values
    try:
        path = parameters_file()
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(content, fh, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def previous_scans(scan_id, results_dir=None, limit=40):
    """The saved scans of the same kind as `scan_id` (the same data format: the same form), newest first:
    [{"name": result file, "title": text for the list, "parameters": {...}}]."""
    from acquisition import engine
    folder = results_dir or engine.RESULTS
    try:
        names = sorted((n for n in os.listdir(folder) if n.endswith(".json")), reverse=True)   # YYYYmmdd_HHMMSS_<scan>
    except OSError:
        return []
    out = []
    for name in names:
        try:
            with open(os.path.join(folder, name), "r", encoding="utf-8") as fh:
                content = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(content, dict) or content.get("scan") != scan_id:
            continue
        params = content.get("parameters")
        if not isinstance(params, dict) or not params:
            continue
        when = str(content.get("started") or "")[:19] or name[:15]
        axes = " / ".join(str(params[k]) for k in ("x_axis", "y_axis") if params.get(k) and str(params[k]) != "None")
        analyser = " ".join(str(params[k]) for k in ("lens_mode", "pass_energy") if params.get(k))
        title = "  ".join(t for t in (when, axes, analyser, "(%s)" % content.get("state", "")) if t)
        out.append({"name": name, "title": title, "parameters": params})
        if len(out) >= limit:
            break
    return out


def poll_fast(poller, on, period=0.5):
    """While a scan runs the read-backs of the windows (motors, analyser) are read every `period` s, and at once
    after every point, so that they show the point being measured."""
    if poller is None:
        return
    if on and getattr(poller, "_normal_period", None) is None:
        poller._normal_period = poller.period
        poller.period = min(poller.period, period)
        poller.refresh_now()
    elif not on and getattr(poller, "_normal_period", None) is not None:
        poller.period, poller._normal_period = poller._normal_period, None


def long_scan(manager, seconds):
    """True when a scan of `seconds` (measuring) is longer than position_lock.ask_above_h."""
    from acquisition import position_lock
    return bool(seconds) and seconds > 3600.0 * float(position_lock.config_of(manager.config)["ask_above_h"])


def ask_corrections(parent, manager, seconds):
    from .position_lock_dialog import ask_corrections as ask
    return ask(parent, manager, seconds)


class RunPanel(QFrame):
    """The control bar of a scan (or of the scan list): Start, Pause, Resume, STOP, and one line of
    state. The progress and the log of the scan are shown by the Data viewer, not here."""

    def __init__(self, scan_id, title, ctx, scope, launch, also=(), summary=None, beam_scans=None, viewer=None,
                 estimate=None, items=None):
        """launch(dry_run) starts the scan; it may raise ReadOnlyError or ScanError.
        viewer: (id, title) of the Data viewer bound to this window (default: the scan); the viewer is opened
        when the first data of a scan of this panel arrive (the "data" event), or with the button.
        also: other scan ids shown by this panel (the analyser test run).
        summary(): text of the settings, shown in the confirmation window of Start.
        beam_scans(): the scan ids Start will run (the scan list: its steps), for the VS.10 check."""
        super(RunPanel, self).__init__()
        self.setObjectName("card")
        self.scan_id, self.title, self.ctx, self.manager, self.launch = scan_id, title, ctx, ctx.scans, launch
        self.scan_ids, self.summary = (scan_id,) + tuple(also), summary
        self.beam_scans = beam_scans or (lambda: [scan_id])
        self.viewer_bind = viewer or (scan_id, title)
        self.estimate = estimate                        # estimate() -> text (points, time) of the form, idle
        self.items = items                              # items() -> [{"scan", "parameters"}]: a long scan asks about
        #                                                 the automatic corrections (position_lock)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 8, 14, 6)
        outer.setSpacing(3)
        row = QHBoxLayout()
        outer.addLayout(row)
        row.setSpacing(8)
        row.addWidget(label("Scan", "sectionTitle"))
        self.start = QPushButton("Start")
        self.start.setObjectName("go")
        self.start.setMinimumWidth(96)
        self.start.setToolTip("Shows the settings of the scan and asks for confirmation, then starts.")
        self.pause, self.resume = QPushButton("Pause"), QPushButton("Resume")
        self.stop = QPushButton("STOP")
        self.stop.setObjectName("stop")
        self.stop.setToolTip("Stops the scan loop and asks the analyser to stop. Axes stay where they are.")
        self.start.clicked.connect(lambda: self._launch(False))
        self.pause.clicked.connect(self.manager.pause)
        self.resume.clicked.connect(self.manager.resume)
        self.stop.clicked.connect(self.manager.stop)
        scope.register_control(self.start, "Start: moves axes and drives the analyser")
        for button in (self.start, self.pause, self.resume, self.stop):
            row.addWidget(button)
        from .scan_input_lock import mark_safe          # usable during a scan: STOP, Pause / Resume
        mark_safe(self.stop, self.pause, self.resume)
        self.state = label("idle", "cardTitle")
        self.state.setWordWrap(True)
        self.state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.state, 1)
        self.row = row
        self.viewer = QPushButton("Data viewer")
        self.viewer.setToolTip("Brings the Data viewer of this window to the front (data, progress and log of "
                               "the scan). It is a separate program with its own memory.")
        self.viewer.clicked.connect(lambda: open_viewer(self, ctx, self.viewer_bind))
        row.addWidget(self.viewer)
        mark_safe(self.viewer)                          # it only shows something
        # second line: before the start the number of points and the time; during the scan the point being
        # measured (positions read back after the move), the time left and any wait (motor DISABLE)
        self.point_line = label("", "muted")
        self.point_line.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.point_line.setWordWrap(True)
        outer.addWidget(self.point_line)
        self._last_point, self._refreshed = None, 0.0
        from PyQt5.QtCore import QTimer
        self._estimate_timer = QTimer(self)
        self._estimate_timer.timeout.connect(self._show_estimate)
        self._estimate_timer.start(1500)
        ctx.bridge.event.connect(self._on_event)
        self.show_status(self.manager.status())

    def add(self, widget):
        """One more widget in the bar, after STOP and before the state line (e.g. the output name)."""
        self.row.insertWidget(self.row.indexOf(self.state), widget)

    def _launch(self, dry_run):
        if not dry_run:
            real = self.ctx.gateway.backend.name != "simulation"
            try:
                settings = self.summary() if self.summary is not None else ""
            except Exception as exc:
                settings = "(the settings could not be listed: %s)" % exc
            box = QMessageBox(QMessageBox.Question, "Start %s" % self.title,
                              "Are all the settings complete?\n\nStart %s%s.\nThis moves axes and drives the "
                              "analyser." % (self.title, " on the REAL beamline" if real else " (simulated)"),
                              QMessageBox.Yes | QMessageBox.No, self)
            box.setInformativeText(settings)
            box.setDefaultButton(QMessageBox.No)
            box.button(QMessageBox.Yes).setText("Settings complete: start")
            box.button(QMessageBox.No).setText("Go back")
            if box.exec_() != QMessageBox.Yes:
                return
            if not self.check_beam_shutter():
                return
            if not self.check_long_scan():
                return
        try:
            self.launch(dry_run)
        except ReadOnlyError as exc:
            QMessageBox.information(self, "Read-only mode", str(exc))
        except ScanError as exc:
            QMessageBox.warning(self, "Not started", str(exc))

    def check_long_scan(self):
        """A scan measuring the beam for longer than position_lock.ask_above_h (4 h): asks whether to use the
        automatic corrections (M1A, drift), unless both are already on. True: go on."""
        if self.items is None:
            return True
        try:
            items = self.items()
            if not self.manager.beam_needed([i.get("scan") for i in items]):
                return True
            from acquisition import position_lock
            seconds = position_lock.expected_seconds(self.manager, items)
        except Exception:                               # noqa: BLE001 (a check that fails never blocks)
            return True
        if not long_scan(self.manager, seconds) or (self.manager.m1a_lock and self.manager.drift_lock):
            return True
        return ask_corrections(self, self.manager, seconds)

    def check_beam_shutter(self):
        """Analyser / MCP scans: VS.10 (CX0) must be open. Closed: open it, start anyway, or cancel. True: go on."""
        try:
            if not self.manager.beam_needed(self.beam_scans()):
                return True
            shutter = self.manager.beam_shutter()
        except Exception:                               # noqa: BLE001 (a check that fails never blocks)
            return True
        if shutter["open"]:
            return True
        box = QMessageBox(QMessageBox.Warning, "Beam shutter %s" % shutter["label"],
                          "%s is %s: the beam does not reach the sample / the MCP.\n\nOpen it before the scan?"
                          % (shutter["label"], shutter["state"]), QMessageBox.NoButton, self)
        opened = box.addButton("Open %s, then start" % shutter["label"], QMessageBox.YesRole)
        anyway = box.addButton("Start with it closed", QMessageBox.NoRole)
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec_()
        if box.clickedButton() is anyway:
            return True
        if box.clickedButton() is not opened:
            return False
        try:
            self.manager.open_beam_shutter()
        except (ReadOnlyError, ScanError) as exc:
            QMessageBox.warning(self, "Beam shutter %s" % shutter["label"], "Not opened: %s\n\nThe scan was NOT "
                                "started." % exc)
            return False
        except Exception as exc:                        # noqa: BLE001 (Tango error)
            QMessageBox.warning(self, "Beam shutter %s" % shutter["label"], "Not opened: %s\n\nThe scan was NOT "
                                "started." % str(exc).strip().splitlines()[0])
            return False
        return True

    def _on_event(self, event, payload):
        try:
            if event == "data" and payload.get("scan") in self.scan_ids and getattr(self.ctx, "bind_viewer", True):
                open_viewer(self, self.ctx, self.viewer_bind)   # the scan has data now: they are shown there
            if event == "point":                        # the points are drawn by the Data viewer program; here
                self._last_point = payload              # only where the scan is
                self._refresh_readbacks()
            else:
                self.show_status(payload)
        except RuntimeError:                           # page deleted
            pass

    def _refresh_readbacks(self):
        """The motor and analyser read-backs of the windows are read again now (at most ~3 times a second)."""
        import time
        poller = getattr(self.ctx, "poller", None)
        if poller is not None and time.time() - self._refreshed > 0.3:
            self._refreshed = time.time()
            poller.refresh_now()

    @staticmethod
    def point_text(record):
        """Where the point is: the scanned values, with the positions read back after the move."""
        if not record:
            return ""
        parts = []
        for key in ("x", "y"):
            value = record.get(key)
            if value is None:
                continue
            name = record.get(key + "_label") or key.upper()
            text = "%s %.6g" % (name, value) if isinstance(value, (int, float)) else "%s %s" % (name, value)
            read = record.get(key + "_read")
            if isinstance(read, (int, float)):
                text += " (read %.6g)" % read
            parts.append(text)
        if record.get("position") is not None:
            parts.insert(0, "sample position %s" % record["position"])
        if record.get("region") is not None:
            parts.insert(0, "region %s" % record["region"])
        return ",  ".join(parts)

    def _show_estimate(self):
        if not self.isVisible():
            return
        status = self.manager.status()
        if status["state"] in ("running", "paused", "stopping"):
            return
        if self.estimate is None:
            return
        try:
            text = self.estimate()
        except Exception as exc:                        # noqa: BLE001 (an incomplete form)
            text = "Check the parameters: %s" % str(exc).splitlines()[0]
        if self.point_line.text() != text:
            self.point_line.setText(text)

    def show_status(self, status):
        mine = status["scan"] in self.scan_ids
        busy = status["state"] in ("running", "paused", "stopping")
        self.start.setEnabled(not busy and not self.ctx.gateway.read_only)
        self.pause.setEnabled(busy and mine and status["state"] == "running")
        self.resume.setEnabled(busy and mine and status["state"] == "paused")
        self.stop.setEnabled(busy)
        poll_fast(getattr(self.ctx, "poller", None), busy)
        if not mine:
            self.state.setText("idle" if not busy else "another scan is running (%s)" % status["scan"])
            return
        text = status["state"].upper() + ("  (dry run)" if status["dry_run"] else "")
        if status["scan"] == TEST_SCAN and status["scan"] != self.scan_id:
            text += "  analyser test run, nothing saved"
        if status.get("queue") and status["queue"]["index"]:
            text += "    step %d of %d: %s" % (status["queue"]["index"], status["queue"]["count"],
                                               status["queue"]["title"])
        if busy:
            if not status["done"]:
                self._last_point = None
            text += "    %d of %d points" % (status["done"], max(1, status["total"]))
            if status.get("eta_s") is not None and status["state"] == "running":
                text += "    about %s left (ends ~%s)" % (hms(status["eta_s"]), status.get("ends_at") or "?")
            line = "Now: %s" % (self.point_text(self._last_point) or "moving to the first point")
            if status.get("waiting"):
                line = "WAITING: %s.   %s" % (status["waiting"], line)
            self.point_line.setText(line)
        elif status["message"]:
            text += "    " + status["message"].splitlines()[0]
        self.state.setText(text)
        self.state.setToolTip(status["message"])

    def release(self):
        try:
            self.ctx.bridge.event.disconnect(self._on_event)
        except TypeError:
            pass


def settings_text(schema, values, limit=1600, names=None):
    """The settings of a scan form as text, for the confirmation window of Start."""
    lines = []
    for table in schema["tables"]:
        rows = values.get(table["key"]) or []
        lines.append("%s:" % table["label"].split(".")[0].split("(")[0].strip())
        shown = 0
        for number, row in enumerate(rows, 1):
            if "enabled" in row and not row["enabled"]:
                continue
            mode = str(row.get("mode") or "").lower()
            parts = []
            for column in table["columns"]:
                value = row.get(column["key"])
                if column["key"] == "enabled" or value in (None, ""):
                    continue
                if column.get("modes") and mode and mode not in column["modes"]:
                    continue                            # a cell the mode does not use
                if column["type"] == "bool":
                    value = "yes" if value is True or str(value).lower() in ("1", "true", "yes") else "no"
                parts.append("%s %s" % (column["label"], value))
            lines.append("   %d:  %s" % (number, ",  ".join(parts) or "(empty: nothing moves)"))
            shown += 1
        if not shown:
            lines.append("   (no row switched on)")
    names, units = names or {}, schema.get("units") or {}
    group = None
    for field in schema["fields"]:
        value = values.get(field["key"])
        if field.get("axis"):
            if field["part"] != "from":                 # one line per motor: from, to, step together
                continue
            axis = field["axis"]
            if axis in names and names[axis] is None:
                continue
            motor = names.get(axis) or field["label"].rsplit(" ", 1)[0]
            line = "%s (%s): from %s to %s, step %s %s" % (
                motor, "X, slow axis" if axis == "x" else "Y, fast axis", values.get("%s_from" % axis),
                values.get("%s_to" % axis), values.get("%s_step" % axis), units.get(motor, ""))
        elif value in (None, ""):
            continue
        else:
            text = field["label"] if len(field["label"]) <= 40 else field["label"].split("(")[0].strip()
            line = "%s: %s" % (text, "yes" if value is True else ("no" if value is False else value))
        if field.get("group") != group:
            group = field.get("group")
            lines.append("%s:" % (group or "Parameters"))
        lines.append("   " + line.rstrip())
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n..."


class FitTable(QTableWidget):
    """A table exactly as high as its rows (no empty white area under a single row), up to VISIBLE_ROWS rows;
    more rows scroll. The horizontal scroll bar, when the columns are wider than the window, is counted in."""
    VISIBLE_ROWS = 6

    def fit(self):
        rows = max(1, min(self.rowCount(), self.VISIBLE_ROWS))
        height = self.horizontalHeader().sizeHint().height() + rows * self.verticalHeader().defaultSectionSize()
        if self.horizontalHeader().length() > self.viewport().width() > 0:
            height += self.horizontalScrollBar().sizeHint().height()
        height += 2 * self.frameWidth() + 2
        if height != self.height() or self.minimumHeight() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super(FitTable, self).resizeEvent(event)
        self.fit()

    def sizeHint(self):
        """As wide as all its columns: the window opens wide enough to show them without scrolling."""
        hint = super(FitTable, self).sizeHint()
        need = self.horizontalHeader().length() + self.verticalHeader().width() + 2 * self.frameWidth() + 4
        return QSize(max(hint.width(), need), hint.height())


class ScanForm(QWidget):
    """The parameters of one scan. Groups: the fields and tables that share a "group" are in one box.
    options: lists of the "option" drop-downs (analyser_options). detached: groups whose box is built
    but not placed here (self.boxes[name]): the page places them itself."""

    def __init__(self, schema, options=None, detached=()):
        super(ScanForm, self).__init__()
        self.schema, self.options = schema, options or {}
        self.inputs, self.tables = {}, {}
        self.axis_rows = {}                             # "x" / "y" -> the line of that scanned motor
        self.axis_changed = None                        # axis_changed(axis, motor): the motor of a line changed
        self.centre_requested = None                    # centre_requested(axis): button "Around now"
        self._shown_names = {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        boxes, forms = {}, {}
        self.grids = forms                              # group -> the grid of its plain fields

        def box_of(name):
            if name not in boxes:
                boxes[name] = QGroupBox(name)
                QVBoxLayout(boxes[name])
            return boxes[name]

        order = []
        for item in schema["fields"] + schema["tables"]:
            name = item.get("group") or "Parameters"
            if name not in order:
                order.append(name)
        for table in schema["tables"]:                  # tables first inside their box
            box = box_of(table.get("group") or "Parameters")
            caption = label(table["label"], "muted")
            caption.setWordWrap(True)                   # a long text must not make the window wide
            box.layout().addWidget(caption)
            widget = FitTable(0, len(table["columns"]))
            widget.setHorizontalHeaderLabels([c["label"] for c in table["columns"]])
            few = len(table["columns"]) <= 7                # e.g. the sample positions: the columns fill the width
            widget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch if few
                                                           else QHeaderView.ResizeToContents)
            if few and table["columns"][0]["type"] == "bool":
                widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            widget.horizontalHeader().setMinimumSectionSize(66)
            widget.verticalHeader().setDefaultSectionSize(26)
            widget.verticalHeader().setMinimumWidth(26)                 # row numbers 1, 2, 3...
            self.tables[table["key"]] = (table, widget)
            for row in table.get("default_rows", [{}]):
                self.add_row(table["key"], row)
            buttons = QHBoxLayout()
            add, remove = QPushButton("Add row"), QPushButton("Remove last row")
            add.clicked.connect(lambda _=False, k=table["key"]: self.add_row(k, {}))
            remove.clicked.connect(lambda _=False, k=table["key"]: self.remove_last_row(k))
            buttons.addWidget(add)
            buttons.addWidget(remove)
            buttons.addStretch(1)
            self.table_buttons = getattr(self, "table_buttons", {})
            self.table_buttons[table["key"]] = buttons
            box.layout().addWidget(widget)
            box.layout().addLayout(buttons)
        for field in schema["fields"]:
            name = field.get("group") or "Parameters"
            box = box_of(name)
            if name not in forms:
                forms[name] = QGridLayout()
                forms[name].setHorizontalSpacing(10)
                box.layout().addLayout(forms[name])
            if field["type"] == "bool":
                widget = QCheckBox()
                widget.setChecked(bool(field.get("default")))
            elif field["type"] == "choice":
                widget = QComboBox()
                widget.addItems(field["choices"])
                widget.setCurrentText(str(field.get("default")))
                if field.get("sets"):
                    widget.currentTextChanged.connect(lambda text, f=field: self._apply_sets(f, text))
            elif field["type"] == "option":
                widget = self._combo(field, field.get("default"))
                widget.setMinimumWidth(120)
            else:
                widget = QLineEdit("" if field.get("default") is None else str(field["default"]))
                widget.setMaximumWidth(150)
            self.inputs[field["key"]] = (field, widget)
            if field.get("axis"):                       # from / to / step of a scanned motor: one line per motor
                if field["axis"] not in self.axis_rows:
                    self.axis_rows[field["axis"]] = self._axis_row(box, field["axis"])
                self.axis_rows[field["axis"]]["edits"].append((field, widget))
                self.axis_rows[field["axis"]]["line"].insertWidget(
                    self.axis_rows[field["axis"]]["line"].count() - 1, label(field["part"], "muted"))
                self.axis_rows[field["axis"]]["line"].insertWidget(
                    self.axis_rows[field["axis"]]["line"].count() - 1, widget)
                widget.setMaximumWidth(110)
                continue
            grid = forms[name]
            wide = len(field["label"]) > 30 or field["type"] == "bool"
            cell = getattr(grid, "_cells", 0)
            if (wide or field.get("new_row")) and cell % 3:     # new_row: the field starts a row (PI X / PI Y fixed)
                cell += 3 - cell % 3
            row, col = cell // 3, (cell % 3) * 2
            caption = QLabel(field["label"])
            if field.get("help"):                       # the help of a field: its tooltip (owner 2026-12-14: no long texts)
                caption.setToolTip(field["help"])
                if not widget.toolTip():
                    widget.setToolTip(field["help"])
            grid.addWidget(caption, row, col, 1, 1)
            if wide:
                holder = QHBoxLayout()
                holder.addWidget(widget)
                holder.addStretch(1)
                grid.addLayout(holder, row, col + 1, 1, 5)
                cell += 3
            else:
                grid.addWidget(widget, row, col + 1)
                cell += 1
            grid._cells = cell
            grid.setColumnStretch(5, 1)
        self.refresh_row_choices()
        for row in self.axis_rows.values():             # the unit and the limits after the three numbers
            row["line"].insertWidget(row["line"].count() - 1, row["unit"])
            row["line"].insertWidget(row["line"].count() - 1, row["centre"])
        for spec in (schema.get("axis_names") or {}).values():   # the lines are named after the chosen motors
            if spec.get("field") in self.inputs and isinstance(self.inputs[spec["field"]][1], QComboBox):
                self.inputs[spec["field"]][1].currentTextChanged.connect(lambda _t: self.refresh_axis_names())
        self.refresh_axis_names()
        self.boxes = boxes
        with_table = {t.get("group") or "Parameters" for t in schema["tables"]}
        pair = None                                     # two boxes of plain fields side by side (less height)
        for name in order:
            if name in detached:
                continue
            if name in with_table:
                column.addWidget(boxes[name])
                pair = None
            elif pair is None:
                pair = QHBoxLayout()
                pair.setSpacing(6)
                pair.addWidget(boxes[name], 1, Qt.AlignTop)
                column.addLayout(pair)
            else:
                pair.addWidget(boxes[name], 1, Qt.AlignTop)
                pair = None
        files = QHBoxLayout()
        save, load = QPushButton("Save parameters..."), QPushButton("Load parameters...")
        save.clicked.connect(self._save)
        load.clicked.connect(self._load)
        files.addWidget(save)
        files.addWidget(load)
        files.addStretch(1)
        column.addLayout(files)
        column.addStretch(1)

    # ---- the lines of the scanned motors ------------------------------------
    def _axis_row(self, box, axis):
        line = QHBoxLayout()
        line.setSpacing(6)
        title = QLabel()
        title.setObjectName("rowName")
        title.setMinimumWidth(230)
        line.addWidget(title)
        centre = QPushButton("Around now")
        centre.setToolTip("From / to around the position of this motor read now (the same width; the window does "
                          "this itself when it opens and when the motor of this line changes)")
        centre.clicked.connect(lambda _=False, a=axis: self.centre_requested and self.centre_requested(a))
        centre.setVisible(False)                        # shown when the page can read the positions
        line.addStretch(1)
        box.layout().addLayout(line)
        return {"line": line, "title": title, "edits": [], "unit": label("", "muted"), "centre": centre}

    def axis_names(self):
        """{"x": motor, "y": motor or None}: the motors the form scans now (schema "axis_names")."""
        out = {}
        for axis, spec in (self.schema.get("axis_names") or {}).items():
            entry = self.inputs.get(spec.get("field"))
            if entry is None:
                continue
            value = entry[1].currentText().strip()
            name = value if spec.get("map") is None else spec["map"].get(value, value)
            out[axis] = None if not name or name.lower() == "none" else name
        return out

    def refresh_axis_names(self):
        names, units = self.axis_names(), self.schema.get("units") or {}
        roles = {"x": "slow axis, outer loop", "y": "fast axis, inner loop"}
        for axis, row in self.axis_rows.items():
            name = names.get(axis, row["edits"][0][0]["label"].rsplit(" ", 1)[0] if row["edits"] else axis)
            if axis in names and names[axis] is None:
                row["title"].setText("%s: none (1D scan)" % axis.upper())
            else:
                row["title"].setText("%s   (%s)" % (name, roles.get(axis, axis)))
            for _field, widget in row["edits"]:
                widget.setEnabled(not (axis in names and names[axis] is None))
            unit = units.get(name, "") if name else ""
            row["unit"].setText(unit)
            motor = names.get(axis)
            if axis in self._shown_names and self._shown_names[axis] != motor and self.axis_changed is not None:
                self.axis_changed(axis, motor)
            self._shown_names[axis] = motor

    def _apply_sets(self, field, text):
        for key, value in (field["sets"].get(text) or {}).items():
            if key not in self.inputs or value is None:
                continue
            widget = self.inputs[key][1]
            if isinstance(widget, QComboBox):
                widget.setCurrentText(str(value))
            else:                                       # e.g. the SPEM ranges follow the image type
                widget.setText("%g" % value if isinstance(value, (int, float)) else str(value))
        self.refresh_axis_names()

    # ---- drop-downs ("option") ------------------------------------------
    def _combo(self, spec, value):
        """Drop-down of a field or of a table cell. spec["choices"]: fixed list; spec["options"]: a list of
        self.options (from the analyser)."""
        combo = QComboBox()
        if spec.get("choices"):
            items, editable = list(spec["choices"]), False
        else:
            items, editable = self.options.get(spec.get("options"), ([], True))
        combo.addItems(list(items))
        combo.setEditable(bool(editable))
        self._select(combo, value)
        return combo

    @staticmethod
    def _select(combo, value):
        text = "" if value is None else str(value).strip()
        if not text:
            return
        for index in range(combo.count()):
            if combo.itemText(index).lower() == text.lower():
                combo.setCurrentIndex(index)
                return
        combo.addItem(text)                                 # a saved value the list does not offer: kept, visible
        combo.setCurrentIndex(combo.count() - 1)

    def _row_of(self, key, cell_widget):
        widget = self.tables[key][1]
        for row in range(widget.rowCount()):
            for col in range(widget.columnCount()):
                if widget.cellWidget(row, col) is cell_widget:
                    return row
        return -1

    def _shade_row(self, key, row):
        """Grey and lock the cells that the acquisition mode of this row does not use."""
        table, widget = self.tables[key]
        columns = [c["key"] for c in table["columns"]]
        if "mode" not in columns or row < 0:
            return
        combo = widget.cellWidget(row, columns.index("mode"))
        mode = combo.currentText().strip().lower() if combo is not None else ""
        for col, column in enumerate(table["columns"]):
            item = widget.item(row, col)
            if not column.get("modes") or item is None:
                continue
            usable = mode in column["modes"]
            item.setFlags((Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable) if usable
                          else Qt.ItemIsSelectable)
            item.setBackground(QColor(WHITE if usable else GREY))
            item.setToolTip("" if usable else "Not used in %s mode" % (combo.currentText() if combo else "this"))

    # ---- a column whose choices are the rows of another table (Map/Cut: the sample position of a region) ------
    def remove_last_row(self, key):
        widget = self.tables[key][1]
        if widget.rowCount():
            widget.removeRow(widget.rowCount() - 1)
        self.refresh_row_choices()
        widget.fit()

    def refresh_row_choices(self):
        """Columns with "choices_from_rows": <table>: All + the row numbers that exist in that table now. A value
        that no longer exists (a row removed) is kept and shown, so that Start names it instead of hiding it."""
        for key, (table, widget) in self.tables.items():
            for col, column in enumerate(table["columns"]):
                source = column.get("choices_from_rows")
                if not source:
                    continue
                count = self.tables[source][1].rowCount() if source in self.tables else 0
                choices = ["All"] + [str(i) for i in range(1, count + 1)]
                for row in range(widget.rowCount()):
                    combo = widget.cellWidget(row, col)
                    if combo is None:
                        continue
                    current = combo.currentText()
                    if [combo.itemText(i) for i in range(combo.count())] == choices:
                        continue
                    combo.blockSignals(True)
                    combo.clear()
                    combo.addItems(choices)
                    combo.blockSignals(False)
                    self._select(combo, current or "All")

    def current_row(self, key):
        """(row number from 1, values of that row) of the selected row of a table; the first row if none
        is selected; (0, None) for an empty table."""
        widget = self.tables[key][1]
        if widget.rowCount() == 0:
            return 0, None
        row = widget.currentRow() if 0 <= widget.currentRow() < widget.rowCount() else 0
        return row + 1, self.values()[key][row]

    def add_row(self, key, values):
        table, widget = self.tables[key]
        if widget.rowCount() >= table.get("max_rows", 100):
            return False
        row = widget.rowCount()
        widget.insertRow(row)
        for col, column in enumerate(table["columns"]):
            value = values.get(column["key"], column.get("default"))
            if column["type"] == "option":
                if column["key"] == "mode" and "mode" not in values and "swept" in values:   # files saved before
                    value = "Swept" if values["swept"] in (True, "true", "True", 1) else "Fixed"
                combo = self._combo(column, value)
                widget.setCellWidget(row, col, combo)
                if column["key"] == "mode":
                    combo.currentTextChanged.connect(
                        lambda _text, k=key, c=combo: self._shade_row(k, self._row_of(k, c)))
                continue
            item = QTableWidgetItem()
            if column["type"] == "bool":
                item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                item.setCheckState(Qt.Checked if value else Qt.Unchecked)
            else:
                item.setText("" if value is None else str(value))
            widget.setItem(row, col, item)
        self._shade_row(key, row)
        self.refresh_row_choices()
        widget.fit()
        return True

    def values(self):
        out = {}
        for key, (field, widget) in self.inputs.items():
            if field["type"] == "bool":
                out[key] = widget.isChecked()
            elif field["type"] in ("choice", "option"):
                out[key] = widget.currentText().strip()
            else:
                out[key] = widget.text().strip()
        for key, (table, widget) in self.tables.items():
            rows = []
            for row in range(widget.rowCount()):
                record = {}
                for col, column in enumerate(table["columns"]):
                    if column["type"] == "option":
                        record[column["key"]] = widget.cellWidget(row, col).currentText().strip()
                        continue
                    item = widget.item(row, col)
                    record[column["key"]] = (item.checkState() == Qt.Checked) if column["type"] == "bool" \
                        else item.text().strip()
                rows.append(record)
            out[key] = rows
        return out

    def set_values(self, values):
        for key, (field, widget) in self.inputs.items():
            if key not in values:
                continue
            if field["type"] == "bool":
                widget.setChecked(bool(values[key]))
            elif field["type"] == "choice":
                widget.blockSignals(True)
                widget.setCurrentText(str(values[key]))
                widget.blockSignals(False)
            elif field["type"] == "option":
                self._select(widget, values[key])
            else:
                widget.setText("" if values[key] is None else str(values[key]))
        sources = {c.get("choices_from_rows") for t, _w in self.tables.values() for c in t["columns"]}
        for key in sorted(self.tables, key=lambda k: k not in sources):   # the referenced tables first
            table, widget = self.tables[key]
            if key in values:
                widget.setRowCount(0)
                for row in values[key]:
                    self.add_row(key, row)
                widget.fit()
        self.refresh_row_choices()
        self.refresh_axis_names()

    def set_cell(self, key, row, column_key, value):
        """One cell of a table (drop-down or text); nothing if the row or the column does not exist."""
        table, widget = self.tables[key]
        columns = [c["key"] for c in table["columns"]]
        if column_key not in columns or not 0 <= row < widget.rowCount():
            return
        col = columns.index(column_key)
        combo = widget.cellWidget(row, col)
        if combo is not None:
            self._select(combo, value)
        elif widget.item(row, col) is not None:
            widget.item(row, col).setText(str(value))

    def apply_last_scan(self, parameters):
        """The settings of an earlier scan into this form (nothing is sent anywhere): the analyser settings and every
        field of the same name; the from / to / step of an axis only when that axis is the motor this form scans now.
        Returns (keys filled, axis lines left alone)."""
        specs = self.schema.get("axis_names") or {}
        now = self.axis_names()
        taken, left, skipped_axes = {}, [], set()
        for axis, spec in specs.items():
            before = parameters.get(spec.get("field"))
            if before is None:
                continue
            before = before if spec.get("map") is None else spec["map"].get(before, before)
            if (before or "").strip().lower() != (now.get(axis) or "").strip().lower():
                left.append("%s (%s was %s)" % (now.get(axis) or axis.upper(), axis.upper(), before))
                skipped_axes.add(axis)
        for key, value in parameters.items():
            if key.startswith("_") or key not in self.inputs and key not in self.tables:
                continue
            if key in self.inputs and key[:2] in ("x_", "y_") and key[0] in skipped_axes:
                continue                                # another motor: its range is not this one's
            if key in [s_.get("field") for s_ in specs.values()] and skipped_axes:
                continue                                # keep the motors of this form
            taken[key] = value
        self.set_values(taken)
        return sorted(taken), left

    def set_field(self, key, value):
        if key in self.inputs:
            self.inputs[key][1].setText(str(value))

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save parameters", "%s.json" % self.schema["id"], "JSON (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"scan": self.schema["id"], "parameters": self.values()}, fh, indent=1)

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load parameters", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            self.set_values(content.get("parameters", content))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Load parameters", "Cannot read this file:\n%s" % exc)


class Monitor(QFrame):
    """Live read-backs of a scan window, compact: name | state | read value unit | [new value + Go] | [ATK].
    rows: [(name, device, attribute, editable)], or a text for a heading. columns: how many of these
    blocks side by side (the rows fill one column after the other)."""

    def __init__(self, title, rows, scope, stop=None, columns=1):
        super(Monitor, self).__init__()
        self.setObjectName("card")
        self.fields = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 5, 12, 6)
        outer.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(title, "cardTitle"))
        head.addStretch(1)
        self.head = head
        if stop:
            head.addWidget(StopButton(stop, [], scope))
        outer.addLayout(head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(2)
        items = [r for r in rows]
        columns = max(1, min(columns, len(items)))
        per_column = -(-len(items) // columns)
        for index, row in enumerate(items):
            line, base = index % per_column, 7 * (index // per_column)
            if isinstance(row, str):
                grid.addWidget(label(row, "badge"), line, base, 1, 6)
                continue
            name, device, attribute, editable = row
            caption = label(name, "rowName", "%s / %s" % (device, attribute))
            caption.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(caption, line, base)
            chip = StateChip(device, scope)
            chip.setMinimumWidth(58)
            chip.setMaximumWidth(84)
            grid.addWidget(chip, line, base + 1)
            unit = label("", "muted")
            unit.setMinimumWidth(22)
            field = ValueField(device, attribute, scope, "number", unit)
            field.setMinimumWidth(84)
            field.setMaximumWidth(120)
            self.fields[name] = field
            grid.addWidget(field, line, base + 2)
            grid.addWidget(unit, line, base + 3)
            if editable:
                grid.addWidget(set_control(field, scope), line, base + 4)
                grid.addWidget(AtkButton(device, scope), line, base + 5)
            grid.setColumnMinimumWidth(base + 6, 10)        # gap between two blocks
        grid.setColumnStretch(7 * columns, 1)               # the blocks stay together on the left
        outer.addLayout(grid)
        self.outer = outer

    def value(self, name):
        payload = self.fields[name].payload or {}
        value = payload.get("value") if payload.get("ok") else None
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class AnalyserStrip(QFrame):
    """One line at the top of every analyser scan window: the analyser state and its main settings, read
    only (analyser.status_row of config/acquisition.json), and a button to the Analyser page, where
    everything of GenAcqTE.vi is shown and set (ui/analyser_page.py). Nothing can be changed here."""

    def __init__(self, config, scope, open_page=None):
        super(AnalyserStrip, self).__init__()
        self.setObjectName("card")
        cfg = config.get("analyser", {})
        device = cfg.get("device", "")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 5, 12, 6)
        outer.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(label("Analyser now", "cardTitle", device))
        chip = StateChip(device, scope)
        chip.setMinimumWidth(90)
        head.addWidget(chip)
        chip.setToolTip("Read only here; settings, detector, deflectors and the E vs K image: Analyser page")
        head.addStretch(1)
        self.open_button = QPushButton("Open the Analyser page")
        self.open_button.setToolTip("GenAcqTE.vi as on its front panel: every value, Set, Start / Stop, image")
        self.open_button.setEnabled(open_page is not None)
        if open_page is not None:
            self.open_button.clicked.connect(open_page)
        head.addWidget(self.open_button)
        from .scan_input_lock import mark_safe
        mark_safe(self.open_button)                     # opens the page only (its inputs are locked there)
        outer.addLayout(head)
        entries = list(cfg.get("status_row", {}).items())
        if entries:
            now = QGridLayout()
            now.setHorizontalSpacing(6)
            now.setVerticalSpacing(2)
            per_line = -(-len(entries) // 2) if len(entries) > 5 else len(entries)
            for index, (caption, attribute) in enumerate(entries):
                line, col = index // per_line, 2 * (index % per_line)
                name = label(caption, "rowName", "%s / %s" % (device, attribute))
                name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                now.addWidget(name, line, col)
                kind = "string" if attribute.lower() in TEXT_ATTRIBUTES else "number"
                now.addWidget(ValueField(device, attribute, scope, kind), line, col + 1)
            now.setColumnStretch(2 * per_line, 1)
            outer.addLayout(now)


class ScanPage(QWidget):
    def print_extra(self):
        """Printed with the picture (widgets/printing.py): the parameters of the form as typed (its tables are
        printed as tables, its log as the log)."""
        rows = []
        for key, (field, widget) in self.form.inputs.items():
            if field["type"] == "bool":
                value = "yes" if widget.isChecked() else "no"
            elif field["type"] in ("choice", "option"):
                value = widget.currentText().strip()
            else:
                value = widget.text().strip()
            rows.append([field.get("group") or "", field.get("label") or key, value])
        return [{"title": "Parameters: %s" % self.schema.get("title", ""), "columns": ["Group", "Parameter", "Value"],
                 "rows": rows, "colours": {}}] if rows else []

    def __init__(self, schema, ctx, navigator, on_add=None, open_analyser=None):
        """on_add(scan id, values): called by the button "Add to the scan sequence".
        open_analyser(): opens the Analyser page (button of the analyser line)."""
        super(ScanPage, self).__init__()
        self.setObjectName("page")
        self.schema, self.ctx, self.manager = schema, ctx, ctx.scans
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        body = QVBoxLayout(self)
        body.setContentsMargins(10, 6, 10, 8)
        body.setSpacing(5)
        # what the scan does is in the user guide (README, Data acquisition): the tooltip of the note, not a text
        note = QLabel("Not yet run on the beamline: check the settings before the start.")
        note.setToolTip("%s\n\nRebuilt from the COOX screen %s as a Python step scan (order of the Passerelle "
                        "sequence where it was available)." % (schema["description"], schema["coox_screen"]))
        note.setObjectName("note")
        note.setWordWrap(True)
        body.addWidget(note)
        analyser = bool(schema.get("uses_analyser"))
        self.form = ScanForm(schema, analyser_options(ctx) if analyser else None, detached=(ANALYSER,))
        if schema["id"] == "focus":
            self._piezo_button()
        self.run = RunPanel(schema["id"], schema["title"], ctx, self.scope, self._start,
                            also=(TEST_SCAN,) if analyser else (), summary=self._summary, estimate=self.estimate,
                            items=lambda: [{"scan": schema["id"], "parameters": self.form.values()}])
        # 0. Start / Pause / Resume / STOP, above everything. On the same line, read only, the name the
        #    NeXus file gets from the data connection (Data storage): folder, prefix + start time of the scan.
        mode = self.manager.mode()
        if mode["storage"] == "local":                  # direct mode: no RecordingManager, files on this PC
            folder = mode["local_storage"]["folder"]
            self.run.add(label("Data on this PC", "rowName", "acquisition_mode = direct: every cut is written in "
                               "full to %s\\<date>\\<scan>_<time>\\ (config/acquisition.json, local_storage)"
                               % folder))
            self.run.add(label(folder, "muted", folder))
        else:
            self.run.add(label("NeXus file", "rowName", "Set in 'Data storage' (the data connection): the folder in "
                               "the project on Ruche and the prefix; the name ends with the start time of the scan."))
            self.nexus_name = label("", "muted")
            self.nexus_name.setMinimumWidth(210)
            self.run.add(self.nexus_name)
            from PyQt5.QtCore import QTimer
            self._nexus_timer = QTimer(self)
            self._nexus_timer.timeout.connect(self._show_nexus_name)
            self._nexus_timer.start(2000)
            self._show_nexus_name()
        body.addWidget(self.run)
        budget = self._budget_row()                     # the time budget (Map/Cut, the PI SPEM)
        if budget is not None:
            body.addWidget(budget)
        # 1. the analyser as it is now (the same panel in every analyser scan window)
        self.analyser_panel = None
        if analyser:
            self.analyser_panel = AnalyserStrip(self.manager.config, self.scope, open_analyser)
            body.addWidget(self.analyser_panel)
        # 2. what the scan will send to the analyser (filled by the user), and the test run
        if ANALYSER in self.form.boxes:
            body.addWidget(self._analyser_box(self.form.boxes[ANALYSER]))
        # 2b. the settings of the scan made before (analyser, ranges): into the form only
        body.addLayout(self._last_scan_row())
        # 3. the stage as it is now, then the stage / range part of the form
        left = QVBoxLayout()
        self.monitors = []
        for monitor in self._monitors():
            self.monitors.append(monitor)
            left.addWidget(monitor)
        left.addWidget(self.form, 1)
        if on_add is not None and schema.get("in_queue"):
            add = QPushButton("Add these settings to the scan sequence")
            add.setObjectName("command")
            add.setMinimumHeight(34)
            add.setToolTip("Records this measurement, with the settings above, as the next step of the list of "
                           "'Scan sequence (combine scans)'. Nothing is started.")
            add.clicked.connect(lambda: on_add(schema["id"], self.form.values()))
            left.addWidget(add)
        body.addLayout(left, 1)
        # the Data viewer of this window (data, progress and log of the scan; a separate program) is opened by the
        # run panel when the scan has its first data, not when the window opens
        self.viewer_id = schema["id"]
        # the analyser settings of the form start as the analyser is now ("Analyser now"); the region tables only
        # when no parameters of this window are remembered (ScanPage.fill_tables, set by the launcher)
        self.fill_tables = True
        self._from_analyser = set()
        if analyser:
            self._watch_analyser()
        # the scan ranges start around the positions of the motors NOW (srv12 2026-12-01: defaults far from the
        # real position of ZP S / CAP S are dangerous); after the launcher has put the remembered values in
        self._now, self._watched, self._centre_pending = {}, set(), {}
        if self.form.axis_rows:
            self.form.axis_changed = lambda axis, motor: self.request_centre(axis, keep_width=False)
            self.form.centre_requested = lambda axis: self.request_centre(axis, keep_width=True)
            for row in self.form.axis_rows.values():
                row["centre"].setVisible(True)
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(0, lambda: [self.request_centre(a, keep_width=not self.fill_tables)
                                          for a in list(self.form.axis_rows)])
        if schema["id"] == "beamline_alignment":         # M1A from / to: M1A now -+ 500 (owner, 2026-12-16)
            self._m1a_filled = False
            spec = self.manager.config["motors"]["axes"].get("M1A")
            if spec:
                self.scope.watch_attribute(spec["device"], spec["attribute"], self._m1a_now)

    # ---- the settings of a previous scan ------------------------------------------------------------------------
    def _last_scan_row(self):
        row = QHBoxLayout()
        self.last_scan_button = QPushButton("From a previous scan...")
        self.last_scan_button.setToolTip("Lists the saved scans of this kind (the same settings as this form); the one "
                                         "you choose gives its analyser settings and scan ranges to this form (the "
                                         "ranges only where it scanned the same motor). Nothing is sent to the "
                                         "beamline and nothing moves.")
        self.last_scan_button.clicked.connect(lambda _=False: self.read_previous_scan())
        self.last_scan_note = label("", "muted")
        row.addWidget(self.last_scan_button)
        row.addWidget(self.last_scan_note, 1)
        return row

    def choose_previous_scan(self, candidates):
        """The candidate the person picks (a dict of previous_scans), or None."""
        from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QListWidget
        dialog = QDialog(self)
        dialog.setWindowTitle("From a previous scan: %s" % self.schema["title"])
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Saved scans of this kind, newest first. Choose one:"))
        box = QListWidget()
        for candidate in candidates:
            box.addItem(candidate["title"])
        box.setCurrentRow(0)
        box.itemDoubleClicked.connect(lambda _item: dialog.accept())
        layout.addWidget(box)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(640, 360)
        if dialog.exec_() != QDialog.Accepted or box.currentRow() < 0:
            return None
        return candidates[box.currentRow()]

    def read_previous_scan(self, results_dir=None, choose=None):
        candidates = previous_scans(self.schema["id"], results_dir)
        if not candidates:
            self.last_scan_note.setText("No saved scan of this kind yet.")
            return False
        picked = (choose or self.choose_previous_scan)(candidates)
        if picked is None:
            return False
        filled, left = self.form.apply_last_scan(picked["parameters"])
        text = "%s: %d settings read" % (picked["name"], len(filled))
        if left:
            text += "; ranges of %s not read (another motor)" % ", ".join(left)
        self.last_scan_note.setText(text + ".")
        return True

    # ---- Focus scan: the piezo axis not scanned, set now ------------------------------------------------------
    def _piezo_button(self):
        """Focus Scan, box Scan limits: "Set PI X / PI Y now..." moves the piezo axis NOT scanned (both with S-Z) to
        its fixed value of the form (owner, 2026-12-03), through the usual set-point write: one confirmation box per
        axis (current -> new, default No). The fields start with the piezo as read when the window opens; the scan
        itself never moves the piezo."""
        box = self.form.boxes.get("Scan limits")
        if box is None:
            return
        line = QHBoxLayout()
        self.piezo_button = QPushButton("Set PI X / PI Y now...")
        self.piezo_button.setToolTip("Moves the piezo axis that is not scanned to its fixed value above (scanning "
                                     "PI X: PI Y; scanning PI Y: PI X; scanning S-Z: both). Asks for confirmation. "
                                     "The scan itself leaves the piezo where it is.")
        self.piezo_button.clicked.connect(self.set_fixed_piezo)
        self.scope.register_control(self.piezo_button, "Focus Scan: PI X / PI Y to their fixed values "
                                                       "(asks for confirmation)")
        line.addWidget(self.piezo_button)
        line.addStretch(1)
        grid = self.form.grids.get("Scan limits")
        if grid is not None:                            # right under the PI X / PI Y fields, not below the ranges
            grid.addLayout(line, grid.rowCount(), 0, 1, 6)
        else:
            box.layout().addLayout(line)
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(0, self._piezo_now)          # the fields start with the piezo as it is
        fast = self.form.inputs.get("y_axis")
        if fast is not None:                            # the field of the piezo axis scanned is not used: greyed
            fast[1].currentTextChanged.connect(lambda _t: self._grey_scanned_piezo())
            self._grey_scanned_piezo()

    def _piezo_now(self):
        """PI X fixed / PI Y fixed: the positions read now, where a field is still empty."""
        from acquisition.scans import FocusScan
        axes = self.manager.config["motors"]["axes"]
        for axis, key in FocusScan.PIEZO_FIELDS:
            if key not in self.form.inputs or self.form.values().get(key) or axis not in axes:
                continue
            try:
                value = float(self.ctx.gateway.read_attribute(axes[axis]["device"], axes[axis]["attribute"])["value"])
            except Exception:                           # noqa: BLE001 (not readable: the field stays empty)
                continue
            self.form.set_field(key, "%.4g" % value)

    def _grey_scanned_piezo(self):
        from acquisition.scans import FocusScan
        fast = self.form.inputs["y_axis"][1].currentText()
        for axis, key in FocusScan.PIEZO_FIELDS:
            if key in self.form.inputs:
                widget = self.form.inputs[key][1]
                widget.setEnabled(axis != fast)
                widget.setToolTip("Not used: %s is the fast axis of this scan" % axis if axis == fast else
                                  "%s: the value Set PI X / PI Y now... moves it to (the piezo as read when the window "
                                  "opened)" % axis)

    def set_fixed_piezo(self):
        from acquisition.scans import FocusScan
        if self.manager.is_busy():
            QMessageBox.information(self, "A scan is running", "A scan is running: PI X / PI Y were NOT moved.")
            return []
        targets = FocusScan.fixed_piezo(self.form.values())
        if not targets:
            QMessageBox.information(self, "PI X / PI Y", "No fixed value to set (the piezo axis not scanned has an "
                                                         "empty field).")
            return []
        axes, sent = self.manager.config["motors"]["axes"], []
        for axis, value in targets.items():
            try:
                check_axis_value(self.manager.config, axis, value, "%s fixed" % axis)
            except ScanError as exc:
                QMessageBox.warning(self, "PI X / PI Y", "%s\n\nNothing was sent for %s." % (exc, axis))
                continue
            spec = axes[axis]
            try:
                current = self.ctx.gateway.read_attribute(spec["device"], spec["attribute"])["value"]
            except Exception:                           # noqa: BLE001 (not readable: the box shows the new value only)
                current = None
            if self.scope.write(self, spec["device"], spec["attribute"], value,
                                "%s: fixed value of the Focus Scan" % axis, current=current,
                                unit=spec.get("unit", "")):
                sent.append(axis)
        return sent

    # ---- scan ranges around the position now ------------------------------------------------------------
    def half_range(self, motor):
        spans = self.manager.config.get("scan_half_range") or {}
        return float(spans.get(motor, spans.get("default", 0.2)))

    def _m1a_now(self, payload):
        """The first reading of M1A after the window opens: the scan around it (scan_half_range.M1A, 500)."""
        if self._m1a_filled or not payload.get("ok"):
            return
        try:
            value = float(payload.get("value"))
        except (TypeError, ValueError):
            return
        self._m1a_filled = True
        self.m1a_around(value)

    def m1a_around(self, value):
        """M1A from / to = value -+ scan_half_range.M1A (500 UU)."""
        if value is None:
            QMessageBox.information(self, "M1A", "M1A could not be read yet.")
            return
        half = self.half_range("M1A")
        self.form.set_values({"m1a_from": "%.6g" % (float(value) - half), "m1a_to": "%.6g" % (float(value) + half)})

    def request_centre(self, axis, keep_width=True):
        """From / to of the line `axis` around the position of its motor (read now): +- the half width of the form
        (keep_width) or config scan_half_range.<motor>."""
        if self.scope.released:                         # the window was closed meanwhile: read nothing more
            return
        try:
            motor = self.form.axis_names().get(axis)
        except RuntimeError:                            # window closed
            return
        axes = self.manager.config["motors"]["axes"]
        if not motor or motor not in axes:              # DeflX, hv, none
            return
        half = self.half_range(motor)
        if keep_width:
            values = self.form.values()
            try:
                width = abs(float(values["%s_to" % axis]) - float(values["%s_from" % axis])) / 2.0
                if width > 0:
                    half = width
            except (KeyError, TypeError, ValueError):
                pass
        self._centre_pending[axis] = (motor, half)
        if motor not in self._watched:
            self._watched.add(motor)
            self.scope.watch_attribute(axes[motor]["device"], axes[motor]["attribute"],
                                       lambda payload, m=motor: self._position(m, payload))
        if motor in self._now and axis in self._centre_pending:
            self._centre(axis)

    def _position(self, motor, payload):
        value = payload.get("value") if payload.get("ok") else None
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return
        self._now[motor] = float(value)
        for axis, (name, _half) in list(self._centre_pending.items()):
            if name == motor:
                self._centre(axis)

    def _centre(self, axis):
        if axis not in self._centre_pending:
            return
        motor, half = self._centre_pending.pop(axis)
        now = self._now[motor]
        low, high = now - half, now + half
        limits = self.manager.config["motors"]["axes"][motor].get("limits")
        if limits:                                      # never a default outside the limits of the motor
            low, high = max(low, float(min(limits))), min(high, float(max(limits)))
            if low >= high:                             # the motor is outside its limits now: the form stays
                return
        values = self.form.values()
        try:
            step = abs(float(values.get("%s_step" % axis)))
        except (TypeError, ValueError):
            step = 0.0
        if not step or step > (high - low) / 4.0:       # at least 5 points in the new range
            step = (high - low) / 10.0 if high > low else 0.0
        try:
            for part, value in (("from", low), ("to", high), ("step", step)):
                if "%s_%s" % (axis, part) in self.form.inputs:
                    self.form.set_field("%s_%s" % (axis, part), "%.6g" % value)
        except RuntimeError:
            pass

    def _start(self, dry):
        values = self.form.values()
        if not dry:
            remember(self.schema["id"], values)         # the next window starts with these parameters
        return self.manager.start(self.schema["id"], values, dry_run=dry)

    def estimate(self):
        """Points and time of the form as it is (the line under Start)."""
        scan = self.manager.scans[self.schema["id"]]
        params = scan.clean(self.form.values(), self.manager.config)
        points = scan.count(params)
        names = self.form.axis_names()
        grid = ""
        if names.get("x") and names.get("y") and "x_from" in params and params.get("x_from") is not None:
            from acquisition.scans import frange
            grid = " (%s %d x %s %d)" % (names["x"], len(frange(params["x_from"], params["x_to"], params["x_step"])),
                                         names["y"], len(frange(params["y_from"], params["y_to"], params["y_step"])))
        seconds = scan.acquisition_seconds(params, self.manager.config)
        text = "%d points%s" % (points, grid)
        if seconds:
            text += ";  measuring alone about %s (the moves add to it; the time left is shown during the scan)" \
                % hms(seconds)
        try:                                            # the time budget's estimate: with the moves and readout
            from acquisition import time_budget
            if time_budget.is_open(self.manager.config, scan.id, params):
                est = time_budget.estimate(scan, params, self.manager.config, self._timing_records())
                text += ";  with the moves and readout about %s (%.2f s per point, %s)" % (
                    hms(est["total_s"]), est["per_point_s"], est["source"])
        except Exception:                               # noqa: BLE001 (the line above stays)
            pass
        return text

    # ---- the time budget (acquisition/time_budget.py): the scan set by the time it may take ---------------------
    def _timing_records(self):
        """The scan timing records (scan_timing.py), read again at most once a minute."""
        import time as _time
        from acquisition import scan_timing
        cached = getattr(self, "_timing_cache", None)
        if cached is None or _time.time() - cached[0] > 60:
            cached = (_time.time(), scan_timing.load(self.manager.config))
            self._timing_cache = cached
        return cached[1]

    def _budget_row(self):
        """'Time budget': the time the scan may take; Fit changes the number of frames (Nb scans; the step time
        stays) or, for a SPEM, the number of points. Shown for the scans of time_budget.open only."""
        from acquisition import time_budget
        sid = self.schema["id"]
        if not any(k == sid or k.startswith(sid + ":") for k in time_budget.config_of(self.manager.config)["open"]):
            return None
        from PyQt5.QtWidgets import QSpinBox
        frame = QFrame()
        frame.setObjectName("card")
        lines = QVBoxLayout(frame)
        lines.setContentsMargins(10, 4, 10, 4)
        lines.setSpacing(2)
        row = QHBoxLayout()
        lines.addLayout(row)
        row.addWidget(label("Time budget", "rowName", "The time this scan may take, in minutes: 'Fit' sets the "
                            "number of frames (Nb scans; the step time stays as it is)%s. Estimate: measuring time + "
                            "the time per point of the moves and readout (learned from the scans made, else a "
                            "default)." % (", or for a SPEM the number of points" if sid == "spem" else
                                           "; the DeflX range and step are asked first")))
        self.budget_time = QSpinBox()                   # minutes, numbers only (owner 2026-12-16)
        self.budget_time.setRange(1, 6000)
        self.budget_time.setValue(60)
        self.budget_time.setSuffix(" min")
        self.budget_time.setMaximumWidth(110)
        row.addWidget(self.budget_time)
        self.budget_adjust = QComboBox()
        for key, text in time_budget.adjust_choices(sid):
            self.budget_adjust.addItem(text, key)
            self.budget_adjust.setItemData(self.budget_adjust.count() - 1, time_budget.ADJUST_HELP[key], Qt.ToolTipRole)
        self.budget_adjust.setToolTip("What 'Fit' changes: " + "; ".join(
            "%s = %s" % (text, time_budget.ADJUST_HELP[key]) for key, text in time_budget.adjust_choices(sid)))
        row.addWidget(self.budget_adjust)
        fit = QPushButton("Fit")
        fit.setToolTip("Set the scan to the time given (nothing starts)")
        fit.clicked.connect(self.fit_budget)
        row.addWidget(fit)
        row.addStretch(1)
        self.budget_note = label("", "muted")
        self.budget_note.setWordWrap(True)
        self.budget_note.setVisible(False)
        lines.addWidget(self.budget_note)
        return frame

    def ask_deflx(self, rows):
        """Map/Cut: the DeflX from / to / step of each enabled region, asked before the time is fitted (owner: the
        user's choice, never changed by the program). rows [(row index, region)]; returns {row: (from, to, step)}
        or None (cancelled)."""
        from PyQt5.QtWidgets import QDialog, QDialogButtonBox
        dialog = QDialog(self)
        dialog.setWindowTitle("Map/Cut: DeflX range and step")
        grid = QGridLayout(dialog)
        grid.addWidget(QLabel("The DeflX range and step of each region decide the number of points. Check them: the "
                              "time budget then changes only the number of frames (Nb scans)."), 0, 0, 1, 4)
        for col, text in enumerate(("Region", "DeflX from", "DeflX to", "DeflX step")):
            grid.addWidget(QLabel(text), 1, col)
        edits = {}
        for k, (index, region) in enumerate(rows):
            grid.addWidget(QLabel("%d (position %s)" % (index + 1, region.get("position") or "All")), k + 2, 0)
            boxes = []
            for col, key in enumerate(("deflx_from", "deflx_to", "deflx_step"), 1):
                box = QLineEdit("" if region.get(key) in (None, "") else str(region.get(key)))
                grid.addWidget(box, k + 2, col)
                boxes.append(box)
            edits[index] = boxes
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        grid.addWidget(buttons, len(rows) + 2, 0, 1, 4)
        self.deflx_dialog = (dialog, edits)             # the tests reach the boxes here
        if dialog.exec_() != QDialog.Accepted:
            return None
        out = {}
        for index, boxes in edits.items():
            try:
                out[index] = tuple(float(b.text()) for b in boxes)
            except ValueError:
                QMessageBox.warning(self, "Map/Cut", "Region %d: DeflX from, to and step must be numbers." % (index + 1))
                return None
        return out

    def fit_budget(self):
        """Fit the scan to the time typed (nothing starts): the number of frames (or a SPEM's points) changed."""
        from acquisition import time_budget
        scan, config = self.manager.scans[self.schema["id"]], self.manager.config
        target = 60.0 * self.budget_time.value()        # minutes
        values = self.form.values()
        if not time_budget.is_open(config, scan.id, values):
            QMessageBox.information(self, "Time budget", "Only the PI (fine) SPEM for now: the rough motors' moves "
                                    "and waits are being recorded until their time can be estimated.")
            return None
        if scan.id == "map_cut":
            rows = [(i, r) for i, r in enumerate(values.get("regions") or []) if r.get("enabled")]
            asked = self.ask_deflx(rows)
            if asked is None:
                return None
            for index, (low, high, step) in asked.items():
                for key, value in (("deflx_from", low), ("deflx_to", high), ("deflx_step", step)):
                    self.form.set_cell("regions", index, key, "%.6g" % value)
            values = self.form.values()
        try:
            params = scan.clean(values, config)
        except ScanError as exc:
            QMessageBox.information(self, "Time budget", str(exc))
            return None
        adjust = self.budget_adjust.currentData()
        changed, result, note = time_budget.fit(scan, params, config, target, adjust, self._timing_records())
        if scan.id == "map_cut":
            enabled = [i for i, r in enumerate(values.get("regions") or []) if r.get("enabled")]
            for index, region in zip(enabled, [r for r in changed["regions"] if r.get("enabled")]):
                self.form.set_cell("regions", index, "n_scans", int(region["n_scans"]))
            what = "Nb scans %s" % ", ".join(str(int(r["n_scans"])) for r in changed["regions"] if r.get("enabled"))
        elif adjust == "points":
            self.form.set_values({"x_step": "%.6g" % changed["x_step"], "y_step": "%.6g" % changed["y_step"]})
            what = "steps %.3g x %.3g (%d points)" % (changed["x_step"], changed["y_step"], result["points"])
        else:
            self.form.set_values({"n_scans": int(changed["n_scans"])})
            what = "Nb scans %d" % int(changed["n_scans"])
        text = "%s: about %s (measuring %s + moves / readout %s; %.2f s per point, %s)." % (
            what, hms(result["total_s"]), hms(result["measure_s"]), hms(result["overhead_s"]), result["per_point_s"],
            result["source"])
        if note:
            text += "  " + note[0].upper() + note[1:] + "."
        self.budget_note.setText(text)
        self.budget_note.setVisible(True)
        return changed, result, note

    # ---- the analyser settings of the form = the analyser now, when the window opens ----------------------
    def _watch_analyser(self):
        from acquisition.scans import FROM_ANALYSER
        cfg = self.manager.config.get("analyser", {})
        device, attributes = cfg.get("device"), cfg.get("attributes", {})
        if not device:
            return
        for key, name in FROM_ANALYSER.items():
            if name in attributes and (key in self.form.inputs or "regions" in self.form.tables):
                self.scope.watch_attribute(device, attributes[name],
                                           lambda payload, k=key: self._analyser_value(k, payload))

    def _analyser_value(self, key, payload):
        """One analyser setting read: put once into the form (the fixed-mode fields; the first energy region)."""
        if key in self._from_analyser or not payload.get("ok"):
            return
        value = payload.get("value")
        if value is None or isinstance(value, (list, tuple)):
            return
        value = self._analyser_text(key, value)
        if value is None:                               # not a value a scan can send: the default stays
            return
        self._from_analyser.add(key)
        try:
            if key in self.form.inputs:
                field, widget = self.form.inputs[key]
                choices = [str(c).lower() for c in field.get("choices", [])]
                if field["type"] == "choice" and value.lower() not in choices:
                    pass                                # not the analyser's field (SPEM / Focus: "mode" = the image)
                elif field["type"] in ("option", "choice"):
                    self.form._select(widget, value)
                else:
                    widget.setText(value)
            if self.fill_tables and "regions" in self.form.tables:
                self.form.set_cell("regions", 0, key, value)
        except RuntimeError:                            # window closed
            pass

    def _analyser_text(self, key, value):
        """The text of an analyser value for the form, or None when the scans could not use it."""
        text = str(value).strip()
        if key == "mode":
            return text.capitalize() if text.lower() in ("fixed", "swept") else None   # not FixedTrigd, Dither
        if key in ("lens_mode", "pass_energy"):
            offered = [str(v).lower() for v in (self.form.options.get(key) or ([], True))[0]]
            return text if text and (not offered or text.lower() in offered) else None
        try:
            number = float(text)
        except ValueError:
            return None
        if key == "n_scans":
            return "%d" % int(round(number)) if number >= 1 else None
        if key == "step_time_ms":
            return "%.6g" % number if number >= 1 else None
        return "%.6g" % number

    def _summary(self):
        text = settings_text(self.schema, self.form.values(), names=self.form.axis_names())
        try:
            text = self.estimate() + "\n\n" + text
        except Exception:                               # noqa: BLE001 (the start says what is wrong)
            pass
        warnings = self.manager.beam_warnings([{"scan": self.schema["id"], "parameters": self.form.values()}])
        if warnings:                                    # polarisation not reachable at these energies
            text = "\n".join(warnings) + "\n\n" + text
        text += "\n" + data_destination(self.manager)
        if self.schema.get("uses_analyser"):
            text += ("\nDetector window: set to the whole detector before the scan (config detector_home); "
                     "DeflY as it is now on the analyser.")
        return text

    # ---- the box "Analyser Setting": what the scan sends ---------------------
    def _analyser_box(self, box):
        """The analyser box of the form: what the scan sends (its tooltip). No test run here any more (owner,
        2026-12-14): a test acquisition is made from the Analyser page (Start / Stop of GenAcqTE.vi)."""
        box.setToolTip("Settings sent by the scan. White cells can be filled; grey cells are not used in the mode of "
                       "that row." if self.form.tables.get("regions") else "Settings sent by the scan (fixed mode).")
        return box

    # ---- live read-backs, per scan ---------------------------------------
    def _axis_rows(self, names, editable=False):
        axes = self.manager.config["motors"]["axes"]
        return [(n, axes[n]["device"], axes[n]["attribute"], editable) for n in names if n in axes]

    def _monitors(self):
        cfg, sid, scope = self.manager.config, self.schema["id"], self.scope
        mon = cfg.get("monitors", {})
        out = []
        sample_stop = {"device": "i12-m-cx1/ex/sample-statecomposer", "command": "StopAll", "label": "STOP SAMPLE"}
        if sid in ("map_cut", "spem"):
            rows = self._axis_rows(["S-N", "S-T", "S-Z", "S-Rz", "S-Rn", "PI X", "PI Y", "PI Z"])
            monitor = Monitor("Sample stage now", rows, scope, sample_stop, columns=4)
            if sid == "map_cut":
                button = QPushButton("Add the current position to the table")
                button.setToolTip("Adds a row to 'Sample positions' with the current S-N, S-Z, S-T, PI X, PI Y")
                button.clicked.connect(lambda: self._add_position(monitor))
                monitor.head.insertWidget(monitor.head.count() - 1, button)
                cursor = QPushButton("Add the Data viewer's cursor (SPEM)")
                cursor.setToolTip("The Data viewer shows a SPEM: adds a row to 'Sample positions' at the point its\n"
                                  "cursor is on. Fine SPEM (PI X x PI Y): Rough off, PI X / PI Y of the cursor, the\n"
                                  "stage as it is now. Rough SPEM (S-T x S-Z): Rough on, S-T / S-Z of the cursor, S-N\n"
                                  "now, PI X / PI Y where the rough SPEM puts them.")
                cursor.clicked.connect(lambda: self._add_cursor(monitor))
                monitor.head.insertWidget(monitor.head.count() - 1, cursor)
            out.insert(0, monitor)
        elif sid == "photon_energy":
            rows = [(mon[k]["label"], mon[k]["device"], mon[k]["attribute"], False)
                    for k in ("photon_energy", "mono_energy") if k in mon]
            monitor = Monitor("Photon energy now (Source and Beamline optics panels)", rows, scope, columns=2)
            chosen = ctx_undulator(self.ctx)
            monitor.outer.addWidget(label("Undulator in use: %s" % (chosen or "not selected"), "muted",
                                          "Selected in the Undulator panel. The scan writes %s/%s, which moves the "
                                          "monochromator and this undulator together." % (
                                              cfg["photon_energy"]["device"], cfg["photon_energy"]["attribute"])))
            button = QPushButton("hv initial = current beamline energy")
            button.clicked.connect(lambda: self._use_energy(monitor, rows[0][0]))
            monitor.outer.addWidget(button)
            out.append(monitor)
        elif sid == "focus":
            out.append(Monitor("Positions now", self._axis_rows(["ZP S", "CAP S", "S-Z", "PI X", "PI Y"]),
                               scope, sample_stop, columns=5))
        elif sid == "beamline_alignment":
            axes, diodes = cfg["motors"]["axes"], cfg["diodes"]
            m1 = Monitor("M1 motors", [("M1A", axes["M1A"]["device"], axes["M1A"]["attribute"], True),
                                       ("M1 (A+B+C)", "i12-m-c02/op/mir1-mt_rz.1", "position", True)], scope,
                         {"device": "i12-m-c02/op/mir1-statecomposer", "command": "StopAll", "label": "STOP M1"}, columns=2)
            m1.outer.addWidget(label("COOX reference:  M1ABC 16379 (HU256) / -27277 (HU60);   standard M1A 14525 "
                                     "(HU256) / 17192 (HU60).", "muted"))
            around = QPushButton("M1A scan: around M1A now (+-%g)" % self.half_range("M1A"))
            around.setToolTip("M1A from / to = M1A read now -+ %g (config scan_half_range.M1A); also done when the "
                              "window opens" % self.half_range("M1A"))
            around.clicked.connect(lambda: self.m1a_around(m1.value("M1A")))
            m1.outer.addWidget(around)
            out.append(m1)
            rows = ["Diode current"]
            rows += [("Diode %s" % k, v["device"], v["attribute"], False) for k, v in diodes.items()
                     if isinstance(v, dict)]
            rows += ["Diode position",
                     ("Position C05", "i12-m-c05/dt/diode.1-mt_tz.1", "position", True),
                     ("Position CX0", "i12-m-cx0/dt/xbpm_diode.1-mt_ts.1", "position", True)]
            diode = Monitor("Photodiodes", rows, scope, columns=2)
            diode.outer.addWidget(label("COOX reference, diode on the beam:  C05 = 0;   CX0 = -135000.", "muted"))
            out.append(diode)
        return out

    def _add_position(self, monitor):
        values = {"rough": True}
        for key in ("S-N", "S-Z", "S-T", "PI X", "PI Y"):
            if key in monitor.fields and monitor.value(key) is not None:
                values[key] = "%.6g" % monitor.value(key)
        if len(values) == 1:
            QMessageBox.information(self, "Sample position", "The current position could not be read yet.")
        elif not self.form.add_row("positions", values):
            QMessageBox.information(self, "Sample position", "The table is full.")

    def cursor_row(self, info, monitor_values):
        """The 'Sample positions' row for the Data viewer's cursor (livedata.read_cursor), or (None, why).
        monitor_values: {axis: value read now}."""
        if not info:
            return None, "The Data viewer is not open (or has no point chosen): open it on a SPEM and click a point."
        if info.get("view") != "raster" or info.get("scan") != "spem":
            return None, ("The Data viewer shows %s, not a SPEM: open a SPEM there (or its file) and click the point."
                          % (info.get("title") or info.get("scan") or "another scan"))
        moves = {str(a): float(v) for a, v in info.get("moves") or []}
        if not moves:
            return None, "The Data viewer's cursor has no position (no point chosen)."
        values = {}
        fine = "PI X" in moves or "PI Y" in moves
        if fine:                                        # only the piezo moves: the stage stays (shown as now)
            values["rough"] = False
            for axis in ("S-N", "S-Z", "S-T"):
                if monitor_values.get(axis) is not None:
                    values[axis] = "%.6g" % monitor_values[axis]
        else:                                           # rough SPEM: the stage, and the piezo where it put it
            values["rough"] = True
            if monitor_values.get("S-N") is not None:
                values["S-N"] = "%.6g" % monitor_values["S-N"]
            before = ((self.manager.config.get("spem") or {}).get("rough") or {}).get("before") or {}
            for axis in ("PI X", "PI Y"):
                value = before.get(axis, monitor_values.get(axis))
                if value is not None:
                    values[axis] = "%.6g" % float(value)
        for axis, value in moves.items():
            if axis in ("S-N", "S-Z", "S-T", "PI X", "PI Y"):
                values[axis] = "%.6g" % value
        return values, "point %s of %s: %s" % (info.get("point"), info.get("title") or "SPEM",
                                               ", ".join("%s %.6g" % m for m in moves.items()))

    def _add_cursor(self, monitor):
        from acquisition import engine, livedata
        values, why = self.cursor_row(livedata.read_cursor(engine.LIVE_DIR),
                                      {k: monitor.value(k) for k in ("S-N", "S-Z", "S-T", "PI X", "PI Y")
                                       if k in monitor.fields})
        if values is None:
            QMessageBox.information(self, "Sample position from the Data viewer", why)
        elif not self.form.add_row("positions", values):
            QMessageBox.information(self, "Sample position from the Data viewer", "The table is full.")
        else:
            self.ctx.gateway.log_action("Map/Cut: sample position added from the Data viewer's cursor (%s)" % why)

    def _use_energy(self, monitor, name):
        value = monitor.value(name)
        if value is None:
            QMessageBox.information(self, "Photon energy", "The current energy could not be read yet.")
        else:
            self.form.set_field("hv_start", "%.6g" % value)

    def values(self):
        return self.form.values()

    def _show_nexus_name(self):
        from acquisition import ruche_link
        link = ruche_link.current()
        if link.connected:
            text = "%s/%s_<start time>.nxs" % (os.path.join(link.root, link.sample).rstrip("/"),
                                               link.prefix or link.default_prefix())
        else:
            text = "data NOT connected (Data storage)"
        if self.nexus_name.text() != text:
            self.nexus_name.setText(text)
            self.nexus_name.setToolTip(text)

    def release(self):
        if getattr(self.ctx, "bind_viewer", True):
            close_viewer(self.viewer_id)                # the bound Data viewer closes with this window
        self.run.release()
        self.scope.release()


def ctx_undulator(ctx):
    interlock = ctx.gateway.interlock
    return interlock.selected("undulator") if interlock and "undulator" in interlock.groups else None
