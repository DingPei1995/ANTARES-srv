"""The routine of the user guide (8 steps) driven the way a small model is told to: copy `next_call`, nothing else."""
import json

from beamtime_assistant.agent.tools import actions, build


def follow(a, answer="A", limit=90):
    """An 'agent' that only makes the next_call of the last result; the person answers `answer`."""
    a.ask = answer if callable(answer) else (lambda question, choices=None, timeout_s=0: answer)
    tools = {t.name: t.function for t in build(a)}
    out = tools["next_actions"]()
    calls, routines = [], []
    for _ in range(limit):
        call = out.get("next_call")
        if call is None or call["arguments"].get("action") == "finish":
            return calls, routines, call
        json.dumps(call)                                     # plain JSON, as a model writes it
        calls.append(call)
        out = tools[call["tool"]](**call["arguments"])
        routines.append(out.get("routine"))
    raise AssertionError(f"not finished after {limit} calls: {calls[-5:]}")


def test_copying_next_call_finishes_the_routine(twin_l2):
    a = twin_l2
    calls, routines, last = follow(a)
    assert last["arguments"]["action"] == "finish"
    assert calls[0]["arguments"]["action"] == "setup_demo"
    for t in a.stage.targets:
        assert a.exp.done[t] == ["GOTO", "LOCATE_ROUGH", "LOCATE_FINE", "FOCUS", "ORIENT", "MEASURE"]
    steps = {r.split(" ")[0] for r in routines if r}
    assert {"2/8", "3/8", "5/8", "6/8", "7/8", "8/8"} <= steps
    # the person was asked for the family (step 6), and the answer became the next call
    asked = [i for i, c in enumerate(calls) if c["tool"] == "ask_user"]
    assert asked and calls[asked[0] + 1]["arguments"] == {
        "action": "set_orientation_goal", "args": {"family": "A"}, "why": "the person's choice"}
    assert a.exp.judgments["orientation"]["verdict"] == "aligned"


def test_results_put_what_a_small_model_needs_first(twin_l2):
    tools = {t.name: t for t in build(twin_l2)}
    assert tools["run_step"].properties["action"]["enum"] == actions()
    r = tools["run_step"].function(action="setup_demo")
    assert list(r)[:2] == ["routine", "state_now"] and r["next_call"]["arguments"]["action"] == "start"
    bad = tools["run_step"].function(action="apply_focus")
    assert bad["status"] == "refused" and bad["next_call"]["arguments"]["action"] == "start"
    tools["run_step"].function(action="start")
    r = tools["run_step"].function(action="go_to_target")
    assert list(r)[:3] == ["routine", "status", "state_now"] and r["sn"]["from"] == "the height of the plate model"
    r = tools["run_step"].function(action="spem_rough")
    assert list(r)[:5] == ["routine", "status", "verdict", "why", "state_now"] and "judgment" not in r


def test_sn_by_eye_and_straight_to_the_piezo_spem(make_assistant):
    from conftest import BIG_ENVELOPE
    a = make_assistant(autonomy="L2", envelope=BIG_ENVELOPE, routine={"coarse_spem": False})
    tools = {t.name: t.function for t in build(a)}
    tools["run_step"](action="setup_demo")
    tools["run_step"](action="start")
    assert [x["action"] for x in a.exp.next_actions()] == ["go_to_target", "set_sn_by_eye"]
    assert a.exp.next_call()["arguments"]["action"] == "go_to_target"
    tools["run_step"](action="set_sn_by_eye", args={"sn": 0.2})
    r = tools["run_step"](action="go_to_target")
    assert r["sn"]["from"] == "set by eye (0.200)" and abs(a.beamline.positions()["sn"] - 0.2) < 1e-3
    assert a.exp.state == "LOCATE_FINE" and r["routine"].startswith("2/8 PIX / PIY SPEM")
