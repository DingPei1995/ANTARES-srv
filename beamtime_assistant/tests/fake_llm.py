"""A fake OpenAI-compatible chat server (as llama.cpp's llama-server answers), for testing the runner without a
model: a fixed policy reads the conversation and answers with tool calls -- next_actions, then the first
suggestion; orientation questions are answered with the brighter family."""
pass  # (from __future__ import annotations: Python 3.7+)

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def policy(messages: 'list') -> 'dict':
    last = messages[-1]
    n = sum(1 for m in messages if m["role"] == "assistant")
    if last["role"] == "tool" and last.get("name") == "next_actions":
        data = json.loads(last["content"])
        acts = data["actions"]
        if not acts:
            return {"content": "Nothing to do."}
        a = acts[0]
        if a["action"] == "finish":
            return {"content": "All targets are done."}
        if a["action"] == "ask_user" and data["state"] == "ORIENT":
            return _call(n, "run_step", {"action": "set_orientation_goal", "args": {"family": "brighter"}})
        if a["action"] == "ask_user":
            return {"content": "I need the person: " + a["args"].get("question", "")}
        args = {k: v for k, v in a["args"].items() if not str(v).startswith("<")}
        return _call(n, "run_step", {"action": a["action"], "args": args})
    return _call(n, "next_actions", {})


def _call(n, name, args):
    return {"content": "<think>planning</think>Next.", "tool_calls": [
        {"id": f"call_{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class FakeLLM:
    def __init__(self):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                msg = policy(body["messages"])
                out = {"choices": [{"message": dict(role="assistant", **msg)}]}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
