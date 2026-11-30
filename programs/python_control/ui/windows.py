# -*- coding: utf-8 -*-
"""
The windows.

Header        title bar content shared by every window: title, data source, the
              read-only switch and, at the right, the two emergency buttons
              STOP ALL MOTORS and CLOSE FRONT END.
BaseWindow    a window that owns child windows: closing it closes its children,
              stops the readings of its page and frees its widgets.
MainPanel     the launcher: beamline map and one push button per panel.
PanelWindow   one panel (Vacuum, Source...) or a window opened from a panel
              (a vacuum chamber, M1 temperature...). One page, no menu.

Reading: a page reads only while its window is open. Closing a window
unsubscribes its widgets from the poller; a minute later the Tango
connections that nobody uses any more are released (tango_access/poller.py).
"""
import logging
import os
import subprocess
import sys

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from config import layout as layout_config
from runtime import emergency
from tango_access.gateway import ReadOnlyError
from widgets import style
from widgets.base import Scope
from widgets.device_card import label
from widgets.flow_layout import FlowLayout

log = logging.getLogger("antares.ui")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLOSE_TEXT = ("Closing only stops the display. It sends nothing to the beamline: "
              "every device stays in its current state.")


def panel_card(title, description, facts="", button_text="Open", width=330, height=150):
    """A card of the main panel: title, what it is, a line of facts and its Open button.
    Returns (card, button)."""
    card = QFrame()
    card.setObjectName("card")
    card.setFixedSize(width, height)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.addWidget(label(title, "sectionTitle"))
    text = label(description, "muted")
    text.setWordWrap(True)
    text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
    layout.addWidget(text, 1)
    row = QHBoxLayout()
    row.addWidget(label(facts, "device"), 1)
    button = QPushButton(button_text)
    button.setObjectName("command")
    row.addWidget(button)
    layout.addLayout(row)
    return card, button


