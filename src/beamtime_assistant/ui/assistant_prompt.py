"""What ARPES viewer's AI assistant (the Beamtime Assistant's panel, viewer_side.py) gives an AI app: the MCP
server entry of the Beamtime Assistant and a first prompt. The rules themselves are the server's instructions
(agent/workflow.py), sent by the server; the prompt only says where things are and how to start."""
from __future__ import annotations

import json
import os
import sys

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def mcp_settings(assistant) -> str:
    python = sys.executable.replace("pythonw.exe", "python.exe")
    return json.dumps({"mcpServers": {"beamtime-assistant": {
        "command": python, "args": ["-m", "beamtime_assistant.agent", "--data-folder", assistant.data.path],
        "env": {"PYTHONPATH": SRC}}}}, indent=2)


def prompt(assistant) -> str:
    st = assistant.settings
    targets = ", ".join(assistant.stage.target_names()) or "none marked yet"
    return (
        "You help me run a nano-ARPES beamtime at ANTARES (SOLEIL) with the Beamtime Assistant, through its MCP "
        "server \"beamtime-assistant\" (follow the instructions it sends).\n"
        f"Backend: {st['backend']}. Data folder: {assistant.data.path}. Plate: {st['plate']}, optic: "
        f"{assistant.stage.optic}. Targets: {targets}.\n"
        "Start with status(), then next_actions(), and run the steps one at a time with run_step. Moves and scans "
        "wait for my approval in the assistant's window; never invent positions or measured values. Ask me which "
        "targets to measure and what to measure on them before the first move. The data are shown in ARPES "
        "viewer (experimental version); say which file each judgment used.")
