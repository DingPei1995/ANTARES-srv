# -*- coding: utf-8 -*-
"""
Agents and Data acquisition (2026-12-16):

- write_attribute (API / MCP) checks a value as the windows do: the staff's motor limits, the limits of a scan axis
  and the anti-collision model (a rotation checked on the way); a refusal sends nothing;
- every operation of the Data acquisition window besides the scans is in the Service, the HTTP API and the MCP
  server: setup, restart after a beam loss, the data connection (no password through an agent), the data format,
  the scan sequence (check, save, load); refused without agent control and during a scan;
- the MCP server sends the tools of Data acquisition to the running Data acquisition program (its API);
- interpret_request: a request in words -> the call, or numbered options when it is not sure;
- mcp_server/local_chat.py with a fake model server: the person's "no" sends nothing, "yes" runs the call.

    QT_QPA_PLATFORM=offscreen python tests/test_agent_acquisition.py
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="antares_agent_acq_")
for name, value in (("ANTARES_SCAN_LOCK_DIR", "lock"), ("ANTARES_MOTOR_LIMITS_FILE", "limits.json"),
                    ("ANTARES_DATA_FORMAT_FILE", "format.json"), ("ANTARES_CONFIG_DIR", "config"),
                    ("ANTARES_LIVE_DIR", "live"), ("ANTARES_NEXUS_DIR", "nexus"),
                    ("ANTARES_SCAN_PARAMETERS_FILE", "p.json"), ("ANTARES_OPTICS_FILE", "optics_unset.json")):
    os.environ[name] = os.path.join(TMP, value)
os.makedirs(os.environ["ANTARES_SCAN_LOCK_DIR"], exist_ok=True)
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from acquisition import preflight, ruche_link                           # noqa: E402
from api import bridge                                                   # noqa: E402
from api.http_server import start_api                                    # noqa: E402
from api.service import ApiError, Service                                # noqa: E402
from config import motor_limits                                          # noqa: E402
from mcp_server import intent, local_chat, server as mcp                 # noqa: E402
from stage_model.calibration import CalibrationStore                     # noqa: E402
from tango_access import gateway as gateway_module                       # noqa: E402
from tango_access.backend_sim import SimBackend                          # noqa: E402
from ui import app as app_module                                         # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


def refused(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except ApiError as exc:
        return exc.status, str(exc)
    return None, ""


def service_of(act=True, mcp_process=False):
    gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                log_read_errors=False)
    settings = {"agent_control_enabled": act, "api_host": "127.0.0.1", "api_port": 0}
    if mcp_process:
        settings["_mcp_process"] = True
    return Service(gw, app_module._load_data(), settings)


def writes(service):
    gw, axes = service.gateway, service.scan_manager.config["motors"]["axes"]
    ref = CalibrationStore().latest("zone plate + OSA").optics          # the stage as in the ZP configuration
    for key, axis in preflight.STAGE_AXES:
        gw.write_attribute(axes[axis]["device"], axes[axis]["attribute"], float(getattr(ref.motors, key)))
    gw.write_attribute(axes["ZP S"]["device"], axes["ZP S"]["attribute"], float(ref.current_position))
    sn, srz, st = (axes[a]["device"] for a in ("S-N", "S-Rz", "S-T"))

    status, text = refused(service.write_attribute, sn, "position", -8)
    check("write S-N -8 (the plate would touch the OSA): refused by the anti-collision check, not sent",
          status == 403 and "ANTI-COLLISION" in text and "NOT sent" in text
          and abs(gw.read_attribute(sn, "position")["value"] - ref.motors.sn) < 1e-6, text[:120])
    status, text = refused(service.write_attribute, srz, "position", 90)
    check("write S-Rz 90: the rotation is checked on the way and refused before the end",
          status == 403 and "ANTI-COLLISION" in text and "S-Rz = 90" not in text, text[:120])
    status, text = refused(service.write_attribute, st, "position", 7.5)
    check("write S-T 7.5: outside the limits of the axis (-7 .. 7), not sent", status == 403 and "limits" in text, text)
    result = service.write_attribute(sn, "position", float(ref.motors.sn) + 0.01)
    check("a small S-N move is written, with the checks made",
          result["written"] and any("anti-collision" in c and "no contact" in c for c in result["checks"]), result)
    motor_limits.save(True, {"%s/position" % sn: (None, float(ref.motors.sn))}, "test")
    status, text = refused(service.write_attribute, sn, "position", float(ref.motors.sn) + 0.02)
    check("the staff's motor limits are applied to the API's writes too", status == 403 and "motor limits" in text, text)
    motor_limits.save(False, {}, "test")


def acquisition(service, idle):
    state = service.acquisition_state()
    check("acquisition state: setup, beam-loss restart, data connection, data format, scan",
          state["setup"] == "normal" and state["beam_restart"]["on"] is False and "connected" in state["data_connection"]
          and "per_point" in state["data_format"] and state["inputs_locked"] is None, state)
    for function, args in ((idle.set_setup, ("no_beam_no_optic",)), (idle.set_beam_restart, (True,)),
                           (idle.data_format_reset, ()), (idle.data_disconnect, ()),
                           (idle.data_set_folder, ("x",))):
        status, text = refused(function, *args)
        if function == idle.data_set_folder:          # not connected: said first
            check("set the folder while not connected: refused", status == 409, text)
            continue
        check("agent control off: %s refused, nothing changed" % function.__name__,
              status == 403 and "agent control is disabled" in text, text)
    check("setup: 'Test' (no beam, no optic) chosen through the API",
          service.set_setup("No_Beam_No_Optic")["setup"] == "no_beam_no_optic" and service.scan_manager.no_beam())
    check("unknown setup: refused with the known ones", "normal" in refused(service.set_setup, "fast")[1])
    check("restart after a beam loss: on", service.set_beam_restart("on")["beam_restart"]
          and service.scan_manager.beam_restart)
    fmt = service.data_format_set(add={"per_point": ["i12-m-cx1/ex/tc.2/temperature"]})
    check("data format: an attribute added to the per-point list (saved for the next scans)",
          "i12-m-cx1/ex/tc.2/temperature" in fmt["per_point"] and not fmt["is_default"], fmt)
    status, text = refused(service.data_format_set, add={"per_point": ["i12-m-cx1/ex/tc.2"]})
    check("data format: a name that is not domain/family/member/attribute is not added", status == 400, text)
    check("data format: back to the configuration's lists", service.data_format_reset()["is_default"])
    status, text = refused(service.data_connect, "20251234")
    check("connect a proposal: refused, its password is typed by the person (never through an agent)",
          status == 403 and "password" in text, text)
    roots = os.path.join(TMP, "ruche")
    os.makedirs(os.path.join(roots, "soleil", "com-antares"))
    os.makedirs(os.path.join(roots, "spool"))
    ruche_link._LINK = ruche_link.RucheLink(os.path.join(roots, "users"), os.path.join(roots, "soleil"),
                                            os.path.join(roots, "spool"), os.path.join(roots, "state.json"),
                                            last_file=os.path.join(roots, "last.json"))
    data = service.data_connect("com-antares", "2026/Test/S1", "S1")
    check("connect the commissioning project with a folder and a prefix",
          data["connected"] and data["folder"] == "2026/Test/S1" and data["prefix"] == "S1", data)
    check("browse the project", "2026" in service.data_browse("")["dirs"])
    check("disconnect", service.data_disconnect()["connected"] is False)
    steps = [{"scan": "spem", "parameters": {}}, {"scan": "focus", "parameters": {}}]
    listed = service.scan_list_check(steps + [{"scan": "nope"}])
    check("check a scan list: the points of each step, the unknown step named",
          listed["steps"][0]["points"] > 0 and not listed["ok"] and listed["steps"][2]["ok"] is False, listed)
    path = os.path.join(TMP, "list.json")
    service.scan_list_file(path, steps)
    check("save, then load a scan list", service.scan_list_file(path)["steps"] == steps)
    from acquisition import scan_lock
    token = scan_lock.acquire("SPEM", "another Data acquisition")
    with open(scan_lock.lock_path()) as fh:
        owner = json.load(fh)
    owner["pid"] = 1                                     # another program
    with open(scan_lock.lock_path(), "w") as fh:
        json.dump(owner, fh)
    status, text = refused(service.set_setup, "normal")
    check("another program scans: the setup is not changed (as the greyed-out row)", status == 409
          and "another program" in text, text)
    scan_lock.release(token)
    try:
        os.remove(scan_lock.lock_path())
    except OSError:
        pass
    service.set_setup("normal")
    service.set_beam_restart(False)


def forwarding(program):
    """The Data acquisition program's API, and the MCP server's call_tool sending to it."""
    server = start_api(program, dict(program.settings, api_port=0), "acquisition")
    port = server.server_address[1]
    values = bridge.read_config("acquisition")
    bridge.write_config(port, "acquisition", values["token"])
    reply = bridge.request("tools/set_acquisition_setup", {"arguments": {"setup": "beam_no_optic"}}, "acquisition")
    check("HTTP API: POST /api/tools/<tool> runs an MCP tool in the program", reply["setup"] == "beam_no_optic"
          and program.scan_manager.setup == "beam_no_optic", reply)
    check("HTTP API: GET /api/acquisition", bridge.request("acquisition", None, "acquisition")["setup"] == "beam_no_optic")
    check("HTTP API: POST /api/interpret", bridge.request("interpret", {"text": "pause the scan"}, "acquisition")
          ["next_call"]["tool"] == "control_scan")
    mcp_service = service_of(act=True, mcp_process=True)
    reply = mcp.call_tool(mcp_service, "set_acquisition_setup", {"setup": "normal"})
    check("MCP: a tool of Data acquisition goes to the running Data acquisition program",
          program.scan_manager.setup == "normal" and mcp_service.scan_manager.setup == "normal"
          and "Data acquisition (pid" in reply.get("_program", ""), reply)
    mcp.call_tool(mcp_service, "set_beam_loss_restart", {"on": True})
    check("MCP: the beam-loss restart set in the program, not in the MCP process",
          program.scan_manager.beam_restart and not mcp_service.scan_manager.beam_restart)
    program.set_beam_restart(False)
    reply = mcp.call_tool(mcp_service, "get_data_format", {})
    check("MCP: a tool not of the program's own state runs in the MCP process", "_program" not in reply, reply)
    server.shutdown()
    server.server_close()
    os.remove(bridge.config_path("acquisition"))
    reply = mcp.call_tool(mcp_service, "set_acquisition_setup", {"setup": "beam_no_optic"})
    check("MCP: Data acquisition not running: the tool runs in the MCP process and says so",
          mcp_service.scan_manager.setup == "beam_no_optic" and "not running" in reply.get("_program", ""), reply)


EXPECTED = [  # (request, "clear" tool and arguments, or "unclear" and the tools of the options)
    ("start a SPEM", "clear", "start_scan", {"scan": "spem", "parameters": {}}),
    ("dry run of the focus scan", "clear", "scan_dry_run", {"scan": "focus", "parameters": {}}),
    ("stop the scan", "clear", "control_scan", {"action": "stop"}),
    ("stop all motors", "clear", "emergency_action", {"action": "stop_all_motors"}),
    ("stop", "unclear", {"control_scan", "emergency_action", "stop_preset"}, None),
    ("switch to the test setup without beam", "clear", "set_acquisition_setup", {"setup": "no_beam_no_optic"}),
    ("change the setup", "unclear", {"set_acquisition_setup"}, None),
    ("turn on restart after beam loss", "clear", "set_beam_loss_restart", {"on": True}),
    ("beam loss", "unclear", {"set_beam_loss_restart", "get_acquisition_state"}, None),
    ("connect the data to com-antares folder 2026/Run5/S1", "clear", "connect_data",
     {"project": "com-antares", "folder": "2026/Run5/S1"}),
    ("connect the data", "unclear", {"connect_data", "get_data_connection"}, None),
    ("disconnect the data", "clear", "disconnect_data", {}),
    ("put the new files in folder 2026/Run5/SampleB", "clear", "set_data_folder", {"folder": "2026/Run5/SampleB"}),
    ("record i12-m-cx1/ex/tc.2/temperature at every point", "clear", "set_data_format",
     {"add": {"per_point": ["i12-m-cx1/ex/tc.2/temperature"]}}),
    ("add i12-m-cx1/ex/tc.2/temperature to the data format", "unclear", {"set_data_format"}, None),
    ("data format back to default", "clear", "reset_data_format", {}),
    ("move SN to 1.5", "clear", "write_attribute",
     {"device": "i12-m-cx1/ex/sample-mt_sn", "attribute": "position", "value": 1.5}),
    ("move S-T by 0.1", "unclear", {"write_attribute", "read_attribute"}, None),
    ("what scans are available", "clear", "list_scans", {}),
    ("run a scan", "unclear", {"start_scan"}, None),
    ("make me a coffee", "not_understood", {"get_acquisition_state", "list_scans", "get_scan_status"}, None),
]


def interpreting(service):
    for text, status, tool, arguments in EXPECTED:
        r = intent.interpret(text, service)
        if status == "clear":
            ok = r["status"] == "clear" and r["next_call"] == {"tool": tool, "arguments": arguments} \
                and ("confirm_first" in r) == (tool in mcp.ACTING)
        else:
            ok = r["status"] == status and {o["next_call"]["tool"] for o in r["options"]} == tool \
                and "something else" in r["ask_user"] and len(r["options"]) >= 2
        check("interpret %r -> %s" % (text, status), ok, r)


class FakeModel(object):
    """An OpenAI-compatible server answering from a script: [message, ...]; it records what it was sent."""

    def __init__(self, script):
        self.script, self.received = list(script), []
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8"))
                model.received.append(body)
                message = model.script.pop(0) if model.script else {"role": "assistant", "content": "done"}
                data = json.dumps({"choices": [{"message": message}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]


def tool_call(name, arguments):
    return {"role": "assistant", "content": "<think>hidden</think>", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def local_model(service):
    answers = []
    script = [tool_call("interpret_request", {"text": "switch to the test setup without beam"}),
              tool_call("run_tool", {"tool": "set_acquisition_setup", "arguments": {"setup": "no_beam_no_optic"}}),
              {"role": "assistant", "content": "Not changed: you said no."}]
    fake = FakeModel(script)
    chat = local_chat.Chat(service, local_chat.Client({"base_url": fake.url}), ask=lambda q: answers.append(q) or False,
                           say=lambda text: None)
    reply = chat.send("passe en mode test sans faisceau")
    sent = fake.received[-1]["messages"]
    check("local model (guided): two tools offered, the system prompt says to ask when unclear",
          [t["function"]["name"] for t in fake.received[0]["tools"]] == ["interpret_request", "run_tool"]
          and "NEVER choose an option yourself" in fake.received[0]["messages"][0]["content"])
    check("local model: the interpreter's answer goes back to the model",
          any(m["role"] == "tool" and '"status": "clear"' in m["content"] for m in sent))
    check("local model: a call that acts is asked to the person; 'no' sends nothing",
          len(answers) == 1 and "set_acquisition_setup" in answers[0] and service.scan_manager.setup == "normal"
          and any(m["role"] == "tool" and "refused_by_person" in m["content"] for m in sent)
          and reply == "Not changed: you said no.", (answers, service.scan_manager.setup, reply))
    check("local model: its <think> is not sent back", all("<think>" not in (m.get("content") or "") for m in sent))
    fake.server.shutdown()
    fake = FakeModel([tool_call("run_tool", {"tool": "set_acquisition_setup",
                                             "arguments": {"setup": "no_beam_no_optic"}}),
                      {"role": "assistant", "content": "Setup: test."}])
    chat = local_chat.Chat(service, local_chat.Client({"base_url": fake.url}), ask=lambda q: True,
                           say=lambda text: None)
    check("local model: 'yes' runs the call", chat.send("1") == "Setup: test."
          and service.scan_manager.setup == "no_beam_no_optic")
    service.set_setup("normal")
    fake.server.shutdown()
    status = None
    try:
        local_chat.Chat(service, local_chat.Client({"base_url": "http://127.0.0.1:9/v1", "timeout_s": 2})).send("hi")
    except local_chat.LLMError as exc:
        status = str(exc)
    check("local model: a server that is not running is said plainly", status and "cannot be reached" in status, status)


def main():
    service = service_of(act=True)
    idle = service_of(act=False)
    writes(service)
    acquisition(service, idle)
    forwarding(service_of(act=True))
    interpreting(service)
    local_model(service)
    from mcp_server import catalog
    check("mcp_server/API.md is up to date (python -m mcp_server.catalog --write)", catalog.main([]) == 0)
    print("\n%d / %d checks passed" % (sum(CHECKS), len(CHECKS)))
    return 0 if all(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
