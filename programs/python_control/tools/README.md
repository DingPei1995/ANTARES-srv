# tools/ - diagnostic tools (send nothing to the beamline)

| File | Role |
|---|---|
| `readonly_test.py` | Read-only test of the Tango connection for every device of the interface |
| `atk_test.py` | Checks TANGO_HOST, TangoRoot, Java; starts ATKPanel / Jive / Astor read-only |
| `acquisition_monitor.py` | Follows a running measurement (COOX or this program) read-only and feeds the Data viewer |
| `encoding_probe.py` | Checks the latin-1 unit problem of PyTango 10.3 |
| `print_tree.py` | Writes `docs/python_control/UI_TREE.md` (top of ANTARES-srv) |
| `sync_stage_model.py` | Development: copies the core of ANTARES-stage-alignment into `stage_model/` and its calibrations into `config/stage_alignment/` |
| `find_python.bat` | Finds python.exe for the `.bat` files (reads `python_path.txt`) |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
