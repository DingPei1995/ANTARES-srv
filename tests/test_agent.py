import json
import threading
import time

from beamtime_assistant.agent import catalog
from beamtime_assistant.agent.protocol import Server
from beamtime_assistant.agent.tools import ACTING, build


def test_api_reference_is_up_to_date():
    with open(catalog.PATH, encoding="utf-8") as fh:
        assert fh.read() == catalog.generate(), "run: python -m beamtime_assistant.agent.catalog --write"


def test_read_only_hint_matches_acting(twin_l2):
    for t in build(twin_l2):
        assert t.read_only == (t.name not in ACTING), t.name


def test_mcp_round_trip(twin_l2):
    from beamtime_assistant.agent.server import make_server
    s = make_server(twin_l2)
    init = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    assert init["result"]["protocolVersion"] == "2025-03-26" and "nano-ARPES" in init["result"]["instructions"]
    r = s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "run_step", "arguments": {"action": "nonsense"}}})
    assert not r["result"]["isError"] and "refused" in r["result"]["content"][0]["text"]
    bad = s.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nope"}})
    assert bad["error"]["message"] == "no tool called 'nope'"


def test_runner_with_a_fake_llama_server(make_assistant):
    from fake_llm import FakeLLM
    from beamtime_assistant.agent.runner import Runner
    llm = FakeLLM()
    try:
        a = make_assistant(autonomy="L1", llm={"base_url": llm.url, "max_tool_calls_per_turn": 14})
        stop = threading.Event()

        def person():
            while not stop.is_set():
                for p in a.proposals.pending():
                    a.proposals.decide(p.id, True, "test")
                time.sleep(0.01)
        threading.Thread(target=person, daemon=True).start()
        log = []
        r = Runner(a, on_event=lambda k, t: log.append((k, t)))
        r.turn("Set up the demo and start.")
        stop.set()
        assert a.exp.state not in ("SETUP", "GOTO")
        assert llm.requests[0]["tools"] and llm.requests[0]["messages"][0]["role"] == "system"
        assert all("<think>" not in (m.get("content") or "") for m in r.messages if m["role"] == "assistant")
        assert any(k == "tool" and "run_step" in t for k, t in log)
    finally:
        llm.close()


def test_runner_reports_a_missing_server(make_assistant):
    from beamtime_assistant.agent.runner import LLMError, Runner
    import pytest
    a = make_assistant(llm={"base_url": "http://127.0.0.1:9/v1", "timeout_s": 2})
    with pytest.raises(LLMError):
        Runner(a).turn("hello")
