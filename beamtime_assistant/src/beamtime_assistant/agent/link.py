"""How the Beamtime Assistant's MCP server reaches the workbench that is open (ui/workbench_link.py).

The workbench writes its address and token to a file in the user's folder when it starts and removes it when it
closes. The MCP server an AI app starts (python -m beamtime_assistant.agent) reads it, so the agent works on the
experiment open on screen: the same plate, targets and positions; its moves wait for approval in the workbench's
window; its steps appear in ARPES viewer's AI assistant. The MCP settings are then the same for every beamtime
(written once to mcp_settings.txt).
"""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import os
import socket

FOLDER = os.path.join(os.path.expanduser("~"), ".antares_beamtime_assistant")


def path() -> 'str':
    """The link file (BTA_LINK_FILE: another one, e.g. for the tests)."""
    return os.environ.get("BTA_LINK_FILE") or os.path.join(FOLDER, "workbench.json")


def write(host: 'str', port: 'int', token: 'str') -> 'None':
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    with open(path(), "w", encoding="utf-8") as fh:
        json.dump({"host": host, "port": int(port), "token": token, "pid": os.getpid()}, fh)
    try:
        os.chmod(path(), 0o600)
    except OSError:
        pass


def read() -> 'dict | None':
    try:
        with open(path(), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def remove(token: 'str') -> 'None':
    info = read()
    if info and info.get("token") == token:
        try:
            os.remove(path())
        except OSError:
            pass


def ask(action: 'str', timeout: 'float' = 30.0, info: 'dict | None' = None, **fields) -> 'dict':
    """One request to the workbench (no Qt here)."""
    info = info or read()
    if not info:
        raise ConnectionError("No Beamtime Assistant workbench is open.")
    request = dict(fields, action=action, token=info["token"])
    with socket.create_connection((info["host"], int(info["port"])), timeout=timeout) as sock:
        sock.sendall(json.dumps(request).encode("utf-8") + b"\n")
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(1 << 20)
            if not chunk:
                break
            data += chunk
    if not data:
        raise ConnectionError("The workbench closed the connection.")
    return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
