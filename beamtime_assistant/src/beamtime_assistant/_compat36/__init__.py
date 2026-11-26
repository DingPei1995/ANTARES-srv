"""What the Python 3.6 of srv12 / srv11 lacks, filled in when the package is imported (written here, not
converted: see devtools/port36_targets.py, the fix of beamtime_assistant/__init__.py).

``dataclasses``                      the official 3.6 backport, from python_version/compat36/backports
``http.server.ThreadingHTTPServer``  (3.7+) ThreadingMixIn + HTTPServer
``numpy.random.default_rng``         (numpy 1.17+) a RandomState with the Generator names the twin uses
``numpy.trapezoid``                  (numpy 2.0) numpy.trapz
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
BACKPORTS = os.path.join(REPO, "python_version", "compat36", "backports")
_done = False


def boot():
    global _done
    if _done:
        return
    _done = True
    if sys.version_info < (3, 7):
        if os.path.isdir(BACKPORTS) and BACKPORTS not in sys.path:
            sys.path.append(BACKPORTS)
        import http.server
        import socketserver
        if not hasattr(http.server, "ThreadingHTTPServer"):
            class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
                daemon_threads = True
            http.server.ThreadingHTTPServer = ThreadingHTTPServer
    try:
        import numpy as np
    except ImportError:
        return
    if not hasattr(np.random, "default_rng"):
        class _Generator(np.random.RandomState):
            """numpy >= 1.17's Generator names on numpy 1.15's RandomState (other numbers, same law)."""

            def random(self, size=None):
                return self.random_sample(size)

            def integers(self, low, high=None, size=None):
                return self.randint(low, high, size)
        np.random.default_rng = lambda seed=None: _Generator(seed)
    if not hasattr(np, "trapezoid"):
        np.trapezoid = np.trapz
