# tests/ - automatic tests (no beamline needed)

| Script | Checks |
|---|---|
| `test_ui_panels.py` | 89: every window, release of readings, parent / child, memory, layout rules (`--shots` writes `docs/python_control/screenshots/` (top of ANTARES-srv)) |
| `test_viewer.py` | 29: Data viewer with simulated scans; an old dry run in the live file is not shown (`--shots`) |
| `test_presets_interlock.py` | 62: layout, HU60 / HU256 lock, polarisation per undulator and its energy range, one-key positions, emergency, agent rules |
| `test_tango_backend.py` | 49: real PyTango with local test devices |
| `test_catalog.py` | 10: MCP protocol and generated reference |
| `test_printing.py` | 18: Print / PDF: the page shown (tab layout), its readings and valve states, pages split, portrait, the dialog's PDF, a missing printer, the trend's curves, the API's panel PDF |
| `test_trend_library.py` | 21: the saved trends (every file read, an ATK file made of a list), the chooser (groups, filter, last choice), the trend window's drop-down, on Tango the chooser before the ATK Trend (Cancel opens nothing) |
| `test_alarm_notifier.py` | 25: the alarm notifier (off until enabled; one email per category and episode, worse, back to normal, reopen, daily cap; the fixed red / yellow / green format, English and French; sending through PyAlarm) |
| `test_agent_acquisition.py` | 59: agents and Data acquisition: write checks (motor limits, axis limits, anti-collision), setup / beam-loss restart / data connection / data format / scan lists through the API and MCP, forwarding to the running program, `interpret_request`, the local-model chat with a fake model server |
| `test_acquisition_modes.py` | 109: tango / direct modes (fake GenAcqTE TCP server), ScanServer, dry runs, Analyser page, API / MCP |
| `test_acquisition_window.py` | 15: `config/acquisition_window.json`: the repository's cards and flags, a broken file (default cards, said), an edited file followed by the window (order, titles, staff only, sections, unknown scan left out) |
| `test_tango_corrections.py` | 11: `add_devices` of `config/tango_corrections.json`: a new device `like` another, extra attributes / commands, placed by `config/layout.json`, read in simulation, a wrong `like` refused |
| `test_scan_window_fixes.py` | 32: motor DISABLE waited for, read-back positions, time left, Map/Cut rough motors, forms named after the motors, remembered parameters, viewer map size / exact pixels |

On Windows without a screen: set `QT_QPA_PLATFORM=offscreen` and `QT_QPA_FONTDIR=C:\Windows\Fonts`.

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
