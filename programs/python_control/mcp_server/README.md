# mcp_server/ - MCP server for AI agents

`python -m mcp_server` (stdio). 54 tools; the 18 that act are marked `readOnlyHint: false` (`ACTING` in `server.py`).

| File | Role |
|---|---|
| `server.py`, `__main__.py` | The tools, built on `api/service.py` |
| `protocol.py` | MCP protocol (same file as the beamline's ARPES viewer) |
| `catalog.py`, `API.md` | Generated reference: `python -m mcp_server.catalog --write` |
| `intent.py` | `interpret_request`: the person's words -> the call, or numbered options when not sure |
| `local_chat.py` | `python -m mcp_server.local_chat`: a local model (llama.cpp) in a terminal chat, two tools, `[y/N]` before acting |

The tools of Data acquisition (`ACQUISITION` in `server.py`) go to the running Data acquisition program
(`POST /api/tools/<tool>` of its API, `api/bridge.py`). Tests: `tests/test_agent_acquisition.py`.

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
