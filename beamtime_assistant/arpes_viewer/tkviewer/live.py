"""
ui/live.py
==========
The live window: the Data viewer of ANTARES Python Control (python_version/), inside this viewer.

``python ARPES_viewer.py --live <python_version>/scan_results/_live [--bind=<id>|<title>]`` opens
the ARPES viewer with this window on top. It never talks to Tango; it follows the files the Data
acquisition program writes while a scan runs:

    live.jsonl   the records of the running scan, test run or beamline follower
    *.npy        the 2-D analyser cuts named by those records ([angle][kinetic energy])

Layout (as Python Control's Data viewer)
    right   the analyser cut of one point (angle x kinetic energy), with this viewer's cursor, EDC
            and MDC. While a point integrates, the cut is reloaded about once a second.
            "always the last point" follows the running point; any other point can be chosen.
    left    by the scan's view: ``map`` the constant-energy map (angle x scanned value) at the
            chosen energy (click the cut to choose it), integrated over the width, E kinetic or
            E - hv for a photon-energy scan; ``raster`` the total intensity of every point (click a
            pixel: its cut); ``curve`` / ``cut`` the curves against the scanned value.
    below   progress, state and log of the running scan.

"Add this scan to the list" puts what has been measured so far in the dataset list of the viewer
(as a map, a SPEM image, cuts or curves: :mod:`loader.scan_result`), where every tool of this
viewer works on it; "Open a saved result..." does the same for a result file of scan_results/.

The scan windows of Python Control bind this window (a Unix socket per user, the same protocol as
python_version/runtime/single_instance.py, program "viewer"): "bind:<id>|<title>" when a scan
window opens, "close:<id>" when it closes (the live window then closes; the viewer stays open if
its list holds something), anything else: come to the front.
"""
import getpass
import json
import logging
import os
import queue
import socket
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import numpy as np

from tkviewer import scan_result
from tkviewer import tkbase as T

log = logging.getLogger("arpes_viewer.live")
VIEWS = ("curve", "map", "raster", "cut")
ENERGY_LABEL = scan_result.ENERGY_LABEL
ANGLE_LABEL = scan_result.ANGLE_LABEL


# ---------------------------------------------------------------------------
# One copy: the socket of python_version/runtime/single_instance.py, program "viewer"
# ---------------------------------------------------------------------------
def _address(kind="viewer"):
    try:
        user = getpass.getuser()
    except Exception:                                   # noqa: BLE001
        user = "user"
    name = "antares-python-%s-%s" % (user, kind)
    if sys.platform.startswith("linux"):
        return "\0" + name
    import tempfile
    return os.path.join(tempfile.gettempdir(), name + ".sock")


def ask(message, kind="viewer", timeout_ms=400):
    """Send a message to the running live window. False if there is none."""
    if not hasattr(socket, "AF_UNIX"):
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout_ms / 1000.0)
    try:
        s.connect(_address(kind))
        s.sendall(message.encode("utf-8"))
        return True
    except (OSError, socket.timeout):
        return False
    finally:
        s.close()


class Listener(object):
    """Receives the messages of the scan windows in a thread; ``pump()`` (window thread) delivers them."""

    def __init__(self, on_message, kind="viewer"):
        self.on_message, self.queue, self.server = on_message, queue.Queue(), None
        if not hasattr(socket, "AF_UNIX"):
            return
        address = _address(kind)
        if not address.startswith("\0"):
            try:
                os.remove(address)
            except OSError:
                pass
        try:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(address)
            server.listen(4)
            self.server = server
            threading.Thread(target=self._serve, daemon=True).start()
        except OSError as exc:
            log.warning("live window: no message socket (%s)", exc)

    def _serve(self):
        while self.server is not None:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            chunks = []
            try:
                conn.settimeout(0.5)
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
            except (OSError, socket.timeout):
                pass
            finally:
                conn.close()
            self.queue.put(b"".join(chunks).decode("utf-8", "replace").strip() or "show")

    def pump(self):
        while True:
            try:
                text = self.queue.get_nowait()
            except queue.Empty:
                return
            try:
                self.on_message(text)
            except Exception:                           # noqa: BLE001
                log.exception("live window message")

    def close(self):
        server, self.server = self.server, None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass


def load_array(path):
    try:
        return np.load(path, allow_pickle=False)
    except (OSError, ValueError, EOFError):
        return None


