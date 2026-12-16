# -*- coding: utf-8 -*-
"""
The tab layout (setting "ui_layout": "tabs", the default since 2026-12-14): the main panel and Data acquisition are
each ONE window, as in COOX: the list of pages on the left, the page on the right.

The pages are the windows of the windows layout (PanelWindow, the scan windows ...), embedded: AppContext.open_window
gives a new window to the shell of the program (ctx.shell) instead of showing it on its own. Nothing else changes for
the pages: their key in ctx.windows, their status bar, their child windows, their release() when closed.

- The left list: one entry per card of the overview (its button is pressed, so the locks, the staff mode and the
  questions of the cards stay as they are; a disabled or hidden card disables or hides its entry). A window opened
  from a page (a vacuum chamber, M1 temperature, a homing procedure, a trend) is an entry below its page, with x to
  close it.
- Only the page shown reads: the Scopes of the other pages are paused (widgets/base.py set_active), so the poller
  does not read their values; their Tango connections are dropped after release_connections_after_s, as for a closed
  window. The page keeps its widgets and what was typed in it.
- The emergency buttons are in the title bar of the program; they are hidden on the pages that move no motor (as
  the windows of those pages had none).
- Dialogs (confirmations, the valve window) stay dialogs. A panel started alone (apps folder) is a window as before.
"""
from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget, QToolButton,
                             QVBoxLayout, QWidget)

from widgets.base import scopes_in

CARD_RATIO = 0.36                               # height / width of the cards of the overviews (owner: proportional)
PAGE_WIDTH = 1200                               # a page wider than this only when it needs it (Vacuum, chamber)
NAV_WIDTH = 206                                 # the widest page (Main Chamber Positions, 1673 px) still fits a 1920 px screen


def tab_layout(ctx):
    """True when the program shows its pages as tabs (settings "ui_layout")."""
    return str((getattr(ctx, "settings", None) or {}).get("ui_layout", "tabs")).lower() != "windows"


class _Follow(QObject):
    """The entry of the left list follows its card: hidden with it, disabled with its button, its tooltip."""

    def __init__(self, card, button, entry, tooltip):
        super(_Follow, self).__init__(entry)
        self.card, self.button, self.entry, self.tooltip = card, button, entry, tooltip
        for widget in (card, button):
            if widget is not None:
                widget.installEventFilter(self)
        self.sync()

    def sync(self):
        try:
            if self.card is not None:
                self.entry.setVisible(not self.card.isHidden())
            self.entry.setEnabled(self.button.isEnabled())
            tip = (self.card.toolTip() if self.card is not None else "") or self.button.toolTip()
            self.entry.setToolTip(tip or self.tooltip)
        except RuntimeError:                            # the card or the entry is gone
            pass

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.EnabledChange, QEvent.ShowToParent, QEvent.HideToParent, QEvent.ToolTipChange):
            self.sync()
        return False


