#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ANTARES hardware interface, started from a terminal (keeps a console).

    python main.py                       main panel
    python main.py --module vacuum       one panel alone (vacuum, prep, source, optics, chamber,
                                         trend, homing, acquisition)
    python main.py --simulate            fake devices (no Tango needed)
    python main.py --tango               real Tango system
    python main.py --read-only           force read-only, whatever the settings say

Without a console: double-click ANTARES.pyw, or a file of the apps folder.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ui.app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run("main"))