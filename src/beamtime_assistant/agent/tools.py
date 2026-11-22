"""The agent's tools, on one Assistant: the same list for the MCP server and for the local-model runner.

Only the core of the beamtime, so that a small local model (27B) has little to choose from and nothing to invent:
the loop is driven by `next_actions` + `run_step`; `wait_approval` and `ask_user` wait for the person; `status`,
`judgment` and `journal` read; `stop` stops. Everything else (QuickAlignment's computations, the beamline panels,
judging other files, the data folder) is the person's, in the windows.
`ACTING` lists every tool that changes something (the session, the beamline): readOnlyHint false.
"""
from __future__ import annotations

import json

from ..loop.experiment import StepError
from .protocol import Image, Tool

ACTING = {"run_step", "wait_approval", "ask_user", "stop"}

NUM = {"type": "number"}
STR = {"type": "string"}
OBJ = {"type": "object"}


def _d(description, **schema):
    return dict(schema, description=description)


def _small(out, limit: int = 6000):
    """Keep tool results short for a local model: long lists are cut and say so."""
    text = json.dumps(out, default=str)
    if len(text) <= limit:
        return out
    return {"truncated": True, "text": text[:limit] + " ...", "note": "Result cut; ask for less (e.g. a smaller n)."}


def build(a) -> list[Tool]:
    exp = a.exp

    def status():
        return a.status()

    def next_actions():
        return {"state": exp.state, "target": exp.target, "actions": exp.next_actions()}

    def run_step(action: str, args: dict | None = None, why: str = ""):
        if why:
            a.journal.add("reason", action=action, text=str(why)[:300])
        try:
            out = exp.run(action, **(args or {}))
        except StepError as exc:
            return {"status": "refused", "why": str(exc), "next": exp.next_actions()}
        return _small(out)

    def wait_approval(proposal: str, timeout_s: float = 600.0):
        return exp.do_wait_approval(proposal, timeout_s)

    def ask_user(question: str, choices: list | None = None, timeout_s: float = 900.0):
        return exp.do_ask_user(question, choices, timeout_s)

    def judgment(kind: str = "position", figure: bool = False):
        j = exp.judgments.get(kind)
        if j is None:
            return {"none": f"No {kind} judgment yet."}
        if figure and j.get("figure"):
            with open(j["figure"], "rb") as fh:
                return [j, Image(fh.read(), f"Figure of the {kind} judgment {j['id']}")]
        return j

    def journal(n: int = 12):
        rows = a.journal.recent(int(n))
        return [{k: v for k, v in r.items() if k in ("time", "type", "action", "state", "verdict", "why", "id",
                                                       "status", "title", "text", "target")} for r in rows]

    def stop():
        return a.stop()

    T = Tool
    return [
        T("status", "Where the experiment stands: state, target, positions, photon energy, pending approvals, "
                    "question waiting, scan running.", status, read_only=True),
        T("next_actions", "The steps the program suggests now, best first, with arguments and the reason.",
          next_actions, read_only=True),
        T("run_step", "Run one step of the experiment: an action of next_actions (go_to_target, spem_rough, "
                      "spem_fine, correct_and_go, focus_scan, apply_focus, map, rotate_to_goal, measure, "
                      "set_photon_energy, set_targets, set_measure_plan, set_orientation_goal, skip_step, "
                      "next_target ...). Moves and scans wait for the person's approval.", run_step,
          {"action": _d("the action's name", **STR), "args": _d("its arguments, as next_actions gives them", **OBJ),
           "why": _d("one sentence: why this step (goes into the experiment log)", **STR)},
          ("action",)),
        T("wait_approval", "Wait for the person's decision on a pending proposal, then run it.", wait_approval,
          {"proposal": _d("proposal id, e.g. P3", **STR), "timeout_s": NUM}, ("proposal",)),
        T("ask_user", "Ask the person in the window and wait for the answer.", ask_user,
          {"question": STR, "choices": _d("short answers to offer", type="array", items=STR), "timeout_s": NUM},
          ("question",)),
        T("judgment", "The last judgment of a kind (position, focus, orientation); figure=true adds its picture.",
          judgment, {"kind": _d("position | focus | orientation", **STR), "figure": {"type": "boolean"}},
          read_only=True),
        T("journal", "The last entries of the journal (actions, judgments, decisions).", journal, {"n": NUM},
          read_only=True),
        T("stop", "STOP: the running scan and every axis now; pending proposals are rejected.", stop),
    ]


def openai_tools(tools: list[Tool]) -> list[dict]:
    """The tools in the OpenAI function-calling format (llama.cpp's llama-server, --jinja)."""
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
                                              "parameters": {"type": "object", "properties": t.properties,
                                                             "required": list(t.required)}}} for t in tools]