class Shell(QWidget):
    """The left list and the page shown. `host`: the program's window (MainPanel, AcquisitionWindow);
    `home`: its overview page (the first entry)."""

    def __init__(self, host, home, home_title="Overview"):
        super(Shell, self).__init__()
        self.host = host
        self.windows = []                               # the embedded windows, in the order they were opened
        self.fixed = {}                                 # window key -> entry of the list (one per card)
        self.child_rows = {}                            # id(window) -> (row widget, entry) of an opened window
        self.current = None                             # the window shown (None: the overview)
        self.own_windows = set()                        # window keys that stay windows of their own (Analyser page)
        self.page_width = None                          # a page at most this wide unless it needs more (None: fills)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        nav_frame = QFrame()
        nav_frame.setObjectName("nav")
        nav_frame.setFixedWidth(NAV_WIDTH)
        outer = QVBoxLayout(nav_frame)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        holder = QWidget()
        self.nav = QVBoxLayout(holder)
        self.nav.setContentsMargins(6, 6, 6, 8)
        self.nav.setSpacing(1)
        self.nav.addStretch(1)
        scroll.setWidget(holder)
        outer.addWidget(scroll)
        row.addWidget(nav_frame)
        self.stack = QStackedWidget()
        self.home = home
        self.stack.addWidget(home)
        row.addWidget(self.stack, 1)
        self.home_entry = self.add_entry(home_title, None, "The overview")
        self.home_entry.clicked.connect(self.show_home)
        self._checked()

    # ---- the left list -----------------------------------------------------------------------------------
    def _insert(self, widget, index=None):
        """Before the stretch at the end (or at `index`)."""
        self.nav.insertWidget(self.nav.count() - 1 if index is None else index, widget)

    def add_section(self, text):
        title = QLabel(text.upper())
        title.setObjectName("navSection")
        self._insert(title)
        return title

    def add_entry(self, text, key=None, tooltip="", name="navItem"):
        entry = QPushButton(text)
        entry.setObjectName(name)
        entry.setCheckable(True)
        entry.setAutoDefault(False)
        entry.setFocusPolicy(Qt.NoFocus)
        entry.setToolTip(tooltip)
        entry.setProperty("scan_safe", True)          # the list only shows pages: never greyed out by a scan
        self._insert(entry)
        if key:
            self.fixed[key] = entry
        return entry

    def add_card(self, text, card, button, key=None, tooltip=""):
        """An entry that presses the button of a card of the overview (same questions, same locks)."""
        entry = self.add_entry(text, key, tooltip)
        if key is None:
            # no page here (Trend, Jive, Astor: a separate window or program): never checked, so never left blue
            entry.setCheckable(False)
        entry.clicked.connect(lambda _=False: (self._checked(), button.click()))
        entry._follow = _Follow(card, button, entry, tooltip)
        return entry

    def _entry_of(self, window):
        key = getattr(window, "key", None)
        if key in self.fixed:
            return self.fixed[key]
        row = self.child_rows.get(id(window))
        return row[1] if row else None

    def _row_of(self, window):
        key = getattr(window, "key", None)
        if key in self.fixed:
            return self.fixed[key]
        row = self.child_rows.get(id(window))
        return row[0] if row else None

    def _add_child_row(self, window):
        """An entry for a window opened from a page (or a page with no card): below its parent, with x."""
        parent = getattr(window, "parent_window", None)
        top = parent is None or parent is self.host or self._row_of(parent) is None
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        title = getattr(window, "title", None) or window.windowTitle().replace("ANTARES - ", "")
        entry = QPushButton(title)
        entry.setObjectName("navItem" if top else "navChild")
        entry.setCheckable(True)
        entry.setFocusPolicy(Qt.NoFocus)
        entry.setToolTip("%s (opened from %s)" % (title, "this program" if top else self._title(parent)))
        entry.setProperty("scan_safe", True)
        entry.clicked.connect(lambda _=False, w=window: self.show_window(w))
        close = QToolButton()
        close.setObjectName("navClose")
        close.setText("×")
        close.setToolTip("Close this page (sends nothing to the beamline)")
        close.setProperty("scan_safe", True)
        close.clicked.connect(lambda _=False, w=window: self.close_window(w))
        line.addWidget(entry, 1)
        line.addWidget(close)
        if top:
            self._insert(row)
        else:                                           # after the parent and the rows already below it
            index = self.nav.indexOf(self._row_of(parent)) + 1
            below = [w for w in self.windows if w is not window and self._is_below(w, parent)]
            index += len([w for w in below if id(w) in self.child_rows])
            self._insert(row, index)
        self.child_rows[id(window)] = (row, entry)

    def _is_below(self, window, parent):
        while window is not None:
            window = getattr(window, "parent_window", None)
            if window is parent:
                return True
        return False

    @staticmethod
    def _title(window):
        return getattr(window, "title", None) or window.windowTitle().replace("ANTARES - ", "")

    # ---- the pages -------------------------------------------------------------------------------------
    def takes(self, window):
        """Windows of this program are embedded; a panel started alone stays a window."""
        return hasattr(window, "header") and not getattr(window, "standalone", False) and window is not self.host \
            and getattr(window, "key", None) not in self.own_windows

    def embed(self, window):
        window.setWindowFlags(Qt.Widget)
        window.header.embedded()
        self._back_buttons(window)
        window.statusBar().setSizeGripEnabled(False)
        page = window.scroll.widget() if hasattr(window, "scroll") else None
        if page is not None and self.page_width:        # no stretching over the whole screen: as wide as it needs
            page.setMaximumWidth(max(page.minimumSizeHint().width(), min(page.sizeHint().width(), self.page_width)))
        self.stack.addWidget(window)
        self.windows.append(window)
        if getattr(window, "key", None) not in self.fixed:
            self._add_child_row(window)
        self._pause(window)

    def _back_buttons(self, window):
        """A standard push button at the top right of the page (owner, 2026-12-14: a person who does not know the
        list on the left would close the page to go back): "Back" to the overview; on a page opened from another page,
        "<- <that page>" back to it."""
        parent = getattr(window, "parent_window", None)
        if parent is not None and parent is not self.host and parent in self.windows:
            back = QPushButton("\u2190 %s" % self._title(parent))
            back.setToolTip("Back to %s (this page stays open in the list on the left)" % self._title(parent))
            back.clicked.connect(lambda _=False, p=parent: self.show_window(p) if p in self.windows else self.show_home())
        else:
            back = QPushButton("Back")
            back.setToolTip("Back to the overview (this page stays open in the list on the left; it reads nothing "
                            "while it is not shown)")
            back.clicked.connect(self.show_home)
        buttons = [back]
        for button in buttons:
            button.setObjectName("back")                # a standard button, larger (style.SHEET)
            button.setMinimumSize(120, 34)
            button.setFocusPolicy(Qt.NoFocus)
            button.setProperty("scan_safe", True)       # going back is never locked by a scan
            window.header.row.addWidget(button)
        window.back_buttons = buttons

    def show_window(self, window):
        if window not in self.windows:
            return
        previous = self.current
        self.current = window
        if previous is not None and previous is not window and previous in self.windows:
            self._pause(previous)
        self.stack.setCurrentWidget(window)
        self._fit(window)
        if window.isMinimized():                        # minimised as a window before (showMinimized): normal again
            window.setWindowState(Qt.WindowNoState)
        window.show()
        for scope in scopes_in(window):
            scope.set_active(True)
        self._checked()
        self._emergency(getattr(window, "emergency", True))

    def _fit(self, window):
        """The program's window opens only as wide as its pages need (fill_window); a page that needs more makes it
        wider (within the screen), never narrower."""
        page = window.scroll.widget() if hasattr(window, "scroll") else None
        if page is None:
            return
        bar = window.scroll.verticalScrollBar().sizeHint().width()
        need = page.minimumSizeHint().width() + bar + 8
        missing = need - self.stack.width()
        if missing > 0 and self.host.isVisible():
            from PyQt5.QtWidgets import QApplication
            screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
            width = self.host.width() + missing
            if screen is not None:
                width = min(width, screen.width() - 20)
            self.host.resize(width, self.host.height())

    def show_home(self):
        if self.current is not None and self.current in self.windows:
            self._pause(self.current)
        self.current = None
        self.stack.setCurrentWidget(self.home)
        self._checked()
        self._emergency(getattr(self.host, "emergency", True))

    def close_window(self, window):
        try:
            window.close()                              # asks if it must (closeEvent), then forget() below
        except RuntimeError:
            pass

    def forget(self, window):
        """A page was closed (BaseWindow.closeEvent -> AppContext.window_closed)."""
        if window not in self.windows:
            return
        was_current = window is self.current
        self.windows.remove(window)
        row = self.child_rows.pop(id(window), None)
        if row is not None:
            row[0].hide()
            row[0].deleteLater()
        try:
            self.stack.removeWidget(window)
        except RuntimeError:
            pass
        if was_current:
            parent = getattr(window, "parent_window", None)
            self.current = None
            if parent in self.windows:
                self.show_window(parent)
            else:
                self.show_home()
        else:
            self._checked()

    def _pause(self, window):
        for scope in scopes_in(window):
            scope.set_active(False)

    def _checked(self):
        """The entry of the page shown is checked (and only that one); a page open but not shown has a dot."""
        shown = self._entry_of(self.current) if self.current is not None else self.home_entry
        entries = [self.home_entry] + list(self.fixed.values()) + [r[1] for r in self.child_rows.values()]
        opened = {id(self._entry_of(w)) for w in self.windows}
        for entry in entries:
            try:
                entry.setChecked(entry is shown)
                text = entry.text().rstrip(" •")
                entry.setText(text + (" •" if id(entry) in opened and entry is not shown   # open, not shown
                                      and entry.objectName() == "navItem" and entry in self.fixed.values() else ""))
            except RuntimeError:
                pass

    def _emergency(self, flag):
        header = getattr(self.host, "header", None)
        if header is not None:
            if not header.minimumHeight():              # the title bar keeps its height without the buttons
                header.setMinimumHeight(header.sizeHint().height())
            header.stop_all.setVisible(bool(flag))
            header.front_end.setVisible(bool(flag))

    def open_count(self):
        return len(self.windows)

    def scale_cards(self, holder, columns=3, gap=12, ratio=CARD_RATIO):
        """The cards of the overview fill its width (owner, 2026-12-14: no blank space), `columns` a row (owner: 3,
        the main panel's 6 cards in 3 x 2, Data acquisition's 9 in 3 x 3), as high as `ratio` x their width (owner:
        proportional), at least as their text needs. A click on a card opens it: its Open button is hidden and pressed
        (the same questions and locks as before)."""
        holder._scaler = _CardScaler(holder, columns, gap, ratio)


