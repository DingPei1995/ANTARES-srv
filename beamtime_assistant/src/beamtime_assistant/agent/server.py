"""MCP server (stdio) of the Beamtime Assistant, for an MCP client (Claude Desktop, Claude Code, LM Studio ...).

    python -m beamtime_assistant.agent [--standalone [--settings FILE] [--data-folder DIR] [--no-window]]
                                       [--list-tools]

Same protocol as ARPES viewer (agent/protocol.py, copied): protocol versions, readOnlyHint (false for the tools
in tools.ACTING), errors inside a tool as tool errors with their text.

With the Beamtime Assistant open on screen (the normal case), the server works on it (agent/link.py): each tool
call runs in the workbench, on the experiment shown there; moves and questions wait for the person in its agent
window, and every step appears in ARPES viewer's AI assistant. So the MCP settings never change
(mcp_settings.txt). Without it (or --standalone), the server keeps an Assistant of its own and opens the monitor
window, where approvals and questions happen; with --no-window nothing that needs a person can run.

For the local model (llama.cpp) the window's built-in runner is simpler: `python -m beamtime_assistant`.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import argparse
import sys
import threading

from ..version import VERSION
from .protocol import Server
from .tools import ACTING, build
from .workflow import INSTRUCTIONS


def make_server(assistant) -> 'Server':
    return Server("beamtime-assistant", VERSION, build(assistant), INSTRUCTIONS)


def workbench_server(info: 'dict | None' = None) -> 'Server | None':
    """A server whose tools run in the workbench open on screen; None if none answers."""
    from . import link
    from .protocol import Image, Tool
    info = info or link.read()
    if not info:
        return None
    try:
        listing = link.ask("tool_list", timeout=10, info=info)
    except (OSError, ValueError, ConnectionError):
        return None
    if not listing.get("ok"):
        return None

    def forward(name):
        def call(**arguments):
            r = link.ask("tool", timeout=3600, info=info, name=name, arguments=arguments)
            if not r.get("ok"):
                raise RuntimeError(r.get("error", "the workbench refused"))
            out = [r["result"]]
            for im in r.get("images") or []:
                try:
                    with open(im["png_path"], "rb") as fh:
                        out.append(Image(fh.read(), im.get("caption", "")))
                except OSError:
                    pass
            return out if len(out) > 1 else out[0]
        return call
    tools = [Tool(t["name"], t["description"], forward(t["name"]), t["properties"], tuple(t["required"]),
                  t["read_only"]) for t in listing["tools"]]
    return Server("beamtime-assistant", VERSION, tools, listing.get("instructions") or INSTRUCTIONS)


def main(argv=None) -> 'int':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--standalone", action="store_true",
                        help="an Assistant of its own, not the Beamtime Assistant open on screen")
    parser.add_argument("--settings", help="settings file (default configs/assistant.json)")
    parser.add_argument("--data-folder", help="data folder (overrides the settings)")
    parser.add_argument("--no-window", action="store_true", help="no monitor window (nothing needing a person runs)")
    parser.add_argument("--list-tools", action="store_true", help="print the tools and exit")
    args = parser.parse_args(argv)
    if not args.standalone and not args.list_tools:
        server = workbench_server()
        if server is not None:
            server.serve()
            return 0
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
