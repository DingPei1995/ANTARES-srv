# Notes for coding agents

## Numbers: always the standard format, never the system locale

The program runs on Windows machines set to other languages (e.g. French, decimal separator ","). Numbers are
shown, read and written as `1234.5`:

- Qt: import Qt through `src/beamtime_assistant/ui/_qt.py` (it sets `QLocale.c()` as the default locale); never
  `setLocale(QLocale.system())`.
- Python: `float()`, `int()`, f-strings; never `locale.atof`, `locale.format_string`, `locale.setlocale`, `"n"`.
- matplotlib: keep `axes.formatter.use_locale` False. Files (settings, journal, results): "." only.

## Copied code: never edit `src/beamtime_assistant/_vendor/` or `src/beamtime_assistant/_apps/`

ANTARES Python Control is NOT copied (since 2026-12-01, owner: "srv first"): it is used where it is,
`../python_control` (ANTARES-srv's `programs/python_control`), through `src/beamtime_assistant/python_control.py`
(its folder on the Python path; `python_control.path` or `BTA_PYTHON_CONTROL` for another place). Change it there;
no sync. Data acquisition (its launcher and windows) and the Data storage card (the data connection) run in this
process (`ui/acquisition_host.py`, 2026-12-02), so the connection of the main panel is the one its scans use; Motor
positions opens its panel in this process (or Python Control's program on the servers).
`_vendor/` holds parts of ANTARES-stage-alignment (QuickAlignment, with its windows) and ARPES viewer (ANTARES
reader, native writer, bridge client), imports rewritten; `_apps/` holds ARPES viewer unchanged (run by
`viewer_app.py`). Also copied: `agent/protocol.py` and `configs/stage_alignment/`. Change them upstream, then
`python devtools/sync_upstream.py` (UPSTREAM.md records the commits; `tests/test_vendor.py` checks the copies).
Adapt them from the assistant's own modules (e.g. ARPES viewer's tool panel is trimmed by replacing its table before
its window is built), never by editing the copies. The user wants the programs' own windows used as they are, not
redrawn.

## Documentation

English only. The screenshots are taken on the digital twin (`src/beamtime_assistant/twin/screenshots.py`); the twin
was brought up to the Assistant of 2026-12-07 and of 2026-12-15 (`twin/README.md`; its windows, the AI assistant's and
the agent's have Python Control's look, `ui/look.py`) and stays hidden (no icon on the servers), as the AI
assistant card (`ui.ai_assistant` false on the servers): keep both working with the Assistant, never show them there
unless asked. Otherwise, after a change visible in a window, run `QT_QPA_PLATFORM=offscreen python src/beamtime_assistant/twin/screenshots.py`
and update the user guide, `docs/beamtime_assistant/USER_GUIDE.md` at the top of ANTARES-srv. The technical
documents of both programs are `docs/technical/` there (three parts, `docs/technical/README.md`): Part 1
(`content_architecture.py`) when the Assistant's architecture changes, Part 2 (`content_ui.py`) when its windows
change, Part 3 (`content_ai.py`) when its agent changes.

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

The digital twin is FROZEN (owner, 2026-12-07): it is updated only when the owner asks. Do not run its loop tests
(`tests/test_routine.py`, `tests/test_loop.py`, `tests/test_twin_and_agent_update.py`: the twin's simulated scans,
many minutes in a cloud container) unless the owner asks for twin work. After a change, run the test files it
concerns, e.g. `python -m pytest tests/test_ui_apps.py tests/test_vendor.py` (windows, copies; about 1.5 min).
After a copy of QuickAlignment (`devtools/sync_upstream.py --only stage`) these two files are the whole test (owner,
2026-12-17; ANTARES-srv's CLAUDE.md): `test_vendor.py` also checks that every module the copied QuickAlignment files
import, inside functions too, was copied (the copy is complete: a module new upstream goes into the lists of
`sync_upstream.py`).
