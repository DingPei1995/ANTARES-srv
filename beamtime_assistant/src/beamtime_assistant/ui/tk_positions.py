"""Motor positions and Targets & positions on srv12 / srv11 (Tk). Upstream: ui/chamber.py.

Motor positions: Python Control's Main Chamber Positions panel (python_version/, Tk), opened in this process on a
gateway forced read only. The values come from one of two sources (configs/assistant.json,
"python_control": {"positions_from": "file" | "tango"}, or `--motors`):

* "tango" (default): the beamline itself through PyTango (Python Control's own backend), reading only;
* "file" (`--motors file`): the experiment info of the file looked at in ARPES viewer (`FileInfoBackend`).

The Undulator and Beamline optics buttons beside its title open Python Control's panels (same source).

Targets & positions (`PositionsWindow`): the target and its first position, and the answers to the buttons of
ARPES viewer's windows (Go to the cursor, Line -> SRn, Cursor -> lens axis, through `WorkbenchServer`): the next
positions, also written into the set-point fields of Motor positions (Set is refused: read only).

The AI assistant (agent window, approvals, MCP) is not shown on srv12 / srv11 until a local AI can be reached.
"""
import json
import os
import re
import secrets
import socket
import sys
import threading
import tkinter as tk
from tkinter import ttk

from ..data import dataset as dataset_module
from ..stage import navigate as nav
from .. import settings as settings_module

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
PYTHON_VERSION = os.path.join(REPO, "python_version")
TITLE = "Motor positions"
AXIS_KEYS = {"S-T": "st", "S-Z": "sz", "S-N": "sn", "S-Rn": "srn", "S-Rz": "srz", "PI X": "pix", "PI Y": "piy",
             "CAP S": "cps", "ZP S": "zps"}
ENV = "BTA_WORKBENCH"


# upstream ui/chamber.py, FileInfoBackend (converted for Python 3.6)
class FileInfoBackend:
    """A Python Control backend that reads the experiment info of one file (and never acts)."""
    name = "experiment info"
    host = "file"
    host_source = "file"
    writes_allowed = None

    def __init__(self, acquisition: 'dict', optic_axis: 'str'):
        self.map = {}
        for axis, spec in acquisition["motors"]["axes"].items():
            key = AXIS_KEYS.get(axis)
            if key:
                self.map[(spec["device"].lower(), spec["attribute"].lower())] = key
        pe = acquisition.get("photon_energy") or {}
        if pe.get("device"):
            self.map[(pe["device"].lower(), pe["attribute"].lower())] = "hv"
        self.optic_key = "cps" if optic_axis == "CAP S" else "zps"
        self.values: 'dict' = {}
        self.source = "no file yet"
        self.host = "experiment info of the file in ARPES viewer"

    def show(self, motors: 'dict', source: 'str') -> 'None':
        values = dict(motors)
        if "optic" in values:
            values.setdefault(self.optic_key, values["optic"])
        self.values, self.source = values, source
        self.host = "experiment info of " + os.path.basename(source)

    def _devices(self):
        return {d for (d, _a) in self.map}

    def read_state(self, device):
        d = str(device).lower()
        known = [k for (dev, _a), k in self.map.items() if dev == d and k in self.values]
        if known:
            return "ON", "[experiment info] %s" % self.source
        return "UNKNOWN", "not in the experiment info of %s" % self.source

    def read_attribute(self, device, attribute):
        key = self.map.get((str(device).lower(), str(attribute).lower()))
        value = self.values.get(key) if key else None
        return {"value": value, "quality": "VALID" if value is not None else "INVALID", "unit": "",
                "format": "%.4f", "label": attribute, "writable": True, "w_value": None}

    def list_attributes(self, device):
        return ["State", "Status"] + [a for (d, a) in self.map if d == str(device).lower()]

    def list_commands(self, device):
        return [("State", "DevVoid"), ("Status", "DevVoid")]

    def read_property(self, device, name):
        return ""

    def command(self, device, name, argument=None):
        raise RuntimeError("Display only: nothing is sent to the beamline.")

    def write_attribute(self, device, attribute, value):
        raise RuntimeError("Display only: nothing is sent to the beamline.")

    def release_idle(self, max_idle_s=60.0, keep=()):
        return 0

    def open_connections(self):
        return 0


