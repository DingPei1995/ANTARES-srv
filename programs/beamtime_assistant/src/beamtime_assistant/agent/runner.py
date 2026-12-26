"""The local model drives the assistant: a chat loop against llama.cpp's llama-server (OpenAI-compatible).

Start the model server first, with tool calls enabled (--jinja), e.g.:

    llama-server -m Qwen3.8-27B-Q4_K_M.gguf --jinja -c 32768 --port 8080
    (with a vision model also: --mmproj mmproj-Qwen3.8-27B.gguf)

and set "llm": {"base_url": "http://127.0.0.1:8080/v1", ...} in configs/assistant.json.

What the runner does for a local model:
* one system prompt: the workflow (agent/workflow.py), short;
* the tools of agent/tools.py, called here in the same process (no MCP needed);
* tool results cut to a few thousand characters; the model's own reasoning (reasoning_content, <think>) is not
  sent back, only its answers;
* pictures of judgments (vision models only) are added as a user message after the tool result;
* the conversation starts over at every new target, from a summary the program writes (status + journal), so
  the context stays small;
* at most `max_tool_calls_per_turn` calls per turn; "auto-continue" sends "Continue." when the model stops
  while the loop is not finished and nothing waits for the person.

Standard library only (urllib); nothing leaves this computer except to `base_url`.
"""
from __future__ import annotations

import base64
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from .tools import build, openai_tools
from .workflow import INSTRUCTIONS, SYSTEM_EXTRA_LOCAL

THINK = re.compile(r"<think>.*?</think>", re.S)


class LLMError(RuntimeError):
    pass


class Client:
    """POST /chat/completions of an OpenAI-compatible server."""

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def chat(self, messages: list, tools: list) -> dict:
        body = {"model": self.cfg.get("model", "local"), "messages": messages, "tools": tools,
                "tool_choice": "auto", "temperature": float(self.cfg.get("temperature", 0.3)),
                "max_tokens": int(self.cfg.get("max_tokens", 2048)), "stream": False}
        data = json.dumps(body).encode("utf-8")
        url = self.cfg["base_url"].rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.cfg.get("api_key"):
            headers["Authorization"] = "Bearer " + self.cfg["api_key"]
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg.get("timeout_s", 600))) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise LLMError(f"{url}: HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:300]}") from None
        except (urllib.error.URLError, OSError) as exc:
            raise LLMError(f"{url} does not answer ({exc}). Is llama-server running (with --jinja)?") from None


