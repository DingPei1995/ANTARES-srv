"""The experiment loop: a state machine that proposes the next step, and the steps themselves.

For every target (a sample or device of the plate) the loop goes through

    GOTO -> LOCATE_ROUGH -> LOCATE_FINE -> FOCUS -> ORIENT -> MEASURE -> DONE

    GOTO          the target's predicted position (QuickAlignment: ST, SZ, SN on the analyser focus, piezo
                  centred, the optic in focus)
    LOCATE_ROUGH  a SPEM image on S-T / S-Z around it, compared with the plate photo -> the plate offset and the
                  sample's position corrected (found_here), go there again. Skipped once the plate is located.
    LOCATE_FINE   a SPEM image on the piezo (PI X / PI Y) -> the same, to a few µm
    FOCUS         a focus scan across the sharpest edge of that image -> the optic in focus; the optic position
                  corrects the sample height (Fine tunings by ZPS/CPS) and SN brings it onto the analyser focus
    ORIENT        a map at E_F -> the symmetry axes; the person says which direction goes along the slit -> SRn
                  (the stage follows: QuickAlignment's rotate), then the target is located again and the map
                  repeated until the axis is within the criterion
    MEASURE       the person's measurement plan (maps, cuts, photon-energy series with the optic following hv)

The model drives it by asking `next_actions()` and running one of them with `run(name, **args)`. Every move and
scan goes through the safety checks and the approval queue; the judgments decide the next state. Criteria and
templates come from configs/assistant.json.
"""
from __future__ import annotations

import os
import threading
import time

import numpy as np

from ..analysis import figures
from ..analysis.focus import judge_focus
from ..analysis.imaging import gradient_magnitude, smooth
from ..analysis.locate import judge_position
from ..analysis.symmetry import judge_orientation
from ..control import safety
from ..stage.service import MOTOR_TO_AXIS, motor_name
from .proposals import Proposal

STATES = ("SETUP", "GOTO", "LOCATE_ROUGH", "LOCATE_FINE", "FOCUS", "ORIENT", "MEASURE", "DONE")
LOOP = STATES[1:-1]
STATE_TEXT = {
    "SETUP": "Prepare: the plate (QuickAlignment session), the photo, the targets, the measurement plan.",
    "GOTO": "Go to the target's predicted position.",
    "LOCATE_ROUGH": "Coarse SPEM (S-T / S-Z) compared with the photo: where is the sample?",
    "LOCATE_FINE": "Fine SPEM (piezo) compared with the photo: the target to a few µm.",
    "FOCUS": "Focus scan across a sharp edge: the optic in focus, the sample height corrected.",
    "ORIENT": "Map at E_F: symmetry axes; turn SRn so that the chosen direction lies along the slit.",
    "MEASURE": "The measurement plan.",
    "DONE": "Target done.",
}


def _r(x, n=4):
    return None if x is None else round(float(x), n)


class StepError(ValueError):
    """A step that cannot be run now (the message says why and what to do instead)."""


