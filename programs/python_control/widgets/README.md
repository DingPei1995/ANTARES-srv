# widgets/ - building blocks of the pages

| File | Role |
|---|---|
| `base.py` | `Scope`: subscriptions of a page (released when it closes), read-only handling, **confirmation before every write and command** |
| `indicators.py` | State chip, value field, pressure field (coloured) |
| `controls.py` | Command button, set-point field with Go, the red STOP of a group, ATK button |
| `device_table.py`, `device_card.py` | Devices as aligned grids / cards |
| `flow_layout.py`, `style.py` | Wrapping layout; colours and Qt style sheet |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
