# -*- coding: utf-8 -*-
"""Double-click: main panel connected to the REAL Tango system, READ-ONLY.

Whatever config/settings.json says, this launcher forces
    backend = tango      read_only = true      the switch cannot be unticked
so nothing can be sent to the beamline. Use it for the first tests.
Failed reads are listed in logs/tango_read_errors.log."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch  # noqa: E402

launch("main", ["--tango", "--read-only"])
