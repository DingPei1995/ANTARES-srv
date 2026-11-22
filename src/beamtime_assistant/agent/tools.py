"""The agent's tools, on one Assistant: the same list for the MCP server and for the local-model runner.

Few, coarse tools (a local model chooses better among 20 than among 100): the loop is driven by
`next_actions` + `run_step`; the rest reads, asks, or changes the beamline panels on the person's request.
`ACTING` lists every tool that changes something (the session, the beamline, a file): readOnlyHint false.
"""
from __future__ import annotations

import json

from ..loop.experiment import StepError
from .protocol import Image, Tool
from .workflow import INSTRUCTIONS

ACTING = {"run_step", "wait_approval", "ask_user", "judge", "panel_set", "panel_command", "select_undulator",
          "stop", "set_data_folder"}

STAGE_READ = ("bring_to_beam", "rotate", "beam_on", "centre_piezo", "collision_check", "sample_positions",
              "samples", "status", "bz_angles", "bz_point_to", "optics_vs_hv", "align_edge")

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

    def workflow():
        return INSTRUCTIONS

    def next_actions():
        return {"state": exp.state, "target": exp.target, "actions": exp.next_actions()}

    def run_step(action: str, args: dict | None = None):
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

    def judge(kind: str, file: str | None = None, target: str | None = None, symmetry: str | None = None,
              energy: float = 0.0):
        """Judge a measurement of the data folder (e.g. a SPEM measured with COOX)."""
        from ..analysis.focus import judge_focus
        from ..analysis.locate import judge_position
        from ..analysis.symmetry import judge_orientation
        t = target or exp.target
        if kind == "position":
            d = a.data.latest("spem", file)
            j = judge_position(d, a.stage, t, a.settings["criteria"])
        elif kind == "focus":
            d = a.data.latest("focus", file)
            j = judge_focus(d, a.settings["criteria"])
            j["target"] = t
        elif kind == "orientation":
            d = a.data.latest("map", file)
            j = judge_orientation(d, a.stage, a.settings["criteria"], symmetry or a.lattice_symmetry, energy)
            j["target"] = t
        else:
            raise ValueError("kind: position, focus or orientation")
        return exp._judgment(j, kind)

    def data_files(limit: int = 15):
        return {"folder": a.data.path, "files": a.data.listing(int(limit))}

    def set_data_folder(path: str):
        a.data.set(path)
        a.journal.add("data_folder", path=a.data.path)
        return {"folder": a.data.path, "files": a.data.listing(10)}

    def stage_compute(method: str, args: dict | None = None):
        if method not in STAGE_READ:
            raise ValueError(f"method: one of {', '.join(STAGE_READ)} (QuickAlignment, computes only)")
        return _small(getattr(a.stage.session, method)(**(args or {})))

    def read_panel(panel: str = "source"):
        return _small(a.panels.read(panel), 8000)

    def panels():
        return {"panels": a.panels.list(), "undulator": a.panels.undulator()}

    def panel_set(device: str, attribute: str, value):
        a.panels.check_setpoint(device, attribute)
        return exp._propose("move", f"Set {device}/{attribute} = {value}", {"device": device, "attribute": attribute,
                                                                            "value": value},
                            lambda: a.panels.write(device, attribute, value), ["beamline set-point"])

    def panel_command(device: str, command: str, argument=None):
        a.panels.check_command(device, command)
        return exp._propose("move", f"Command {device}/{command}", {"device": device, "command": command,
                                                                    "argument": argument},
                            lambda: a.panels.command(device, command, argument), ["beamline command"])

    def select_undulator(option: str):
        return exp._propose("move", f"Undulator in use: {option}", {"undulator": option,
                                                                     "note": "sends nothing to the beamline"},
                            lambda: a.panels.select_undulator(option), ["undulator selection"])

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
        T("workflow", "The rules of the work (read when unsure).", workflow, read_only=True),
        T("next_actions", "The steps the program suggests now, best first, with arguments and the reason.",
          next_actions, read_only=True),
        T("run_step", "Run one step of the experiment: an action of next_actions (go_to_target, spem_rough, "
                      "spem_fine, correct_and_go, focus_scan, apply_focus, map, rotate_to_goal, measure, "
                      "set_photon_energy, set_targets, set_measure_plan, set_orientation_goal, skip_step, "
                      "next_target ...). Moves and scans wait for the person's approval.", run_step,
          {"action": _d("the action's name", **STR), "args": _d("its arguments, as next_actions gives them", **OBJ)},
          ("action",)),
        T("wait_approval", "Wait for the person's decision on a pending proposal, then run it.", wait_approval,
          {"proposal": _d("proposal id, e.g. P3", **STR), "timeout_s": NUM}, ("proposal",)),
        T("ask_user", "Ask the person in the window and wait for the answer.", ask_user,
          {"question": STR, "choices": _d("short answers to offer", type="array", items=STR), "timeout_s": NUM},
          ("question",)),
        T("judgment", "The last judgment of a kind (position, focus, orientation); figure=true adds its picture.",
          judgment, {"kind": _d("position | focus | orientation", **STR), "figure": {"type": "boolean"}},
          read_only=True),
        T("judge", "Judge a measurement file of the data folder (e.g. measured with COOX): position (SPEM), focus "
                   "(focus scan) or orientation (map).", judge,
          {"kind": STR, "file": _d("file name (default: the newest of that kind)", **STR), "target": STR,
           "symmetry": _d("hexagonal | square | 2 | 3 | 4 | 6", **STR), "energy": _d("E - E_F of the contour (eV)",
                                                                                  **NUM)}, ("kind",)),
        T("data_files", "The newest files of the data folder (what can be judged).", data_files, {"limit": NUM},
          read_only=True),
        T("set_data_folder", "Use another data folder (where the measurements are read).", set_data_folder,
          {"path": STR}, ("path",)),
        T("stage_compute", "QuickAlignment computations (no motion): " + ", ".join(STAGE_READ) + ".",
          stage_compute, {"method": STR, "args": OBJ}, ("method",), read_only=True),
        T("panels", "The Undulator and Beamline optics panels and the undulator in use.", panels, read_only=True),
        T("read_panel", "Every value of a panel now: 'source' (Undulator, beamline energy) or 'optics' (M1, slits, "
                        "Wolter, monochromator).", read_panel, {"panel": STR}, read_only=True),
        T("panel_set", "Change a set-point of the Undulator / Beamline optics panels (only when the person asks); "
                       "waits for approval.", panel_set, {"device": STR, "attribute": STR, "value": {}},
          ("device", "attribute", "value")),
        T("panel_command", "Send a command of those panels (only when the person asks); waits for approval.",
          panel_command, {"device": STR, "command": STR, "argument": {}}, ("device", "command")),
        T("select_undulator", "Which undulator the control room gave (HU60 / HU256); sends nothing to the "
                              "beamline; waits for approval.", select_undulator, {"option": STR}, ("option",)),
        T("journal", "The last entries of the journal (actions, judgments, decisions).", journal, {"n": NUM},
          read_only=True),
        T("stop", "STOP: the running scan and every axis now; pending proposals are rejected.", stop),
    ]


def openai_tools(tools: list[Tool]) -> list[dict]:
    """The tools in the OpenAI function-calling format (llama.cpp's llama-server, --jinja)."""
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
                                              "parameters": {"type": "object", "properties": t.properties,
                                                             "required": list(t.required)}}} for t in tools]
