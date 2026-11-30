# -*- coding: utf-8 -*-
"""
Follow the scan that runs on the beamline NOW (started from COOX: Map, SPEM... made by the ScanServer
i12-m-c00/ex/scan.1, or single analyser acquisitions), READ ONLY, and hand it to the Data viewer through
its live file (scan_results/_live/, the same records as a scan of this program, acquisition/livedata.py).
Started by the Data viewer ("Follow the beamline scan") as the separate process tools/beamline_follow.py.

What is read (nothing is ever written to Tango, no command is sent):
  ScanServer   State, runName, actuators, actuators2, trajectories, trajectories2   (when a scan starts)
  analyser     State; Image32 about once a second while it acquires (the cut grows in the viewer), once at
               the end of every cut (a point); EScale / XScale for the axes
  actuators    their position when a cut STARTS (the motors are settled then; the ScanServer moves them
               between the cuts), e.g. i12-m-cx1/ex/mbs/deflx for a Map, PI X / PI Y for a SPEM image

How a scan is shown:
  one actuator (Map: DeflX)          view "map": x = the actuator; left = constant-energy map
  two dimensions (actuators2 set)    view "raster": x = actuators2 (slow, outer), y = actuators (fast,
                                     inner); the grid comes from the trajectories (assumption about which
                                     dimension is slow: test item T8, docs/ACQUISITION_MODES_CN.md)
  no ScanServer scan                 each analyser acquisition is a point, view "cut"
Seen on the beamline (2026-11-24): a point ends when the analyser goes RUNNING -> STANDBY; the next cut
starts 2 s later (actuatorsDelay).

The live folder is shared with the scans of the Data acquisition program: while such a scan runs (its
mark livedata.owner), the follower writes nothing and says so.
"""
import json
import os
import time

from . import livedata

BUSY = ("MOVING", "RUNNING")


def split_attribute(full):
    """'i12-m-cx1/ex/mbs/deflx' -> ('i12-m-cx1/ex/mbs', 'deflx')."""
    parts = str(full).strip().split("/")
    return "/".join(parts[:-1]), parts[-1]


def nearest(values, x):
    if not values or x is None:
        return None
    return min(range(len(values)), key=lambda i: abs(float(values[i]) - float(x)))


