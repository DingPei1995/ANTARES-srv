"""The workbench's side of the link with ARPES viewer's windows.

ARPES viewer runs as its own program (viewer_app.py). Its SPEM and map windows carry the Beamtime Assistant's
buttons (Cursor -> Targets & positions, Line -> SRn, Cursor -> lens axis) and its tool panel the Beamtime Assistant's AI
assistant panel (viewer_side.py); a button sends one request here, and the workbench, which holds the plate, the
stage model and Motor positions, answers it.

One local TCP connection per request (127.0.0.1, a random port, a token), one JSON line each way:

    -> {"token": ..., "action": "goto", "path": ..., "x": ..., "y": ...}
    <- {"ok": true, "html": ..., "summary": ...}        or  {"ok": false, "error": ...}

The port and token reach ARPES viewer through the environment variable BTA_WORKBENCH ("host:port:token"), set
before ARPES viewer is started, and the Beamtime Assistant's MCP server (agent/server.py, started by the AI app)
through the link file (agent/link.py, in the user's folder). A request is answered without asking ARPES viewer
anything back (it waits for the answer). A handler may return `Slow(work)`: `work()` then runs in a thread (an
agent's tool that waits for the person) and its answer is sent when it is done.
"""
from __future__ import annotations

import json
import os
import secrets
import threading

from PyQt5 import QtNetwork

from ._qt import QtCore, Signal
from ..agent import link as link_file

ENV = "BTA_WORKBENCH"


class Slow:
    """A request answered from a thread: `work()` returns the answer (a dict)."""

    def __init__(self, work):
        self.work = work


class WorkbenchServer(QtCore.QObject):
    """Answers requests with `handler(request: dict) -> dict | Slow` (in the Qt main thread)."""
    finished = Signal(object, object)                     # (socket, answer) from a Slow request's thread

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.finished.connect(self._send)
        self.token = secrets.token_hex(16)
        self.server = QtNetwork.QTcpServer(self)
        self.server.newConnection.connect(self._accept)
        if not self.server.listen(QtNetwork.QHostAddress.LocalHost, 0):
            raise RuntimeError("The workbench could not listen for ARPES viewer: " + self.server.errorString())
        self.port = int(self.server.serverPort())
        os.environ[ENV] = f"127.0.0.1:{self.port}:{self.token}"   # inherited by ARPES viewer when it starts
        link_file.write("127.0.0.1", self.port, self.token)        # for the MCP server an AI app starts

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
        if isinstance(reply, Slow):
            work = reply.work

            def run():
                try:
                    out = work()
                    out = dict(out, ok=out.get("ok", True))
                except Exception as exc:                     # noqa: BLE001
                    out = {"ok": False, "error": str(exc)}
                self.finished.emit(sock, out)
            threading.Thread(target=run, daemon=True).start()
            return
        self._send(sock, reply)

    def _send(self, sock, reply):
        try:
            sock.write(json.dumps(reply, default=str).encode("utf-8") + b"\n")
            sock.flush()
            sock.disconnectFromHost()
        except RuntimeError:                                 # the client went away meanwhile
            pass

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
        if isinstance(out, Slow):
            return out
        if not isinstance(out, dict):
            return {"ok": False, "error": f"invalid handler response: {type(out).__name__}"}
        return dict(out, ok=out.get("ok", True))

    def close(self):
        self.server.close()
        link_file.remove(self.token)
        if os.environ.get(ENV, "").endswith(self.token):
            os.environ.pop(ENV, None)
