"""
ui/common/placement.py
======================
Viewer windows open where they were last put.

The first time a kind of viewer opens (a cut, a map, a SPEM map and its
spectrum...) it goes where the system puts it -- the centre of the screen --
or where its opener asks (a SPEM spectrum to the right of its map, kept on
the screen). Once a window of that kind has been moved, the next one of the
kind opens at the place it was moved to, so a person whose screens do not
suit the default drags it once rather than every time.

Positions (the top-left corner of the window frame, by window class) are
kept in ``window_positions.json`` in the program's settings folder. One that
is no longer on any screen (a monitor unplugged) is ignored. A window opened
while another of its kind is still at the remembered place is shifted down
and right, so it does not hide it.
"""
from __future__ import annotations

import json
import os

__all__ = ["path", "remembered", "remember", "place", "track", "forget"]

FILE_NAME = "window_positions.json"
#: the shift of a window opened onto another of its kind
CASCADE = 30
_positions = None          # the file's contents, read once
_read_from = None          # ... from this file


def path() -> str:
    folder = os.environ.get("ARPES_VIEWER_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".arpes_viewer")
    return os.path.join(folder, FILE_NAME)


def _load() -> dict:
    global _positions, _read_from
    if _positions is None or _read_from != path():
        _read_from = path()
        try:
            with open(path(), encoding="utf-8") as f:
                data = json.load(f)
            _positions = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _positions = {}
    return _positions


def _save():
    try:
        os.makedirs(os.path.dirname(path()), exist_ok=True)
        with open(path(), "w", encoding="utf-8") as f:
            json.dump(_load(), f, indent=1, sort_keys=True)
    except OSError:
        pass


def key_of(window) -> str:
    return getattr(window, "placement_key", None) or type(window).__name__


def remembered(key: str):
    """``(x, y)`` last stored for ``key``, or None."""
    value = _load().get(key)
    try:
        x, y = value
        return int(x), int(y)
    except (TypeError, ValueError):
        return None


def remember(key: str, x: int, y: int, write: bool = True):
    _load()[key] = [int(x), int(y)]
    if write:
        _save()


def forget(key: str | None = None):
    """Drop one kind's position, or (``None``) all of them."""
    global _positions
    if key is None:
        _positions = {}
    else:
        _load().pop(key, None)
    _save()


def _on_a_screen(x: int, y: int) -> bool:
    """Whether the title bar near ``(x, y)`` is on some screen."""
    from PyQt5.QtCore import QPoint
    from PyQt5.QtGui import QGuiApplication
    return QGuiApplication.screenAt(QPoint(x + 60, y + 12)) is not None


def keep_on_screen(window, x: int, y: int, near=None):
    """``(x, y)`` moved so that ``window``'s frame fits the available area of
    the screen at ``near`` (default: at ``(x, y)``, else the primary one),
    as far as it can."""
    from PyQt5.QtCore import QPoint
    from PyQt5.QtGui import QGuiApplication
    near = near or QPoint(x, y)
    # a point just off the right of a screen (a window to the right of
    # another): the screen just left of it
    screen = (QGuiApplication.screenAt(near)
              or QGuiApplication.screenAt(QPoint(near.x() - 40, near.y() + 12))
              or QGuiApplication.primaryScreen())
    if screen is None:
        return x, y
    area = screen.availableGeometry()
    frame = window.frameGeometry()
    width, height = frame.width(), frame.height()
    x = min(x, area.right() + 1 - width)
    y = min(y, area.bottom() + 1 - height)
    return max(x, area.left()), max(y, area.top())


def _others_at(window, x: int, y: int) -> bool:
    from PyQt5.QtWidgets import QApplication
    key = key_of(window)
    for other in QApplication.topLevelWidgets():
        if other is window or key_of(other) != key:
            continue
        try:
            if other.isVisible() and other.frameGeometry().topLeft().x() == x \
                    and other.frameGeometry().topLeft().y() == y:
                return True
        except RuntimeError:
            continue
    return False


def place(window, default=None) -> bool:
    """Move ``window`` (about to be shown for the first time) to where its
    kind was last put; failing that to ``default`` (a QPoint, kept on the
    screen), failing that leave it where the system puts it. Returns True if
    it was moved."""
    target = remembered(key_of(window))
    if target is not None and not _on_a_screen(*target):
        target = None
    if target is None:
        if default is None:
            return False
        target = keep_on_screen(window, default.x(), default.y(), near=default)
    x, y = target
    for _ in range(20):
        if not _others_at(window, x, y):
            break
        x, y = x + CASCADE, y + CASCADE
    window.move(x, y)
    return True


class _Tracker:
    """Records where a window is moved by the person, after it is placed."""

    def __init__(self):
        from PyQt5.QtCore import QObject, QEvent, QTimer, Qt

        class Filter(QObject):
            def __init__(self):
                super().__init__()
                self.timer = QTimer(self)
                self.timer.setSingleShot(True)
                self.timer.setInterval(600)
                self.timer.timeout.connect(_save)

            def eventFilter(self, obj, event):        # noqa: N802 (Qt's name)
                if event.type() == QEvent.Move and obj.isVisible() \
                        and getattr(obj, "_placement_done", False) \
                        and not obj.testAttribute(Qt.WA_DontShowOnScreen) \
                        and not obj.isMaximized() and not obj.isFullScreen() \
                        and not getattr(obj, "_placement_moving", False):
                    corner = obj.frameGeometry().topLeft()
                    remember(key_of(obj), corner.x(), corner.y(), write=False)
                    self.timer.start()
                return False

        self.filter = Filter()


_tracker = None


def track(window, default=None):
    """Call from ``window``'s ``showEvent``: on its first showing, place it
    (:func:`place`) and from then on record where it is moved."""
    global _tracker
    if getattr(window, "_placement_done", False):
        return
    from PyQt5.QtCore import Qt
    if window.testAttribute(Qt.WA_DontShowOnScreen):
        return                      # an agent's off-screen window: not yet
    window._placement_moving = True
    try:
        place(window, default)
    finally:
        window._placement_moving = False
    window._placement_done = True
    if _tracker is None:
        _tracker = _Tracker()
    window.installEventFilter(_tracker.filter)