class Runner:
    """One conversation with the local model, in its own thread. Events go to `on_event(kind, text)`:
    "assistant" (the model's words), "tool" (a call and a short result), "error", "idle"."""

    def __init__(self, assistant, client: Client | None = None, on_event=None):
        self.a = assistant
        self.cfg = assistant.settings["llm"]
        self.client = client or Client(self.cfg)
        self.tools = {t.name: t for t in build(assistant)}
        self.spec = openai_tools(list(self.tools.values()))
        self.on_event = on_event or (lambda kind, text: None)
        self.inbox: queue.Queue = queue.Queue()
        self.messages: list = []
        self.auto_continue = False
        self.max_auto = 30
        self._auto_used = 0
        self._target = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self.thread: threading.Thread | None = None
        self.reset()

    # ------------------------------------------------------------------ control
    def system_prompt(self) -> str:
        return INSTRUCTIONS + "\n" + SYSTEM_EXTRA_LOCAL

    def reset(self, summary: str | None = None) -> None:
        self.messages = [{"role": "system", "content": self.system_prompt()}]
        if summary:
            self.messages.append({"role": "user", "content": summary})
            self.messages.append({"role": "assistant", "content": "Understood. I continue from there."})

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self._stop.clear()
        self.thread = threading.Thread(target=self._loop, name="llm-runner", daemon=True)
        self.thread.start()

    def send(self, text: str) -> None:
        self._auto_used = 0
        self.inbox.put(text)

    def pause(self, flag: bool) -> None:
        (self._pause.set if flag else self._pause.clear)()

    def stop(self) -> None:
        self._stop.set()
        self.inbox.put(None)

    # ------------------------------------------------------------------ the loop
    def _loop(self) -> None:
        while not self._stop.is_set():
            text = self.inbox.get()
            if text is None:
                break
            try:
                self.turn(text)
            except LLMError as exc:
                self.on_event("error", str(exc))
            except Exception as exc:                          # noqa: BLE001 (keep the runner alive)
                self.on_event("error", f"{type(exc).__name__}: {exc}")
            self.on_event("idle", "")
            if self.auto_continue and self._should_continue():
                self._auto_used += 1
                self.inbox.put("Continue with the next step.")

    def _should_continue(self) -> bool:
        if self._auto_used >= self.max_auto or self._stop.is_set() or self._pause.is_set():
            return False
        if self.a.pending_question() is not None or self.a.proposals.pending():
            return False
        return self.a.exp.state not in ("SETUP",) and not (self.a.exp.state == "DONE" and
                                                            self.a.exp.target_index + 1 >= len(self.a.stage.targets))

    def _summary(self) -> str:
        st = self.a.status()
        rows = self.a.journal.recent(8, ("state", "judgment", "decision", "answer"))
        lines = [f"{r['time'][11:]} {r['type']}: " + ", ".join(f"{k}={v}" for k, v in r.items()
                                                               if k in ("state", "verdict", "why", "status", "text"))
                 for r in rows]
        return ("New target. Where we are (written by the program):\n" + json.dumps(st["loop"], default=str)
                + "\nRecent:\n" + "\n".join(lines))

    def _maybe_reset(self) -> None:
        t = self.a.exp.target
        if self.cfg.get("reset_context_per_target", True) and t and self._target and t != self._target:
            self.reset(self._summary())
            self.on_event("tool", f"(context started over for {t})")
        self._target = t or self._target

    def turn(self, user_text: str) -> None:
        self._maybe_reset()
        self.messages.append({"role": "user", "content": user_text})
        for _ in range(int(self.cfg.get("max_tool_calls_per_turn", 16))):
            if self._stop.is_set():
                return
            while self._pause.is_set() and not self._stop.is_set():
                time.sleep(0.2)
            if self._stop.is_set():
                return
            reply = self.client.chat(self._trimmed(), self.spec)
            msg = (reply.get("choices") or [{}])[0].get("message") or {}
            content = THINK.sub("", msg.get("content") or "").strip()
            calls = msg.get("tool_calls") or []
            self.messages.append({"role": "assistant", "content": content,
                                  **({"tool_calls": calls} if calls else {})})
            if content:
                self.on_event("assistant", content)
            if not calls:
                return
            images = []
            for call in calls:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") if isinstance(call.get("function"), dict) else {}
                result, imgs = self._call(call)
                images += imgs
                self.messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                      "name": fn.get("name", ""), "content": result})
            if images and self.cfg.get("vision", True):
                max_px = int(self.cfg.get("image_max_px", 768) or 0)
                parts = [{"type": "text", "text": "The figure(s) of the tool result above."}]
                parts += [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                                                              base64.b64encode(_resize_png(png, max_px)).decode("ascii")}}
                          for png in images]
                self.messages.append({"role": "user", "content": parts})
            self._maybe_reset()
        self.on_event("assistant", "(stopped: too many tool calls in one turn; say 'continue' to go on)")

    def _call(self, call: dict) -> tuple[str, list]:
        fn = call.get("function") if isinstance(call.get("function"), dict) else {}
        name = fn.get("name", "")
        raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (ValueError, TypeError):
            return f"error: the arguments are not JSON: {str(raw)[:200]}", []
        tool = self.tools.get(name)
        if tool is None:
            return f"error: no tool called {name!r}; tools: {', '.join(self.tools)}", []
        self.on_event("tool", f"{name}({json.dumps(args, default=str)[:200]})")
        self.a.journal.add("tool_call", name=name, args=args)
        try:
            out = tool.function(**args)
        except TypeError as exc:
            return f"error: {exc}. {name} takes: {', '.join(tool.properties) or 'nothing'}", []
        except Exception as exc:                               # noqa: BLE001 (the model reads the error)
            return f"error: {type(exc).__name__}: {exc}", []
        images, parts = [], out if isinstance(out, list) else [out]
        texts = []
        for p in parts:
            if hasattr(p, "png"):
                images.append(p.png)
            else:
                texts.append(p if isinstance(p, str) else json.dumps(p, default=str))
        fig = None
        if isinstance(out, dict):
            fig = out.get("figure_path") or (out.get("judgment") or {}).get("figure") \
                if isinstance(out.get("judgment"), dict) else out.get("figure_path")
        if fig and self.cfg.get("vision", True):
            try:
                with open(fig, "rb") as fh:
                    images.append(fh.read())
            except OSError:
                pass
        text = "\n".join(texts)
        short = text if len(text) < 300 else text[:300] + " ..."
        self.on_event("tool", f"  -> {short}")
        return text[:8000], images

    @staticmethod
    def _is_orphan_tool_or_figure(msg: dict) -> bool:
        if msg.get("role") == "tool":
            return True
        if msg.get("role") == "user":
            content = msg.get("content")
            if content == "(a figure was shown here)":
                return True
            if isinstance(content, list) and content and isinstance(content[0], dict) \
                    and content[0].get("text") == "The figure(s) of the tool result above.":
                return True
        return False

    def _trimmed(self) -> list:
        """System prompt + the most recent messages (whole tool exchanges), bounded by message count and character
        budget; old images are dropped (they cost the most context)."""
        msgs = self.messages
        if len(msgs) > 60:
            tail = msgs[-50:]
            while tail and self._is_orphan_tool_or_figure(tail[0]):
                tail = tail[1:]
            msgs = msgs[:1] + tail
        out = []
        last_image = max((i for i, m in enumerate(msgs) if isinstance(m.get("content"), list)), default=-1)
        for i, m in enumerate(msgs):
            if isinstance(m.get("content"), list) and i != last_image:
                m = {"role": m["role"], "content": "(a figure was shown here)"}
            out.append(m)
        max_chars = int(self.cfg.get("max_context_chars", 48000))
        if len(out) > 1 and max_chars > 0:
            head, rest = out[0], out[1:]
            kept, total = [], len(str(head.get("content") or ""))
            for m in reversed(rest):
                content = m.get("content")
                size = 2000 if isinstance(content, list) else len(str(content or ""))
                size += len(json.dumps(m.get("tool_calls") or []))
                if kept and total + size > max_chars:
                    break
                kept.append(m)
                total += size
            kept.reverse()
            while kept and self._is_orphan_tool_or_figure(kept[0]):
                kept.pop(0)
            out = [head] + kept
        return out


def _resize_png(png: bytes, max_px: int) -> bytes:
    """Downscale a PNG image so its longest side is at most `max_px` pixels (unchanged if already smaller)."""
    if not max_px or max_px <= 0:
        return png
    try:
        import io
        from PIL import Image as PILImage
        with PILImage.open(io.BytesIO(png)) as img:
            w, h = img.size
            if max(w, h) <= max_px:
                return png
            img.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception:                                           # noqa: BLE001 (fallback to original bytes)
        return png
