# -*- coding: utf-8 -*-
"""
The Data viewer of the Data acquisition program, on srv12 / srv11: the live window of the ARPES viewer of
this repository (beamtime_assistant/arpes_viewer), alone: the ARPES viewer's main window stays hidden until
the live window's "ARPES viewer..." button shows it, and the program ends with the live window.

    ARPES_viewer.py --live <python_version>/scan_results/_live --pc-root <python_version> [--bind=<id>|<title>]

Its live window follows the running scan (progress, log, the cut of every point with the viewer's
cursor, EDC and MDC, the constant-energy map or the SPEM image as the points arrive) and puts a
scan, running or saved (scan_results/*.json), in the viewer's dataset list, where every tool of
the ARPES viewer works on it. The scan windows talk to it as upstream's Data viewer
(runtime/single_instance.py, program "viewer": bind / close / show).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARPES_VIEWER = os.path.join(os.path.dirname(ROOT), "beamtime_assistant", "arpes_viewer", "ARPES_viewer.py")
LIVE_DIR = os.path.join(ROOT, "scan_results", "_live")


def command(bind=None):
    args = [sys.executable, ARPES_VIEWER, "--live", LIVE_DIR, "--pc-root", ROOT]
    if bind:
        args.append("--bind=" + bind)
    return args


def launch(bind=None):
    """Replace this process by the ARPES viewer in live mode (does not return)."""
    if not os.path.exists(ARPES_VIEWER):
        raise SystemExit("The ARPES viewer is not where it should be: %s" % ARPES_VIEWER)
    os.makedirs(LIVE_DIR, exist_ok=True)
    os.chdir(os.path.dirname(ARPES_VIEWER))
    os.execv(sys.executable, command(bind))
