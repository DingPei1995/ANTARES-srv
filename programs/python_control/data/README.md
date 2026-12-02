# data/ - generated data

`interface.json`: sections, equipment, devices, screens and pictures extracted from the COOX project by
`extract/`. Do not edit by hand; corrections go to `config/tango_corrections.json`.

`sim_snapshot.json` (only once installed): real readings of the beamline taken by `Run_Beamline_Check.bat`;
the simulation (`--simulate`) then shows these values instead of invented ones. Install with
`python tools/use_snapshot.py <beamline_check_....zip>`, remove with `python tools/use_snapshot.py --remove`.

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
