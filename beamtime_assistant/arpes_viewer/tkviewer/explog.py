"""
tkviewer/explog.py
==================
The experiment log (the Datasets box: **Log format...** and **Auto Exp. log**), in Tk, after ARPES viewer's
ui/panels/explog.py.

* **Log format...** -- set the log up, once: its folder and file name, the separator and decimal mark, and
  its columns. A dataset of the main list is the reference and its fields are listed (the file name, the
  kind and the scanned ranges worked out from the data, then every metadata field and motor position, each
  with its value there): a click ticks a field (a column) or unticks it; the columns can be renamed
  (double-click), put in order, and told when a scanned axis's range stands in for the value. Pointing it
  at a log that already exists shows that log's format; saving a changed format rewrites the log under its
  new header. *Keep recording* logs every file added to the main list from then on.
* **Auto Exp. log** -- the selected datasets' records added to the log, in its format, after its last
  record; with nothing selected, files chosen on disk are logged (every dataset in them).

The work is ARPES viewer's ``tools.output.explog`` (converted); the settings are kept beside this program's
(``~/.arpes_viewer_srv``).
"""
import os
import traceback

import tkinter as tk
from tkinter import filedialog, ttk

from arpes_viewer.tools.output import explog as EL
from tkviewer import tkbase as T

TITLE = "Experiment log"
TICK, NO_TICK = "\u2611", "\u2610"


def excel_conventions():
    """``(separator, decimal mark)`` for a CSV: the servers run Linux, where Excel's Windows list separator
    cannot be read; a comma and a point (choose others in Log format... when the log is opened in a Excel set
    to a decimal comma)."""
    return ",", "."


def _describe(delimiter):
    return {",": "comma", ";": "semicolon", "\t": "tab"}.get(delimiter, delimiter)


