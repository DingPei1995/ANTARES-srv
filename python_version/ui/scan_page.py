# -*- coding: utf-8 -*-
"""
Pieces of the Data acquisition program (srv12 version: Tk).

RunPanel     the control bar: Start / Pause / Resume / STOP and one line of state. Start first shows
             the settings and asks whether they are complete. "Dry run" only in the test phase.
             Data, progress and log are shown by the Data viewer (the ARPES viewer in live mode,
             ui/viewer.py) that opens with the scan window and closes with it
AnalyserStrip  one read-only line with the analyser state and main settings, and a button to the
             Analyser page (ui/analyser_page.py)
ScanForm     the parameter form of one scan, built from its schema (acquisition/scans.py)
ScanPage     one window, from top to bottom: the control bar; AnalyserStrip; the box "Analyser
             Setting" (what the scan will send, and the test run); the stage as it is now; the
             stage / scan range part of the form
"""
import json
import os
import tkinter as tk
from tkinter import filedialog, ttk

from acquisition.engine import ScanError
from acquisition.scans import ANALYSER
from runtime import programs
from tango_access.gateway import ReadOnlyError
from widgets import style, tkutil
from widgets.base import Scope
from widgets.controls import AtkButton, StopButton, set_control
from widgets.gridtable import GridTable
from widgets.indicators import StateChip, ValueField

TEST_SCAN = "analyser_test"                # acquisition/scans.py, AnalyserTest
TEXT_ATTRIBUTES = ("acquisition", "lensmode", "passenergy")


def analyser_options(ctx):
    """Lists of the drop-downs: {"lens_mode": (values, editable), "pass_energy": (...)}.
    From the analyser itself (LMList, PEList) when it answers; else the fallback lists of
    config/acquisition.json, and the drop-down then also accepts a typed value."""
    cfg = ctx.scans.config.get("analyser", {})
    fallback = cfg.get("choices_fallback", {})
    out = {}
    for key, readback in (("lens_mode", "lens_modes"), ("pass_energy", "pass_energies")):
        values = []
        name = cfg.get("readbacks", {}).get(readback)
        if name and cfg.get("device") and ctx.gateway.backend.name != "simulation":
            try:
                raw = ctx.gateway.read_attribute(cfg["device"], name)["value"]
                if isinstance(raw, (list, tuple)):
                    values = [str(v).strip() for v in raw if str(v).strip()]
            except Exception:
                values = []
        out[key] = (values, False) if values else (list(fallback.get(key, [])), True)
    return out


def open_viewer(parent, ctx, bind=None):
    """Start the Data viewer program, or bring it to the front. bind = (id, title): the scan window that
    owns the viewer (the viewer shows its name and closes when close_viewer(id) is called)."""
    import logging
    from runtime import single_instance
    text = "%s|%s" % bind if bind else None
    try:
        if single_instance.ask("viewer", "bind:" + text if text else "show"):
            logging.getLogger("antares.viewer").info("Data viewer already running: message sent (%s)", text)
            return
        logging.getLogger("antares.viewer").info("Data viewer not running: started (%s)", text)
        programs.start("Data_Viewer.pyw", ["--bind=" + text] if text else [])
    except OSError as exc:
        tkutil.warning(parent, "Data viewer", "Could not start Data_Viewer.pyw:\n%s" % exc)


def close_viewer(ident):
    """The scan window `ident` is closed: its Data viewer closes too (if it is still bound to it)."""
    import logging
    from runtime import single_instance
    try:
        logging.getLogger("antares.viewer").info("scan window %s closed: its Data viewer is told", ident)
        single_instance.ask("viewer", "close:%s" % ident, timeout_ms=200)
    except Exception:
        pass


def data_destination(manager):
    """One or two lines for the Start confirmation: the acquisition mode and where the data go."""
    mode = manager.mode()
    if mode["storage"] == "local":
        return ("Acquisition mode DIRECT (GenAcqTE.vi through its TCP server, no Tango for the analyser).\n"
                "Data saved on this PC: %s (one full cut per point)" % mode["local_storage"]["folder"])
    text = "Acquisition mode TANGO (as COOX). "
    if manager.recording_enabled():
        rec = mode.get("recording", {})
        how = ("Map/Cut: the ScanServer makes the points and records them, as COOX; other scans: one NeXus "
               "entry per cut" if rec.get("points_by") == "scanserver"
               else "one NeXus entry per cut" if rec.get("per_point") else "metadata per region only")
        return text + "NeXus recording on the server through the RecordingManager: ON (%s)" % how
    return text + "NeXus recording: off (result saved as a JSON file in scan_results/)"


def show_dry_run(ctx):
    """The button "Dry run" belongs to the test phase: shown with the simulation backend, or when
    config/settings.json says "show_dry_run": true."""
    return ctx.gateway.backend.name == "simulation" or bool(ctx.settings.get("show_dry_run"))


