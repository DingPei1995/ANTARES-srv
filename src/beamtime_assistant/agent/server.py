"""MCP server (stdio) of the Beamtime Assistant, for an MCP client (Claude Desktop, Claude Code, LM Studio ...).

    python -m beamtime_assistant.agent [--settings FILE] [--data-folder DIR] [--no-window] [--list-tools]

Same protocol as ARPES viewer (agent/protocol.py, copied): protocol versions, readOnlyHint (false for the tools
in tools.ACTING), errors inside a tool as tool errors with their text. The server keeps one Assistant. By default
it also opens the monitor window: approvals and questions to the person happen there. With --no-window nothing
that needs a person can run (moves and scans in autonomy L1 are refused).

For the local model (llama.cpp) the window's built-in runner is simpler: `python -m beamtime_assistant`.
"""
from __future__ import annotations

import argparse
import sys
import threading

from ..version import VERSION
from .protocol import Server
from .tools import ACTING, build
from .workflow import INSTRUCTIONS


def make_server(assistant) -> Server:
    return Server("beamtime-assistant", VERSION, build(assistant), INSTRUCTIONS)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--settings", help="settings file (default configs/assistant.json)")
    parser.add_argument("--data-folder", help="data folder (overrides the settings)")
    parser.add_argument("--no-window", action="store_true", help="no monitor window (nothing needing a person runs)")
    parser.add_argument("--list-tools", action="store_true", help="print the tools and exit")
    args = parser.parse_args(argv)
    from .. import settings as settings_module
    from ..assistant import Assistant
    overrides = {"data_folder": args.data_folder} if args.data_folder else None
    st = settings_module.load(args.settings, overrides)
    a = Assistant(st, headless=args.no_window)
    server = make_server(a)
    if args.list_tools:
        for t in server.tools.values():
            print(f"{t.name:18s} {'ACT' if t.name in ACTING else '   '} {t.description}")
        return 0
    if args.no_window:
        server.serve()
        return 0
    from ..ui.monitor import run_window
    thread = threading.Thread(target=server.serve, args=(sys.stdin, sys.stdout), name="mcp", daemon=True)
    thread.start()
    return run_window(a, with_runner=False)


if __name__ == "__main__":
    sys.exit(main())