class Experiment:
    def __init__(self, assistant):
        self.a = assistant
        self._ckpt_lock = threading.RLock()
        self.state = "SETUP"
        self.target_index = 0
        self.iterations: dict = {}
        self.judgments: dict = {}             # kind -> last judgment (public part), with "target", "state"
        self.applied: set = set()             # ids of judgments already acted on
        self.goals: dict = {}                 # target -> orientation goal
        self.measure_plan: list = []
        self.plate_located = False
        self.done: dict = {}                  # target -> list of states passed
        self.last_figure: str | None = None
        self.session_loaded = False
        self.focused: set = set()             # targets whose optic and height were corrected by a focus scan
        self.rotated: set = set()             # targets turned (SRn) by rotate_to_goal
        self.sn_by_eye: dict = {}             # target -> SN set by eye (the height not known exactly)
        self.measured: dict = {}              # target -> number of steps of the measurement plan done
        self.waiting_data: dict | None = None  # manual: a scan measured by the person whose file is not seen yet
        self.bookmarks: dict = {}             # name -> {"positions": {...}, "note": ..., "time": ...}
        self._jid = 0

    # ================================================================== state
    @property
    def settings(self):
        return self.a.settings

    @property
    def stage(self):
        return self.a.stage

    @property
    def beamline(self):
        return self.a.beamline

    @property
    def target(self) -> str | None:
        t = self.stage.targets
        return t[self.target_index] if 0 <= self.target_index < len(t) else None

    def checkpoint_path(self) -> str:
        return os.path.join(self.a.work_path, "experiment_checkpoint.json")

    def save_checkpoint(self, path: str | None = None) -> str:
        """Atomically persist experiment state machine progress & bookmarks for crash recovery / reproducibility."""
        import json
        import socket
        with self._ckpt_lock:
            target_path = path or self.checkpoint_path()
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            cal_label = getattr(getattr(self.stage, "record", None), "label", None)
            payload = {
                "version": 1,
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "state": self.state,
                "target_index": self.target_index,
                "plate_located": self.plate_located,
                "session_loaded": self.session_loaded,
                "done": {k: list(v) for k, v in self.done.items()},
                "focused": sorted(self.focused),
                "rotated": sorted(self.rotated),
                "sn_by_eye": dict(self.sn_by_eye),
                "measured": dict(self.measured),
                "goals": dict(self.goals),
                "measure_plan": list(self.measure_plan),
                "applied": sorted(self.applied),
                "bookmarks": dict(self.bookmarks),
                "metadata": {
                    "optic": self.settings.get("optic"),
                    "calibration_label": cal_label,
                    "backend": self.beamline.backend_name,
                },
            }
            tmp = f"{target_path}.{socket.gethostname().split('.')[0]}.{os.getpid()}.{threading.get_ident()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, default=str)
            os.replace(tmp, target_path)
            return target_path

    def load_checkpoint(self, path: str | None = None) -> dict:
        """Restore saved experiment progress from a checkpoint file."""
        import json
        with self._ckpt_lock:
            target_path = path or self.checkpoint_path()
            with open(target_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.state = str(data.get("state") or "SETUP")
            self.target_index = int(data.get("target_index") or 0)
            self.plate_located = bool(data.get("plate_located", False))
            self.session_loaded = bool(data.get("session_loaded", False))
            self.done = dict(data.get("done") or {})
            self.focused = set(data.get("focused") or ())
            self.rotated = set(data.get("rotated") or ())
            self.sn_by_eye = dict(data.get("sn_by_eye") or {})
            self.measured = dict(data.get("measured") or {})
            self.goals = dict(data.get("goals") or {})
            self.measure_plan = list(data.get("measure_plan") or [])
            self.applied = set(data.get("applied") or ())
            self.bookmarks = dict(data.get("bookmarks") or {})
            self.a.journal.add("checkpoint_loaded", path=target_path, state=self.state, target_index=self.target_index)
            return {"loaded": target_path, "state": self.state, "target_index": self.target_index,
                    "bookmarks": len(self.bookmarks)}

    def save_bookmark(self, name: str, note: str = "") -> dict:
        """Save current stage and optic positions under `name` (read-only; sends nothing to the beamline)."""
        key = str(name or "").strip()
        if not key:
            raise StepError("Bookmark name cannot be empty.")
        pos = self.positions()
        with self._ckpt_lock:
            entry = {"name": key, "positions": {k: _r(v) for k, v in pos.items() if v is not None},
                     "note": str(note or "")[:200], "target": self.target, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.bookmarks[key] = entry
            self.a.journal.add("bookmark", **entry)
            try:
                self.save_checkpoint()
            except OSError:
                pass
        return entry

    def list_bookmarks(self) -> list[dict]:
        with self._ckpt_lock:
            return list(self.bookmarks.values())

    def _set_state(self, state: str, why: str) -> None:
        if state != self.state:
            self.a.journal.add("state", previous=self.state, state=state, target=self.target, why=why)
            if self.target and self.state in LOOP:
                self.done.setdefault(self.target, [])
                if self.state not in self.done[self.target]:
                    self.done[self.target].append(self.state)
            self.state = state
            self.iterations[(self.target, state)] = 0          # tries count from each entry into a state
            try:
                self.save_checkpoint()
            except OSError:
                pass
            self.a.emit("state", self.snapshot())

    def _count(self) -> int:
        key = (self.target, self.state)
        self.iterations[key] = self.iterations.get(key, 0) + 1
        total = (self.target, "*")
        self.iterations[total] = self.iterations.get(total, 0) + 1
        return self.iterations[key]

    def _tries(self) -> int:
        return self.iterations.get((self.target, self.state), 0)

    def positions(self) -> dict:
        if self.beamline.manual and not self.beamline.gateway.backend.values:
            try:                                        # manual: start from the newest measurement's positions
                self.do_read_positions()
            except StepError:
                pass
        pos = self.beamline.positions()
        if self.beamline.manual and any(pos.get(k) is None for k in ("st", "sz", "sn", "srn", "srz")):
            base = self.stage.session._base_motors()    # nothing read yet: the plate model's start positions
            for k in ("st", "sz", "sn", "srn", "srz", "pix", "piy"):
                if pos.get(k) is None:
                    pos[k] = float(getattr(base, k))
        if self.beamline.manual and pos.get("optic") is None:     # not in a file yet: the optic in focus here
            optic = self.stage.beam_on(pos).get("optic_position_for_focus")
            if optic is not None:
                pos["optic"] = float(optic)
        self.stage.set_position(pos)
        return pos

    def do_read_positions(self, file: str | None = None) -> dict:
        """Manual mode: the positions now are those of the newest measurement in the data folder (or of `file`):
        its experiment info. Use it when the person moved by hand to other positions than proposed."""
        if not self.beamline.manual:
            raise StepError("read_positions is for the manual mode (no Tango): here the positions are read live.")
        errors = []
        for kind in ([None] if file else ["spem", "map", "focus"]):
            try:
                d = self.a.data.latest(kind, file) if file else self.a.data.latest(kind)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if file or d.motors:
                set_ = self.beamline.set_from_file(d.motors)
                self.beamline.gateway.backend.source = d.name
                return {"from": d.name, "positions": {k: _r(d.motors[k]) for k in set_}}
        raise StepError("No measurement with positions in the data folder yet" + (f": {errors[-1]}" if errors
                                                                                   else "."))

    def routine(self) -> str:
        """Where the target is in the routine of the user guide (8 steps), in its words."""
        text = self._routine()
        if self.waiting_data:
            text += " - waiting: is the new data in the folder?"
        return text

    def _routine(self) -> str:
        s, t = self.state, self.target
        turned, focused = t in self.rotated, t in self.focused
        oj = self.judgments.get("orientation")
        mapped = bool(oj and oj.get("target") == t and oj["id"] not in self.applied)
        return {
            "SETUP": "1/8 the plate model: plate photo, samples and devices (QuickAlignment), targets, plan",
            "GOTO": "2/8 height -> SN: go to the target (piezo PIX = PIY = 150)",
            "LOCATE_ROUGH": "2/8 coarse SPEM (S-T / S-Z): where is the sample on the plate",
            "LOCATE_FINE": ("8/8 back at PIX = PIY = 150 after the rotation, ZPS/CPS corrected: SPEM check" if turned
                            and focused else "7/8 PIX / PIY SPEM after the rotation" if turned else
                            "4/8 back at PIX = PIY = 150, ZPS/CPS corrected: SPEM again" if focused else
                            "2/8 PIX / PIY SPEM: find the device"),
            "FOCUS": ("8/8 focus scan after the rotation: ZPS/CPS and the stage corrected" if turned else
                      "3/8 focus scan on the device: ZPS/CPS"),
            "ORIENT": ("8/8 map: is the chosen axis along the slit?" if turned else
                       "6/8 symmetry of the map -> SRn and the positions after the turn" if mapped else
                       "5/8 deflector scan: a map"),
            "MEASURE": "done: the measurement plan",
            "DONE": "target done",
        }[s]

    def next_call(self, acts: list | None = None) -> dict | None:
        """The first suggestion as the exact tool call to make: copy it. A suggestion whose arguments the program
        cannot fill (written <...>) becomes a question to the person."""
        acts = self.next_actions() if acts is None else acts
        if not acts:
            return None
        act = acts[0]
        args = {k: v for k, v in act["args"].items() if not (isinstance(v, str) and v.startswith("<"))}
        missing = [k for k in act["args"] if k not in args]
        if act["action"] == "ask_user":
            return {"tool": "ask_user", "arguments": {k: v for k, v in args.items() if k in ("question", "choices")}}
        if missing:
            return {"tool": "ask_user", "arguments": {
                "question": f"{act['why']} Please give: {', '.join(missing)}."}}
        call = {"action": act["action"], "why": act["why"]}
        if args:
            call["args"] = args
        return {"tool": "run_step", "arguments": call}

    def snapshot(self) -> dict:
        last = {k: {kk: v for kk, v in j.items() if kk in ("verdict", "why", "file", "target", "id")}
                for k, j in self.judgments.items()}
        return {"routine": self.routine(), "state": self.state, "state_means": STATE_TEXT[self.state],
                "target": self.target,
                "targets": list(self.stage.targets), "target_number": self.target_index + 1 if self.target else None,
                "tries_in_this_state": self._tries(), "max_tries": self.settings["criteria"]["max_iterations"],
                "plate_located": self.plate_located, "orientation_goal": self.goals.get(self.target),
                "measure_plan_steps": len(self.measure_plan), "last_judgments": last,
                "progress": {t: self.done.get(t, []) for t in self.stage.targets}}

    # ================================================================== what can be done now
    def next_actions(self) -> list[dict]:
        s, t = self.state, self.target
        crit = self.settings["criteria"]
        acts = []

        def add(name, why, **args):
            acts.append({"action": name, "args": args, "why": why})

        if self.waiting_data:                 # manual: the person's file was not in the data folder yet
            w = self.waiting_data
            add("ask_user", f"The file of '{w['title']}' was not in the data folder yet: ask the person.",
                question=f"Is the new {w['kind'] or 'measurement'} data of '{w['title']}' in the data folder "
                         f"{self.a.data.path} now? Answer yes when the file is there.", choices=["yes", "not yet"])
            add("check_new_data", "After the person says yes: look in the data folder once more.")
            return acts
        if s == "SETUP":
            if not self.session_loaded:
                if self.settings["backend"] == "twin":
                    add("setup_demo", "Digital twin: load its plate session, photo and targets in one step.")
                add("load_session", "Load the plate prepared in QuickAlignment (ask the user for the file).",
                    path="<QuickAlignment session .json>")
            else:
                if not self.stage.has_photo():
                    add("register_photo", "Optional but better: the plate photo with its 4 sample-area corners "
                                          "(the user can mark them in the window).", path="<photo>",
                        corners_px="[[x,y] x4]")
                if not self.stage.targets:
                    add("set_targets", "Which samples / devices to measure, in order (ask the user).",
                        names=self.stage.target_names())
                if not self.measure_plan:
                    add("set_measure_plan", "What to measure on each target (ask the user; default: one map).",
                        steps=[{"kind": "map"}])
                if self.stage.targets:
                    add("start", "Begin the loop with the first target.")
            return acts
        if s == "DONE":
            if self.target_index + 1 < len(self.stage.targets):
                add("next_target", f"Go on with {self.stage.targets[self.target_index + 1]}.")
            else:
                add("finish", "Every target is done: tell the user and summarise.")
            return acts
        many = self.iterations.get((t, "*"), 0) >= int(crit.get("max_scans_per_target", 20))
        if (self._tries() >= int(crit["max_iterations"]) or many) and s in ("LOCATE_ROUGH", "LOCATE_FINE", "FOCUS",
                                                                             "ORIENT"):
            add("ask_user", f"{self._tries()} tries in {s} without meeting the criterion: ask the person what to do.",
                question=f"{t}: {s} did not converge after {self._tries()} tries. Continue, skip this step, or stop?")
            add("skip_step", "Only if the person says so.", reason="<the person's reason>")
            return acts
        j = self.judgments
        if s == "GOTO":
            sn = self.sn_by_eye.get(t)
            add("go_to_target", f"Move to {t}'s predicted position: SN " + (f"set by eye ({sn:.3f})" if sn is not None
                else "from the sample height of the plate model") + ", piezo centred, optic in focus.")
            add("set_sn_by_eye", "Only if the person says the height is not known: the SN they set by eye (the "
                                 "surface on the camera reference line).", sn="<SN in mm>")
        elif s in ("LOCATE_ROUGH", "LOCATE_FINE"):
            kind = "spem_rough" if s == "LOCATE_ROUGH" else "spem_fine"
            pj = j.get("position")
            fresh = pj and pj.get("state") == s and pj.get("target") == t and pj["id"] not in self.applied
            if fresh and pj["verdict"] == "found_offset":
                add("correct_and_go", f"{pj['why']} Correct the model and move onto the target.")
            elif fresh and pj["verdict"] in ("not_found", "no_structure") and s == "LOCATE_ROUGH":
                add("spem_rough", "Scan a wider area.", wider=True)
                add("ask_user", "Show the figure and ask where the sample is.",
                    question=f"{t} was not found on the last SPEM ({pj['why']}). Where is it, or what should I do?")
            elif fresh and pj["verdict"] == "no_structure":
                add("accept_coarse", "The fine SPEM is uniform here: keep the coarse location (within its criterion) "
                                     "and go on to the focus.")
                add("back_to_rough", "Or locate again with a small coarse SPEM.")
            elif fresh and pj["verdict"] == "not_found" and self.iterations.get((t, "back"), 0) >= 1:
                add("accept_coarse", "The fine SPEM still finds nothing to match after a new coarse location: keep the "
                                     "coarse location and go on to the focus.")
                add("ask_user", "Or ask the person.",
                    question=f"{t}: the fine SPEM finds nothing to match ({pj['why']}). Keep the coarse location?")
            elif fresh and pj["verdict"] == "not_found":
                add("back_to_rough", "Nothing to match in the piezo range: a small coarse SPEM shows the sample's "
                                     "edges.")
                add("ask_user", "Show the figure and ask.",
                    question=f"{t}: the fine SPEM shows nothing to match ({pj['why']}). What should I do?")
            elif s == "LOCATE_ROUGH" and self.plate_located:
                add(kind, f"Small coarse SPEM around {t} (the plate is already located).", small=True)
            else:
                add(kind, f"SPEM around {t} and compare with the photo.")
            if s == "LOCATE_ROUGH":
                add("skip_step", "Only if the person says the position is known well enough.", reason="<why>")
        elif s == "FOCUS" and self.no_optic:
            add("skip_step", "Macro mirror (Current optics): no optic to focus; go on to the map.",
                reason="macro mirror: no optic")
        elif s == "FOCUS":
            fj = j.get("focus")
            fresh = fj and fj.get("target") == t and fj["id"] not in self.applied and fj.get("state") == s
            if fresh and fj["verdict"] == "refocus":
                add("apply_focus", f"{fj['why']} Move the optic there, correct the height, SN to the analyser focus.")
            elif fresh and fj["verdict"] == "extend":
                add("focus_scan", "The best focus is at the end of the range: scan around it.", centre="best")
            elif fresh and fj["verdict"] in ("unclear", "no_edge"):
                add("focus_scan", "Try the other piezo axis across an edge.", axis="other")
                add("skip_step", "Keep the optic where it is.", reason="<why>")
            else:
                add("focus_scan", "Focus scan across the sharpest edge of the last fine SPEM.")
        elif s == "ORIENT":
            oj = j.get("orientation")
            fresh = oj and oj.get("target") == t and oj["id"] not in self.applied and oj.get("state") == s
            goal = self.goals.get(t)
            if goal and goal.get("kind") == "skip":
                add("skip_step", "The person does not want the orientation changed.", reason="no orientation asked")
            elif not fresh:
                add("map", f"Map at E_F on {t} to see its symmetry.")
            elif oj["verdict"] != "ok":
                add("map", "Map again (another energy below E_F, or after checking the position).", binding_eV=0.1)
                add("ask_user", "Ask about the lattice / which energy shows the symmetry.",
                    question=f"The map of {t} shows no clear symmetry ({oj['why']}). Which lattice, which energy?")
            elif goal is None:
                add("ask_user", "The person must say which direction goes along the slit (show the figure).",
                    question=oj.get("ask_user", "Which family (A or B) along the slit?"), choices=["A", "B", "skip"])
                add("set_orientation_goal", "With the person's answer.", family="<A|B|brighter|skip>")
            else:
                add("rotate_to_goal", "Turn SRn so that the chosen axis lies along the slit; the stage follows.")
        elif s == "MEASURE":
            if self.measure_plan:
                add("measure", f"Run the measurement plan ({len(self.measure_plan)} step(s)) on {t}.")
            else:
                add("ask_user", "No measurement plan: ask what to measure.",
                    question=f"{t} is located, focused and oriented. What should I measure?")
                add("skip_step", "Nothing to measure here.", reason="<why>")
        return acts

    # ================================================================== running one step
    def run(self, action: str, **args) -> dict:
        fn = getattr(self, "do_" + str(action), None)
        if fn is None:
            raise StepError(f"No action {action!r}. Actions now: {[a['action'] for a in self.next_actions()]}")
        self.a.journal.add("action", action=action, args=args, state=self.state, target=self.target)
        out = fn(**args)
        out.setdefault("state_now", self.state)
        out.setdefault("next", [a["action"] for a in self.next_actions()])
        return out

    # ------------------------------------------------------------------ setup
    def do_setup_demo(self) -> dict:
        if self.a.world is None:
            raise StepError("setup_demo exists only with the digital twin (backend 'twin').")
        info = self.a.world.write_inputs()
        self.stage.load_session(info["session"])
        self.stage.register_photo(info["photo"], info["corners_px"])
        self.session_loaded = True
        self.stage.set_targets(self.stage.target_names()[:2])
        self.measure_plan = [{"kind": "map"}]
        return {"loaded": info["session"], "photo": info["photo"], "targets": self.stage.targets,
                "measure_plan": self.measure_plan}

    def do_load_session(self, path: str) -> dict:
        out = self.stage.load_session(path)
        self.session_loaded = True
        return {"plate": out.get("plate"), "samples": self.stage.target_names()}

    def do_register_photo(self, path: str, corners_px) -> dict:
        if not self.session_loaded:
            raise StepError("Load the plate session first.")
        return self.stage.register_photo(path, corners_px)

    def do_set_targets(self, names) -> dict:
        if isinstance(names, str):
            names = [n.strip() for n in names.split(",") if n.strip()]
        return {"targets": self.stage.set_targets(list(names))}

    def do_set_measure_plan(self, steps) -> dict:
        """steps: [{"kind": "map", ...map template overrides}, {"kind": "cut", "deflx": 0},
        {"kind": "hv_cuts", "hv": [80, 90, 100], "deflx": 0}, {"kind": "photon_energy", "hv_start": .., "hv_end":
        .., "hv_step": ..}]"""
        if isinstance(steps, dict):
            steps = [steps]
        for st in steps:
            if st.get("kind") not in ("map", "cut", "hv_cuts", "photon_energy"):
                raise StepError("Each step: kind map, cut, hv_cuts (photon-energy series, optic following hv) or "
                                "photon_energy (one hv scan, optic fixed).")
        self.measure_plan = list(steps)
        return {"measure_plan": self.measure_plan}

    def do_set_orientation_goal(self, family=None, axis_deg=None, symmetry=None, target=None) -> dict:
        """The direction to put along the slit: family "A" / "B" of the last orientation judgment, "brighter",
        an angle on the plate (axis_deg), or "skip"."""
        t = target or self.target
        if str(family).lower() == "skip":
            self.goals[t] = {"kind": "skip"}
            return {"goal": self.goals[t]}
        oj = self.judgments.get("orientation")
        if axis_deg is None:
            if not oj or oj.get("target") != t:
                raise StepError("Run a map first: the families A / B come from its judgment.")
            fams = oj["families"]
            want = str(family).strip().lower()
            chosen = (next((f for f in fams if f.get("brighter")), None) if want in ("brighter", "bright") else
                      next((f for f in fams if f["family"].lower() == want), None))
            if chosen is None:
                raise StepError(f"family: one of {[f['family'] for f in fams]}, brighter, or skip")
            axis_deg = chosen["axes_deg"][0]
        n = int(symmetry or (oj or {}).get("symmetry") or 6)
        period = 360.0 / n if n % 2 == 0 else 180.0 / n
        self.goals[t] = {"kind": "axis", "axis_deg": round(float(axis_deg) % period, 3), "period": period,
                         "symmetry": n, "chosen": str(family) if family else "angle"}
        return {"goal": self.goals[t]}

    def do_start(self) -> dict:
        if not self.stage.targets:
            raise StepError("No targets: set_targets first.")
        self.target_index = 0
        self._set_state("GOTO", "start")
        return {"target": self.target}

    def do_next_target(self) -> dict:
        if self.target_index + 1 >= len(self.stage.targets):
            raise StepError("This was the last target.")
        self.target_index += 1
        self._set_state("GOTO", "next target")
        return {"target": self.target}

    def do_finish(self) -> dict:
        return {"finished": True, "progress": {t: self.done.get(t, []) for t in self.stage.targets}}

    @property
    def no_optic(self) -> bool:
        """The macro mirror is the optic in use (Current optics): no optic at the sample (ZP, OSA and capillary
        parked), so nothing to focus and no optic axis to move; the focus steps are left out."""
        return bool(getattr(self.stage, "no_optic", False))

    def do_skip_step(self, reason: str = "") -> dict:
        nxt = {"GOTO": "LOCATE_ROUGH", "LOCATE_ROUGH": "LOCATE_FINE",
               "LOCATE_FINE": "ORIENT" if self.no_optic else "FOCUS", "FOCUS": "ORIENT",
               "ORIENT": "MEASURE", "MEASURE": "DONE"}.get(self.state)
        if nxt is None:
            raise StepError(f"Nothing to skip in {self.state}.")
        self._set_state(nxt, f"skipped: {reason}")
        return {"skipped_to": nxt, "reason": reason}

    def do_ask_user(self, question: str, choices=None, timeout_s: float = 900.0) -> dict:
        answer = self.a.ask(question, choices, timeout_s)
        return {"question": question, "answer": answer}

    # ------------------------------------------------------------------ acting through the approval queue
    def busy_elsewhere(self) -> str:
        """Why the beamline is busy with something the person started (the main panel sets `Assistant.busy_elsewhere`:
        a scan of Data acquisition in this program, a Go to position moving); "" when free. The agent's moves and
        scans wait for it: two of them at once would fight over the same motors."""
        check = getattr(self.a, "busy_elsewhere", None)
        try:
            return str(check() or "") if check is not None else ""
        except Exception:                               # noqa: BLE001 (the window was closed meanwhile)
            return ""

    def _propose(self, kind: str, title: str, details: dict, run, outside: list, after=None,
                 wait_s: float | None = None) -> dict:
        autonomy = self.settings["autonomy"]
        busy = self.busy_elsewhere()
        if busy and autonomy != "L0":
            raise StepError(f"Not now: {busy}. Wait until it ends, then try again.")

        def guarded():                                  # approved later: checked again when it is sent
            why = self.busy_elsewhere()
            if why:
                raise RuntimeError(f"Not sent: {why}.")
            return run()
        p = Proposal(kind, title, details, guarded)
        p.after = after
        q = self.a.proposals
        if autonomy == "L0":
            p.status = "advice_only"
            q.add(p)
            return {"status": "advice_only", "proposal": p.public(),
                    "note": "Autonomy L0: tell the person what to do; nothing is sent."}
        ok, why = self.beamline.can_act()
        if not ok:
            raise StepError(f"Nothing sent: {why}. In read-only use, give the person the plan instead.")
        if safety.needs_approval(autonomy, outside):
            if self.a.headless:
                raise StepError("This needs a person's approval and no window is open (start with the window).")
            q.add(p)
            status = q.wait(p, self.a.approval_wait_s if wait_s is None else wait_s)
            if status == "pending":
                return {"status": "pending", "proposal": p.id,
                        "note": "Waiting for the person's approval in the window: call wait_approval with this id."}
            if status == "rejected":
                return {"status": "rejected", "proposal": p.id, "reason": p.reason,
                        "note": "The person rejected it: ask why before proposing something else."}
        else:
            p.status = "auto"
            q.add(p)
        return self.finish_proposal(p)

    def finish_proposal(self, p: Proposal) -> dict:
        result = self.a.proposals.execute(p)
        out = {"status": p.status, "proposal": p.id, "result": result}
        if p.status == "done" and getattr(p, "after", None):
            out.update(p.after(result) or {})
        return out

    def _move(self, title: str, target: dict, after=None) -> dict:
        if self.no_optic and "optic" in target:          # macro mirror: the parked optics stay where they are
            target = {k: v for k, v in target.items() if k != "optic"}
            if not target:
                raise StepError("Macro mirror (Current optics): no optic axis to move.")
        pos = self.positions()
        plan = safety.plan_move(pos, target, self.stage, self.beamline, self.settings)
        if not plan.ok:
            raise StepError(f"Refused before anything was sent: {'; '.join(plan.problems)}")
        if not plan.steps:
            out = {"status": "done", "result": {"note": "already there"}}
            if after:
                out.update(after({}) or {})
            return out
        steps = [(axis, value) for axis, value, _ in plan.steps]
        details = dict(plan.describe(), target=self.target,
                       target_positions={k: _r(v) for k, v in dict(pos, **target).items() if v is not None
                                         and k in ("st", "sz", "sn", "srn", "srz", "pix", "piy", "optic")})
        if self.beamline.manual:
            details["by_hand"] = ("Set every position of target_positions by hand on the beamline PC (COOX / Python "
                                  "Control), in the order of 'steps', then press Done. Nothing is sent from here.")

        def run():
            r = self.beamline.move(steps)
            self.positions()
            return r
        return self._propose("move", title, details, run, plan.outside_envelope, after)

    def _scan(self, title: str, scan_id: str, params: dict, after=None, pre_moves=None) -> dict:
        scan = self.beamline.scans.scans[scan_id]
        clean = scan.clean(params, self.beamline.config)         # refused here if a value is outside the limits
        points = scan.count(clean)
        dwell = float(params.get("dwell_s") or 0.1)
        minutes = points * (dwell + 0.3) / 60.0
        outside = safety.scan_outside_envelope(points, minutes, self.settings)
        pos = self.positions()
        if pre_moves:
            plan = safety.plan_move(pos, pre_moves, self.stage, self.beamline, self.settings)
            if not plan.ok:
                raise StepError(f"Refused: {'; '.join(plan.problems)}")
            outside += plan.outside_envelope
        details = {"scan": scan_id, "points": points, "about_minutes": round(minutes, 1), "target": self.target,
                   "parameters": {k: v for k, v in params.items() if not isinstance(v, list)},
                   "pre_moves": None if not pre_moves else plan.describe()["steps"]}

        # a raster leaves its axes at their ends: put back every axis it moves (and the optic of a focus scan)
        keys = set(pre_moves or {})
        if scan_id == "spem":
            keys |= {"pix", "piy"} | ({"st", "sz"} if params.get("mode") == "rough" else set())
        elif scan_id == "focus":
            keys |= {"optic", motor_name(params.get("y_axis", ""))}
        restore_target = {k: float(pos[k]) for k in keys if k and pos.get(k) is not None}
        restore = []
        for key in sorted(restore_target):
            axis = self.beamline.optic_axis if key == "optic" else MOTOR_TO_AXIS[key]
            restore.append((axis, restore_target[key]))
        if restore:
            details["afterwards"] = "back (only if finished): " + ", ".join(f"{a} {v:.4f}" for a, v in restore)
        if self.beamline.manual:
            from ..control.manual import KIND_OF_SCAN
            details["parameters"] = params                  # all of them: the person enters them on the beamline PC
            if pre_moves:
                details["pre_move_positions"] = {k: _r(v) for k, v in pre_moves.items()}
            details["by_hand"] = (f"Measure this {scan_id} scan yourself on the beamline PC with these parameters"
                                  + (", after the pre_moves" if pre_moves else "") + ", then press Done: this PC "
                                  f"waits for the new {KIND_OF_SCAN.get(scan_id, 'measurement')} file in "
                                  f"{self.a.data.path}" + (f"; afterwards put back {details['afterwards'].split(': ', 1)[1]}"
                                                            if restore else "") + ".")

        known = {}
        if self.beamline.manual:                        # the person's file may not be in the folder yet
            from ..control.manual import KIND_OF_SCAN, snapshot
            known = snapshot(self.a.data)               # what is in the folder before the person measures
            judge = after

            def after(r):
                if r.get("result_file"):
                    return judge(r) if judge else {}
                self.waiting_data = {"kind": KIND_OF_SCAN.get(scan_id), "known": known, "after": judge,
                                     "title": title}
                return {"status": "waiting_for_data", "why": r.get("message")}

        def run():
            if pre_moves and plan.steps:
                self.beamline.move([(a, v) for a, v, _ in plan.steps])
            self.beamline.manual_known = known          # manual: the person's file is not in this snapshot
            self.beamline.start_scan(scan_id, params)
            status = self.beamline.wait_scan(timeout_s=max(600.0, minutes * 120.0))
            msg = status["message"]
            # H1: never auto-restore after STOP or failure — keep motors in place for manual adjustment
            if restore_target and (self.beamline.manual or status["state"] == "finished"):
                if self.beamline.manual:
                    self.beamline.move(restore)
                else:
                    rplan = safety.plan_move(self.positions(), restore_target, self.stage, self.beamline, self.settings)
                    if rplan.ok and rplan.steps:
                        self.beamline.move([(a, v) for a, v, _ in rplan.steps])
                    elif not rplan.ok:
                        self.a.journal.add("restore_skipped", scan=scan_id, problems=rplan.problems)
                        msg = (msg + " | restore skipped (adjust manually): " + "; ".join(rplan.problems)).strip(" |")
            elif restore_target and status["state"] in ("stopped", "failed"):
                self.a.journal.add("restore_skipped", scan=scan_id, reason=status["state"])
                msg = (msg + " | motors kept in place (adjust manually)").strip(" |")
            self.positions()
            name = status["result_file"] or None
            if name and not self.beamline.manual:           # manual: the person's file, wherever it is
                name = os.path.basename(name)
            return {"state": status["state"], "message": msg, "result_file": name}
        return self._propose("scan", title, details, run, outside, after)

    def do_check_new_data(self) -> dict:
        """Manual mode: after the person said the new data are in the folder, look once for the file of the scan
        they measured; found: read and judged as if this PC had measured it."""
        w = self.waiting_data
        if not w:
            raise StepError("No measurement is waiting for its data.")
        r = self.beamline.check_new_data(w["kind"], w["known"])
        if not r.get("result_file"):
            return {"status": "no_new_data", "why": r["message"]}
        self.waiting_data = None
        result = {"state": "finished", "message": r["message"], "result_file": r["result_file"]}
        out = {"status": "done", "result": result}
        out.update((w["after"](result) if w["after"] else {}) or {})
        return out

    def do_wait_approval(self, proposal: str, timeout_s: float = 600.0) -> dict:
        p = self.a.proposals.get(proposal)
        if p.status == "pending":
            p_status = self.a.proposals.wait(p, timeout_s)
            if p_status == "pending":
                return {"status": "pending", "proposal": p.id}
        if p.status == "rejected":
            return {"status": "rejected", "proposal": p.id, "reason": p.reason}
        if p.status == "approved":
            return self.finish_proposal(p)
        return {"status": p.status, "proposal": p.id, "result": p.result}

    # ------------------------------------------------------------------ the loop's steps
    def _analyser(self, binding_key: str, hv: float | None) -> dict:
        a = self.settings["scan_templates"]["analyser"]
        hv = hv or 100.0
        return {"lens_mode": a["lens_mode"], "pass_energy": a["pass_energy"], "n_scans": a["n_scans"],
                "fix_energy": round(hv - a["work_function_eV"] - a[binding_key], 4)}

    def do_go_to_target(self, correct_sn: bool = True) -> dict:
        t = self._need_target()
        pos = self.positions()
        by_eye = self.sn_by_eye.get(t)
        if by_eye is not None:                          # QuickAlignment keeps the SN of the height check
            pos = {k: v for k, v in pos.items() if k != "sn"}
            correct_sn = False
        r = self.stage.bring_to_beam(t, pos, correct_sn=correct_sn)
        target = dict(r["stage"], optic=r.get("optic_position_for_focus"))
        if r.get("out_of_range"):
            raise StepError(f"{t} is out of range: {r['out_of_range']}")
        coarse = bool(self.settings.get("routine", {}).get("coarse_spem", True))

        def after(_):
            self._set_state("LOCATE_ROUGH" if coarse else "LOCATE_FINE", "at the predicted position")
            return {"at": {k: _r(v) for k, v in target.items()}}
        out = self._move(f"Go to {t}", target, after)
        sample = self.stage.sample_of(t)
        out["sn"] = {"height_mm": _r(getattr(sample, "height", None)), "sn": _r(target.get("sn")),
                     "from": f"set by eye ({by_eye:.3f})" if by_eye is not None else "the height of the plate model"}
        out["prediction"] = {k: r.get(k) for k in ("beam_lands_on", "distance_from_analyzer_focus_um",
                                                   "optic_position_for_focus", "collisions")}
        return out

    def do_set_sn_by_eye(self, sn: float) -> dict:
        """The SN the person set by eye (sample surface on the camera reference line, SRn ref, SRz 0) when the height
        is not known exactly: the height follows from it, and go_to_target keeps that SN."""
        t = self._need_target()
        sample = self.stage.sample_of(t)
        self.stage.session.check_height(sample.name, float(sn))
        self.sn_by_eye[t] = float(sn)
        return {"sn_by_eye": float(sn), "height_mm": _r(self.stage.sample_of(t).height)}

    def _after_located(self) -> str:
        """Where a located target goes: the focus scan, or (focus already corrected: step 4 / 8) the map."""
        return "ORIENT" if self.target in self.focused or self.no_optic else "FOCUS"

    def do_accept_coarse(self) -> dict:
        pj = self.judgments.get("position")
        if self.state != "LOCATE_FINE" or not pj or pj["verdict"] not in ("no_structure", "not_found"):
            raise StepError("Only after a fine SPEM that found nothing to match.")
        self.applied.add(pj["id"])
        self._set_state(self._after_located(), "fine SPEM uniform: coarse location kept")
        return {"kept": "coarse location"}

    def do_back_to_rough(self) -> dict:
        key = (self.target, "back")
        self.iterations[key] = self.iterations.get(key, 0) + 1
        self._set_state("LOCATE_ROUGH", "fine SPEM without anything to match")
        return self.do_spem_rough(small=True)

    def do_spem_rough(self, wider: bool = False, small: bool = False, half_range_mm: float | None = None,
                      step_mm: float | None = None, dwell_s: float | None = None) -> dict:
        t = self._need_target()
        tpl = self.settings["scan_templates"]["spem_rough"]
        pos = self.positions()
        scale = 2.0 if wider else (0.5 if small else 1.0)
        half = float(half_range_mm or tpl["half_range_mm"]) * scale
        step = float(step_mm or tpl["step_mm"]) * (1.5 if wider else (0.5 if small else 1.0))
        lim_t, lim_z = self.beamline.limits("S-T"), self.beamline.limits("S-Z")
        x0, x1 = max(lim_t[0], pos["st"] - half), min(lim_t[1], pos["st"] + half)
        y0, y1 = max(lim_z[0], pos["sz"] - half), min(lim_z[1], pos["sz"] + half)
        params = dict(self._analyser("spem_binding_eV", pos.get("hv")), mode="rough", x_from=round(x0, 4),
                      x_to=round(x1, 4), x_step=step, y_from=round(y0, 4), y_to=round(y1, 4), y_step=step,
                      dwell_s=float(dwell_s or tpl["dwell_s"]))
        self._count()
        return self._scan(f"Coarse SPEM around {t}", "spem", params, after=lambda r: self._judge_position(r))

    def do_spem_fine(self, from_um: float | None = None, to_um: float | None = None,
                     step_um: float | None = None, dwell_s: float | None = None) -> dict:
        t = self._need_target()
        tpl = self.settings["scan_templates"]["spem_fine"]
        pos = self.positions()
        a, b = float(from_um if from_um is not None else tpl["from_um"]), float(to_um if to_um is not None else tpl["to_um"])
        step = float(step_um or tpl["step_um"])
        params = dict(self._analyser("spem_binding_eV", pos.get("hv")), mode="fine", x_from=a, x_to=b, x_step=step,
                      y_from=a, y_to=b, y_step=step, dwell_s=float(dwell_s or tpl["dwell_s"]))
        self._count()
        return self._scan(f"Fine SPEM on {t}", "spem", params, after=lambda r: self._judge_position(r))

    def _judgment(self, j: dict, kind: str) -> dict:
        self._jid += 1
        j["id"] = f"J{self._jid}"
        j["state"] = self.state
        path = self.a.journal.figure_path(f"{kind}_{j.get('target') or self.target}")
        try:
            figures.figure(j, path)
            self.last_figure = path
        except Exception as exc:                            # noqa: BLE001 (a figure never stops the loop)
            path = None
            j["figure_error"] = str(exc)
        public = {k: v for k, v in j.items() if not k.startswith("_")}
        public["figure"] = path
        public.setdefault("target", self.target)
        self.judgments[kind] = public
        self.a.journal.add("judgment", **public)
        self.a.emit("judgment", public)
        return public

    def _judge_position(self, result: dict) -> dict:
        t = self.target
        d = self.a.data.latest("spem", result.get("result_file"))
        j = judge_position(d, self.stage, t, self.settings["criteria"])
        pub = self._judgment(j, "position")
        if pub["verdict"] == "in_place":
            if self.state == "LOCATE_ROUGH":
                self.plate_located = True
                self._set_state("LOCATE_FINE", pub["why"])
            elif self.state == "LOCATE_FINE":
                self._set_state(self._after_located(), pub["why"])
        return {"judgment": pub}

    def do_correct_and_go(self) -> dict:
        t = self._need_target()
        pj = self.judgments.get("position")
        if not pj or pj["verdict"] != "found_offset" or pj["id"] in self.applied or pj.get("target") != t:
            raise StepError("No position judgment to apply: run a SPEM first.")
        corr = self.stage.found_on_beam(t, pj["found_motors"])
        self.applied.add(pj["id"])
        if pj.get("scan") == "rough":
            self.plate_located = True
        pos = self.positions()
        r = self.stage.bring_to_beam(t, pos, correct_sn=False)
        target = dict(r["stage"], optic=r.get("optic_position_for_focus"))
        was_rough = self.state == "LOCATE_ROUGH"

        def after(_):
            if was_rough:
                self._set_state("LOCATE_FINE", "corrected from the coarse SPEM")
            return {"at": {k: _r(v) for k, v in target.items()}}
        out = self._move(f"Corrected position of {t}", target, after)
        out["correction"] = {k: corr.get(k) for k in ("shift_mm", "plate_offset_mm", "warning", "warning_plate")
                             if k in corr}
        return out

    def _edge_line(self, axis_pref: str | None = None) -> dict:
        """Where to put the focus scan: across the sharpest edge of the last fine SPEM of the target (a piezo axis),
        or, when it has no structure, of the last coarse SPEM (S-Z). Returns {"scan_axis", "at", "pre": {axis:
        value}, "unit"}."""
        t = self.target
        jl = [e for e in self.a.journal.recent(40, ("judgment",)) if e.get("judgment") == "position"
              and e.get("target") == t]
        fine = next((e for e in reversed(jl) if e.get("scan") == "fine" and e.get("verdict") != "no_structure"), None)
        rough = next((e for e in reversed(jl) if e.get("scan") == "rough"), None)
        src = fine or rough
        if src is None:
            return {"scan_axis": "PI X", "at": 150.0, "pre": {"piy": 150.0}, "unit": "um"}
        d = self.a.data.latest("spem", src["file"])
        img = smooth(np.asarray(d.image, float), 1.0)
        gx, gy = np.gradient(img)
        if fine is None:                     # coarse image: only S-Z can be the fast axis of a focus scan
            g = np.abs(gy) if motor_name(d.y_axis) == "sz" else np.abs(gx)
        else:
            g = gradient_magnitude(img)
        g[:1, :] = g[-1:, :] = g[:, :1] = g[:, -1:] = 0
        i, k = np.unravel_index(int(np.nanargmax(g)), g.shape)
        x, y = float(d.x[i]), float(d.y[k])
        if fine is None:
            z, other = (y, ("st", x)) if motor_name(d.y_axis) == "sz" else (x, ("st", y))
            return {"scan_axis": "S-Z", "at": z, "pre": {other[0]: other[1], "pix": 150.0, "piy": 150.0},
                    "unit": "mm"}
        across_x = abs(gx[i, k]) >= abs(gy[i, k])
        if axis_pref == "other":
            across_x = not across_x
        if across_x:
            return {"scan_axis": d.x_axis, "at": x, "pre": {motor_name(d.y_axis): y}, "unit": "um"}
        return {"scan_axis": d.y_axis, "at": y, "pre": {motor_name(d.x_axis): x}, "unit": "um"}

    def do_focus_scan(self, centre=None, axis=None, half_range_mm: float | None = None,
                      step_mm: float | None = None, dwell_s: float | None = None) -> dict:
        t = self._need_target()
        if self.no_optic:
            raise StepError("Macro mirror (Current optics): no optic to focus; skip_step to the map.")
        tpl = self.settings["scan_templates"]["focus"]
        pos = self.positions()
        line = self._edge_line(axis)
        fj = self.judgments.get("focus")
        if centre == "best" and fj and fj.get("target") == t:
            c = float(fj["best_optic"])
        else:
            c = float(self.stage.beam_on(pos).get("optic_position_for_focus") or pos["optic"])
        refine = bool(fj and fj.get("target") == t and fj["id"] in self.applied)
        # a second scan (after the optic was moved) halves range and step; never narrower than the depth of focus
        half = float(half_range_mm or (tpl["half_range_optic_mm"] / (2.0 if refine else 1.0)))
        step = float(step_mm or (tpl["optic_step_mm"] / (2.0 if refine else 1.0)))
        k = 1.0 if line["unit"] == "um" else 1e-3
        lim = (0.0, 300.0) if line["unit"] == "um" else self.beamline.limits(line["scan_axis"])
        at = line["at"]
        y0, y1 = max(lim[0], at - tpl["half_range_um"] * k), min(lim[1], at + tpl["half_range_um"] * k)
        optic_key = "Capillary" if self.beamline.optic_axis == "CAP S" else "ZP"
        params = dict(self._analyser("spem_binding_eV", pos.get("hv")), optic=optic_key, y_axis=line["scan_axis"],
                      x_from=round(c - half, 4), x_to=round(c + half, 4), x_step=step, y_from=round(y0, 4),
                      y_to=round(y1, 4), y_step=float(tpl["step_um"]) * k, dwell_s=float(dwell_s or tpl["dwell_s"]))
        self._count()
        point = dict(line["pre"], **{motor_name(line["scan_axis"]): at})
        return self._scan(f"Focus scan on {t} across {line['scan_axis']} = {at:.4g}", "focus", params,
                          after=lambda r: self._judge_focus(r, point), pre_moves=line["pre"])

    def _judge_focus(self, result: dict, point: dict | None = None) -> dict:
        d = self.a.data.latest("focus", result.get("result_file"))
        before = {k: v for k, v in d.motors.items() if v is not None}       # the stage before the scan
        at = dict(before, **(point or {}))                                 # the edge point that was scanned
        predicted = self.stage.beam_on(at).get("optic_position_for_focus")
        j = judge_focus(d, self.settings["criteria"], current_optic=before.get("optic"), predicted_optic=predicted)
        j["target"] = self.target
        j["focus_point"] = {k: round(float(v), 4) for k, v in at.items() if motor_name(k) or k == "optic"}
        pub = self._judgment(j, "focus")
        if pub["verdict"] == "in_focus":
            self.focused.add(self.target)
            self._set_state("ORIENT", pub["why"])
        return {"judgment": pub}

    def do_apply_focus(self) -> dict:
        t = self._need_target()
        fj = self.judgments.get("focus")
        if not fj or fj["verdict"] != "refocus" or fj["id"] in self.applied:
            raise StepError("No focus judgment to apply: run a focus scan first.")
        if self.no_optic:
            raise StepError("Macro mirror (Current optics): no optic to move; skip_step to the map.")
        sample = t.split("/")[0]
        corr = self.stage.focus_at_point(sample, fj["focus_point"], fj["best_optic"])
        self.applied.add(fj["id"])
        r = self.stage.bring_to_beam(t, self.positions(), correct_sn=True)
        target = dict(r["stage"], optic=r.get("optic_position_for_focus"))
        again = bool(self.settings.get("routine", {}).get("spem_after_focus", True))

        def after(_):
            self.focused.add(t)
            if again:                                   # step 4 / 8: back at PIX = PIY = 150, a SPEM again
                self._set_state("LOCATE_FINE", "optic and height corrected (working distance): SPEM again at "
                                               "PIX = PIY = 150")
            return {}
        out = self._move(f"{t} in focus: ZPS/CPS, SN to the analyser focus, piezo at 150 / 150", target, after)
        out["correction"] = corr.get("shift_mm")
        return out

    def do_map(self, binding_eV: float | None = None, deflx_from: float | None = None, deflx_to: float | None = None,
               deflx_step: float | None = None, step_time_ms: float | None = None, symmetry: str | None = None) -> dict:
        t = self._need_target()
        tpl = self.settings["scan_templates"]["map"]
        pos = self.positions()
        an = self._analyser("map_binding_eV", pos.get("hv"))
        if binding_eV is not None:
            a = self.settings["scan_templates"]["analyser"]
            an["fix_energy"] = round((pos.get("hv") or 100.0) - a["work_function_eV"] - float(binding_eV), 4)
        region = dict(an, enabled=True, mode="Fixed", position="All",
                      step_time_ms=float(step_time_ms or tpl["step_time_ms"]),
                      deflx_from=float(tpl["deflx_from"] if deflx_from is None else deflx_from),
                      deflx_to=float(tpl["deflx_to"] if deflx_to is None else deflx_to),
                      deflx_step=float(deflx_step or tpl["deflx_step"]))
        params = {"regions": [region], "positions": [{"enabled": True}]}
        sym = symmetry or (self.goals.get(t) or {}).get("symmetry") or self.a.lattice_symmetry
        if self.state == "ORIENT":
            self._count()
        return self._scan(f"Map on {t}", "map_cut", params, after=lambda r: self._judge_orientation(r, sym))

    def _judge_orientation(self, result: dict, symmetry) -> dict:
        d = self.a.data.latest("map", result.get("result_file"))
        j = judge_orientation(d, self.stage, self.settings["criteria"], symmetry=symmetry)
        j["target"] = self.target
        goal = self.goals.get(self.target)
        if goal and goal.get("kind") == "axis" and j["verdict"] == "ok":
            off = self._off_goal(j, goal)
            j["off_goal_deg"] = round(off, 2)
            if off <= self.settings["criteria"]["orient_deg"]:
                j["verdict"] = "aligned"
                j["why"] = f"The chosen axis is {off:.2f}° from the slit (≤ {self.settings['criteria']['orient_deg']})."
        pub = self._judgment(j, "orientation")
        if pub["verdict"] == "aligned" and self.state == "ORIENT":
            self._set_state("MEASURE", pub["why"])
        return {"judgment": pub}

    def _off_goal(self, j: dict, goal: dict) -> float:
        slit = j["slit_azimuth_deg"]
        per = goal["period"]
        lines = [(goal["axis_deg"] + k * per) % 180.0 for k in range(int(round(180.0 / per)))]
        return min(abs(((slit - a + 90.0) % 180.0) - 90.0) for a in lines)

    def do_rotate_to_goal(self) -> dict:
        t = self._need_target()
        goal = self.goals.get(t)
        oj = self.judgments.get("orientation")
        if not goal or goal.get("kind") != "axis":
            raise StepError("No orientation goal: set_orientation_goal first (ask the person).")
        if not oj or oj.get("target") != t or oj["verdict"] not in ("ok", "aligned"):
            raise StepError("No usable orientation judgment: run a map first.")
        pos = self.positions()
        options = self.stage.srn_for_azimuth(goal["axis_deg"], pos, period=goal["period"])
        usable = [o for o in options if o["in_usable_range"]]
        if not usable:
            raise StepError(f"No SRn in the usable range for that axis: {options}")
        srn = usable[0]["srn"]
        rot = self.stage.rotate(srn, None, pos, pos.get("optic"))
        rec = rot[rot["recommended"]]
        if rec["out_of_range"] or rec["collisions"]:
            raise StepError(f"Refused: {rec['out_of_range'] or rec['collisions']}")
        target = dict(rec["stage"], optic=rec.get("optic_position"))
        self.applied.add(oj["id"])

        def after(_):
            self.iterations[(t, "back")] = 0
            self.rotated.add(t)
            self.focused.discard(t)                     # step 8: the focus is corrected again after the turn
            self._set_state("LOCATE_FINE", f"turned SRn to {srn:.3f}: locate the target again, then map")
            return {"turned_to_srn": srn}
        out = self._move(f"Turn {t}: SRn {pos['srn']:.3f} -> {srn:.3f}", target, after)
        out["rotation"] = {"delta_srn": usable[0]["delta_srn"], "sn": rot["recommended"],
                           "distance_from_analyzer_focus_um": rec["distance_from_analyzer_focus_um"]}
        return out

    # ------------------------------------------------------------------ measuring
    def do_measure(self) -> dict:
        t = self._need_target()
        if not self.measure_plan:
            raise StepError("No measurement plan: set_measure_plan (ask the person).")
        results = []
        start = self.measured.get(t, 0)                 # a plan interrupted (manual: data not in the folder yet)
        n = len(self.measure_plan)
        for i, step in enumerate(self.measure_plan[start:], start + 1):
            kind = step["kind"]
            if kind == "map":
                r = self.do_map(**{k: v for k, v in step.items() if k in ("binding_eV", "deflx_from", "deflx_to",
                                                                          "deflx_step", "step_time_ms")})
            elif kind == "cut":
                d = float(step.get("deflx", 0.0))
                r = self.do_map(deflx_from=d, deflx_to=d, deflx_step=1.0, binding_eV=step.get("binding_eV"),
                                step_time_ms=step.get("step_time_ms"))
            elif kind == "hv_cuts":
                r = self.do_hv_cuts(**{k: v for k, v in step.items() if k != "kind"})
            else:
                r = self.do_photon_energy_scan(**{k: v for k, v in step.items() if k != "kind"})
            results.append({"step": i, "kind": kind, "status": r.get("status"), "proposal": r.get("proposal")})
            if r.get("status") == "waiting_for_data" and self.waiting_data:
                judge = self.waiting_data["after"]

                def after(res, i=i, judge=judge):        # the data came in: this step of the plan is done
                    out = judge(res) if judge else {}
                    self.measured[t] = i
                    if i == n:
                        self._set_state("DONE", "measurement plan done")
                    return out
                self.waiting_data["after"] = after
                return {"status": "waiting_for_data", "steps": results, "why": r.get("why")}
            if r.get("status") not in ("done", "auto"):
                return {"status": r.get("status"), "steps": results,
                        "note": "The plan stopped here; ask the person before going on."}
            self.measured[t] = i
        self._set_state("DONE", "measurement plan done")
        return {"status": "done", "steps": results}

    def _check_hv_optic(self) -> None:
        """H3: Only Capillary and Macro mirror (no_optic) are allowed for photon-energy changes; ZP is forbidden."""
        if not self.no_optic and self.beamline.optic_axis == "ZP S":
            raise StepError("Zone plate does not support wide photon-energy changes: only Capillary or Macro mirror "
                            "is allowed.")

    def _wait_hv(self, pe: dict, target_hv: float, timeout_s: float = 120.0) -> None:
        """Wait for the photon-energy device (mono / undulator) to finish moving before starting a scan."""
        if self.beamline.manual or self.beamline.backend_name == "twin":
            return
        moving = {s.upper() for s in self.beamline.config.get("motors", {}).get("moving_states", ["MOVING", "RUNNING"])}
        tol = float(pe.get("tolerance_eV", 0.1))
        deadline = time.time() + float(pe.get("timeout_s", timeout_s))
        time.sleep(0.1)
        while time.time() < deadline and not self.beamline._stop.is_set():
            try:
                state = str(self.beamline.gateway.read_state(pe["device"])[0]).upper()
            except Exception:                           # noqa: BLE001
                state = None
            if state == "FAULT":
                raise RuntimeError(f"Photon energy device {pe['device']} is in FAULT")
            if state is not None and state not in moving:
                try:
                    now = float(self.beamline.gateway.read_attribute(pe["device"], pe["attribute"])["value"])
                    if abs(now - target_hv) <= tol:
                        return
                except Exception:                       # noqa: BLE001
                    return
                return
            time.sleep(0.2)

    def do_set_photon_energy(self, hv: float, refocus: bool = True) -> dict:
        """The beamline's photon energy (Python Control's beamline energy device), and the optic refocused for
        it (Capillary or Macro mirror only; Zone plate is refused)."""
        self._check_hv_optic()
        pe = self.beamline.config["photon_energy"]
        hv = float(hv)
        refocus = bool(refocus) and not self.no_optic      # macro mirror: no optic to follow hv

        def run():
            self.beamline._check_allowed()
            # Validate Capillary refocus through safety.plan_move() before moving anything
            rplan = None
            if refocus:
                pos = self.positions()
                self.stage.set_photon_energy(hv)
                optic = self.stage.beam_on(pos).get("optic_position_for_focus")
                if optic is not None:
                    rplan = safety.plan_move(pos, {"optic": float(optic)}, self.stage, self.beamline, self.settings)
                    if not rplan.ok:
                        raise RuntimeError("Optic refocus refused: " + "; ".join(rplan.problems))
            # Start hv ramp first (HU256 is slow), move optics in parallel, then wait for hv before measuring
            self.beamline.gateway.write_attribute(pe["device"], pe["attribute"], hv)
            out = {"state": "finished", "hv": hv}
            self.stage.set_photon_energy(hv)
            if rplan is not None and rplan.steps:
                self.beamline.move([(a, v) for a, v, _ in rplan.steps])
                out["optic"] = rplan.steps[-1][1]
            self._wait_hv(pe, hv)
            return out
        cal = self.stage.session.record.optics
        shift = self.stage.session.energy_table.shift(cal.optic_type, hv, cal.optic_sign)
        details = {"hv": hv, "optic_follows": refocus,
                   "optic_shift_vs_95eV_mm": round(shift.shift, 4), "how": shift.source}
        if self.beamline.manual:
            details["by_hand"] = (f"Set the photon energy to {hv:g} eV on the beamline PC" + (", then the optic "
                                  "as this PC computes it (target in the Targets & positions window)" if refocus
                                  else "") + ", then press Done.")
        now = self.positions().get("hv")
        limit = float(self.settings["envelope"]["max_step"].get("hv", 0.0))
        outside = [] if now is not None and abs(hv - now) <= limit else [f"photon energy change (> {limit:g} eV)"]
        return self._propose("move", f"Photon energy {hv:g} eV" + (" and refocus" if refocus else ""), details, run,
                             outside)

    def do_hv_cuts(self, hv, deflx: float = 0.0, binding_eV: float | None = None, step_time_ms=None) -> dict:
        """A photon-energy series: at every hv, the energy set, the optic refocused (Capillary / Macro mirror only),
        one cut at E_F - binding."""
        self._check_hv_optic()
        hvs = [float(h) for h in (hv if isinstance(hv, (list, tuple)) else [hv])]
        steps = []
        for h in hvs:
            steps.append(self.do_set_photon_energy(h))
            if steps[-1].get("status") not in ("done", "auto"):
                return {"status": steps[-1].get("status"), "series": steps}
            steps.append(self.do_map(deflx_from=deflx, deflx_to=deflx, deflx_step=1.0, binding_eV=binding_eV,
                                     step_time_ms=step_time_ms))
            if steps[-1].get("status") not in ("done", "auto"):
                return {"status": steps[-1].get("status"), "series": steps}
        return {"status": "done", "series": [{"status": s.get("status"), "proposal": s.get("proposal")} for s in steps]}

    def do_photon_energy_scan(self, hv_start: float, hv_end: float, hv_step: float, deflx: float | None = None,
                              binding_eV: float | None = None, step_time_ms: float = 100.0) -> dict:
        """Python Control's Photon Energy Scan (Capillary / Macro mirror only; Zone plate is refused)."""
        self._check_hv_optic()
        an = self._analyser("map_binding_eV", float(hv_start))
        region = dict(an, enabled=True, mode="Fixed", step_time_ms=float(step_time_ms))
        params = {"hv_start": float(hv_start), "hv_end": float(hv_end), "hv_step": float(hv_step), "deflx": deflx,
                  "regions": [region]}
        return self._scan(f"Photon energy scan {hv_start:g}-{hv_end:g} eV", "photon_energy", params)

    # ------------------------------------------------------------------ free steps (expert)
    def do_move(self, **motors) -> dict:
        target = {k: v for k, v in motors.items() if (motor_name(k) in MOTOR_TO_AXIS) or k == "optic"}
        target = {(motor_name(k) if k != "optic" else k): float(v) for k, v in target.items()}
        if not target:
            raise StepError("move: give st, sz, sn, srn, srz, pix, piy and/or optic")
        return self._move("Move " + ", ".join(f"{k}={v:g}" for k, v in target.items()), target)

    def _need_target(self) -> str:
        if self.target is None:
            raise StepError("No target: finish the setup (set_targets, start).")
        return self.target

