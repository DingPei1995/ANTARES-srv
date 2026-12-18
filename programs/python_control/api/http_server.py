# -*- coding: utf-8 -*-
"""
Local HTTP API (JSON), started together with the window.

It shares the window's Gateway, so the read-only switch of the window also
applies here. By default it listens on 127.0.0.1 only.

    GET  /api/status
    GET  /api/sections
    GET  /api/equipment?section=C01&type=valve&vacuum=1
    GET  /api/equipment/<name>                      state and values of one equipment
    GET  /api/vacuum?section=CX1                    state and pressure of valves, pumps, gauges
    GET  /api/screens            GET /api/screens/<name>
    GET  /api/modules            GET /api/modules/<id>      functional modules and their devices
    GET  /api/scans                                         the scans and their parameters
    GET  /api/scans/status       GET /api/scans/points?last=50
    GET  /api/scans/mode                                    acquisition mode (tango / direct), where the data go
    GET  /api/analyser?image=1                              every value of the Analyser page (+ image summary)
    GET  /api/scans/dry_run_actions?last=200                the actions listed by the last dry run
    GET  /api/scans/beamline                                ScanServer busy with a COOX scan?
    GET  /api/scans/cut?point=12&energy=95.6&width=0.05     2D cut of a point: axes, EDC, MDC at an energy
    POST /api/scans/<id>/dry_run    body: {"parameters": {...}}   lists the actions, sends nothing
    POST /api/scans/<id>/start      body: {"parameters": {...}}   ACTS
    POST /api/scans/pause | resume | stop
    GET  /api/acquisition                               Data acquisition: setup, beam-loss restart, data, format, scan
    POST /api/acquisition/setup         body: {"setup": "normal" | "beam_no_optic" | "no_beam_no_optic"}   ACTS
    POST /api/acquisition/beam_restart  body: {"on": true}                ACTS (restart the scan after a beam loss)
    GET  /api/acquisition/data                          the data connection (Data storage)
    GET  /api/acquisition/data/browse?folder=2026/Run5  one folder of the connected project
    POST /api/acquisition/data/connect  body: {"project": "com-antares", "folder": ..., "prefix": ...}   ACTS
    POST /api/acquisition/data/folder   body: {"folder": "2026/Run5/Sample_A", "prefix": ...}           ACTS
    POST /api/acquisition/data/disconnect                                                                ACTS
    GET  /api/acquisition/format                        the Data format card (snapshot, per_point)
    POST /api/acquisition/format        body: {"snapshot": [...], "per_point": [...], "add": {}, "remove": {}}   ACTS
    POST /api/acquisition/format/reset                                                                   ACTS
    POST /api/scans/list/check          body: {"steps": [...]}    points and warnings of a scan list, sends nothing
    POST /api/interpret                 body: {"text": "..."}     a request in words -> the tool, or options to ask
    POST /api/panels/<id>/pdf        body: {"path": ...}     the panel's readings as a PDF (writes the file only)
    GET  /api/trends                                        the saved trends offered when the Trend opens
    GET  /api/tools                                         every MCP tool (name, acts, arguments)
    POST /api/tools/<tool>              body: {"arguments": {...}}   any MCP tool, same rules (the MCP server uses it)
    GET  /api/devices/<domain>/<family>/<member>/state
    GET  /api/devices/<domain>/<family>/<member>/attributes/<attribute>
    POST /api/devices/<domain>/<family>/<member>/commands/<command>      body: {"argument": ...}
    POST /api/devices/<domain>/<family>/<member>/attributes/<attribute>  body: {"value": ...}

The POST routes marked ACTS (and the devices' POST routes) act. They answer 403 unless read-only is
off AND agent_control_enabled is true (see api/service.py).

Every request needs the header X-API-Token: the token is written with the port to
~/.antares_supervision/agent_bridge_<main|acquisition>.json when the program starts
(api/bridge.py, as the agent bridge of ARPES viewer); bridge.request(path, body) does it for you.
"""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .service import ApiError

log = logging.getLogger("antares.api")


