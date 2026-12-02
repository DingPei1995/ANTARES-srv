# -*- coding: utf-8 -*-
"""Start another program of the interface as a separate process (its own memory)."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSED_ON = ("--simulate", "--tango", "--read-only")


def start(script, argv=()):
    """script: file name in the python_control folder, e.g. "Data_Viewer.pyw". Raises OSError.
    If that program is already running, the new process only brings it to the front and exits."""
    args = [sys.executable, os.path.join(ROOT, script)] + [a for a in (argv or []) if a in PASSED_ON or a.startswith("--bind=")]
    subprocess.Popen(args, cwd=ROOT, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
