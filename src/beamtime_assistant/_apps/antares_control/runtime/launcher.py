# -*- coding: utf-8 -*-
"""
Used by the .pyw launchers (double-click, no console window).

    from runtime.launcher import launch
    launch("main")          or launch("vacuum"), launch("acquisition")...

If the program cannot even start, there is no console to print on: the error
goes to logs/startup_error.log and a message box is shown.
"""
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def launch(kind, argv=None):
    """argv: extra options as on the command line of main.py, e.g. ["--tango", "--read-only"]."""
    os.chdir(ROOT)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    try:
        from ui.app import run
        sys.exit(run(kind, list(argv or [])))
    except SystemExit:
        raise
    except BaseException as exc:
        try:
            os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
            with open(os.path.join(ROOT, "logs", "startup_error.log"), "a") as fh:
                fh.write(traceback.format_exc() + "\n")
        except OSError:
            pass
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, "The ANTARES interface could not start.\n\n%s: %s\n\nSee logs\\startup_error.log" % (
                    type(exc).__name__, exc), "ANTARES interface", 0x10)
        except Exception:
            pass
        sys.exit(1)
