# -*- coding: utf-8 -*-
"""Double-click to open the Data acquisition program (no console window).

It is a program of its own: its memory, its readings and its scans are
independent of the main panel (ANTARES.pyw). Either can be open without the other.
Messages go to logs/app_acquisition.log. Settings: config/settings.json,
config/acquisition.json."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch  # noqa: E402

launch("acquisition", sys.argv[1:])
