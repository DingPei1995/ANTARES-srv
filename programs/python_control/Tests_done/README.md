# Tests_done/ - launchers of the read-only tests run on the operation PC

Double-click `.bat` files used on 12 Nov 2026 on the beamline PC. They find Python through
`tools/find_python.bat` (file `python_path.txt`, written by `Setup_Python.bat`). None of them sends anything.

| File | Runs |
|---|---|
| `Run_Tango_ReadOnly_Test.bat` | `tools/readonly_test.py` |
| `Run_ATK_Test.bat` | `tools/atk_test.py` |
| `Run_Acquisition_ReadOnly_Test.bat` | `tools/readonly_test.py --acquisition` |
| `Run_Acquisition_Monitor.bat` | `tools/acquisition_monitor.py` |
| `Run_Encoding_Probe.bat` | `tools/encoding_probe.py` |
| `Run_Beamline_Check.bat` (2026-11-24) | `tools/beamline_check.py`: acquisition update check + snapshot of the real readings; safe during a measurement; one zip in `logs/beamline_check/` |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
