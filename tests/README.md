# tests/ - automatic tests (no beamline needed)

| Script | Checks |
|---|---|
| `test_ui_panels.py` | 81: every window, release of readings, parent / child, memory, layout rules (`--shots` writes `docs/screenshots/`) |
| `test_viewer.py` | 28: Data viewer with simulated scans (`--shots`) |
| `test_presets_interlock.py` | 43: layout, HU60 / HU256 lock, one-key positions, emergency, agent rules |
| `test_tango_backend.py` | 49: real PyTango with local test devices |
| `test_catalog.py` | 10: MCP protocol and generated reference |

On Windows without a screen: set `QT_QPA_PLATFORM=offscreen` and `QT_QPA_FONTDIR=C:\Windows\Fonts`.

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: `../docs/technical/` (PDF).
