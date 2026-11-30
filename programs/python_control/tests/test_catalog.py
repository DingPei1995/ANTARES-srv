#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The agent interface follows ARPES viewer (the reference):

- mcp_server/API.md is generated and up to date (python -m mcp_server.catalog --write);
- mcp_server/protocol.py is ARPES viewer's agent/protocol.py (only its first paragraph differs);
- the MCP server answers as ARPES viewer's: protocol versions, capabilities, readOnlyHint, tool
  errors, unknown tool, parse error, batches, notifications.

    python tests/test_catalog.py
"""
import io
import json
import os
import sys

os.environ["ANTARES_SIM_SNAPSHOT"] = "off"          # the tests use the invented values, not data/sim_snapshot.json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def main():
    from mcp_server import catalog, protocol
    from mcp_server.server import ACTING, TOOLS, build_server
    with open(catalog.PATH, encoding="utf-8") as fh:
        check("mcp_server/API.md is up to date (python -m mcp_server.catalog --write)", fh.read() == catalog.build())
    names = [t["name"] for t in TOOLS]
    check("every MCP tool is in API.md", all("`%s`" % n in catalog.build() for n in names))
    check("protocol: the same versions as ARPES viewer", protocol.PROTOCOL_VERSIONS == ("2025-06-18", "2025-03-26",
                                                                                        "2024-11-05"))

    class FakeService(object):
        def status(self):
            return {"backend": "simulation", "read_only": True}

        def read_attribute(self, device, attribute):
            raise RuntimeError("device %s not found" % device)
    server = build_server(FakeService())
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             [{"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
              {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_status", "arguments": {}}}],
             {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
              "params": {"name": "read_attribute", "arguments": {"device": "a/b/c", "attribute": "x"}}},
             {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "read_attribute",
                                                                            "arguments": {"device": "a/b/c"}}},
             {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "nope"}},
             {"jsonrpc": "2.0", "id": 7, "method": "nope"}]
    stdin = io.StringIO("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
    stdout = io.StringIO()
    server.serve(stdin, stdout)
    replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
    init, batch, error, missing, unknown, method, parse = replies
    check("initialize: unknown version -> the newest, tools capability without listChanged",
          init["result"]["protocolVersion"] == "2025-06-18"
          and init["result"]["capabilities"] == {"tools": {"listChanged": False}} and init["result"]["instructions"])
    listed = {t["name"]: t for t in batch[0]["result"]["tools"]}
    check("tools/list: every tool with readOnlyHint, false exactly for the tools that act",
          set(listed) == set(names) and all(listed[n]["annotations"]["readOnlyHint"] == (n not in ACTING)
                                             for n in names))
    check("batch answered as a list; a notification gets no reply", isinstance(batch, list) and len(replies) == 7)
    check("tool result as JSON text", json.loads(batch[1]["result"]["content"][0]["text"])["backend"] == "simulation")
    check("an error inside a tool is a tool error with its text", error["result"]["isError"]
          and "a/b/c not found" in error["result"]["content"][0]["text"])
    check("a missing argument is a tool error naming what the tool takes", missing["result"]["isError"]
          and "takes: device, attribute" in missing["result"]["content"][0]["text"])
    check("unknown tool / method / parse error are protocol errors", unknown["error"]["code"] == -32602
          and method["error"]["code"] == -32601 and parse["error"]["code"] == -32700)
    print("\n%d checks, %d failed" % (len(CHECKS), CHECKS.count(False)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