def card(parent, title=None, **kw):
    frame = tkutil.card(parent, padx=kw.pop("padx", 12), pady=kw.pop("pady", 8))
    if title:
        tkutil.label(frame, title, kw.pop("kind", "section")).pack(anchor="w")
    return frame


class RunPanel(tk.Frame):
    """The control bar of a scan (or of the scan list): Start, Pause, Resume, STOP, and one line of
    state. "Dry run" is only present in the test phase (show_dry_run)."""

    def __init__(self, parent, scan_id, title, ctx, scope, launch, also=(), summary=None):
        """launch(dry_run) starts the scan; it may raise ReadOnlyError or ScanError.
        also: other scan ids shown by this panel (the analyser test run).
        summary(): text of the settings, shown in the confirmation window of Start."""
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=14, pady=8)
        self.scan_id, self.title, self.ctx, self.manager, self.launch = scan_id, title, ctx, ctx.scans, launch
        self.scan_ids, self.summary = (scan_id,) + tuple(also), summary
        bg = style.CARD
        tkutil.label(self, "Scan", "section").pack(side="left", padx=(0, 8))
        self.start = tkutil.button(self, "Start", lambda: self._launch(False), "go")
        tkutil.tip(self.start, "Shows the settings of the scan and asks for confirmation, then starts.")
        self.pause = tkutil.button(self, "Pause", self.manager.pause)
        self.resume = tkutil.button(self, "Resume", self.manager.resume)
        self.stop = tkutil.button(self, "STOP", self.manager.stop, "stop")
        tkutil.tip(self.stop, "Stops the scan loop and asks the analyser to stop. Axes stay where they are.")
        scope.register_control(self.start, "Start: moves axes and drives the analyser")
        for button in (self.start, self.pause, self.resume, self.stop):
            button.pack(side="left", padx=(0, 6))
        self.extra = tk.Frame(self, background=bg)
        self.extra.pack(side="left")
        self.dry = self.dry_list = None
        self.viewer = tkutil.button(self, "Data viewer", lambda: open_viewer(self, ctx, (scan_id, title)))
        tkutil.tip(self.viewer, "Brings the Data viewer of this window to the front (data, progress and log of "
                   "the scan): the ARPES viewer with its live window, a separate program with its own memory.")
        self.viewer.pack(side="right")
        if show_dry_run(ctx):                           # test phase only
            self.dry_list = tkutil.button(self, "Dry-run list", self._open_dry_list)
            tkutil.tip(self.dry_list, "Shows the list of every action of the last dry run "
                       "(scan_results/_dry_run/actions.txt)")
            self.dry_list.pack(side="right", padx=(0, 6))
            self.dry = tkutil.button(self, "Dry run", lambda: self._launch(True))
            tkutil.tip(self.dry, "Test: lists every action this scan would do. Nothing is sent, and the Data "
                       "viewer keeps showing the last real scan.")
            self.dry.pack(side="right", padx=(0, 6))
        self.state = tkutil.label(self, "idle", "cardTitle", wraplength=520)
        self.state.pack(side="left", fill="x", expand=True, padx=8)
        ctx.event_listeners.append(self._on_event)
        self.show_status(self.manager.status())

    def _open_dry_list(self):
        path = self.manager.dry_run_list()
        if not path:
            tkutil.info(self, "Dry-run list", "No dry run has been made yet.")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            tkutil.info(self, "Dry-run list", "The list is in\n%s\n(%s)" % (path, exc))
            return
        top = tk.Toplevel(self)
        top.title("Dry-run list - %s" % path)
        box = tk.Text(top, font=style.font("mono"), wrap="none", width=130, height=40)
        box.insert("1.0", text)
        box.configure(state="disabled")
        box.pack(fill="both", expand=True)

    def add(self, widget_factory):
        """One more widget in the bar, after STOP (e.g. the output name). widget_factory(parent)."""
        widget = widget_factory(self.extra)
        widget.pack(side="left", padx=(6, 0))
        return widget

    def _launch(self, dry_run):
        if not dry_run:
            real = self.ctx.gateway.backend.name != "simulation"
            try:
                settings = self.summary() if self.summary is not None else ""
            except Exception as exc:
                settings = "(the settings could not be listed: %s)" % exc
            answer = tkutil.ask_choice(
                self, "Start %s" % self.title,
                "Are all the settings complete?\n\nStart %s%s.\nThis moves axes and drives the analyser.\n\n%s" % (
                    self.title, " on the REAL beamline" if real else " (simulated)", settings),
                ["Settings complete: start", "Go back"], default=1)
            if answer != "Settings complete: start":
                return
        try:
            self.launch(dry_run)
        except ReadOnlyError as exc:
            tkutil.info(self, "Read-only mode", str(exc))
        except ScanError as exc:
            tkutil.warning(self, "Not started", str(exc))

    def _on_event(self, event, payload):
        if event != "point":                            # the points are drawn by the Data viewer program
            self.show_status(payload)

    def show_status(self, status):
        mine = status["scan"] in self.scan_ids
        busy = status["state"] in ("running", "paused", "stopping")
        if self.dry is not None:
            tkutil.set_enabled(self.dry, not busy)
            tkutil.set_enabled(self.dry_list, not (busy and status.get("dry_run")) and
                               self.manager.dry_run_list() is not None)
        tkutil.set_enabled(self.start, not busy and not self.ctx.gateway.read_only)
        tkutil.set_enabled(self.pause, busy and mine and status["state"] == "running")
        tkutil.set_enabled(self.resume, busy and mine and status["state"] == "paused")
        tkutil.set_enabled(self.stop, busy)
        if not mine:
            self.state.configure(text="idle" if not busy else "another scan is running (%s)" % status["scan"])
            return
        text = status["state"].upper() + ("  (dry run)" if status["dry_run"] else "")
        if status["scan"] == TEST_SCAN and status["scan"] != self.scan_id:
            text += "  analyser test run, nothing saved"
        if status.get("queue") and status["queue"]["index"]:
            text += "    step %d of %d: %s" % (status["queue"]["index"], status["queue"]["count"],
                                               status["queue"]["title"])
        if busy:
            text += "    %d of %d points" % (status["done"], max(1, status["total"]))
        elif status["message"]:
            text += "    " + status["message"].splitlines()[0]
        self.state.configure(text=text)
        tkutil.tip(self.state, status["message"])

    def release(self):
        if self._on_event in self.ctx.event_listeners:
            self.ctx.event_listeners.remove(self._on_event)


