"""Double-click: the Beamtime Assistant on the digital twin, with the twin's window (training the agent)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from beamtime_assistant.twin.app import main  # noqa: E402

sys.exit(main())
