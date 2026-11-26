# -*- coding: utf-8 -*-
"""
The Data acquisition program (Data_Acquisition.pyw / .sh; srv12 version: Tk): its own process, with
its own Gateway, poller and scan engine. Nothing is shared with the main panel.

Its launcher window has eight push buttons; each opens its own window:
    1 Analyser (GenAcqTE.vi, ui/analyser_page.py)   2 Map/Cut Scan   3 Photon Energy Scan   4 SPEM
    5 Focus Scan   6 Beamline Alignment   7 Custom scan (user)   8 Data storage
and a ninth, Data viewer, which starts the ARPES viewer with its live window (ui/viewer.py).

A window reads its devices only while it is open; closing the launcher closes them all.
"""
import json
import os
import tkinter as tk
from tkinter import filedialog, ttk

from acquisition.engine import ScanError
from widgets import style, tkutil
from widgets.base import Scope
from widgets.controls import AtkButton, CommandButton, set_control
from widgets.indicators import StateChip, ValueField

from .scan_page import RunPanel, ScanPage, close_viewer, data_destination, open_viewer
from .windows import BaseWindow, confirm_close, panel_card

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDING_MANAGER = "storage/management/recordingmanager.1"
TAB_ORDER = ["map_cut", "photon_energy", "spem", "focus", "beamline_alignment"]
# The four measurements that drive the analyser: only ONE of their windows can be open at a time.
EXCLUSIVE = ["map_cut", "photon_energy", "spem", "focus"]


def summary_of(scan_id, params):
    """One line describing a step of the scan list."""
    def number(key):
        return params.get(key) if params.get(key) not in (None, "") else "?"
    if scan_id == "map_cut":
        regions = [r for r in params.get("regions", []) if r.get("enabled")]
        positions = [p for p in params.get("positions", []) if p.get("enabled")]
        return "%d position(s) x %d region(s); DeflX %s" % (len(positions), len(regions), ", ".join(
            "%s..%s step %s" % (r.get("deflx_from"), r.get("deflx_to"), r.get("deflx_step")) for r in regions))
    if scan_id == "photon_energy":
        return "hv %s .. %s eV, step %s; %d region(s)" % (number("hv_start"), number("hv_end"), number("hv_step"),
                                                         len([r for r in params.get("regions", []) if r.get("enabled")]))
    if scan_id == "spem":
        return "%s image: X %s..%s step %s  x  Y %s..%s step %s; %s s" % (
            params.get("mode"), number("x_from"), number("x_to"), number("x_step"),
            number("y_from"), number("y_to"), number("y_step"), number("dwell_s"))
    if scan_id == "focus":
        return "%s: X %s..%s step %s  x  %s %s..%s step %s; %s s" % (
            params.get("optic"), number("x_from"), number("x_to"), number("x_step"),
            params.get("y_axis"), number("y_from"), number("y_to"), number("y_step"), number("dwell_s"))
    if scan_id == "set_beam":
        parts = []
        if params.get("energy") not in (None, ""):
            parts.append("energy %s eV" % params["energy"])
        if params.get("polarisation"):
            parts.append("polarisation %s" % params["polarisation"])
        return ", ".join(parts)
    return ""


