"""
ui/beamline.py
==============
The Beamtime Assistant's buttons in this viewer's windows (only when the viewer was started from the Beamtime
Assistant's main panel, which sets BTA_WORKBENCH = "host:port:token"):

    SPEM window (spatial scan)   Go to the cursor       the point under the spatial map's cursor at PIX = PIY =
                                                        150 um, in focus
    map window (contour)         Line -> SRn            the SRn that turns a line of the contour (from the cursor
                                                        to a second point, or at an angle) along / across the
                                                        analyser slit, and the positions after the turn
                                 Cursor -> lens axis    SRz (or SRn and SRz) bringing the point under the cursor
                                                        to the lens axis

A button sends one request to the main panel (one local TCP connection, one JSON line each way: the protocol of
the Beamtime Assistant's ui/workbench_link.py); the main panel computes the next positions (its plate, stage
model and Motor positions) and they are shown here, in its Targets & positions window and in the set-point fields
of Motor positions. Nothing is sent to the beamline.
"""
import json
import os
import socket
import tkinter as tk
from tkinter import ttk

ENV = "BTA_WORKBENCH"
TIMEOUT_S = 60.0


def connected():
    return bool(os.environ.get(ENV))


def ask(action, timeout=TIMEOUT_S, **fields):
    """One request to the main panel; {"ok": False, "error": ...} when it cannot be reached."""
    where = os.environ.get(ENV, "")
    try:
        host, port, token = where.split(":", 2)
        port = int(port)
    except ValueError:
        return {"ok": False, "error": "Not connected to the Beamtime Assistant: start ARPES viewer from its main "
                                      "panel (ARPES viewer card)."}
    request = dict(fields, action=action, token=token)
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            sock.sendall(json.dumps(request).encode("utf-8") + b"\n")
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": "The Beamtime Assistant did not answer (%s). Is its main panel open?" % exc}


def show_reply(window, reply):
    """The answer in a small window beside the viewer."""
    top = tk.Toplevel(window)
    top.title("Beamtime Assistant — next positions")
    text = tk.Text(top, width=90, height=26, font=("TkFixedFont", 9), wrap="word")
    text.tag_configure("error", foreground="#c00000")
    text.tag_configure("note", foreground="#555555")
    if reply.get("ok", True) and not reply.get("error"):
        text.insert("end", (reply.get("summary") or "") + "\n\n", "note")
        text.insert("end", reply.get("text") or "")
    else:
        text.insert("end", reply.get("error") or "no answer", "error")
    text.configure(state="disabled")
    text.pack(fill="both", expand=True)
    ttk.Button(top, text="Close", command=top.destroy).pack(anchor="e", padx=6, pady=4)
    return reply


def _path(window):
    return getattr(window.data, "path", None) or ""


def _entry(window):
    return getattr(window.data, "entry", None)


def goto_cursor(window):
    panel = window.spatial
    if panel.cursor is None:
        return show_reply(window, {"ok": False, "error": "Put the cursor of the spatial map on the point first."})
    x, y = panel.cursor
    return show_reply(window, ask("goto", path=_path(window), entry=_entry(window), x=float(x), y=float(y)))


def cursor_to_axis(window):
    panel = window.panel
    if panel.cursor is None:
        return show_reply(window, {"ok": False, "error": "Put the contour's cursor on the point first."})
    return show_reply(window, ask("axis", path=_path(window), entry=_entry(window),
                                  cursor=[float(panel.cursor[0]), float(panel.cursor[1])]))