def settings_text(schema, values, limit=1400):
    """The settings of a scan form as text, for the confirmation window of Start."""
    lines = []
    for table in schema["tables"]:
        rows = values.get(table["key"]) or []
        lines.append("%s:" % table["label"].split(".")[0].split("(")[0].strip())
        shown = 0
        for number, row in enumerate(rows, 1):
            if "enabled" in row and not row["enabled"]:
                continue
            mode = str(row.get("mode") or "").lower()
            parts = []
            for column in table["columns"]:
                value = row.get(column["key"])
                if column["key"] == "enabled" or value in (None, ""):
                    continue
                if column.get("modes") and mode and mode not in column["modes"]:
                    continue
                parts.append("%s %s" % (column["label"], value))
            lines.append("   %d:  %s" % (number, ",  ".join(parts) or "(empty: nothing moves)"))
            shown += 1
        if not shown:
            lines.append("   (no row switched on)")
    for field in schema["fields"]:
        value = values.get(field["key"])
        if value in (None, ""):
            continue
        lines.append("%s: %s" % (field["label"].split("(")[0].strip(), "yes" if value is True else
                                 ("no" if value is False else value)))
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n..."


class ScanForm(tk.Frame):
    """The parameters of one scan. Groups: the fields and tables that share a "group" are in one box.
    options: lists of the "option" drop-downs (analyser_options). detached: groups whose box is built
    but not placed here (self.boxes[name], children of `detached_parent`): the page places them."""

    def __init__(self, parent, schema, options=None, detached=(), detached_parent=None):
        tk.Frame.__init__(self, parent, background=style.BG)
        self.schema, self.options = schema, options or {}
        self.inputs, self.tables = {}, {}
        self.table_buttons = {}
        boxes, grids = {}, {}
        order = []
        for item in schema["fields"] + schema["tables"]:
            name = item.get("group") or "Parameters"
            if name not in order:
                order.append(name)

        def box_of(name):
            if name not in boxes:
                holder = detached_parent if (name in detached and detached_parent is not None) else self
                boxes[name] = card(holder, name, kind="cardTitle")
            return boxes[name]

        for name in order:                              # boxes in the order of the schema
            box_of(name)
        for table in schema["tables"]:                  # tables first inside their box
            box = box_of(table.get("group") or "Parameters")
            tkutil.label(box, table["label"], "muted", background=style.CARD, wraplength=1100).pack(anchor="w")
            key = table["key"]
            widget = GridTable(box, table["columns"], combo=self._combo, max_rows=table.get("max_rows", 100),
                               on_change=lambda r, k, key=key: self._shade_row(key, r) if k == "mode" else None)
            widget.pack(anchor="w", fill="x", pady=(2, 2))
            self.tables[key] = (table, widget)
            for row in table.get("default_rows", [{}]):
                self.add_row(key, row)
            buttons = tk.Frame(box, background=style.CARD)
            buttons.pack(anchor="w")
            tkutil.button(buttons, "Add row", lambda k=key: self.add_row(k, {})).pack(side="left", padx=(0, 4))
            tkutil.button(buttons, "Remove last row", widget.remove_last).pack(side="left")
            self.table_buttons[key] = buttons
        for field in schema["fields"]:
            name = field.get("group") or "Parameters"
            box = box_of(name)
            if name not in grids:
                grids[name] = tk.Frame(box, background=style.CARD)
                grids[name].pack(anchor="w", fill="x", pady=(4, 0))
                grids[name]._cells = 0
            grid = grids[name]
            if field["type"] == "bool":
                var = tk.BooleanVar(value=bool(field.get("default")))
                widget = tk.Checkbutton(grid, variable=var, background=style.CARD, activebackground=style.CARD,
                                        highlightthickness=0)
            elif field["type"] == "choice":
                var = None
                widget = ttk.Combobox(grid, values=list(field["choices"]), state="readonly", width=14)
                widget.set(str(field.get("default")))
                if field.get("sets"):
                    widget.bind("<<ComboboxSelected>>", lambda _e, f=field, w=widget: self._apply_sets(f, w.get()))
            elif field["type"] == "option":
                var = None
                widget = self._combo(field, field.get("default"), grid)
            else:
                var = tk.StringVar(value="" if field.get("default") is None else str(field["default"]))
                widget = tk.Entry(grid, textvariable=var, width=16, relief="solid", borderwidth=1,
                                  highlightthickness=0, font=style.font("mono"))
            self.inputs[field["key"]] = (field, widget, var)
            wide = len(field["label"]) > 30 or field.get("help")
            cell = grid._cells
            if wide and cell % 3:
                cell += 3 - cell % 3
            row, col = cell // 3, (cell % 3) * 2
            tkutil.label(grid, field["label"], background=style.CARD).grid(row=row, column=col, sticky="w",
                                                                         padx=(0, 6), pady=2)
            if wide:
                widget.grid(row=row, column=col + 1, sticky="w", pady=2)
                if field.get("help"):
                    tkutil.label(grid, field["help"], "muted", background=style.CARD, wraplength=640).grid(
                        row=row, column=col + 2, columnspan=4, sticky="w", padx=6)
                cell += 3
            else:
                widget.grid(row=row, column=col + 1, sticky="w", pady=2, padx=(0, 14))
                cell += 1
            grid._cells = cell
        self.boxes = boxes
        for name in order:
            if name not in detached:
                boxes[name].pack(fill="x", pady=(0, 8))
        files = tk.Frame(self, background=style.BG)
        files.pack(anchor="w")
        tkutil.button(files, "Save parameters...", self._save).pack(side="left", padx=(0, 4))
        tkutil.button(files, "Load parameters...", self._load).pack(side="left")

    def _apply_sets(self, field, text):
        for key, value in (field["sets"].get(text) or {}).items():
            if key not in self.inputs or value is None:
                continue
            spec, widget, var = self.inputs[key]
            if isinstance(widget, ttk.Combobox):
                widget.set(str(value))
            elif var is not None:
                var.set("%g" % value if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value))

    # ---- drop-downs ("option") ------------------------------------------
    def _combo(self, spec, value, parent):
        """Drop-down of a field or of a table cell. spec["choices"]: fixed list; spec["options"]: a list of
        self.options (from the analyser)."""
        if spec.get("choices"):
            items, editable = list(spec["choices"]), False
        else:
            items, editable = self.options.get(spec.get("options"), ([], True))
        combo = ttk.Combobox(parent, values=list(items), state="normal" if editable else "readonly", width=11)
        combo._editable = bool(editable)
        self._select(combo, value)
        return combo

    @staticmethod
    def _select(combo, value):
        text = "" if value is None else str(value).strip()
        if not text:
            return
        items = list(combo.cget("values") or ())
        for item in items:
            if str(item).lower() == text.lower():
                combo.set(item)
                return
        combo.configure(values=items + [text])          # a saved value the list does not offer: kept, visible
        combo.set(text)

    def _shade_row(self, key, row):
        """Grey and lock the cells that the acquisition mode of this row does not use."""
        table, widget = self.tables[key]
        columns = [c["key"] for c in table["columns"]]
        if "mode" not in columns or row < 0:
            return
        mode_text = widget.get(row, "mode")
        mode = mode_text.lower()
        for column in table["columns"]:
            if column.get("modes"):
                widget.set_usable(row, column["key"], mode in column["modes"],
                                  "Not used in %s mode" % (mode_text or "this"))

    def current_row(self, key):
        """(row number from 1, values of that row) of the selected row of a table; the first row if none
        is selected; (0, None) for an empty table."""
        widget = self.tables[key][1]
        if widget.row_count() == 0:
            return 0, None
        row = widget.current_row()
        return row + 1, self.values()[key][row]

    def add_row(self, key, values):
        table, widget = self.tables[key]
        values = dict(values)
        columns = [c["key"] for c in table["columns"]]
        if "mode" in columns and "mode" not in values and "swept" in values:      # files saved before
            values["mode"] = "Swept" if values["swept"] in (True, "true", "True", 1) else "Fixed"
        if not widget.add_row(values):
            return False
        self._shade_row(key, widget.row_count() - 1)
        return True

    def values(self):
        out = {}
        for key, (field, widget, var) in self.inputs.items():
            if field["type"] == "bool":
                out[key] = bool(var.get())
            elif field["type"] in ("choice", "option"):
                out[key] = widget.get().strip()
            else:
                out[key] = var.get().strip()
        for key, (table, widget) in self.tables.items():
            out[key] = widget.values()
        return out

    def set_values(self, values):
        for key, (field, widget, var) in self.inputs.items():
            if key not in values:
                continue
            if field["type"] == "bool":
                var.set(bool(values[key]))
            elif field["type"] == "choice":
                widget.set(str(values[key]))
            elif field["type"] == "option":
                self._select(widget, values[key])
            else:
                var.set("" if values[key] is None else str(values[key]))
        for key, (table, widget) in self.tables.items():
            if key in values:
                widget.clear()
                for row in values[key]:
                    self.add_row(key, row)

    def set_field(self, key, value):
        if key in self.inputs and self.inputs[key][2] is not None:
            self.inputs[key][2].set(str(value))

    def _save(self):
        path = filedialog.asksaveasfilename(parent=self, title="Save parameters",
                                            initialfile="%s.json" % self.schema["id"],
                                            filetypes=[("JSON", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"scan": self.schema["id"], "parameters": self.values()}, fh, indent=1)

    def _load(self):
        path = filedialog.askopenfilename(parent=self, title="Load parameters", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                content = json.load(fh)
            self.set_values(content.get("parameters", content))
        except (OSError, ValueError) as exc:
            tkutil.warning(self, "Load parameters", "Cannot read this file:\n%s" % exc)


class Monitor(tk.Frame):
    """Live read-backs of a scan window, compact: name | state | read value unit | [new value + Set] | [ATK].
    rows: [(name, device, attribute, editable)], or a text for a heading. columns: how many of these
    blocks side by side (the rows fill one column after the other)."""

    def __init__(self, parent, title, rows, scope, stop=None, columns=1):
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=12, pady=5)
        bg = style.CARD
        self.fields = {}
        self.head = tk.Frame(self, background=bg)
        self.head.pack(fill="x")
        tkutil.label(self.head, title, "cardTitle").pack(side="left")
        if stop:
            StopButton(self.head, stop, [], scope).pack(side="right")
        grid = tk.Frame(self, background=bg)
        grid.pack(fill="x", anchor="w")
        items = list(rows)
        columns = max(1, min(columns, len(items)))
        per_column = -(-len(items) // columns)
        for index, row in enumerate(items):
            line, base = index % per_column, 7 * (index // per_column)
            if isinstance(row, str):
                tkutil.label(grid, row, "badge").grid(row=line, column=base, columnspan=6, sticky="w")
                continue
            name, device, attribute, editable = row
            tkutil.label(grid, name, "rowName", "%s / %s" % (device, attribute), anchor="e").grid(
                row=line, column=base, sticky="e", padx=(0, 4), pady=1)
            StateChip(grid, device, scope, width=8).grid(row=line, column=base + 1, padx=2)
            unit = tkutil.label(grid, "", "muted")
            field = ValueField(grid, device, attribute, scope, "number", unit, width=11)
            self.fields[name] = field
            field.grid(row=line, column=base + 2, padx=2)
            unit.grid(row=line, column=base + 3, sticky="w")
            if editable:
                set_control(grid, field, scope).grid(row=line, column=base + 4, padx=2)
                AtkButton(grid, device, scope).grid(row=line, column=base + 5, padx=2)
            grid.columnconfigure(base + 6, minsize=14)
        self.body = self

    def value(self, name):
        payload = self.fields[name].payload or {}
        value = payload.get("value") if payload.get("ok") else None
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class AnalyserStrip(tk.Frame):
    """One line at the top of every analyser scan window: the analyser state and its main settings, read
    only (analyser.status_row of config/acquisition.json), and a button to the Analyser page."""

    def __init__(self, parent, config, scope, open_page=None):
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=12, pady=5)
        bg = style.CARD
        cfg = config.get("analyser", {})
        device = cfg.get("device", "")
        head = tk.Frame(self, background=bg)
        head.pack(fill="x")
        tkutil.label(head, "Analyser now", "cardTitle", device).pack(side="left")
        StateChip(head, device, scope).pack(side="left", padx=6)
        tkutil.label(head, "read only here; settings, detector, deflectors and the E vs K image: Analyser page",
                     "muted").pack(side="left")
        self.open_button = tkutil.button(head, "Open the Analyser page", open_page)
        tkutil.tip(self.open_button, "GenAcqTE.vi as on its front panel: every value, Set, Start / Stop, image")
        tkutil.set_enabled(self.open_button, open_page is not None)
        self.open_button.pack(side="right")
        entries = list(cfg.get("status_row", {}).items())
        if entries:
            now = tk.Frame(self, background=bg)
            now.pack(fill="x", anchor="w", pady=(4, 0))
            per_line = -(-len(entries) // 2) if len(entries) > 5 else len(entries)
            for index, (caption, attribute) in enumerate(entries):
                line, col = index // per_line, 2 * (index % per_line)
                tkutil.label(now, caption, "rowName", "%s / %s" % (device, attribute), anchor="e").grid(
                    row=line, column=col, sticky="e", padx=(8, 4), pady=1)
                kind = "string" if attribute.lower() in TEXT_ATTRIBUTES else "number"
                ValueField(now, device, attribute, scope, kind, width=12).grid(row=line, column=col + 1, sticky="w")


class ScanPage(tk.Frame):
    def __init__(self, parent, schema, ctx, navigator, on_add=None, open_analyser=None):
        """on_add(scan id, values): called by the button "Add to the custom scan list".
        open_analyser(): opens the Analyser page (button of the analyser line)."""
        tk.Frame.__init__(self, parent, background=style.BG, padx=14, pady=10)
        self.schema, self.ctx, self.manager = schema, ctx, ctx.scans
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        tkutil.label(self, schema["description"], "pageSub", wraplength=1380).pack(anchor="w")
        tkutil.label(self, "Rebuilt from the COOX screen %s as a Python step scan (order of the Passerelle sequence "
                     "where it was available); not yet run on the beamline. Use Dry run first: it lists every "
                     "action and sends nothing." % schema["coox_screen"], "note", wraplength=1380).pack(
            fill="x", pady=6)
        analyser = bool(schema.get("uses_analyser"))
        self.run = RunPanel(self, schema["id"], schema["title"], ctx, self.scope,
                            lambda dry: self.manager.start(schema["id"], self.form.values(), dry_run=dry),
                            also=(TEST_SCAN,) if analyser else (), summary=self._summary)
        recorder = self.manager.config.get("recording", {}).get("device")
        mode = self.manager.mode()
        if mode["storage"] == "local":                  # direct mode: no RecordingManager, files on this PC
            folder = mode["local_storage"]["folder"]
            self.run.add(lambda p: tkutil.label(p, "Data on this PC", "rowName", "acquisition_mode = direct: every "
                                                "cut is written in full to %s/<date>/<scan>_<time>/" % folder))
            self.run.add(lambda p: tkutil.label(p, folder, "muted", folder))
        elif recorder:
            tip = ("Read from %s. The name is fixed: root file name (the sample, set with the project in "
                   "'Data storage') followed by the start time of the measurement." % recorder)
            self.run.add(lambda p: tkutil.label(p, "NeXus file", "rowName", tip))
            self.nexus_name = self.run.add(lambda p: ValueField(p, recorder, "fileName", self.scope, "string",
                                                                width=26))
        self.run.pack(fill="x", pady=(0, 8))
        self.analyser_panel = None
        if analyser:
            self.analyser_panel = AnalyserStrip(self, self.manager.config, self.scope, open_analyser)
            self.analyser_panel.pack(fill="x", pady=(0, 8))
        holder = tk.Frame(self, background=style.BG)    # the analyser box goes here (detached from the form)
        holder.pack(fill="x")
        self.monitors = []
        monitor_holder = tk.Frame(self, background=style.BG)
        monitor_holder.pack(fill="x")
        self.form = ScanForm(self, schema, analyser_options(ctx) if analyser else None, detached=(ANALYSER,),
                             detached_parent=holder)
        if ANALYSER in self.form.boxes:
            self._analyser_box(self.form.boxes[ANALYSER]).pack(fill="x", pady=(0, 8))
        for monitor in self._monitors(monitor_holder):
            self.monitors.append(monitor)
            monitor.pack(fill="x", pady=(0, 8))
        self.form.pack(fill="x")
        if on_add is not None and schema.get("in_queue"):
            add = tkutil.button(self, "Add these settings to the custom scan list",
                                lambda: on_add(schema["id"], self.form.values()), "command")
            tkutil.tip(add, "Records this measurement, with the settings above, as the next step of the list of "
                       "'Custom scan (user)'. Nothing is started.")
            add.configure(pady=6)
            add.pack(anchor="w", pady=8)
            self.add_button = add
        self.viewer_id = schema["id"]
        if getattr(ctx, "bind_viewer", True):
            open_viewer(self, ctx, (self.viewer_id, schema["title"]))

    def _summary(self):
        text = settings_text(self.schema, self.form.values())
        warnings = self.manager.beam_warnings([{"scan": self.schema["id"], "parameters": self.form.values()}])
        if warnings:
            text = "\n".join(warnings) + "\n\n" + text
        text += "\n" + data_destination(self.manager)
        if self.schema.get("uses_analyser"):
            text += "\nDetector window, slices, DeflY: as they are now on the analyser (Analyser page)."
        return text

    # ---- the box "Analyser Setting": what the scan sends ---------------------
    def _analyser_box(self, box):
        """Adds to the analyser box of the form a line of help (top) and the test run (bottom)."""
        device = self.manager.config.get("analyser", {}).get("device", "")
        first = box.winfo_children()[1] if len(box.winfo_children()) > 1 else None
        hint = tkutil.label(box, "Settings sent by the scan. White cells can be filled; grey cells are not used in "
                            "the mode of that row." if self.form.tables.get("regions") else
                            "Settings sent by the scan (fixed mode).", "muted", background=style.CARD)
        if first is not None:
            hint.pack(anchor="w", before=first)
        else:
            hint.pack(anchor="w")
        row = tk.Frame(box, background=style.CARD)
        row.pack(fill="x", pady=(6, 0))
        tkutil.label(row, "Test run without saving", "cardTitle").pack(side="left")
        start = tkutil.button(row, "Start test", self._test_start, "go")
        stop = tkutil.button(row, "Stop test", self.manager.stop, "stop")
        tkutil.tip(start, "Sends the analyser settings and makes ONE acquisition. No axis moves, nothing is "
                   "recorded, no result file. The spectrum is shown by the Data viewer.")
        tkutil.tip(stop, "Stops the test run: the analyser is asked to stop.")
        self.scope.register_control(start, "Test run: sends the settings to the analyser and starts one "
                                    "acquisition", device)
        start.pack(side="left", padx=6)
        stop.pack(side="left")
        self.test_start, self.test_stop = start, stop
        self.test_note = tkutil.label(row, "", "muted", wraplength=700)
        self.test_note.pack(side="left", padx=8)
        if "regions" in self.form.tables:
            self.form.tables["regions"][1].on_current = lambda _r: self._test_text()
        self._test_text()
        return box

    def _test_text(self):
        if "regions" in self.form.tables:
            number, _ = self.form.current_row("regions")
            self.test_note.configure(text="Uses row %d of the energy regions (click a row to choose it); its "
                                     "sample position and DeflX range are not used." % number if number
                                     else "Add an energy region first.")
        else:
            self.test_note.configure(text="Uses the lens mode, pass energy, centre energy, number of scans and "
                                     "integration time of this form, in fixed mode.")

    def _test_params(self):
        keys = ("mode", "lens_mode", "pass_energy", "low_energy", "high_energy", "energy_step", "fix_energy",
                "step_time_ms", "n_scans")
        if "regions" in self.form.tables:
            number, region = self.form.current_row("regions")
            if region is None:
                return None, ""
            return {k: region.get(k) for k in keys}, "row %d of the energy regions" % number
        values = self.form.values()
        try:
            step_time = float(str(values.get("dwell_s") or "").replace(",", ".")) * 1000.0
        except ValueError:
            step_time = ""
        return {"mode": "Fixed", "lens_mode": values.get("lens_mode"), "pass_energy": values.get("pass_energy"),
                "fix_energy": values.get("fix_energy"), "n_scans": values.get("n_scans"),
                "step_time_ms": step_time}, "the fixed-mode settings of this form"

    def _test_start(self):
        params, source = self._test_params()
        if params is None:
            tkutil.info(self, "Test run", "Add an energy region first.")
            return
        mode = str(params.get("mode") or "")
        energy = "%s .. %s eV, step %s" % (params.get("low_energy"), params.get("high_energy"),
                                           params.get("energy_step")) if mode.lower() == "swept" \
            else "centre %s eV" % params.get("fix_energy")
        real = self.ctx.gateway.backend.name != "simulation"
        if not tkutil.ask_yes_no(
                self, "Test run without saving",
                "Send these settings to the analyser%s and make ONE acquisition?\n\n"
                "%s:\n%s, %s, lens mode %s, pass energy %s,\nstep time %s ms x %s scan(s)\n\n"
                "No axis moves. Nothing is recorded or saved. The spectrum is shown by the Data viewer." % (
                    " on the REAL beamline" if real else " (simulated)", source, mode, energy,
                    params.get("lens_mode"), params.get("pass_energy"), params.get("step_time_ms"),
                    params.get("n_scans"))):
            return
        try:
            self.manager.start(TEST_SCAN, params)
            open_viewer(self, self.ctx, (self.viewer_id, self.schema["title"]))
        except ReadOnlyError as exc:
            tkutil.info(self, "Read-only mode", str(exc))
        except ScanError as exc:
            tkutil.warning(self, "Not started", str(exc))

    # ---- live read-backs, per scan ---------------------------------------
    def _axis_rows(self, names, editable=False):
        axes = self.manager.config["motors"]["axes"]
        return [(n, axes[n]["device"], axes[n]["attribute"], editable) for n in names if n in axes]

    def _monitors(self, parent):
        cfg, sid, scope = self.manager.config, self.schema["id"], self.scope
        mon = cfg.get("monitors", {})
        out = []
        sample_stop = {"device": "i12-m-cx1/ex/sample-statecomposer", "command": "StopAll", "label": "STOP SAMPLE"}
        if sid in ("map_cut", "spem"):
            rows = self._axis_rows(["S-N", "S-T", "S-Z", "S-Rz", "S-Rn", "PI X", "PI Y", "PI Z"])
            monitor = Monitor(parent, "Sample stage now", rows, scope, sample_stop, columns=4)
            if sid == "map_cut":
                button = tkutil.button(monitor.head, "Add the current position to the table",
                                       lambda: self._add_position(monitor))
                tkutil.tip(button, "Adds a row to 'Sample positions' with the current S-N, S-Z, S-T, PI X, PI Y")
                button.pack(side="right", padx=8)
            out.insert(0, monitor)
        elif sid == "photon_energy":
            rows = [(mon[k]["label"], mon[k]["device"], mon[k]["attribute"], False)
                    for k in ("photon_energy", "mono_energy") if k in mon]
            monitor = Monitor(parent, "Photon energy now (Source and Beamline optics panels)", rows, scope, columns=2)
            chosen = ctx_undulator(self.ctx)
            tkutil.label(monitor, "Undulator in use (Undulator panel): %s. The scan writes %s/%s, which moves "
                         "the monochromator and this undulator together." % (
                             chosen or "not selected", cfg["photon_energy"]["device"],
                             cfg["photon_energy"]["attribute"]), "muted", wraplength=1200).pack(anchor="w")
            tkutil.button(monitor, "hv initial = current beamline energy",
                          lambda: self._use_energy(monitor, rows[0][0])).pack(anchor="w", pady=(2, 0))
            out.append(monitor)
        elif sid == "focus":
            out.append(Monitor(parent, "Positions now", self._axis_rows(["ZP S", "CAP S", "S-Z", "PI X", "PI Y"]),
                               scope, sample_stop, columns=5))
        elif sid == "beamline_alignment":
            axes, diodes = cfg["motors"]["axes"], cfg["diodes"]
            m1 = Monitor(parent, "M1 motors", [("M1A", axes["M1A"]["device"], axes["M1A"]["attribute"], True),
                                               ("M1 (A+B+C)", "i12-m-c02/op/mir1-mt_rz.1", "position", True)], scope,
                         {"device": "i12-m-c02/op/mir1-statecomposer", "command": "StopAll", "label": "STOP M1"},
                         columns=2)
            tkutil.label(m1, "COOX reference:  M1ABC 16379 (HU256) / -27277 (HU60);   standard M1A 14525 "
                         "(HU256) / 17192 (HU60).", "muted").pack(anchor="w")
            out.append(m1)
            rows = ["Diode current"]
            rows += [("Diode %s" % k, v["device"], v["attribute"], False) for k, v in diodes.items()
                     if isinstance(v, dict)]
            rows += ["Diode position",
                     ("Position C05", "i12-m-c05/dt/diode.1-mt_tz.1", "position", True),
                     ("Position CX0", "i12-m-cx0/dt/xbpm_diode.1-mt_ts.1", "position", True)]
            diode = Monitor(parent, "Photodiodes", rows, scope, columns=2)
            tkutil.label(diode, "COOX reference, diode on the beam:  C05 = 0;   CX0 = -135000.", "muted").pack(
                anchor="w")
            out.append(diode)
        return out

    def _add_position(self, monitor):
        values = {"enabled": True}
        for key in ("S-N", "S-Z", "S-T", "PI X", "PI Y"):
            if key in monitor.fields and monitor.value(key) is not None:
                values[key] = "%.6g" % monitor.value(key)
        if len(values) == 1:
            tkutil.info(self, "Sample position", "The current position could not be read yet.")
        elif not self.form.add_row("positions", values):
            tkutil.info(self, "Sample position", "The table is full.")

    def _use_energy(self, monitor, name):
        value = monitor.value(name)
        if value is None:
            tkutil.info(self, "Photon energy", "The current energy could not be read yet.")
        else:
            self.form.set_field("hv_start", "%.6g" % value)

    def values(self):
        return self.form.values()

    def release(self):
        if getattr(self.ctx, "bind_viewer", True):
            close_viewer(self.viewer_id)
        self.run.release()
        self.scope.release()


def ctx_undulator(ctx):
    interlock = ctx.gateway.interlock
    return interlock.selected("undulator") if interlock and "undulator" in interlock.groups else None
