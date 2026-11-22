"""Start the Beamtime Assistant: the monitor window with the local-model runner.

    python -m beamtime_assistant [--settings FILE] [--data-folder DIR] [--twin | --tango] [--no-model]

--twin: the digital twin (default in the shipped settings), --tango: the real beamline (read-only and agent
control as in configs/assistant.json). --no-model: the window only (the state machine is run with "Next step").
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
    parser.add_argument("--no-model", action="store_true")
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
    from .ui.monitor import run_window
    return run_window(Assistant(st), with_runner=not args.no_model)


if __name__ == "__main__":
    sys.exit(main())
