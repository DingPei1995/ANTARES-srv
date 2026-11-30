# acquisition/ - scans, one-key positions, analyser

Used by the Data acquisition program (`Data_Acquisition.pyw`). Every action goes through the Gateway.

| File | Role |
|---|---|
| `scans.py` | The scans (Motor scan, Rotation scan, Map/Cut, Photon Energy, SPEM, Focus, Beamline Alignment, set_beam): parameters, checks, loop, recording order |
| `preflight.py` | Before every scan, on the positions read now: anti-collision (QuickAlignment model, `stage_model/`), the same sample point during a rotation, the size of 2D scans (combine the slices to 20) |
| `engine.py` | `ScanManager`: one scan or one list at a time, pause / resume / stop, dry run, result files, live data |
| `analyser.py` | `Analyser` interface; `TangoMbsAnalyser` (LabVIEW program = Tango device `i12-m-cx1/ex/mbs`), `DirectMbsAnalyser` (its TCP server), simulated analyser |
| `modes.py` | acquisition mode `tango` / `direct` (config `acquisition_mode`) |
| `mbs_tcp.py` | TCP client of `GenAcqTE.vi` and the pseudo device with Tango names (direct mode) |
| `storage.py` | data on the server (RecordingManager) or on this PC (direct mode) |
| `scanserver.py` | optional: Map/Cut points by the ScanServer, as COOX |
| `livedata.py` | 2D cuts passed to the Data viewer as `.npy` files (binned, atomic writes) |
| `presets.py` | One-key positions, one axis at a time |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: `../docs/technical/` (PDF).
