# Upstream

**This repository is the source** of the two programs it runs (since 2026-11-30); they are edited here, nothing to
sync between them.

| Folder | What | Where it came from (merged with its whole history) |
|---|---|---|
| `programs/python_control/` | ANTARES Python Control (the servers, and the Windows PC of the analyser: `config/site.json`) | DingPei1995/ANTARES-Python-Control up to 64e2af0 (2026-11-30), no longer used |
| `programs/beamtime_assistant/` | The Beamtime Assistant | DingPei1995/ANTARES-beamtime-advisor up to d8ad854 (2026-11-30), no longer used |

The Beamtime Assistant uses Python Control where it is (`../python_control`, no copy since 2026-12-01).

## The two upstream repositories (owner, 2026-12-02)

Only these two; their parts are COPIED here, never edited here: change them upstream, then copy again.

| Upstream | What it is for | Copied into | How |
|---|---|---|---|
| DingPei1995/ARPES-viewer | Small fixes of ARPES viewer | `programs/beamtime_assistant/src/beamtime_assistant/_apps/arpes_viewer` (the program), `_vendor/arpes_viewer` (ANTARES reader, native writer, bridge client), `agent/protocol.py` | `cd programs/beamtime_assistant && python devtools/sync_upstream.py --only viewer` |
| DingPei1995/ANTARES-stage-alignment | QuickAlignment: the algorithms (stage model, rotations, anti-collision, photon energy), the windows the Assistant embeds with every module they import (complete copy), and the configs (`configs/calibration_*.json`, `configs/optics_vs_hv.json`). Tests after a copy: see CLAUDE.md (two files, about 3 min) | Assistant: `_vendor/quickalignment` + `configs/stage_alignment/`; Python Control: `stage_model/` + `config/stage_alignment/` | `cd programs/beamtime_assistant && python devtools/sync_upstream.py --only stage`; `cd programs/python_control && python tools/sync_stage_model.py --stage <checkout>` |

Python Control's Data viewer also has ARPES viewer's colour maps: `programs/python_control/ui/arpes_colormaps.py` is
`tools/output/colormaps.py` of ARPES-viewer unchanged (two comment lines added on top). After a sync of the viewer,
copy it again; `tests/test_srv12.py` checks that it equals the Assistant's copy.

Both scripts read a checkout next to this one by default (`../ANTARES-stage-alignment`, `../ARPES-viewer`) and
record the commit (`programs/beamtime_assistant/UPSTREAM.md`, `programs/python_control/stage_model/README.md`);
`tests/test_vendor.py` of the Assistant checks its copies.

**Photon-energy-dependent scans** (greyed "Waiting for calibration", HANDOFF.md) start in ANTARES-stage-alignment: a
set of configurations at different photon energies (the focus of the zone plate / capillary against hv,
`optics_vs_hv.json`, today without measured points) is made there first, then copied here and used by the scans.

There is no downstream any more: ANTARES-beamtime-advisor and ANTARES-beamtime-assistant are outdated and take
nothing from here.
