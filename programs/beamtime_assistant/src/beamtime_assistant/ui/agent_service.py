"""The agent's tools, run in the workbench for the MCP server an AI app starts (agent/server.py, through
workbench_link.py), with a record of every step for the AI assistant window (ui/assistant_window.py).

Each call is one step: the tool, its arguments, whether it worked, a short summary, and the motors that moved
during it (the positions before and after). With the experiment log on, each step is also written to
<data folder>/experiment_log.md (time, target, step, why, motors moved, verdict). "Pause" holds the tools that act
(the read-only ones still answer); approvals stay in the workbench's agent window, never here.
"""
from __future__ import annotations

import json
import os
import threading
import time

from ..agent.protocol import Image
from ..agent.tools import ACTING, build

AXES = ("st", "sz", "sn", "srn", "srz", "pix", "piy", "optic", "hv")
NAMES = {"st": "ST", "sz": "SZ", "sn": "SN", "srn": "SRn", "srz": "SRz", "pix": "PIX", "piy": "PIY",
         "optic": "optic", "hv": "hv"}


def moved(before: dict, after: dict, tol: float = 1e-4) -> dict:
    """{axis: [before, after]} for the axes that changed."""
    out = {}
    for k in AXES:
        b, a = before.get(k), after.get(k)
        if b is None or a is None:
            continue
        if abs(float(a) - float(b)) > tol:
            out[NAMES[k]] = [round(float(b), 4), round(float(a), 4)]
    return out


def _summary(result) -> tuple[bool, str]:
    """(worked?, one line) of a tool's result."""
    if isinstance(result, list):
        result = result[0] if result else {}
    if not isinstance(result, dict):
        return True, str(result)[:160]
    status = str(result.get("status") or result.get("state") or "")
    ok = status not in ("refused", "failed", "error", "rejected", "paused")
    parts = [status] if status else []
    j = result.get("judgment") or {}
    if isinstance(j, dict) and j.get("verdict"):
        parts.append(f"{j['verdict']}: {str(j.get('why', ''))[:120]}")
    elif result.get("verdict"):
        parts.append(f"{result['verdict']}: {str(result.get('why', ''))[:120]}")
    elif result.get("why"):
        parts.append(str(result["why"])[:140])
    if result.get("state_now"):
        parts.append(f"→ {result['state_now']}")
    return ok, " · ".join(p for p in parts if p) or "done"


class AgentService:
    def __init__(self, assistant):
        self.a = assistant
        self.tools = {t.name: t for t in build(assistant)}
        self.steps: list[dict] = []
        self.paused = False
        self.log = True
        self._lock = threading.Lock()
        self._act_lock = threading.Lock()

    # ------------------------------------------------------------------ for the MCP server
    def specs(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "properties": t.properties,
                 "required": list(t.required), "read_only": t.read_only} for t in self.tools.values()]

    def call(self, name: str, arguments: dict | None = None) -> dict:
        """Run one tool (in a worker thread: it may wait for the person). Returns {"result": ..., "images": [...]}"""
        tool = self.tools.get(name)
        if tool is None:
            raise ValueError(f"no tool called {name!r}")
        args = dict(arguments or {})
        if self.paused and name in ACTING and name != "stop":
            result = {"status": "paused", "why": "The person paused the agent to work by hand. Do not act; "
                                                 "call status() again later."}
            self._record(name, args, result, {}, 0.0)
            return {"result": result, "images": []}
        read_only = bool(getattr(tool, "read_only", False))
        if not read_only and name != "stop":
            with self._act_lock:
                return self._run_tool(tool, name, args, read_only=False)
        return self._run_tool(tool, name, args, read_only=read_only)

    def _run_tool(self, tool, name: str, args: dict, read_only: bool) -> dict:
        before = {} if read_only else self._positions()
        t0 = time.time()
        try:
            result = tool.function(**args)
        except Exception as exc:                                 # noqa: BLE001
            self._record(name, args, {"status": "error", "why": str(exc)},
                         {} if read_only else moved(before, self._positions()), time.time() - t0)
            raise
        images = []
        if isinstance(result, list):
            images = [{"png_path": self._save_png(i), "caption": i.caption} for i in result if isinstance(i, Image)]
            result = [i for i in result if not isinstance(i, Image)]
            result = result[0] if len(result) == 1 else result
        self._record(name, args, result, {} if read_only else moved(before, self._positions()), time.time() - t0)
        return {"result": json.loads(json.dumps(result, default=str)), "images": images}

    # ------------------------------------------------------------------ for the AI assistant window
    def since(self, n: int = 0) -> dict:
        with self._lock:
            rows = self.steps[int(n):]
            count = len(self.steps)
            last = dict(self.steps[-1]) if self.steps else None
        if last:
            last["age_s"] = round(time.time() - last["t"], 1)
        return {"steps": rows, "count": count, "paused": self.paused, "log": self.log,
                "log_path": self.log_path(), "last": last}

    def log_path(self) -> str:
        return os.path.join(self.a.work_path, "experiment_log.md")

    # ------------------------------------------------------------------ inside
    def _positions(self) -> dict:
        try:
            return dict(self.a.beamline.positions())
        except Exception:                                        # noqa: BLE001
            return {}

    def _save_png(self, image: Image) -> str:
        path = self.a.journal.figure_path("agent")
        with open(path, "wb") as fh:
            fh.write(image.png)
        return path

    def _record(self, name, args, result, motors, seconds):
        ok, summary = _summary(result)
        with self._lock:
            step = {"n": len(self.steps) + 1, "time": time.strftime("%H:%M:%S"), "t": time.time(), "tool": name,
                    "action": args.get("action") if name == "run_step" else None, "args": args, "ok": ok,
                    "summary": summary, "moved": motors, "seconds": round(seconds, 1),
                    "target": self.a.exp.target, "state": self.a.exp.state}
            self.steps.append(step)
            if self.log and (name in ACTING or motors):
                self._write_log(step)
        self.a.journal.add("agent_step", tool=name, args=args, ok=ok, summary=summary, moved=motors)

    def _write_log(self, step):
        path = self.log_path()
        new = not os.path.exists(path)
        what = step["action"] or step["tool"]
        if step["tool"] == "run_step" and step["args"].get("args"):
            what += " " + json.dumps(step["args"]["args"], default=str)
        what = str(what).replace("|", "/")
        motors = ", ".join(f"{k} {b:.4f} → {a:.4f}" for k, (b, a) in step["moved"].items()) or "–"
        why = str(step["args"].get("why") or "").replace("|", "/")
        summary = str(step["summary"]).replace("|", "/")
        line = (f"| {time.strftime('%Y-%m-%d')} {step['time']} | {step['target'] or ''} | {what} | {why} | {motors} | "
                f"{'' if step['ok'] else '✗ '}{summary} |\n")
        try:
            with open(path, "a", encoding="utf-8") as fh:
                if new:
                    fh.write("# Experiment log (Beamtime Assistant)\n\n| time | target | step | why | motors moved "
                             "| result |\n|---|---|---|---|---|---|\n")
                fh.write(line.replace("\n", " ").rstrip() + "\n")
        except OSError:
            pass
