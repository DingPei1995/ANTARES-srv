# -*- coding: utf-8 -*-
"""
One copy of each program (srv12 version: a Unix socket instead of Qt's QLocalServer).

Every program of the interface (main panel, Data acquisition, Data viewer, a panel started
alone from the apps folder) owns a local server named after it. Starting the same program a
second time finds that server, asks the first copy to come to the front, and exits.

    guard = claim("acquisition")      None: another copy is running and was brought forward
    guard.on_message = function(text)  called in the first copy (window thread, through
                                       guard.pump(), which ui/app.py calls): "show", "open:<panel id>"

    ask("main", "open:vacuum")         True if the main panel is running and received the message

Linux: an abstract Unix socket (nothing on disk, nothing on the network), per user.
"""
import getpass
import logging
import queue
import socket
import sys
import threading

log = logging.getLogger("antares.single")


def _name(kind):
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return "antares-python-%s-%s" % (user, kind)


def _address(kind):
    if sys.platform.startswith("linux"):
        return "\0" + _name(kind)                       # abstract namespace: no socket file
    import os
    import tempfile
    return os.path.join(tempfile.gettempdir(), _name(kind) + ".sock")


def ask(kind, message="show", timeout_ms=400):
    """Send a message to the running copy of `kind`. False if there is none."""
    if not hasattr(socket, "AF_UNIX"):
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout_ms / 1000.0)
    try:
        s.connect(_address(kind))
        s.sendall(message.encode("utf-8"))
        return True
    except (OSError, socket.timeout):
        return False
    finally:
        s.close()


class Guard(object):
    def __init__(self, kind):
        self.kind, self.on_message = kind, None
        self._queue = queue.Queue()
        self._server = None
        if not hasattr(socket, "AF_UNIX"):
            return
        address = _address(kind)
        if not address.startswith("\0"):
            import os
            try:
                os.remove(address)                      # a socket file left by a crash
            except OSError:
                pass
        try:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(address)
            server.listen(4)
            self._server = server
            threading.Thread(target=self._serve, daemon=True).start()
        except OSError as exc:
            log.warning("single-instance server not started for %s: %s", kind, exc)

    def _serve(self):
        while self._server is not None:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            try:
                conn.settimeout(0.5)
                chunks = []
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
            except (OSError, socket.timeout):
                pass
            finally:
                conn.close()
            text = b"".join(chunks).decode("utf-8", "replace").strip() or "show"
            log.info("%s: message from a second start: %s", self.kind, text)
            self._queue.put(text)

    def pump(self):
        """Deliver the waiting messages (window thread)."""
        while True:
            try:
                text = self._queue.get_nowait()
            except queue.Empty:
                return
            if self.on_message is not None:
                try:
                    self.on_message(text)
                except Exception:
                    log.exception("single-instance message failed")

    def close(self):
        server, self._server = self._server, None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass


def claim(kind):
    """The guard of this program, or None when another copy is already running (it was asked to show)."""
    if ask(kind, "show"):
        return None
    return Guard(kind)


def bring_to_front(window):
    """Show, un-minimise and raise a window (a Tk Toplevel)."""
    if window is None:
        return
    try:
        window.deiconify()
        window.lift()
        window.focus_force()
    except Exception:
        pass
