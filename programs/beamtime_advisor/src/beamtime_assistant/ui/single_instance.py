"""One main panel at a time: double-clicking the program again brings the open one to the front.

The first instance listens on a local socket named after the program and the user (`QLocalServer`); a second one
connects to it, asks it to show itself and ends. A server left behind by a crash does not answer (the connection is
refused), so it is removed and replaced.
"""
from __future__ import annotations

import getpass

from PyQt5 import QtNetwork

from ._qt import QtCore, Signal


def server_name(key: str = "main") -> str:
    try:
        user = getpass.getuser()
    except Exception:                                          # noqa: BLE001
        user = "user"
    return f"antares-beamtime-assistant-{key}-{user}"


def show_running(key: str = "main", timeout_ms: int = 1500) -> bool:
    """Ask the instance that is already open to come to the front. False if none answers."""
    sock = QtNetwork.QLocalSocket()
    sock.connectToServer(server_name(key))
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(b"show\n")
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


class Guard(QtCore.QObject):
    """The open instance's side: `show_requested` is emitted whenever another start asks for it."""
    show_requested = Signal()

    def __init__(self, key: str = "main", parent=None):
        super().__init__(parent)
        self.name = server_name(key)
        QtNetwork.QLocalServer.removeServer(self.name)        # a left-over of a crash; nobody answered above
        self.server = QtNetwork.QLocalServer(self)
        self.server.newConnection.connect(self._accept)
        self.listening = self.server.listen(self.name)

    def _accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)

    def _read(self, sock):
        if bytes(sock.readAll()).startswith(b"show"):
            self.show_requested.emit()

    def close(self):
        self.server.close()
