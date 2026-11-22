"""The workbench's side of the link with ARPES viewer's windows.

ARPES viewer runs as its own program (viewer_app.py). Its SPEM and map windows carry the Beamtime Assistant's
buttons (Go to the red target, Line -> SRn, Cursor -> lens axis) and its tool panel the Beamtime Assistant's AI
assistant panel (viewer_side.py); a button sends one request here, and the workbench, which holds the plate, the
stage model and Main Chamber Positions, answers it.

One local TCP connection per request (127.0.0.1, a random port, a token), one JSON line each way:

    -> {"token": ..., "action": "goto", "path": ..., "x": ..., "y": ...}
    <- {"ok": true, "html": ..., "summary": ...}        or  {"ok": false, "error": ...}

The port and token reach ARPES viewer through the environment variable BTA_WORKBENCH ("host:port:token"), set
before ARPES viewer is started. A request is answered without asking ARPES viewer anything back (it waits for the
answer).
"""
from __future__ import annotations

import json
import os
import secrets

from PyQt5 import QtNetwork

from ._qt import QtCore

ENV = "BTA_WORKBENCH"


class WorkbenchServer(QtCore.QObject):
    """Answers ARPES viewer's requests with `handler(request: dict) -> dict` (in the Qt main thread)."""

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.token = secrets.token_hex(16)
        self.server = QtNetwork.QTcpServer(self)
        self.server.newConnection.connect(self._accept)
        if not self.server.listen(QtNetwork.QHostAddress.LocalHost, 0):
            raise RuntimeError("The workbench could not listen for ARPES viewer: " + self.server.errorString())
        self.port = int(self.server.serverPort())
        os.environ[ENV] = f"127.0.0.1:{self.port}:{self.token}"   # inherited by ARPES viewer when it starts

    def _accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.setProperty("buffer", b"")
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)

    def _read(self, sock):
        buf = bytes(sock.property("buffer") or b"") + bytes(sock.readAll())
        if b"\n" not in buf:
            sock.setProperty("buffer", buf)
            return
        line = buf.split(b"\n", 1)[0]
        sock.setProperty("buffer", b"")
        reply = self.answer(line)
        sock.write(json.dumps(reply).encode("utf-8") + b"\n")
        sock.flush()
        sock.disconnectFromHost()

    def answer(self, line: bytes) -> dict:
        try:
            request = json.loads(line.decode("utf-8"))
        except ValueError:
            return {"ok": False, "error": "not a JSON request"}
        if not isinstance(request, dict) or request.get("token") != self.token:
            return {"ok": False, "error": "wrong token: this ARPES viewer was not started by this workbench"}
        try:
            out = self.handler({k: v for k, v in request.items() if k != "token"})
        except Exception as exc:                                 # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return dict(out, ok=out.get("ok", True))

    def close(self):
        self.server.close()
        if os.environ.get(ENV, "").endswith(self.token):
            os.environ.pop(ENV, None)
