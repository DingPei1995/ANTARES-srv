"""The delay after a PI X / PI Y move set by the step size (2026-12-07): the engine's settle, and tools/lib/pi_timing_test.py
with a fake stage. python -m pytest tests"""
import json
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTROL = os.path.join(REPO, "programs", "python_control")
sys.path.insert(0, os.path.join(REPO, "tools", "lib"))
sys.path.insert(0, CONTROL)

import pi_timing_test as pt                                             # noqa: E402
from acquisition import engine                                          # noqa: E402

SETTLE = {"base_s": 0.02, "per_um_s": 0.001, "max_s": 0.2}


def test_settle_time_grows_with_the_step():
    f = engine.ScanContext.settle_time
    assert abs(f(SETTLE, 0.1) - 0.0201) < 1e-9 and abs(f(SETTLE, -10) - 0.03) < 1e-9
    assert f(SETTLE, 1000) == 0.2 and f(SETTLE, None) == 0.2 and f(None, 5) == 0.0


def test_config_pi_axes():
    with open(os.path.join(CONTROL, "config", "acquisition.json"), encoding="utf-8") as fh:
        axes = json.load(fh)["motors"]["axes"]
    for axis, read in (("PI X", "Xmao"), ("PI Y", "Ymao"), ("PI Z", "Zmao")):
        assert axes[axis]["read_attribute"] == read
        assert abs(engine.ScanContext.settle_time(axes[axis]["settle"], 300.0) - 0.32) < 1e-9   # 0 / 300 line return


class FakeContext(object):
    """Only what ScanContext._settle uses."""
    say_lines = []
    settle_time = staticmethod(engine.ScanContext.settle_time)

    def say(self, text):
        self.say_lines.append(text)

    def checkpoint(self):
        pass


def test_engine_waits_from_the_write():
    ctx = FakeContext()
    spec = {"settle": SETTLE}
    t0 = time.time()
    engine.ScanContext._settle(ctx, "PI X", spec, 100.0, 150.0, t0)           # 50 um: 70 ms
    assert 0.065 <= time.time() - t0 < 0.2
    t0 = time.time()
    engine.ScanContext._settle(ctx, "PI X", spec, 100.0, 100.5, t0 - 1.0)     # written 1 s ago: no wait
    assert time.time() - t0 < 0.01
    assert len([s for s in ctx.say_lines if "PI X" in s]) == 1                # said once per scan


def pytest_approx_write(r):
    return r["write_s"]


class FakeStage(object):
    """The read-back follows the write after `lag` s (the parser's cache)."""

    def __init__(self, lag=0.004):
        self.lag, self.values, self.written, self.writes = lag, {"X": 100.0, "Y": 100.0}, {}, []

    def write_attribute(self, device, attribute, value):
        self.writes.append((attribute, value))
        self.written[attribute] = (value, time.perf_counter())

    def read_state(self, device):
        return ("ON", "")

    def read_attribute(self, device, attribute):
        axis = attribute[0]
        if axis in self.written and time.perf_counter() - self.written[axis][1] >= self.lag:
            self.values[axis] = self.written[axis][0]
        return {"value": self.values[axis]}


def test_one_step_and_run_put_back():
    stage = FakeStage()
    r = pt.one_step(stage, "X", "Xmao", 101.0, 0.02)
    assert r["reach_s"] is not None and r["reach_s"] >= 0.004 and r["stable"] and r["states"] == ["ON"]
    assert not r["at_first_read"]
    quick = pt.one_step(FakeStage(lag=0.0), "X", "Xmao", 101.0, 0.02)
    assert quick["at_first_read"] and quick["reach_s"] == pytest_approx_write(quick)
    results, start = pt.run(stage, [0.5, 5.0, 300.0], 1, 0.02, rest_s=0.0, log=lambda *_: None)
    assert start == {"PI X": 101.0, "PI Y": 100.0}
    assert ("X", 300.0) in stage.writes and ("X", 0.0) in stage.writes          # 300 um: 0 <-> 300
    assert stage.writes[-2:] == [("X", 101.0), ("Y", 100.0)]                  # both put back
    assert len(results["PI X"][0.5]) == 2 and len(results["PI Y"][5.0]) == 2
    table, measured, proposal = pt.propose(results, SETTLE, max_step=5.0)
    assert measured["base_s"] < 0.02 and proposal == {"base_s": 0.02, "per_um_s": 0.001, "max_s": 0.2}
    assert all(abs(v - 0.0) <= 300 for _, v in stage.writes)
    slow = pt.propose({"PI X": {0.5: [{"reach_s": 0.03, "write_s": 0.001, "states": ["ON"], "overshoot_um": 0,
                                        "stable": True, "at_first_read": False, "first_read_s": 0.01}],
                                50.0: [{"reach_s": 0.135, "write_s": 0.001, "states": ["ON"], "overshoot_um": 0,
                                        "stable": True, "at_first_read": False, "first_read_s": 0.01}]}},
                      SETTLE, max_step=50.0)[2]
    assert slow["base_s"] == 0.035 and abs(slow["per_um_s"] - 0.002) < 1e-6


def test_base_inside_the_range():
    assert pt.base_for(107.0, 300.0) == 0.0 and pt.base_for(107.0, 50.0) == 107.0 and pt.base_for(290.0, 50.0) == 250.0


def test_read_back_at_the_first_read_proposes_nothing_new():
    """srv12 2026-12-07: every read-back at the target on the first read (2 reads, ~106 ms = write + one read cycle),
    one slow read of 397 ms: no fit, the configured values, max_s raised to cover 300 um."""
    def row(t, first=True):
        return {"reach_s": 0.035, "write_s": 0.035, "first_read_s": t, "at_first_read": first, "states": ["ON"],
                "overshoot_um": 0.0, "stable": True}
    results = {"PI X": {0.1: [row(0.106), row(0.127)], 5.0: [row(0.106), row(0.397)], 300.0: [row(0.106)]}}
    table, measured, proposal = pt.propose(results, SETTLE, max_step=300.0)
    assert measured is None and proposal == {"base_s": 0.02, "per_um_s": 0.001, "max_s": 0.32}
    assert table[0]["at_first"] == 2 and table[0]["median_ms"] == 35.0
