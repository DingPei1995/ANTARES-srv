"""The agent's tools, on one Assistant: the same list for the MCP server and for the local-model runner.

Only the core of the beamtime, so that a small local model (27B) has little to choose from and nothing to invent:
the loop is driven by `next_actions` + `run_step`; `wait_approval` and `ask_user` wait for the person; `status`,
`judgment` and `journal` read; `stop` stops.

Every result of the loop starts with what a small model needs, in this order: `routine` (which of the 8 steps of
the user guide), `status`, `verdict` and `why` (of a judgment), `state_now`, and `next_call`: the exact next tool
call (tool and arguments, all filled), to copy unless it asks the person. `run_step` waits for the person's
approval itself (up to `approval_wait_s`), so a model does not need wait_approval unless the result is still
"pending". The action of `run_step` is an enum: a name that does not exist cannot be written. Everything else (QuickAlignment's computations, the beamline panels,
judging other files, the data folder) is the person's, in the windows.
`ACTING` lists every tool that changes something (the session, the beamline): readOnlyHint false.
"""
from __future__ import annotations

import json

from ..loop.experiment import StepError
from .protocol import Image, Tool

ACTING = {"run_step", "wait_approval", "ask_user", "stop", "propose_acquisition_scan"}
# Data acquisition (owner, 2026-12-17: the AI uses Python Control's Data acquisition of this program): read its scans
# and state, propose a scan; the proposal ALWAYS waits for the person's approval (whatever the autonomy).
ACQUISITION_APPROVAL = "a scan of Data acquisition always waits for the person's approval"

NUM = {"type": "number"}
STR = {"type": "string"}
OBJ = {"type": "object"}


def _d(description, **schema):
    return dict(schema, description=description)


APPROVAL_WAIT_S = 600.0                 # run_step waits this long for the person's decision before "pending"
HEAVY = ("figure", "families_detail", "profile", "curve", "image", "points")


def _small(out, limit: int = 4000):
    """Keep tool results short for a local model: long lists are cut and say so."""
    text = json.dumps(out, default=str)
    if len(text) <= limit:
        return out
    return {"truncated": True, "text": text[:limit] + " ...", "note": "Result cut; ask for less (e.g. a smaller n)."}


def actions() -> list[str]:
    """Every step of the loop (Experiment.do_*): the enum of run_step's action."""
    from ..loop.experiment import Experiment
    return sorted(n[3:] for n in dir(Experiment) if n.startswith("do_") and n not in ("do_wait_approval",
                                                                                         "do_ask_user"))


def shaped(exp, out: dict) -> dict:
    """A loop result for a small model: the routine step, the status, the verdict and why, the state, then
    next_call; the rest after, without the heavy parts (figures, curves: the judgment tool has them)."""
    out = dict(out)
    head = {"routine": exp.routine()}
    if "status" in out:
        head["status"] = out.pop("status")
    j = out.pop("judgment", None)
    if j is None and isinstance(out.get("result"), dict):
        j = out["result"].pop("judgment", None) if "judgment" in out["result"] else None
    if j:
        head["verdict"], head["why"] = j.get("verdict"), j.get("why")
        if j.get("ask_user"):
            head["ask"] = j["ask_user"]
        if j.get("families"):
            head["families"] = [{k: f.get(k) for k in ("family", "axes_deg", "brighter") if k in f}
                                for f in j["families"]]
    head["state_now"] = exp.state
    out.pop("state_now", None)
    out.pop("next", None)
    if head.get("status") == "pending":
        head["next_call"] = {"tool": "wait_approval", "arguments": {"proposal": out.get("proposal")}}
    elif head.get("status") == "rejected":
        head["next_call"] = {"tool": "ask_user", "arguments": {
            "question": "You rejected this step. Why, and what should I do instead?"}}
    else:
        head["next_call"] = exp.next_call()
    rest = {k: v for k, v in out.items() if k not in HEAVY}
    if j:
        rest["judgment_id"] = j.get("id")
    head.update(rest)
    return _small(head)


