# -*- coding: utf-8 -*-
"""
Direct link to the MBS analyser program C:\\A1Soft\\GenAcqTE.vi, WITHOUT Tango (step 2 of the
acquisition, config/acquisition.json "acquisition_mode": "direct").

What GenAcqTE.vi offers (read from the VI file itself, 2026-11-24; see ANTARES-srv docs/python_control/ACQUISITION_MODES.md):
besides its Tango device server (i12-m-cx1/ex/mbs, used by COOX) it contains a TCP server with three
sockets, the same protocol as the MBS "EPICS server" (A1Soft\\EpicsServer\\mbsServer\\testClient.py):

    command socket (1234)   one JSON object per line, ended by CR LF; one reply per request
        {"cmd": "GET",    "id": 7, "values": "*"}                    all parameters (51)
        {"cmd": "GET",    "id": 7, "values": "lensMode"}
        {"cmd": "SET",    "id": 7, "values": {"lensMode": "L4Ang0d8"}}
        {"cmd": "ACTION", "id": 7, "values": "START"}   START STARTLD STOP DET_OFF GET_ACQ_STATS GET_IMAGE
    data socket (1235)      after ACTION GET_IMAGE: a binary header (big-endian 4-byte words, first
                            word 0x0000F0F0) followed by the image (4-byte integers), then a second
                            (live) image
    live socket (1236)      live view frames (header 20 bytes + data), sent by the server by itself

Error codes of the server (A1Soft\\EpicsServer\\mbsServer\\mbseaServer-errors.txt): 5000 invalid enum
value, 5001 unknown parameter, 5002 unknown keyword, 5004 read-only parameter, 5006 bad detector window,
5007 value outside limits, 5008 numSteps only in Swept, 5010 cannot SET while acquisition is active.
The ports come from <CALIB>\\EPICS\\EpicsPar.txt (default 1234 / 1235 / 1236).

NOT VERIFIED on the beamline (see the test list): how GenAcqTE.vi is switched to this TCP server (the
VI chooses "EPICS" or "TANGO" from *TangoInstance in <CALIB>\\INSTR\\HardwareDefinitions.txt), the JSON
key of the command ("cmd" in testClient.py; a comment in the VI names it "command"), the form of the
replies, and the exact header of the data socket. Everything that may differ is in config/acquisition.json,
block "direct"; the header is found automatically when possible.

Two classes:
    MbsTcpClient    the protocol (thread safe)
    MbsTcpBackend   the analyser seen as ONE device with the Tango names of i12-m-cx1/ex/mbs (State,
                    LensMode, Image32, Start...), so that the scan code, the panels and the read-only
                    switch of the Gateway work unchanged (tango_access/backend_route.py routes it).
"""
import json
import socket
import struct
import threading
import time

try:
    import numpy as np
except ImportError:                         # numpy is in requirements.txt; lists work without it
    np = None

MARKER = 0xF0F0

# Tango attribute of i12-m-cx1/ex/mbs -> parameter of the TCP server (names read from GenAcqTE.vi).
DEFAULT_PARAMETERS = {
    "Acquisition": "acqMode", "LensMode": "lensMode", "PASSENERGY": "passEnergy",
    "StartKE": "startKe", "EndKE": "endKe", "CenterKE": "centreKe", "StepSize": "stepSize",
    "Frames": "frames", "NoScans": "numScans", "ActScans": "actScans", "NoSteps": "numSteps",
    "TotSteps": "totSteps", "DithSteps": "dithSteps", "Width": "width", "FirstEnergy": "firstEnergy",
    "NoSlices": "numSlice", "StartX": "startX", "EndX": "endX", "StartY": "startY", "EndY": "endY",
    "DeflX": "deflX", "DeflY": "deflY", "LMList": "LMList", "PEList": "PEList", "AcqModeList": "AcqModeList",
    "EScaleMin": "EScaleMin", "EScaleMax": "EScaleMax", "EScaleMult": "EScaleMult",
    "XScaleMin": "XScaleMin", "XScaleMax": "XScaleMax", "XScaleMult": "XScaleMult", "XScaleName": "XScaleName",
    "YScaleMin": "YScaleMin", "YScaleMax": "YScaleMax", "YScaleMult": "YScaleMult", "YScaleName": "YScaleName",
    "OverRange": "OverRange", "MonitorOn": "MonitorOn", "SlitNo": "SlitNo", "Connection": "Connection",
    "OverRArr": "OverRArr", "Discr": "discr", "ADCMask": "adcMask", "ADCOffset": "adcOffset",
    "PCntType": "pCntType", "PcMask": "pcMask", "SoftBinX": "softBinX", "SoftBinY": "softBinY",
}
# Tango attributes of the Analyser page that the TCP server does not list (AddFMS, CKE, NoESteps, SpinOffs,
# ADCMODE, RadCorr, PcntON, GlobParam, MaxCount, VoltStep, U485OPEN, Continue, EScaleName, YScaleNane):
# the page shows them as "not in the TCP interface".
DEFAULT_ACTIONS = {"Start": "START", "Stop": "STOP", "StartLD": "STARTLD", "DetectorOff": "DET_OFF"}
# GetState.vi of A1Soft: RUNNING == 1, STANDBY == 0, MOVING == 2
DEFAULT_STATES = {"0": "STANDBY", "1": "RUNNING", "2": "MOVING"}
READ_ONLY = {"ActScans", "NoSteps", "TotSteps", "LMList", "PEList", "AcqModeList", "EScaleMin", "EScaleMax",
             "EScaleMult", "XScaleMin", "XScaleMax", "XScaleMult", "XScaleName", "YScaleMin", "YScaleMax",
             "YScaleMult", "YScaleName", "OverRange", "Image32"}
