# mcp_server/ - MCP server for AI agents

`python -m mcp_server` (stdio). 34 tools; the 10 that act are marked `readOnlyHint: false` (`ACTING` in `server.py`).

| File | Role |
|---|---|
| `server.py`, `__main__.py` | The tools, built on `api/service.py` |
| `protocol.py` | MCP protocol (same file as the beamline's ARPES viewer) |
| `catalog.py`, `API.md` | Generated reference: `python -m mcp_server.catalog --write` |

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
