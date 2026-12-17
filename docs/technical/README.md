# Technical documents of ANTARES-srv

Since 2026-12-17 the technical document is split into three documents (owner): each is updated on its own, so a new
function does not mean rewriting the whole document.

| Document | For | Update it when |
|---|---|---|
| `ANTARES-srv_Technical_1_Architecture_EN.pdf` | **Architecture and hardware maintenance**: how a window reaches the hardware (UI -> Python -> Gateway -> PyTango), the scan engine underneath, data, safety, deployment, and **what to edit when the hardware changes** (a motor replaced, a device or detector added) | the architecture, the deployment or a hardware procedure changes (rarely) |
| `ANTARES-srv_Technical_2_User_Interface_EN.pdf` | **User interface and functions, and how to change them without AI help**: the configuration files of the windows (`config/layout.json`, `config/acquisition.json` ...), the scan forms, new scans from the existing modules (generic Plan), the Data viewer, the Beamtime Assistant's windows, the catalogue of the functions of today, the checklist after a change | a function is added, removed or moved (often) |
| `ANTARES-srv_Technical_3_AI_Assistant_EN.pdf` | **AI assistant and agent interfaces**: HTTP API, MCP servers, the Beamtime Assistant's agent and routine loop, their safety and configuration, what SOLEIL must allow, the steps to open it | the agent interfaces change or the AI assistant is opened |

How to use the programs during a beamtime: the user guide, `../beamtime_assistant/USER_GUIDE.md`.

Build (reportlab, matplotlib, pypdfium2 for the preview):

    cd docs/technical/tools
    python build_pdf.py                 # all three (or: architecture | ui | ai)
    python diagrams.py en               # only when a diagram changed

Text: `tools/content_architecture.py`, `tools/content_ui.py`, `tools/content_ai.py`; code excerpts `tools/snippets.py`.
`archive/`: former versions (the single document of 2 Dec 2026 updated to 17 Dec 2026, `ANTARES-srv_Technical_Document_EN_v2.pdf`;
Python Control alone, 17 Nov 2026, English and French).