TEXT = {"Acquisition", "LensMode", "PASSENERGY", "XScaleName", "YScaleName", "Connection"}


class MbsTcpError(Exception):
    pass


def _number(value):
    """The server sends every value as text (testClient.py): '12' -> 12, '0.5' -> 0.5, other text unchanged."""
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_number(v) for v in value]
    text = str(value).strip()
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return value


def parse_values(reply):
    """{parameter: value} from a reply, whatever form the server uses: {"values": {...}},
    {"values": [{"name": value}, ...]}, {"values": [["name", value], ...]}, {"values": [{"name": n,
    "value": v}, ...]}, or parallel lists "parameters" + "values"."""
    values = None
    for key in ("values", "Values", "ValueArr", "value"):
        if key in reply:
            values = reply[key]
            break
    names = reply.get("parameters") or reply.get("ParameterArr") or reply.get("names")
    out = {}
    if isinstance(values, dict):
        out.update(values)
    elif isinstance(values, list) and isinstance(names, list) and len(names) == len(values):
        out.update(zip(names, values))
    elif isinstance(values, list):
        for item in values:
            if isinstance(item, dict) and "name" in item:
                out[item["name"]] = item.get("value")
            elif isinstance(item, dict):
                out.update(item)
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                out[item[0]] = item[1]
    return {str(k): _number(v) for k, v in out.items()}


def reply_error(reply):
    """The error text of a reply, or None when the reply says OK."""
    for key in ("response", "Response", "status", "result"):
        if key in reply:
            text = str(reply[key]).strip()
            if text.upper().startswith("OK"):
                return None
            if text.upper().startswith("ERR") or text:
                detail = reply.get("error") or reply.get("message") or reply.get("code") or reply.get("CommStr")
                return "%s%s" % (text, " (%s)" % detail if detail else "")
    if reply.get("error"):
        return str(reply["error"])
    return None


def find_header(words):
    """Layout of a data-socket header from its first 4-byte words (big-endian), or None.
    The header starts with the marker 0xF0F0 and holds two (width, height, length) triples, length =
    width x height x 4 (the image, then the live image). testClient.py (older server): marker, index,
    actScans, w1, h1, l1, w2, h2, l2 (36 bytes); GenAcqTE.vi moved a message id just after the marker.
    Returns {"size": header bytes, "first": index of w1, "second": index of w2, "before": [words between
    the marker and w1]}."""
    if not words or words[0] != MARKER:
        return None
    for first in range(1, len(words) - 2):
        w, h, n = words[first:first + 3]
        if w and h and n == w * h * 4:
            for second in (first + 3, first + 4, first + 5):
                if second + 2 < len(words):
                    w2, h2, n2 = words[second:second + 3]
                    if n2 == w2 * h2 * 4:
                        return {"size": 4 * (second + 3), "first": first, "second": second,
                                "before": words[1:first]}
            return {"size": 4 * (first + 3), "first": first, "second": None, "before": words[1:first]}
    return None


