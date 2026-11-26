# -*- coding: utf-8 -*-
"""Double-click to open this panel alone (no console window, no main panel)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from runtime.launcher import launch  # noqa: E402

launch("chamber", sys.argv[1:])
