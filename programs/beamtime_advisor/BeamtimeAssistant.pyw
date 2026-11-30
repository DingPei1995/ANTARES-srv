"""Double-click: the Beamtime Assistant window (with the local-model runner). Settings: configs/assistant.json."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from beamtime_assistant.app import main  # noqa: E402

sys.exit(main())
