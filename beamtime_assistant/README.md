# ANTARES Beamtime Assistant — srv12 / srv11 version (Python 3.6, Tk)

The Beamtime Assistant (https://github.com/DingPei1995/ANTARES-beamtime-advisor) for the beamline servers.
**Display only**: nothing is sent to the beamline; the next positions are numbers to set by hand (they are also
written into the set-point fields of Motor positions, where Set is refused: read only).

**Not shown until a local AI can be reached from the server: the AI assistant (agent window, approvals, MCP
server) and the digital twin.** Their code is here (converted, tested), only the windows do not offer them.

## Start

Double-click `BeamtimeAssistant.sh` (or the *Beamtime Assistant* icon of `../install_desktop_icons.sh`), or:

```
./BeamtimeAssistant.sh [--data FOLDER] [--motors file|tango] [--optic capillary|"zone plate + OSA"]
```

## The main panel

| Card | What |
|---|---|
| Samples & devices | **The plate is read from a sample file prepared on another computer**: QuickAlignment (ANTARES-stage-alignment) or the Windows Beamtime Assistant, Samples tab (draw the samples, or find them on a photo; mark the devices), then *File > Save* (a `.json`). Copy it here and *Load sample file*. The plate is drawn and listed (read only, with QuickAlignment's placement check); choose the focusing optic; **Set SN by eye** (the SN read on the beamline gives H); **Samples and devices done** (are the heights accurate? the plate goes to the assistant and to `plate_session.json` in the work folder). |
| ARPES viewer | `arpes_viewer/`: the Beamtime Assistant's ARPES viewer, converted, windows in Tk (its own program; Tools column: Fermi edge fit, Fermi surface correction, k conversions, Core-level check, kz alignment and conversion), started with the data folder listed, with the Beamtime Assistant's buttons: **Go to the cursor** (SPEM window), **Line → SRn…** and **Cursor → lens axis** (map window). |
| Motor positions | Python Control's Main Chamber Positions (`../python_version`), read only: the experiment info of the file looked at (`--motors file`, default) or the beamline (`--motors tango`). Undulator and Beamline optics beside its title. |
| Targets & positions | The target, **First position…**, and the next positions asked from ARPES viewer's windows. |
| Data acquisition | Python Control's Data acquisition program (`../python_version`), its own process: read only on Tango when `TANGO_HOST` is set, else the simulated devices. |

The data folder is set once in the main panel (remembered). Closing the main panel closes everything opened
from it, ARPES viewer included.

## What is what

| | |
|---|---|
| Converted from upstream (**do not edit**; `python devtools/port36.py beamtime_assistant`; `UPSTREAM.md` records the commit) | `src/beamtime_assistant/` except the files below, `configs/`, the upstream tests in `tests/` |
| Written here | `src/beamtime_assistant/app.py`, `ui/tk_main.py`, `ui/tk_samples.py`, `ui/tk_positions.py`, `_compat36/`, `BeamtimeAssistant.pyw / .sh`, `tests/test_tk_windows.py`; in `arpes_viewer/`: the Tk windows `tkviewer/` (among them `beamline.py`, the buttons, `live.py`, `scan_result.py`) and `ARPES_viewer.py`; its `arpes_viewer/` package is converted (`python devtools/port36.py arpes_viewer`) |

## Tests

```
xvfb-run -a python3.6 -m pytest tests          # the core (the loop on the twin) and the Tk windows
cd arpes_viewer && xvfb-run -a python3.6 -m pytest test
```
