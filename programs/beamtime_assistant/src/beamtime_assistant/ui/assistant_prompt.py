"""What the AI assistant (the main panel's card, ui/assistant_window.py) gives an AI app.

* The MCP settings, written once to <repository>/mcp_settings.txt: the server is `python -m
  beamtime_assistant.agent`, which works on the workbench open on screen (agent/link.py), so the same settings
  serve every beamtime.
* The prompt for this beamtime: where things are, how to start, and the options ticked in the panel (OPTIONS).
  The rules themselves are the server's instructions (agent/workflow.py), sent by the server.
"""
from __future__ import annotations

import json
import os
import sys

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(SRC)
SETTINGS_FILE = os.path.join(ROOT, "mcp_settings.txt")
OPENCODE_FILE = os.path.join(ROOT, "opencode.json")              # opencode CLI: run `opencode` in ROOT
WORKFLOW_FILE = os.path.join(ROOT, "agent_workflow.md")         # the server's instructions, for opencode

#: (key, label in the panel, ticked at first, what the prompt then says)
OPTIONS = (
    ("log", "Experiment log, written automatically", True,
     "Experiment log: the program writes every step to {log} by itself (time, target, step, motors moved, "
     "result). Give the reason of each step in run_step's \"why\", one sentence: it goes into the log. Do not "
     "write the log yourself."),
    ("update", "Experiment update after each target", True,
     "Experiment update: when a target is DONE, and whenever I ask, give me an update in a few lines: each "
     "target's state, the positions found, the judgments (verdict and why), the files measured, the next step. "
     "Take everything from status() and journal(); write nothing you did not read there."),
    ("ask", "Ask me before starting each target", True,
     "Before the first move on each target, ask me (ask_user) whether to go on with it."),
)


def mcp_entry() -> dict:
    python = sys.executable.replace("pythonw.exe", "python.exe")
    return {"mcpServers": {"beamtime-assistant": {"command": python, "args": ["-m", "beamtime_assistant.agent"],
                                                  "env": {"PYTHONPATH": SRC}}}}


def opencode_config(llm: dict | None = None) -> dict:
    """opencode's project configuration (opencode.json): the local model served by llama.cpp as an
    OpenAI-compatible provider, the Beamtime Assistant's MCP server, the workflow as instructions, and opencode's
    own file and shell tools off (the agent only needs the server's tools)."""
    llm = llm or {}
    base = llm.get("base_url") or "http://127.0.0.1:8080/v1"
    model = llm.get("model") or "qwen3.8-27b"
    python = sys.executable.replace("pythonw.exe", "python.exe")
    return {
        "$schema": "https://opencode.ai/config.json",
        "provider": {"llama.cpp": {"npm": "@ai-sdk/openai-compatible", "name": "llama.cpp (local)",
                                   "options": {"baseURL": base},
                                   "models": {model: {"name": model}}}},
        "model": f"llama.cpp/{model}",
        "instructions": [os.path.basename(WORKFLOW_FILE)],
        "mcp": {"beamtime-assistant": {"type": "local", "command": [python, "-m", "beamtime_assistant.agent"],
                                       "environment": {"PYTHONPATH": SRC}, "enabled": True, "timeout": 600000}},
        "tools": {"bash": False, "edit": False, "write": False, "patch": False, "webfetch": False},
    }


def write_opencode_files(llm: dict | None = None) -> str:
    """opencode.json and agent_workflow.md in the repository folder (written when missing or out of date)."""
    from ..agent.workflow import INSTRUCTIONS
    for path, text in ((OPENCODE_FILE, json.dumps(opencode_config(llm), indent=2) + "\n"),
                       (WORKFLOW_FILE, "# Beamtime Assistant: how to work (the MCP server's instructions)\n\n"
                                       + INSTRUCTIONS)):
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() == text:
                    continue
        except OSError:
            pass
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        except OSError:
            return ""
    return OPENCODE_FILE


def settings_text() -> str:
    return ("Beamtime Assistant -- MCP settings of the AI app (Claude desktop, LM Studio, ...). Set once.\n\n"
            "Add this entry to the app's MCP settings (Claude desktop: Settings > Developer > Edit config, file\n"
            "claude_desktop_config.json; LM Studio: Program > Install > Edit mcp.json), then restart the app.\n"
            "The server works on the Beamtime Assistant open on screen (start it first); nothing in it changes\n"
            "from one beamtime to the next. The prompt of each beamtime: the main panel > AI assistant > Copy the "
            "prompt.\n\n" + json.dumps(mcp_entry(), indent=2) + "\n")


def write_settings_file(path: str = SETTINGS_FILE) -> str:
    """Write mcp_settings.txt if it is missing or out of date (another Python, another folder)."""
    text = settings_text()
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return path
    except OSError:
        pass
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except OSError:
        return ""
    return path


def prompt(assistant, options=None) -> str:
    st = assistant.settings
    chosen = [key for key, _l, on, _t in OPTIONS if on] if options is None else list(options)
    targets = ", ".join(assistant.stage.target_names()) or "none marked yet"
    places = {"log": os.path.join(assistant.work_path, "experiment_log.md")}
    optic = ("macro mirror (no optic at the sample: the focus steps are left out)"
             if getattr(assistant.stage, "no_optic", False) else assistant.stage.optic)
    lines = [
        "You help me run a nano-ARPES beamtime at ANTARES (SOLEIL) with the Beamtime Assistant, through its MCP "
        "server \"beamtime-assistant\" (follow the instructions it sends).",
        f"Backend: {st['backend']}. Data folder: {assistant.data.path}. Plate: {st['plate']}, optic: "
        f"{optic}. Targets: {targets}.",
        "Start with status(), then next_actions(), and run the steps one at a time with run_step. Moves and scans "
        "wait for my approval in the assistant's window; never invent positions or measured values. Ask me which "
        "targets to measure and what to measure on them before the first move. Use only the tools of the server. "
        "While I measure in Data acquisition or move with Go to position, your moves and scans are refused: wait.",
    ]
    lines += [text.format(**places) for key, _l, _on, text in OPTIONS if key in chosen]
    return "\n".join(lines)
