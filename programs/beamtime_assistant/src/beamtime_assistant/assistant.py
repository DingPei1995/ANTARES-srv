"""The Beamtime Assistant: everything of one session in one object.

    Assistant(settings)
        .stage      QuickAlignment (copied) + the loop's stage computations      stage/service.py
        .beamline   Python Control's gateway and scans (copied), simplified    control/beamline.py
        .panels     Undulator and Beamline optics panels                       control/panels.py
        .data       the data folder (SPEM, focus scans, maps)                  data/folder.py
        .exp        the experiment loop (state machine and steps)              loop/experiment.py
        .proposals  moves and scans waiting for a person                       loop/proposals.py
        .journal    everything that happened                                   loop/journal.py

The agent's tools (agent/tools.py) and the window (ui/monitor.py) both work on one Assistant. Questions to the
person (`ask`) and approvals go through the window; without a window (`headless`), nothing that needs a person
can run.
"""
from __future__ import annotations

import itertools
import threading
import time

from . import settings as settings_module
from .control.beamline import Beamline
from .control.panels import Panels
from .data.folder import DataFolder
from .loop.experiment import Experiment
from .loop.journal import Journal
from .loop.proposals import ProposalQueue
from .stage.service import StageService

_qid = itertools.count(1)


class Question:
    def __init__(self, text: str, choices=None):
        self.id = f"Q{next(_qid)}"
        self.text = text
        self.choices = list(choices or [])
        self.answer: str | None = None
        self.event = threading.Event()


class Assistant:
    def __init__(self, settings: dict | None = None, overrides: dict | None = None, headless: bool = False):
        self.settings = settings or settings_module.load(overrides=overrides)
        st = self.settings
        self.headless = headless
        self.approval_wait_s = 900.0
        # the sample heights H accurate (SN from H)? False: SN from Set SN by eye. Asked at Samples and devices done
        self.heights_exact: bool | None = None
        self.listeners = []
        import os
        if st["work_folder"]:
            os.makedirs(st["work_folder"], exist_ok=True)
        self.journal = Journal(st["work_folder"] or st["data_folder"])     # what the assistant writes
        self.data = DataFolder(st["data_folder"], float(st.get("data_cache_s", 5.0)))
        configs = str(settings_module.resolve(st["stage_configs"]))
        self.stage = StageService(configs, st["plate"], st["optic"])
        self.world = None
        self.acquisition = None     # Python Control's Data acquisition of the main panel (ui/acquisition_host.py)
        if st["backend"] == "twin":
            import os
            from .twin.world import TwinWorld
            self.world = TwinWorld(st, configs, os.path.join(st["data_folder"], "twin"))
        self.beamline = Beamline(st, self.stage.optic, self.world, data=self.data)
        if st["backend"] == "manual":                       # moving by hand takes longer than approving
            self.approval_wait_s = self.agent_approval_wait_s = float(st["manual"]["approval_wait_s"])
        self.panels = Panels(self.beamline)
        self.proposals = ProposalQueue(self.journal)
        self.exp = Experiment(self)
        self.lattice_symmetry = st.get("symmetry", "hexagonal")
        self.questions: list[Question] = []
        # what the person runs elsewhere (the main panel: Data acquisition's scan, Go to position): "" when free;
        # the agent's moves and scans are not sent meanwhile (loop/experiment.py busy_elsewhere)
        self.busy_elsewhere = None
        self.journal.add("start", backend=st["backend"], autonomy=st["autonomy"], data_folder=st["data_folder"],
                         read_only=self.beamline.gateway.read_only, agent_control=self.beamline.agent_control)

    @property
    def work_path(self) -> str:
        """Where the assistant writes its files (experiment log, plate session): the work folder, or the data folder
        when none is set."""
        return self.settings.get("work_folder") or self.data.path

    # ------------------------------------------------------------------ events for the window
    def emit(self, kind: str, payload) -> None:
        for callback in list(self.listeners):
            try:
                callback(kind, payload)
            except Exception:                                  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ questions to the person
    def ask(self, text: str, choices=None, timeout_s: float = 900.0) -> str | None:
        """Ask the person (in the window) and wait for the answer; None if nobody answers in time."""
        if self.headless:
            return None
        q = Question(text, choices)
        self.questions.append(q)
        self.journal.add("question", id=q.id, text=text, choices=q.choices)
        self.emit("question", q)
        q.event.wait(timeout=float(timeout_s))
        return q.answer

    def pending_question(self) -> Question | None:
        return next((q for q in self.questions if not q.event.is_set()), None)

    def answer(self, qid: str, text: str) -> None:
        for q in self.questions:
            if q.id == qid and not q.event.is_set():
                q.answer = str(text)
                self.journal.add("answer", id=qid, text=q.answer)
                q.event.set()
                return

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        pos = self.exp.positions()
        pend = [p.public() for p in self.proposals.pending()]
        q = self.pending_question()
        return {"time": time.strftime("%H:%M:%S"), "backend": self.beamline.backend_name,
                "autonomy": self.settings["autonomy"], "can_act": self.beamline.can_act()[0],
                "loop": self.exp.snapshot(),
                "positions": {k: (None if v is None else round(v, 4)) for k, v in pos.items()},
                "photon_energy": self.stage.session._energy_info(),
                "pending_approvals": pend, "question_waiting": None if q is None else q.text,
                "scan": {k: self.beamline.scans.status().get(k) for k in ("state", "done", "total", "message")},
                "optic": "macro mirror (no optic)" if getattr(self.stage, "no_optic", False) else self.stage.optic,
                "busy_elsewhere": self.exp.busy_elsewhere() or None,
                "data_folder": self.data.path}

    def stop(self) -> dict:
        """Stop everything now and reject what is waiting."""
        out = self.beamline.stop()
        acq = getattr(self, "acquisition", None)        # Data acquisition of the main panel (ui/acquisition_host.py)
        if acq is not None:
            try:
                out = dict(out, **acq.agent_stop())
            except Exception as exc:                    # noqa: BLE001 (the rest is stopped anyway)
                out = dict(out, acquisition=f"stop failed: {exc}")
        self.proposals.reject_all("STOP pressed")
        self.journal.add("stop", **out)
        self.emit("stop", out)
        return out
