# tango_access/ - the only code that talks to the control system

| File | Role |
|---|---|
| `gateway.py` | **The single door.** Read-only switch (lock 1), exclusive groups, `logs/actions.log`, `logs/operations/` (one file per day, a week kept), read-error log |
| `backend_tango.py` | The only file that imports PyTango. Proxies, timeouts, type conversion, **lock 2**, release of idle connections |
| `backend_sim.py` | Fake devices for tests and screenshots |
| `poller.py` | Background reading of what open windows show (thread pool, Qt signal back) |
| `interlock.py` | Exclusive groups (HU60 / HU256) |
| `errors.py` | Tango errors sorted into causes with a hint |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
