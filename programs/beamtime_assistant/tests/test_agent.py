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


def test_only_the_core_tools():
    import beamtime_assistant.agent.tools as T
    from beamtime_assistant.assistant import Assistant  # noqa: F401
    assert T.ACTING == {"run_step", "wait_approval", "ask_user", "stop", "propose_acquisition_scan"}


def test_core_tool_list(twin_l2):
    assert [t.name for t in build(twin_l2)] == ["status", "next_actions", "run_step", "wait_approval", "ask_user",
                                                 "judgment", "journal", "stop", "acquisition_scans",
                                                 "acquisition_state", "wait_acquisition_scan", "inspect_nexus_file",
                                                 "save_position_bookmark", "list_position_bookmarks",
                                                 "propose_acquisition_scan"]


def test_agent_steps_record_the_motors_moved(twin_l2, tmp_path):
    from beamtime_assistant.ui.agent_service import AgentService
    a = twin_l2
    svc = AgentService(a)
    svc.call("run_step", {"action": "setup_demo"})
    svc.call("run_step", {"action": "start"})
    svc.call("run_step", {"action": "go_to_target", "why": "first target"})
    steps = svc.since(0)["steps"]
    assert [s["action"] for s in steps] == ["setup_demo", "start", "go_to_target"]
    moved = steps[-1]["moved"]
    assert moved and all(len(v) == 2 for v in moved.values())
    log = open(svc.log_path(), encoding="utf-8").read()
    assert "go_to_target" in log and "first target" in log and " → " in log
    svc.paused = True
    out = svc.call("run_step", {"action": "spem_rough"})
    assert out["result"]["status"] == "paused" and svc.since(0)["paused"]
    assert svc.call("status")["result"]["loop"]               # reading still answers while paused


def test_mcp_server_works_on_the_workbench_open(make_assistant):
    """The AI app's MCP server (agent/server.py) forwards to the workbench (agent/link.py): the same experiment."""
    import pytest
    qt = pytest.importorskip("beamtime_assistant.ui._qt")
    from beamtime_assistant.agent import link
    from beamtime_assistant.agent.server import workbench_server
    from beamtime_assistant.ui.agent_service import AgentService
    from beamtime_assistant.ui.workbench_link import Slow, WorkbenchServer
    q = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication([])
    a = make_assistant()
    svc = AgentService(a)

    def handle(r):
        if r["action"] == "tool_list":
            return {"tools": svc.specs(), "instructions": "rules"}
        return Slow(lambda: svc.call(r["name"], r.get("arguments")))
    wb = WorkbenchServer(handle)
    info = link.read()
    assert info and info["port"] == wb.port
    out = {}

    def client():
        server = workbench_server(info)
        out["names"] = list(server.tools)
        out["reply"] = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "run_step", "arguments": {"action": "setup_demo"}}})
    t = threading.Thread(target=client)
    t.start()
    end = time.time() + 30
    while t.is_alive() and time.time() < end:
        q.processEvents()
        time.sleep(0.01)
    wb.close()
    assert out["names"][:3] == ["status", "next_actions", "run_step"]
    assert not out["reply"]["result"]["isError"]
    assert svc.since(0)["steps"][0]["action"] == "setup_demo" and a.stage.target_names()
    assert link.read() is None                                   # the link file goes with the workbench
