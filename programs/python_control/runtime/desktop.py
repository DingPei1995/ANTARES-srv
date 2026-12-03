# -*- coding: utf-8 -*-
"""
Virtual desktops (workspaces) of the Linux servers: a new window goes to the desktop of the window that asked for
it, not to the desktop the person is looking at when it appears.

srv11 / srv12 have several desktops. A window that appears a few seconds after the click (the Data viewer started
at the start of a scan, Motor positions opened by the main panel for the Beamtime Assistant) was put by the window
manager on the desktop shown at that moment, often another one. Here (EWMH, X11 only; nothing on Windows, Wayland
or offscreen):

    of(widget)               the desktop of a shown window (None if unknown)
    place(window, desktop)   put a window on that desktop (desktop None: ANTARES_DESKTOP of this process, if any)
    environment(widget)      os.environ + ANTARES_DESKTOP = the desktop of widget, for a program started from it

A program started with ANTARES_DESKTOP puts its first window there; a message to a running program (single_instance)
carries the desktop of the asker, and the window it opens goes there.
"""
import ctypes
import ctypes.util
import logging
import os

log = logging.getLogger("antares.desktop")
ENV = "ANTARES_DESKTOP"
_x11 = None
_display = None


def _lib():
    """libX11 and a connection to the display, or (None, None) when not on X11."""
    global _x11, _display
    if _display is not None:
        return _x11, _display
    try:
        from PyQt5.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "xcb" or not os.environ.get("DISPLAY"):
            return None, None
        name = ctypes.util.find_library("X11")
        if not name:
            return None, None
        x11 = ctypes.cdll.LoadLibrary(name)
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long,
                                           ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
                                           ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                           ctypes.POINTER(ctypes.c_void_p)]
        x11.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XFree.argtypes = [ctypes.c_void_p]
        display = x11.XOpenDisplay(None)
        if not display:
            return None, None
        _x11, _display = x11, display
    except Exception as exc:                            # no X11: windows stay where the window manager puts them
        log.info("virtual desktops not handled: %s", exc)
        return None, None
    return _x11, _display


def _atom(x11, display, name):
    return x11.XInternAtom(display, name.encode("ascii"), 0)


def _cardinal(window_id, name):
    x11, display = _lib()
    if x11 is None:
        return None
    actual, fmt, count, after, data = (ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(),
                                       ctypes.c_void_p())
    status = x11.XGetWindowProperty(display, window_id, _atom(x11, display, name), 0, 1, 0, 6,      # 6 = CARDINAL
                                    ctypes.byref(actual), ctypes.byref(fmt), ctypes.byref(count),
                                    ctypes.byref(after), ctypes.byref(data))
    if status != 0 or not data.value:
        return None
    try:
        if count.value < 1 or fmt.value != 32:
            return None
        return int(ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[0]) & 0xFFFFFFFF
    finally:
        x11.XFree(data)


def current():
    """The desktop shown now, or None."""
    x11, display = _lib()
    return None if x11 is None else _cardinal(x11.XDefaultRootWindow(display), "_NET_CURRENT_DESKTOP")


def of(widget):
    """The desktop of a shown window (its top-level window), else the desktop shown now; None if unknown."""
    try:
        if widget is None:
            return current()
        top = widget.window()
        if not top.isVisible():
            return current()
        value = _cardinal(int(top.winId()), "_NET_WM_DESKTOP")
        if value is None or value == 0xFFFFFFFF:            # sticky (all desktops): use the one shown
            return current()
        return value
    except Exception:
        return None


def from_environment():
    try:
        return int(os.environ[ENV])
    except (KeyError, ValueError):
        return None


def environment(widget):
    """Environment for a program started from `widget`: its first window opens on widget's desktop."""
    env = dict(os.environ)
    number = of(widget)
    if number is not None:
        env[ENV] = str(number)
    return env


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


class _Event(ctypes.Union):
    _fields_ = [("client", _ClientMessage), ("pad", ctypes.c_long * 24)]


def _move(window_id, number):
    x11, display = _lib()
    if x11 is None:
        return
    atom = _atom(x11, display, "_NET_WM_DESKTOP")
    value = ctypes.c_ulong(number)
    x11.XChangeProperty(display, window_id, atom, 6, 32, 0, ctypes.byref(value), 1)   # before the WM manages it
    event = _Event()
    event.client.type = 33                                                            # ClientMessage
    event.client.send_event = 1
    event.client.window = window_id
    event.client.message_type = atom
    event.client.format = 32
    event.client.data[0] = number
    event.client.data[1] = 2                                                          # source: a pager / tool
    x11.XSendEvent(display, x11.XDefaultRootWindow(display), 0, (1 << 19) | (1 << 20), ctypes.byref(event))
    x11.XFlush(display)


def place(window, number=None):
    """Put `window` (shown, or about to be) on desktop `number` (None: ANTARES_DESKTOP, if set). Done at once and
    again a moment later, after the window manager has taken the new window."""
    if number is None:
        number = from_environment()
    if number is None or window is None:
        return
    try:
        from PyQt5.QtCore import QTimer
        window_id = int(window.winId())
    except Exception:
        return
    if _lib()[0] is None:
        return

    window._antares_desktop = number                   # a later place() of the same window wins

    def again():
        try:
            target = getattr(window, "_antares_desktop", number)
            if window.isVisible() and of(window) != target:
                _move(int(window.winId()), target)
        except RuntimeError:                            # the window was closed meanwhile
            pass
    try:
        _move(window_id, number)
        QTimer.singleShot(300, again)
        QTimer.singleShot(1200, again)
    except Exception as exc:
        log.info("window not moved to desktop %s: %s", number, exc)