class _CardScaler(QObject):
    def __init__(self, holder, columns, gap, ratio):
        super(_CardScaler, self).__init__(holder)
        self.holder, self.columns, self.gap, self.ratio, self.busy = holder, columns, gap, ratio, False
        self.widths = []                                # the last widths of the holder (a scroll bar that comes and goes)
        self.opens = {}                                 # card -> its (hidden) Open button
        for card in [c for c in holder.findChildren(QFrame) if c.parentWidget() is holder]:
            buttons = [b for b in card.findChildren(QPushButton) if b.objectName() == "command"]
            if not buttons:
                continue
            self.opens[card] = buttons[-1]
            buttons[-1].hide()
            card.setProperty("clickable", True)
            card.setCursor(Qt.PointingHandCursor)
            card.installEventFilter(self)
            card.style().unpolish(card)
            card.style().polish(card)
        holder.installEventFilter(self)

    def cards(self):
        return [c for c in self.holder.findChildren(QFrame) if c.parentWidget() is self.holder and not c.isHidden()]

    def eventFilter(self, obj, event):
        if obj is not self.holder:                      # a card: a click opens it
            if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton \
                    and obj.rect().contains(event.pos()) and obj.isEnabled() and obj in self.opens:
                self.opens[obj].click()
                return True
            return False
        if event.type() in (QEvent.Resize, QEvent.LayoutRequest, QEvent.Show) and not self.busy:
            self.busy = True
            try:
                self.scale()
            finally:
                self.busy = False
        return False

    def scale(self):
        cards = self.cards()
        width = self.holder.width()
        if not cards or width < 200:
            return
        # Wider cards are taller (ratio): a vertical scroll bar appears, the holder gets narrower, the cards shorter,
        # the scroll bar goes, the holder wider... (852 <-> 866 px without end: Qt crashed, Data acquisition opened from
        # the Beamtime Assistant, 2026-12-15). When the width flips between two values a scroll bar apart, the narrower
        # layout is kept: it fits both.
        self.widths = (self.widths + [width])[-4:]
        w = self.widths
        if len(w) >= 3 and w[-1] == w[-3] and w[-1] != w[-2] and abs(w[-1] - w[-2]) <= 40:
            width = min(w[-1], w[-2])
        columns = self.columns
        card_width = (width - self.gap * (columns - 1)) // columns - 1
        heights = []
        for card in cards:
            if card.width() != card_width:
                card.setFixedWidth(card_width)
            heights.append(card.layout().totalHeightForWidth(card_width))
        tallest = max(max(heights), int(card_width * self.ratio))
        for card in cards:
            if card.height() != tallest:
                card.setFixedHeight(tallest)


def fill_window(window, width=1900, height=1030):
    """The program's window in the tab layout: large (the pages were made for windows up to 1560 px wide), within
    the screen."""
    from PyQt5.QtWidgets import QApplication
    screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
    w, h = width, height
    if screen is not None:
        w, h = min(w, screen.width() - 20), min(h, screen.height() - 50)
    window.resize(max(w, 900), max(h, 600))
    window._fitted = window.size()
