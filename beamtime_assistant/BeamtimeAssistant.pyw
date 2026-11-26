# -*- coding: utf-8 -*-
"""Double-click (through BeamtimeAssistant.sh on srv12 / srv11) or run: the Beamtime Assistant's main panel.
Options: --data FOLDER, --motors file|tango, --optic capillary|"zone plate + OSA"."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))

from beamtime_assistant.app import main  # noqa: E402

sys.exit(main())
