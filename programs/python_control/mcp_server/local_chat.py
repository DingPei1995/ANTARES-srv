# -*- coding: utf-8 -*-
"""
A local model talks to Python Control (2026-12-16): a chat in the terminal against an OpenAI-compatible server on
this computer (llama.cpp's llama-server, LM Studio, Ollama's /v1), with the tools of mcp_server/server.py.

    llama-server -m <model>.gguf --jinja -c 16384 --port 8080       (tool calls need --jinja)
    python -m mcp_server.local_chat                                 settings "local_llm" (config/settings.py)
    python -m mcp_server.local_chat --url http://127.0.0.1:8080/v1 --model qwen --tools all
    python -m mcp_server.local_chat --once "start a SPEM dry run"   one request, then stop (tests, scripts)

Made for SMALL models (owner, 2026-12-16: "a local small model understands the person's words; when it is not sure
what the person wants, it offers the possible readings and the person says which one"):

* "guided" tools (default): only two. interpret_request(text) turns the person's words into the call to make, or
  into numbered options when it is not sure (mcp_server/intent.py); run_tool(tool, arguments) makes a call. The
  model does not have to choose among 50 tools: it translates, shows the options, and passes the call on.
  "--tools all": every tool of the MCP server as well (for larger models).
* The program, not the model, asks before a call that acts: "Run start_scan {...}? [y/N]" in the terminal; "no" sends
  nothing and the model is told so. The Service's rules apply as for every agent: read-only switch,
  agent_control_enabled, motor limits, anti-collision, one scan at a time.
* The tools of Data acquisition go to the running Data acquisition program (as from the MCP server).
* The model's reasoning (<think>...</think>) is not shown or sent back; tool results are cut to 4000 characters.

Standard library only; nothing leaves this computer except to the model's URL.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from api.service import ApiError                       # noqa: E402
from mcp_server.server import ACTING, TOOLS, call_tool  # noqa: E402

THINK = re.compile(r"<think>.*?</think>", re.S)
MAX_RESULT = 4000

SYSTEM = """\
You help a person run the ANTARES beamline (nano-ARPES, SOLEIL) with the program Python Control.
Talk in the person's language. Keep tool names, device names and numbers as they are ("." for decimals).

HOW TO WORK:
1. For every request, call interpret_request with the request translated to plain English.
2. status "clear": say in one sentence what will be done (its "meaning"), then call run_tool with its next_call.
   The program asks the person to confirm a call that acts; you do not need to ask again.
3. status "unclear" or "not_understood": show the person the numbered options of "ask_user" exactly, in their
   language, and wait. When they answer with a number, call run_tool with that option's next_call. When they say
   it in other words, call interpret_request again. NEVER choose an option yourself.
4. After run_tool, tell the person the result in one or two sentences: what happened, numbers as given.
   An error or a refusal: say why (its text); do not retry the same call.
