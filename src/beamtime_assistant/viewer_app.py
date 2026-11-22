"""ARPES viewer, the experiment version: the bundled copy (_apps/arpes_viewer, unchanged), started with its agent
bridge, with a tool panel kept to what is used during a beamtime.

    python -m beamtime_assistant.viewer_app

The tools shown are set in configs/assistant.json, "arpes_viewer": {"tools": {section: "all" | [tool ids]}}
(sections and ids of ARPES viewer's tool panel, ui/launcher/main_window.py TOOL_SECTIONS); a section left out is
not shown. Nothing of ARPES viewer is edited: its table of sections is replaced before its window is built.
"""
from __future__ import annotations

import json
import os
import sys

APPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_apps")
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".antares_beamtime_assistant", "arpes_viewer")

# Basic: everything; Advanced: the fits only; Figure: none
DEFAULT_TOOLS = {"Basic": "all", "Advanced": ["edcfit", "mdcfit"]}


def trimmed(sections, keep: dict):
    out = []
    for name, groups in sections:
        wanted = keep.get(name)
        if not wanted:
            continue
        new_groups = []
        for title, tools in groups:
            kept = tuple(t for t in tools if wanted == "all" or t in wanted)
            if kept:
                new_groups.append((title, kept))
        if new_groups:
            out.append((name, tuple(new_groups)))
    return tuple(out)


def main() -> int:
    own = os.environ.get("BTA_ARPES_VIEWER_PATH") or APPS
    sys.path.insert(0, own)
    os.environ.setdefault("ARPES_VIEWER_CONFIG_DIR", CONFIG_DIR)
    keep = json.loads(os.environ.get("BTA_VIEWER_TOOLS") or "null") or DEFAULT_TOOLS
    from arpes_viewer.ui.launcher import main_window
    main_window.TOOL_SECTIONS = trimmed(main_window.TOOL_SECTIONS, keep)
    from arpes_viewer import app
    sys.argv = [sys.argv[0], "--agent-bridge"]
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
