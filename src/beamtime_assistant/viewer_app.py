"""ARPES viewer, the experiment version: the bundled copy (_apps/arpes_viewer, unchanged), started with its agent
bridge, simplified for the beamtime (viewer_side.py): Quick add only, one Tools column, the Beamtime Assistant's
buttons in the SPEM and map windows, and its AI assistant panel.

    python -m beamtime_assistant.viewer_app

The tools shown are set in configs/assistant.json, "arpes_viewer": {"tools": [tool ids]} (ids of ARPES viewer's
tool panel, ui/launcher/main_window.py TOOLS), shown in one column grouped as ARPES viewer groups them (2D and
3D, cuts, maps). Nothing of ARPES viewer is edited: its table of sections is replaced before its window is built.
"""
from __future__ import annotations

import json
import os
import sys
import warnings

APPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_apps")
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".antares_beamtime_assistant", "arpes_viewer")
SECTION = "Tools"

# what is used while measuring: E_F, the grid, the k conversions, the core levels, the zone; the usual filters
# and the curve fits. Not: detector corrections, background subtraction, the 3-D views, figures, crystals, bands.
DEFAULT_TOOLS = ["fermi", "fscorr", "degrid", "smooth", "derivative", "curvature",
                 "kcut", "corelevel", "stack", "edcfit", "mdcfit",
                 "kmap", "kzalign", "kzconv", "bz"]


def merged(sections, keep) -> tuple:
    """ARPES viewer's tabs (Basic, Advanced, Figure) as one section, SECTION, with only the tools in `keep`;
    the groups (2D and 3D, cuts, maps) are joined across the tabs, in ARPES viewer's order."""
    if isinstance(keep, dict):                          # the older form: {section: "all" | [ids]}
        keep = [t for name, groups in sections for _, tools in groups for t in tools
                if keep.get(name) == "all" or t in (keep.get(name) or ())]
    keep = list(keep)
    groups: dict = {}
    for _name, section_groups in sections:
        for title, tools in section_groups:
            kept = [t for t in tools if t in keep]
            if kept:
                groups.setdefault(title, []).extend(kept)
    return ((SECTION, tuple((title, tuple(tools)) for title, tools in groups.items())),) if groups else ()


def main() -> int:
    own = os.environ.get("BTA_ARPES_VIEWER_PATH") or APPS
    sys.path.insert(0, own)
    os.environ.setdefault("ARPES_VIEWER_CONFIG_DIR", CONFIG_DIR)
    # the readers of other beamlines are not bundled (ANTARES files only)
    warnings.filterwarnings("ignore", message=r"loader module arpes_viewer\.loader\.beamlines\.")
    keep = json.loads(os.environ.get("BTA_VIEWER_TOOLS") or "null") or DEFAULT_TOOLS
    from arpes_viewer.ui.launcher import main_window
    main_window.TOOL_SECTIONS = merged(main_window.TOOL_SECTIONS, keep)
    from arpes_viewer import app, version
    from arpes_viewer.ui.viewers import windows
    from . import viewer_side
    viewer_side.install(main_window, app, windows, version.VERSION)
    sys.argv = [sys.argv[0], "--agent-bridge"]
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