class LineDialog(tk.Toplevel):
    """Line -> SRn: a line of the contour, from the cursor (first point) to a second point, or at an angle."""

    def __init__(self, window):
        tk.Toplevel.__init__(self, window)
        self.window = window
        self.title("Line → SRn")
        x, y = window.panel.cursor or (0.0, 0.0)
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="A line along a high-symmetry direction of the contour (e.g. Γ-K), in the "
                              "contour's own coordinates (deg). First point: the cursor (click the contour to "
                              "move it). Second point: typed, or the angle of the line.",
                  wraplength=460, justify="left").grid(row=0, column=0, columnspan=4, sticky="w")
        self.vars = {}
        for row, (key, text, value) in enumerate((("x1", "point 1  x", x), ("y1", "y", y), ("x2", "point 2  x", ""),
                                                  ("y2", "y", ""), ("angle", "or angle of the line (deg)", "")), 1):
            ttk.Label(frame, text=text).grid(row=row, column=0, sticky="e", padx=4, pady=2)
            var = tk.StringVar(value="" if value == "" else "%.4f" % value)
            ttk.Entry(frame, textvariable=var, width=12).grid(row=row, column=1, sticky="w")
            self.vars[key] = var
        self.across = tk.BooleanVar(value=False)
        ttk.Radiobutton(frame, text="Turn the line along the slit", variable=self.across, value=False).grid(
            row=6, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(frame, text="Turn the line across the slit", variable=self.across, value=True).grid(
            row=7, column=0, columnspan=2, sticky="w")
        self.message = ttk.Label(frame, text="", foreground="#c00000", wraplength=460)
        self.message.grid(row=8, column=0, columnspan=4, sticky="w")
        ttk.Button(frame, text="Ask the Beamtime Assistant", command=self.send).grid(row=9, column=0, columnspan=2,
                                                                                    sticky="w", pady=6)

    def points(self):
        import math

        def number(key):
            text = self.vars[key].get().strip()
            return float(text) if text else None
        x1, y1, x2, y2, angle = (number(k) for k in ("x1", "y1", "x2", "y2", "angle"))
        if x1 is None or y1 is None:
            raise ValueError("point 1 is needed")
        if x2 is not None and y2 is not None:
            if abs(x2 - x1) + abs(y2 - y1) < 1e-9:
                raise ValueError("the two points are the same")
            return (x1, y1), (x2, y2)
        if angle is None:
            raise ValueError("give point 2, or the angle of the line")
        a = math.radians(angle)
        return (x1, y1), (x1 + math.cos(a), y1 + math.sin(a))

    def send(self):
        try:
            p1, p2 = self.points()
        except ValueError as exc:
            self.message.configure(text=str(exc))
            return
        self.destroy()
        show_reply(self.window, ask("direction", path=_path(self.window), entry=_entry(self.window), p1=list(p1),
                                    p2=list(p2), across=bool(self.across.get())))


def add_buttons(window):
    """The buttons of one viewer window (a row of their own above its top row); none for other windows."""
    from tkviewer import viewers
    kind = type(window).__name__
    if kind not in ("SpatialScanWindow", "ContourWindow") and not isinstance(window, viewers.ContourWindow):
        return []
    row = tk.Frame(window)
    row.pack(side="top", fill="x", before=window.top)
    tk.Label(row, text="Beamtime Assistant:", fg="#8a4b00", font=("TkDefaultFont", 9, "bold")).pack(side="left",
                                                                                                    padx=4)
    buttons = []
    if kind == "SpatialScanWindow":
        buttons.append(ttk.Button(row, text="Go to the cursor ▶", command=lambda: goto_cursor(window)))
    else:
        buttons.append(ttk.Button(row, text="Line → SRn…", command=lambda: LineDialog(window)))
        buttons.append(ttk.Button(row, text="Cursor → lens axis", command=lambda: cursor_to_axis(window)))
    for b in buttons:
        b.pack(side="left", padx=3, pady=2)
    window.beamline_buttons = buttons
    return buttons


def install():
    """Give the SPEM and map windows their buttons (called at start-up when BTA_WORKBENCH is set)."""
    from tkviewer import viewers
    for cls in (viewers.SpatialScanWindow, viewers.ContourWindow):
        if getattr(cls, "_beamline_installed", False):
            continue
        original = cls.__init__

        def init(self, *args, _original=original, **kwargs):
            _original(self, *args, **kwargs)
            try:
                add_buttons(self)
            except Exception:                           # noqa: BLE001 (a button must never stop a window)
                import traceback
                traceback.print_exc()
        cls.__init__ = init
        cls._beamline_installed = True
