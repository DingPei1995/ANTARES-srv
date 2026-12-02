# api/ - local HTTP API for agents and programs

| File | Role |
|---|---|
| `service.py` | Everything an agent may ask, with the agent rules (acting needs `read_only: false` **and** `agent_control_enabled: true`) |
| `http_server.py` | JSON API on 127.0.0.1 (8765 main panel, 8766 Data acquisition); every request needs the `X-API-Token` header |
| `bridge.py` | Writes port + random token to `~/.antares_supervision/`; small client |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
