# ui/ - windows and pages

Everything the operator sees. Never talks to Tango directly: widgets go through `widgets/base.py` (Scope)
and `tango_access/gateway.py`.

| File | Role |
|---|---|
| `app.py` | Start-up shared by every launcher: logging, settings, Gateway, Poller, emergency manager, API, first window |
| `windows.py` | `Header` (read-only switch, emergency buttons), `BaseWindow` (children close with their parent), `MainPanel`, `PanelWindow` |
| `pages.py` | A panel built from `config/layout.json`; homing pages; "Not classified yet" |
| `vacuum.py`, `synoptic.py` | Vacuum synoptic, chamber details, valve window; beamline map of the main panel |
| `panels.py` | Undulator choice (HU60 / HU256), one-key positions, instruction text |
| `trend.py` | Trend windows (own reader thread each) |
| `acquisition.py`, `scan_page.py` | Data acquisition program: launcher window, scan windows, custom scan list, data storage |
| `viewer.py`, `imageview.py`, `plot.py` | Data viewer program (files only, never Tango): 2D cuts, maps, images, curves |
| `stage_schematic.py` | Live drawing of the main-chamber sample stage (uses `stage_model/`) |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: `../docs/technical/` (PDF).
