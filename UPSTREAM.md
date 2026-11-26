# Upstream versions

*Written by `python devtools/sync_upstream.py`; do not edit by hand.*

The files under `src/beamtime_assistant/_vendor/`, `src/beamtime_assistant/agent/protocol.py`,
`configs/acquisition.json`, `configs/beamline_panels.json` (generated) and `configs/stage_alignment/` are
copies of these commits; `src/beamtime_assistant/_apps/` holds ARPES viewer (the package) and the
parts of ANTARES Python Control that its panels and Data acquisition need, copied unchanged:

| Program | Repository | Commit |
|---|---|---|
| ANTARES-stage-alignment | DingPei1995/ANTARES-stage-alignment | 8beddb3 2026-11-22 Photon energy: the focusing optic at energies other than 95 eV |
| ARPES-viewer | DingPei1995/ARPES-viewer | 3fc25b9 2026-11-26 Merge: the ANTARES experiment log by default (focus ZPS/CPS, many files at once), the cursor readout off the cursor |
| ANTARES-Python-Control | DingPei1995/ANTARES-Python-Control | c029caa 2026-11-26 Polarisation ranges: HU60 LH from 95 eV, HU256 CR = CL, HU256 intensity warning above 100 eV |

Changes made while copying: absolute imports rewritten to `beamtime_assistant._vendor.*`;
stubs for the modules not copied (`arpes_viewer/loader/registry.py`, package `__init__` files);
ARPES viewer's modules that only its tools left out of the experimental version use (VIEWER_LEFT_OUT:
crystal, bands, tight binding, pocket, ridge, cut arithmetic, detector corrections, other beamlines,
its own MCP server) are not copied, nor Python Control's HTTP API (`api/`, off here).
