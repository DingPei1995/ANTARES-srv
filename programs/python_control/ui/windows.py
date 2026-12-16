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
from widgets import style
from widgets.base import Scope
from widgets.device_card import label
from widgets.flow_layout import FlowLayout

log = logging.getLogger("antares.ui")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLOSE_TEXT = ("Closing only stops the display. It sends nothing to the beamline: "
              "every device stays in its current state.")


def panel_card(title, description, facts="", button_text="Open", width=330, height=110):
    """A card of the main panel: title, what it is, a line of facts and its Open button.
    The card is as high as its text needs (at least height): the whole description is shown.
    Returns (card, button)."""
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 8, 12, 8)
    layout.setSpacing(3)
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
    card.setFixedWidth(width)
    for widget in [card] + card.findChildren(QWidget):     # the fonts of the style sheet, before measuring
        widget.ensurePolished()
    card.setFixedHeight(max(height, layout.totalHeightForWidth(width)))
    return card, button


def equal_heights(cards):
    """Cards of one flow side by side: all as high as the highest (rows stay aligned)."""
    tallest = max([c.height() for c in cards] or [0])
    for card in cards:
        card.setFixedHeight(tallest)


class Header(QWidget):
    def __init__(self, ctx, title, window, emergency_buttons=True):
        super(Header, self).__init__()
        self.ctx, self.window_ = ctx, window
        self.setObjectName("header")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 10, 6)
        row.setSpacing(10)
        self.title_label = label(title, "appTitle")
        row.addWidget(self.title_label)
        self.row = row
        # owner 2026-12-16: the buttons that do something (print, staff mode) stay on the left, by the title, far from
        # the emergency buttons on the right, so that they are not pressed by mistake
        row.addSpacing(18)
        # owner 2026-12-16: print the page shown, or save it as PDF (widgets/printing.py), as COOX printed its screens
        self.print_button = QPushButton("Print / PDF...")
        self.print_button.setToolTip("Print what this window shows (the picture and its readings / tables), or save "
                                     "it as PDF  (Ctrl+P)")
        self.print_button.setProperty("scan_safe", True)  # printing only reads: never greyed out by a scan
        self.print_button.clicked.connect(self.print_page)
        row.addWidget(self.print_button)
        from PyQt5.QtGui import QKeySequence
        from PyQt5.QtWidgets import QShortcut
        self.print_key = QShortcut(QKeySequence.Print, window, activated=self.print_page)
        self.staff = QCheckBox("Staff mode")
        self.staff.setToolTip("Beamline staff only: shows Homing, Jive and Astor on the main panel (asks once whether "
                              "you are beamline staff, or the staff password).")
        self.staff.setChecked(getattr(ctx, "staff_mode", False))
        self.staff.clicked.connect(self._staff_clicked)
        if hasattr(ctx, "on_staff_mode"):
            ctx.on_staff_mode(self._staff_changed)
        row.addWidget(self.staff)
        row.addStretch(1)
        backend = ctx.gateway.backend
        simulated = backend.name == "simulation"
        source = QLabel("SIMULATION" if simulated else "Tango: %s" % backend.host)
        source.setToolTip("Values are fake" if simulated else "Tango database")
        source.setStyleSheet(style.pill(("#fff7ed", "#9a3412", "#fdba74") if simulated
                                        else ("#eff6ff", "#1e40af", "#bfdbfe")))
        self.mode = QLabel("")
        self.source = source
        for widget in (source, self.mode):              # information only, between the buttons and the emergency ones
            row.addWidget(widget)
        row.addSpacing(28)
        self.stop_all = QPushButton("STOP ALL MOTORS")
        self.stop_all.setObjectName("emergencyStop")
        self.stop_all.clicked.connect(lambda: ctx.emergency_click(emergency.STOP_MOTORS, window))
        self.front_end = QPushButton("CLOSE FRONT END")
        self.front_end.setObjectName("emergencyFrontEnd")
        self.front_end.clicked.connect(lambda: ctx.emergency_click(emergency.FRONT_END, window))
        row.addWidget(self.stop_all)
        row.addWidget(self.front_end)
        self.stop_all.setProperty("scan_safe", True)    # the emergency buttons are never greyed out by a scan
        self.front_end.setProperty("scan_safe", True)
        self.stop_all.setVisible(emergency_buttons)     # hidden in windows where no motor can move (Trend...)
        self.front_end.setVisible(emergency_buttons)
        ctx.gateway.on_read_only_changed(self._show)
        self._show(ctx.gateway.read_only)

    def embedded(self):
        """A page of the tab layout (ui/shell.py): only its title (and what is beside it) stays; the data source, the
        mode, Staff mode and the emergency buttons are in the title bar of the program."""
        for widget in (self.source, self.mode, self.staff, self.stop_all, self.front_end, self.print_button):
            widget.hide()                               # Print / PDF of the program's title bar prints this page
        self.print_key.setEnabled(False)
        self.setObjectName("pageTitleBar")
        self.row.setContentsMargins(14, 12, 14, 6)    # lower: the Back button away from the emergency buttons
        self.style().unpolish(self)
        self.style().polish(self)

    def print_page(self):
        """Print / PDF: this window, or in the tab layout (ui/shell.py) the page it shows (the overview when none)."""
        from widgets import printing
        window, title = self.window_, None
        shell = getattr(window, "shell", None)
        if shell is not None:
            current = getattr(shell, "current", None)
            if current is not None:
                window, title = current, current.windowTitle()
            else:
                window, title = shell.home, "%s - overview" % self.title_label.text()
        title = title or self.title_label.text() or window.windowTitle()
        text = printing.print_window(window, self.ctx, title, status_window=self.window_)
        if text:
            try:
                self.ctx.gateway.log_action("PRINT %s: %s" % (title, text))
            except Exception:                           # noqa: BLE001
                pass
        return text

    def add_beside_title(self, widget):
        """A widget right after the title (e.g. the stage drawing of Main Chamber Positions)."""
        self.row.insertWidget(self.row.indexOf(self.title_label) + 1, widget)
        for index in range(self.row.count()):          # the pills and buttons keep their height
            item = self.row.itemAt(index)
            if item.widget() is not None:
                item.setAlignment(Qt.AlignVCenter)
        self.row.invalidate()

    def _show(self, read_only):
        try:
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
        if hasattr(self.ctx, "off_staff_mode"):
            self.ctx.off_staff_mode(self._staff_changed)

    def _staff_clicked(self, checked):
        self.staff.setChecked(self.ctx.set_staff_mode(checked, self.window_))

    def _staff_changed(self, flag):
        self.staff.setChecked(flag)


