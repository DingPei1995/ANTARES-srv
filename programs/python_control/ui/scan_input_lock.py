# -*- coding: utf-8 -*-
"""
While a scan runs, nothing that could change it can be touched (owner, 2026-12-03): every field, choice, table and
button of the Data acquisition windows is greyed out and keeps what was typed; only the STOP buttons (STOP, STOP
SCAN, Stop test, STOP ALL MOTORS, CLOSE FRONT END), Pause / Resume, and the buttons that only show something (open a
window, the Data viewer, the dry-run list) stay usable. When the scan ends, everything comes back as it was.

A widget stays usable when it has the property "scan_safe" (mark_safe()). The lock looks at the windows of the
Data acquisition program (ctx.main and ctx.windows) a few times a second: a window opened during the scan is greyed
out too, and a widget a page enables again during the scan is greyed out again. Between two looks such a widget
would be usable for a moment (owner, 2026-12-14: a drop-down of the analyser settings still turned with the wheel):
every locked widget also gets an event filter that swallows the mouse, wheel and key events while the lock is on.
A scan of ANOTHER Data acquisition program (the other server, the Assistant: the shared scan lock, read every 2 s)
locks this program the same way (owner, 2026-12-14).
"""
from PyQt5.QtCore import QEvent, QObject, QTimer
from PyQt5.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox,
                             QLineEdit, QPlainTextEdit, QTextEdit, QWidget)

BUSY = ("running", "paused", "stopping")
OTHER_EVERY_S = 2.0                                     # the shared scan lock of the other programs: read this often
BLOCKED = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.Wheel,
           QEvent.KeyPress, QEvent.KeyRelease, QEvent.ContextMenu)
INPUTS = (QLineEdit, QAbstractSpinBox, QComboBox, QAbstractButton, QAbstractSlider, QAbstractItemView, QPlainTextEdit,
          QTextEdit)


def mark_safe(*widgets):
    """These widgets stay usable during a scan (STOP, Pause / Resume, buttons that only open or show something)."""
    for widget in widgets:
        if widget is not None:
            widget.setProperty("scan_safe", True)
    return widgets[0] if len(widgets) == 1 else widgets


def _is_input(widget):
    if not isinstance(widget, INPUTS) or widget.property("scan_safe"):
        return False
    if isinstance(widget, (QPlainTextEdit, QTextEdit)):
        return not widget.isReadOnly()                  # a log stays readable (and scrollable)
    if isinstance(widget, QAbstractItemView):
        return widget.editTriggers() != QAbstractItemView.NoEditTriggers
    if isinstance(widget, QLineEdit):
        return not widget.isReadOnly()
    if type(widget).__name__ in ("QTabBar", "QScrollBar"):
        return False
    return True


class ScanInputLock(QObject):
    """One per Data acquisition program."""

    def __init__(self, ctx, parent=None, period_ms=300):
        super(ScanInputLock, self).__init__(parent)
        self.ctx, self.locked, self.disabled = ctx, False, []
        self.filtered = set()                           # id() of the widgets that carry this filter
        self.other, self._other_at = None, 0.0          # the scan of another program (scans.other_scan), read every 2 s
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(period_ms)

    def windows(self):
        out = [self.ctx.main] if getattr(self.ctx, "main", None) is not None else []
        out += [w for w in getattr(self.ctx, "windows", {}).values() if w is not None and w not in out]
        return out

    def tick(self):
        scans = getattr(self.ctx, "scans", None)
        busy = scans is not None and scans.status()["state"] in BUSY
        if scans is not None and not busy:
            import time
            if time.time() - self._other_at >= OTHER_EVERY_S:
                self._other_at = time.time()
                try:
                    self.other = scans.other_scan()
                except Exception:                       # noqa: BLE001 (home folder not readable a moment)
                    self.other = None
            busy = self.other is not None
        if busy:
            self.lock()
        elif self.locked:
            self.unlock()

    def lock(self):
        """Grey out every input of every window (again: windows opened since, widgets enabled again)."""
        self.locked = True
        for window in self.windows():
            try:
                widgets = window.findChildren(QWidget)
            except RuntimeError:                        # window deleted
                continue
            for widget in widgets:
                try:
                    if _is_input(widget) and id(widget) not in self.filtered:
                        widget.installEventFilter(self)     # no input at all while locked, even if enabled again
                        self.filtered.add(id(widget))
                        widget.destroyed.connect(lambda _=None, key=id(widget): self.filtered.discard(key))
                    if widget.isEnabled() and _is_input(widget):
                        widget.setEnabled(False)
                        self.disabled.append(widget)
                except RuntimeError:
                    pass

    def eventFilter(self, obj, event):
        """While the lock is on, a locked input gets no mouse, wheel or key event (a page may have enabled it)."""
        return self.locked and event.type() in BLOCKED

    def unlock(self):
        """The scan ended: the widgets greyed out by the lock come back (the values typed are unchanged)."""
        self.locked = False
        for widget in self.disabled:
            try:
                widget.setEnabled(True)
            except RuntimeError:                        # deleted meanwhile
                pass
        self.disabled = []
        self.refresh_pages()

    def refresh_pages(self):
        """The pages set their own buttons again (Start ... from the scan state)."""
        scans = getattr(self.ctx, "scans", None)
        if scans is None:
            return
        status = scans.status()
        for window in self.windows():
            try:
                panels = [w for w in window.findChildren(QWidget) if hasattr(w, "show_status")]
            except RuntimeError:
                continue
            for panel in panels:
                try:
                    panel.show_status(status)
                except Exception:                       # noqa: BLE001 (a page closing)
                    pass