class MbsTcpClient(object):
    """The three sockets of GenAcqTE.vi. Connects on first use; after an error the next request
    reconnects. Every request holds a lock: one request at a time on the command socket."""

    def __init__(self, cfg):
        self.cfg = cfg or {}
        self.host = self.cfg.get("host", "127.0.0.1")
        ports = self.cfg.get("ports", {})
        self.ports = (int(ports.get("command", 1234)), int(ports.get("data", 1235)), int(ports.get("live", 1236)))
        self.timeout = float(self.cfg.get("timeout_s", 5.0))
        self.key = self.cfg.get("command_key", "cmd")
        self.dtype = self.cfg.get("pixel_type", ">u4")
        self.header_words = self.cfg.get("data_header")        # fixed layout, or None = found automatically
        self._cmd = self._data = self._live = None
        self._lock = threading.RLock()
        self._id = 0
        self._live_thread = None
        self.last_header = None                                 # the last data header, for the probe tool

    # ---- connection ------------------------------------------------------
    def describe(self):
        return "%s:%d/%d/%d" % ((self.host,) + self.ports)

    def connected(self):
        return self._cmd is not None

    def connect(self):
        with self._lock:
            if self._cmd is not None:
                return
            try:
                self._cmd = socket.create_connection((self.host, self.ports[0]), timeout=self.timeout)
                if self.cfg.get("use_data_socket", True):
                    self._data = socket.create_connection((self.host, self.ports[1]), timeout=self.timeout)
                if self.cfg.get("use_live_socket", True):
                    self._live = socket.create_connection((self.host, self.ports[2]), timeout=self.timeout)
                    self._start_live_drain()
            except OSError as exc:
                self.close()
                raise MbsTcpError("No TCP server of GenAcqTE.vi at %s (%s). GenAcqTE.vi must run with its TCP "
                                  "(EPICS) interface; see the test list." % (self.describe(), exc))

    def close(self):
        with self._lock:
            for name in ("_cmd", "_data", "_live"):
                sock = getattr(self, name)
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                setattr(self, name, None)

    def _start_live_drain(self):
        """The live socket is filled by the server by itself: read it and throw it away, so that the
        server never blocks on a full buffer. The live images are not used (GET_IMAGE gives the cut)."""
        sock = self._live

        def drain():
            while self._live is sock and sock is not None:
                try:
                    sock.settimeout(1.0)
                    if not sock.recv(65536):
                        break
                except socket.timeout:
                    continue
                except OSError:
                    break
        self._live_thread = threading.Thread(target=drain, name="mbs-live-drain", daemon=True)
        self._live_thread.start()

    # ---- command socket --------------------------------------------------
    def request(self, command, values, timeout=None):
        """Send one request, return the decoded reply. Raises MbsTcpError on a refused request."""
        with self._lock:
            self.connect()
            self._id = (self._id % 9999) + 1
            message = {self.key: command, "id": self._id, "values": values}
            try:
                self._cmd.settimeout(timeout or self.timeout)
                self._cmd.sendall((json.dumps(message) + "\r\n").encode("utf-8"))
                line = self._read_line(self._cmd, timeout or self.timeout)
            except (OSError, socket.timeout) as exc:
                self.close()
                raise MbsTcpError("GenAcqTE.vi did not answer %s %s (%s)" % (command, values, exc))
        try:
            reply = json.loads(line.replace("\\", "/"))        # as testClient.py: paths with backslashes
        except ValueError:
            raise MbsTcpError("Reply of GenAcqTE.vi is not JSON: %r" % line[:200])
        if not isinstance(reply, dict):
            reply = {"values": reply}
        error = reply_error(reply)
        if error:
            raise MbsTcpError("GenAcqTE.vi refused %s %s: %s" % (command, json.dumps(values), error))
        return reply

    @staticmethod
    def _read_line(sock, timeout):
        data, deadline = b"", time.time() + timeout
        while not data.endswith(b"\r\n"):
            if time.time() > deadline:
                raise socket.timeout("no end of line after %.1f s" % timeout)
            chunk = sock.recv(4096)
            if not chunk:
                raise OSError("connection closed by GenAcqTE.vi")
            data += chunk
        return data[:-2].decode("utf-8", "replace")

    def get(self, names="*"):
        """{parameter: value}. names = "*" (all), one name, or a list of names."""
        if isinstance(names, (list, tuple)):
            out = {}
            for name in names:
                out.update(self.get(name))
            return out
        return parse_values(self.request("GET", names))

    def set(self, name, value):
        text = value if isinstance(value, str) else ("%d" % value if isinstance(value, int) and not
                                                      isinstance(value, bool) else repr(value) if
                                                      isinstance(value, float) else str(value))
        return self.request("SET", {name: text})

    def action(self, name, timeout=None):
        return self.request("ACTION", name, timeout)

    # ---- data socket -----------------------------------------------------
    def _recv_exact(self, n):
        out = bytearray()
        while len(out) < n:
            chunk = self._data.recv(min(1 << 20, n - len(out)))
            if not chunk:
                raise OSError("data socket closed by GenAcqTE.vi")
            out.extend(chunk)
        return bytes(out)

    def get_image(self):
        """ACTION GET_IMAGE, then the image from the data socket: (2D array [height][width], header dict)."""
        with self._lock:
            self.connect()
            if self._data is None:
                raise MbsTcpError("The data socket is switched off (direct.use_data_socket)")
            self.action("GET_IMAGE", timeout=max(self.timeout, 10.0))
            try:
                self._data.settimeout(max(self.timeout, 10.0))
                header = self._read_header()
                w, h, n = header["width"], header["height"], header["length"]
                raw = self._recv_exact(n)
                if header.get("live_length"):
                    self._recv_exact(header["live_length"])     # the live image that follows: not used
            except (OSError, socket.timeout) as exc:
                self.close()
                raise MbsTcpError("Image not received from GenAcqTE.vi (%s)" % exc)
        return self._to_image(raw, w, h), header

    def _read_header(self):
        if self.header_words:                                   # fixed layout from the configuration
            names = list(self.header_words)
            words = struct.unpack(">%dI" % len(names), self._recv_exact(4 * len(names)))
            header = dict(zip(names, words))
            if header.get("marker", MARKER) != MARKER:
                raise MbsTcpError("Data header does not start with 0xF0F0: %r" % (words[:4],))
        else:
            peek = self._peek(64)
            words = list(struct.unpack(">%dI" % (len(peek) // 4), peek[:len(peek) // 4 * 4]))
            layout = find_header(words)
            if layout is None:
                raise MbsTcpError("Data header not understood: %s. Set direct.data_header in "
                                  "config/acquisition.json (tools/mbs_tcp_probe.py prints it)."
                                  % " ".join("%08x" % w for w in words[:12]))
            self._recv_exact(layout["size"])
            f, s = layout["first"], layout["second"]
            header = {"marker": words[0], "before": layout["before"], "width": words[f], "height": words[f + 1],
                      "length": words[f + 2]}
            if s is not None:
                header.update(live_width=words[s], live_height=words[s + 1], live_length=words[s + 2])
        self.last_header = header
        return header

    def _peek(self, n):
        """Up to n bytes of the data socket without taking them (the header is at most 64 bytes)."""
        deadline = time.time() + max(self.timeout, 10.0)
        data, last_size, still_since = b"", -1, time.time()
        while len(data) < n and time.time() < deadline:
            data = self._data.recv(n, socket.MSG_PEEK)
            if not data:
                raise OSError("data socket closed by GenAcqTE.vi")
            if len(data) != last_size:
                last_size, still_since = len(data), time.time()
            if len(data) >= 36:                                 # enough for the smallest known header
                layout = find_header(list(struct.unpack(">%dI" % (len(data) // 4), data[:len(data) // 4 * 4])))
                if layout and (layout["second"] is not None or time.time() - still_since > 0.3):
                    break                                       # both triples seen, or nothing more comes
            time.sleep(0.01)
        return data

    def _to_image(self, raw, width, height):
        if np is not None:
            arr = np.frombuffer(raw, dtype=np.dtype(self.dtype)).astype(np.int64 if "u" in self.dtype else np.int32)
            return arr.reshape(int(height), int(width))
        fmt = ">%d%s" % (len(raw) // 4, "I" if "u" in self.dtype else "i")
        flat = struct.unpack(fmt, raw)
        return [list(flat[r * width:(r + 1) * width]) for r in range(height)]


class MbsTcpBackend(object):
    """The analyser behind the TCP server, seen as one device with the attribute names of the Tango
    device i12-m-cx1/ex/mbs (config "direct.parameters" maps them to the TCP names).
    Reads are served from one 'GET *' kept for `cache_s` (the panels read ten values every second);
    a write or a command empties the cache."""
    name = "mbs_tcp"
    writes_allowed = None                   # set by the Gateway (through the routing backend)

    def __init__(self, cfg):
        self.cfg = cfg or {}
        self.client = MbsTcpClient(self.cfg)
        self.host = self.client.describe()
        self.parameters = dict(DEFAULT_PARAMETERS, **(self.cfg.get("parameters") or {}))
        self.actions = dict(DEFAULT_ACTIONS, **(self.cfg.get("actions") or {}))
        self.states = dict(DEFAULT_STATES, **(self.cfg.get("state_values") or {}))
        self.state_parameter = self.cfg.get("state_parameter", "state")
        self.cache_s = float(self.cfg.get("cache_s", 0.3))
        self._cache, self._cache_time, self._lock = {}, 0.0, threading.Lock()
        self._lower = {k.lower(): k for k in self.parameters}

    def _tcp_name(self, attribute):
        key = self._lower.get(str(attribute).lower())
        if key is None:
            raise MbsTcpError("'%s' is not in the TCP interface of GenAcqTE.vi (config direct.parameters)" % attribute)
        return key, self.parameters[key]

    def _all(self, fresh=False):
        with self._lock:
            if fresh or time.time() - self._cache_time > self.cache_s:
                self._cache = {k.lower(): v for k, v in self.client.get("*").items()}
                self._cache_time = time.time()
            return dict(self._cache)

    def _value(self, tcp_name, fresh=False):
        values = self._all(fresh)
        low = tcp_name.lower()
        if low not in values:                                   # not part of 'GET *': ask for it alone
            fetched = {k.lower(): v for k, v in self.client.get(tcp_name).items()}
            with self._lock:
                self._cache.update(fetched)
            values.update(fetched)
        return values.get(low)

    def _check_device(self, device):
        pass                                                    # one device only: the route decides

    # ---- reading ---------------------------------------------------------
    def read_state(self, device):
        try:
            raw = self._value(self.state_parameter)
        except MbsTcpError as exc:
            return "UNKNOWN", str(exc)
        text = str(raw).strip()
        state = self.states.get(text, text.upper() if text else "UNKNOWN")
        return state, "GenAcqTE.vi (TCP %s): %s" % (self.host, state)

    def read_attribute(self, device, attribute):
        name = str(attribute)
        if name.lower() == "image32":
            image, _header = self.client.get_image()
            value = image
        elif name.lower() in ("state", "status"):
            state, status = self.read_state(device)
            value = state if name.lower() == "state" else status
        else:
            key, tcp = self._tcp_name(name)
            value = self._value(tcp)
            name = key
        return {"value": value, "quality": "VALID", "unit": "", "label": name,
                "format": "%s" if name in TEXT else "%6.4g", "writable": name not in READ_ONLY,
                "w_value": None}

    def list_attributes(self, device):
        return ["State", "Status", "Image32"] + sorted(self.parameters)

    def list_commands(self, device):
        return [("State", "DevVoid"), ("Status", "DevVoid")] + [(k, "DevVoid") for k in sorted(self.actions)]

    def read_property(self, device, name):
        return None

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0

    def open_connections(self):
        return 1 if self.client.connected() else 0

    # ---- acting (the Gateway has already checked the read-only switch) ---
    def _allowed(self, what):
        if self.writes_allowed is None or not self.writes_allowed():
            from tango_access.errors import ReadOnlyError
            raise ReadOnlyError("Read-only mode (second lock, direct analyser link): '%s' was not sent" % what)

    def write_attribute(self, device, attribute, value):
        key, tcp = self._tcp_name(attribute)
        if key in READ_ONLY:
            raise MbsTcpError("%s is read only" % key)
        self._allowed("write %s = %r" % (key, value))
        self.client.set(tcp, value)
        with self._lock:
            self._cache_time = 0.0

    def command(self, device, name, argument=None):
        key = {k.lower(): k for k in self.actions}.get(str(name).lower())
        if key is None:
            raise MbsTcpError("Command '%s' has no TCP action (config direct.actions)" % name)
        self._allowed("command %s" % key)
        self.client.action(self.actions[key])
        with self._lock:
            self._cache_time = 0.0