def positions_source(settings):
    """Where Motor positions reads: "tango" (the beamline, the default on the servers) or "file" (experiment info
    of the file in ARPES viewer)."""
    source = str((settings.get("python_control") or {}).get("positions_from") or "tango").lower()
    if source not in ("file", "tango"):
        raise ValueError("python_control.positions_from must be 'file' or 'tango', not %r" % source)
    return source


def control_path(settings):
    return (settings.get("python_control") or {}).get("path") or PYTHON_VERSION


def html_to_text(html):
    """The result HTML (ui/results.py) as plain text: tables as aligned columns."""
    def table(match):
        rows = []
        for row in re.findall(r"<tr>(.*?)</tr>", match.group(0), re.S):
            rows.append([re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)])
        if not rows:
            return ""
        widths = [max(len(r[i]) if i < len(r) else 0 for r in rows) for i in range(max(len(r) for r in rows))]
        lines = ["  ".join(c.rjust(widths[i]) if i else c.ljust(widths[i]) for i, c in enumerate(r)) for r in rows]
        return "\n" + "\n".join(lines) + "\n"
    text = re.sub(r"<table.*?</table>", table, html, flags=re.S)
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").strip()


class Chamber(object):
    """Python Control's context on the file backend or on Tango (read only), and its Motor positions window."""

    def __init__(self, assistant, root):
        self.a = assistant
        path = control_path(assistant.settings)
        if path not in sys.path:
            sys.path.append(path)                       # Python Control's own top-level modules (config, ui ...)
        import compat36
        compat36.boot()
        from tango_access import gateway as gw_module
        from tango_access.gateway import Gateway
        from tango_access.interlock import Interlock
        from tango_access.poller import Poller
        from config import layout as layout_config
        from config import settings as pc_settings
        from ui.app import AppContext, _load_data
        gw_module.ROOT = assistant.work_path                    # its logs/ go to the work folder
        settings = pc_settings.DEFAULTS.copy()
        with open(os.path.join(path, "config", "settings.json"), "r", encoding="utf-8") as fh:
            settings.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
        settings.update(read_only=True, allow_unlock_in_ui=False, agent_control_enabled=False, api_enabled=False,
                        confirm_on_close=False)
        with open(os.path.join(path, "config", "acquisition.json"), "r", encoding="utf-8") as fh:
            acquisition = json.load(fh)
        self.map = {}
        for axis, spec in acquisition["motors"]["axes"].items():
            if AXIS_KEYS.get(axis):
                self.map[(spec["device"].lower(), spec["attribute"].lower())] = AXIS_KEYS[axis]
        pe = acquisition.get("photon_energy") or {}
        if pe.get("device"):
            self.map[(pe["device"].lower(), pe["attribute"].lower())] = "hv"
        self.optic_key = "cps" if assistant.beamline.optic_axis == "CAP S" else "zps"
        self.note = ""
        self.source = positions_source(assistant.settings)
        self.backend = None
        if self.source == "tango":
            try:
                from tango_access.backend_tango import TangoBackend
                t = assistant.settings["tango"]
                self.backend = TangoBackend(t.get("tango_host") or None, int(t.get("timeout_ms", 3000)))
            except Exception as exc:                     # noqa: BLE001 (no pytango, no TANGO_HOST ...)
                self.note = "Motor positions: Tango not available (%s); showing the experiment info of the file." % exc
                self.source = "file"
        if self.backend is None:
            self.backend = FileInfoBackend(acquisition, assistant.beamline.optic_axis)
        gateway = Gateway(self.backend, read_only=True, allow_unlock=False)
        gateway.interlock = Interlock(layout_config.load_layout_file().get("exclusive", {}),
                                      state_file=str(settings_module.CONFIGS / "state.json"))
        gateway.add_rule(gateway.interlock.blocked_reason)
        poller = Poller(gateway, 1.0, 4, 5.0, 60.0)
        self.ctx = AppContext(settings, _load_data(), gateway, poller, None, root)
        self.window = None

    def open(self):
        self.window = self.ctx.open_panel("chamber", None, standalone=True)
        self.window.title("ANTARES - " + TITLE)
        self.window.header.title.configure(text=TITLE)
        from widgets import tkutil
        for text, panel in (("Undulator", "source"), ("Beamline optics", "optics")):
            def factory(parent, t=text, p=panel):
                b = tkutil.button(parent, t, lambda: self.ctx.open_panel(p, self.window))
                tkutil.tip(b, "Python Control's %s panel (read from the same source)" % t)
                return b
            self.window.header.add_beside_title(factory)
        if self.note:
            self.window.statusBar().showMessage(self.note)
        return self.window

    def show(self):
        w = self.ctx.windows.get("panel:chamber")
        if w is None:
            return self.open()
        w.deiconify()
        w.lift()
        return w

    def ensure_open(self):
        if self.ctx.windows.get("panel:chamber") is None:
            self.open()

    def close_all(self):
        for w in list(self.ctx.windows.values()):
            try:
                w.force_close = True
                w.close()
            except Exception:                            # noqa: BLE001
                pass
        self.window = None
        self.ctx.poller.stop()

    def set_optic(self, axis):
        self.optic_key = "cps" if axis == "CAP S" else "zps"
        if self.source == "file":
            self.backend.optic_key = self.optic_key

    def current(self):
        """The positions now: the values of the file shown (file source), or read from Tango (read only)."""
        if self.source == "file":
            return dict(self.backend.values)
        out = {}
        by_key = {v: k for k, v in self.map.items()}
        for key in ("st", "sz", "sn", "srn", "srz", "pix", "piy", "hv", self.optic_key):
            dev_attr = by_key.get(key)
            if dev_attr is None:
                continue
            try:
                value = self.backend.read_attribute(*dev_attr)["value"]
            except Exception:                            # noqa: BLE001
                value = None
            if value is not None:
                out["optic" if key == self.optic_key else key] = float(value)
        return out

    def show_file(self, motors, source):
        if self.source == "file":
            self.backend.show(motors, source)
            self.ctx.poller.refresh_now()

    def fill_setpoints(self, target):
        """Write positions into the panel's set-point fields (highlighted); returns what was filled."""
        from widgets.controls import SetEntry
        from widgets import tkutil
        by_key = {v: k for k, v in self.map.items()}
        filled = []
        entries = []

        def walk(widget):
            if isinstance(widget, SetEntry):
                entries.append(widget)
            for child in widget.winfo_children():
                walk(child)
        for w in list(self.ctx.windows.values()):
            try:
                walk(w)
            except tk.TclError:
                pass
        for key, value in target.items():
            k = self.optic_key if key == "optic" else key
            dev_attr = by_key.get(k)
            if dev_attr is None or value is None:
                continue
            for entry in entries:
                if (entry.field.device.lower(), entry.field.attribute.lower()) == dev_attr:
                    entry.set_text("%.4f" % float(value))
                    entry.edit.configure(background="#fff3b0", disabledbackground="#fff3b0")
                    tkutil.tip(entry.edit, "Next position from the Beamtime Assistant (Set is refused while read "
                               "only)")
                    filled.append("%s %.4f" % (key, float(value)))
        return filled


