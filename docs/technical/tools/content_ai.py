# -*- coding: utf-8 -*-
"""Part 3 of the technical documents of ANTARES-srv: the AI assistant and the agent interfaces.

FUTURE WORK (owner, 2026-12-17): the AI assistant is hidden on the servers until SOLEIL gives the permissions it
needs. This part says what exists, how it is protected, how it is configured, what SOLEIL must allow and the
steps to open it. Update it when the agent interfaces change or the AI assistant is opened. The foundation is
Part 1 (content_architecture.py), the windows and functions Part 2 (content_ui.py).
Blocks: see build_pdf.build()."""

META = {
    "file": "ANTARES-srv_Technical_3_AI_Assistant_EN.pdf",
    "title": "ANTARES-srv - Technical document, Part 3: AI assistant and agent interfaces",
    "author": "ANTARES beamline",
    "subject": "The HTTP API and MCP servers of Python Control and the Beamtime Assistant, the routine loop and its "
               "agent, their safety, configuration, and what SOLEIL must allow before they are opened",
    "cover_kicker": "SYNCHROTRON SOLEIL  ·  ANTARES BEAMLINE  ·  PART 3 OF 3",
    "cover_title": "AI assistant and agent interfaces",
    "cover_subtitle": "ANTARES-srv technical document: what exists, how it is protected, and what is needed to open it",
    "header": "ANTARES-srv – Part 3: AI assistant and agent interfaces",
    "header_right": "Version 3.0 · 17 December 2026",
    "footer": "Repository ANTARES-srv · docs/technical (Part 3 of 3)",
    "page": "Page",
    "toc": "Contents",
    "cover_blocks": [
        ("p", "Both programs can be used by other programs and by AI agents, not only by a person at the screen. "
              "**Python Control** offers a local HTTP API and an MCP server (Model Context Protocol, how an AI agent "
              "calls the tools of a program). The **Beamtime Assistant** has a routine loop (go to a target, locate "
              "it, focus, orient, measure) that an AI agent can run through its own MCP server, with every move waiting "
              "for a person's approval. On the beamline servers these are **switched off and hidden** until SOLEIL "
              "allows them; this part describes them so that the work can be resumed then."),
        ("table", (["Document", "Content", "Changes"], [
            ["Part 1: Architecture and hardware maintenance", "Layers, Tango, scan engine, data, safety, "
             "deployment, hardware changes", "Rarely"],
            ["Part 2: User interface and functions", "How the windows are described and changed; new functions "
             "and scans", "With every new function"],
            ["**Part 3 (this one)**: AI assistant and agent interfaces", "HTTP API, MCP servers, the agent, safety, "
             "configuration, what SOLEIL must allow", "When the AI assistant is opened"],
        ], [2.0, 3.0, 1.8])),
        ("safe", "**State on 17 December 2026.** On srv11 / srv12 the AI assistant card of the Beamtime Assistant is "
                 "hidden (`site/sitecustomize.py`: `ui.ai_assistant` false) and Python Control's agents may read "
                 "and dry-run only (`agent_control_enabled` false). Everything here has been tested in simulation "
                 "(the digital twin, fake devices), not on the beamline."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "What exists"),
    ("table", ["Interface", "Program", "Started by", "What it can do"], [
        ["HTTP API (`api/http_server.py`)", "Python Control", "the program itself (127.0.0.1:8765 main panel, 8766 Data acquisition alone)", "Every function of `api/service.py`: read, panels, one-key positions, scans, data connection"],
        ["MCP server (`python -m mcp_server`)", "Python Control", "an MCP client (an AI app)", "55 tools on `api/service.py`; the 18 that act are marked `readOnlyHint: false`"],
        ["Local chat (`python -m mcp_server.local_chat`)", "Python Control", "a person in a terminal", "A local model (llama.cpp) with two tools; the person answers `[y/N]` before every call that acts"],
        ["Agent MCP server (`python -m beamtime_assistant.agent`)", "Beamtime Assistant", "an AI app, on the Assistant open on screen", "The routine loop: `status`, `next_actions`, `run_step`, `wait_approval`, `ask_user`, `judgment`, `journal`, `stop`; Data acquisition: `acquisition_scans`, `acquisition_state`, `propose_acquisition_scan`"],
        ["AI assistant window (`ui/assistant_window.py`)", "Beamtime Assistant", "its card (hidden on the servers)", "The prompt for an AI app, the agent's steps, what waits for approval, the journal"],
    ], [2.0, 1.3, 1.9, 2.6]),
    ("p", "Both MCP servers follow the conventions of the beamline's ARPES viewer (the same protocol file "
          "`protocol.py`, `readOnlyHint` on every tool, a generated reference: `mcp_server/API.md`, "
          "`agent/API.md`). The references are generated from the code and checked by the tests, so they are the "
          "exact list of tools and arguments."),

    # ------------------------------------------------------------------ 2
    ("h1", "Python Control's HTTP API and MCP server"),
    ("code", "service_rules", "api/service.py (shortened)"),
    ("ul", [
        "The HTTP API listens on `127.0.0.1` only. Each start writes a random token to "
        "`~/.antares_supervision/agent_bridge_<program>.json`, readable by the user only; every request must carry it "
        "in `X-API-Token`.",
        "The MCP server is a separate process over stdio. The tools of Data acquisition (scans, scan lists, setup, "
        "beam-loss restart, data connection, data format) are sent to the running Data acquisition program "
        "(`POST /api/tools/<tool>`, `api/bridge.py`), so they act on that program and show in its window. The Data "
        "acquisition hosted in the Beamtime Assistant has its API off by design.",
        "Acting needs `read_only: false` **and** `agent_control_enabled: true`, then still passes the Gateway "
        "(Part 1). A value written to a set-point is checked as in the windows: the staff's motor limits, the axis "
        "limits and, for the stage axes, the anti-collision check. The password of a proposal is never sent through "
        "an agent.",
        "Small local models: `interpret_request` (`mcp_server/intent.py`) turns the person's words into the call, or "
        "into numbered options when it is not sure, which the model shows to the person.",
    ]),
    ("code", "mcp_config", "Client configuration and an HTTP call"),

    # ------------------------------------------------------------------ 3
    ("h1", "The Beamtime Assistant's agent"),
    ("asset", "docs/beamtime_assistant/images/14_ai_assistant.png", 0.85, "The AI assistant window (hidden on the servers): the prompt for an AI app, the agent's steps, the journal."),
    ("h2", "The routine loop"),
    ("p", "`loop/experiment.py` runs the steps a beamtime repeats for each target: GOTO (bring it onto the beam), "
          "LOCATE (a SPEM, compared with the expected image), FOCUS, ORIENT (a map, the symmetry), MEASURE. Each step "
          "proposes moves and scans; the proposals wait in the approval queue (`loop/proposals.py`); the journal "
          "(`loop/journal.py`) keeps what was done and why. The thresholds are in `configs/assistant.json` "
          "(`criteria`, `routine`, `scan_templates`)."),
    ("h2", "The agent"),
    ("p", "An AI app (Claude, or a local model) runs the loop through the agent's MCP server: it asks `status` and "
          "`next_actions`, runs a step with `run_step`, waits for the person with `wait_approval`, asks a question "
          "with `ask_user`, gives its judgment of an image with `judgment`. The tools that act are listed in "
          "`agent/tools.py` `ACTING`. The workflow text given to the model is `agent/workflow.py`. The server works on "
          "the Assistant open on screen through a link file; moves and questions wait for the person in its agent "
          "window."),
    ("asset", "docs/beamtime_assistant/images/15_agent_window.png", 0.8, "The agent window: what waits for approval, the questions to the person."),
    ("h2", "The agent and Data acquisition"),
    ("p", "Besides the routine, the agent can use Python Control's Data acquisition of the main panel (owner, "
          "2026-12-17; `ui/acquisition_host.py`, the `agent_*` methods): `acquisition_scans` lists the scans of the "
          "cards that are not staff only (`config/acquisition_window.json`) with their fields and the parameters last "
          "used in their windows; `acquisition_state` reads the scan running or the last one and the data connection; "
          "`propose_acquisition_scan(scan, parameters, why)` fills the parameters not given from the window's last "
          "ones, checks them as a start in Data acquisition does (form, limits, anti-collision, size, data connected) "
          "and puts the scan in the approval queue. It **always** waits for the person, whatever the autonomy (L2 "
          "included). Approved, it runs in Data acquisition itself: its window shows the scan's page, the Data "
          "viewer follows it, the file goes to the project's Data storage. The agent's `stop` stops it."),

    # ------------------------------------------------------------------ 4
    ("h1", "Safety"),
    ("safe", "**Rule.** Every move and scan of the Beamtime Assistant's loop or agent goes through `control/safety.py` "
             "and the approval queue. Only the window approves; no tool of an agent can. A plan with a problem is "
             "refused before anything is sent, and no approval can override it. Underneath, Python Control's "
             "Gateway still applies the access switch, its two locks and the action log."),
    ("h2", "The safety plan"),
    ("p", "`plan_move(current, target, stage, beamline, settings)` orders the axes - away from the analyser and the "
          "optic first (SN up, the optic upstream), then the rotations, then the translations and the piezo, towards "
          "them last - checks every value against Python Control's limits and QuickAlignment's ranges, and checks the "
          "plate against the analyser and the optic with QuickAlignment's anti-collision model after **every** step. "
          "It also says which steps are outside the envelope (`envelope.max_step` per axis)."),
    ("code", "plan_move", "control/safety.py (shortened)"),
    ("h2", "Approvals and autonomy"),
    ("table", ["Autonomy (setting autonomy)", "Moves and scans of the loop / agent"], [
        ["L0", "Advice only: shown, never run"],
        ["L1 (default)", "Every one waits for the person's approval in the agent window"],
        ["L2", "Inside the envelope (`envelope`: largest step per axis, scan points, scan minutes) they run without approval; the others wait"],
    ], [1.6, 5.2]),
    ("h2", "Other guards"),
    ("ul", [
        "On the beamline nothing can act unless the access switch is on WRITE (Part 1).",
        "While a scan of Data acquisition runs (the person's or an approved one of the agent, here or on the other "
        "server through the scan lock), or Go to position moves, the agent's moves and scans are refused "
        "(`Assistant.busy_elsewhere`), checked when proposed and again when sent; the main chamber motors also "
        "refuse every hand move during a scan (Python Control's `scan_guard`).",
        "STOP (agent window, MCP tool `stop`) stops the scan and sends Stop to every stage and optic axis.",
        "With the macro mirror (Current optics) the loop leaves out the focus steps and moves no optic axis.",
    ]),

    # ------------------------------------------------------------------ 5
    ("h1", "Configuration"),
    ("table", ["Setting", "Where", "Meaning"], [
        ["`agent_control_enabled`", "Python Control `config/settings.json`; Assistant `tango.agent_control_enabled`", "Agents may act (else read and dry-run only); forced off on the servers on READ"],
        ["`ui.ai_assistant`", "Assistant settings (forced false on the servers by `site/sitecustomize.py`)", "The AI assistant card shown or hidden"],
        ["`llm`", "`configs/assistant.json`", "The model: `base_url` (an OpenAI-compatible server, e.g. llama.cpp), `model`, `api_key`, `temperature`, `max_tokens`, `vision`, `max_tool_calls_per_turn`, `image_max_px`"],
        ["`autonomy`, `envelope`", "`configs/assistant.json`", "L0 / L1 / L2; the limits of what may run without approval at L2"],
        ["`criteria`, `routine`, `scan_templates`", "`configs/assistant.json`", "Thresholds of the loop's judgments; the steps; the scans each step proposes"],
        ["`mcp_settings.txt`, `opencode.json`, `agent_workflow.md`", "written by the Assistant at start", "The MCP entry and the workflow text for the AI app"],
    ], [1.9, 2.4, 2.5]),

    # ------------------------------------------------------------------ 6
    ("h1", "What SOLEIL must allow"),
    ("p", "The AI assistant is opened only when SOLEIL has agreed to the points below. They are questions for the IT "
          "department and the safety officers; the answers decide the settings."),
    ("table", ["Point", "Question", "Settings concerned"], [
        ["Where the model runs", "A model on a SOLEIL computer (llama.cpp on a server with a GPU, or the analyser PC), or a model service outside SOLEIL (network access from srv11 / srv12)?", "`llm.base_url`, `llm.model`, network"],
        ["What may leave the beamline", "Images and positions of a proposal sent to the model: allowed? Only to a model inside SOLEIL?", "`llm.vision`, `image_max_px`"],
        ["Who may act", "May an agent move motors and start scans (with every move approved by a person), or only advise?", "`agent_control_enabled`, `autonomy`"],
        ["Independent protection", "Tango Access Control (TAC): a guarantee on the control system side, not only in these programs", "Tango database"],
        ["Accounts and keys", "Which account runs the agent; where an API key is kept (never in the repository)", "`llm.api_key` (empty in the repository)"],
        ["Records", "How long the journal and the action log are kept; who reads them", "`loop/journal.py`, `logs/actions.log`"],
    ], [1.5, 3.6, 1.7]),

    # ------------------------------------------------------------------ 7
    ("h1", "Steps to open it"),
    ("ul", [
        "**Read only, on a server:** with Data acquisition open, `python -m mcp_server --list-tools` and one read tool "
        "(e.g. `get_acquisition_state`) show the program's state.",
        "**Refusals:** a write of a stage motor through the API is refused by the anti-collision check where it "
        "should be (needs the real positions); a write while the switch is READ is refused and logged.",
        "**A model:** a small local model with `python -m mcp_server.local_chat --once \"...\"`: which requests it gets "
        "right, which come back as options.",
        "**The Assistant's agent at L0, then L1**, on one target with the person approving every step; the journal read "
        "afterwards.",
        "**Then** `ui.ai_assistant` true on the servers (`site/sitecustomize.py`), the user guide's AI section, and "
        "this part updated with what was found.",
    ]),

    # ------------------------------------------------------------------ 8
    ("h1", "Maintenance"),
    ("table", ["Change", "Also do"], [
        ["A tool of Python Control's API / MCP", "`api/service.py`, `mcp_server/server.py` (`ACTING` if it acts); `python -m mcp_server.catalog --write`; `tests/test_catalog.py`, `tests/test_agent_acquisition.py`"],
        ["A tool, step or workflow text of the Assistant's agent", "`agent/tools.py` (`ACTING` if it acts), `agent/workflow.py`; `python -m beamtime_assistant.agent.catalog --write` (with `src/` on the path); `python -m pytest`"],
        ["The loop or its thresholds", "`loop/experiment.py`, `configs/assistant.json`; the twin tests (`python -m pytest`; the twin's loop tests only when the owner asks)"],
        ["The AI assistant window", "the user guide and its screenshots (`twin/screenshots.py`)"],
    ], [2.4, 4.4]),
]