def confirm_close(window, ctx, what):
    """Ask before closing. Returns True when the window may close."""
    if not ctx.settings.get("confirm_on_close", True):
        return True
    text = "Close %s?\n\n%s" % (what, CLOSE_TEXT)
    if ctx.homing_runner.is_busy():
        text += ("\n\nA one-key homing is running. Closing stops the list of steps; the axis that is "
                 "moving finishes its move.")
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
        self.emergency = emergency                      # the emergency buttons in its title bar (tab layout: the program's)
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
        self.fit_to_page(width, height)
        # once the first values are shown (a long value widens its box), again, larger only, if not resized by hand
        QTimer.singleShot(1500, lambda: self._refit(width, height))
        self.ctx.poller.refresh_now()

    def _refit(self, width, height):
        try:
            if self.closed or not self.isWindow() or self.size() != getattr(self, "_fitted", None):
                return
            before = self.size()
            self.fit_to_page(width, height)
            self.resize(max(before.width(), self.width()), max(before.height(), self.height()))
            self._fitted = self.size()
        except RuntimeError:                            # the window is gone
            pass

    def fit_to_page(self, width=None, height=None, max_width=1560):
        """Open the window as large as its page asks (all of it shown, no scroll bar), within the screen.
        width / height: at least that much. A wrapped text asks for a very wide window: the width asked is capped
        at max_width, but never below what the page needs (its minimum width)."""
        page = self.scroll.widget()
        if page is None:
            return
        hint, least = page.sizeHint(), page.minimumSizeHint()
        screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        bar = self.scroll.verticalScrollBar().sizeHint().width()
        w = max(min(hint.width(), max_width), least.width(), (width or 0) - bar - 4) + bar + 4
        if screen is not None:
            w = min(w, screen.width() - 40)
        inner = w - bar - 4
        page_h = page.heightForWidth(inner) if page.hasHeightForWidth() else -1
        page_h = max(page_h, least.height()) if page_h > 0 else max(hint.height(), least.height())
        chrome = self.header.sizeHint().height() + self.statusBar().sizeHint().height() + 8
        h = max(page_h + chrome, height or 0)
        if screen is not None:
            h = min(h, screen.height() - 50)
        self.resize(max(w, 640), max(h, 300))
        self._fitted = self.size()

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
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(8)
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
        self.staff_cards = []                           # shown only in staff mode (Homing, Motor limits, Jive, Astor)
        nav = []                                        # tab layout: (title, card, button, window key, text, staff)
        for panel in ctx.layout["panels"]:
            devices = sum(layout_config.count(g) for g in panel["groups"])
            if panel["kind"] == "vacuum":
                facts = "%d valves, pumps and gauges" % len({e["device"].lower() for e in data["equipment"].values()
                                                             if e["vacuum"]})
            elif panel["kind"] == "trend":
                facts = ("ATK Trend (Tango tool), read only" if ctx.gateway.backend.name == "tango"
                         and ctx.settings.get("trend_tool", "atk") == "atk" else "a new window at each click")
            elif panel["kind"] == "homing":
                facts = "staff only · %d procedures" % len([g for g in panel["groups"] if g["instructions"]])
            else:
                facts = "%d devices in %d groups" % (devices, len(panel["groups"]))
            card, button = panel_card(panel["title"], panel["description"], facts)
            button.clicked.connect(lambda _=False, pid=panel["id"]: ctx.open_panel(pid, self))
            self.buttons[panel["id"]] = button
            flow.addWidget(card)
            staff = panel["kind"] == "homing" or bool(panel.get("staff"))
            if staff:
                self.staff_cards.append(card)
            short = {"prep": "Prep chamber stage"}.get(panel["id"], panel["title"])   # the list of the tab layout
            nav.append((short, card, button, None if panel["kind"] == "trend" else "panel:" + panel["id"],
                        panel["description"], staff))
        # No Data acquisition card: Data acquisition is opened from the Beamtime Assistant, where the data connection
        # (Data storage) is set. start_acquisition stays for the API and the tests.
        from config import motor_limits
        limits = motor_limits.load()
        card, button = panel_card("Motor limits (staff only)",
                                  "The limits of each motor, typed by hand: they limit the values typed in the panels "
                                  "and scan forms. Off by default. (Anti-collision: a separate check before a run.)",
                                  "staff only · " + ("ON" if limits.get("enabled") else "off"))
        button.clicked.connect(lambda: ctx.open_motor_limits(self))
        self.buttons["motor_limits"] = button
        self.staff_cards.append(card)
        flow.addWidget(card)
        nav.append(("Motor limits", card, button, "motor_limits", "The limits of each motor, typed by hand", True))
        from runtime import tango_tools
        for tool, text in (("jive", "Jive: the Tango database (devices, servers, properties, attributes). Opened "
                                    "with write access (read-only only while this program is read-only)."),
                           ("astor", "Astor: the device servers of each host, running or not; start / stop them. "
                                     "Opened with write access (read-only only while this program is read-only).")):
            card, button = panel_card(tango_tools.TOOLS[tool]["title"], text, "staff only · Tango tool (Java)", "Open")
            self.staff_cards.append(card)
            button.setToolTip("Starts %s from the TangoRoot folder (settings: tango_root, java).\n"
                              "What is done in it does not pass through this program." % tango_tools.TOOLS[tool]["title"])
            button.clicked.connect(lambda _=False, t=tool: self.start_tool(t))
            self.buttons[tool] = button
            flow.addWidget(card)
            nav.append((tango_tools.TOOLS[tool]["title"] + "  \u2197", card, button, None,
                        text + "\nA separate program (Java).", True))
        equal_heights([c for c in holder.findChildren(QFrame) if c.parentWidget() is holder])
        body.addWidget(holder)
        self.cards_holder = holder
        self._staff_mode(getattr(ctx, "staff_mode", False))
        if hasattr(ctx, "on_staff_mode"):
            ctx.on_staff_mode(self._staff_mode)
        if ctx.layout["unclassified"]:
            row = QHBoxLayout()
            rest = QPushButton("Not classified yet (%d)" % len(ctx.layout["unclassified"]))
            rest.setToolTip("Devices of the COOX project that are in no panel of config/layout.json")
            rest.clicked.connect(lambda: ctx.open_panel("@unclassified", self))
            row.addWidget(rest)
            nav.append((rest.text(), None, rest, "panel:@unclassified", rest.toolTip(), False))
            row.addStretch(1)
            body.addLayout(row)
        self.info = label("", "muted")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.info)
        body.addStretch(1)
        self.page_widget = page
        self.shell = None
        from .shell import tab_layout
        if tab_layout(ctx):
            self._tab_layout(page, nav)
        else:
            self.scroll.setWidget(page)
            # the whole beamline map, and four cards a row
            self.fit_to_page(max(1400, beam_map.row_widget.sizeHint().width() + 60), 700, max_width=1760)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._show_load)
        self.timer.start(2000)

    def _tab_layout(self, page, nav):
        """The tab layout (ui/shell.py): the overview (beamline map and cards) first, then one entry per card."""
        from .shell import Shell, fill_window
        home = QScrollArea()
        home.setWidgetResizable(True)
        home.setWidget(page)
        self.shell = self.ctx.shell = Shell(self, home, "Overview")
        self.shell.add_section("Panels")
        self.shell.scale_cards(self.cards_holder)
        staff_started = False
        self.staff_nav = []
        for title, card, button, key, text, staff in nav:
            if staff and not staff_started:
                staff_started = True
                self.staff_nav.append(self.shell.add_section("Staff only"))
            self.shell.add_card(title, card, button, key, text)
        self.outer.removeWidget(self.scroll)
        self.scroll.hide()
        self.outer.addWidget(self.shell, 1)
        self._staff_mode(getattr(self.ctx, "staff_mode", False))
        fill_window(self)

    def _show_load(self):
        keys, _callbacks, devices = self.ctx.poller.counts()
        connections = self.ctx.gateway.backend.open_connections() if hasattr(
            self.ctx.gateway.backend, "open_connections") else 0
        if self.shell is not None:
            self.statusBar().showMessage(
                "Pages open: %d      reading %d values of %d devices (only the page shown, and the beamline map)"
                "      Tango connections kept: %d" % (self.shell.open_count(), keys, devices, connections))
            return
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

    def _staff_mode(self, flag):
        """Homing, Motor limits, Jive and Astor: only in staff mode."""
        try:
            for card in self.staff_cards:
                card.setVisible(flag)
            for title in getattr(self, "staff_nav", []):
                title.setVisible(flag)
        except RuntimeError:
            self.ctx.off_staff_mode(self._staff_mode)

    def start_tool(self, tool):
        """Jive or Astor (separate Java programs), staff only, as Homing: the staff question (or password) once, then
        opened with write access (read-only only while this program is read-only)."""
        from runtime import atk, tango_tools
        title = tango_tools.TOOLS[tool]["title"]
        if not self.ctx._staff_gate(self, title, "%s does not pass through this program (database edits, starting / "
                                    "stopping device servers): no confirmation box, no log line." % title):
            return
        read_only = self.ctx.gateway.read_only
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
        if self.shell is not None and self.ctx.shell is self.shell:
            self.ctx.shell = None