def build(a) -> list[Tool]:
    exp = a.exp

    def status():
        return a.status()

    def next_actions():
        acts = exp.next_actions()
        return {"routine": exp.routine(), "state": exp.state, "target": exp.target, "next_call": exp.next_call(acts),
                "actions": acts}

    def refused(action, why):
        """A refused step. If the next call would be the same step again, ask the person instead (a small model
        would repeat it for ever)."""
        call = exp.next_call()
        if call and call["tool"] == "run_step" and call["arguments"].get("action") == action:
            call = {"tool": "ask_user", "arguments": {"question": f"{action} was refused: {why} What should I do?"}}
        return {"routine": exp.routine(), "status": "refused", "why": why, "state_now": exp.state, "next_call": call}

    def run_step(action: str, args: dict | None = None, why: str = ""):
        if why:
            a.journal.add("reason", action=action, text=str(why)[:300])
        try:
            out = exp.run(action, **(args or {}))
        except StepError as exc:
            return refused(action, str(exc))
        except TypeError as exc:
            text = str(exc)
            if "argument" in text:                  # an argument the step does not take
                return refused(action, f"wrong arguments for {action}: {text}")
            return refused(action, f"{action} failed: {type(exc).__name__}: {text}")
        if out.get("status") == "pending":          # the person decides in the window: wait here
            out = exp.do_wait_approval(out["proposal"], getattr(a, "agent_approval_wait_s", APPROVAL_WAIT_S))
        return shaped(exp, out)

    def wait_approval(proposal: str, timeout_s: float = APPROVAL_WAIT_S):
        return shaped(exp, exp.do_wait_approval(proposal, timeout_s))

    def ask_user(question: str, choices: list | None = None, timeout_s: float = 900.0):
        out = exp.do_ask_user(question, choices, timeout_s)
        answer = str(out.get("answer") or "").strip()
        acts = exp.next_actions()
        goal = next((x for x in acts if x["action"] == "set_orientation_goal"), None)
        check = any(x["action"] == "check_new_data" for x in acts)
        if check and answer.lower() in ("yes", "y", "oui", "是", "有"):           # manual: the new data are there
            out["next_call"] = {"tool": "run_step", "arguments": {
                "action": "check_new_data", "why": "the person says the new data are in the folder"}}
        elif check:                                                          # not yet: ask again later
            out["next_call"] = exp.next_call(acts)
        elif goal is not None and answer.lower() in ("a", "b", "brighter", "skip"):   # ORIENT: the family chosen
            out["next_call"] = {"tool": "run_step", "arguments": {
                "action": "set_orientation_goal", "args": {"family": answer.upper() if len(answer) == 1 else
                                                           answer.lower()}, "why": "the person's choice"}}
        else:
            out["next_call"] = None
            out["note"] = "Act on the answer: run_step with the step it asks for, or next_actions."
        out["routine"] = exp.routine()
        return out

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

    def host():
        acq = getattr(a, "acquisition", None)
        if acq is None:
            raise StepError("Data acquisition is not available here (no main panel, or manual mode: the person "
                            "measures on the beamline PC).")
        return acq

    def acquisition_scans():
        try:
            return _small({"scans": host().agent_scans(),
                           "note": "propose_acquisition_scan(scan, parameters): parameters not given are those last "
                                   "used in the scan's window (last_parameters), else the defaults."}, 12000)
        except StepError as exc:
            return {"status": "refused", "why": str(exc)}

    def acquisition_state():
        try:
            return host().agent_state()
        except StepError as exc:
            return {"status": "refused", "why": str(exc)}

    def propose_acquisition_scan(scan: str, parameters: dict | None = None, why: str = ""):
        if why:
            a.journal.add("reason", action="propose_acquisition_scan", text=str(why)[:300])
        try:
            acq = host()
            checked = acq.agent_check(scan, parameters)
        except (StepError, ValueError) as exc:
            return {"status": "refused", "why": str(exc), "state_now": exp.state}
        details = {"scan": scan, "parameters": checked["parameters"], "points": checked["points"],
                   "measuring_minutes": checked["measuring_minutes"], "checks": checked["checks"],
                   "where": "Data acquisition (Python Control), with the Data storage of the main panel"}
        try:
            out = exp._propose("scan", f"Data acquisition: {checked['title']} ({checked['points']} points)", details,
                               lambda: acq.agent_start(scan, checked["parameters"]), [ACQUISITION_APPROVAL])
        except StepError as exc:
            return {"status": "refused", "why": str(exc), "state_now": exp.state}
        if out.get("status") == "pending":
            out = exp.do_wait_approval(out["proposal"], getattr(a, "agent_approval_wait_s", APPROVAL_WAIT_S))
        out["state_now"] = exp.state
        return out

    T = Tool
    return [
        T("status", "Where the experiment stands: state, target, positions, photon energy, optic in use, pending "
                    "approvals, question waiting, scan running, what the person runs now (busy_elsewhere).", status,
          read_only=True),
        T("next_actions", "The steps the program suggests now, best first, with arguments and the reason.",
          next_actions, read_only=True),
        T("run_step", "Run one step of the experiment: normally exactly the next_call of the last result. Moves "
                      "and scans wait here for the person's approval.", run_step,
          {"action": _d("the step's name", type="string", enum=actions()),
           "args": _d("its arguments, as next_call gives them", **OBJ),
           "why": _d("one sentence: why this step (goes into the experiment log)", **STR)},
          ("action",)),
        T("wait_approval", "Wait for the person's decision on a pending proposal, then run it.", wait_approval,
          {"proposal": _d("proposal id, e.g. P3", **STR), "timeout_s": NUM}, ("proposal",)),
        T("ask_user", "Ask the person in the window and wait for the answer.", ask_user,
          {"question": STR, "choices": _d("short answers to offer", type="array", items=STR), "timeout_s": NUM},
          ("question",)),
        T("judgment", "The last judgment of a kind (position, focus, orientation); figure=true adds its picture "
                      "(only when the person asks to see it).",
          judgment, {"kind": _d("position | focus | orientation", **STR), "figure": {"type": "boolean"}},
          read_only=True),
        T("journal", "The last entries of the journal (actions, judgments, decisions).", journal, {"n": NUM},
          read_only=True),
        T("stop", "STOP: the running scan and every axis now; pending proposals are rejected.", stop),
        T("acquisition_scans", "The scans of Data acquisition (Python Control) the agent may propose: their fields, "
                               "tables and the parameters last used in their windows.", acquisition_scans,
          read_only=True),
        T("acquisition_state", "Data acquisition now: the scan running or the last one (state, points, result "
                               "file), its window, the data connection.", acquisition_state, read_only=True),
        T("propose_acquisition_scan", "Propose a scan of Data acquisition: checked as there (limits, "
                                      "anti-collision), then it waits for the person's approval and runs in Data "
                                      "acquisition (its window, the Data viewer, the project's Data storage).",
          propose_acquisition_scan,
          {"scan": _d("scan id from acquisition_scans", **STR),
           "parameters": _d("only the parameters to change; the others are those last used in its window", **OBJ),
           "why": _d("one sentence: why this scan (goes into the experiment log)", **STR)}, ("scan",)),
    ]


def openai_tools(tools: list[Tool]) -> list[dict]:
    """The tools in the OpenAI function-calling format (llama.cpp's llama-server, --jinja)."""
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
                                              "parameters": {"type": "object", "properties": t.properties,
                                                             "required": list(t.required)}}} for t in tools]