class ExpLogFormatWindow(tk.Toplevel):
    """``entries()`` lists the main list as ``[(key, row text), ...]``; ``load(key)`` reads one as
    ``(data, record)``; ``selected()`` is the list's selection, as keys. ``self.saved`` once Save format
    worked; ``self.keep_recording`` the tick."""

    def __init__(self, parent, *, entries, load, selected, folder="", keep_recording=False, system=None):
        tk.Toplevel.__init__(self, parent)
        self.title("Exp. log format")
        self.geometry("1040x780")
        self._entries, self._load, self._selected = entries, load, selected
        self.system = system or excel_conventions()
        self.settings = EL.load_settings()
        if not self.settings.folder:
            self.settings.folder = folder
        self.template = self.settings.template.copy()
        self.file_template = self.file_log = None
        self.reference = None
        self.saved = False
        self.keep_recording = keep_recording
        self.field_ids = {}

        self._file_box()
        self._format_box()
        self._columns_box()
        bottom = ttk.Frame(self, padding=6)
        bottom.pack(side="bottom", fill="x")
        self.skip_var = tk.BooleanVar(value=self.settings.skip_logged)
        ttk.Checkbutton(bottom, text="Skip datasets already in the log (by file name)",
                        variable=self.skip_var).pack(anchor="w")
        self.auto_var = tk.BooleanVar(value=keep_recording)
        ttk.Checkbutton(bottom, text="Keep recording: log each file added to the main list from now on",
                        variable=self.auto_var).pack(anchor="w")
        row = ttk.Frame(bottom)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Save format", command=self.accept).pack(side="left")
        ttk.Button(row, text="Cancel", command=self.reject).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.reject)
        self._sync_to_file()
        self.refresh()

    # -- building -------------------------------------------------------------------------
    def _file_box(self):
        box = ttk.LabelFrame(self, text="Log file", padding=4)
        box.pack(fill="x", padx=6, pady=4)
        self.folder_var = tk.StringVar(value=self.settings.folder)
        self.name_var = tk.StringVar(value=self.settings.name)
        ttk.Label(box, text="Folder:").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(box, textvariable=self.folder_var, width=80)
        entry.grid(row=0, column=1, sticky="ew")
        entry.bind("<FocusOut>", lambda e: self._sync_to_file())
        entry.bind("<Return>", lambda e: self._sync_to_file())
        ttk.Button(box, text="Folder...", command=self._browse).grid(row=0, column=2, padx=2)
        ttk.Label(box, text="File name:").grid(row=1, column=0, sticky="w")
        entry = ttk.Entry(box, textvariable=self.name_var, width=40)
        entry.grid(row=1, column=1, sticky="w")
        entry.bind("<FocusOut>", lambda e: self._sync_to_file())
        entry.bind("<Return>", lambda e: self._sync_to_file())
        self.file_status = ttk.Label(box, text="", wraplength=960, justify="left", foreground="#225")
        self.file_status.grid(row=2, column=0, columnspan=3, sticky="w")
        box.columnconfigure(1, weight=1)

    def _combo(self, parent, label, options, value, auto_text=None):
        ttk.Label(parent, text=label).pack(side="left", padx=(8, 2))
        texts = dict(options)
        if auto_text:
            texts["auto"] = auto_text
        var = tk.StringVar(value=texts.get(value, next(iter(texts.values()))))
        combo = ttk.Combobox(parent, textvariable=var, state="readonly", values=list(texts.values()),
                             width=max(12, max(len(t) for t in texts.values())))
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda e: self._format_changed())
        return var, texts

    def _format_box(self):
        box = ttk.LabelFrame(self, text="Format", padding=4)
        box.pack(fill="x", padx=6)
        self.delimiter, self.delimiters = self._combo(
            box, "Separator:", EL.DELIMITERS, self.template.delimiter,
            "auto: %s" % _describe(self.system[0]))
        self.decimal, self.decimals = self._combo(box, "Decimal mark:", EL.DECIMALS, self.template.decimal,
                                                  "auto: comma beside a semicolon")
        self.style, self.styles = self._combo(box, "Ranges as:", EL.RANGE_STYLES, self.template.range_style)
        self.optic, self.optics = self._combo(box, "Optic:", EL.OPTICS, self.template.optic)

    def _columns_box(self):
        box = ttk.LabelFrame(self, text="Columns", padding=4)
        box.pack(fill="both", expand=True, padx=6, pady=4)
        top = ttk.Frame(box)
        top.pack(fill="x")
        ttk.Label(top, text="Fields of:").pack(side="left")
        self.reference_var = tk.StringVar()
        self.reference_combo = ttk.Combobox(top, textvariable=self.reference_var, state="readonly", width=70)
        self.reference_combo.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(top, text="Read fields", command=self.read_reference).pack(side="left")

        panes = ttk.Frame(box)
        panes.pack(fill="both", expand=True, pady=4)
        left = ttk.Frame(panes)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Click the fields to log:").pack(anchor="w")
        self.filter_var = tk.StringVar()
        entry = ttk.Entry(left, textvariable=self.filter_var)
        entry.pack(fill="x")
        entry.bind("<KeyRelease>", lambda e: self._fill_fields())
        self.fields = ttk.Treeview(left, columns=("field",), show="tree", selectmode="none")
        self.fields.column("#0", width=380)
        self.fields.pack(fill="both", expand=True)
        self.fields.bind("<Button-1>", self._field_clicked)

        right = ttk.Frame(panes)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        ttk.Label(right, text="The log's columns, in order (double-click a heading to rename it):").pack(anchor="w")
        self.table = ttk.Treeview(right, columns=("heading", "field", "rule", "value"), show="headings",
                                  selectmode="browse")
        for key, text, width in (("heading", "Heading", 120), ("field", "Field", 150), ("rule", "If scanned", 130),
                                 ("value", "Value in the reference", 220)):
            self.table.heading(key, text=text)
            self.table.column(key, width=width)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-Button-1>", self._rename)
        self.table.bind("<<TreeviewSelect>>", lambda e: self._show_rule())
        rule_row = ttk.Frame(right)
        rule_row.pack(fill="x")
        ttk.Label(rule_row, text="If scanned:").pack(side="left")
        self.rule_var = tk.StringVar()
        self.rule_combo = ttk.Combobox(rule_row, textvariable=self.rule_var, state="readonly",
                                       values=list(EL.SCAN_RULES.values()), width=24)
        self.rule_combo.pack(side="left", padx=4)
        self.rule_combo.bind("<<ComboboxSelected>>", lambda e: self._rule_changed())
        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=2)
        for text, command in (("Top", lambda: self.move_column(-10 ** 6)), ("Up", lambda: self.move_column(-1)),
                              ("Down", lambda: self.move_column(1)), ("Bottom", lambda: self.move_column(10 ** 6)),
                              ("Remove", self.remove_column), ("Add empty column", self.add_blank)):
            ttk.Button(buttons, text=text, command=command).pack(side="left", padx=1)
        templates = ttk.Frame(box)
        templates.pack(fill="x")
        for text, command in (("Save format as...", self.save_template_as),
                              ("Load format...", self.load_template_from),
                              ("ANTARES columns", lambda: self.set_template(EL.default_template())),
                              ("Generic columns", lambda: self.set_template(EL.generic_template()))):
            ttk.Button(templates, text=text, command=command).pack(side="left", padx=1)

    # -- the log file ---------------------------------------------------------------------
    def log_path(self):
        self.settings.folder = self.folder_var.get().strip()
        self.settings.name = self.name_var.get().strip()
        return self.settings.path()

    def _browse(self):
        folder = filedialog.askdirectory(parent=self, title="Folder for the experiment log",
                                         initialdir=self.folder_var.get() or os.path.expanduser("~"))
        if folder:
            self.folder_var.set(folder)
            self._sync_to_file()

    def _sync_to_file(self):
        """Show the format of the log the folder and name point at (its own, for a log with records)."""
        path = self.log_path()
        self.file_log = self.file_template = None
        if path:
            try:
                log = EL.read_log(path)
            except (OSError, UnicodeError):
                log = None
            if log is not None and log.header:
                known = self.settings.format_for(path, log.header)
                if known is None and self.template.headers() == log.header:
                    known = self.template.copy()
                if known is None:
                    known = EL.template_from_header(log.header)
                known.delimiter = log.delimiter
                self.file_log, self.file_template = log, known
                self.template = known.copy()
                self._show_format()
                self._fill_fields()
        self._fill_columns()

    def _update_file_status(self):
        path = self.settings.path()
        if not path:
            text = "Give the log a file name."
        elif self.file_log is None:
            text = "New log: %s is created at the first record, with these columns as its header." % path
        else:
            text = ("Existing log, %d record(s), %s-separated: below is its format. New records go after the "
                    "last one." % (len(self.file_log.records), _describe(self.file_log.delimiter)))
            if self.template.headers() != self.file_log.header or \
                    self.template.delimiter not in ("auto", self.file_log.delimiter):
                text += (" The format was changed: Save format rewrites the log under the new header, its records "
                         "moved with their columns.")
        self.file_status.configure(text=text)

    # -- the reference dataset and its fields ---------------------------------------------
    def refresh(self):
        self.entries = list(self._entries())
        self.reference_combo.configure(values=[text for _key, text in self.entries])
        selected = list(self._selected() or ())
        index = next((i for i, (key, _t) in enumerate(self.entries) if selected and key == selected[0]), 0)
        if self.entries:
            self.reference_var.set(self.entries[index][1])
            self.read_reference()
        else:
            self._fill_fields()
            self._fill_columns()

    def _close_reference(self):
        if self.reference is not None and self.reference[1].get("memory") is None:
            try:
                self.reference[0].close()
            except Exception:                               # noqa: BLE001
                pass
        self.reference = None

    def read_reference(self):
        text = self.reference_var.get()
        key = next((k for k, t in self.entries if t == text), None)
        if key is None:
            return
        self._close_reference()
        try:
            self.reference = self._load(key)
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            self.reference = None
            T.warning(self, TITLE, "Could not read the dataset:\n%s" % exc)
        if self.reference is not None and self.reference[0] is None:
            self.reference = None
        self._fill_fields()
        self._fill_columns()

    def _fill_fields(self):
        self.fields.delete(*self.fields.get_children())
        self.field_ids = {}
        chosen = {c.field for c in self.template.columns}
        rows = EL.available_fields(*self.reference) if self.reference else \
            [(fid, name, "") for fid, (name, _h) in EL.DERIVED.items()]
        listed = set()
        for fid, name, value in rows:
            listed.add(fid)
            self._add_field(fid, name, value, fid in chosen)
        for c in self.template.columns:
            if c.field not in listed:
                listed.add(c.field)
                self._add_field(c.field, c.field.split(":", 1)[-1], "(not in this dataset)", True)

    def _add_field(self, fid, name, value, checked):
        text = "%s  =  %s" % (name, value) if value != "" else name
        pattern = self.filter_var.get().strip().lower()
        if pattern and pattern not in text.lower() and pattern not in fid.lower():
            return
        iid = "f%d" % len(self.field_ids)
        self.field_ids[iid] = fid
        self.fields.insert("", "end", iid=iid, text="%s %s" % (TICK if checked else NO_TICK, text))

    def _field_clicked(self, event):
        iid = self.fields.identify_row(event.y)
        if iid:
            self.toggle_field(self.field_ids[iid])
        return "break"

    def toggle_field(self, fid):
        if fid == "@blank" or fid not in {c.field for c in self.template.columns}:
            self.template.columns.append(EL.Column(EL.default_header(fid), fid, EL.default_scan(fid)))
        else:
            self.template.columns = [c for c in self.template.columns if c.field != fid]
        self._fill_fields()
        self._fill_columns()

    # -- the format -----------------------------------------------------------------------
    def _show_format(self):
        for var, texts, value in ((self.delimiter, self.delimiters, self.template.delimiter),
                                  (self.decimal, self.decimals, self.template.decimal),
                                  (self.style, self.styles, self.template.range_style),
                                  (self.optic, self.optics, self.template.optic)):
            var.set(texts.get(value, next(iter(texts.values()))))

    @staticmethod
    def _key(texts, text):
        return next(k for k, t in texts.items() if t == text)

    def _format_changed(self):
        self.template.delimiter = self._key(self.delimiters, self.delimiter.get())
        self.template.decimal = self._key(self.decimals, self.decimal.get())
        self.template.range_style = self._key(self.styles, self.style.get())
        self.template.optic = self._key(self.optics, self.optic.get())
        self._fill_columns()

    def _decimal(self):
        log = self.file_log or EL.LogFile(self.settings.path())
        return EL.resolve(self.template, log, self.system)[1]

    # -- the columns ----------------------------------------------------------------------
    def _fill_columns(self, select=None):
        self.table.delete(*self.table.get_children())
        decimal = self._decimal()
        for index, column in enumerate(self.template.columns):
            name = EL.DERIVED[column.field][0] if column.field in EL.DERIVED else column.field.split(":", 1)[-1]
            self.table.insert("", "end", iid="c%d" % index, values=(
                column.header, name, EL.SCAN_RULES.get(column.scan, column.scan), self._example(column, decimal)))
        if select is not None and 0 <= select < len(self.template.columns):
            self.table.selection_set("c%d" % select)
        self._update_file_status()

    def _example(self, column, decimal="."):
        if self.reference is None:
            return ""
        try:
            return EL.cell(column, self.reference[0], self.reference[1], self.template.range_style, decimal,
                           self.template.optic)
        except Exception as exc:                            # noqa: BLE001
            return "<%s>" % exc

    def current_row(self):
        selected = self.table.selection()
        return int(selected[0][1:]) if selected else -1

    def _rename(self, event):
        row = self.current_row()
        if not 0 <= row < len(self.template.columns):
            return
        column = self.template.columns[row]
        name = T.ask_string(self, "Column heading", "Heading:", column.header)
        if name and name.strip():
            column.header = name.strip()
            self._fill_columns(select=row)

    def _show_rule(self):
        row = self.current_row()
        if 0 <= row < len(self.template.columns):
            column = self.template.columns[row]
            self.rule_var.set(EL.SCAN_RULES.get(column.scan, column.scan))
            editable = not column.field.startswith("@") or column.field in EL.STANDARD
            self.rule_combo.state(["!disabled"] if editable else ["disabled"])

    def _rule_changed(self):
        row = self.current_row()
        if 0 <= row < len(self.template.columns):
            self.template.columns[row].scan = self._key(EL.SCAN_RULES, self.rule_var.get())
            self._fill_columns(select=row)

    def move_column(self, by):
        row = self.current_row()
        columns = self.template.columns
        if not 0 <= row < len(columns):
            return
        target = min(max(row + by, 0), len(columns) - 1)
        columns.insert(target, columns.pop(row))
        self._fill_columns(select=target)

    def remove_column(self):
        row = self.current_row()
        if 0 <= row < len(self.template.columns):
            del self.template.columns[row]
            self._fill_fields()
            self._fill_columns(select=min(row, len(self.template.columns) - 1))

    def add_blank(self):
        self.template.columns.append(EL.Column("Comments", "@blank"))
        self._fill_fields()
        self._fill_columns(select=len(self.template.columns) - 1)

    def set_template(self, template):
        self.template = template
        self._show_format()
        self._fill_fields()
        self._fill_columns()

    def save_template_as(self):
        path = T.save_path(self, "Save the log's format", "explog_format.json", [("Format", "*.json")])
        if path:
            try:
                EL.save_template(self.template, path)
            except OSError as exc:
                T.warning(self, TITLE, "Could not save the format:\n%s" % exc)

    def load_template_from(self):
        path = filedialog.askopenfilename(parent=self, title="Load a log format", filetypes=[("Format", "*.json")])
        if path:
            self.set_template(EL.load_template(path))

    # -- saving ---------------------------------------------------------------------------
    def save(self):
        path = self.log_path()
        if not path:
            T.warning(self, TITLE, "Give the log a file name.")
            return False
        if not self.template.columns:
            T.warning(self, TITLE, "The log has no columns: tick some fields.")
            return False
        if len(set(self.template.headers())) != len(self.template.columns):
            T.warning(self, TITLE, "Two columns have the same heading; rename one of them.")
            return False
        log = self.file_log
        if log is not None and (self.template.headers() != log.header
                                or self.template.delimiter not in ("auto", log.delimiter)):
            _sources, lost = EL.reformat_plan(log, self.file_template, self.template)
            question = ("%s already holds %d record(s). Rewrite it in the new format? Its records move with their "
                        "columns; new columns are left empty for them." % (os.path.basename(path), len(log.records)))
            if lost:
                question += ("\n\nThese columns are no longer in the format, and what they hold is removed from "
                             "the log: " + ", ".join(lost))
            if not T.ask_yes_no(self, TITLE, question):
                return False
            try:
                EL.reformat(path, self.file_template, self.template, self.system)
            except OSError as exc:
                T.warning(self, TITLE, "Could not rewrite the log (is it open in a spreadsheet?):\n%s" % exc)
                return False
        if log is not None and self.template.delimiter == "auto":
            self.template.delimiter = EL.read_log(path).delimiter
        self.settings.template = self.template.copy()
        self.settings.skip_logged = bool(self.skip_var.get())
        self.settings.configured = True
        self.settings.remember_format(path, self.template)
        EL.save_settings(self.settings)
        return True

    def accept(self):
        if self.save():
            self.saved = True
            self.keep_recording = bool(self.auto_var.get())
            self._close_reference()
            self.destroy()

    def reject(self):
        self._close_reference()
        self.destroy()


