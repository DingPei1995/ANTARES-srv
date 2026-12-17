# config/ - settings and descriptions (edit these, not the code)

| File | Role |
|---|---|
| `settings.json` / `settings.py` | Backend, Tango host, **read_only** (default true), unlock, agent control, API, timeouts |
| `layout.json` / `layout.py` | Panels, groups, devices, STOP of each group, names, excluded devices |
| `emergency.json` | STOP ALL MOTORS list and CLOSE FRONT END command |
| `presets.json` | One-key positions |
| `vacuum.json` / `vacuum.py` | Pressure limits and colours |
| `acquisition.json` | Names used by the scans, motor limits, analyser, recording |
| `acquisition_window.json` / `acquisition_window.py` | The cards of Data acquisition (order, texts, staff only, analyser) and the sections of its list on the left |
| `homing.json` | Homing instructions copied from COOX |
| `tango_corrections.json` / `corrections.py` | Corrections found on the real Tango system; `add_devices`: new devices that are not in `data/interface.json` |
| `stage_alignment/` | Calibration files of the stage drawing |
| `state.json` | Written by the program (undulator in use) |
| `trends/` | Trend configurations saved by users (not delivered) |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