5. Never invent devices, values or results. If the person says stop: run_tool control_scan {"action": "stop"}.
"""

GUIDED = [
    {"name": "interpret_request",
     "description": "Turn the person's request (in English) into the call to make; 'unclear': numbered options to "
                    "show the person.",
     "inputSchema": {"type": "object", "required": ["text"],
                     "properties": {"text": {"type": "string", "description": "the request, in English"}}}},
    {"name": "run_tool",
     "description": "Make a call: the next_call of interpret_request (clear), or of the option the person chose.",
     "inputSchema": {"type": "object", "required": ["tool"],
                     "properties": {"tool": {"type": "string"}, "arguments": {"type": "object"}}}},
]


class LLMError(RuntimeError):
    pass


def openai_tools(tools):
    return [{"type": "function", "function": {"name": t["name"], "description": " ".join(t["description"].split()),
                                              "parameters": t["inputSchema"]}} for t in tools]


class Client(object):
    """POST <base_url>/chat/completions of an OpenAI-compatible server."""

    def __init__(self, cfg):
        self.cfg = cfg

    def chat(self, messages, tools):
        body = {"model": self.cfg.get("model", "local"), "messages": messages, "tools": tools, "tool_choice": "auto",
                "temperature": float(self.cfg.get("temperature", 0.2)),
                "max_tokens": int(self.cfg.get("max_tokens", 1024)), "stream": False}
        headers = {"Content-Type": "application/json"}
        if self.cfg.get("api_key"):
            headers["Authorization"] = "Bearer " + self.cfg["api_key"]
        req = urllib.request.Request(self.cfg["base_url"].rstrip("/") + "/chat/completions",
                                     data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg.get("timeout_s", 300))) as reply:
                content = json.loads(reply.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise LLMError("the model server answered %s: %s" % (exc.code, exc.read().decode("utf-8", "replace")[:300]))
        except OSError as exc:
            raise LLMError("the model server at %s cannot be reached (%s). Start it first (llama-server ... --jinja)"
                           % (self.cfg["base_url"], exc))
        try:
            return content["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("unexpected answer of the model server: %s" % str(content)[:300])


def policy_tier(tool, arguments):
    """Return 'auto', 'approve', or 'blocked' for a local-chat tool call."""
    args = arguments if isinstance(arguments, dict) else {}
    if tool == "scan_dry_run":
        return "auto"
    if tool == "control_scan" and str(args.get("action") or "").lower() == "stop":
        return "auto"
    if tool == "start_homing":
        return "blocked"
    if tool == "emergency_action" and str(args.get("action") or "").lower() != "stop_all_motors":
        return "blocked"
    if tool in ACTING:
        return "approve"
    return "auto"


class Chat(object):
    """One conversation. ask(question) -> bool is how the program asks the person before a call that acts."""

    def __init__(self, service, client, mode="guided", ask=None, say=None, max_calls=8):
        self.service, self.client, self.mode, self.max_calls = service, client, mode, max_calls
        self.ask = ask or _ask_terminal
        self.say = say or (lambda text: print(text, flush=True))
        tools = GUIDED + ([t for t in TOOLS if t["name"] != "interpret_request"] if mode == "all" else [])
        self.tools = openai_tools(tools)
        self.messages = [{"role": "system", "content": SYSTEM}]
        self.calls = []                                 # (tool, arguments, sent?) of this conversation

    def run(self, tool, arguments):
        """A call of the model, governed by policy_tier (auto / approve / blocked). Returns JSON text for the model."""
        arguments = arguments if isinstance(arguments, dict) else {}
        if tool == "run_tool":
            tool, arguments = arguments.get("tool"), arguments.get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = {}
        tier = policy_tier(tool, arguments)
        if tier == "blocked":
            self.calls.append((tool, arguments, False))
            return json.dumps({"refused_by_policy": True, "sent": False,
                               "note": "%s is blocked in automated chat (perform it by hand in Python Control)." % tool})
        if tier == "approve":
            question = "Run %s %s? This acts (on the beamline or the program). [y/N] " % (
                tool, json.dumps(arguments, ensure_ascii=False))
            if not self.ask(question):
                self.calls.append((tool, arguments, False))
                return json.dumps({"refused_by_person": True, "sent": False,
                                   "note": "The person said no: nothing was sent. Ask what they want instead."})
        try:
            result = call_tool(self.service, tool, arguments)
            self.calls.append((tool, arguments, True))
            text = json.dumps(result, default=str, ensure_ascii=False)
        except (ApiError, KeyError, TypeError, ValueError) as exc:
            self.calls.append((tool, arguments, False))
            text = json.dumps({"error": str(exc) if not isinstance(exc, KeyError) else "missing argument %s" % exc})
        return text if len(text) <= MAX_RESULT else text[:MAX_RESULT] + " ...(cut)"

    def _trimmed_messages(self, max_messages=40, max_chars=24000):
        """Keep system prompt plus the most recent messages within a safe message/char budget."""
        if len(self.messages) <= 1:
            return list(self.messages)
        head, rest = self.messages[0], self.messages[1:]
        kept, total = [], len(str(head.get("content") or ""))
        for msg in reversed(rest[-max_messages:]):
            size = len(str(msg.get("content") or "")) + len(json.dumps(msg.get("tool_calls") or []))
            if kept and total + size > max_chars:
                break
            kept.append(msg)
            total += size
        kept.reverse()
        while kept and kept[0].get("role") == "tool":   # never orphan a tool reply without its assistant call
            kept.pop(0)
        return [head] + kept

    def send(self, text):
        """The person's message; the model's answer (after its tool calls)."""
        self.messages.append({"role": "user", "content": text})
        for _ in range(self.max_calls):
            message = self.client.chat(self._trimmed_messages(), self.tools)
            answer = THINK.sub("", message.get("content") or "").strip()
            calls = message.get("tool_calls") or []
            self.messages.append({"role": "assistant", "content": answer,
                                  **({"tool_calls": calls} if calls else {})})
            if not calls:
                return answer
            if answer:
                self.say(answer)
            for call in calls:
                function = call.get("function") or {}
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                result = self.run(function.get("name"), arguments)
                self.messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                      "name": function.get("name"), "content": result})
        return "(stopped after %d tool calls: say what to do next)" % self.max_calls


def _ask_terminal(question):
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv=None):
    from config import settings as settings_module
    parser = argparse.ArgumentParser(description="Chat with a local model that uses Python Control's tools")
    parser.add_argument("--url", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8080/v1")
    parser.add_argument("--model", help="model name for the server (llama.cpp ignores it)")
    parser.add_argument("--tools", choices=("guided", "all"), default="guided")
    parser.add_argument("--once", help="one request, then stop")
    args = parser.parse_args(argv)
    from mcp_server.server import make_service
    service = make_service()
    cfg = dict(service.settings.get("local_llm") or {})
    if args.url:
        cfg["base_url"] = args.url
    if args.model:
        cfg["model"] = args.model
    chat = Chat(service, Client(cfg), args.tools)
    status = service.status()
    print("Python Control, local model at %s (tools: %s). Backend %s, read-only %s, agents may act: %s."
          % (cfg.get("base_url"), args.tools, status["backend"], status["read_only"], status["agents_can_act"]))
    try:
        if args.once:
            print(chat.send(args.once))
            return 0
        print("Type your request; empty line or Ctrl-D to quit.")
        while True:
            try:
                text = input("> ").strip()
            except EOFError:
                break
            if not text:
                break
            print(chat.send(text))
    except LLMError as exc:
        print("Model: %s" % exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
