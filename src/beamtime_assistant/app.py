"""Start the Beamtime Assistant.

    python -m beamtime_assistant [--settings FILE] [--data-folder DIR] [--twin | --tango] [--agent [--no-model]]

Default: QuickAlignment's start (with the data folder) and Samples tab, then ARPES viewer (experiment version: Go
to, rotations and the AI assistant in its windows) and Python Control's Main Chamber Positions with the ANTARES
dock. --agent: the agent's window (state machine, approvals, the local model); --no-model: that window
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
    parser.add_argument("--agent", action="store_true", help="the agent's window instead of the workbench")
    parser.add_argument("--no-model", action="store_true", help="with --agent: no local model")
    args = parser.parse_args(argv)
    from . import settings as settings_module
    overrides = {}
    if args.data_folder:
        overrides["data_folder"] = args.data_folder
    if args.twin or args.tango:
        overrides["backend"] = "twin" if args.twin else "tango"
    st = settings_module.load(args.settings, overrides)
    from .ui import _qt  # noqa: F401  (standard numbers before any widget)
    from .assistant import Assistant
    if args.agent:
        from .ui.monitor import run_window
        return run_window(Assistant(st), with_runner=not args.no_model)
    from .ui.workbench import main_window_app
    return main_window_app(Assistant(st))


if __name__ == "__main__":
    sys.exit(main())
