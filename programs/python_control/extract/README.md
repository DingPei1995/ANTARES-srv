# extract/ - from the COOX project to `data/interface.json`

Run once, only when the COOX project changes: `python -m extract.build_model D:\AntaresSupervision\COOXVersion`.

| File | Role |
|---|---|
| `coox_binary.py` | Scanner of the undocumented COOX binary files (`.view`, `.cbvi`, `.cview`, `.cbus`, `.lay`, `.eng`) |
| `build_model.py` | Follows instance -> visual -> bean to give every widget its Tango device; writes `data/interface.json` |
| `functions.py` | Turns the widgets of a screen into functions per device |
| `modules.py` | Which device / screen belongs to which module; valve connections; pictures |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
