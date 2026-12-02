# -*- coding: utf-8 -*-
"""Double-click: the Data acquisition program connected to the REAL Tango system, READ-ONLY.

Whatever config/settings.json says (on the operation PC it may say "simulation"), this launcher forces
    backend = tango      read_only = true      the switch cannot be unticked
so nothing can be sent. Use it to compare the Analyser page with the front panel of GenAcqTE.vi
(reading test R1 of ANTARES-srv docs/python_control/ACQUISITION_MODES_CN.md). Messages: logs/app_acquisition.log."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime.launcher import launch  # noqa: E402

launch("acquisition", ["--tango", "--read-only"])