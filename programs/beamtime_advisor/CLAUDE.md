# Notes for coding agents

## Numbers: always the standard format, never the system locale

The program runs on Windows machines set to other languages (e.g. French, decimal separator ","). Numbers are
shown, read and written as `1234.5`:

- Qt: import Qt through `src/beamtime_assistant/ui/_qt.py` (it sets `QLocale.c()` as the default locale); never
  `setLocale(QLocale.system())`.
- Python: `float()`, `int()`, f-strings; never `locale.atof`, `locale.format_string`, `locale.setlocale`, `"n"`.
- matplotlib: keep `axes.formatter.use_locale` False. Files (settings, journal, results): "." only.

## Copied code: never edit `src/beamtime_assistant/_vendor/` or `src/beamtime_assistant/_apps/`

Python Control lives in ANTARES-srv (`../python_control` when this is ANTARES-srv's `programs/beamtime_advisor`, the
repository where this program is edited since 2026-11-30). `_vendor/` holds parts of ANTARES-stage-alignment (QuickAlignment, with its windows), ARPES viewer (ANTARES
reader, native writer, bridge client) and ANTARES Python Control (gateway, scans), imports rewritten; `_apps/`
holds whole programs unchanged: ARPES viewer (run by `viewer_app.py`) and Python Control's panels (run by
`ui/chamber.py`) and Data acquisition with its Data viewer (run by `ui/acquisition.py`). One upstream program alone:
`--only control`. Also copied: `agent/protocol.py`, `configs/acquisition.json`, `configs/beamline_panels.json`
and `configs/stage_alignment/`. Change them upstream, then `python devtools/sync_upstream.py` (UPSTREAM.md
records the commits; `tests/test_vendor.py` checks the copies). Adapt them from the assistant's own modules
(e.g. ARPES viewer's tool panel is trimmed by replacing its table before its window is built), never by editing
the copies. The user wants the programs' own windows used as they are, not redrawn.

## Documentation

English only. After a change visible in a window, run `QT_QPA_PLATFORM=offscreen python devtools/screenshots.py`
and update docs/USER_GUIDE.md.

## Agent interface: ARPES viewer is the reference

The MCP server follows ARPES viewer's `agent/protocol.py` (copied). After changing a tool, a step of the loop
(`loop/experiment.py` `do_*`), the workflow text or the settings:

1. put a tool that changes anything in `ACTING` (`agent/tools.py`);
2. run `python -m beamtime_assistant.agent.catalog --write` (with `src/` on the path); `tests/test_agent.py`
   fails while `src/beamtime_assistant/agent/API.md` is out of date.

The workflow text is the system prompt of a local 27B model: keep it short; put details in the tool results.

## Safety

Every move and scan goes through `control/safety.py` (order, limits, anti-collision) and the approval queue
(`loop/proposals.py`); only the window approves. Do not add a path to the beamline around them. Backend "tango"
is read only with agent control off unless configs/assistant.json says otherwise.

## Tests

`python -m pytest` from the repository root (the twin runs the whole loop; about 2 minutes).
