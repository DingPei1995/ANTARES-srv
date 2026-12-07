"""tools/archive/beam_down_check.py (the double-click tools/archive/test_beam_down.sh, 2026-12-07): the decision and the report.
python -m pytest tests"""
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTROL = os.path.join(REPO, "programs", "python_control")
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))
sys.path.insert(0, CONTROL)

import beam_down_check as check                                         # noqa: E402
from acquisition import beam_watch                                      # noqa: E402

SPEC = beam_watch.config_of({"beam_loss": {"front_end": {"down_states": ["DISABLE"], "open_states": ["OPEN"],
                                                         "current_min_mA": 200.0}}})


def test_beam_up_writes_nothing():
    out = check.decide(SPEC, "OPEN", 450.0, 449.0, user_says_down=True)
    assert out["beam_down"] is False and not out["down_states_add"] and out["verified"] is None


def test_currents_disagree_writes_nothing():
    out = check.decide(SPEC, "DISABLE", 2.6, 499.0)
    assert out["beam_down"] is None and "DISAGREE" in out["notes"][0]


def test_new_state_is_added_and_verified():
    out = check.decide(SPEC, "fault", 0.0, 0.0)
    assert out["beam_down"] is True and out["down_states_add"] == ["FAULT"] and out["verified"] is True


def test_disable_confirmed():
    out = check.decide(SPEC, "DISABLE", None, 0.0)
    assert out["beam_down"] is True and out["down_states_add"] == [] and out["verified"] is True


def test_hand_close_is_never_a_down_state():
    out = check.decide(SPEC, "CLOSE", 0.0, 0.0)
    assert out["down_states_add"] == [] and out["verified"] is True           # the current catches it
    out = check.decide(SPEC, "CLOSE", None, None, user_says_down=True)
    assert out["beam_down"] is True and out["down_states_add"] == [] and out["verified"] is False


def test_no_current_and_no_answer():
    out = check.decide(SPEC, "DISABLE", None, None)
    assert out["beam_down"] is None


def test_script_in_simulation():
    """The report: readings, the decision and the proposed change (the simulation's front-end current is far from
    the machine's: the script says so and proposes nothing). Nothing is written."""
    env = dict(os.environ, ANTARES_TEST_SIMULATE="1", ANTARES_SITE="srv", QT_QPA_PLATFORM="offscreen",
               PYTHONPATH=os.path.join(REPO, "site"))
    env.pop("ANTARES_ACCESS", None)
    before = sorted(os.listdir(os.path.join(CONTROL, "config")))
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "archive", "beam_down_check.py"), "--beam-down", "yes"],
                         cwd=CONTROL, env=env, capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    assert "=== Decision" in out.stdout and "i12-m-cx1/ex/pi" in out.stdout and "=== PROPOSED change" in out.stdout
    assert sorted(os.listdir(os.path.join(CONTROL, "config"))) == before
