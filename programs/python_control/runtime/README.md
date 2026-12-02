# runtime/ - process-level services

| File | Role |
|---|---|
| `crash_guard.py` | Logs, exception hooks (the program keeps running), faulthandler |
| `launcher.py` | Used by the `.pyw` files; shows a box if even the start fails |
| `single_instance.py` | One copy of each program (local named pipe) |
| `programs.py` | Starts another program of the interface |
| `emergency.py` | STOP ALL MOTORS / CLOSE FRONT END: priority queue, parallel sending |
| `atk.py`, `tango_tools.py` | Start ATKPanel, Jive, Astor (read-only options while the program is read-only) |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
