# The digital twin

Owner, 2026-12-02: the twin was frozen and "updated later as a whole". **Updated on 2026-12-07** and **on 2026-12-15**
to the Assistant of those days (owner's requests); it stays hidden (no icon on the servers: `BeamtimeTwin.pyw` or
`python -m beamtime_assistant.twin.app` only). Everything of it is in this folder.

| File | What |
|---|---|
| `world.py` | The twin itself: the world (plate, samples, stage, beam), its Python Control backend and analyser; backend `"twin"` of the Assistant (`control/beamline.py`, `assistant.py`) and of the tests. `set_optic` follows Current optics |
| `app.py` | Its own program: the main panel with the *Digital twin* card; `BeamtimeTwin.pyw`, `python -m beamtime_assistant.twin.app` |
| `screenshots.py` | The screenshots of the user guide (ANTARES-srv docs/beamtime_assistant/USER_GUIDE.md), taken on the twin |

What the update of 2026-12-07 brought (the three points that were behind):

- **Data acquisition on the twin's world:** Data acquisition opened from the twin's main panel
  (`ui/acquisition_host.py`, `on_twin`) uses the twin's backend (`TwinBackend`, the same world as the Assistant's own
  control) instead of Python Control's simulated devices; every scan is stepped by the engine (no ScanServer). A SPEM
  started there moves the twin's stage and its analyser measures the twin's samples.
- **Positions from Targets & positions:** the twin's window moves to the *go to* row of Targets & positions (what Go to
  position would send: the last operation of Stage & Optics or Rotate sample, `ui/move_measure.py` `positions_of`),
  no longer to `PositionsWindow.last` (ARPES viewer's answers, removed on 2026-12-04). It refuses while Data
  acquisition measures.
- **Current optics:** the twin follows the main panel's card (`TwinWorld.set_optic`): the capillary or the zone plate
  each with its own calibration (and the same hidden focus error); the **macro mirror** = no optic at the sample, a
  spot of `twin.macro_spot_um` (120 um, settings) at every height, nothing to focus.

Not changed: the hidden truth (plate offset, sample shifts, heights, optic error, azimuths), the analyser model, the
screenshots (taken again on 2026-12-07 with the windows of that day).

What the update of 2026-12-15 brought (owner: "update the AI assistant and the digital twin, still hidden, their windows
as the other pages"):

- **The look of the other pages:** the twin's window, the AI assistant window and the agent's window use Python
  Control's style sheet and the names of its parts (`ui/look.py`: page title, cards, the blue main button, the red
  STOP); the explanations are tooltips of the card titles, as on Python Control's pages since 2026-12-14.
- **Targets & positions without a sample configuration** (quick sample rotation only, 2026-12-11): the twin moves to
  its *go to* row as well; the AI assistant's line says *quick sample rotation only*.
- **A scan of another Data acquisition program** (the scan lock shared by srv11 and srv12, 2026-12-14) holds the
  agent's moves and scans, as a scan of this program does (`MainPanel.other_scan`, `busy_elsewhere`; only with the
  backend tango: the twin takes no lock); the AI assistant's line of Data acquisition names it.

The loop tests (`tests/test_routine.py`, `test_loop.py`, `test_twin_and_agent_update.py`) were run for this update:
they pass.
