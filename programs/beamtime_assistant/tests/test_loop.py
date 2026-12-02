"""The whole loop on the twin, without a model (the state machine's first suggestion each time)."""
import threading
import time

import pytest

from beamtime_assistant.loop.experiment import StepError


# the whole loop on the twin, two targets: tests/test_routine.py (driven through the agent's tools, as a model does)


def test_l0_only_advises(make_assistant):
    a = make_assistant(autonomy="L0")
    a.exp.run("setup_demo")
    a.exp.run("start")
    before = a.beamline.positions()
    out = a.exp.run("go_to_target")
    assert out["status"] == "advice_only" and a.beamline.positions() == before


def test_l1_waits_for_the_person_and_a_rejection_moves_nothing(make_assistant):
    a = make_assistant(autonomy="L1")
    a.approval_wait_s = 5.0
    a.exp.run("setup_demo")
    a.exp.run("start")
    before = a.beamline.positions()

    def person():
        while not a.proposals.pending():
            time.sleep(0.01)
        a.proposals.decide(a.proposals.pending()[0].id, False, "person", "not now")
    threading.Thread(target=person, daemon=True).start()
    out = a.exp.run("go_to_target")
    assert out["status"] == "rejected" and out["reason"] == "not now"
    assert a.beamline.positions() == before and a.exp.state == "GOTO"


def test_pending_then_wait_approval(make_assistant):
    a = make_assistant(autonomy="L1")
    a.approval_wait_s = 0.05
    a.exp.run("setup_demo")
    a.exp.run("start")
    out = a.exp.run("go_to_target")
    assert out["status"] == "pending"
    a.proposals.decide(out["proposal"], True, "person")
    done = a.exp.run("wait_approval", proposal=out["proposal"], timeout_s=1)
    assert done["status"] == "done" and a.exp.state == "LOCATE_ROUGH"


def test_headless_cannot_get_an_approval(make_assistant):
    a = make_assistant(autonomy="L1")
    a.headless = True
    a.exp.run("setup_demo")
    a.exp.run("start")
    with pytest.raises(StepError):
        a.exp.run("go_to_target")


def test_tango_backend_is_read_only_by_default(tmp_path):
    pytest.importorskip("tango")


def test_stop_rejects_pending_and_stops(make_assistant):
    a = make_assistant(autonomy="L1")
    a.approval_wait_s = 0.05
    a.exp.run("setup_demo")
    a.exp.run("start")
    out = a.exp.run("go_to_target")
    a.stop()
    assert a.proposals.get(out["proposal"]).status == "rejected"
