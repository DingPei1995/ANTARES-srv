# -*- coding: utf-8 -*-
"""Double-click to open the Data viewer (no console window).

A program of its own: it only reads files (the live file of the running scan and the saved
results in scan_results/), never Tango, and its memory is separate from the control windows,
so that large data cannot slow them down. Messages go to logs/app_viewer.log."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch  # noqa: E402

launch("viewer", sys.argv[1:])