def record_datasets(keys, load, *, parent=None, status=None, quiet=False, system=None):
    """Add the records of ``keys`` to the experiment log, in its saved format (Auto Exp. log, and Keep
    recording). Returns how many were written; ``quiet`` reports in the status line only."""
    status = status or (lambda text: None)

    def tell(text, warning=False):
        status(text.replace("\n", " "))
        if warning and not quiet:
            T.warning(parent, TITLE, text)

    settings = EL.load_settings()
    path = settings.path()
    if not path or not settings.template.columns:
        tell("Set the experiment log up first (Log format...).", True)
        return 0
    keys = list(keys or ())
    if not keys:
        tell("Select the datasets to log in the main list.", True)
        return 0
    system = system or excel_conventions()
    try:
        log = EL.read_log(path)
    except (OSError, UnicodeError) as exc:
        tell("Could not read the log %s:\n%s" % (path, exc), True)
        return 0
    template = settings.template
    if log.header and log.header != template.headers():
        template = settings.format_for(path, log.header)
        if template is None:
            tell("The columns of %s are not the format's (was it edited by hand?). Open Log format... to adjust "
                 "it." % os.path.basename(path), True)
            return 0
    _delimiter, decimal = EL.resolve(template, log, system)
    done = EL.logged_names(log, template) if settings.skip_logged else set()
    file_column = next((i for i, c in enumerate(template.columns) if c.field in EL.FILE_FIELDS), None)
    rows, skipped, failed = [], 0, []
    for key in keys:
        try:
            data, record = load(key)
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            failed.append("%s: %s" % (key[0], exc))
            continue
        if data is None:
            failed.append(str(key[0]))
            continue
        try:
            cells = EL.row(template, data, record, decimal)
        finally:
            if record.get("memory") is None:
                data.close()
        if file_column is not None:
            name = cells[file_column].strip()
            if name in done:
                skipped += 1
                continue
            done.add(name)
        rows.append(cells)
    written = 0
    if rows:
        try:
            written = EL.append(path, template, rows, system)
        except (OSError, EL.FormatMismatch) as exc:
            tell("Could not write the log (is it open in a spreadsheet?):\n%s" % exc, True)
            return 0
    message = "Experiment log: %d record(s) added to %s" % (written, path)
    if skipped:
        message += ", %d already in it" % skipped
    if failed:
        message += ", %d could not be read" % len(failed)
    tell(message)
    if failed and not quiet:
        T.warning(parent, TITLE, "Could not read:\n" + "\n".join(failed[:10]))
    return written
