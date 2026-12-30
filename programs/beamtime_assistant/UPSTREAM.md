# Upstream versions

*Written by `python devtools/sync_upstream.py`; do not edit by hand.*

The files under `src/beamtime_assistant/_vendor/`, `src/beamtime_assistant/agent/protocol.py` and
`configs/stage_alignment/` are copies of these commits; `src/beamtime_assistant/_apps/` holds ARPES
viewer (the package), copied unchanged. ANTARES Python Control is not copied: it is used where it is,
programs/python_control of ANTARES-srv (`src/beamtime_assistant/python_control.py`):

| Program | Repository | Commit |
|---|---|---|
| ANTARES-stage-alignment | DingPei1995/ANTARES-stage-alignment | a159131 2026-12-30 Add ANTARES L4Ang0d8 angular-scale calibration support to BZ angle recommendations |
| ARPES-viewer | DingPei1995/ARPES-viewer | 2375810 2026-12-30 v1.5.1: add ANTARES L4Ang0d8 angular scale calibration, separate detector modes, enforce degrid-first order |

Changes made while copying: absolute imports rewritten to `beamtime_assistant._vendor.*`;
stubs for the modules not copied (`arpes_viewer/loader/registry.py`, package `__init__` files);
ARPES viewer's modules that only its tools left out of the experimental version use (VIEWER_LEFT_OUT:
crystal, bands, tight binding, pocket, ridge, cut arithmetic, other beamlines,
its own MCP server) are not copied.
