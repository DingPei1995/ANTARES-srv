# -*- coding: utf-8 -*-
"""
One copy of each program.

Every program of the interface (main panel, Data acquisition, Data viewer, a panel started
alone from the apps folder) owns a local server named after it. Starting the same program a
second time finds that server, asks the first copy to come to the front, and exits.

    guard = claim("acquisition")      None: another copy is running and was brought forward
    guard.on_message = function(text)  called in the first copy: "show", or "open:<panel id>"

    ask("main", "open:vacuum")         True if the main panel is running and received the message

Local servers are named pipes on Windows and local sockets elsewhere: nothing goes on the network.
"""
import getpass
import logging

from PyQt5.QtCore import QObject
from PyQt5.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger("antares.single")


def _name(kind):
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return "antares-python-%s-%s" % (user, kind)


def ask(kind, message="show", timeout_ms=400, desktop=None):
    """Send a message to the running copy of `kind`. False if there is none. The message carries the virtual
    desktop of the asker (`desktop`, else ANTARES_DESKTOP of this process): a window it opens goes there."""
    from . import desktop as desktops
    if desktop is None:
        desktop = desktops.from_environment()
    if desktop is not None:
        message = "%s\n@desktop=%d" % (message, desktop)
    socket = QLocalSocket()
    socket.connectToServer(_name(kind))
    if not socket.waitForConnected(timeout_ms):
        return False
    socket.write(message.encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(timeout_ms)
    socket.disconnectFromServer()
    return True


class Guard(QObject):
    def __init__(self, kind):
        super(Guard, self).__init__()
        self.kind, self.on_message = kind, None
        self.desktop = None                             # virtual desktop of the asker of the last message
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._connection)
        QLocalServer.removeServer(_name(kind))          # a socket file left by a crash (no effect on Windows)
        if not self.server.listen(_name(kind)):
            log.warning("single-instance server not started for %s: %s", kind, self.server.errorString())

    def _connection(self):
        socket = self.server.nextPendingConnection()
        if socket is None:
            return
        if socket.bytesAvailable() or socket.waitForReadyRead(500):
            text = bytes(socket.readAll()).decode("utf-8", "replace").strip()
        else:
            text = "show"
        socket.disconnectFromServer()
        self.desktop = None
        lines = text.split("\n")
        if len(lines) > 1 and lines[-1].startswith("@desktop="):
            try:
                self.desktop = int(lines[-1][9:])
            except ValueError:
                pass
            text = "\n".join(lines[:-1]).strip()
        log.info("%s: message from a second start: %s (desktop %s)", self.kind, text, self.desktop)
        if self.on_message is not None:
            try:
                self.on_message(text or "show")
            except Exception:
                log.exception("single-instance message failed")

    def close(self):
        self.server.close()


def claim(kind):
    """The guard of this program, or None when another copy is already running (it was asked to show)."""
    if ask(kind, "show"):
        return None
    return Guard(kind)


def bring_to_front(window):
    """Show, un-minimise and raise a window."""
    if window is None:
        return
    from PyQt5.QtCore import Qt
    window.setWindowState((window.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
    window.show()
    window.raise_()
    window.activateWindow()