class Header(QWidget):
    def __init__(self, ctx, title, window, emergency_buttons=True):
        super(Header, self).__init__()
        self.ctx, self.window_ = ctx, window
        self.setObjectName("header")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 10, 6)
        row.setSpacing(10)
        row.addWidget(label(title, "appTitle"))
        self.row = row
        row.addStretch(1)
        backend = ctx.gateway.backend
        simulated = backend.name == "simulation"
        source = QLabel("SIMULATION" if simulated else "Tango: %s" % backend.host)
        source.setToolTip("Values are fake" if simulated else "Tango database")
        source.setStyleSheet(style.pill(("#fff7ed", "#9a3412", "#fdba74") if simulated
                                        else ("#eff6ff", "#1e40af", "#bfdbfe")))
        self.mode = QLabel("")
        self.lock = QCheckBox("Read-only")
        self.lock.setEnabled(ctx.gateway.allow_unlock)
        if not ctx.gateway.allow_unlock:
            self.lock.setToolTip("Locked by config/settings.json (allow_unlock_in_ui = false)")
        self.lock.clicked.connect(self._toggle)
        for widget in (source, self.mode, self.lock):
            row.addWidget(widget)
        row.addSpacing(8)
        self.stop_all = QPushButton("STOP ALL MOTORS")
        self.stop_all.setObjectName("emergencyStop")
        self.stop_all.clicked.connect(lambda: ctx.emergency_click(emergency.STOP_MOTORS, window))
        self.front_end = QPushButton("CLOSE FRONT END")
        self.front_end.setObjectName("emergencyFrontEnd")
        self.front_end.clicked.connect(lambda: ctx.emergency_click(emergency.FRONT_END, window))
        row.addWidget(self.stop_all)
        row.addWidget(self.front_end)
        self.stop_all.setVisible(emergency_buttons)     # hidden in windows where no motor can move (Trend...)
        self.front_end.setVisible(emergency_buttons)
        ctx.gateway.on_read_only_changed(self._show)
        self._show(ctx.gateway.read_only)

    def add_beside_title(self, widget):
        """A widget right after the title (e.g. the stage drawing of Main Chamber Positions)."""
        self.row.insertWidget(1, widget)
        for index in range(self.row.count()):          # the pills and buttons keep their height
            item = self.row.itemAt(index)
            if item.widget() is not None:
                item.setAlignment(Qt.AlignVCenter)
        self.row.invalidate()

    def _show(self, read_only):
        try:
            self.lock.setChecked(read_only)
            self.mode.setText("READ-ONLY" if read_only else "CONTROL ENABLED")
            self.mode.setToolTip("Nothing can be sent to the beamline" if read_only else "Buttons act on the beamline")
            self.mode.setStyleSheet(style.pill(("#15803d", "#ffffff", "#15803d") if read_only
                                               else ("#b91c1c", "#ffffff", "#b91c1c")))
            note = "\nREAD-ONLY MODE: nothing is sent while read-only is on." if read_only else ""
            n = len(self.ctx.emergency.targets(emergency.STOP_MOTORS))
            self.stop_all.setToolTip("Stops every motor group at once (%d stop commands, config/emergency.json)."
                                     "\n%s. Priority over everything except CLOSE FRONT END.%s" % (
                                         n, self._ask(emergency.STOP_MOTORS), note))
            fe = self.ctx.emergency.targets(emergency.FRONT_END)[0]
            self.front_end.setToolTip("Closes the front end: %s / %s.\n%s. Highest priority.%s" % (
                fe["device"], fe["command"], self._ask(emergency.FRONT_END), note))
        except RuntimeError:
            self.ctx.gateway.off_read_only_changed(self._show)

    def _ask(self, kind):
        return "Asks once before sending" if self.ctx.emergency.needs_confirmation(kind) else "No confirmation"

    def release(self):
        self.ctx.gateway.off_read_only_changed(self._show)

    def _toggle(self, checked):
        if not checked:
            target = "simulated devices" if self.ctx.gateway.backend.name == "simulation" else "REAL beamline"
            if QMessageBox.warning(self, "Enable control",
                                   "Turn read-only mode OFF?\n\nCommands, set-points and scans will act on the %s." % target,
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                self.lock.setChecked(True)
                return
        try:
            self.ctx.gateway.set_read_only(checked)
        except ReadOnlyError as exc:
            QMessageBox.information(self, "Read-only mode", str(exc))
            self.lock.setChecked(True)


def confirm_close(window, ctx, what):
    """Ask before closing. Returns True when the window may close."""
    if not ctx.settings.get("confirm_on_close", True):
        return True
    text = "Close %s?\n\n%s" % (what, CLOSE_TEXT)
    if ctx.presets.is_busy():
        text += ("\n\nA one-key position is running. Closing stops the list of moves; the axis that is "
                 "moving finishes its move.")
    if ctx.scans is not None and ctx.scans.is_busy():
        text += ("\n\nA scan is running. Closing stops the scan loop; axes stay where they are "
                 "and the analyser is asked to stop.")
    return QMessageBox.question(window, "Close", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


class BaseWindow(QMainWindow):
    """A window with the common header, one page, and child windows that close with it."""

    def __init__(self, ctx, title, key=None, parent_window=None, standalone=False, emergency=True):
        super(BaseWindow, self).__init__()
        self.ctx, self.key, self.parent_window, self.standalone = ctx, key, parent_window, standalone
        self.child_windows, self.page, self.force_close, self.closed = [], None, False, False
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("ANTARES - %s" % title)
        central = QWidget()
        self.outer = QVBoxLayout(central)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        self.header = Header(ctx, title, self, emergency)
        self.outer.addWidget(self.header)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.outer.addWidget(self.scroll, 1)
        self.setCentralWidget(central)
        self.statusBar().setSizeGripEnabled(True)
        if parent_window is not None:
            parent_window.child_windows.append(self)

    def set_page(self, page, width=None, height=None):
        self.page = page
        self.scroll.setWidget(page)
        hint = page.sizeHint()
        screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        w = (width or min(hint.width() + 40, 1560))        # wrapped texts ask for very wide windows
        h = (height or hint.height() + self.header.sizeHint().height() + 60)
        if screen is not None:
            w, h = min(w, screen.width() - 60), min(h, screen.height() - 80)
        self.resize(max(w, 760), max(h, 300))
        self.ctx.poller.refresh_now()

    # ---- used by the pages ------------------------------------------------
    def open_child(self, key, factory, unique=True):
        """Open (or raise) a child window. factory(parent_window) -> BaseWindow."""
        return self.ctx.open_window(key, factory, self, unique)

    def open_valve(self, equipment):
        from .vacuum import ValveDialog
        ValveDialog(equipment, self.ctx, self).exec_()

    def open_chamber(self, section_id):
        from .vacuum import open_chamber
        return open_chamber(self.ctx, section_id, self)

    # ---- closing ----------------------------------------------------------
    def may_close(self):
        return True

    def closeEvent(self, event):
        if self.closed:
            event.accept()
            return
        if not self.force_close and not self.may_close():
            event.ignore()
            return
        self.closed = True
        for child in list(self.child_windows):          # children first: they close with their parent
            child.force_close = True
            child.close()
        self.release()
        if self.parent_window is not None and self in self.parent_window.child_windows:
            self.parent_window.child_windows.remove(self)
        self.ctx.window_closed(self)
        super(BaseWindow, self).closeEvent(event)

    def release(self):
        """Stop every reading of this window."""
        if self.page is not None and hasattr(self.page, "release"):
            try:
                self.page.release()
            except Exception:
                log.exception("release failed")
        self.page = None
        self.header.release()


class PanelWindow(BaseWindow):
    """One panel. page_factory(window) -> the page widget (it must have release())."""

    def __init__(self, ctx, title, page_factory, key=None, parent_window=None, standalone=False,
                 width=None, height=None, emergency=True):
        super(PanelWindow, self).__init__(ctx, title, key, parent_window, standalone, emergency)
        self.title = title
        self.set_page(page_factory(self), width, height)

    def may_close(self):
        return not self.standalone or confirm_close(self, self.ctx, "the %s panel" % self.title)


class MainPanel(BaseWindow):
    def __init__(self, ctx):
        super(MainPanel, self).__init__(ctx, "ANTARES beamline - main panel", "main")
        from .synoptic import BeamlineMap
        data = ctx.data
        page = QWidget()
        page.setObjectName("page")
        body = QVBoxLayout(page)
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(12)
        self.scope = Scope(ctx.gateway, ctx.poller, self, self)
        counts = {"FE": 4}                              # front end: TDL, valve, pump, diaphragm
        for e in data["equipment"].values():
            if e["vacuum"]:
                counts[e["section"]] = counts.get(e["section"], 0) + 1
        beam_map = BeamlineMap(data, counts, self.scope)
        beam_map.section_clicked.connect(self.open_chamber)
        body.addWidget(beam_map)

        body.addWidget(label("Panels", "sectionTitle"))
        holder = QWidget()
        flow = FlowLayout(holder, 0, 12)
        self.buttons = {}
        for panel in ctx.layout["panels"]:
            devices = sum(layout_config.count(g) for g in panel["groups"])
            if panel["kind"] == "vacuum":
                facts = "%d valves, pumps and gauges" % len({e["device"].lower() for e in data["equipment"].values()
                                                             if e["vacuum"]})
            elif panel["kind"] == "trend":
                facts = ("ATK Trend (Tango tool), read only" if ctx.gateway.backend.name == "tango"
                         and ctx.settings.get("trend_tool", "atk") == "atk" else "a new window at each click")
            elif panel["kind"] == "homing":
                facts = "%d procedures" % len([g for g in panel["groups"] if g["instructions"]])
            else:
                facts = "%d devices in %d groups" % (devices, len(panel["groups"]))
            card, button = panel_card(panel["title"], panel["description"], facts)
            button.clicked.connect(lambda _=False, pid=panel["id"]: ctx.open_panel(pid, self))
            self.buttons[panel["id"]] = button
            flow.addWidget(card)
        card, button = panel_card("Data acquisition", "Scans and data recording. A separate program "
                                  "(Data_Acquisition.pyw): its memory, scans and readings are independent of this "
                                  "main panel, and it stays open when the main panel is closed.",
                                  "separate program", "Start")
        button.clicked.connect(self.start_acquisition)
        flow.addWidget(card)
        from runtime import tango_tools
        for tool, text in (("jive", "Jive: the Tango database (devices, servers, properties, attributes). "
                                    "Opened read-only while this program is read-only."),
                           ("astor", "Astor: the device servers of each host, running or not. "
                                     "Opened read-only while this program is read-only.")):
            card, button = panel_card(tango_tools.TOOLS[tool]["title"], text, "Tango tool (Java)", "Open")
            button.setToolTip("Starts %s from the TangoRoot folder (settings: tango_root, java).\n"
                              "What is done in it does not pass through this program." % tango_tools.TOOLS[tool]["title"])
            button.clicked.connect(lambda _=False, t=tool: self.start_tool(t))
            self.buttons[tool] = button
            flow.addWidget(card)
        body.addWidget(holder)
        if ctx.layout["unclassified"]:
            row = QHBoxLayout()
            rest = QPushButton("Not classified yet (%d)" % len(ctx.layout["unclassified"]))
            rest.setToolTip("Devices of the COOX project that are in no panel of config/layout.json")
            rest.clicked.connect(lambda: ctx.open_panel("@unclassified", self))
            row.addWidget(rest)
            row.addStretch(1)
            body.addLayout(row)
        self.info = label("", "muted")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.info)
        body.addStretch(1)
        self.page_widget = page
        self.scroll.setWidget(page)
        self.resize(1400, 760)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._show_load)
        self.timer.start(2000)

    def _show_load(self):
        keys, _callbacks, devices = self.ctx.poller.counts()
        connections = self.ctx.gateway.backend.open_connections() if hasattr(
            self.ctx.gateway.backend, "open_connections") else 0
        self.statusBar().showMessage(
            "Open windows: %d      reading %d values of %d devices (only what the open windows show)"
            "      Tango connections kept: %d" % (1 + len(self.ctx.windows), keys, devices, connections))

    def start_acquisition(self):
        """A separate process: nothing is shared with the main panel."""
        script = os.path.join(ROOT, "Data_Acquisition.pyw")
        args = [sys.executable, script]
        if self.ctx.settings.get("_argv"):
            args += [a for a in self.ctx.settings["_argv"] if a in ("--simulate", "--tango", "--read-only")]
        try:
            subprocess.Popen(args, cwd=ROOT, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.statusBar().showMessage("Data acquisition started as a separate program", 8000)
        except OSError as exc:
            QMessageBox.warning(self, "Data acquisition", "Could not start %s:\n%s" % (script, exc))

    def start_tool(self, tool):
        """Jive or Astor (separate Java programs). Read-only unless control is enabled AND the user asks."""
        from runtime import atk, tango_tools
        title = tango_tools.TOOLS[tool]["title"]
        read_only = True
        if not self.ctx.gateway.read_only:
            box = QMessageBox(QMessageBox.Question, title,
                              "Open %s read-only, or with write access?\n\nWith write access, what is done in %s "
                              "(database edits, starting / stopping device servers) does not pass through this "
                              "program: no confirmation box, no log line." % (title, title), QMessageBox.NoButton, self)
            ro = box.addButton("Read-only", QMessageBox.AcceptRole)
            rw = box.addButton("Write access", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(ro)
            box.exec_()
            if box.clickedButton() not in (ro, rw):
                return
            read_only = box.clickedButton() is ro
        try:
            self.statusBar().showMessage(tango_tools.start(tool, self.ctx.gateway, self.ctx.settings, read_only), 8000)
        except atk.AtkError as exc:
            QMessageBox.warning(self, title, str(exc))

    def set_info(self, text):
        self.info.setText(text)

    def may_close(self):
        return confirm_close(self, self.ctx, "the ANTARES main panel and all its panels")

    def release(self):
        self.timer.stop()
        self.scope.release()
        self.header.release()