def as_image(value):
    arr = scan_result._as_2d(value)
    return arr


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------
class LiveWindow(tk.Toplevel):
    def __init__(self, app, live_dir, pc_root=None):
        tk.Toplevel.__init__(self, app.root)
        self.app, self.live_dir = app, os.path.abspath(live_dir)
        self.live_file = os.path.join(self.live_dir, "live.jsonl")
        self.results_dir = os.path.dirname(self.live_dir)
        self.pc_root = pc_root or os.path.dirname(self.results_dir)
        self.title("ANTARES - Data viewer (live)")
        self.geometry("1360x920")
        self.points, self.offset, self.rest, self.head = [], 0, b"", b""
        self._skip_dry = False
        self.view, self.cache, self.frame_point = "curve", {}, None
        self.owners, self.closed = [], False
        self._closing_job = self._map_job = None
        self._hv, self._energy_ready, self._map_range = False, False, (None, None)
        self._title_info = {}
        self.listener = Listener(self.message)
        self.protocol("WM_DELETE_WINDOW", self.close_by_user)
        self._build()
        self._poll_count = 0
        self._job = self.after(500, self._poll)

    # ---- layout ---------------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=4)
        self.follow = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Follow the running scan", variable=self.follow,
                        command=self._follow_changed).pack(side="left")
        self.beamline = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(top, text="Follow the beamline scan (COOX)", variable=self.beamline,
                             command=self._beamline_toggled)
        cb.pack(side="left", padx=8)
        T.Tooltip(cb, "Shows the scan running NOW on the beamline (a Map or a SPEM image started from COOX, "
                      "made by the ScanServer). A separate read-only program (python_version/tools/"
                      "beamline_follow.py) reads it: nothing is sent, nothing saved here.")
        self.beamline_state = ttk.Label(top, text="")
        self.beamline_state.pack(side="left")
        b = ttk.Button(top, text="Open this scan in a viewer", command=self.add_to_list)
        b.pack(side="left", padx=(16, 2))
        T.Tooltip(b, "What has been measured so far, in a viewer window of its own (cursor, cuts, Functions: Fermi "
                     "edge, k conversion ...).")
        ttk.Button(top, text="Open a saved result...", command=self.open_result_dialog).pack(side="left", padx=2)
        b = ttk.Button(top, text="ARPES viewer...", command=self.show_viewer)
        b.pack(side="left", padx=2)
        T.Tooltip(b, "The ARPES viewer's main window (the list of the scans opened here, its Tools column), "
                     "hidden while only the live window is wanted.")
        self.owner = ttk.Label(top, text="Not bound to a scan window")
        self.owner.pack(side="right")
        self.header = ttk.Label(self, text="Waiting for a scan. Nothing is read from Tango by this window.",
                                font=("TkDefaultFont", 10, "bold"), wraplength=1300, justify="left")
        self.header.pack(fill="x", padx=8)

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True, padx=8, pady=4)
        left, right = ttk.Frame(split), ttk.Frame(split)
        split.add(left, weight=1)
        split.add(right, weight=1)
        self._left(left)
        self._right(right)

        line = ttk.Frame(self)
        line.pack(fill="x", padx=8)
        self.state = ttk.Label(line, text="idle", width=22, font=("TkDefaultFont", 10, "bold"))
        self.state.pack(side="left")
        self.progress = ttk.Progressbar(line, mode="determinate", maximum=1)
        self.progress.pack(side="left", fill="x", expand=True, padx=6)
        self.progress_text = ttk.Label(line, text="")
        self.progress_text.pack(side="left")
        self.note = ttk.Label(self, text="", wraplength=1300, justify="left")
        self.note.pack(fill="x", padx=8)
        self.log_text = tk.Text(self, height=7, font=("TkFixedFont", 8), background="#ffffff")
        self.log_text.pack(fill="x", padx=8, pady=(2, 8))
        self.log_text.configure(state="disabled")

    def _left(self, frame):
        self.left_caption = ttk.Label(frame, text="", wraplength=640, justify="left")
        self.left_caption.pack(fill="x")
        self.stack = ttk.Frame(frame)
        self.stack.pack(fill="both", expand=True)
        self.curve_page = ttk.Frame(self.stack)
        self.curve = T.PlotFrame(self.curve_page, figsize=(6, 4.5))
        self.curve.pack(fill="both", expand=True)
        self.map_page = ttk.Frame(self.stack)
        self.map_title = ttk.Label(self.map_page, text="")
        self.map_title.pack(fill="x")
        self.map = T.ImagePanel(self.map_page, "", curves=False, show_box_row=False,
                                cmap=self.app.colormap)
        self.map.pack(fill="both", expand=True)
        self.map.on_click_hooks.append(self._map_clicked)
        controls = ttk.Frame(self.map_page)
        controls.pack(fill="x")
        ttk.Label(controls, text="Energy (eV)").pack(side="left")
        self.energy = tk.StringVar(value="0")
        entry = ttk.Entry(controls, textvariable=self.energy, width=10)
        entry.pack(side="left", padx=2)
        entry.bind("<Return>", lambda _e: self._energy_typed())
        self.slider = ttk.Scale(controls, from_=0, to=1000, orient="horizontal", command=self._slider_moved)
        self.slider.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Label(controls, text="width (eV)").pack(side="left")
        self.width = tk.StringVar(value="0.05")
        w = ttk.Entry(controls, textvariable=self.width, width=7)
        w.pack(side="left", padx=2)
        w.bind("<Return>", lambda _e: self._schedule_map())
        T.Tooltip(w, "Energy window integrated around the chosen energy (0 = the nearest energy step).")
        self.scale = tk.StringVar(value="E kinetic")
        self.scale_box = ttk.Combobox(controls, textvariable=self.scale, values=["E kinetic", "E kinetic - hv"],
                                      state="readonly", width=14)
        self.scale_box.bind("<<ComboboxSelected>>", lambda _e: self._scale_changed())
        self.group = tk.StringVar(value="")
        self.group_box = ttk.Combobox(controls, textvariable=self.group, state="readonly", width=22)
        self.group_box.bind("<<ComboboxSelected>>", lambda _e: self._schedule_map())
        self.group_keys = []
        self.raster_page = ttk.Frame(self.stack)
        self.raster_title = ttk.Label(self.raster_page, text="")
        self.raster_title.pack(fill="x")
        self.raster = T.ImagePanel(self.raster_page, "", curves=False, show_box_row=False,
                                   cmap=self.app.colormap)
        self.raster.pack(fill="both", expand=True)
        self.raster.on_click_hooks.append(self._raster_clicked)
        self._set_view("curve")

    def _right(self, frame):
        ttk.Label(frame, text="Analyser cut of one point: angle x kinetic energy. While a point is measured the "
                              "cut grows with the integration time. Click on the cut to choose the energy of the "
                              "map.", wraplength=640, justify="left").pack(fill="x")
        self.cut_title = ttk.Label(frame, text="")
        self.cut_title.pack(fill="x")
        self.cut = T.ImagePanel(frame, "", curves=True, show_box_row=False, cmap=self.app.colormap)
        self.cut.pack(fill="both", expand=True)
        self.cut.on_click_hooks.append(self._cut_clicked)
        choose = ttk.Frame(frame)
        choose.pack(fill="x")
        ttk.Label(choose, text="Point").pack(side="left")
        self.number = tk.Spinbox(choose, from_=0, to=0, width=6, command=self._number_changed)
        self.number.pack(side="left", padx=4)
        self.number.bind("<Return>", lambda _e: self._number_changed())
        self.last = tk.BooleanVar(value=True)
        ttk.Checkbutton(choose, text="always the last point", variable=self.last,
                        command=lambda: self.last.get() and self.points and self._select(len(self.points))).pack(
            side="left")
        self.detail = ttk.Label(choose, text="")
        self.detail.pack(side="left", padx=8)

    def number_value(self):
        try:
            return int(self.number.get())
        except ValueError:
            return 0

    def _set_number(self, value, top=None):
        if top is not None:
            self.number.configure(from_=1 if top else 0, to=max(top, 0))
        self.number.delete(0, "end")
        self.number.insert(0, str(value))

    # ---- messages from the scan windows ----------------------------------------
    def message(self, text):
        log.info("message: %s   (windows bound before: %s)", text, self.owners)
        if text.startswith("bind:"):
            ident, _, title = text[5:].partition("|")
            if self._closing_job is not None:
                self.after_cancel(self._closing_job)
                self._closing_job = None
            if ident not in self.owners:
                self.owners.append(ident)
            self.owner.configure(text="Bound to the window: %s" % (title or ident))
            self.title("ANTARES - Data viewer (live) - %s" % (title or ident))
            if not self.follow.get():
                self.follow.set(True)
                self._follow_changed()
        elif text.startswith("close:"):
            if text[6:] in self.owners:
                self.owners.remove(text[6:])
                if not self.owners:                     # the last scan window that used it is closed
                    self._closing_job = self.after(1200, self._closed_by_scan_window)
                else:
                    self.owner.configure(text="Bound to the window: %s" % self.owners[-1])
            return
        self.deiconify()
        self.lift()

    def main_hidden(self):
        try:
            return self.app.root.state() == "withdrawn"
        except tk.TclError:
            return False

    def show_viewer(self):
        """The ARPES viewer's main window, hidden in live mode until asked for."""
        self.app.root.deiconify()
        self.app.root.lift()

    def _closed_by_scan_window(self):
        self._closing_job = None
        self.close()
        if not self.app.viewers and (self.main_hidden() or not self.app.items):   # nothing else in use: end
            self.app.root.destroy()

    def close_by_user(self):
        """The live window's own close button: with the ARPES viewer's main window hidden, the program ends
        (asking first about scans computed and not saved, as the main window does)."""
        if self.main_hidden():
            self.app.on_close()
            return
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.beamline.get():
            self._stop_follower()
        self.listener.close()
        try:
            self.after_cancel(self._job)
        except Exception:                               # noqa: BLE001
            pass
        self.destroy()

    # ---- the beamline follower (Python Control's tools/beamline_follow.py) ------
    def _follower_status(self):
        try:
            with open(os.path.join(self.live_dir, "follower.json"), "r", encoding="utf-8") as fh:
                status = json.load(fh)
        except (OSError, ValueError):
            return None
        if status.get("state") != "error" and not pid_alive(status.get("pid")):
            return None
        return status

    def _beamline_toggled(self):
        if self.beamline.get():
            if not self.follow.get():
                self.follow.set(True)
                self._follow_changed()
            status = self._follower_status()
            if status is None or status.get("state") == "error":
                self._start_follower()
            self.beamline_state.configure(text="starting...")
        else:
            self._stop_follower()
            self.beamline_state.configure(text="")

    def _start_follower(self):
        script = os.path.join(self.pc_root, "tools", "beamline_follow.py")
        if not os.path.exists(script):
            self.beamline_state.configure(text="not available (%s missing)" % script)
            return
        try:
            os.remove(os.path.join(self.live_dir, "follower.json"))
        except OSError:
            pass
        try:
            subprocess.Popen([sys.executable, script, "--until-pid", str(os.getpid())], cwd=self.pc_root,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True)
        except OSError as exc:
            self.beamline_state.configure(text="not started: %s" % exc)

    def _stop_follower(self):
        try:
            os.makedirs(self.live_dir, exist_ok=True)
            with open(os.path.join(self.live_dir, "follower.stop"), "w") as fh:
                fh.write("stop")
        except OSError:
            pass

    def _show_follower(self):
        if not self.beamline.get():
            return
        status = self._follower_status()
        if status is None:
            self.beamline_state.configure(text="starting...")
            return
        text = {"following": "following", "paused": "PAUSED", "waiting": "waiting for a scan",
                "error": "ERROR"}.get(status.get("state"), str(status.get("state")))
        self.beamline_state.configure(text="%s  (%s)" % (text, status.get("updated", "")))
        if status.get("state") == "error":
            self.note.configure(text="Beamline follower: %s" % status.get("message"))

    # ---- data ------------------------------------------------------------------
    def _set_view(self, view):
        self.view = view if view in VIEWS else "curve"
        for page in (self.curve_page, self.map_page, self.raster_page):
            page.pack_forget()
        {"curve": self.curve_page, "cut": self.curve_page, "map": self.map_page,
         "raster": self.raster_page}[self.view].pack(fill="both", expand=True)
        self.left_caption.configure(text={
            "curve": "Scan: the measured values against the scanned value.",
            "cut": "Test run: the spectrum (sum of the cut over the angles).",
            "map": "Constant-energy map: angle x scanned value at the chosen energy (integrated over the width).",
            "raster": "Image: total intensity of every point. Click a pixel to see its cut."}[self.view])
        self._hv = False
        self.scale_box.pack_forget()

    def _clear(self):
        self.points, self.cache, self.frame_point = [], {}, None
        self.curve.figure.clear()
        self.curve.draw()
        self.group_keys = []
        self.group_box.configure(values=[])
        self.group.set("")
        self.group_box.pack_forget()
        self._set_number(0, 0)
        self.detail.configure(text="")
        self._energy_ready = False

    def _load_cut(self, record):
        name = record.get("cut")
        if not name:
            return None
        if name in self.cache:
            return self.cache[name]
        arr = load_array(os.path.join(self.live_dir, name))
        if arr is not None:
            self.cache[name] = arr
        return arr

    def _add(self, record):
        self.points.append(record)
        number = len(self.points)
        self.number.configure(from_=1, to=number)
        if self.view in ("curve", "cut"):
            self._draw_curves()
        elif self.view == "map":
            self._update_groups(record)
            self._schedule_map()
        elif self.view == "raster":
            self._draw_raster()
        if self.last.get() or number == 1:
            self._select(number, from_live=True)

    @staticmethod
    def _group_key(record):
        return (record.get("position"), record.get("region"))

    def _update_groups(self, record):
        key = self._group_key(record)
        if key not in self.group_keys:
            self.group_keys.append(key)
            labels = ["  ".join(t % v for t, v in (("position %s", k[0]), ("region %s", k[1])) if v is not None)
                      or "all points" for k in self.group_keys]
            self.group_box.configure(values=labels)
            if self.last.get() or not self.group.get():
                self.group.set(labels[-1])
            if len(self.group_keys) > 1:
                self.group_box.pack(side="left", padx=4)
            self._energy_ready = False

    def _current_group(self):
        values = list(self.group_box.cget("values") or ())
        if self.group.get() in values:
            return self.group_keys[values.index(self.group.get())]
        return None

    # ---- left: curves -------------------------------------------------------------
    def _draw_curves(self):
        fig = self.curve.figure
        fig.clear()
        ax = fig.add_subplot(111)
        if self.view == "cut":
            p = self.points[-1]
            if p.get("spectrum"):
                axis = p.get("axis") or list(range(len(p["spectrum"])))
                ax.plot(axis, p["spectrum"], color="#2563eb")
                ax.set_xlabel("Test run: kinetic energy (eV)")
                ax.set_ylabel("counts")
        else:
            series = {}
            for p in self.points:
                for name, value in (p.get("series") or {"total counts": p.get("total")}).items():
                    if value is not None:
                        series.setdefault(name, []).append((p.get("x", 0.0), value))
            for name, values in series.items():
                values.sort()
                ax.plot([v[0] for v in values], [v[1] for v in values], "o-", ms=3, label=name)
            if series:
                ax.legend(loc="best", fontsize=8)
            ax.set_xlabel(self.points[-1].get("x_label", "point") if self.points else "")
        self.curve.draw()

    # ---- right: the cut --------------------------------------------------------------
    def _number_changed(self):
        number = self.number_value()
        if self.last.get() and number != len(self.points):
            self.last.set(False)
        self._select(number)

    def _select(self, number, from_live=False):
        if not 1 <= number <= len(self.points):
            return
        if self.number_value() != number:
            self._set_number(number)
        record = self.points[number - 1]
        if not (from_live and self.frame_point == number):
            arr = self._load_cut(record)
            if arr is not None:
                self._show_cut(arr, record.get("angles"), record.get("energies"), "point %d" % number)
        self._mark_cut(record)
        parts = ["point %d of %d" % (number, len(self.points))]
        for key, text in (("position", "sample position %s"), ("region", "region %s"), ("x", "%s"), ("y", "y %s"),
                          ("total", "total %s")):
            if record.get(key) is not None:
                value = record[key]
                shown = "%.6g" % value if isinstance(value, float) else str(value)
                parts.append((record.get("x_label", "x") + " " + shown) if key == "x" else text % shown)
        self.detail.configure(text="    ".join(parts))
        if self.view == "map" and len(self.group_keys) > 1:      # the map follows the group of the point
            key = self._group_key(record)
            if key in self.group_keys:
                label = list(self.group_box.cget("values"))[self.group_keys.index(key)]
                if label != self.group.get():
                    self.group.set(label)
                    self._schedule_map()

    def _show_cut(self, arr, angles, energies, title):
        arr = as_image(arr)
        if arr is None:
            return
        self.cut_title.configure(text=title)
        self.cut.set_data(arr, scan_result.axis_values(angles, arr.shape[0]),
                          scan_result.axis_values(energies, arr.shape[1]), ANGLE_LABEL, ENERGY_LABEL)

    def _mark_cut(self, record):
        self.cut.clear_overlays("energy")
        if self.view == "map":
            self.cut.add_overlay("energy", "axhline", self.energy_value() - self._shift(record), color="#22d3ee",
                                 lw=1.5, ls="--")
        if self.cut.values is not None:
            self.cut.redraw()

    def _frame(self, record):
        number = int(record.get("point") or 0)
        if not self.last.get() and number != self.number_value():
            return
        arr = load_array(os.path.join(self.live_dir, record.get("frame") or "frame.npy"))
        if arr is None:
            return
        state = "final" if record.get("final") else "integrating"
        self._show_cut(arr, record.get("angles"), record.get("energies"),
                       "point %d (%s)   total %.4g" % (number, state, record.get("total") or 0.0))
        self.frame_point = number if record.get("final") else None

    # ---- left: constant-energy map ---------------------------------------------------
    def energy_value(self):
        try:
            return float(self.energy.get())
        except ValueError:
            return 0.0

    def width_value(self):
        try:
            return max(0.0, float(self.width.get()))
        except ValueError:
            return 0.0

    def _shift(self, record):
        if self._hv and self.scale.get() == "E kinetic - hv" and record.get("x") is not None:
            return -float(record["x"])
        return 0.0

    def _group_points(self):
        key = self._current_group()
        return [p for p in self.points if p.get("cut") and (key is None or self._group_key(p) == key)]

    def _schedule_map(self):
        if self._map_job is None:
            self._map_job = self.after(300, self._draw_map)

    def _scale_changed(self):
        self._energy_ready = False
        self._schedule_map()

    def _energy_typed(self):
        self._energy_ready = True
        self._schedule_map()

    def _energy_range(self, points):
        low = high = step = None
        for p in points:
            spec = p.get("energies")
            if not spec:
                continue
            shift = self._shift(p)
            a, b = spec[0] + shift, spec[0] + spec[1] * (spec[2] - 1) + shift
            low = min(a, b) if low is None else min(low, a, b)
            high = max(a, b) if high is None else max(high, a, b)
            step = abs(spec[1]) if step is None else min(step, abs(spec[1]))
        return low, high, step

    def _draw_map(self):
        self._map_job = None
        if self.closed:
            return
        points = self._group_points()
        if not points:
            return
        is_hv = "photon" in str(points[-1].get("x_label", "")).lower()
        if self._hv != is_hv:
            self._hv = is_hv
            if is_hv:
                self.scale.set("E kinetic - hv")
                self.scale_box.pack(side="left", padx=4)
            else:
                self.scale_box.pack_forget()
        low, high, step = self._energy_range(points)
        if low is None:
            return
        if not self._energy_ready or not low <= self.energy_value() <= high:
            self.energy.set("%.4f" % (low + 0.8 * (high - low)))     # near the Fermi level for a usual window
            self._energy_ready = True
        self._map_range = (low, high)
        self._slider_busy = True
        self.slider.set(1000.0 * (self.energy_value() - low) / ((high - low) or 1))
        self._slider_busy = False
        energy, half = self.energy_value(), self.width_value() / 2.0
        rows, xs, angles, n_a = [], [], None, None
        for p in sorted(points, key=lambda r: float(r.get("x") or 0.0)):
            arr = as_image(self._load_cut(p))
            spec = p.get("energies")
            if arr is None or not spec:
                continue
            if angles is None:
                angles = scan_result.axis_values(p.get("angles"), arr.shape[0])
                n_a = arr.shape[0]
            if arr.shape[0] != n_a:
                continue
            e = scan_result.axis_values(spec, arr.shape[1]) + self._shift(p)
            inside = np.abs(e - energy) <= max(half, 1e-9)
            if not inside.any():
                nearest = int(np.argmin(np.abs(e - energy)))
                if abs(e[nearest] - energy) > abs(spec[1]):
                    rows.append(np.full(n_a, np.nan, dtype=np.float32))
                    xs.append(float(p.get("x") or 0.0))
                    continue
                inside[nearest] = True
            rows.append(arr[:, inside].mean(axis=1))
            xs.append(float(p.get("x") or 0.0))
        if not rows:
            return
        if len(xs) == 1:                                # one cut: a map needs two rows
            rows, xs = rows * 2, [xs[0], xs[0] + 1e-6]
        label = points[-1].get("x_label") or "scanned value"
        scale = "E - hv" if self._hv and self.scale.get() == "E kinetic - hv" else "E kin"
        self.map_title.configure(text="%s = %.3f eV  (width %.3f eV),  %d cuts" % (scale, energy, 2 * half, len(rows)))
        self.map.set_data(np.vstack(rows).T, angles, np.array(xs), ANGLE_LABEL, label)
        if self.points:
            n = self.number_value()
            self._mark_cut(self.points[n - 1] if 1 <= n <= len(self.points) else self.points[-1])

    def _slider_moved(self, value):
        if getattr(self, "_slider_busy", False):
            return
        low, high = self._map_range
        if low is None:
            return
        self.energy.set("%.4f" % (low + (high - low) * float(value) / 1000.0))
        self._energy_ready = True
        self._schedule_map()

    def _map_clicked(self, angle, value, button):
        points = self._group_points()
        if points and button == 1:
            best = min(points, key=lambda p: abs(float(p.get("x") or 0.0) - value))
            self.last.set(False)
            self._select(self.points.index(best) + 1)
        return False

    def _cut_clicked(self, angle, energy, button):
        if self.view == "map" and self.points and button == 1:
            n = self.number_value()
            record = self.points[n - 1] if 1 <= n <= len(self.points) else self.points[-1]
            self.energy.set("%.4f" % (energy + self._shift(record)))
            self._energy_ready = True
            self._schedule_map()
        return False

    # ---- left: raster image --------------------------------------------------------
    def _draw_raster(self):
        pts = [p for p in self.points if "ix" in p]
        if not pts:
            return
        nx, ny = int(pts[-1].get("nx") or 1), int(pts[-1].get("ny") or 1)
        image = np.full((nx, ny), np.nan, dtype=np.float32)
        xs, ys = {}, {}
        for p in pts:
            ix, iy = int(p["ix"]), int(p["iy"])
            if 0 <= ix < nx and 0 <= iy < ny:
                image[ix, iy] = float(p.get("total") or 0.0)
                xs[ix], ys[iy] = float(p.get("x") or ix), float(p.get("y") or iy)

        def axis(values, n):
            if len(values) > 1:
                a, b = min(values), max(values)
                step = (values[b] - values[a]) / float(b - a) or 1.0
                return values[a] - a * step + step * np.arange(n)
            only = list(values)[0]
            return values[only] + np.arange(n, dtype=float)
        if nx < 2 or ny < 2:                            # an image needs two pixels each way
            return
        self.raster_title.configure(text="total intensity, %d of %d points" % (len(pts), nx * ny))
        self.raster.set_data(np.where(np.isfinite(image), image, np.nanmin(image) if np.isfinite(image).any()
                                      else 0.0), axis(xs, nx), axis(ys, ny), pts[-1].get("x_label", "X"),
                             pts[-1].get("y_label", "Y"))

    def _raster_clicked(self, x, y, button):
        pts = [p for p in self.points if "ix" in p]
        if pts and button == 1:
            best = min(pts, key=lambda p: (float(p.get("x") or 0) - x) ** 2 + (float(p.get("y") or 0) - y) ** 2)
            self.last.set(False)
            self._select(self.points.index(best) + 1)
        return False

    # ---- the live file -------------------------------------------------------------
    def _follow_changed(self):
        if self.follow.get():
            self.offset, self.rest, self.head = 0, b"", b""
            self._clear()
            self.header.configure(text="Waiting for a scan.")

    def _poll(self):
        if self.closed:
            return
        try:
            self.listener.pump()
            self._poll_count += 1
            if self._poll_count % 4 == 0:
                self._show_follower()
            if self.follow.get():
                self.read_live()
        except Exception:                               # noqa: BLE001
            log.exception("live window")
        if not self.closed:
            self._job = self.after(500, self._poll)

    def read_live(self):
        try:
            size = os.path.getsize(self.live_file)
        except OSError:
            return
        try:
            with open(self.live_file, "rb") as fh:
                head = fh.read(160)
                if size < self.offset or head[:len(self.head)] != self.head:
                    self.offset, self.rest = 0, b""     # a new scan rewrote the file
                if size == self.offset:
                    return
                fh.seek(self.offset)
                data = fh.read()
        except OSError:
            return
        if self.offset == 0:
            self.head = head
        self.offset += len(data)
        lines = (self.rest + data).split(b"\n")
        self.rest = lines.pop()
        frame = None
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            kind = record.pop("type", "point")
            if kind == "start":
                self._skip_dry = bool(record.get("dry_run"))
            if self._skip_dry:
                continue
            if kind == "frame":
                frame = record
                continue
            if frame is not None and kind == "point":
                self._frame(frame)
                frame = None
            self._handle(kind, record)
        if frame is not None:
            self._frame(frame)

    def _log(self, text):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 2000:
            self.log_text.delete("1.0", "%d.0" % (lines - 2000))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _handle(self, kind, record):
        if kind == "log":
            self._log(str(record.get("line", "")))
        elif kind == "status":
            self.state.configure(text=str(record.get("state", "")).upper())
            if record.get("message") is not None:
                self.note.configure(text=record["message"])
        elif kind == "start":
            if record.get("step", 1) == 1:
                self.log_text.configure(state="normal")
                self.log_text.delete("1.0", "end")
                self.log_text.configure(state="disabled")
                self.progress.configure(maximum=max(1, int(record.get("total") or 1)), value=0)
            self.state.configure(text="RUNNING")
            self.note.configure(text="")
            self._clear()
            self._set_view(record.get("view") or "curve")
            self.last.set(True)
            self._title_info = record
            self.header.configure(text="%s      started %s      %s%s" % (
                record.get("title", ""), record.get("started", ""), "RUNNING",
                "" if record.get("saved") else
                "      (followed from the beamline, read only: the data are saved by COOX / the ScanServer)"
                if record.get("followed") else
                "      (read-only monitor: nothing saved here)" if record.get("scan") == "monitor"
                else "      (test run: not saved)"))
        elif kind == "end":
            text = self.header.cget("text").replace("RUNNING", str(record.get("state", "")).upper())
            if record.get("result_file"):
                text += "      saved: %s" % record["result_file"]
                self._title_info["result_file"] = record["result_file"]
            self.header.configure(text=text)
        else:
            done = record.pop("_done", None)
            if done is not None:
                if int(done) > float(self.progress.cget("maximum")):
                    self.progress.configure(maximum=int(done))
                self.progress.configure(value=int(done))
                self.progress_text.configure(text="%d of %d points" % (int(done), int(float(
                    self.progress.cget("maximum")))))
            self._add(record)

    # ---- into the dataset list of the viewer ---------------------------------------
    def add_to_list(self):
        """What has been measured so far (or the saved result of the scan) -> the dataset list."""
        if not self.points:
            T.info(self, "Add this scan to the list", "No scan data yet.")
            return []
        info = {"source": "ANTARES Python Control, Data acquisition (live)",
                "title": self._title_info.get("title"), "started": self._title_info.get("started")}
        stem = "%s_%s" % (str(self._title_info.get("scan") or "scan"),
                          str(self._title_info.get("started") or "").replace(" ", "_").replace(":", ""))
        sets = scan_result.datasets_from_points(self.points, lambda name: self._load_cut({"cut": name}),
                                                self.view, stem, {k: v for k, v in info.items() if v})
        return self._add_sets(sets, "the running scan")

    def open_result_dialog(self):
        path = filedialog.askopenfilename(parent=self, title="Open a saved result",
                                          initialdir=self.results_dir if os.path.isdir(self.results_dir) else None,
                                          filetypes=[("Scan results", "*.json"), ("All files", "*")])
        if path:
            return self.open_result(path)
        return []

    def open_result(self, path):
        try:
            sets = scan_result.datasets_from_result(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            T.warning(self, "Open a saved result", "Cannot read this file:\n%s" % exc)
            return []
        return self._add_sets(sets, os.path.basename(path))

    def _add_sets(self, sets, what):
        if not sets:
            T.info(self, "Add to the list", "%s has no data this viewer can show." % what)
            return []
        keys = [self.app.add_dataset(data, name) for name, data in sets]
        self.app.say("%s: %d dataset(s) added to the list" % (what, len(keys)))
        try:
            self.app.open_data(sets[0][1])
        except Exception:                               # noqa: BLE001
            log.exception("open %s", what)
        return keys
