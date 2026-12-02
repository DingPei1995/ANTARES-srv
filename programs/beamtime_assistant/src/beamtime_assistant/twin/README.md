# The digital twin (frozen)

Owner, 2026-12-02: **the twin is not updated for now**; everything of it is in this folder and is updated later as a
whole.

| File | What |
|---|---|
| `world.py` | The twin itself (was `sim/twin.py`): the world (plate, samples, stage, beam), its Python Control backend and analyser; backend `"twin"` of the Assistant (`control/beamline.py`, `assistant.py`) and of the tests |
| `app.py` | Its own program (was `twin_app.py`): the main panel with the *Digital twin* card; `BeamtimeTwin.pyw`, `python -m beamtime_assistant.twin.app` |
| `screenshots.py` | The screenshots of the user guide (ANTARES-srv docs/beamtime_assistant/USER_GUIDE.md), taken on the twin (was `devtools/screenshots.py`); not run since the main panel, Samples & devices and Targets & positions changed (2026-12-02) |

What is known to be behind the Assistant of 2026-12-02 (to do in the update):

- the twin's Data acquisition: the Assistant's Data acquisition (in its process) runs on Python Control's own
  simulated devices, not on the twin's world, so a scan started there does not see the twin's stage;
- `screenshots.py`: Samples & devices now opens a sample configuration (no plate dialog), Targets & positions is
  QuickAlignment's window (the twin's window still takes its positions from the hidden targets page,
  `PositionsWindow.last`), and the images of sections 1-5 of the guide are the old ones;
- the macro mirror (Current optics) is not in the twin.

The Assistant's tests still run on the twin (backend "twin", the default of configs/assistant.json defaults).
