# -*- coding: utf-8 -*-
"""Double-click to open the ANTARES main panel (no console window).
Messages go to logs/app.log. Settings: config/settings.json."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch  # noqa: E402

launch("main")