class BeamlineFollower(object):
    def __init__(self, gateway, config, live_dir=None, say=None, frame_period_s=1.0):
        from . import modes, scanserver
        self.gateway, self.config = gateway, config
        self.mbs = modes.spec_of(config, "tango")["analyser_device"]
        self.image_attr = (config.get("analyser", {}).get("attributes") or {}).get("image", "Image32")
        self.scan = scanserver.spec_of(config)["device"]
        self._live_dir = live_dir
        self.say = say or (lambda text: None)
        self.frame_period_s = float(frame_period_s)
        self.run = None                                 # the scan being shown: {"kind", "actuators", ...}
        self.mbs_state = self.scan_state = None
        self.cut_pos, self.last_frame, self.points = None, 0.0, 0
        self.here, self.here_done = None, False         # the scan point where the actuators stand
        self.paused, self.message = False, "waiting for a scan on the beamline"
        self._writer = None
        self.reads = 0

    @property
    def live_dir(self):
        if self._live_dir:
            return self._live_dir
        from . import engine
        return engine.LIVE_DIR

    # ---- reading (only) ---------------------------------------------------
    def _value(self, device, attribute):
        self.reads += 1
        try:
            return self.gateway.read_attribute(device, attribute)["value"]
        except Exception:
            return None

    def _state(self, device):
        self.reads += 1
        try:
            return self.gateway.read_state(device)[0]
        except Exception:
            return "NO ANSWER"

    def _list(self, device, attribute):
        value = self._value(device, attribute)
        if hasattr(value, "tolist"):
            value = value.tolist()
        if isinstance(value, (list, tuple)):
            return list(value)
        if isinstance(value, str):
            return [value] if value.strip() else []
        return []                                       # None, a number: nothing usable

    # ---- the live file ------------------------------------------------------
    def _write(self, kind, record, new=False):
        from .engine import LiveFile
        if self._writer is None or new:
            if self._writer is not None:
                self._writer.close()
            self._writer = LiveFile(os.path.join(self.live_dir, "live.jsonl"))
        self._writer.write(kind, record, new=new)

    def _log(self, text):
        line = "%s  %s" % (time.strftime("%H:%M:%S"), text)
        self.say(line)
        if self.run is not None:
            self._write("log", {"line": line})

    def status(self):
        """For the viewer: what the follower is doing (also written to follower.json)."""
        return {"pid": os.getpid(), "state": "paused" if self.paused else ("following" if self.run else "waiting"),
                "message": self.message, "points": self.points, "updated": time.strftime("%H:%M:%S"),
                "scan": (self.run or {}).get("title")}

    def write_status(self):
        try:
            os.makedirs(self.live_dir, exist_ok=True)
            tmp = os.path.join(self.live_dir, "follower.json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.status(), fh)
            os.replace(tmp, os.path.join(self.live_dir, "follower.json"))
        except OSError:
            pass

    # ---- one cycle -----------------------------------------------------------
    def step(self):
        """Read the states once and act on their changes. Call about twice a second."""
        owner = livedata.owner(self.live_dir)
        if owner and owner.get("pid") != os.getpid():
            if not self.paused:
                self.paused = True
                self.message = "paused: the Data acquisition program is running a scan (%s)" % owner.get("scan")
                self.say(self.message)
            self.run = None                             # a new start record when the beamline is followed again
            return
        if self.paused:
            self.paused = False
            self.message = "following the beamline again"
            self.say(self.message)
        scan_state, mbs_state = self._state(self.scan), self._state(self.mbs)
        scan_busy = scan_state in BUSY
        was_running = self.mbs_state == "RUNNING"
        running = mbs_state == "RUNNING"
        scanning = self.run is not None and self.run["kind"] != "acquisitions"
        # FIRST a cut that has just ended (the last cut ends together with the scan)
        if was_running and not running and self.run is not None:
            if scanning:
                self._point_here()
            else:
                self._point()
        if scanning:
            self._track_position(ended=not scan_busy)
        # the scan of the beamline starts / ends
        if scan_busy and (self.run is None or self.run["kind"] == "acquisitions"):
            self._begin_scan()
        elif not scan_busy and scanning and self.scan_state in BUSY:
            self._end("finished" if scan_state not in ("FAULT", "ALARM", "NO ANSWER") else scan_state.lower())
        if running and self.run is None:                # an acquisition without a ScanServer scan
            self._begin_acquisitions()
        # the analyser: a cut starts, grows
        if running and not was_running:
            self.last_frame = 0.0
        if running and self.run is not None and time.time() - self.last_frame >= self.frame_period_s:
            self.last_frame = time.time()
            self._frame()
        self.scan_state, self.mbs_state = scan_state, mbs_state

    # ---- scans -----------------------------------------------------------------
    def _begin_scan(self):
        if self.run is not None:
            self._end("finished")
        actuators = [a for a in self._list(self.scan, "actuators") if a]
        actuators2 = [a for a in self._list(self.scan, "actuators2") if a]
        trajectories = self._list(self.scan, "trajectories")
        trajectories2 = self._list(self.scan, "trajectories2") if actuators2 else []
        traj1 = list(trajectories[0]) if trajectories and isinstance(trajectories[0], (list, tuple)) else trajectories
        traj2 = list(trajectories2[0]) if trajectories2 and isinstance(trajectories2[0], (list, tuple)) else trajectories2
        name = str(self._value(self.scan, "runName") or "ScanServer scan")
        raster = bool(actuators2)
        total = (len(traj1) or 1) * (len(traj2) or 1) if raster else len(traj1)
        self.run = {"kind": "raster" if raster else "map", "actuators": actuators, "actuators2": actuators2,
                    "traj1": [float(v) for v in traj1 if v is not None], "traj2": [float(v) for v in traj2
                                                                               if v is not None],
                    "title": "Beamline scan %s (followed, read only)" % name, "seen_x": [],
                    # the start was seen (the ScanServer was idle before): the first point is the first of the
                    # trajectories; joined in the middle: wherever the actuators stand
                    "from_start": self.scan_state is not None and self.scan_state not in BUSY,
                    "next": None}                       # index of the next point to show (None: not known yet)
        self.points, self.cut_pos = 0, (self._positions() if self.mbs_state == "RUNNING" else None)
        self.here, self.here_done = None, False
        self._write("start", {"scan": "beamline", "title": self.run["title"], "view": self.run["kind"],
                              "dry_run": False, "saved": False, "followed": True, "step": 1, "steps": 1,
                              "total": total or 1, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                              "parameters": {"runName": name, "actuators": actuators, "actuators2": actuators2,
                                             "points": total}}, new=True)
        self.message = "following %s: %s%s" % (name, ", ".join(actuators) or "?",
                                               (" x " + ", ".join(actuators2)) if raster else "")
        self._log("ScanServer scan started: %s (%d points%s)" % (
            self.message, total, ", raster: x = %s (slow), y = %s (fast)" % (actuators2[0], actuators[0])
            if raster else ""))
        self.say(self.message)

    def _begin_acquisitions(self):
        self.run = {"kind": "acquisitions", "title": "Analyser acquisitions on the beamline (no ScanServer scan; "
                                                     "followed, read only)"}
        self.points = 0
        self._write("start", {"scan": "beamline", "title": self.run["title"], "view": "cut", "dry_run": False,
                              "saved": False, "followed": True, "step": 1, "steps": 1, "total": 1,
                              "started": time.strftime("%Y-%m-%d %H:%M:%S")}, new=True)
        self.message = "following the analyser acquisitions (no ScanServer scan)"
        self._log(self.message)
        self.cut_pos = None

    def _end(self, state):
        if self.run is None:
            return
        self._log("scan %s: %d points shown" % (state, self.points))
        self._write("end", {"scan": "beamline", "state": state, "message": "%d points" % self.points,
                            "result_file": None})
        self._write("status", {"state": state, "message": "%d points (the data are saved by the beamline "
                                                         "system, not here)" % self.points, "final": True})
        self.run = None
        self.message = "waiting for a scan on the beamline"

    # ---- where the scan is ----------------------------------------------------------------
    # The ScanServer measures the points IN ORDER (fast axis inside), and for every point it moves the actuators,
    # waits actuatorsDelay (2 s, seen 2026-11-24), makes the cut, then moves on. So:
    #   - a point is attributed by its INDEX in the trajectories (k = slow index x n1 + fast index), not by where
    #     the actuators happen to be when the end of its cut is seen (they may already have moved on);
    #   - a point is done when its cut is seen ending (RUNNING -> STANDBY), or when the actuators leave it (a cut
    #     too short to be seen RUNNING), or when the scan ends; the analyser still holds its image then.
    # The positions are only used to see these moves, and to start counting when the follower joins a scan.
    def _tolerance(self, traj):
        steps = [abs(b - a) for a, b in zip(traj, traj[1:]) if abs(b - a) > 0]
        return 0.3 * min(steps) if steps else 1e-3

    def _index_of(self, pos):
        """Index of the trajectory point where the actuators stand, or None (moving, off, unknown)."""
        run = self.run
        if not run["traj1"]:
            return None
        j1 = nearest(run["traj1"], pos.get("x1"))
        if j1 is None or abs(float(pos["x1"]) - run["traj1"][j1]) > self._tolerance(run["traj1"]):
            return None
        if not run["actuators2"]:
            return j1
        if not run["traj2"]:
            return None
        j2 = nearest(run["traj2"], pos.get("x2"))
        if j2 is None or abs(float(pos["x2"]) - run["traj2"][j2]) > self._tolerance(run["traj2"]):
            return None
        return j2 * len(run["traj1"]) + j1

    def _track_position(self, ended=False):
        run = self.run
        j = None if ended else self._index_of(self._positions() or {})
        if self.here is not None and (ended or j != self.here):
            if not self.here_done:
                self._point(self.here)                  # left (or scan ended) without its end seen: done
            self.here = None
        if self.here is not None or j is None:
            return
        if run["next"] is None:                         # where counting starts
            if run["from_start"] and j != 0:
                return                                  # not yet on the first point (position before the scan)
            run["next"] = j
        if j < run["next"]:
            self.here, self.here_done = j, True         # already shown (its end was seen first)
            return
        if j > run["next"]:                             # the actuators are further than expected
            missed = j - run["next"]
            self._log("%d point(s) passed unseen before point %d" % (missed, j + 1))
            self._point(j - 1)                          # the image held now is the cut just before this point
            run["next"] = j
        self.here, self.here_done = j, False

    def _point_here(self):
        """A cut ended (RUNNING -> STANDBY): the point where the actuators arrived, else the next in order."""
        run = self.run
        if self.here is not None and not self.here_done:
            self._point(self.here)
        elif self.here is None and run["next"] is not None:
            self._point(run["next"])
        elif self.here is None:                         # trajectories unknown: where the actuators are
            self._point(None, self._positions())

    # ---- points -----------------------------------------------------------------
    def _positions(self):
        if self.run is None or self.run["kind"] == "acquisitions":
            return None
        return {"x1": self._value(*split_attribute(self.run["actuators"][0])) if self.run["actuators"] else None,
                "x2": self._value(*split_attribute(self.run["actuators2"][0])) if self.run["actuators2"] else None}

    def _image(self):
        raw = self._value(self.mbs, self.image_attr)
        arr = livedata.as_image(raw)
        if arr is None:
            return None, None, None
        energies = livedata.axis(self._value(self.mbs, "EScaleMin"), self._value(self.mbs, "EScaleMult"), arr.shape[1])
        angles = livedata.axis(self._value(self.mbs, "XScaleMin"), self._value(self.mbs, "XScaleMult"), arr.shape[0])
        return arr, energies, angles

    def _frame(self):
        arr, energies, angles = self._image()
        if arr is None:
            return
        if livedata.save_array(os.path.join(self.live_dir, "frame.npy"), arr):
            self._write("frame", {"frame": "frame.npy", "energies": energies, "angles": angles,
                                  "point": self.points + 1, "total": float(arr.sum()), "final": False})

    def _point(self, index=None, pos=None):
        """One finished point. index: its place in the trajectories (scans; the positions come from them);
        pos: the actuator positions (only when the trajectories are unknown)."""
        if self.run is None:
            return
        arr, energies, angles = self._image()
        if arr is None:
            self._log("cut ended but the image could not be read")
            return
        self.points += 1
        kind = self.run["kind"]
        spectrum = [float(v) for v in arr.sum(axis=0)]
        record = {"total": float(arr.sum()), "spectrum": spectrum,
                  "axis": livedata.axis_values(energies, len(spectrum)), "_done": self.points}
        run = self.run
        if index is not None and kind in ("map", "raster") and run["traj1"]:
            n1 = len(run["traj1"])
            pos = {"x1": run["traj1"][index % n1],
                   "x2": run["traj2"][index // n1] if run["traj2"] and index // n1 < len(run["traj2"]) else None}
            run["next"] = max(run["next"] or 0, index + 1)
            if self.here == index:
                self.here_done = True
            record["index"] = index
        pos = pos or self.cut_pos or self._positions() or {}
        if kind == "map":
            record.update(x=pos.get("x1"), x_label=self._label(self.run["actuators"]))
        elif kind == "raster":
            run = self.run
            y, x = pos.get("x1"), pos.get("x2")
            iy = nearest(run["traj1"], y)
            if run["traj2"]:
                ix, nx = nearest(run["traj2"], x), len(run["traj2"])
            else:                                       # no trajectories2: the slow positions as they come
                if x is not None and not any(abs(x - s) < 1e-9 for s in run["seen_x"]):
                    run["seen_x"].append(x)
                ix = nearest(run["seen_x"], x)
                nx = max(1, len(run["seen_x"]))
            record.update(x=x, y=y, ix=ix if ix is not None else 0, iy=iy if iy is not None else 0, nx=nx,
                          ny=max(1, len(run["traj1"])), x_label=self._label(run["actuators2"]),
                          y_label=self._label(run["actuators"]))
        else:
            record.update(x=float(self.points), x_label="acquisition", show_spectrum=True)
        raster = kind == "raster"
        cfg = self.config.get("live_data", {})
        small, s_angles, s_energies = livedata.reduce_cut(
            arr, angles, energies, cfg.get("raster_max_angles" if raster else "max_angles", 60 if raster else 200),
            cfg.get("raster_max_energies" if raster else "max_energies", 200 if raster else 500))
        name = "cut_%05d.npy" % self.points
        if livedata.save_array(os.path.join(self.live_dir, name), small):
            record.update(cut=name, energies=s_energies, angles=s_angles)
        if livedata.save_array(os.path.join(self.live_dir, "frame.npy"), arr):
            self._write("frame", {"frame": "frame.npy", "energies": energies, "angles": angles,
                                  "point": self.points, "total": record["total"], "final": True})
        self._write("point", record)
        self.cut_pos = None

    @staticmethod
    def _label(names):
        return split_attribute(names[0])[1] + "  (" + split_attribute(names[0])[0] + ")" if names else "position"

    def close(self):
        if self.run is not None:
            self._end("follower stopped")
        if self._writer is not None:
            self._writer.close()
        try:
            os.remove(os.path.join(self.live_dir, "follower.json"))
        except OSError:
            pass
