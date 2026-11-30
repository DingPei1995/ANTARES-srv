"""Start the Beamtime Assistant.

    python -m beamtime_assistant [--settings FILE] [--data-folder DIR] [--twin | --tango] [--motors file|tango] [--agent [--no-model]]

Default: the main panel, one card per window: Samples & devices (QuickAlignment), ARPES viewer (experimental
version: Go to, rotations and the AI assistant in its windows), AI assistant, Motor positions (Python Control) and
Targets & positions; the data folder is set there. Only one main panel is open: a second start brings it to the
front. --agent: the agent's window (state machine, approvals, the local model); --no-model: that window
without the model ("Next step" runs the state machine). --twin: the digital twin (default of the shipped
settings), --tango: the real beamline (read only and agent control as in configs/assistant.json).
"""
from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--settings")
    parser.add_argument("--data-folder")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--twin", action="store_true")
    group.add_argument("--tango", action="store_true")
    group.add_argument("--manual", action="store_true",
                       help="no Tango, no data acquisition: positions from the files, moves and scans by hand")
    parser.add_argument("--motors", choices=("file", "tango"),
                        help="where Motor positions reads: the file in ARPES viewer, or the beamline through PyTango")
    parser.add_argument("--agent", action="store_true", help="the agent's window instead of the main panel")
    parser.add_argument("--no-model", action="store_true", help="with --agent: no local model")
    args = parser.parse_args(argv)
    from .ui import _qt  # noqa: F401  (standard numbers before any widget)
    if not args.agent:
        from PyQt5 import QtWidgets
        from .ui import single_instance
        QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        if single_instance.show_running("main"):          # the main panel is open already: it comes to the front
            return 0
    from . import settings as settings_module
    overrides = {}
    if args.data_folder:
        overrides["data_folder"] = args.data_folder
    if args.twin or args.tango or args.manual:
        overrides["backend"] = "twin" if args.twin else "tango" if args.tango else "manual"
    if args.motors:
        overrides["python_control"] = {"positions_from": args.motors}
    st = settings_module.load(args.settings, overrides)
    from .assistant import Assistant
    if args.agent:
        from .ui.monitor import run_window
        return run_window(Assistant(st), with_runner=not args.no_model)
    from .ui.workbench import main_window_app
    return main_window_app(Assistant(st))


if __name__ == "__main__":
    sys.exit(main())