class WorkbenchServer(object):
    """ARPES viewer's buttons -> the Beamtime Assistant (upstream ui/workbench_link.py, without Qt): one local TCP
    connection per request (127.0.0.1, a random port, a token), one JSON line each way. The request is answered in
    the window thread (`post`), the connection thread waits for it."""

    def __init__(self, handler, post):
        self.handler, self.post = handler, post
        self.token = secrets.token_hex(16)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.address = "127.0.0.1:%d:%s" % (self.port, self.token)
        os.environ[ENV] = self.address                   # ARPES viewer, started from the main panel, inherits it
        self._open = True
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while self._open:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            conn.settimeout(30)
            data = b""
            while b"\n" not in data:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            reply = self.answer(data.split(b"\n", 1)[0])
            conn.sendall(json.dumps(reply, default=str).encode("utf-8") + b"\n")
        except OSError:
            pass
        finally:
            conn.close()

    def answer(self, line):
        try:
            request = json.loads(line.decode("utf-8"))
        except ValueError:
            return {"ok": False, "error": "not a JSON request"}
        if not isinstance(request, dict) or request.get("token") != self.token:
            return {"ok": False, "error": "wrong token: this ARPES viewer was not started by this main panel"}
        done, out = threading.Event(), {}

        def run():
            try:
                out.update(self.handler({k: v for k, v in request.items() if k != "token"}))
                out.setdefault("ok", True)
            except Exception as exc:                     # noqa: BLE001
                out.update(ok=False, error=str(exc))
            done.set()
        self.post(run)
        if not done.wait(60):
            return {"ok": False, "error": "the Beamtime Assistant is busy (no answer within 60 s)"}
        return out

    def close(self):
        self._open = False
        try:
            self.sock.close()
        except OSError:
            pass
        if os.environ.get(ENV) == self.address:
            os.environ.pop(ENV, None)


