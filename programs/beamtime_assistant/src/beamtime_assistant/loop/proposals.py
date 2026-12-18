"""Proposals: what the assistant wants to do on the beamline, waiting for a person (or allowed by the envelope).

A proposal is a move or a scan, with its plan (steps, checks) in words. Its life:

    pending -> approved -> running -> done | failed
            -> rejected                       (by the person, with an optional reason)
    advice_only                               (autonomy L0: shown, never run)
    auto -> running -> ...                    (autonomy L2, inside the envelope)

Only the window (a person) approves or rejects; no tool of the agent can.
"""
from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field

_ids = itertools.count(1)


@dataclass
class Proposal:
    kind: str                       # "move" | "scan"
    title: str
    details: dict
    run: object = None              # function() -> result dict, called once approved
    id: str = field(default_factory=lambda: f"P{next(_ids)}")
    status: str = "pending"
    created: str = field(default_factory=lambda: time.strftime("%H:%M:%S"))
    decided_by: str = ""
    reason: str = ""
    result: dict | None = None
    _event: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict:
        out = {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status,
               "created": self.created, "details": self.details}
        if self.decided_by:
            out["decided_by"] = self.decided_by
        if self.reason:
            out["reason"] = self.reason
        if self.result is not None:
            out["result"] = self.result
        return out


class ProposalQueue:
    def __init__(self, journal):
        self.journal = journal
        self.items: dict[str, Proposal] = {}
        self.listeners = []
        self._lock = threading.Lock()

    def _changed(self, p: Proposal):
        for callback in list(self.listeners):
            try:
                callback(p)
            except Exception:                              # noqa: BLE001
                pass

    def add(self, p: Proposal) -> Proposal:
        with self._lock:
            self.items[p.id] = p
        self.journal.add("proposal", id=p.id, kind=p.kind, title=p.title, status=p.status, details=p.details)
        self._changed(p)
        return p

    def pending(self) -> list[Proposal]:
        with self._lock:
            return [p for p in self.items.values() if p.status == "pending"]

    def get(self, pid: str) -> Proposal:
        with self._lock:
            if pid not in self.items:
                raise ValueError(f"No proposal {pid!r}")
            return self.items[pid]

    def decide(self, pid: str, approve: bool, by: str = "person", reason: str = "") -> Proposal:
        """A person's decision (the window). Only a pending proposal can be decided."""
        with self._lock:
            if pid not in self.items:
                raise ValueError(f"No proposal {pid!r}")
            p = self.items[pid]
            if p.status != "pending":
                raise ValueError(f"{pid} is {p.status}, not pending")
            p.status = "approved" if approve else "rejected"
            p.decided_by, p.reason = by, reason
        self.journal.add("decision", id=pid, status=p.status, by=by, reason=reason)
        self._changed(p)
        p._event.set()
        return p

    def reject_all(self, reason: str) -> None:
        for p in self.pending():
            try:
                self.decide(p.id, False, "system", reason)
            except ValueError:                             # decided concurrently
                pass

    def wait(self, p: Proposal, timeout_s: float) -> str:
        p._event.wait(timeout=max(0.0, float(timeout_s)))
        with self._lock:
            return p.status

    def execute(self, p: Proposal) -> dict:
        with self._lock:
            if p.status not in ("approved", "auto"):
                raise ValueError(f"{p.id} cannot execute in status {p.status!r}")
            p.status = "running"
        self._changed(p)
        try:
            result = p.run() or {}
            # "no_new_data": manual mode, the person measured but the file is not in the folder yet (asked later)
            status = "done" if result.get("state", "finished") in ("finished", "done", "no_new_data") else "failed"
        except Exception as exc:                           # noqa: BLE001 (the error goes back to the agent as text)
            result = {"error": f"{type(exc).__name__}: {exc}"}
            status = "failed"
        with self._lock:
            p.result = result
            p.status = status
        self.journal.add("executed", id=p.id, status=p.status, result=p.result)
        self._changed(p)
        return p.result
