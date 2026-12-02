# docs - documentation of ANTARES-srv

Since 2026-12-02 the documentation of the two programs of this repository is here, beside the programs
(`programs/python_control`, `programs/beamtime_assistant`).

| Folder | Content |
|---|---|
| `technical/` | **The technical document** of both programs, for maintenance: `ANTARES-srv_Technical_Document_EN.pdf` (architecture, how each part works and where it is in the code, safety, data, deployment on srv11 / srv12, how to change and test things). Built from `technical/tools/` (`python build_pdf.py en`). `archive/`: the former document of Python Control alone (17 Nov 2026, English and French) |
| `python_control/` | Python Control: window tree, screenshots, acquisition modes |
| `beamtime_assistant/` | The Beamtime Assistant: the user guide (`USER_GUIDE.md`) and its images |

Where to start: the repository's `README.md` (what runs where, launchers, access switch), then the technical
document; `HANDOFF.md` for the state of the work.