class PositionsWindow(tk.Toplevel):
    """The Beamtime Assistant's own window: the target, its first position, the answers to ARPES viewer's
    buttons."""

    def __init__(self, parent, assistant, chamber):
        tk.Toplevel.__init__(self, parent)
        from widgets import style, tkutil
        self.tkutil = tkutil
        self.a, self.chamber = assistant, chamber
        self.last = None
        self.title("Beamtime Assistant — targets and next positions")
        self.configure(background=style.BG, padx=12, pady=10)
        self.protocol("WM_DELETE_WINDOW", self.withdraw)        # the main panel ends it
        row = tk.Frame(self, background=style.BG)
        row.pack(fill="x")
        tkutil.label(row, "Target", "bold").pack(side="left")
        self.target = ttk.Combobox(row, state="readonly", width=24)
        self.target.bind("<<ComboboxSelected>>", lambda _e: self.show_target())
        self.target.pack(side="left", padx=6, fill="x", expand=True)
        first = tkutil.button(row, "First position…", lambda: self.first_position(), "command")
        tkutil.tip(first, "SN and the optic first, then ST / SZ (piezo centred), then a PIX x PIY SPEM: SN from H if the "
                   "heights are accurate (as answered at Samples and devices done), else the SN set by eye")
        first.pack(side="left")
        self.about = tkutil.label(self, "", "plain", wraplength=620)
        self.about.pack(anchor="w", pady=(6, 4))
        tkutil.label(self, "Next: measure, look at the file in ARPES viewer, and ask from its windows: Go to the "
                     "cursor (SPEM window), Line → SRn and Cursor → lens axis (map window). The positions "
                     "appear here and in the set-point fields of Motor positions.", "note", wraplength=620).pack(
            fill="x")
        self.result = tk.Text(self, width=84, height=30, font=style.font("mono"), wrap="word", background="#ffffff")
        self.result.tag_configure("bold", font=style.font("monoBold"))
        self.result.tag_configure("note", foreground="#6b7280")
        self.result.tag_configure("error", foreground="#c00000")
        self.result.pack(fill="both", expand=True, pady=6)
        self.status = tkutil.label(self, "", "muted", wraplength=620)
        self.status.pack(anchor="w")
        self.geometry("680x820")
        self.refresh_targets()

    def show_result(self, note, html=None, error=None):
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        if note:
            self.result.insert("end", note + "\n\n", "note")
        if error:
            self.result.insert("end", error, "error")
        if html:
            self.result.insert("end", html_to_text(html))
        self.result.configure(state="disabled")

    def show_target(self):
        name = self.target.get()
        if not name:
            self.about.configure(text="No target: load the sample file in Samples & devices.")
            return
        sample = self.a.stage.sample_of(name)
        exact = getattr(self.a, "heights_exact", None)
        if sample.sn_checked is not None and not exact:
            sn = "SN from Set SN by eye (%.3f mm)" % sample.sn_checked
        elif exact:
            sn = "SN from H (heights accurate)"
        else:
            sn = "SN by eye: asked at First position…"
        self.about.configure(text="%s: H = %.3f mm; %s." % (sample.name, sample.height, sn))

    def refresh_targets(self):
        current = self.target.get()
        names = list(self.a.stage.target_names())
        self.target.configure(values=names)
        if current in names:
            self.target.set(current)
        elif names:
            self.target.set(names[0])
        else:
            self.target.set("")
        self.show_target()

    # ------------------------------------------------------------------ ARPES viewer's requests
    def handle(self, request):
        action = request.get("action")
        if action == "status":
            return {"backend": self.a.settings["backend"], "data_folder": self.a.data.path,
                    "summary": "Beamtime Assistant: connected."}
        if action == "viewer_closed":
            self.a.journal.add("viewer_closed")
            return {"summary": "ARPES viewer closed; the main panel stays open."}
        if action == "show":
            which = request.get("window")
            if which == "chamber":
                self.chamber.show()
            elif which == "positions":
                self.deiconify()
                self.lift()
            else:
                raise ValueError("no window %r" % which)
            return {"summary": "shown"}
        if action in ("goto", "direction", "axis"):
            return self.compute(action, request)
        raise ValueError("this request is not available on srv12 / srv11: %r" % action)

    def compute(self, what, request):
        """The next positions from a SPEM's cursor (goto), a line on a map (direction) or a map's cursor (axis)."""
        from .results import result_html
        path = request.get("path")
        if not path or not os.path.exists(path):
            raise ValueError("This window's data have no file (a computed dataset?): open the measured file.")
        if not getattr(self.a.exp, "session_loaded", False):
            raise ValueError("Load the sample file first: main panel, Samples & devices.")
        d = dataset_module.read(path)
        self.chamber.show_file(d.motors, path)
        stage = self.a.stage
        if what == "goto":
            r = nav.spem_goto(stage, d, float(request["x"]), float(request["y"]))
        elif what == "direction":
            r = nav.map_direction(stage, d, tuple(request["p1"]), tuple(request["p2"]),
                                  across=bool(request.get("across")))
        else:
            r = nav.map_point_to_centre(stage, d, *map(float, request["cursor"]))
        self.last = r
        self.chamber.ensure_open()
        filled = self.chamber.fill_setpoints(r["target_positions"])
        html = result_html(r)
        summary = ("From %s. Written into the set-point fields of Motor positions (highlighted); Set is refused while "
                   "read only." % os.path.basename(path) if filled else "From %s." % os.path.basename(path))
        self.show_result(summary, html)
        self.status.configure(text="ARPES viewer asked: %s (%s)" % (r.get("from", what), os.path.basename(path)))
        self.deiconify()
        self.lift()
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "file", "target_positions")})
        return {"html": html, "text": html_to_text(html), "summary": summary}

    def first_position(self, known=None, sn_by_eye=None):
        """The first positions of the target. SN from H if the heights are accurate, else the SN set by eye."""
        from .results import result_html
        name = self.target.get()
        if not name:
            self.tkutil.info(self, "First position", "Load the sample file first: main panel, Samples & devices.")
            return None
        stage = self.a.stage
        sample = stage.sample_of(name)
        if known is None:
            known = getattr(self.a, "heights_exact", None)
        if known is None:
            known = self.tkutil.ask_yes_no(
                self, "Sample height", "Is the height H = %.3f mm of %s known exactly (e.g. a wafer of known "
                "thickness)?\n\nYes: SN follows from H.\nNo: set SN by eye first." % (sample.height, sample.name))
        if not known and sn_by_eye is None:
            sn_by_eye = sample.sn_checked
        if not known and sn_by_eye is None:
            sn_by_eye = self.tkutil.ask_float(
                self, "SN set by eye", "At SRn ref, SRz 0, move SN until the sample's top surface is on the camera "
                "reference line (the analyser focal plane). SN read there (mm):", 0.0)
            if sn_by_eye is None:
                return None
        if known:
            sample.sn_checked = None
        pos = {k: v for k, v in self.chamber.current().items() if k in ("st", "sz", "sn", "srn", "srz", "pix",
                                                                           "piy", "optic", "hv")}
        if any(pos.get(k) is None for k in ("st", "sz", "sn", "srn", "srz")):
            m = stage.session._base_motors()
            pos.update(st=m.st, sz=m.sz, sn=m.sn, srn=m.srn, srz=m.srz, pix=m.pix, piy=m.piy)
        try:
            r = nav.start_plan(stage, name, pos, known, sn_by_eye)
        except Exception as exc:                                 # noqa: BLE001
            self.show_result("", error=str(exc))
            return None
        r["from"] = "start plan"
        self.last = r
        self.chamber.ensure_open()
        self.chamber.fill_setpoints(r["target_positions"])
        self.show_result("Written into the set-point fields of Motor positions (highlighted).", result_html(r))
        self.a.journal.add("navigation", **{k: v for k, v in r.items() if k in ("from", "target", "target_positions",
                                                                              "sn_source")})
        return r