class QueuePage(tk.Frame):
    """Custom scan (user): an editor of a list of scans, run in order."""

    def __init__(self, parent, ctx, window):
        tk.Frame.__init__(self, parent, background=style.BG, padx=14, pady=10)
        self.ctx, self.window_, self.manager = ctx, window, ctx.scans
        self.scope = Scope(ctx.gateway, ctx.poller, window, self)
        self.items = window.queue_items                 # the list lives in the launcher
        self.titles = {s["id"]: s["title"] for s in self.manager.describe()}
        tkutil.label(self, "A list of measurements to run one after the other, in the order of the list. 'Add ...' "
                     "opens the window of that measurement: set it up there, then press 'Add these settings to the "
                     "custom scan list' in that window; it is recorded here as the next step. If a step fails or "
                     "is stopped, the remaining steps are not run.", "pageSub", wraplength=1300).pack(anchor="w")
        self.run = RunPanel(self, "custom", "the scan list", ctx, self.scope,
                            lambda dry: self.manager.start_queue(self.items, dry_run=dry), summary=self._summary)
        self.run.pack(fill="x", pady=8)
        adds = tk.Frame(self, background=style.BG)
        adds.pack(fill="x")
        for scan_id in EXCLUSIVE:
            button = tkutil.button(adds, "Add %s..." % self.titles[scan_id],
                                   lambda sid=scan_id: self.window_.open_key(sid), "command")
            tkutil.tip(button, "Opens the %s window to set it up; its button 'Add these settings to the custom scan "
                       "list' records it here" % self.titles[scan_id])
            button.pack(side="left", padx=(0, 6))
        tkutil.button(adds, "Add photon energy / polarisation...", self.add_beam, "command").pack(side="left")
        self.table = ttk.Treeview(self, columns=("n", "scan", "params", "points"), show="headings", height=12,
                                  selectmode="browse")
        for column, text, width in (("n", "#", 40), ("scan", "Scan", 180), ("params", "Parameters", 820),
                                    ("points", "Points", 70)):
            self.table.heading(column, text=text)
            self.table.column(column, width=width, stretch=column == "params")
        self.table.tag_configure("problem", foreground="#dc2626")
        self.table.pack(fill="both", expand=True, pady=6)
        edits = tk.Frame(self, background=style.BG)
        edits.pack(fill="x")
        for text, slot in (("Move up", lambda: self.move(-1)), ("Move down", lambda: self.move(1)),
                           ("Remove", self.remove), ("Clear list", self.clear),
                           ("Send back to its window", self.to_tab),
                           ("Save list...", self.save), ("Load list...", self.load)):
            tkutil.button(edits, text, slot).pack(side="left", padx=(0, 4))
        self.info = tkutil.label(self, "", "muted")
        self.info.pack(anchor="w")
        self._fill()
        if getattr(ctx, "bind_viewer", True):
            open_viewer(self, ctx, ("custom", "Custom scan (user)"))

    def _summary(self):
        lines = ["%d step(s), run in this order:" % len(self.items)]
        for number, item in enumerate(self.items, 1):
            lines.append("   %d:  %s  -  %s" % (number, self.titles.get(item["scan"], item["scan"]),
                                               summary_of(item["scan"], item["parameters"])))
        lines.append(data_destination(self.manager))
        warnings = self.manager.beam_warnings(self.items)
        return "\n".join(warnings + [""] + lines if warnings else lines)

    def _check(self, item):
        scan = self.manager.scans[item["scan"]]
        try:
            return scan.count(scan.clean(item["parameters"], self.manager.config)), ""
        except ScanError as exc:
            return 0, str(exc)

    def current_row(self):
        selection = self.table.selection()
        return self.table.index(selection[0]) if selection else -1

    def _fill(self, select=None):
        self.table.delete(*self.table.get_children())
        total, problems = 0, 0
        for row, item in enumerate(self.items):
            points, problem = self._check(item)
            total += points
            problems += bool(problem)
            iid = self.table.insert("", "end", values=(
                row + 1, self.titles.get(item["scan"], item["scan"]),
                problem or summary_of(item["scan"], item["parameters"]), str(points) if not problem else "!"),
                tags=("problem",) if problem else ())
            if select == row:
                self.table.selection_set(iid)
        self.info.configure(text="%d step(s), %d points%s" % (
            len(self.items), total, ",  %d step(s) with a problem (in red)" % problems if problems else ""))

    def refresh(self):
        self._fill()

    def add_beam(self):
        spec = self.manager.config.get("polarisation", {})
        accepted = ";  ".join("%s (%s): %s" % (und, u.get("device"), ", ".join("%s %d" % kv for kv in
                                                                                u.get("values", {}).items()))
                              for und, u in spec.get("undulators", {}).items())
        note = ("Energy: %s/%s.\nPolarisation: attribute '%s' of the undulator in use (selected in the Beamline "
                "window). %s.\nWriting it has NOT been tried from this program yet." % (
                    self.manager.config["photon_energy"]["device"], self.manager.config["photon_energy"]["attribute"],
                    spec.get("attribute"), accepted))
        energy = tkutil.ask_text(self, "Photon energy / polarisation",
                                 "Photon energy (eV, empty = unchanged)\n\n" + note)
        if energy is None:
            return
        polarisation = tkutil.ask_text(self, "Photon energy / polarisation",
                                       "Polarisation (name or number, empty = unchanged)\n\n" + note)
        if polarisation is None:
            return
        item = {"scan": "set_beam", "parameters": {"energy": energy.strip(), "polarisation": polarisation.strip()}}
        _points, problem = self._check(item)
        if problem:
            tkutil.warning(self, "Photon energy / polarisation", problem)
            return
        tag = "Step %d " % (len(self.items) + 1)
        warnings = [w for w in self.manager.beam_warnings(self.items + [item])
                    if w.startswith(tag) or len(self.items) == 0]
        if warnings and not tkutil.ask_yes_no(self, "Photon energy / polarisation",
                                              "\n\n".join(warnings) + "\n\nAdd this step anyway?"):
            return
        self.items.append(item)
        self._fill()

    def move(self, delta):
        row = self.current_row()
        target = row + delta
        if 0 <= row < len(self.items) and 0 <= target < len(self.items):
            self.items[row], self.items[target] = self.items[target], self.items[row]
            self._fill(select=target)

    def remove(self):
        row = self.current_row()
        if 0 <= row < len(self.items):
            del self.items[row]
            self._fill()

    def clear(self):
        del self.items[:]
        self._fill()

    def to_tab(self):
        row = self.current_row()
        if not 0 <= row < len(self.items) or self.items[row]["scan"] == "set_beam":
            return
        page = self.window_.ensure_page(self.items[row]["scan"])
        if page is not None:
            page.form.set_values(self.items[row]["parameters"])

    def save(self):
        path = filedialog.asksaveasfilename(parent=self, title="Save scan list", initialfile="scan_list.json",
                                            filetypes=[("JSON", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"type": "antares-scan-list", "steps": self.items}, fh, indent=1)

    def load(self, path=None):
        path = path or filedialog.askopenfilename(parent=self, title="Load scan list", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            steps = content["steps"]
            unknown = [s["scan"] for s in steps if s["scan"] not in self.manager.scans]
            if unknown:
                raise ValueError("unknown scan(s): %s" % ", ".join(unknown))
            self.items[:] = [{"scan": s["scan"], "parameters": s.get("parameters", {})} for s in steps]
            self._fill()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            tkutil.warning(self, "Load scan list", "Cannot use this file:\n%s" % exc)

    def release(self):
        if getattr(self.ctx, "bind_viewer", True):
            close_viewer("custom")
        self.run.release()
        self.scope.release()


class RecordingPage(tk.Frame):
    """Data storage: the RecordingManager, as the Data Storage window of the COOX main screen."""

    def __init__(self, parent, ctx, window):
        tk.Frame.__init__(self, parent, background=style.BG, padx=14, pady=10)
        self.ctx, self.manager = ctx, ctx.scans
        self.scope = scope = Scope(ctx.gateway, ctx.poller, window, self)
        tkutil.label(self, "The SOLEIL data storage of the beamline (device %s): the same information as the Data "
                     "Storage window opened from the COOX main screen. The NeXus (.nxs) files are written on the "
                     "storage server by the recorder devices; this program only sends the recording commands "
                     "(StartRecording, NewFile, RecordDefaultList, RecordPostAcqList, EndRecording) when the switch "
                     "below is on. NOT yet verified on the beamline. Whatever the switch says, every scan is also "
                     "saved as a JSON file in scan_results/." % RECORDING_MANAGER, "note",
                     wraplength=1300).pack(fill="x")
        self.direct = self.manager.mode()["storage"] == "local"
        if self.direct:
            tkutil.label(self, "acquisition_mode = direct: the scans of this program do NOT use the data storage "
                         "below; they save their data on this PC in %s. The page still shows the RecordingManager "
                         "(read only for the scans)." % self.manager.mode()["local_storage"]["folder"], "warn",
                         wraplength=1300).pack(fill="x", pady=(6, 0))

        def line(box, text, device, attribute, kind="string", editable=True):
            holder = tk.Frame(box, background=style.CARD)
            holder.pack(fill="x", pady=1)
            tkutil.label(holder, text, "rowName", "%s / %s" % (device, attribute), width=22).pack(side="left")
            field = ValueField(holder, device, attribute, scope, kind, width=40)
            field.pack(side="left", fill="x", expand=True)
            if editable:
                set_control(holder, field, scope).pack(side="left", padx=4)

        def state(box, text, device, atk=True):
            holder = tk.Frame(box, background=style.CARD)
            holder.pack(fill="x", pady=1)
            tkutil.label(holder, text, "rowName", device, width=22).pack(side="left")
            StateChip(holder, device, scope).pack(side="left")
            if atk:
                AtkButton(holder, device, scope).pack(side="right")

        manager = RECORDING_MANAGER
        chain = tkutil.card(self, padx=14, pady=8)
        chain.pack(fill="x", pady=8)
        tkutil.label(chain, "ANTARES", "section").pack(side="left", padx=(0, 10))
        for device in [manager] + self._chain_devices():
            holder = tk.Frame(chain, background=style.CARD)
            holder.pack(side="left", padx=6)
            tkutil.label(holder, device.rsplit("/", 1)[-1], "rowName", device, anchor="center").pack()
            StateChip(holder, device, scope, width=14).pack()
        AtkButton(chain, manager, scope).pack(side="right")

        row = tk.Frame(self, background=style.BG)
        row.pack(fill="x")
        box = tkutil.card(row, padx=14, pady=10)
        box.pack(side="left", fill="both", expand=True, padx=(0, 12), anchor="n")
        tkutil.label(box, "Data storage", "section").pack(anchor="w")
        line(box, "Storage facility path", manager, "storageProjectPath", editable=False)
        line(box, "Spool path", manager, "spoolProjectPath", editable=False)
        line(box, "Sub directory", manager, "dataSubDirectory")
        line(box, "Root file name", manager, "rootFileName")
        line(box, "Last recorded file", manager, "lastFileName", editable=False)
        line(box, "Current file", manager, "currentFileName", editable=False)
        line(box, "Acquisition name", manager, "acqName")
        line(box, "Last start time", manager, "startTime", editable=False)
        line(box, "Recording configuration", manager, "currentRecordingConfiguration", editable=False)

        side = tk.Frame(row, background=style.BG)
        side.pack(side="left", fill="both", expand=True, anchor="n")
        box = tkutil.card(side, padx=14, pady=10)
        box.pack(fill="x", pady=(0, 10))
        tkutil.label(box, "Project and counters", "section").pack(anchor="w")
        line(box, "Project", manager, "projectCode", editable=False)
        projects = self.manager.config.get("recording", {}).get("project_manager")
        if projects:
            line(box, "Expiration", projects, "expiration", editable=False)
        line(box, "Recording now", manager, "recording", kind="bool", editable=False)
        for text, attribute, command in (("File counter", "fileCounter", "ResetFileCounter"),
                                         ("Session counter", "sessionCounter", "ResetSessionCounter"),
                                         ("User counter", "userCounter", "ResetUserCounter")):
            holder = tk.Frame(box, background=style.CARD)
            holder.pack(fill="x", pady=1)
            tkutil.label(holder, text, "rowName", "%s / %s" % (manager, attribute), width=22).pack(side="left")
            ValueField(holder, manager, attribute, scope, "number").pack(side="left", fill="x", expand=True)
            CommandButton(holder, manager, {"name": command, "label": "Reset", "argument": False,
                                            "confirm": "Reset the %s of the data storage?" % text.lower()},
                          scope).pack(side="left", padx=4)

        box = tkutil.card(side, padx=14, pady=10)
        box.pack(fill="x")
        tkutil.label(box, "Recording by the scans of this program", "section").pack(anchor="w")
        self.record = tk.BooleanVar(value=self.manager.recording_enabled())
        check = tk.Checkbutton(box, text="Record the scans in NeXus through the RecordingManager",
                               variable=self.record, command=self._toggle, background=style.CARD,
                               activebackground=style.CARD, highlightthickness=0)
        check.pack(anchor="w")
        tkutil.set_enabled(check, not self.direct)
        self.record_check = check
        tkutil.label(box, "The switch holds until this program is closed; its start value is 'recording.enabled' "
                     "in config/acquisition.json. Only in the tango acquisition mode.", "muted",
                     wraplength=560).pack(anchor="w")
        mode = self.manager.mode()
        if not self.direct:
            rec = mode.get("recording", {})
            tkutil.label(box, "Cut of every point in the NeXus file: %s" % (
                "made by the ScanServer (scanserver.points_by)" if rec.get("points_by") == "scanserver" else
                "one entry per cut, %s after each cut (recording.per_point)" %
                (self.manager.config.get("recording", {}).get("per_point") or {}).get("command", "RecordDefaultList")
                if rec.get("per_point") else "NOT recorded (per_point off): metadata per region only"), "muted",
                wraplength=560).pack(anchor="w")
        scan_server = (self.manager.config.get("scanserver") or {}).get("device", "i12-m-c00/ex/scan.1")
        state(box, "ScanServer", scan_server)
        line(box, "Scan total time", scan_server, "scanDuration", editable=False)
        line(box, "Scan remaining", scan_server, "scanRemainingTime", editable=False)
        state(box, "MBS analyser" + (" (TCP)" if self.direct else ""),
              self.manager.config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs"), atk=not self.direct)

        box = tkutil.card(self, padx=14, pady=10)
        box.pack(fill="x", pady=(10, 0))
        tkutil.label(box, "Experimental frame", "section").pack(anchor="w")
        line(box, "Type", manager, "experimentalType")
        line(box, "Experimental conditions", manager, "experimentalConditions")
        line(box, "Sample", manager, "sampleConditions")
        tkutil.label(box, "Not rebuilt here: Choose project, recording configuration editor, Apply of the session / "
                     "user counters, the tabs RecordingManager, TangoRecorder, File systems monitoring, Devices "
                     "read errors, Recording Reports, Recording definitions. Use the ATK button above, or the "
                     "Data Storage window of COOX, for these.", "muted", wraplength=1300).pack(anchor="w")

    def _chain_devices(self):
        listed = self.manager.config.get("recording", {}).get("chain")
        if listed:
            return list(listed)
        find = getattr(self.ctx.gateway.backend, "find_devices", None)
        found = []
        if find is None:
            return found
        for member in ("tangorecorder.1", "fsmonitor.1", "filetransfer.1"):
            try:
                names = find("*/*/%s" % member)
            except Exception:
                names = []
            if names:
                found.append(names[0])
        return found

    def _toggle(self):
        flag = bool(self.record.get())
        if not self.manager.set_recording(flag):
            self.record.set(False)
            return
        self.ctx.gateway.log_action("RECORDING through the RecordingManager set to %s" % flag)

    def release(self):
        self.scope.release()


def mode_banner_text(mode):
    """(text, warning?) of the acquisition mode line of the launcher window."""
    if mode["storage"] == "local":
        text = ("Acquisition mode: DIRECT  -  GenAcqTE.vi through its TCP server %s:%s (no Tango for the analyser); "
                "data saved on this PC in %s." % (mode["direct"]["host"], mode["direct"]["ports"].get("command", 1234),
                                                   mode["local_storage"]["folder"]))
    else:
        rec = mode.get("recording", {})
        text = ("Acquisition mode: TANGO (as COOX)  -  GenAcqTE.vi = Tango device %s; data recorded on the server "
                "(RecordingManager, NeXus) when recording is on - now %s." % (
                    mode["analyser_device"], "ON" if rec.get("enabled") else "off"))
    text += "  Change: 'acquisition_mode' in config/acquisition.json, then restart this program."
    a1 = mode.get("a1soft") or {}
    warning = False
    if a1.get("matches_mode") is False:
        warning = True
        text += ("\nWARNING: %s says *TangoInstance %s, so GenAcqTE.vi starts its %s interface; this mode needs %s. "
                 "Change it there and restart GenAcqTE.vi." % (a1.get("file"), a1.get("tango_instance"),
                                                               a1.get("interface"), mode["a1soft_interface_needed"]))
    if not mode.get("verified"):
        text += "  (This mode is not verified on the beamline yet.)"
    return text, warning


class AcquisitionWindow(BaseWindow):
    """The launcher of the Data acquisition program: push buttons, each opens its own window (a child:
    closing this window closes them). The parameters typed in a scan window are kept when it is closed
    and come back when it is opened again (until the program is closed)."""

    def __init__(self, ctx):
        BaseWindow.__init__(self, ctx, "Data acquisition", "acquisition", None, standalone=True)
        self.schemas = {s["id"]: s for s in ctx.scans.describe()}
        self.entries = [("@analyser", "Analyser (GenAcqTE.vi)", "The MBS analyser program as on its front panel: "
                         "region parameters, deflectors, detector window and parameters, scales, Start / Stop, "
                         "and the image E vs K. Compare it with LabVIEW; Set here.")]
        self.entries += [(sid, self.schemas[sid]["title"], self.schemas[sid]["description"]) for sid in TAB_ORDER]
        self.entries += [("@custom", "Custom scan (user)", "A list of scans (Map/Cut, Photon energy, SPEM, photon "
                          "energy / polarisation) run one after the other."),
                         ("@recording", "Data storage", "The SOLEIL data storage (RecordingManager): paths, sub "
                          "directory, file names, counters, experimental frame; NeXus recording switch."),
                         ("@viewer", "Data viewer", "The ARPES viewer with its live window: progress, log and the "
                          "cut of every point of the running scan, the map / SPEM image as it grows; running or "
                          "saved scans go into its list for its tools (k conversion, Fermi edge...).")]
        self.keys = [e[0] for e in self.entries if e[0] != "@viewer"]
        self.saved = {}
        self.queue_items = []
        self.cards, self.titles_by_key, self.buttons = {}, {}, {}
        page = tk.Frame(self.holder, background=style.BG, padx=18, pady=14)
        page.pack(fill="both", expand=True)
        tkutil.label(page, "Each button opens its own window. Closing this window closes them all. Only one of the "
                     "four analyser measurements (Map/Cut, Photon Energy, SPEM, Focus) can be open at a time: "
                     "opening another one closes the first (its settings are kept).", "pageSub",
                     wraplength=1300).pack(anchor="w")
        self.mode_banner = self._mode_banner(page)
        self.mode_banner.pack(fill="x", pady=8)
        holder = tk.Frame(page, background=style.BG)
        holder.pack(fill="x")
        for index, (key, title, text) in enumerate(self.entries):
            facts = "analyser measurement" if key in EXCLUSIVE else (
                "Tango only" if key == "beamline_alignment" else ("separate program" if key == "@viewer" else (
                    "compare with LabVIEW" if key == "@analyser" else "")))
            card, button = panel_card(holder, title, text, facts, "Open", 330, 170)
            button.configure(command=lambda k=key: self.open_key(k))
            self.buttons[key] = button
            self.cards[key] = card
            self.titles_by_key[key] = title
            card.grid(row=index // 4, column=index % 4, padx=(0, 12), pady=(0, 12), sticky="nw")
        line = tkutil.card(page, padx=14, pady=10)
        line.pack(fill="x")
        self.state = tkutil.label(line, "No scan running", "cardTitle", wraplength=1100)
        self.state.pack(side="left", fill="x", expand=True)
        self.stop = tkutil.button(line, "STOP SCAN", ctx.scans.stop, "stop")
        tkutil.tip(self.stop, "Stops the running scan or scan list, whichever window started it")
        self.stop.pack(side="right")
        self.geometry("1420x820")
        self.locked_reason = ""
        self.beamline_scan = None
        self.launcher_scope = None
        if ctx.gateway.backend.name != "simulation":
            self.launcher_scope = Scope(ctx.gateway, ctx.poller, self, self)
            device = (ctx.scans.config.get("scanserver") or {}).get("device", "i12-m-c00/ex/scan.1")
            self.launcher_scope.watch_state(device, self._beamline_state)
        ctx.event_listeners.append(self._on_event)
        self._show(ctx.scans.status())

    # ---- one scan at a time ----------------------------------------------------
    def _beamline_state(self, payload):
        busy = bool(payload.get("ok")) and payload.get("state") in ("MOVING", "RUNNING")
        new = ("ScanServer %s" % payload.get("state")) if busy else None
        if new != self.beamline_scan:
            self.beamline_scan = new
            self._show(self.ctx.scans.status())

    def running_keys(self, status):
        busy = status["state"] in ("running", "paused", "stopping")
        if not busy and not self.beamline_scan:
            return None
        keep = {"@analyser", "@recording", "@viewer"}
        if busy:
            scan = status.get("scan")
            if scan in TAB_ORDER:
                keep.add(scan)
            elif scan == "custom":
                keep.add("@custom")
            else:
                keep.update(k for k in EXCLUSIVE if "acq:" + k in self.ctx.windows)
        return keep

    def _lock_cards(self, status):
        keep = self.running_keys(status)
        busy = status["state"] in ("running", "paused", "stopping")
        if busy:
            what = self.schemas.get(status.get("scan"), {}).get("title") or (
                "the custom scan list" if status.get("scan") == "custom" else "an analyser test run")
            why = "%s is running in this program" % what
        else:
            why = "a scan runs on the beamline (%s, e.g. started from COOX): follow it in the Data viewer" \
                  % self.beamline_scan
        for key, button in self.buttons.items():
            locked = keep is not None and key not in keep
            tkutil.set_enabled(button, not locked)
            tkutil.tip(button, "Locked: %s. Only its window and the settings (Analyser, Data storage, Data viewer) "
                       "can be opened until it ends." % why if locked else "")
        self.locked_reason = why if keep is not None else ""

    def is_locked(self, key):
        keep = self.running_keys(self.ctx.scans.status())
        return keep is not None and key not in keep

    # ---- the windows ----------------------------------------------------------
    def _factory(self, key):
        def build(window, holder):
            if key == "@custom":
                return QueuePage(holder, self.ctx, self)
            if key == "@recording":
                return RecordingPage(holder, self.ctx, window)
            if key == "@analyser":
                from .analyser_page import AnalyserPage
                return AnalyserPage(holder, self.ctx, window)
            page = ScanPage(holder, self.schemas[key], self.ctx, window, on_add=self.add_to_queue,
                            open_analyser=lambda: self.open_key("@analyser"))
            if key in self.saved:
                page.form.set_values(self.saved[key])
            release = page.release

            def keep_and_release():
                self.saved[key] = page.values()
                release()
            page.release = keep_and_release
            return page
        return build

    def add_to_queue(self, scan_id, values):
        """Called by 'Add these settings to the custom scan list' of a measurement window."""
        scan = self.ctx.scans.scans[scan_id]
        try:
            points = scan.count(scan.clean(values, self.ctx.scans.config))
            if points <= 0:
                raise ScanError("no point in this measurement (check the enabled rows and the ranges)")
        except ScanError as exc:
            tkutil.warning(self.ctx.windows.get("acq:" + scan_id) or self, "Custom scan list", "Not added: %s" % exc)
            return False
        self.queue_items.append({"scan": scan_id, "parameters": json.loads(json.dumps(values))})
        queue = self.open_key("@custom")
        if queue is not None and queue.page is not None:
            queue.page.refresh()
        source = self.ctx.windows.get("acq:" + scan_id)
        if source is not None:
            source.statusBar().showMessage("Added to the custom scan list as step %d (%d points)" % (
                len(self.queue_items), points), 8000)
        return True

    def _mode_banner(self, parent):
        try:
            text, warning = mode_banner_text(self.ctx.scans.mode())
        except Exception as exc:
            text, warning = "Acquisition mode not understood: %s" % exc, True
        return tkutil.label(parent, text, "warn" if warning else "note", wraplength=1300)

    def open_key(self, key):
        from .pages import make_window
        if self.is_locked(key):
            title = next((e[1] for e in self.entries if e[0] == key), key)
            self.statusBar().showMessage("%s cannot be opened now: %s." % (title, self.locked_reason), 10000)
            return self.ctx.windows.get("acq:" + key)
        if key == "@viewer":
            open_viewer(self, self.ctx)
            self.statusBar().showMessage("Data viewer: the ARPES viewer with its live window (brought to the front "
                                         "if already open)", 8000)
            return None
        if key in EXCLUSIVE and "acq:" + key not in self.ctx.windows:
            others = [k for k in EXCLUSIVE if k != key and "acq:" + k in self.ctx.windows]
            if others:
                status = self.ctx.scans.status()
                if self.ctx.scans.is_busy() and status["scan"] in others:
                    tkutil.info(self, "One measurement at a time",
                                "%s is running. Stop it, or wait for its end, before opening another analyser "
                                "measurement." % self.schemas[status["scan"]]["title"])
                    return self.ctx.windows["acq:" + status["scan"]]
                for other in others:
                    window = self.ctx.windows["acq:" + other]
                    window.force_close = True
                    window.close()
                self.statusBar().showMessage("%s was closed (its settings are kept): only one analyser measurement "
                                             "can be open at a time" % ", ".join(
                                                 self.schemas[o]["title"] for o in others), 10000)
        title = next(e[1] for e in self.entries if e[0] == key)
        return self.ctx.open_window("acq:" + key, lambda parent: make_window(
            self.ctx, title, self._factory(key), parent, width=1460, height=900,
            emergency=key not in ("@recording", "@analyser")), self)

    def ensure_page(self, key):
        window = self.open_key(key)
        return window.page if window is not None else None

    def show_scan(self, key):
        self.open_key(key)

    def page_of(self, key):
        window = self.ctx.windows.get("acq:" + key)
        return window.page if window is not None else None

    # ---- running scan ------------------------------------------------------------
    def _on_event(self, event, payload):
        if event != "point":
            self._show(payload)

    def _show(self, status):
        busy = status["state"] in ("running", "paused", "stopping")
        tkutil.set_enabled(self.stop, busy)
        self._lock_cards(status)
        if self.beamline_scan and not busy:
            self.state.configure(text="A scan runs on the beamline (%s, not started by this program, e.g. from COOX). "
                                 "The measurement windows are locked until it ends; follow it in the Data viewer "
                                 "('Follow the beamline scan')." % self.beamline_scan)
            return
        if status["scan"] is None:
            self.state.configure(text="No scan running")
            return
        title = self.schemas.get(status["scan"], {}).get("title", "Custom scan list")
        text = "%s: %s%s    %d / %d points" % (title, status["state"].upper(), "  (dry run)" if status["dry_run"] else "",
                                             status["done"], status["total"])
        if status.get("queue") and status["queue"]["index"]:
            text += "    step %d of %d (%s)" % (status["queue"]["index"], status["queue"]["count"],
                                                status["queue"]["title"])
        if not busy and status["message"]:
            text += "\n" + status["message"]
        if busy:
            text += "\nThe other measurement windows are locked until it ends (the settings stay open)."
        self.state.configure(text=text)

    def may_close(self):
        return confirm_close(self, self.ctx, "the Data acquisition program and all its windows")

    def release(self):
        if self._on_event in self.ctx.event_listeners:
            self.ctx.event_listeners.remove(self._on_event)
        if self.launcher_scope is not None:
            self.launcher_scope.release()
        self.header.release()
