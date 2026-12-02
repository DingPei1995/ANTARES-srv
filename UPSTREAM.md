# Upstream and downstream

Since 2026-11-30 **this repository is the source** of the two programs it runs; there are no copies to sync any more.

| Folder | What | Where it came from (merged with its whole history) |
|---|---|---|
| `programs/python_control/` | ANTARES Python Control (the servers, and the Windows PC of the analyser: `config/site.json`) | DingPei1995/ANTARES-Python-Control up to 64e2af0 (2026-11-30); that repository can be deleted |
| `programs/beamtime_assistant/` | The Beamtime Assistant (ANTARES Beamtime Advisor) | DingPei1995/ANTARES-beamtime-advisor up to d8ad854 (2026-11-30) |

Inside `programs/beamtime_assistant/`, its copies of Python Control (`src/beamtime_assistant/_apps/antares_control`,
`_vendor/antares_control`, `configs/acquisition.json`, `configs/beamline_panels.json`) are made from
`programs/python_control/` by its `devtools/sync_upstream.py --only control` (the default source in this layout);
`tests/test_srv12.py` checks they are up to date. Its other upstreams stay outside: ANTARES-stage-alignment and
ARPES-viewer (`--stage`, `--viewer`).

**Downstream** (they take from here when their owner wants, never automatically): DingPei1995/ANTARES-beamtime-advisor
and DingPei1995/ANTARES-beamtime-assistant (their `devtools/sync_upstream.py` read Python Control from
`../ANTARES-srv/programs/python_control`).
