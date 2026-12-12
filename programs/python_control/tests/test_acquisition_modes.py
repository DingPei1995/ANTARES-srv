#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The two acquisition modes (acquisition/modes.py), without the beamline:

- direct: a FAKE GenAcqTE.vi TCP server (three sockets, JSON commands, binary data header with the
  marker 0xF0F0) stands for the LabVIEW program. Checked: the protocol client, the header found by
  itself (testClient.py layout and GenAcqTE.vi layout), the pseudo device behind the Gateway (read-only
  switch, both locks), a full Map/Cut scan and a SPEM raster through it, the data written on this PC
  (.npy and .hdf5), the scan refused cleanly when the server is missing.
- tango: the order of the RecordingManager commands with per-point recording (a real run against a
  recording spy and the fake analyser), the dry run of the ScanServer variant, the mode switch itself,
  the A1Soft check, the window banner, the API / MCP.

    python tests/test_acquisition_modes.py
"""
import json
import re
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ANTARES_SIM_SNAPSHOT"] = "off"          # the tests use the invented values, not data/sim_snapshot.json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ANTARES_OPTICS_FILE"] = os.path.join(__import__("tempfile").gettempdir(), "antares_optics_unset_%d.json" % os.getpid())  # the global optic (config/current_optics.py) not set in tests
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import numpy as np                                                    # noqa: E402

from acquisition import engine, mbs_tcp, modes, storage               # noqa: E402
from acquisition import analyser as analyser_module                   # noqa: E402
from tango_access import gateway as gateway_module                    # noqa: E402
from tango_access.backend_route import RoutingBackend                 # noqa: E402
from tango_access.backend_sim import SimBackend                       # noqa: E402
from tango_access.errors import ReadOnlyError                         # noqa: E402
from widgets.controls import SetEntry                                 # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   -> %s" % (detail,)))


# ---------------------------------------------------------------------------
class FakeGenAcq(object):
    """What GenAcqTE.vi does on its TCP sockets, as far as it could be read from the VI. The acquisition
    lasts frames x numScans ms; actScans counts up; the image grows during it."""

    def __init__(self, header="genacqte", key="cmd", slices=40, steps=60):
        self.header, self.key = header, key
        self.p = {"acqMode": "Fixed", "lensMode": "L4Ang0d8", "passEnergy": "PE050", "centreKe": "95.0",
                  "startKe": "90", "endKe": "100", "stepSize": "0.05", "frames": "10", "numScans": "3",
                  "actScans": "0", "numSteps": str(steps), "numSlice": str(slices), "startX": "252",
                  "endX": "1234", "startY": "151", "endY": "950", "deflX": "0", "deflY": "0",
                  "LMList": ["L4Ang0d8", "L4Ang1d6"], "PEList": ["PE020", "PE050", "PE100"],
                  "EScaleMin": "94.0", "EScaleMult": "0.0333", "EScaleMax": "96.0", "XScaleMin": "-15.0",
                  "XScaleMult": "0.75", "XScaleMax": "15", "XScaleName": "Y Angle(Degrees)", "state": "0"}
        self.sets, self.actions, self.started_at = [], [], None
        self.servers = [socket.socket() for _ in range(3)]
        for s in self.servers:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", 0))
            s.listen(1)
        self.ports = [s.getsockname()[1] for s in self.servers]
        self.data_conn = None
        self.stop = False
        for index in range(3):
            threading.Thread(target=self._accept, args=(index,), daemon=True).start()

    def _accept(self, index):
        while not self.stop:
            try:
                conn, _ = self.servers[index].accept()
            except OSError:
                return
            if index == 0:
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()
            elif index == 1:
                self.data_conn = conn
            else:
                threading.Thread(target=self._live, args=(conn,), daemon=True).start()

    def _live(self, conn):
        while not self.stop:                       # live view frames, 20-byte header, as the VI does
            try:
                conn.sendall(struct.pack(">5I", 0xF0F0, 0, 4, 4, 64) + b"\0" * 64)
            except OSError:
                return
            time.sleep(0.1)

    def _tick(self):
        if self.started_at is None:
            return
        frames, scans = int(self.p["frames"]), int(self.p["numScans"])
        done = int((time.time() - self.started_at) * 1000.0 / frames)
        if done >= scans:
            self.p.update(actScans=str(scans), state="0")
            self.started_at = None
        else:
            self.p.update(actScans=str(done), state="1")

    def image(self):
        h, w = int(self.p["numSlice"]), int(self.p["numSteps"])
        level = int(self.p["actScans"]) + 1
        rows = np.arange(h).reshape(-1, 1)
        cols = np.arange(w).reshape(1, -1)
        return (level * (rows + 1) * 10 + cols + int(float(self.p["deflX"]) * 1000)).astype(">u4")

    def _serve(self, conn):
        buf = b""
        while not self.stop:
            try:
                chunk = conn.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\r\n" in buf:
                line, buf = buf.split(b"\r\n", 1)
                reply = self._handle(json.loads(line.decode()))
                conn.sendall((json.dumps(reply) + "\r\n").encode())

    def _handle(self, msg):
        self._tick()
        cmd, mid, values = msg.get(self.key), msg.get("id"), msg.get("values")
        if cmd is None:
            return {"id": mid, "response": "ERROR", "error": "5002 Unknown keyword"}
        if cmd == "GET":
            if values == "*":
                return {"id": mid, "response": "OK", "values": dict(self.p)}
            if values not in self.p:
                return {"id": mid, "response": "ERROR", "error": "5001 Unknown parameter"}
            return {"id": mid, "response": "OK", "values": {values: self.p[values]}}
        if cmd == "SET":
            if self.p["state"] == "1":
                return {"id": mid, "response": "ERROR", "error": "5010 Cannot SET while acquisition is active"}
            for k, v in values.items():
                if k not in self.p:
                    return {"id": mid, "response": "ERROR", "error": "5001 Unknown parameter"}
                self.p[k] = v
                self.sets.append((k, v))
            return {"id": mid, "response": "OK"}
        if cmd == "ACTION":
            self.actions.append(values)
            if values == "START":
                self.started_at, self.p["state"], self.p["actScans"] = time.time(), "1", "0"
            elif values == "STOP":
                self.started_at, self.p["state"] = None, "0"
            elif values == "GET_IMAGE":
                img = self.image()
                h, w = img.shape
                if self.header == "testclient":       # marker, index, actScans, w1 h1 l1, w2 h2 l2
                    head = struct.pack(">9I", 0xF0F0, 1, int(self.p["actScans"]), w, h, w * h * 4, 2, 2, 16)
                else:                                  # GenAcqTE.vi: msg id moved after the marker, + state
                    head = struct.pack(">11I", 0xF0F0, mid or 0, 1, int(self.p["state"]), int(self.p["actScans"]),
                                       w, h, w * h * 4, 2, 2, 16)
                self.data_conn.sendall(head + img.tobytes() + b"\1" * 16)
            return {"id": mid, "response": "OK"}
        return {"id": mid, "response": "ERROR", "error": "unknown command"}

    def close(self):
        self.stop = True
        for s in self.servers:
            try:
                s.close()
            except OSError:
                pass


class BeamlineSim(SimBackend):
    """The simulation backend under another name, so that the real analyser classes are used."""
    name = "tango-test"
    host = "test"


class Spy(object):
    """Records commands / writes sent to one device (the RecordingManager), answers STANDBY."""
    name = "spy"

    def __init__(self):
        self.calls = []
        self.writes_allowed = None

    def read_state(self, device):
        return "STANDBY", "spy"

    def read_attribute(self, device, attribute):
        return {"value": "", "quality": "VALID", "unit": "", "format": "%s", "label": attribute, "writable": True}

    def command(self, device, name, argument=None):
        self.calls.append(("command", name))

    def write_attribute(self, device, attribute, value):
        self.calls.append(("write", attribute, value))

    def list_attributes(self, device):
        return []

    def list_commands(self, device):
        return []

    def read_property(self, device, name):
        return None

    def open_connections(self):
        return 0


class FakeScanServer(Spy):
    """scan.1 and the MBS as seen on the beamline during a COOX Map (2026-11-24): after Start, for every
    trajectory point the MBS is RUNNING for cut_s, then STANDBY, pointNumber +1 at that moment (points done),
    the next cut gap_s later (actuatorsDelay). The image of a point carries its DeflX in its counts."""

    def __init__(self, cut_s=0.4, gap_s=0.25):
        super(FakeScanServer, self).__init__()
        self.cut_s, self.gap_s = cut_s, gap_s
        self.written, self.started = {}, None

    def write_attribute(self, device, attribute, value):
        self.written[attribute] = value

    def command(self, device, name, argument=None):
        if name == "Start":
            self.started = time.time()

    def _points(self):
        """[(fast value, slow value)] in the order measured: the fast dimension (actuators) inside."""
        fast = (self.written.get("trajectories") or [[]])[0]
        slow = (self.written.get("trajectories2") or [[None]])[0]
        return [(a, b) for b in slow for a in fast]

    def _progress(self):
        """As the real ScanServer: move to point k, wait gap_s (actuatorsDelay), cut for cut_s, then move on."""
        points = self._points()
        if self.started is None:
            return 0, False, None
        period = self.cut_s + self.gap_s
        t = time.time() - self.started
        done = min(len(points), int(t // period))
        running = done < len(points) and (t - done * period) >= self.gap_s
        current = min(done, len(points) - 1) if points else None
        return done, running, current

    def read_state(self, device):
        done, running, _ = self._progress()
        if "scan" in device:
            return ("MOVING" if self.started and done < len(self._points()) else "ON"), "fake ScanServer"
        return ("RUNNING" if running else "STANDBY"), "fake MBS"

    def read_attribute(self, device, attribute):
        done, running, current = self._progress()
        values = {"pointNumber": done, "XScaleMin": -15.0, "XScaleMult": 1.0, "EScaleMin": 90.0,
                  "EScaleMult": 0.1, "NoSteps": 20, "NoSlices": 10, "runName": "root.fake.scan"}
        points = self._points()
        fast_name = ((self.written.get("actuators") or ["x/x/x/none"])[0]).split("/")[-1].lower()
        slow_name = ((self.written.get("actuators2") or ["x/x/x/none"])[0]).split("/")[-1].lower()
        if attribute == "Image32":                     # the cut of the point last measured: counts = 10 + its index
            index = (current if running else max(0, done - 1)) or 0
            value = [[10.0 + index] * 20 for _ in range(10)]
        elif attribute in self.written:
            value = self.written[attribute]
        elif attribute.lower() == fast_name and points:     # where the motors are now (settled during a cut)
            value = points[current][0]
        elif attribute.lower() == slow_name and points:
            value = points[current][1]
        else:
            value = values.get(attribute, 0)
        return {"value": value, "quality": "VALID", "unit": "", "format": "%s", "label": attribute,
                "writable": True}


def base_config(mode, fake=None, tmp=None):
    with open(os.path.join(ROOT, "config", "acquisition.json"), encoding="utf-8") as fh:
        config = json.load(fh)
    config["acquisition_mode"] = mode
    config["energy_dependent_scans"] = {"available": True}     # the engine as once calibrated (greyed until then)
    if fake is not None:
        config["direct"]["ports"] = {"command": fake.ports[0], "data": fake.ports[1], "live": fake.ports[2]}
        config.pop("detector_home", None)               # the fake GenAcqTE.vi keeps its own small detector
    if tmp is not None:
        config["local_storage"]["folder"] = os.path.join(tmp, "local_data")
        config["a1soft"]["folder"] = os.path.join(tmp, "A1Soft")
    config["analyser"].update(write_settle_s=0.0, mode_switch_settle_s=0.0, poll_s=0.02, live_image_period_s=0.05,
                              start_grace_s=0.5)
    return modes.apply_mode(config)


def make_gateway(config, routes, read_only=False):
    backend = RoutingBackend(BeamlineSim(), routes)
    return gateway_module.Gateway(backend, read_only=read_only, allow_unlock=True, log_read_errors=False)


def wait_scan(manager, timeout=30):
    end = time.time() + timeout
    while manager.is_busy() and time.time() < end:
        time.sleep(0.05)
    return manager.status()


MAP_PARAMS = {"regions": [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050",
                           "fix_energy": 95.0, "step_time_ms": 10, "n_scans": 3, "position": "All",
                           "deflx_from": -1.0, "deflx_to": 1.0, "deflx_step": 1.0}],
              "positions": [{"enabled": True}]}


def main():
    tmp = tempfile.mkdtemp(prefix="antares_modes_test_")
    os.makedirs(os.path.join(tmp, "logs"))
    gateway_module.ROOT = tmp
    engine.RESULTS = os.path.join(tmp, "scan_results")
    engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
    try:
        run(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = CHECKS.count(False)
    print("\n%d checks, %d failed" % (len(CHECKS), failed))
    return 1 if failed else 0


def run(tmp):
    # ---- protocol pieces ------------------------------------------------------
    words = [0xF0F0, 1, 5, 60, 40, 60 * 40 * 4, 2, 2, 16]
    layout = mbs_tcp.find_header(words + [0, 0, 0])
    check("header: testClient.py layout found (36 bytes, w/h/l at word 3)", layout and layout["size"] == 36
          and layout["first"] == 3, layout)
    layout = mbs_tcp.find_header([0xF0F0, 7, 1, 0, 3, 60, 40, 9600, 2, 2, 16, 99, 98])
    check("header: GenAcqTE.vi layout found (44 bytes, msg id after the marker)", layout and layout["size"] == 44
          and layout["before"] == [7, 1, 0, 3], layout)
    check("header: no marker -> None", mbs_tcp.find_header([1, 2, 3, 4]) is None)
    check("replies: dict / list of pairs / parallel lists understood",
          mbs_tcp.parse_values({"values": {"frames": "10"}}) == {"frames": 10}
          and mbs_tcp.parse_values({"values": [["state", "1"]]}) == {"state": 1}
          and mbs_tcp.parse_values({"ParameterArr": ["a", "b"], "ValueArr": ["1.5", "x"]}) == {"a": 1.5, "b": "x"})
    check("replies: ERROR is an error, OK is not", mbs_tcp.reply_error({"response": "ERROR", "error": "5010"})
          and mbs_tcp.reply_error({"response": "OK"}) is None)

    # ---- mode switch ------------------------------------------------------------
    tango = base_config("tango", tmp=tmp)
    direct = base_config("direct", tmp=tmp)
    check("mode tango: analyser = Tango device i12-m-cx1/ex/mbs, storage server",
          tango["analyser"]["device"] == "i12-m-cx1/ex/mbs" and tango["_mode"]["storage"] == "server"
          and tango["analyser"]["type"] == "tango_mbs")
    check("mode direct: analyser = pseudo device, monitor DeflX follows, storage local",
          direct["analyser"]["device"] == "direct/mbs/genacqte" and direct["monitors"]["deflx"]["device"] ==
          "direct/mbs/genacqte" and direct["_mode"]["storage"] == "local" and "recording" not in direct)
    bad = base_config("tango", tmp=tmp)
    bad["acquisition_mode"] = "labview"
    try:
        modes.apply_mode(bad)
        check("unknown mode refused", False)
    except ValueError:
        check("unknown mode refused", True)
    hw = os.path.join(tmp, "A1Soft", "CALIB#28", "INSTR")
    os.makedirs(hw)
    os.makedirs(os.path.join(tmp, "A1Soft", "GeneralUse"))
    with open(os.path.join(tmp, "A1Soft", "GeneralUse", "CalibFolder.txt"), "w") as fh:
        fh.write("*CalibFolder\tCALIB#28\n")
    with open(os.path.join(hw, "HardwareDefinitions.txt"), "w") as fh:
        fh.write("*MainDet\tToshiba\n*TangoInstance\tI12-M\n")
    a1 = modes.a1soft_interface(direct)
    check("A1Soft check: *TangoInstance I12-M = Tango interface, does not match the direct mode",
          a1["interface"] == "TANGO" and a1["matches_mode"] is False, a1)
    check("A1Soft check: matches the tango mode", modes.a1soft_interface(tango)["matches_mode"] is True)
    from ui.acquisition import mode_banner_text
    text, warning = mode_banner_text(modes.describe(direct))
    check("window banner: direct mode, data folder named, red warning on the A1Soft mismatch",
          "DIRECT" in text and "local_data" in text and warning, text)
    text, warning = mode_banner_text(modes.describe(tango))
    check("window banner: tango mode, no warning", "TANGO" in text and not warning, text)

    # ---- direct: client, pseudo device, read-only ------------------------------------
    for header in ("genacqte", "testclient"):
        fake = FakeGenAcq(header=header)
        cfg = base_config("direct", fake, tmp)
        client = mbs_tcp.MbsTcpClient(cfg["direct"])
        values = client.get("*")
        image, head = client.get_image()
        check("client (%s header): GET * and GET_IMAGE -> %s image" % (header, image.shape),
              values["frames"] == 10 and image.shape == (40, 60) and int(image[0, 1]) == 11, head)
        client.close()
        fake.close()

    fake = FakeGenAcq()
    cfg = base_config("direct", fake, tmp)
    tcp = mbs_tcp.MbsTcpBackend(cfg["direct"])
    device = cfg["analyser"]["device"]
    gw = make_gateway(cfg, {device: tcp}, read_only=True)
    check("pseudo device: State read through the Gateway (STANDBY)", gw.read_state(device)[0] == "STANDBY")
    check("pseudo device: Tango names read (LensMode, Frames, LMList)",
          gw.read_attribute(device, "LensMode")["value"] == "L4Ang0d8" and gw.read_attribute(device, "Frames")[
              "value"] == 10 and gw.read_attribute(device, "LMList")["value"] == ["L4Ang0d8", "L4Ang1d6"])
    try:
        gw.write_attribute(device, "DeflX", 2.0)
        check("read-only: write to the analyser refused by the Gateway", False)
    except ReadOnlyError:
        check("read-only: write to the analyser refused by the Gateway", ("deflX", "2.0") not in fake.sets)
    try:
        tcp.write_attribute(device, "DeflX", 2.0)
        check("read-only: second lock of the TCP backend refuses too", False)
    except ReadOnlyError:
        check("read-only: second lock of the TCP backend refuses too", not fake.sets)
    gw.set_read_only(False)
    gw.write_attribute(device, "DeflX", 2.0)
    check("unlocked: DeflX written as deflX = '2.0'", fake.sets[-1] == ("deflX", "2.0"), fake.sets)
    try:
        gw.write_attribute(device, "ActScans", 1)
        check("read-only parameter refused", False)
    except Exception:
        check("read-only parameter refused", True)

    # ---- direct: a whole Map/Cut, data on this PC ------------------------------------
    for fmt in ("npy", "hdf5"):
        cfg = base_config("direct", fake, tmp)
        cfg["local_storage"]["format"] = fmt
        tcp = mbs_tcp.MbsTcpBackend(cfg["direct"])
        gw = make_gateway(cfg, {cfg["analyser"]["device"]: tcp})
        manager = engine.ScanManager(gw, cfg)
        fake.actions.clear()
        manager.start("map_cut", MAP_PARAMS)
        status = wait_scan(manager)
        folder = status.get("data_folder")
        check("direct %s: Map/Cut finished, 3 points" % fmt, status["state"] == "finished" and len(manager.points) == 3,
              status["message"])
        check("direct %s: analyser driven over TCP (3 x START, GET_IMAGE)" % fmt,
              fake.actions.count("START") == 3 and "GET_IMAGE" in fake.actions, fake.actions)
        check("direct %s: only the changed setting is sent (deflX; the mode, lens, energy, frames the fake already had are not)" % fmt,
              {"deflX"} <= set(k for k, _ in fake.sets)
              and not ({"acqMode", "lensMode", "centreKe", "frames", "numScans"} & set(k for k, _ in fake.sets)))
        ok = folder and os.path.isdir(folder)
        meta = json.load(open(os.path.join(folder, "scan.json"))) if ok else {}
        lines = [json.loads(l) for l in open(os.path.join(folder, "points.jsonl"))] if ok else []
        check("direct %s: data folder on this PC with scan.json (finished) and 3 points" % fmt,
              ok and meta.get("state") == "finished" and len(lines) == 3 and meta.get("regions"), (folder, meta))
        if fmt == "npy":
            cut = np.load(os.path.join(folder, lines[1]["file"])) if lines else None
            check("direct npy: full cut kept exact (int32, 40 x 60, DeflX visible in the counts)",
                  cut is not None and cut.dtype == np.int32 and cut.shape == (40, 60) and int(cut[0, 0]) == 40,
                  None if cut is None else (cut.dtype, cut.shape, cut[0, 0]))
        else:
            import h5py
            with h5py.File(os.path.join(folder, "scan.h5"), "r") as h5:
                names = sorted(h5["entry/cuts"])
                first = h5["entry/cuts/" + names[0]]
                check("direct hdf5: scan.h5 with 3 cuts, axes as attributes, scan_json",
                      len(names) == 3 and first.shape == (40, 60) and "energies" in first.attrs
                      and json.loads(h5["entry"].attrs["scan_json"])["state"] == "finished", names)
        result = json.load(open(status["result_file"]))
        check("direct %s: result file names the mode and the data folder" % fmt,
              result.get("mode") == "direct" and result.get("data_folder") == folder)

    # SPEM (raster) in the direct mode: the motors stay (simulated) Tango devices
    cfg = base_config("direct", fake, tmp)
    gw = make_gateway(cfg, {cfg["analyser"]["device"]: mbs_tcp.MbsTcpBackend(cfg["direct"])})
    manager = engine.ScanManager(gw, cfg)
    manager.start("spem", {"mode": "fine", "x_from": 140, "x_to": 150, "x_step": 10, "y_from": 140, "y_to": 150,
                           "y_step": 10, "dwell_s": 0.02, "fix_energy": 95.0, "n_scans": 2})
    status = wait_scan(manager)
    check("direct: SPEM 2 x 2 raster finished, 4 cuts saved", status["state"] == "finished" and len(os.listdir(
        status["data_folder"])) == 2 + 4, status["message"])
    records = [json.loads(l) for l in open(os.path.join(engine.LIVE_DIR, "live.jsonl"))]
    timing = [r["line"] for r in records if r.get("type") == "log" and "time per point" in r.get("line", "")]
    check("SPEM: the scan log says where the time of a point goes (moves, the analyser against the time set, the "
          "image read and its size, saving)",
          timing and "mean of 4" in timing[-1] and "moves" in timing[-1] and "analyser" in timing[-1]
          and "(set " in timing[-1] and "image read" in timing[-1] and "(40 x 60)" in timing[-1]
          and "saving" in timing[-1], timing)
    check("SPEM: no full-size image per point (2026-12-03: the viewer shows the binned cut; 4 cuts, no frame)",
          not [r for r in records if r.get("type") == "frame"]
          and len([r for r in records if r.get("type") == "point" and r.get("cut")]) == 4,
          [r.get("type") for r in records][:20])
    check("analyser: the image is converted once, its integer counts kept (lists from Tango -> one int array)",
          getattr(analyser_module.as_counts([[1, 2], [3, 4]]), "dtype", None) is not None
          and analyser_module.as_counts([[1, 2], [3, 4]]).dtype.kind == "i"
          and analyser_module.as_counts(None) is None and analyser_module.as_counts([["a"]]) == [["a"]])

    # STOP during an acquisition: STOP sent to GenAcqTE.vi
    cfg = base_config("direct", fake, tmp)
    gw = make_gateway(cfg, {cfg["analyser"]["device"]: mbs_tcp.MbsTcpBackend(cfg["direct"])})
    manager = engine.ScanManager(gw, cfg)
    slow = json.loads(json.dumps(MAP_PARAMS))
    slow["regions"][0].update(step_time_ms=200, n_scans=10)
    fake.actions.clear()
    manager.start("map_cut", slow)
    time.sleep(0.6)
    manager.stop()
    status = wait_scan(manager)
    check("direct: STOP of the scan sends STOP to GenAcqTE.vi; folder closed as stopped",
          status["state"] == "stopped" and "STOP" in fake.actions and json.load(open(os.path.join(
              status["data_folder"], "scan.json")))["state"] == "stopped", (status["state"], fake.actions))
    fake.close()

    # server missing: clean failure, no crash
    cfg = base_config("direct", None, tmp)
    cfg["direct"]["ports"] = {"command": 1, "data": 2, "live": 3}
    cfg["direct"]["timeout_s"] = 0.5
    gw = make_gateway(cfg, {cfg["analyser"]["device"]: mbs_tcp.MbsTcpBackend(cfg["direct"])})
    check("no TCP server: State UNKNOWN (panels show it), nothing raised",
          gw.read_state(cfg["analyser"]["device"])[0] == "UNKNOWN")
    manager = engine.ScanManager(gw, cfg)
    manager.start("map_cut", MAP_PARAMS)
    status = wait_scan(manager)
    check("no TCP server: scan fails with a clear message", status["state"] == "failed" and (
        "TCP" in status["message"] or "GenAcqTE" in status["message"]), status["message"])

    # ---- tango mode: this program steps every scan; nothing goes to the SOLEIL data recorder (2026-12-01) ------
    fake = FakeGenAcq()
    cfg = base_config("tango", fake, tmp)
    check("config: Map/Cut points made by this program (owner 2026-12-01: independent of COOX); no 'recording'",
          cfg["scanserver"]["scans"]["map_cut"]["points_by"] == "python"
          and modes.describe(cfg)["points_by"] == "python" and "recording" not in cfg)
    direct_cfg = base_config("direct", fake, tmp)
    from acquisition import scanserver as scanserver_module
    scan_cfg = base_config("tango", fake, tmp)
    scan_cfg["scanserver"]["scans"]["map_cut"]["points_by"] = "scanserver"
    check("ScanServer never used in the direct mode (the MBS is not a Tango timebase there); only when chosen",
          not scanserver_module.uses_scanserver(direct_cfg, "map_cut")
          and not scanserver_module.uses_scanserver(cfg, "map_cut")
          and scanserver_module.uses_scanserver(scan_cfg, "map_cut"))
    spy = Spy()
    gw = make_gateway(cfg, {"i12-m-cx1/ex/mbs": mbs_tcp.MbsTcpBackend(cfg["direct"]),
                            cfg["soleil_recorder"]["device"]: spy})
    manager = engine.ScanManager(gw, cfg)
    manager.start("map_cut", MAP_PARAMS)
    status = wait_scan(manager)
    check("tango: a Map/Cut stepped by this program sends NOTHING to the RecordingManager",
          status["state"] == "finished" and len(manager.points) == 3 and spy.calls == [], (status["message"],
                                                                                         spy.calls))
    check("tango: nothing saved locally", status.get("data_folder") is None)
    fake.close()

    # ---- tango mode: the ScanServer variant (dry run lists the configuration it writes) ---------------
    cfg = base_config("tango", None, tmp)
    cfg["scanserver"]["scans"]["map_cut"]["points_by"] = "scanserver"
    gw = make_gateway(cfg, {})
    manager = engine.ScanManager(gw, cfg)
    manager.start("map_cut", MAP_PARAMS, dry_run=True)
    status = wait_scan(manager)
    log = "\n".join(manager.status()["log"])
    check("scanserver dry run: actuators / sensors / timebases / trajectories / Start listed, 3 points counted",
          status["state"] == "finished" and "actuators = ['i12-m-cx1/ex/mbs/deflx']" in log and "trajectories" in log
          and "timebases" in log and "Start, 3 points" in log and len(manager.points) == 3, log[-1500:])
    check("scanserver dry run: no RecordingManager command at all", "RecordDefaultList" not in log
          and "StartRecording" not in log, log[-600:])
    check("scanserver dry run: integrationTimes 1.0 per point, as COOX", "Start, 3 points of 1 s" in log, log[-600:])

    # a real run against a ScanServer that behaves as seen on the beamline (2026-11-24)
    scan_fake = FakeScanServer(cut_s=0.4, gap_s=0.25)
    cfg = base_config("tango", None, tmp)
    cfg["scanserver"]["scans"]["map_cut"]["points_by"] = "scanserver"
    gw = make_gateway(cfg, {"i12-m-c00/ex/scan.1": scan_fake, "i12-m-cx1/ex/mbs": scan_fake})
    manager = engine.ScanManager(gw, cfg)
    manager.start("map_cut", MAP_PARAMS)
    status = wait_scan(manager)
    totals = [p.get("total") for p in manager.points]
    check("scanserver run: 3 points, each with the cut of ITS DeflX (image read after the cut ended)",
          status["state"] == "finished" and [p["x"] for p in manager.points] == [-1.0, 0.0, 1.0]
          and totals == sorted(set(totals)) and len(set(totals)) == 3, (status["message"], totals))
    check("scanserver run: configuration written as COOX (actuator, timebase, trajectory, integration 1.0)",
          scan_fake.written.get("actuators") == ["i12-m-cx1/ex/mbs/deflx"]
          and scan_fake.written.get("trajectories") == [[-1.0, 0.0, 1.0]]
          and scan_fake.written.get("integrationTimes") == [1.0, 1.0, 1.0], scan_fake.written)
    check("scanserver run: recordData written False (the SOLEIL data recorder is not used; not left True by COOX)",
          scan_fake.written.get("recordData") is False, scan_fake.written.get("recordData"))

    # simulation: the ScanServer is not simulated -> the Map is stepped by this program, and the log says so
    sim_cfg = base_config("tango", None, tmp)
    sim_gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                    log_read_errors=False)
    manager = engine.ScanManager(sim_gw, sim_cfg)
    manager.start("map_cut", MAP_PARAMS)
    status = wait_scan(manager)
    check("simulation: Map/Cut stepped by this program, 3 points",
          status["state"] == "finished" and len(manager.points) == 3, status["message"])

    # ---- API / MCP ------------------------------------------------------------------------------
    from api.service import Service
    from ui import app as app_module
    data = app_module._load_data()
    service = Service(gw, data, {"agent_control_enabled": False}, scans=manager)
    mode = service.acquisition_mode()
    check("API: acquisition_mode() describes the mode", mode["mode"] == "tango" and mode["points_by"] == "python",
          mode)
    check("API: status names the acquisition mode", service.status()["acquisition_mode"] == "tango")
    from mcp_server import server as mcp
    check("MCP: tool get_acquisition_mode, read only", any(t["name"] == "get_acquisition_mode" for t in mcp.TOOLS)
          and "get_acquisition_mode" not in mcp.ACTING and mcp.call_tool(service, "get_acquisition_mode", {})[
              "mode"] == "tango")
    analyser_page_checks(tmp)
    snapshot_checks(tmp)
    livedata_checks()
    write_only_changes_checks()
    swept_warmup_checks()
    dry_run_checks(tmp)
    preflight_checks(tmp)
    nexus_checks(tmp)
    data_format_checks(tmp)


def nexus_checks(tmp):
    """acquisition/nexus_file.py: one .nxs per scan in the ANTARES (COOX) layout of ARPES viewer's loader, written
    point by point; a stopped scan keeps its points; a scan cut without closing (crash) leaves a readable file; the
    session record of the server tests. (That ARPES viewer opens them: tests/test_srv12.py of ANTARES-srv.)"""
    import h5py
    from acquisition import nexus_file
    cfg = base_config("tango", None, tmp)
    folder = os.path.join(tmp, "test_data")
    session = os.path.join(tmp, "session.log")
    os.environ["ANTARES_NEXUS_DIR"], os.environ["ANTARES_SCAN_SESSION"] = folder, session
    try:
        gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                    log_read_errors=False)
        manager = engine.ScanManager(gw, cfg)
        manager.start("map_cut", MAP_PARAMS)
        status = wait_scan(manager, 60)
        files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        ok = None
        if files:
            with h5py.File(os.path.join(folder, files[-1]), "r") as fh:
                sd = fh["MapCut_0001/scan_data"]
                ok = (fh.attrs["state"], int(fh.attrs["points_done"]), sd["data_11"].shape[0], sd["data_11"].ndim,
                      list(sd["actuator_1_1"][()]), sd["actuator_1_1"].attrs["long_name"],
                      "lens_mode" in fh["MapCut_0001/ANTARES/MBSAcquisition_1"],
                      all("data_0%d" % k in sd for k in range(4, 10)))
        check("NeXus: one .nxs per scan, ANTARES layout of a Map (MapCut_0001/scan_data: actuator_1_1 = DeflX, "
              "data_04..09 scales, data_11 [point][angle][energy]), region settings, state finished",
              status["state"] == "finished" and len(files) == 1 and files[0].endswith("_map_cut.nxs")
              and ok == ("finished", 3, 3, 3, [-1.0, 0.0, 1.0], "i12-m-cx1/ex/mbs/deflx", True, True),
              (files, ok, status["message"]))
        state = None
        if files:
            with h5py.File(os.path.join(folder, files[-1]), "r") as fh:
                antares = fh["MapCut_0001/ANTARES"]
                mbs = antares["MBSAcquisition_1"]
                state = (sorted(k for k in antares["i12-m-cx1-ex-pi"]),
                         isinstance(antares["i12-m-cx1-ex-sample-mt_sz/position"][()], float),
                         "energy" in antares["i12-m-c04-op-mono1"],
                         "temperature" in antares.get("i12-m-cx1-ex-tc.2", {}),
                         "center_ke" in mbs, "position" in mbs, "edc" in fh["MapCut_0001"].get("pythoncontrol", {}))
        check("NeXus: the positions not scanned in every entry as COOX writes them (the piezo stage as "
              "i12-m-cx1-ex-pi/x, y, z; S-Z...), the photon energy, the sample temperature; center_ke with the "
              "region settings, not the form's 'position'; no EDCs beside a cut (they are data_11)",
              state == (["x", "y", "z"], True, True, True, True, False, False), state)
        items = nexus_file.snapshot_items(cfg)
        check("NeXus snapshot: every motor of motors.axes, the PI stage's X / Y / Z as x / y / z",
              ("PI X", "i12-m-cx1/ex/pi", "X", "i12-m-cx1-ex-pi", "x") in items
              and ("S-Z", "i12-m-cx1/ex/sample-mt_sz", "position", "i12-m-cx1-ex-sample-mt_sz", "position") in items
              and len([i for i in items if i[0]]) == len(cfg["motors"]["axes"]), items)
        manager.start("map_cut", MAP_PARAMS, dry_run=True)
        wait_scan(manager, 60)
        check("NeXus: no file for a dry run", len(os.listdir(folder)) == 1, os.listdir(folder))

        long_map = json.loads(json.dumps(MAP_PARAMS))
        long_map["regions"][0].update(deflx_from=-10.0, deflx_to=10.0, deflx_step=0.5, step_time_ms=100)
        manager.start("map_cut", long_map)
        end = time.time() + 30
        while len(manager.points) < 3 and time.time() < end:
            time.sleep(0.05)
        manager.stop()
        status = wait_scan(manager, 30)
        path = sorted(os.path.join(folder, f) for f in os.listdir(folder))[-1]
        with h5py.File(path, "r") as fh:
            stopped = (fh.attrs["state"], int(fh.attrs["points_done"]), fh["MapCut_0001/scan_data/data_11"].shape[0])
        check("NeXus: a scan stopped in the middle keeps the points measured (state stopped)",
              status["state"] == "stopped" and stopped[0] == "stopped" and stopped[1] == len(manager.points) >= 3
              and stopped[2] == stopped[1], (stopped, len(manager.points)))

        # SPEM with fewer slices saved: the file holds the combined cuts, their angle scale follows
        manager.start("spem", {"mode": "fine", "x_from": 140, "x_to": 150, "x_step": 10, "y_from": 140, "y_to": 150,
                               "y_step": 10, "step_time_ms": 20, "fix_energy": 95.0, "n_scans": 1,
                               "saved_slices": "10"})
        status = wait_scan(manager, 60)
        path = sorted(os.path.join(folder, f) for f in os.listdir(folder))[-1]
        with h5py.File(path, "r") as fh:
            g = fh[[k for k in fh if k.startswith("Spem") or "data_12" in fh[k].get("scan_data", {})][0]]
            sd = g["scan_data"]
            saved = (sd["data_12"].shape, float(sd["data_08"][0, 0]) if sd["data_08"].ndim == 2 else None)
        check("NeXus: a SPEM saving 10 slices holds cuts of 10 slices (the analyser measured them all)",
              status["state"] == "finished" and saved[0][:3] == (2, 2, 10), (status["message"], saved))
        # a crash: points written, the file never closed by the scan
        class Step(object):
            id, title = "map_cut", "Map/Cut Scan"
        writer = nexus_file.NexusFile(cfg)
        writer.begin(Step(), {"x_from": 1}, {"setup": "no_beam_no_optic"})
        writer.region(1, {"lens_mode": "L4Ang0d8"})
        for k in range(1, 3):
            writer.point(k, {"x": float(k), "region": 1, "total": 10.0 * k, "image": np.ones((4, 5), dtype=np.int32) * k,
                             "energies": [90.0, 0.5, 5], "angles": [-1.5, 1.0, 4]})
        writer.wait()                                   # written by the background writer
        lines = nexus_file.summary(writer.path)
        with h5py.File(writer.path, "r") as fh:
            sd = fh["MapCut_0001/scan_data"]
            crash = (fh.attrs["state"], sd["data_11"].shape, float(sd["data_11"][1].sum()),
                     [float(sd[n][0]) for n in ("data_04", "data_05", "data_06", "data_07", "data_08", "data_09")])
        check("NeXus: a scan cut without closing (crash) leaves a readable file with its points (state running); "
              "the scales from the analyser's [first, step, n]",
              crash == ("running", (2, 4, 5), 40.0, [90.0, 0.5, 92.0, -1.5, 1.0, 1.5])
              and "2 point(s)" in lines[0] and "setup no_beam_no_optic" in lines[0], (crash, lines))
        # an EDC scan (no cut kept): its EDCs are its only spectra; a position the scan sets replaces the one read
        class Motor(object):
            id, title = "motor_scan", "Motor scan"
        writer = nexus_file.NexusFile(cfg)
        writer.begin(Motor(), {}, {})
        writer.set_snapshot([("S-T", "i12-m-cx1-ex-sample-mt_st", "position", 0.0), (None, "hu60", "polarisation", "LH")])
        for k in range(1, 4):
            writer.point(k, {"x": 1.0 + k, "total": 5.0 * k, "spectrum": [1.0, 2.0 * k, 1.0], "axis": [90.0, 90.1, 90.2],
                             "positions": {"S-T": 1.0 + k}, "read": {"S-T": 1.01 + k}})
        writer.end("finished", "3 points")
        with h5py.File(writer.path, "r") as fh:
            g = fh["MotorScan_0001"]
            edc = (g["pythoncontrol/edc"].shape, list(g["pythoncontrol/edc_energy"][()]),
                   float(g["ANTARES/i12-m-cx1-ex-sample-mt_st/position"][()]),
                   g["ANTARES/hu60/polarisation"][()].decode())
        check("NeXus: an EDC scan keeps its EDCs (pythoncontrol/edc, edc_energy: ARPES viewer's <entry>#edc); the "
              "scanned S-T at the entry's first point (read back), the polarisation",
              edc == ((3, 3), [90.0, 90.1, 90.2], 2.01, "LH"), edc)
        # an EDC-based SPEM (two motors, no cut kept): the EDCs on the grid [x][y][energy] (ARPES viewer: a map
        # x, y, energy); the motors' read-backs are not sensors
        class Axis(object):
            def __init__(self, name, values):
                self.name, self._values = name, values

            def values(self, spec=None):
                return self._values

        class Plan(object):
            axes = [Axis("PIX", [1.0, 2.0]), Axis("PIY", [5.0, 6.0, 7.0])]
        writer = nexus_file.NexusFile(cfg)
        writer.begin(Motor(), {}, {})
        order = [(1, 2), (0, 0), (1, 0), (0, 2), (0, 1), (1, 1)]          # any order: placed by ix / iy
        for k, (ix, iy) in enumerate(order, start=1):
            writer.point(k, {"x": 1.0 + ix, "y": 5.0 + iy, "ix": ix, "iy": iy, "nx": 2, "ny": 3,
                             "total": 10.0 * ix + iy, "x_read": 1.001 + ix, "y_read": 5.001 + iy,
                             "spectrum": [float(ix), float(iy), 1.0], "axis": [90.0, 90.1, 90.2]}, Plan())
        writer.end("finished", "6 points")
        with h5py.File(writer.path, "r") as fh:
            g = fh["MotorScan_0001"]
            grid = g["pythoncontrol/edc"][()]
            sensors = sorted(str(g["scan_data"][k].attrs.get("long_name", "")) for k in g["scan_data"]
                             if k.startswith("data_"))
            spem = (grid.shape, all(grid[i, j, 0] == i and grid[i, j, 1] == j for i in range(2) for j in range(3)),
                    list(g["scan_data/actuator_1_1"][()]), list(g["scan_data/actuator_2_1"][()]), sensors)
        check("NeXus: an EDC-based SPEM keeps its EDCs on the grid [x][y][energy], each at its own ix / iy; the "
              "motors' read-backs are not written as sensors",
              spem == ((2, 3, 3), True, [5.0, 6.0, 7.0], [1.0, 2.0], ["total"]), spem)
        text = open(session, encoding="utf-8").read()
        check("session record (ANTARES_SCAN_SESSION): every line of the scans, dry runs marked",
              "FINISHED" in text and "STOPPED" in text and "[dry run]" in text and "NeXus file closed" in text,
              text[-300:])
        # without the data connection (development, simulation): the local folder, <YYYYmmdd_HHMMSS>_<scan>.nxs;
        # nothing of the SOLEIL data recorder (RecordingManager) is read or used
        os.environ.pop("ANTARES_NEXUS_DIR", None)
        os.environ["ANTARES_NEXUS_FALLBACK"] = os.path.join(tmp, "fallback")
        manager = engine.ScanManager(gw, cfg)
        manager.start("map_cut", MAP_PARAMS)
        wait_scan(manager, 60)
        local = sorted(n for n in os.listdir(os.environ["ANTARES_NEXUS_FALLBACK"]) if n.endswith(".nxs"))
        log_text = "\n".join(manager.status()["log"])
        check("no data connection: the NeXus file in the local folder (<YYYYmmdd_HHMMSS>_map_cut.nxs), nothing read "
              "from the RecordingManager", len(local) == 1 and re.match(r"^\d{8}_\d{6}_map_cut\.nxs$", local[0])
              and "no data connection" in log_text and "RecordingManager" not in log_text
              and manager.sync_thread is None, (local, log_text[-400:]))
        os.environ.pop("ANTARES_NEXUS_FALLBACK", None)
        cfg_off = dict(cfg, nexus_file={"enabled": True, "required": True})
        os.environ["ANTARES_NEXUS_DIR"] = os.path.join(tmp, "a_file")
        open(os.environ["ANTARES_NEXUS_DIR"], "w").close()      # a file where the folder should be
        manager = engine.ScanManager(gw, cfg_off)
        manager.start("map_cut", MAP_PARAMS)
        status = wait_scan(manager, 30)
        check("NeXus file impossible: the scan fails before any point, with the reason",
              status["state"] == "failed" and "NeXus file cannot be written" in status["message"]
              and not manager.points, status["message"])

        # the spatial lens mode L4MSpat5: the detector axis is the position along the slit (A1Soft lens table
        # 'Position(mm)'); A1Soft keeps DeflX at 0 there, so a DeflX map is warned before it starts
        from acquisition import livedata
        os.environ["ANTARES_NEXUS_DIR"] = os.path.join(tmp, "spatial")
        spat = json.loads(json.dumps(MAP_PARAMS))
        spat["regions"][0]["lens_mode"] = "L4MSpat5"
        manager = engine.ScanManager(gw, cfg)
        warnings = manager.beam_warnings([{"scan": "map_cut", "parameters": spat}])
        angle_warnings = manager.beam_warnings([{"scan": "map_cut", "parameters": MAP_PARAMS}])
        manager.start("map_cut", spat)
        status = wait_scan(manager, 60)
        files = sorted(os.listdir(os.environ["ANTARES_NEXUS_DIR"])) if os.path.isdir(os.environ["ANTARES_NEXUS_DIR"]) \
            else []
        axis = None
        if files:
            with h5py.File(os.path.join(os.environ["ANTARES_NEXUS_DIR"], files[-1]), "r") as fh:
                mbs = fh["MapCut_0001/ANTARES/MBSAcquisition_1"]
                axis = (mbs["slit_axis"][()].decode() if isinstance(mbs["slit_axis"][()], bytes)
                        else str(mbs["slit_axis"][()]), str(mbs["lens_mode"][()]))
        labels = {p.get("angle_label") for p in manager.points}
        log_text = "\n".join(status["log"])
        check("spatial lens mode L4MSpat5: the DeflX map is warned before it starts (not an angle map), the scan log "
              "says SPATIAL, the cuts are labelled 'Position along slit (mm)' (Data viewer) and the NeXus entry has "
              "slit_axis = that label",
              status["state"] == "finished" and len(warnings) == 1 and "DeflX" in warnings[0]
              and not [w for w in angle_warnings if "spatial" in w] and "SPATIAL" in log_text
              and labels == {"Position along slit (mm)"} and axis is not None
              and axis[0] == "Position along slit (mm)" and "L4MSpat5" in axis[1], (warnings, labels, axis,
                                                                                   status["message"]))
        # ---- Beamline scan (staff): any axes (beamline optics) x any detectors ------------------------------
        from acquisition import scans as scans_module
        os.environ["ANTARES_NEXUS_DIR"] = os.path.join(tmp, "beamline")
        manager = engine.ScanManager(gw, cfg)
        staff_axes = [k for k, v in cfg["motors"]["axes"].items() if v.get("staff")]
        bl = scans_module.BeamlineScan()
        offered = bl.axes_of(cfg)
        one = {"x_axis": "M3Z", "x_from": 0, "x_to": 2, "x_step": 1, "use_mcp": True, "dwell_s": 0.01,
               "attributes": "i12-m-cx1/ex/tc.2/temperature", "image_of": "Diode CX0"}
        start_m3z = float(gw.read_attribute("i12-m-c08/op/wolt-mt_tz.1", "position")["value"])
        manager.start("beamline_scan", one)
        status = wait_scan(manager, 60)
        last = manager.points[-1]
        back = float(gw.read_attribute("i12-m-c08/op/wolt-mt_tz.1", "position")["value"])
        files = sorted(os.listdir(os.environ["ANTARES_NEXUS_DIR"]))
        sensors = {}
        if files:
            with h5py.File(os.path.join(os.environ["ANTARES_NEXUS_DIR"], files[-1]), "r") as fh:
                sd = fh["BeamlineScan_0001/scan_data"]
                sensors = {str(sd[k].attrs.get("long_name")): sd[k].shape for k in sd}
                units = sd["actuator_1_1"].attrs.get("units")
        check("Beamline scan (staff): the beamline optics are axes (M1, slits, monochromator, Wolter, pinhole; no "
              "undulator), 1D on M3Z x MCP + both photodiodes + an attribute: one curve each (series), every "
              "detector a data_NN named by its Tango attribute, the actuator with its unit, back to the start",
              status["state"] == "finished" and {"M1 (A+B+C)", "V slit gap", "Grating Rx", "Mono energy", "M3Z",
                                                 "Wolter Rz", "Pinhole X"} <= set(staff_axes)
              and set(staff_axes) <= set(offered) and not [a for a in offered if "hu60" in a.lower()
                                                           or "undulator" in a.lower()]
              and set(last["series"]) == {"MCP (CX0)", "Diode C05", "Diode CX0", "i12-m-cx1/ex/tc.2/temperature"}
              and last["image_of"] == "Diode CX0"
              and {"i12-m-cx0/dt/vg.1-lima/image", "i12-m-c08/dt/dtc_diode.1/value", "i12-m-cx0/dt/dtc_diode.1/value",
                   "i12-m-cx1/ex/tc.2/temperature", "i12-m-c08/op/wolt-mt_tz.1/position"} <= set(sensors)
              and units == "UU" and abs(back - start_m3z) < 1e-6 and "back to the start" in status["message"],
              (status["message"], sorted(sensors), last.get("series")))
        two = {"x_axis": "Grating Rx", "x_from": 0, "x_to": 1, "x_step": 1, "y_axis": "M1 (A+B+C)", "y_from": 0,
               "y_to": 2, "y_step": 1, "dwell_s": 0.01, "image_of": "Diode C05", "at_end": "Stay at the end"}
        warnings = manager.beam_warnings([{"scan": "beamline_scan", "parameters": two}])
        manager.start("beamline_scan", two)
        status = wait_scan(manager, 60)
        grid = None
        files = sorted(os.listdir(os.environ["ANTARES_NEXUS_DIR"]))
        with h5py.File(os.path.join(os.environ["ANTARES_NEXUS_DIR"], files[-1]), "r") as fh:
            sd = fh["BeamlineScan_0001/scan_data"]
            grid = sorted((str(sd[k].attrs.get("long_name")), sd[k].shape) for k in sd if k.startswith("data_"))
        log_text = "\n".join(status["log"])
        check("Beamline scan 2D (Grating Rx x M1): each detector a [x][y] grid, 'moves the beamline optics' in the "
              "log, the axes stay at the end when asked",
              status["state"] == "finished" and grid == [("i12-m-c08/dt/dtc_diode.1/value", (2, 3)),
                                                         ("i12-m-cx0/dt/dtc_diode.1/value", (2, 3))]
              and "moves the beamline optics" in log_text and "back to the start" not in status["message"],
              (grid, status["message"]))
        refused = []
        for params in ({"x_axis": "M3Z", "x_from": 0, "x_to": 1, "x_step": 1, "diode_c05": False,
                        "diode_cx0": False},
                       {"x_axis": "M3Z", "x_from": 0, "x_to": 1, "x_step": 1, "image_of": "MCP (CX0)"},
                       {"x_axis": "M3Z", "x_from": 0, "x_to": 1, "x_step": 1, "attributes": "not/an attribute"}):
            try:
                bl.clean(params, cfg)
            except engine.ScanError as exc:
                refused.append(str(exc))
        try:
            scans_module.GoToPosition().clean({"moves": "M3Z=1"}, cfg)
            refused.append(None)
        except engine.ScanError as exc:
            refused.append(str(exc))
        check("Beamline scan: refused without a detector, with an image of a detector not ticked, with a bad "
              "attribute name; Go to position (scan list) refuses a staff axis",
              len(refused) == 4 and None not in refused and "staff axis" in refused[3], refused)
        check("slit axis label: from XScaleName when read, else from the lens mode",
              livedata.slit_axis_label("Y Angle(Degrees)") == "Angle (deg)"
              and livedata.slit_axis_label("Y Position(mm)") == "Position along slit (mm)"
              and livedata.slit_axis_label(None, "L4MSpat5") == "Position along slit (mm)"
              and livedata.slit_axis_label("", "L4Ang0d8") == "Angle (deg)")
    finally:
        os.environ.pop("ANTARES_NEXUS_DIR", None)
        os.environ.pop("ANTARES_NEXUS_FALLBACK", None)
        os.environ.pop("ANTARES_SCAN_SESSION", None)


def data_format_checks(tmp):
    """acquisition/data_format.py and the window Data format: the default is the config (nothing read at every
    point); a saved choice reads attributes at every point (scan_data/data_NN, long_name = the attribute) and changes
    the start snapshot; Default goes back."""
    import h5py
    from acquisition import data_format, nexus_file
    cfg = base_config("tango", None, tmp)
    folder = os.path.join(tmp, "test_data_format")
    os.environ["ANTARES_NEXUS_DIR"] = folder
    os.environ["ANTARES_DATA_FORMAT_FILE"] = os.path.join(tmp, "data_format.json")
    tc, ring = "i12-m-cx1/ex/tc.2/temperature", "ans/ca/machinestatus/current"
    try:
        check("Data format: by default the config's lists, nothing read at every point",
              data_format.is_default(cfg) and data_format.current(cfg)["per_point"] == []
              and [data_format.name_of(i) for i in data_format.current(cfg)["snapshot"]][1] == tc,
              data_format.current(cfg))
        check("Data format: a Tango attribute is domain/family/member/attribute",
              data_format.parse(" i12-m-cx1/ex/tc.2/temperature ") == ("i12-m-cx1/ex/tc.2", "temperature")
              and all(_raises(data_format.parse, bad) for bad in ("tc.2/temperature", "a/b/c/d/e", "")), "")
        data_format.save({"snapshot": [{"device": "i12-m-c04/op/mono1", "attribute": "energy"}],
                          "per_point": [{"device": "i12-m-cx1/ex/tc.2", "attribute": "temperature"},
                                        {"device": "ans/ca/machinestatus", "attribute": "current"},
                                        {"device": "i12-m-cx1/ex/nothing", "attribute": "here"}]})
        gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                    log_read_errors=False)
        manager = engine.ScanManager(gw, cfg)
        manager.start("map_cut", MAP_PARAMS)
        status = wait_scan(manager, 60)
        path = sorted(os.path.join(folder, f) for f in os.listdir(folder))[-1]
        with h5py.File(path, "r") as fh:
            sd, antares = fh["MapCut_0001/scan_data"], fh["MapCut_0001/ANTARES"]
            names = {str(sd[k].attrs.get("long_name", "")): k for k in sd if k.startswith("data_1") and k > "data_12"}
            got = (sorted(names), sd[names.get(tc, "data_11")].shape, bool(np.isfinite(sd[names[tc]][()]).all()),
                   "i12-m-cx1-ex-tc.2/temperature" in antares
                   and float(antares["i12-m-cx1-ex-tc.2/temperature"][()]) == float(sd[names[tc]][0]),
                   "i12-m-c04-op-mono1" in antares, json.loads(fh.attrs["data_format"])["per_point"][0]["attribute"],
                   json.loads(fh["MapCut_0001/pythoncontrol/record_json"][0])["recorded"].get(tc) is not None)
        log_text = "\n".join(manager.status()["log"])
        check("Data format saved: a Map reads tc.2, the ring current and any attribute typed at every point as "
              "data_13.. (one per point, long_name the attribute), in the point records too; the temperature (not in the start list) "
              "also once in the ANTARES group (its first value: ARPES viewer's Exp info); the choice in the file's attributes; the scan log says what is read",
              status["state"] == "finished" and got == (sorted([tc, ring, "i12-m-cx1/ex/nothing/here"]), (3,), True,
                                                        True, True, "temperature", True)
              and "read at every point (Data format)" in log_text, (got, status["message"]))
        manager.start("spem", {"mode": "fine", "x_from": 140, "x_to": 160, "x_step": 10, "y_from": 140, "y_to": 150,
                               "y_step": 10, "step_time_ms": 20, "fix_energy": 95.0, "n_scans": 1,
                               "saved_slices": "10"})
        status = wait_scan(manager, 60)
        path = sorted(os.path.join(folder, f) for f in os.listdir(folder))[-1]
        with h5py.File(path, "r") as fh:
            g = fh[[k for k in fh if "data_12" in fh[k].get("scan_data", {})][0]]
            sd = g["scan_data"]
            temp = [k for k in sd if str(sd[k].attrs.get("long_name", "")) == tc]
            spem = (sd["data_12"].shape[:2], sd[temp[0]].shape if temp else None,
                    bool(np.isfinite(sd[temp[0]][()]).all()) if temp else None)
        check("Data format: a SPEM has the temperature of every point on its grid [y][x], as data_12",
              status["state"] == "finished" and spem == ((2, 3), (2, 3), True), (spem, status["message"]))

        class Step(object):
            id, title = "photon_energy", "Photon energy"
        writer = nexus_file.NexusFile(cfg)
        writer.begin(Step(), {}, {})
        writer.point(1, {"x": 60.0, "image": np.ones((4, 5), dtype=np.int32), "recorded": {tc: 21.5}})
        writer.point(2, {"x": 61.0, "image": np.ones((4, 5), dtype=np.int32), "recorded": {tc: 22.5}})
        writer.end("finished", "")
        with h5py.File(writer.path, "r") as fh:
            phd = [float(fh[e]["ANTARES/i12-m-cx1-ex-tc.2/temperature"][()]) for e in sorted(fh)]

        class Motor(object):
            id, title = "motor_scan", "Motor scan"
        writer = nexus_file.NexusFile(cfg)
        writer.begin(Motor(), {}, {})
        for k in range(1, 4):
            writer.point(k, {"x": float(k), "total": 5.0 * k, "recorded": {tc: 20.0 + k, ring: "off"}})
        writer.end("finished", "")
        with h5py.File(writer.path, "r") as fh:
            sd = fh["MotorScan_0001/scan_data"]
            sensor = {str(sd[k].attrs["long_name"]): (k, [float(v) for v in sd[k][()]]) for k in sd if k.startswith("data_")}
        check("Data format: a photon-energy entry has the value of its point in its ANTARES group; a sensor scan "
              "after its sensors (data_02..), a text value as NaN",
              phd == [21.5, 22.5] and sensor["total"][0] == "data_01" and sensor[tc] == ("data_02", [21.0, 22.0, 23.0])
              and sensor[ring][0] == "data_03" and all(np.isnan(sensor[ring][1])), (phd, sensor))

        from PyQt5.QtWidgets import QApplication
        from ui.data_format_page import DataFormatPage
        app = QApplication.instance() or QApplication([])

        class Ctx(object):
            pass
        ctx = Ctx()
        ctx.scans, ctx.gateway = manager, gw
        page = DataFormatPage(ctx)
        shown = (page.tables["per_point"].rowCount(), page.tables["snapshot"].rowCount())
        page.read_now()
        value = page.tables["per_point"].item(0, 2).text()
        page.default()
        after = (page.tables["per_point"].rowCount(), page.tables["snapshot"].rowCount(), data_format.is_default(cfg),
                 os.path.exists(os.environ["ANTARES_DATA_FORMAT_FILE"]))
        page.pickers["per_point"].setCurrentIndex(0)    # the first suggestion: the sample temperature
        page.add("per_point")
        page.pickers["per_point"].setEditText("not/an/attribute")
        page.tables["per_point"].setRowCount(page.tables["per_point"].rowCount())
        saved = page.save() and data_format.current(cfg)["per_point"]
        page.default()
        from ui.data_format_page import TangoBrowser
        browser = TangoBrowser(page, gw, "per_point")
        top = [browser.tree.topLevelItem(i).text(0) for i in range(browser.tree.topLevelItemCount())]
        closed = all(browser.tree.topLevelItem(i).childCount() and not browser.tree.topLevelItem(i).isExpanded()
                     for i in range(browser.tree.topLevelItemCount()))
        browser.filter.setText("cx1/ex/tc.2")
        browser.fill()
        domain = browser.tree.topLevelItem(0)
        device = domain.child(0).child(0)
        before = device.child(0).text(0)
        device.setExpanded(True)
        attrs = [device.child(i).text(0) for i in range(device.childCount())]
        device.child(attrs.index("current")).setSelected(True)       # temperature: already in the default list
        browser.add("snapshot")
        browser_ok = (len(top) > 5 and "i12-m-cx1" in top and closed, domain.text(0), domain.child(0).text(0),
                      device.text(0), before.startswith("("), "temperature" in attrs and "current" in attrs,
                      page.tables["snapshot"].item(page.tables["snapshot"].rowCount() - 1, 1).text())
        check("Browse...: the Tango database as Jive, grouped domain / family / member, closed; a device's attributes "
              "read only when it is opened; Add puts the chosen one in a table",
              browser_ok == ((True, "i12-m-cx1", "ex", "tc.2", True, True, "i12-m-cx1/ex/tc.2/current")),
              browser_ok)
        page.default()
        before_coox = {k: page.tables[k].rowCount() for k in data_format.FIELDS}
        added = {k: page.add_coox(k) for k in data_format.FIELDS}
        names = {k: [page.tables[k].item(r, 1).text() for r in range(page.tables[k].rowCount())]
                 for k in data_format.FIELDS}
        again = page.add_coox("per_point")
        offered = {t for t, _d, _a in data_format.suggestions(cfg, with_library=False)}
        check("COOX's list (its RecordingManager list + TangoRecorder schemas, server test 2026-12-07): about 80 "
              "values at the start (undulators, machine, mono, slits, every motor and offset), with every frame hv, "
              "PI X / Y / Z, Phi, Theta; single values only, no repeat; offered in the list too",
              added["snapshot"] > 60 and added["snapshot"] + before_coox["snapshot"] == len(names["snapshot"])
              and "ans-c12/ei/m-hu60.1/gap" in names["snapshot"] and "i12-m-cx1/op/zp-mt_zx/offset" in names["snapshot"]
              and "i12-m-cx1/ex/mbs/PASSENERGY" not in names["snapshot"]
              and names["per_point"] == ["i12-m-c04/op/mono1/energy", "i12-m-cx1/ex/pi/Xmao", "i12-m-cx1/ex/pi/Ymao",
                                         "i12-m-cx1/ex/pi/Zmao", "i12-m-cx1/ex/sample-mt_srn/position",
                                         "i12-m-cx1/ex/sample-mt_srz/position"]
              and again == 0 and "COOX m-hu60.1 gap" in offered, (added, names["per_point"], again))
        page.default()
        app.processEvents()
        check("window Data format: shows the saved choice, Read now fills the values, Default removes the choice, "
              "a suggestion added and saved",
              shown == (3, 1) and value and "NOT READ" not in value and after == (0, 3, True, False)
              and [data_format.name_of(i) for i in saved] == [tc] and data_format.is_default(cfg),
              (shown, value, after, saved))
    finally:
        data_format.reset()
        os.environ.pop("ANTARES_NEXUS_DIR", None)
        os.environ.pop("ANTARES_DATA_FORMAT_FILE", None)


def _raises(function, *args):
    try:
        function(*args)
    except ValueError:
        return True
    return False


def _read_live(live_dir):
    records = []
    with open(os.path.join(live_dir, "live.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                records.append(json.loads(line))
    return records


def write_only_changes_checks():
    """The analyser settings: only those that differ from the analyser are written (the MBS program flashes at every write)."""
    class Gw(object):
        def __init__(self):
            self.values, self.writes = {}, []

        def read_attribute(self, device, name):
            if name not in self.values:
                raise KeyError(name)
            return {"value": self.values[name]}

        def write_attribute(self, device, name, value):
            self.writes.append(name)
            self.values[name] = value

        def read_state(self, device):
            return "STANDBY", ""

    cfg = {"device": "d", "attributes": {"acquisition": "Acq", "lens_mode": "Lens", "pass_energy": "PE",
                                         "center_ke": "CKE", "step_time": "Frames", "n_scans": "NoScans",
                                         "first_x": "StartX", "last_x": "EndX", "first_y": "StartY", "last_y": "EndY",
                                         "slices": "NoSlices"},
           "write_settle_s": 0.0, "mode_switch_settle_s": 0.0, "acquisition_values": {"fixed": "Fixed"}}
    gw = Gw()
    an = analyser_module.TangoMbsAnalyser(gw, cfg)
    region = {"mode": "Fixed", "fix_energy": 94.95, "lens_mode": "L4", "pass_energy": "PE050", "step_time_ms": 20,
              "n_scans": 1}
    window = {"first_x": 252, "last_x": 1234, "first_y": 151, "last_y": 950, "slices": 800}
    an.configure(region, window)
    first = list(gw.writes)
    gw.writes[:] = []
    gw.values["CKE"] = 94.94999695                       # float32 read-back of the same setting
    an.configure(region, window)
    check("analyser settings: nothing readable yet -> all 11 written; the same again -> nothing written",
          len(first) == 11 and gw.writes == [], (first, gw.writes))
    gw.writes[:] = []
    an.configure(dict(region, pass_energy="PE100"), dict(window, first_y=100))
    check("analyser settings: only what changed is written (pass energy, StartY)",
          sorted(gw.writes) == ["PE", "StartY"], gw.writes)


def swept_warmup_checks():
    """The first Start after Fixed -> Swept can give no data: the settings are checked and it is started again, only then
    (2026-12-05); a first Start that gives data is the real one."""
    class Gw(object):
        def __init__(self, silent_first):
            self.values, self.starts, self.silent, self.running = {"Acq": "Fixed"}, 0, silent_first, False

        def read_attribute(self, device, name):
            if name == "Img":
                data = [[0, 0], [0, 0]] if self.silent and self.starts == 1 else [[1, 2], [3, 4]]
                return {"value": data}
            return {"value": self.values.get(name, [] if name.endswith("List") else 1.0)}

        def write_attribute(self, device, name, value):
            self.values[name] = value

        def read_state(self, device):
            running = self.running and not (self.silent and self.starts == 1)
            self.running = False
            return ("RUNNING" if running else "STANDBY"), ""

        def command(self, device, command):
            self.starts += 1
            self.running = True

    cfg = {"device": "d", "attributes": {"acquisition": "Acq", "image": "Img", "start_ke": "A", "end_ke": "B",
                                         "step_size": "C", "step_time": "F", "n_scans": "N", "center_ke": "K"},
           "write_settle_s": 0.0, "mode_switch_settle_s": 0.0, "start_grace_s": 0.0, "poll_s": 0.0,
           "start_command": "Start", "acquisition_values": {"fixed": "Fixed", "swept": "Swept"}}
    swept = {"mode": "Swept", "low_energy": 1.0, "high_energy": 2.0, "energy_step": 0.1, "step_time_ms": 10, "n_scans": 1}
    said = []
    for silent in (True, False):
        gw = Gw(silent)
        an = analyser_module.TangoMbsAnalyser(gw, cfg)
        an.configure(swept)
        an.acquire(context={"log": said.append})
        check("analyser Fixed -> Swept, first Start %s: %s" % ("without data" if silent else "with data",
              "checked and started again (2 Starts)" if silent else "no second Start (1 Start)"),
              gw.starts == (2 if silent else 1) and bool(said) == silent, (gw.starts, said))
        said[:] = []
        gw.starts = 99
        an.configure(swept)
        an.acquire()
        check("analyser: the Starts after the first one are never repeated", gw.starts == 100, gw.starts)


def livedata_checks():
    check("livedata.pid_alive: this process yes, a finished one no (and nothing is sent to it)",
          livedata_module().pid_alive(os.getpid()) and not livedata_module().pid_alive(999999))


def livedata_module():
    from acquisition import livedata
    return livedata


def dry_run_checks(tmp):
    """A dry run never replaces what the Data viewer shows; its actions go to scan_results/_dry_run/actions.txt."""
    cfg = base_config("tango", None, tmp)
    gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=True, allow_unlock=False,
                                log_read_errors=False)
    manager = engine.ScanManager(gw, cfg)
    live = os.path.join(engine.LIVE_DIR, "live.jsonl")
    os.makedirs(engine.LIVE_DIR, exist_ok=True)
    with open(live, "w", encoding="utf-8") as fh:      # what the viewer shows: the last real scan
        fh.write('{"type": "start", "scan": "map_cut", "title": "the last real scan"}\n')
    before = open(live, encoding="utf-8").read()
    manager.start("map_cut", MAP_PARAMS, dry_run=True)
    status = wait_scan(manager)
    after = open(live, encoding="utf-8").read() if os.path.exists(live) else ""
    actions = manager.dry_run_list()
    text = open(actions, encoding="utf-8").read() if actions else ""
    check("dry run: the viewer's live file is unchanged; every action listed in _dry_run/actions.txt",
          status["state"] == "finished" and before == after and "[dry run]" in text and "actions.txt" in
          status["message"], (status["message"], len(before), len(after), text[:200]))

    # a COOX scan runs on the beamline (ScanServer busy): a real scan of this program is refused, also by API
    busy = FakeScanServer(cut_s=5.0, gap_s=1.0)
    busy.written.update(actuators=["i12-m-cx1/ex/mbs/deflx"], trajectories=[[0.0, 1.0, 2.0]], runName="root.GS.FS.X")
    busy.started = time.time()
    gw = make_gateway(cfg, {"i12-m-c00/ex/scan.1": busy})
    manager = engine.ScanManager(gw, cfg)
    try:
        manager.start("photon_energy", {"hv_start": 100, "hv_end": 101, "hv_step": 1})
        refused = ""
    except engine.ScanError as exc:
        refused = str(exc)
    check("a COOX scan runs (ScanServer MOVING): a real scan of this program is refused; a dry run is allowed",
          "runs on the beamline" in refused and "root.GS.FS.X" in refused
          and manager.start("photon_energy", {"hv_start": 100, "hv_end": 101, "hv_step": 1}, dry_run=True), refused)
    wait_scan(manager)
    from api.service import Service
    from ui import app as app_module
    from mcp_server import server as mcp
    service = Service(gw, app_module._load_data(), {"agent_control_enabled": False}, scans=manager)
    beam = mcp.call_tool(service, "get_beamline_scan", {})
    actions = mcp.call_tool(service, "get_dry_run_actions", {"last": 5})
    check("API / MCP: get_beamline_scan (busy) and get_dry_run_actions, both read only",
          beam["busy"] and "follower" not in beam and len(actions["lines"]) == 5
          and actions["count"] > 5 and not {"get_beamline_scan", "get_dry_run_actions"} & mcp.ACTING,
          (beam, actions.get("count")))


def snapshot_checks(tmp):
    """Run_Beamline_Check.bat (tools/beamline_check.py) in simulation: one zip with the report and the
    snapshot of the readings; the simulation backend then serves those readings."""
    import zipfile
    from tools import beamline_check
    from tango_access import backend_sim
    out = os.path.join(tmp, "beamline_check")
    os.makedirs(out)
    beamline_check.OUT = out
    beamline_check.main(["--simulate", "--watch", "2", "--rate", "50"])
    zips = [n for n in os.listdir(out) if n.endswith(".zip") and "latest" not in n]
    names = zipfile.ZipFile(os.path.join(out, zips[0])).namelist() if zips else []
    check("beamline check: ONE zip with the report, its data and the snapshot",
          len(zips) == 1 and any(n.endswith(".log") for n in names) and any(n.endswith("_sim_snapshot.json")
                                                                          for n in names), names)
    report = open(os.path.join(out, "beamline_check_latest.log"), encoding="utf-8").read()
    check("beamline check: summary first, snapshot step, nothing sent",
          report.startswith("SUMMARY") and "snapshot of the real readings" in report
          and "nothing was written, no command sent" in report, report[:400])
    path = os.path.join(out, [n for n in os.listdir(out) if n.endswith("_sim_snapshot.json")][0])
    snap = json.load(open(path, encoding="utf-8"))
    check("snapshot: every device of the interface, with state and attributes",
          len(snap["devices"]) > 100 and all("state" in d or "error" in d for d in snap["devices"].values()),
          len(snap["devices"]))

    check("RecordingManager log lines understood (RecordDefaultList / RecordPostAcqList have no 'Handle action')",
          beamline_check.rm_action("2026-11-24T13:19:04 [INFO]  Recording devices associated with context default")
          == "RecordDefaultList" and beamline_check.rm_action("... associated with context post_acq") ==
          "RecordPostAcqList" and beamline_check.rm_action("[INFO]  Handle action NewFile") == "NewFile"
          and beamline_check.rm_action("Recording devices...") is None)
    fake_scan = FakeScanServer(cut_s=1.6, gap_s=1.0)
    fake_scan.written["trajectories"] = [[0.0, 1.0, 2.0]]
    fake_scan.started = time.time() - 1.5               # the first cut is running when the watch starts
    rm = Spy()
    gw = make_gateway(base_config("tango", None, tmp), {"i12-m-c00/ex/scan.1": fake_scan, "i12-m-cx1/ex/mbs":
                                                         fake_scan, "storage/management/recordingmanager.1": rm})
    rep = beamline_check.Report(os.path.join(out, "watch_test.log"))
    rep.section("watch")
    beamline_check.watch(rep, gw, "i12-m-cx1/ex/mbs", "i12-m-c00/ex/scan.1", "storage/management/recordingmanager.1",
                         8.5, [])
    body = "\n".join(rep.sections[-1][1])
    answers = "\n".join(rep.summary)
    check("watch: one line per cut (also the one begun before the watch), timing and T4 concluded",
          body.count("  cut ") >= 3 and "began before the watch" in body and "/ActScans" not in body
          and "timing: 2 cut(s)" in answers
          and "pointNumber = number of points done" in answers, (body[-600:], answers))

    # a hand-made snapshot: what the simulation then shows
    mine = {"taken": "2026-11-25 10:00:00", "devices": {
        "i12-m-c04/op/mono1": {"device": "i12-m-c04/op/mono1", "state": "STANDBY", "status": "real status",
                               "attributes": {"energy": {"name": "energy", "value": 401.25, "unit": "eV",
                                                         "format": "%8.3f", "writable": True},
                                              "temperature": {"name": "temperature", "value": 25.0, "unit": "degC",
                                                              "writable": False},
                                              "broken": {"name": "broken", "error": "DevFailed: timeout"}}},
        "i12-m-c01/vi/jpen.1": {"device": "i12-m-c01/vi/jpen.1", "state": "ON", "attributes": {
            "pressure": {"name": "pressure", "value": 2.0e-9, "unit": "mbar", "writable": False}}},
        "i12-m-cx1/ex/dataslicer.1": {"device": "i12-m-cx1/ex/dataslicer.1", "error": "not exported"},
        "i12-m-cx1/ex/mbs": {"device": "i12-m-cx1/ex/mbs", "state": "STANDBY", "attributes": {
            "width": {"name": "Width", "value": 15.9456362}}}}}
    path = os.path.join(tmp, "snap.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(mine, fh)
    os.environ["ANTARES_SIM_SNAPSHOT"] = "on"            # switched off for the rest of the tests
    sim = backend_sim.SimBackend(None, snapshot=path)
    energy =sim.read_attribute("i12-m-c04/op/mono1", "energy")
    temps = [sim.read_attribute("i12-m-c04/op/mono1", "temperature")["value"] for _ in range(3)]
    pressure = sim.read_attribute("i12-m-c01/vi/jpen.1", "pressure")["value"]
    check("simulation from the snapshot: set-point exact with unit and format, state and status real",
          energy["value"] == 401.25 and energy["unit"] == "eV" and energy["format"] == "%8.3f"
          and sim.read_state("i12-m-c04/op/mono1") == ("STANDBY", "[simulated: beamline reading of "
                                                       "2026-11-25 10:00:00] real status"), energy)
    check("simulation from the snapshot: measured values move only a little (temperature +-0.2 %, pressure +-3 %)",
          all(abs(t - 25.0) <= 0.05 for t in temps) and 1.93e-9 <= pressure <= 2.07e-9, (temps, pressure))
    from tango_access.units import clean_unit
    check("units: the broken unit of mono1/mirrorDeviationAngle ('ï¿½', beamline 2026-11-24) shown as °; "
          "good units unchanged", clean_unit("ï¿½", "mirrorDeviationAngle") == "°"
          and clean_unit("ï¿½", "current") == "?" and clean_unit("°C", "temperature") == "°C"
          and clean_unit("µm", "exitSlitAperture") == "µm")
    widths = {sim.read_attribute("i12-m-cx1/ex/mbs", "Width")["value"] for _ in range(3)}
    check("simulation from the snapshot: a read-only setting (analyser Width) stays exactly as read",
          widths == {15.9456362}, widths)
    failures = 0
    for call in (lambda: sim.read_attribute("i12-m-c04/op/mono1", "broken"),
                 lambda: sim.read_state("i12-m-cx1/ex/dataslicer.1")):
        try:
            call()
        except backend_sim.SimulatedFailure:
            failures += 1
    check("simulation from the snapshot: what did not answer on the beamline does not answer here", failures == 2)
    sim.write_attribute("i12-m-c04/op/mono1", "energy", 500.0)
    check("simulation from the snapshot: a written value replaces the real one",
          sim.read_attribute("i12-m-c04/op/mono1", "energy")["value"] == 500.0)
    other = sim.read_attribute("i12-m-c02/op/mir1-mt_rz.1", "position")["value"]
    check("simulation: a device not in the snapshot is still simulated as before", isinstance(other, float))
    os.environ["ANTARES_SIM_SNAPSHOT"] = "off"
    check("simulation: ANTARES_SIM_SNAPSHOT=off switches the snapshot off",
          backend_sim.SimBackend(None, snapshot=path)._snap == {})


def analyser_page_checks(tmp):
    """The Analyser page (ui/analyser_page.py) and its readout, against the fake GenAcqTE.vi (direct mode)."""
    from acquisition import analyser_readout
    fake = FakeGenAcq()
    cfg = base_config("direct", fake, tmp)
    device = cfg["analyser"]["device"]
    tcp = mbs_tcp.MbsTcpBackend(cfg["direct"])
    gw = make_gateway(cfg, {device: tcp}, read_only=True)
    readings = analyser_readout.read_all(gw, cfg, with_image=True)
    region = {r["attribute"]: r for r in readings["sections"]["region"]}
    detector = {r["attribute"]: r for r in readings["sections"]["detector"]}
    check("readout: every section of the front panel present",
          list(readings["sections"]) == ["acquisition", "region", "deflectors", "window", "detector", "scales",
                                         "lists"], list(readings["sections"]))
    check("readout: values as GenAcqTE.vi has them (Lens Mode, Frames, Center K.E.)",
          region["LensMode"]["value"] == "L4Ang0d8" and region["Frames"]["value"] == 10
          and region["CenterKE"]["value"] == 95.0, region["LensMode"])
    check("readout: an item missing on the analyser is reported with its error, the rest still read",
          "error" in detector["Discr"] and "TCP" in detector["Discr"]["error"] or "5001" in detector["Discr"]["error"],
          detector["Discr"])
    check("readout: image summary (40 slices x 60 energy steps, energy axis from EScaleMin)",
          readings["image"]["shape"] == [40, 60] and readings["image"]["energies"][0] == 94.0
          and len(readings["image"]["edc"]) == 60, readings["image"].get("error"))
    manager = engine.ScanManager(gw, cfg)
    from api.service import Service
    from ui import app as app_module
    service = Service(gw, app_module._load_data(), {"agent_control_enabled": False}, scans=manager)
    from mcp_server import server as mcp
    out = mcp.call_tool(service, "read_analyser", {"image": True})
    check("API / MCP: read_analyser (read only) gives the page's values and the image",
          "read_analyser" not in mcp.ACTING and out["image"]["shape"] == [40, 60]
          and service.analyser_readings()["sections"]["window"][0]["value"] == 252)

    # the window itself
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    from PyQt5.QtCore import QEvent
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from tango_access.poller import Poller
    from ui import analyser_page
    app = QApplication.instance() or QApplication([])
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    analyser_page.READINGS_DIR = os.path.join(tmp, "readings")

    def pump(seconds):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            time.sleep(0.01)
    poller = Poller(gw, 0.2, 4, 20, 1)
    ctx = SimpleNamespace(scans=manager, gateway=gw, poller=poller)
    page = analyser_page.AnalyserPage(ctx, None)
    page.resize(1500, 1000)
    page.show()
    pump(2.0)
    check("page: values shown in full as on the front panel (Lens Mode L4Ang0d8, Frames 10, Step Size 0.05)",
          page.fields["LensMode"].text() == "L4Ang0d8" and page.fields["Frames"].text() == "10"
          and page.fields["StepSize"].text() == "0.05",
          (page.fields["LensMode"].text(), page.fields["Frames"].text(), page.fields["StepSize"].text()))
    check("page: lists shown as text (LMList)", page.fields["LMList"].text() == "L4Ang0d8, L4Ang1d6",
          page.fields["LMList"].text())
    check("page: image E vs K shown (energy vertical: 60 rows, angle horizontal: 40 columns)",
          page.image.data is not None and page.image.data.shape == (60, 40)
          and page.image.y_axis[0] == 94.0 and page.image.x_axis[0] == -15.0,
          None if page.image.data is None else page.image.data.shape)
    page.show_edc(True)
    check("page: right side as the integrated EDC (60 energies, the image summed over its 40 angles)",
          page.right.currentIndex() == 1 and len(list(page.edc.curves.values())[0]) == 60
          and abs(list(page.edc.curves.values())[0][0][0] - 94.0) < 1e-9
          and abs(list(page.edc.curves.values())[0][0][1] - float(page.image.data[0].sum())) < 1e-6,
          list(page.edc.curves.values())[0][:2])
    page.show_edc(False)
    check("page: and back to the image", page.right.currentIndex() == 0)
    combos = [c for c in page.findChildren(analyser_page.ChoiceEntry) if c.field.attribute == "LensMode"]
    check("page: Lens Mode drop-down filled from LMList of the analyser",
          combos and [combos[0].combo.itemText(i) for i in range(combos[0].combo.count())] == ["L4Ang0d8", "L4Ang1d6"])
    pe = [c for c in page.findChildren(analyser_page.ChoiceEntry) if c.field.attribute == "PASSENERGY"]
    check("page: PASS ENERGY drop-down starts at the analyser's value (PE050, not the first item PE020)",
          pe and pe[0].combo.currentText() == "PE050", pe and pe[0].combo.currentText())
    base = page.save_readings()
    text = open(base + ".txt", encoding="utf-8").read() if base else ""
    check("page: Save readings writes .txt / .json / image .npy with what is shown",
          "Lens Mode" in text and "L4Ang0d8" in text and os.path.isfile(base + ".json")
          and os.path.isfile(base + "_image.npy"), text[:300])
    check("page: Go disabled in read-only mode", not any(e.button.isEnabled() for e in page.findChildren(SetEntry)))
    gw.set_read_only(False)
    page.scope.busy = lambda: True
    before = list(fake.sets)
    sent = page.scope.write(page, device, "DeflX", 1.5)
    check("page: nothing is written while a scan of this program runs", not sent and fake.sets == before)
    page.scope.busy = lambda: False
    sent = page.scope.write(page, device, "DeflX", 1.5)
    check("page: Go after confirmation writes deflX over TCP", sent and fake.sets[-1] == ("deflX", "1.5"),
          fake.sets[-3:])
    page.release()
    page.close()
    poller.stop()
    pump(0.2)
    check("page: closing it ends every reading", poller.counts()[0] == 0, poller.counts())
    fake.close()


REGION = [{"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0,
           "step_time_ms": 10, "n_scans": 1}]


def preflight_checks(tmp):
    """Motor scan, Rotation scan (the same sample point kept), the anti-collision check and the size limit of 2D
    scans, made before the start on the positions read now (acquisition/preflight.py)."""
    from acquisition import preflight
    from stage_model.calibration import CalibrationStore
    cfg = base_config("tango", None, tmp)
    gw = gateway_module.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True,
                                log_read_errors=False)
    manager = engine.ScanManager(gw, cfg)
    ref = CalibrationStore().latest("zone plate + OSA").optics      # the stage as in the ZP configuration
    axes = cfg["motors"]["axes"]
    for key, axis in preflight.STAGE_AXES:
        gw.write_attribute(axes[axis]["device"], axes[axis]["attribute"], float(getattr(ref.motors, key)))
    gw.write_attribute(axes["ZP S"]["device"], axes["ZP S"]["attribute"], float(ref.current_position))
    for name, value in (("NoSlices", 800), ("StartX", 1), ("EndX", 1000), ("NoSteps", 1000)):   # as on the beamline
        gw.write_attribute("i12-m-cx1/ex/mbs", name, value)

    def start(scan_id, params, dry=False):
        try:
            manager.start(scan_id, params, dry_run=dry)
            return wait_scan(manager, 120), ""
        except engine.ScanError as exc:
            return None, str(exc)

    status, refused = start("motor_scan", {"x_axis": "S-Rn", "x_from": 120, "x_to": 60, "x_step": 20,
                                           "regions": REGION})
    points = list(manager.points)
    now = preflight.read_positions(gw, cfg)
    stage = preflight.Stage("ZP", dict(now, **{"S-Rn": 120.0, "S-T": ref.motors.st, "S-N": ref.motors.sn,
                                               "S-Z": ref.motors.sz}))
    (u, v, w), place = stage.sample_point()
    kept = [stage.model.plate_to_lab(stage.motors({"S-Rn": p["x"], "S-T": p["S-T"], "S-N": p["S-N"], "S-Z": p["S-Z"]}),
                                     u, v, w) for p in points]
    check("Motor scan on S-Rn 120 -> 60: 4 angles, S-T / S-Z follow, the same sample point stays at the same lab place",
          status and status["state"] == "finished" and len(points) == 4
          and abs(points[-1]["S-T"] - points[0]["S-T"]) > 1.0
          and max(float(abs(k - place).max()) for k in kept) < 1e-6, (refused, [(p["x"], p["S-T"]) for p in points]))
    check("rotation: what was checked before the start is in the scan log (same point, anti-collision)",
          any("same sample point" in line for line in status["log"])
          and any("anti-collision" in line for line in status["log"]), status["log"][:4])
    status, refused = start("motor_scan", {"x_axis": "S-Rz", "x_from": 0, "x_to": 90, "x_step": 10,
                                           "regions": REGION}, dry=True)
    check("rotation S-Rz 0 -> 90 (zone plate): refused before the start, the body named, nothing moved (dry run too)",
          status is None and "ANTI-COLLISION" in refused and "OSA" in refused and "NOT started" in refused, refused)
    status, refused = start("motor_scan", {"x_axis": "S-N", "x_from": 0, "x_to": -8, "x_step": 4,
                                           "regions": REGION}, dry=True)
    check("motor scan S-N 0 -> -8: the extreme collides, refused", status is None and "ANTI-COLLISION" in refused,
          refused)
    status, refused = start("motor_scan", {"x_axis": "S-T", "x_from": 1.0, "x_to": 2.0, "x_step": 0.5,
                                           "regions": REGION + [dict(REGION[0], fix_energy=90.0)],
                                           "keep": "EDC"})
    points = list(manager.points)
    check("motor scan 1D (S-T, 2 regions, EDC): 6 points with their EDC, no cut kept",
          status and status["state"] == "finished" and len(points) == 6 and all("spectrum" in p for p in points)
          and not any("image" in p or "cut" in p for p in points), (refused, status and status["message"]))
    grid = {"x_axis": "PI X", "x_from": 0, "x_to": 300, "x_step": 10, "y_axis": "PI Y", "y_from": 0, "y_to": 300,
            "y_step": 10, "regions": REGION}
    status, refused = start("motor_scan", grid, dry=True)
    check("2D scan keeping the cuts: too large with 800 slices, the message asks to save 20 slices in the file",
          status is None and '"Slices saved in the file" = 20' in refused and "analyser unchanged" in refused
          and "NOT started" in refused, refused)
    check("2D size: the energy channels from the X window the scan sets (StartX 252..EndX 1234, the ENERGY "
          "direction: 983), not NoSteps (1000 here)", "x 983 energy channels" in refused, refused)
    status, refused = start("motor_scan", dict(grid, saved_slices="20"), dry=True)
    check("... with 20 slices saved it starts (dry run), the analyser's slices unchanged; with Total intensity no "
          "limit", status is not None and gw.read_attribute("i12-m-cx1/ex/mbs", "NoSlices")["value"] == 800
          and status["state"] == "finished" and start("motor_scan", dict(grid, keep="Total intensity"), dry=True)[0]
          is not None, refused)
    status, refused = start("motor_scan", {"x_axis": "DeflX", "x_from": -1, "x_to": 1, "x_step": 1,
                                           "regions": REGION, "keep": "Total intensity"})
    check("motor scan on DeflX (no motion): runs, no anti-collision needed", status and status["state"] == "finished"
          and len(manager.points) == 3, refused)
    status, refused = start("motor_scan", {"x_axis": "DeflX", "x_from": -1, "x_to": 1, "x_step": 1,
                                           "regions": REGION + [dict(REGION[0], fix_energy=90.0)],
                                           "keep": "Total intensity"}, dry=True)
    sent = [line for line in (status or {}).get("log", []) if "configure analyser" in line]
    check("a scan sets the whole detector once, before its first acquisition (energy: StartX 252, EndX 1234; "
          "angle: StartY 151, EndY 950, NoSlices 800)",
          status and len(sent) >= 2
          and "detector StartX 252, EndX 1234, StartY 151, EndY 950, NoSlices 800" in sent[0]
          and not any("detector" in line for line in sent[1:]), (refused, sent[:3]))
    status, refused = start("motor_scan", {"x_axis": "S-Rn", "x_from": 120, "x_to": 110, "x_step": 5, "y_axis": "S-T",
                                           "y_from": 1, "y_to": 2, "y_step": 1, "regions": REGION}, dry=True)
    check("keeping the sample point: the other axis of a 2D scan cannot be a stage translation",
          status is None and "cannot be S-T" in refused, refused)
    status, refused = start("motor_scan", {"x_axis": "S-Rn", "x_from": 120, "x_to": 100, "x_step": 10, "y_axis": "DeflX",
                                           "y_from": -1, "y_to": 1, "y_step": 1, "keep": "Total intensity",
                                           "regions": REGION})
    check("2D S-Rn x DeflX keeping the sample point: 9 points (raster), S-T / S-Z follow the angle",
          status and status["state"] == "finished" and len(manager.points) == 9, (refused, status and status["message"]))

    # the sample far from the beam (srv11 2026-11-30: S-N 62, ZP S -20): no sample point to keep
    for axis, value in (("S-N", 62.0), ("ZP S", -20.0)):
        gw.write_attribute(axes[axis]["device"], axes[axis]["attribute"], value)
    status, refused = start("motor_scan", {"x_axis": "S-Rn", "x_from": 120, "x_to": 140, "x_step": 5,
                                           "regions": REGION}, dry=True)
    check("keep the sample point while the optic focus is not on the plate: refused, with what to do",
          status is None and "NOT on the sample plate" in refused and "switch 'keep the same sample point' off"
          in refused, refused)
    for key, axis in preflight.STAGE_AXES:
        gw.write_attribute(axes[axis]["device"], axes[axis]["attribute"], float(getattr(ref.motors, key)))
    gw.write_attribute(axes["ZP S"]["device"], axes["ZP S"]["attribute"], float(ref.current_position))

    # VS.10 (CX0) before the analyser / MCP measure (not the photodiodes)
    shutter_device = manager.shutter_config()["device"]
    check("beam shutter VS.10: needed by the analyser scans and the MCP, not by the photodiode alignment",
          shutter_device == "i12-m-cx0/vi/vs.10" and manager.beam_needed(["map_cut"]) and manager.beam_needed(["spem"])
          and manager.beam_needed(["sigray_mcp"]) and manager.beam_needed(["motor_scan"])
          and not manager.beam_needed(["beamline_alignment"]) and not manager.beam_needed(["set_beam"])
          and manager.beam_needed(["set_beam", "photon_energy"]))
    upstream_state, states, sent = gw.read_state, {"now": "CLOSE"}, []
    gw.read_state = lambda d: ((states["now"], "valve") if d == shutter_device else upstream_state(d))
    upstream_command = gw.command
    gw.command = lambda d, c, a=None: ((sent.append((d, c)), states.update(now="OPEN")) if d == shutter_device
                                       else upstream_command(d, c, a))
    try:
        closed = manager.beam_shutter()
        status, refused = start("motor_scan", {"x_axis": "DeflX", "x_from": 0, "x_to": 0, "x_step": 1,
                                               "regions": REGION}, dry=True)
        noted = any("VS.10 (CX0) is CLOSE" in line for line in (status or {}).get("log", []))
        status, refused2 = start("beamline_alignment", {"m1a_from": 0, "m1a_to": 1, "n_steps": 1,
                                                        "integration_s": 0}, dry=True)
        not_noted = status is not None and not any("VS.10" in line for line in status["log"])
        opened = manager.open_beam_shutter()
    finally:
        gw.read_state, gw.command = upstream_state, upstream_command
    check("VS.10 closed: read (CLOSE), noted in the log of an analyser scan, not of the photodiode alignment; "
          "open_beam_shutter sends Open and waits until OPEN",
          closed["known"] and not closed["open"] and closed["state"] == "CLOSE" and noted and not_noted
          and sent == [(shutter_device, "Open")] and opened["open"], (closed, refused, refused2, sent))

    # the setups of the end station: beam without optic (ZP and capillary parked), test without beam and optic
    rz = {"x_axis": "S-Rz", "x_from": 0, "x_to": 90, "x_step": 10, "regions": REGION}
    try:
        manager.set_setup("beam_no_optic")
        status, refused = start("motor_scan", rz, dry=True)
        stage = preflight.Stage("None", preflight.read_positions(gw, cfg))
        check("setup beam_no_optic: no optic body (S-Rz 0 -> 90 no longer meets the OSA), no sample point kept, "
              "SETUP in the log, VS.10 still needed",
              status is not None and status["state"] == "finished" and not stage.geo.optics
              and any("SETUP: beam without focusing optic" in line for line in status["log"])
              and not any("same sample point" in line for line in status["log"])
              and manager.beam_needed(["map_cut"]), (refused, status and status["log"][:4]))
        manager.set_setup("no_beam_no_optic")
        status, refused = start("motor_scan", {"x_axis": "S-Rn", "x_from": 120, "x_to": 100, "x_step": 10,
                                               "regions": REGION})
        check("setup no_beam_no_optic (test): VS.10 not needed, the rotation runs without moving S-T / S-N / S-Z, "
              "the setup saved in the result",
              status is not None and status["state"] == "finished" and not manager.beam_needed(["map_cut", "sigray_mcp"])
              and len(manager.points) == 3 and not any("S-T" in p for p in manager.points)
              and any("TEST without beam" in line for line in status["log"])
              and json.load(open(status["result_file"], encoding="utf-8"))["setup"] == "no_beam_no_optic",
              (refused, status and status["log"][:4]))
        try:
            manager.set_setup("other")
            unknown = False
        except engine.ScanError:
            unknown = True
        check("an unknown setup is refused", unknown)
    finally:
        manager.set_setup("normal")

    # every scan window is the generic scan (acquisition/generic.py): it only fills a plan
    from acquisition import generic, scans as scans_module
    plans = {s.id: s.plan(s.clean(p, cfg), cfg, preflight.read_positions(gw, cfg)) for s, p in (
        (manager.scans["map_cut"], MAP_PARAMS), (manager.scans["photon_energy"], {"hv_start": 100, "hv_end": 101}),
        (manager.scans["spem"], {}), (manager.scans["focus"], {}),
        (manager.scans["beamline_alignment"], {"m1a_from": 0, "m1a_to": 1}), (manager.scans["sigray_mcp"], {}),
        (manager.scans["motor_scan"], {"x_axis": "S-T", "x_from": 1, "x_to": 2, "regions": REGION}))}
    check("every scan window gives a generic plan (one loop, one set of checks); no Rotation scan of its own",
          all(isinstance(p, generic.Plan) for p in plans.values()) and "rotation" not in manager.scans
          and not hasattr(scans_module, "RotationScan"), {k: type(v).__name__ for k, v in plans.items()})

    # SPEM / Focus: the whole detector set before the scan (config detector_home); the slices saved in the file
    # combined when a point is saved, the analyser left as it is
    home = {"first_x": 252, "last_x": 1234, "first_y": 151, "last_y": 950, "slices": 800}
    fewer = manager.scans["spem"].plan(manager.scans["spem"].clean({"saved_slices": "20"}, cfg), cfg, {})
    check("every analyser scan sets the whole detector first (151..950, 800 slices); the slices saved as asked "
          "(SPEM default 20, Motor scan All); a window the parameters name (API) instead",
          all(plans[k].detector == home for k in ("spem", "focus", "map_cut", "photon_energy", "motor_scan"))
          and plans["spem"].saved_slices == 20 and fewer.saved_slices == 20 and plans["motor_scan"].saved_slices is None and fewer.detector == home
          and manager.scans["map_cut"].detector({"slices": 20}, cfg) == dict(home, slices=20),
          {k: plans[k].detector for k in ("spem", "map_cut", "motor_scan")})
    import numpy as np
    cut = np.arange(800 * 3, dtype=float).reshape(800, 3)
    even, even_angles = generic.combine_slices(cut, [-18.6, 0.045, 800], 20)
    odd, odd_angles = generic.combine_slices(np.ones((800, 3)), [-18.6, 0.045, 800], 30)
    same, _ = generic.combine_slices(cut[:10], [0.0, 1.0, 10], 20)
    check("combine slices: 800 -> 20 summed in groups of 40 (counts kept), the angle at the centre of each group; "
          "800 -> 30 even (groups of 26 / 27 scaled to the mean); fewer slices than asked: unchanged",
          even.shape == (20, 3) and even.sum() == cut.sum() and abs(even_angles[0] - (-18.6 + 0.045 * 19.5)) < 1e-9
          and abs(even_angles[1] - 1.8) < 1e-9 and even_angles[2] == 20
          and odd.shape == (30, 3) and np.allclose(odd, 800 / 30.0) and same.shape == (10, 3),
          (even.shape, even_angles, odd.shape, float(odd.min()), float(odd.max())))
    try:
        manager.scans["spem"].plan(manager.scans["spem"].clean({"saved_slices": "0"}, cfg), cfg, {})
        refused = None
    except engine.ScanError as exc:
        refused = str(exc)
    check("Slices saved in the file: only the listed numbers", refused is not None and "Slices saved" in refused,
          refused)

    # SigRay vs MCP: PI X x PI Z, the MCP intensity (sum of the camera image or of a ROI), at 2 photon energies
    import numpy as np
    from acquisition.scans import SigRayMcpScan
    image = np.arange(12, dtype=float).reshape(3, 4)
    check("MCP intensity: the sum of the image, or of the ROI (x, y, w, h)",
          SigRayMcpScan.intensity(image, None) == 66.0 and SigRayMcpScan.intensity(image, (1, 1, 2, 2)) == 5 + 6 + 9 + 10
          and SigRayMcpScan.intensity(7.5, None) == 7.5 and SigRayMcpScan.intensity(None, None) is None)
    camera = cfg["mcp"]["camera"]
    writes = []
    upstream_write = gw.write_attribute
    gw.write_attribute = lambda d, a, v: (writes.append((d, a, v)) if d == camera else None) or upstream_write(d, a, v)
    try:
        status, refused = start("sigray_mcp", {"x_from": 110, "x_to": 112, "x_step": 1, "y_from": 50, "y_to": 60,
                                               "y_step": 10, "hv_from": 100, "hv_to": 125, "hv_step": 25,
                                               "exposure_first_ms": 25, "exposure_last_ms": 150, "roi": "0, 0, 4, 4"})
    finally:
        gw.write_attribute = upstream_write
    points = list(manager.points)
    check("SigRay vs MCP: 2 energies x 3 x 2 points, raster of the MCP intensity, exposure 25 -> 150 ms with hv",
          status and status["state"] == "finished" and len(points) == 12 and points[0]["x_label"] == "PI X"
          and points[0]["y_label"] == "PI Z" and {p["hv"] for p in points} == {100.0, 125.0}
          and [v for d, a, v in writes if a == cfg["mcp"]["exposure_attribute"]] == [25.0, 150.0]
          and all("mcp_intensity" in p for p in points), (refused, status and status["message"], writes))
    log = "\n".join(status["log"]) if status else ""
    commands = []
    upstream_command = gw.command
    gw.command = lambda d, c, a=None: (commands.append((d, c)) if d == camera else None) or upstream_command(d, c, a)
    try:
        status, refused = start("sigray_mcp", {"x_from": 110, "x_to": 110, "x_step": 1, "y_from": 50, "y_to": 50,
                                               "y_step": 1})
    finally:
        gw.command = upstream_command
    check("SigRay vs MCP: the camera started by the scan (not running) is stopped again at the end",
          status and status["state"] == "finished" and commands == [(camera, "Start"), (camera, "Stop")], commands)


if __name__ == "__main__":
    sys.exit(main())
