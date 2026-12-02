# -*- coding: utf-8 -*-
"""
mcp_server/catalog.py
=====================
The reference an agent reads instead of the source: ``API.md`` beside this module, as the
agent reference of ARPES viewer (arpes_viewer/agent/catalog.py -> API.md).

Generated, never written by hand, from the program itself:

1. the MCP tools (mcp_server/server.py: name, reads / acts, arguments, description);
2. the HTTP routes of the local API (the docstring of api/http_server.py) and how to get the token;
3. the methods of api/service.py, which both of them call.

Because it is generated, it cannot fall behind unnoticed: ``tests/test_catalog.py`` regenerates
it and fails when the file differs. After every change to the tools, the routes or the service::

    python -m mcp_server.catalog --write
"""
import inspect
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "API.md")

HEADER = """# ANTARES interface (Python Control) -- the agent's reference

*Generated from the program by `python -m mcp_server.catalog --write`; do not edit by hand. A test
fails when it is out of date.*

Read this before anything else: it is everything an agent can do, by name.

## How to use it

Three routes, the same rules (api/service.py): reading is always allowed; acting needs
`read_only: false` **and** `agent_control_enabled: true` in config/settings.json, and only the
commands and set-points the interface offers can be used.

1. **MCP** (no window needed): `python -m mcp_server` (or `python mcp_server/server.py`), stdio,
   protocol of ARPES viewer (`mcp_server/protocol.py`). Tools in section 1; `readOnlyHint` is true
   for every tool that only reads.
2. **HTTP API of a running program** (127.0.0.1): the main panel on port 8765, Data acquisition on
   8766. Every request carries `X-API-Token`; port and token are in
   `~/.antares_supervision/agent_bridge_<main|acquisition>.json`, written at each start
   (`api/bridge.py`; from Python: `bridge.request("scans/status")`). Routes in section 2.
3. **Python**, in this folder: `api.service.Service` (section 3).

Working rules: call `get_status` first; run `scan_dry_run` before `start_scan`; an error says what
was wrong -- read it rather than retrying; never go around the read-only switch.
"""


def _args(schema):
    props, required = schema.get("properties", {}), set(schema.get("required", []))
    parts = []
    for name, spec in props.items():
        kind = spec.get("type", "")
        if spec.get("enum"):
            kind = " / ".join(spec["enum"])
        parts.append("`%s%s`%s" % (name, "*" if name in required else "", " (%s)" % kind if kind else ""))
    return ", ".join(parts) or "-"


def tools_reference():
    from mcp_server.server import ACTING, TOOLS
    lines = ["## 1. MCP tools (%d)" % len(TOOLS), "",
             "`*` = required. **acts**: changes something (beamline, interface state, a scan); the others only read.",
             "", "| Tool | | Arguments | What it does |", "|---|---|---|---|"]
    for t in TOOLS:
        lines.append("| `%s` | %s | %s | %s |" % (t["name"], "**acts**" if t["name"] in ACTING else "reads",
                                                    _args(t["inputSchema"]), " ".join(t["description"].split())))
    return lines


def routes_reference():
    from api import http_server
    lines = ["## 2. HTTP routes", "", "```"]
    for line in (http_server.__doc__ or "").splitlines():
        if line.strip().startswith(("GET", "POST")):
            lines.append(line.strip())
    lines += ["```", ""]
    return lines


def service_reference():
    from api.service import Service
    lines = ["## 3. api.service.Service", "", "| Method | What it does |", "|---|---|"]
    for name, member in inspect.getmembers(Service, inspect.isfunction):
        if name.startswith("_"):
            continue
        signature = str(inspect.signature(member)).replace("(self, ", "(").replace("(self)", "()")
        doc = " ".join((inspect.getdoc(member) or "").split("\n\n")[0].split()) or "-"
        lines.append("| `%s%s` | %s |" % (name, signature.replace("|", "\\|"), doc.replace("|", "\\|")))
    return lines


def build():
    return "\n".join([HEADER] + tools_reference() + [""] + routes_reference() + service_reference()) + "\n"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    text = build()
    if "--write" in argv:
        with open(PATH, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("written: %s" % os.path.normpath(PATH))
        return 0
    try:
        with open(PATH, encoding="utf-8") as fh:
            current = fh.read()
    except OSError:
        current = ""
    if current != text:
        print("mcp_server/API.md is out of date: python -m mcp_server.catalog --write")
        return 1
    print("mcp_server/API.md is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
