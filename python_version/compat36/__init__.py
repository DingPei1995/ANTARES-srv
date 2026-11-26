"""What srv12's Python 3.6 lacks, filled in at start-up.

srv12 runs ``/usr/Local/pyroot/PyTango3Root/bin/python3.6`` (3.6.13, 32 bit, numpy 1.15,
scipy 1.5, matplotlib 3.3, PyTango 9.2, Tk 8.5) and nothing can be installed there.
The converted upstream code (``devtools/port36.py``) is left as upstream wrote it;
the differences at run time are made up for here, once, before anything else is
imported:

``dataclasses``          the official 3.6 backport (``backports/dataclasses.py``, Apache 2.0,
                         Eric V. Smith), put on ``sys.path`` only on Python 3.6.
``http.server.ThreadingHTTPServer``   (3.7+) = ``ThreadingMixIn`` + ``HTTPServer``.

Every entry point (``main.py``, the ``.pyw`` files, ``tests/conftest.py``) calls ``boot()``.
"""
import os
import sys

_BACKPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backports")
_done = False


def boot():
    global _done
    if _done:
        return
    _done = True
    if sys.version_info < (3, 7):
        if _BACKPORTS not in sys.path:
            sys.path.insert(1, _BACKPORTS)
        import http.server
        import socketserver
        if not hasattr(http.server, "ThreadingHTTPServer"):
            class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
                daemon_threads = True
            http.server.ThreadingHTTPServer = ThreadingHTTPServer