def _make_handler(service, token):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AntaresAPI/1.0"

        def log_message(self, fmt, *args):             # to the log file, not to a console
            log.info("%s %s", self.address_string(), fmt % args)

        def _send(self, status, payload):
            body = json.dumps(payload, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _handle(self, method):
            try:
                if token and self.headers.get("X-API-Token") != token:
                    raise ApiError("Missing or wrong X-API-Token header (token: api/bridge.py, "
                                   "~/.antares_supervision/agent_bridge_<program>.json)", 401)
                url = urlparse(self.path)
                parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                body = {}
                if method == "POST":
                    length = int(self.headers.get("Content-Length") or 0)
                    if length < 0 or length > 4 * 1024 * 1024:
                        raise ApiError("Request body too large", 413)
                    if length:
                        body = json.loads(self.rfile.read(length).decode("utf-8"))
                        if not isinstance(body, dict):
                            raise ApiError("JSON body must be an object", 400)
                self._send(200, self._route(method, parts, query, body))
            except ApiError as exc:
                self._send(exc.status, {"error": str(exc)})
            except (ValueError, KeyError) as exc:
                self._send(400, {"error": "Bad request: %s" % exc})
            except Exception as exc:                   # never let a request kill the server thread
                log.exception("API error")
                self._send(500, {"error": "%s: %s" % (type(exc).__name__, exc)})

        def _route(self, method, parts, query, body):
            if not parts or parts[0] != "api":
                raise ApiError("Unknown path. Start with /api/status", 404)
            p = parts[1:]
            if method == "GET":
                if p == ["status"]:
                    return service.status()
                if p == ["layout"]:
                    return service.layout(query.get("panel"))
                if p == ["unclassified"]:
                    return service.unclassified()
                if p == ["emergency"]:
                    return service.emergency()
                if p == ["homing"]:
                    return service.homing()
                if len(p) == 2 and p[0] == "homing":
                    return service.homing(p[1])
                if p == ["exclusive"]:
                    return service.exclusive()
                if p == ["presets"]:
                    return service.presets()
                if p == ["presets", "status"]:
                    return service.preset_status()
                if len(p) == 4 and p[0] == "presets" and p[3] == "plan":
                    return service.preset_plan(p[1], p[2])
                if p == ["read_errors"]:
                    return service.read_errors()
                if p == ["tango_tools"]:
                    return service.tango_tools()
                if p == ["connection_test"]:
                    return service.connection_test_report(query.get("all") not in ("1", "true", "yes"))
                if p == ["sections"]:
                    return service.sections()
                if p == ["equipment"]:
                    return service.equipment(query.get("section"), query.get("type"),
                                             query.get("vacuum") in ("1", "true", "yes"))
                if len(p) == 2 and p[0] == "equipment":
                    return service.read_equipment(p[1])
                if p == ["vacuum"]:
                    return service.vacuum(query.get("section"))
                if p == ["panels"]:
                    return service.panels()
                if len(p) == 2 and p[0] == "panels":
                    return service.panel(p[1])
                if p == ["scans"]:
                    return service.scans()
                if p == ["scans", "status"]:
                    return service.scan_status()
                if p == ["scans", "mode"]:
                    return service.acquisition_mode()
                if p == ["analyser"]:
                    return service.analyser_readings(query.get("image", False))
                if p == ["scans", "dry_run_actions"]:
                    return service.dry_run_actions(query.get("last", 200))
                if p == ["scans", "beamline"]:
                    return service.beamline_scan()
                if p == ["scans", "points"]:
                    return service.scan_points(query.get("last", 50))
                if p == ["scans", "cut"]:
                    return service.scan_cut(query.get("point"), query.get("energy"), query.get("width", 0.05))
                if p == ["acquisition"]:
                    return service.acquisition_state()
                if p == ["acquisition", "data"]:
                    return service.data_connection()
                if p == ["acquisition", "data", "browse"]:
                    return service.data_browse(query.get("folder", ""))
                if p == ["acquisition", "format"]:
                    return service.data_format()
                if p == ["trends"]:
                    return service.saved_trends()
                if p == ["tools"]:
                    from mcp_server.server import ACTING, TOOLS
                    return [{"name": t["name"], "acts": t["name"] in ACTING, "arguments": t["inputSchema"],
                             "description": t["description"]} for t in TOOLS]
                if len(p) == 5 and p[0] == "devices" and p[4] == "state":
                    return service.read_state("/".join(p[1:4]))
                if len(p) == 6 and p[0] == "devices" and p[4] == "attributes":
                    return service.read_attribute("/".join(p[1:4]), p[5])
            if method == "POST" and p[:1] == ["acquisition"]:
                if p == ["acquisition", "setup"]:
                    return service.set_setup(body.get("setup"))
                if p == ["acquisition", "beam_restart"]:
                    return service.set_beam_restart(body.get("on"))
                if p == ["acquisition", "data", "connect"]:
                    return service.data_connect(body.get("project"), body.get("folder", ""), body.get("prefix"))
                if p == ["acquisition", "data", "folder"]:
                    return service.data_set_folder(body.get("folder"), body.get("prefix"))
                if p == ["acquisition", "data", "disconnect"]:
                    return service.data_disconnect()
                if p == ["acquisition", "format"]:
                    return service.data_format_set(body.get("snapshot"), body.get("per_point"), body.get("add"),
                                                   body.get("remove"))
                if p == ["acquisition", "format", "reset"]:
                    return service.data_format_reset()
            if method == "POST" and len(p) == 3 and p[0] == "panels" and p[2] == "pdf":
                return service.save_panel_pdf(p[1], body.get("path"))
            if method == "POST" and p == ["scans", "list", "check"]:
                return service.scan_list_check(body.get("steps"))
            if method == "POST" and p == ["interpret"]:
                from mcp_server import intent
                return intent.interpret(body.get("text", ""), service)
            if method == "POST" and len(p) == 2 and p[0] == "tools":
                from mcp_server.server import call_tool
                return call_tool(service, p[1], body.get("arguments") or {}, forward=False)
            if method == "POST" and len(p) == 2 and p[0] == "emergency":
                return service.emergency_do(p[1])
            if method == "POST" and p[:2] == ["scans", "list"] and len(p) == 3 and p[2] in ("dry_run", "start"):
                return service.scan_list_start(body.get("steps"), dry_run=(p[2] == "dry_run"))
            if method == "POST" and p == ["presets", "stop"]:
                return service.preset_stop()
            if method == "POST" and len(p) == 4 and p[0] == "presets" and p[3] == "go":
                return service.preset_go(p[1], p[2])
            if method == "POST" and len(p) == 2 and p[0] == "exclusive":
                return service.exclusive_select(p[1], body.get("option"))
            if method == "POST" and len(p) == 2 and p[0] == "scans":
                return service.scan_control(p[1])
            if method == "POST" and len(p) == 3 and p[0] == "scans" and p[2] in ("dry_run", "start"):
                return service.scan_start(p[1], body.get("parameters"), dry_run=(p[2] == "dry_run"))
            if method == "POST" and len(p) == 6 and p[0] == "devices":
                device = "/".join(p[1:4])
                if p[4] == "commands":
                    return service.command(device, p[5], body.get("argument"))
                if p[4] == "attributes":
                    if "value" not in body:
                        raise ApiError('Body must be {"value": ...}')
                    return service.write_attribute(device, p[5], body["value"])
            raise ApiError("Unknown path or method", 404)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler


def start_api(service, settings, program="main"):
    """Start the API in a background thread. Returns the server (call .shutdown() to stop).
    The port and the token go to the bridge file of `program` (api/bridge.py): every request must
    carry that token in X-API-Token, as the agent bridge of ARPES viewer."""
    from . import bridge
    host = settings["api_host"]
    if host not in ("127.0.0.1", "localhost"):
        log.warning("api_host %s: the API is reachable from other computers (token still required)", host)
    import secrets
    token = settings.get("api_token") or secrets.token_hex(16)
    server = ThreadingHTTPServer((host, int(settings["api_port"])), _make_handler(service, token))
    bridge.write_config(int(settings["api_port"]), program, token)     # only once the port is ours
    server.daemon_threads = True
    server.bridge_file = bridge.config_path(program)
    threading.Thread(target=server.serve_forever, name="api", daemon=True).start()
    log.info("API listening on http://%s:%s", settings["api_host"], settings["api_port"])
    return server
