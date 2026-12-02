# PythonVersion: folder map and what to deliver

The ANTARES interface, Python version. Start with `README.md` (how to use it) and the technical document in
`docs/technical/` at the top of ANTARES-srv (since 2026-12-02 one document for Python Control and the Beamtime
Assistant: architecture, UI, Tango connection, safety, data, comparison with COOX; English).
Every folder has its own `README.md`; every file is described in `PythonVersion-File-Guide-EN.md`.

## Folders

| Folder | Content | Deliver |
|---|---|---|
| `ui/` | Windows and pages (main panel, panels, vacuum, trend, acquisition, Data viewer) | yes |
| `widgets/` | Building blocks; `base.py` holds the confirmation and read-only handling | yes |
| `tango_access/` | **The only code that talks to Tango**: Gateway (read-only switch), backends, poller | yes |
| `acquisition/` | Scan engine, scans, one-key positions, analyser interface | yes |
| `config/` | Settings and JSON descriptions of the interface (edit these, not the code) | yes (not `config/trends/`) |
| `data/` | `interface.json`, generated from the COOX project | yes |
| `assets/` | Pictures (chamber drawings, symbols) | yes |
| `extract/` | Reader of the COOX project files (run once to regenerate `data/`) | yes |
| `api/`, `mcp_server/` | Local HTTP API and MCP server for agents | yes |
| `runtime/` | Crash guard, launchers, single instance, emergency manager, ATK / Jive / Astor | yes |
| `stage_model/` | Copy of the ANTARES-stage-alignment core (stage drawing) | yes |
| `apps/` | One-panel launchers (`.pyw`) | yes |
| `tools/` | Read-only diagnostic tools (send nothing) | yes |
| `tests/` | Automatic tests (simulation, no beamline needed) | yes |
| `Tests_done/` | `.bat` launchers of the read-only tests run on the operation PC | yes |
| (`docs/`) | Moved on 2026-12-02 to the top of ANTARES-srv: `docs/python_control/` (window tree, screenshots, acquisition modes), `docs/technical/` (the technical document and its tools) | - |
| `_internal/` | Developer notes (the handover is ANTARES-srv `HANDOFF.md`); the tools of the technical document are in ANTARES-srv `docs/technical/tools/` | **no** |
| `logs/` | Logs written at run time (also the reports of the read-only tests) | **no** |
| `scan_results/` | Scan results written at run time | **no** |
| `Shortcuts/` | Windows shortcuts made by `Setup_Python.bat` for this PC | **no** |
| `__pycache__/` (everywhere) | Python byte-code caches | **no** |

## Files at the top level

| File | Content | Deliver |
|---|---|---|
| `ANTARES.pyw`, `ANTARES_Tango_ReadOnly.pyw`, `Data_Acquisition.pyw`, `Data_Viewer.pyw` | Double-click launchers | yes |
| `main.py` | Command-line start (`--simulate`, `--tango`, `--read-only`, `--module`) | yes |
| `requirements.txt` | PyQt5, numpy, pytango (h5py for the NeXus files; matplotlib optional) | yes |
| `Setup_Python.bat` | One-time set-up on a PC where `python` is not on the PATH | yes |
| `README.md`, `PythonVersion-File-Guide-EN.md`, `FOLDERS_AND_UPLOAD.md` | Documentation | yes |
| `.gitignore` | The byte-code caches and scan results | yes |
| `python_path.txt` | Path of python.exe on the operation PC (written by `Setup_Python.bat`) | **no** |

## Notes

- `.gitignore` lists only the byte-code caches, `scan_results/` and `config/trends/`; the other items marked **no** stay in the repository (test reports, developer notes, files of the operation PC).
- The read-only test reports in `logs/tango_test/`, `logs/atk_test/`, `logs/acquisition_test/` are evidence of the
  tests of 12 Nov 2026. They are not delivered by default; send them separately if the IT department asks.
- `config/settings.json` is delivered as it is: `read_only: true`, `allow_unlock_in_ui: false`,
  `agent_control_enabled: false`, `backend: simulation`.
- The COOX project (`..\COOXVersion`) is only needed to regenerate `data/interface.json`; it is not part of this folder.
