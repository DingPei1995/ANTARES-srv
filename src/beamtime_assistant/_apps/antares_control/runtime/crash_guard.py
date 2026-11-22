# -*- coding: utf-8 -*-
"""
Keeps the program alive and keeps a trace when something goes wrong.

- Log file logs/app.log (rotating). When started without a console
  (ANTARES.pyw / pythonw) stdout and stderr go to the log too.
- Unhandled exceptions, in the window thread or in a worker thread, are
  logged and shown in the status area; the program keeps running.
  (Without this hook PyQt5 terminates the process on such an exception.)
- faulthandler writes hard crashes (segmentation fault...) to logs/fatal.log.

None of this touches the beamline. The program never sends anything when it
stops, whether it is closed, crashes, or is killed.
"""
import faulthandler
import logging
import logging.handlers
import os
import sys
import threading
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS = os.path.join(ROOT, "logs")
_fatal_file = None
_listeners = []


class _LogStream(object):
    """File-like object that sends print() output to the log."""

    def __init__(self, level):
        self.level = level

    def write(self, text):
        text = text.rstrip()
        if text:
            logging.getLogger("antares.output").log(self.level, text)

    def flush(self):
        pass


def setup_logging(name="app"):
    global _fatal_file
    os.makedirs(LOGS, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        os.path.join(LOGS, name + ".log"), maxBytes=2000000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stdout is None or sys.stderr is None:        # pythonw: there is no console
        sys.stdout, sys.stderr = _LogStream(logging.INFO), _LogStream(logging.ERROR)
    try:
        _fatal_file = open(os.path.join(LOGS, "fatal.log"), "a")
        faulthandler.enable(_fatal_file)
    except (OSError, ValueError):
        pass
    logging.getLogger("antares").info("---- start (pid %d) ----", os.getpid())


def on_error(callback):
    """callback(short_text) is called for every unhandled exception."""
    _listeners.append(callback)


def _report(kind, exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    logging.getLogger("antares.crash").error("Unhandled exception (%s)\n%s", kind, text)
    short = "%s: %s" % (getattr(exc_type, "__name__", exc_type), exc)
    for callback in list(_listeners):
        try:
            callback(short)
        except Exception:
            pass


def install():
    def main_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        _report("window thread", exc_type, exc, tb)

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            _report("thread %s" % getattr(args.thread, "name", "?"), args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = main_hook
    if hasattr(threading, "excepthook"):               # Python >= 3.8
        threading.excepthook = thread_hook
