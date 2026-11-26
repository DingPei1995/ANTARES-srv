# ANTARES Python Control — srv12 / srv11 version (Python 3.6, Tk)

ANTARES Python Control (https://github.com/DingPei1995/ANTARES-Python-Control) for the beamline servers:
the same program, the same configuration files (`config/`), the same behaviour and texts; the windows
are Tk instead of Qt, because the servers have no Qt and nothing can be installed there.

## What is what

| | |
|---|---|
| Converted from upstream (**do not edit**; `python devtools/port36.py python_version` again after an upstream change; `UPSTREAM.md` records the commit) | `acquisition/`, `api/`, `assets/`, `config/`, `data/`, `extract/`, `mcp_server/`, `runtime/` (but `single_instance.py`), `stage_model/`, `tango_access/` (but `poller.py`), `tools/`, `apps/*.pyw`, the root `.pyw` and `main.py`, three tests |
| Written here (Tk) | `ui/`, `widgets/`, `tango_access/poller.py`, `runtime/single_instance.py`, `compat36/`, the `.sh` launchers, `tests/test_tk_windows.py`, `tests/test_upstream_scripts.py` |

The conversion fixes (`devtools/port36_targets.py`): `WARNING_CATEGORIES`, missing upstream in
`tools/readonly_test.py` (the read-only test stopped at its first problem); ATKPanel, Jive and Astor
started with the Linux scripts of TangoRoot (`$TANGO_ROOT`, else `/usr/Local/TangoRoot`, `bin/linux/`).

## Differences from the Windows version

- **No Trend**: the beamline servers have their own trend tool.
- **Data viewer** = the ARPES viewer of this repository (`../beamtime_assistant/arpes_viewer`) with its
  live window (`ui/viewer.py`): progress, log, the cut of every point (cursor, EDC, MDC), the
  constant-energy map / SPEM image as it grows; *Add this scan to the list* and *Open a saved result…*
  put a scan (running, or `scan_results/*.json`) into the viewer's list, where all its tools work.
- Pictures (synoptic drawings) go through PIL, because Tk 8.5 reads no PNG / JPEG.
- Double-click: `.sh` launchers beside the `.pyw` files (see the README of the repository), and
  `../install_desktop_icons.sh`.

## Safety

Unchanged: read-only by default (`config/settings.json`), every Set and command confirmed and refused
while read-only, the Gateway's checks, `logs/actions.log`. `*_Tango_ReadOnly.sh` force read-only on the
real system.

## Tests

`xvfb-run -a python3.6 -m pytest tests` (needs a display): the converted upstream scripts (one-key
positions / interlock, MCP catalog, the real-PyTango backend when PyTango is there) and every Tk window on
the simulated devices (main panel, all panels, the Data acquisition windows, a simulated Map/Cut scan).
