# -*- coding: utf-8 -*-
"""
api/bridge.py
=============
How another process finds and is allowed to use the local HTTP API of a running program, as the
agent bridge of ARPES viewer (arpes_viewer/agent/bridge.py):

* the API listens on 127.0.0.1 only;
* each program (main panel "main", Data acquisition "acquisition") writes its port and a random
  token to ``agent_bridge_<program>.json`` in the settings folder (``~/.antares_supervision``, or
  ``ANTARES_CONFIG_DIR``), readable by this user only;
* every request must carry the token in the header ``X-API-Token`` (a fixed ``api_token`` in
  config/settings.json is used instead of a random one when it is set).

Only someone who can read that file can use the API. ``request()`` is the client side.
Nothing here imports Qt.
"""
import json
import os
import secrets
import socket
import urllib.error
import urllib.request

FILE_NAME = "agent_bridge_%s.json"


class BridgeUnavailable(RuntimeError):
    """No program is listening: it is not running, or its API is switched off."""


def config_path(program="main"):
    folder = os.environ.get("ANTARES_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".antares_supervision")
    return os.path.join(folder, FILE_NAME % program)


def write_config(port, program="main", token=None, pid=None):
    """Write the port and the token (a new random one unless given), readable by this user only."""
    path = config_path(program)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    host = socket.gethostname().split(".")[0]
    values = {"port": int(port), "token": token or secrets.token_hex(16), "pid": int(pid or os.getpid()),
              "host": host, "url": "http://127.0.0.1:%d/api/" % int(port)}
    tmp = "%s.%s.%d.tmp" % (path, host, os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(values, handle)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return values


def read_config(program="main"):
    try:
        with open(config_path(program), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        raise BridgeUnavailable("The %s program is not running with its API (api_enabled in config/settings.json)."
                                % program)


def request(path, body=None, program="main", timeout=30.0):
    """GET (no body) or POST (body) /api/<path> of the running program; its JSON reply, or raise."""
    values = read_config(program)
    url = "http://127.0.0.1:%d/api/%s" % (int(values["port"]), path.lstrip("/"))
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST",
                                 headers={"X-API-Token": values.get("token") or "",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as reply:
            return json.loads(reply.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            message = json.loads(exc.read().decode("utf-8")).get("error")
        except (ValueError, AttributeError):
            message = None
        raise RuntimeError(message or "HTTP %s" % exc.code)
    except OSError as exc:
        raise BridgeUnavailable("Could not reach the %s program on port %s (%s)." % (program, values.get("port"), exc))
