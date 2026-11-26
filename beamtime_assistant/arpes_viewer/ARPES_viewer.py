#!/usr/bin/env python3
"""
ARPES_viewer.py
===============
ARPES viewer on the beamline servers (srv12, srv11): the Beamtime Assistant's ARPES viewer (its experimental
version), with its windows drawn in Tk.

* ``arpes_viewer/`` -- everything of that ARPES viewer without a window (the readers, the tools, the data
  model), converted for Python 3.6 by ``devtools/port36.py arpes_viewer``: do not edit it.
* ``tkviewer/`` -- the windows, in Tk (the servers have neither PyQt5 nor pyqtgraph).
* this file -- the main window, laid out as the Beamtime Assistant's ARPES viewer: one **Tools** column on
  the left (the Beamtime Assistant's tools, without the BZ overlap, the detector-grid removal and the
  MDC / EDC fits), the **Datasets** box (Experiment info, the experiment log, the session log) and the
  **Memory** box under it; on the right the folder, **Quick add...** with **Rename**, **Save** and **Remove**
  beside it, the list (double-click a row to open it), **Combine / Truncate / Compress / Self-normalise**
  under it and the data information. No auto-saved copies: what is computed stays in the list until the program closes;
  **Save** keeps it.

    python ARPES_viewer.py [--folder FOLDER] [files ...] [--live DIR ...]
"""
import csv
import os
import sys
import traceback
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import compat                                                         # noqa: E402  (3.6: dataclasses)
compat.boot()

import numpy as np                                                    # noqa: E402
import tkinter as tk                                                  # noqa: E402
from tkinter import ttk, filedialog                                   # noqa: E402

import version                                                        # noqa: E402
from arpes_viewer.loader import registry as nxs_loaders               # noqa: E402
from arpes_viewer.loader import session as nxs_session                # noqa: E402
from arpes_viewer.loader.native import save_dataset                   # noqa: E402
from arpes_viewer.loader.scan import KIND_LABELS, HANDLES             # noqa: E402
from arpes_viewer.tools.processing.dataops import axis_summary        # noqa: E402
from arpes_viewer.tools.runtime import memory as memory_tools         # noqa: E402
from arpes_viewer.ui.launcher.list_actions import availability, kind_of as label_kind   # noqa: E402
from tkviewer import scan_result                                      # noqa: E402
from tkviewer import tkbase as T                                      # noqa: E402
from tkviewer import viewers                                          # noqa: E402
from tkviewer.data import NxsData                                     # noqa: E402
from tkviewer import uiscale                                          # noqa: E402

# The readers of other beamlines are not in the Beamtime Assistant's copy (ANTARES files only).
warnings.filterwarnings("ignore", message=r"loader module arpes_viewer\.loader\.beamlines\.")

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".arpes_viewer_srv")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
# ARPES viewer's own settings (the experiment log's format) and the session log go beside this program's.
os.environ.setdefault("ARPES_VIEWER_CONFIG_DIR", CONFIG_DIR)

#: The Tools column (the Beamtime Assistant's, viewer_app.py DEFAULT_TOOLS, without "degrid", "edcfit",
#: "mdcfit" and "bz": not on the servers), grouped as ARPES viewer groups them; the texts are ARPES
#: viewer's (ui/launcher/main_window.py TOOLS).
TOOL_GROUPS = (
    ("2D & 3D \u2014 cuts, maps", ("fermi", "fscorr")),
    ("2D only \u2014 cuts", ("kcut", "corelevel")),
    ("3D only \u2014 maps", ("kmap", "kzalign", "kzconv")),
)
TOOLS = {
    "fermi": ("Fermi edge fit...",
              "Fit the Fermi edge: E_F and the resolution, then offset the energy axis to E - E_F. A cut opens "
              "with its viewer; a map with its slit cut, whose slider picks the cut to fit."),
    "fscorr": ("Fermi surface correction...",
               "Straighten a curved Fermi edge (the detector's curvature): points along the edge, clicked or "
               "fitted, then a polynomial correction of the cut or of the whole map."),
    "kcut": ("k conversion (cut)...",
             "Convert a cut to momentum. A vertical line on the cut picks \u0393."),
    "corelevel": ("Core-level check...",
                  "Which element and orbital each peak of the angle-integrated EDC is: the sample's elements "
                  "against tabulated binding energies, after checking E_F and the photon energy; unexplained "
                  "peaks get possible contaminants."),
    "kmap": ("k conversion (map)...",
             "Convert an angle map to momentum (\u00c5\u207b\u00b9). It opens on its constant-energy contour, "
             "where the readout cursor picks \u0393."),
    "kzalign": ("Align Fermi levels (kz)...",
                "Put every spectrum of a photon-energy scan on its own Fermi level, then crop to the energy "
                "range they all still cover."),
    "kzconv": ("kz conversion...",
               "Convert an aligned photon-energy scan to (k_z, k_par): inner potential, work function, the "
               "zone boundaries."),
}
#: Under the list (ARPES viewer's LIST_OPERATIONS): (action, text, tooltip).
LIST_OPERATIONS = (
    ("combine", "Combine...",
     "Join, stack or sum the selected datasets into one: cuts into a map along an axis of your own "
     "(temperature, gate voltage, photon energy...), the pieces of a map or kz map measured in segments back "
     "into one, or repeated scans of one measurement summed. Two or more datasets of one kind."),
    ("truncate", "Truncate...",
     "Crop the selected datasets to a range on each axis, by value or by index. Several at once, if they have "
     "the same kind and axis lengths."),
    ("compress", "Compress...",
     "Bin the selected datasets: sum every N points of an axis into one, which keeps the counts and improves "
     "the noise."),
    ("normalise", "Self-normalise...",
     "Divide each spectrum (each EDC, each cut...) by its own total or peak, optionally over a window of your "
     "own."),
)
#: The Datasets box, row by row (ARPES viewer's DATASET_ROWS, Rename / Save / Remove being beside Quick add).
DATASET_ACTIONS = {
    "info": ("Experiment info", "The selected dataset's kind, axes and metadata: the photon energy, temperature, "
                                "analyser settings, motor positions... in a window of its own, with a filter "
                                "and a CSV export."),
    "explogformat": ("Log format...", "Set the experiment log up, once: its folder and file name, its separator, "
                                      "and its columns -- chosen from a dataset's fields and put in the order you "
                                      "like. An existing log shows its own format, to adjust."),
    "explog": ("Auto Exp. log", "Add the selected datasets to the experiment log (.csv), one row each, in its "
                                "format, after its last record. With nothing selected, choose files on disk -- "
                                "any number at once -- and every dataset in them is logged. The first time, the "
                                "format is asked for."),
    "log": ("Session log...", "What this program did, when and where: files listed, datasets computed, saved "
                              "and removed (~/.arpes_viewer_srv/sessions/operations.log)."),
}
DATASET_ROWS = (("info",), ("explogformat", "explog"), ("log",))

#: Which axes each kind shows in the Data information grid (columns X, Y, Z, E).
DATA_INFO_AXES = {
    "cut": {"X": "x", "E": "y"},
    "map": {"X": "x", "Y": "k", "E": "z"},
    "k_map": {"X": "x", "Y": "k", "E": "z"},
    "kz_map": {"X": "x", "Y": "k", "E": "z"},
    "kz_map_k": {"X": "x", "Y": "k", "E": "z"},
    "spem_4d": {"X": "x", "Y": "y", "Z": "k", "E": "z"},
    "spem_1d": {"X": "x", "Y": "y", "E": "z"},
    "edc": {"E": "x"},
    "mdc": {"X": "x"},
}
INFO_COLUMNS = ("X", "Y", "Z", "E")
INFO_ROWS = ("min", "max", "num", "step")
MEMORY_REFRESH_MS = 2000
NO_AUTOSAVE_KINDS = ("spem_4d", "spem_1d")
HINT = ("Double-click a file to open it in its own window; right-click to open a map's cuts. The tools on "
        "the left -- and its Datasets box -- light up for whatever the selection can take.")


class App:
    """The main window: the dataset list, and the hooks the viewers use (``add_dataset``, ``open_data``,
    ``entries``, ``load``, ``names``, ``kind_of``, ``forget_viewer``, ``say``)."""

    def __init__(self, root):
        self.root = root
        self.items = {}              # key -> record
        self.order = []              # keys in list order
        self.viewers = []
        self.config = self._read_config()
        self.colormap = self.config.get("ColorMap", T.DEFAULT_COLORMAP)
        if self.colormap not in T.COLORMAP_NAMES:
            self.colormap = T.DEFAULT_COLORMAP
        self.flip = bool(self.config.get("FlipColorMap", False))
        self.info_window = None
        self.info_rows = []
        self._counter = 0
        # The dataset of the row last clicked, kept open so that opening it next (the usual double-click)
        # does not read the file a second time; released when another row is clicked.
        self._held = None
        self.keep_recording = False             # Log format...: log each file added to the list
        # The session log only (operations.log): this version keeps no auto-saved copies.
        self.session = nxs_session.SessionStore(root=os.path.join(CONFIG_DIR, "sessions"))
        self.build()
        self.update_tool_buttons()
        self.root.after(300, self.update_memory_status)

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    @staticmethod
    def _read_config():
        import json
        try:
            with open(CONFIG_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_config(self):
        import json
        self.config["FilePathLE"] = self.folder_var.get()
        self.config["ColorMap"] = self.colormap
        self.config["FlipColorMap"] = self.flip
        try:
            os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.config, fh, indent=1)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def build(self):
        root = self.root
        root.title(version.title())
        root.geometry("960x760")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        style = ttk.Style(root)
        style.configure("ToolHeading.TLabel", font=("TkDefaultFont", 9, "italic"), foreground="#556")
        style.configure("Title.TLabel", font=("TkDefaultFont", 10, "bold"), foreground="#4a5a7a")

        self.status = ttk.Label(root, text="", anchor="w", relief="sunken")
        self.status.pack(side="bottom", fill="x")
        body = ttk.Frame(root)
        body.pack(fill="both", expand=True, padx=4, pady=4)
        left = ttk.Frame(body, width=250)
        left.pack(side="left", fill="y", padx=(0, 4))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self._build_tool_panel(left)
        self._build_list_side(right)

    def _build_tool_panel(self, panel):
        self.tool_buttons, self.dataset_buttons, self.tooltips = {}, {}, {}
        ttk.Label(panel, text="Tools", style="Title.TLabel", anchor="center").pack(fill="x", pady=(2, 2))
        tools = ttk.Frame(panel, relief="groove", padding=4)
        tools.pack(fill="both", expand=True)
        for heading, names in TOOL_GROUPS:
            ttk.Label(tools, text=heading, style="ToolHeading.TLabel").pack(anchor="w", pady=(4, 0))
            for name in names:
                text, tip = TOOLS[name]
                button = ttk.Button(tools, text=text, command=lambda n=name: self.run_action(n))
                button.pack(fill="x", pady=1)
                self.tool_buttons[name] = button
                self.tooltips[name] = (T.Tooltip(button, tip), tip)

        box = ttk.LabelFrame(panel, text="Datasets", padding=4)
        box.pack(fill="x", pady=(8, 0))
        for names in DATASET_ROWS:
            row = ttk.Frame(box)
            row.pack(fill="x", pady=1)
            for name in names:
                text, tip = DATASET_ACTIONS[name]
                button = ttk.Button(row, text=text, command=lambda n=name: self.run_action(n))
                button.pack(side="left", fill="x", expand=True)
                self.dataset_buttons[name] = button
                self.tooltips[name] = (T.Tooltip(button, tip), tip)

        box = ttk.LabelFrame(panel, text="Memory", padding=4)
        box.pack(fill="x", pady=(8, 0))
        self.memory_bar = ttk.Progressbar(box, maximum=100, length=220)
        self.memory_bar.pack(fill="x")
        self.memory_head = ttk.Label(box, text="", anchor="w")
        self.memory_head.pack(fill="x")
        self.memory_label = ttk.Label(box, text="", justify="left", anchor="w", wraplength=uiscale.px(230))
        self.memory_label.pack(fill="x")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Free RAM", command=self.free_memory).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Close all", command=self.close_all_viewers).pack(side="left", fill="x",
                                                                                expand=True)

    def _build_list_side(self, side):
        top = ttk.Frame(side)
        top.pack(fill="x")
        self.folder_var = tk.StringVar(value=self.config.get("FilePathLE", os.path.expanduser("~")))
        ttk.Entry(top, textvariable=self.folder_var).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(top, text="Folder...", command=self.browse_folder).pack(side="left")

        row = ttk.Frame(side)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Quick add...", command=self.pick_files).pack(side="left", fill="x", expand=True,
                                                                            padx=(0, 4))
        self.list_buttons = {}
        for name, text, command in (("rename", "Rename", self.rename_selected),
                                    ("save", "Save", self.save_selected),
                                    ("remove", "Remove", self.remove_selected)):
            button = ttk.Button(row, text=text, command=command)
            button.pack(side="left", padx=2)
            self.list_buttons[name] = button
        ttk.Button(row, text="Clear list", command=self.clear_list).pack(side="left", padx=(2, 0))

        ttk.Label(side, text=HINT, wraplength=uiscale.px(640), justify="left", foreground="#4a5a7a").pack(
            fill="x", pady=4)
        self.search_var = tk.StringVar()
        search = ttk.Entry(side, textvariable=self.search_var)
        search.pack(fill="x")
        search.bind("<KeyRelease>", lambda e: self.apply_search())
        T.Tooltip(search, "Search the list (keywords in the name or kind, e.g. 'map 80K')")

        mid = ttk.Frame(side)
        mid.pack(fill="both", expand=True, pady=4)
        self.tree = ttk.Treeview(mid, columns=("kind", "entry", "where"), selectmode="extended")
        for col, text, width in (("#0", "Dataset", 280), ("kind", "Kind", 80), ("entry", "Entry", 100),
                                 ("where", "File / origin", 260)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width)
        ys = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.tree.bind("<Double-Button-1>", lambda e: self.open_selected())
        self.tree.bind("<Return>", lambda e: self.open_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.tree.bind("<Button-3>", self.show_menu)
        self.tree.bind("<Button-2>", self.show_menu)

        operations = ttk.Frame(side)
        operations.pack(fill="x", pady=(0, 4))
        for name, text, tip in LIST_OPERATIONS:
            button = ttk.Button(operations, text=text, command=lambda n=name: self.run_action(n))
            button.pack(side="left", fill="x", expand=True, padx=1)
            self.list_buttons[name] = button
            self.tooltips[name] = (T.Tooltip(button, tip), tip)

        box = ttk.LabelFrame(side, text="Data Information", padding=4)
        box.pack(fill="x")
        self.info_cells = {}
        for c, column in enumerate(INFO_COLUMNS, 1):
            ttk.Label(box, text=column, font=("TkDefaultFont", 9, "bold")).grid(row=0, column=c)
            box.columnconfigure(c, weight=1)
        for r, row_name in enumerate(INFO_ROWS, 1):
            ttk.Label(box, text=row_name).grid(row=r, column=0, sticky="w", padx=(0, 4))
            for c, column in enumerate(INFO_COLUMNS, 1):
                var = tk.StringVar()
                ttk.Entry(box, textvariable=var, state="readonly", width=12).grid(row=r, column=c, sticky="ew",
                                                                                 padx=1, pady=1)
                self.info_cells[(row_name, column)] = var
        ttk.Label(side, text=version.footer(), foreground="#4a5a7a",
                  font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(4, 0))

    def say(self, text):
        try:
            self.status.configure(text=text)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # The buttons: lit for what the selection can take (ARPES viewer's list_actions rules)
    # ------------------------------------------------------------------
    def _row_info(self, key):
        record = self.items.get(key, {})
        momentum = None                         # a cut in momentum: no "k conversion (cut)"
        data = record.get("memory")
        if data is not None and label_kind(record.get("kind")) == "cut":
            from tkviewer.analysis import cut_k_conversion_blocked
            momentum = "momentum" in str(cut_k_conversion_blocked(data) or "")
        return (self.label_for(key), record.get("kind"), momentum)

    def update_tool_buttons(self):
        rows = [self._row_info(k) for k in self.selected_keys()]
        buttons = dict(self.tool_buttons)
        buttons.update(self.dataset_buttons)
        buttons.update(self.list_buttons)
        for name, button in buttons.items():
            enabled, reason = availability(name, rows)
            button.state(["!disabled"] if enabled else ["disabled"])
            if name in self.tooltips:
                tip, description = self.tooltips[name]
                tip.text = description if enabled else ("%s\n\n%s" % (description, reason)).strip()

    def run_action(self, name):
        rows = [self._row_info(k) for k in self.selected_keys()]
        enabled, reason = availability(name, rows)
        if not enabled:
            T.info(self.root, self._action_title(name), reason)
            return None
        handlers = {
            "fermi": lambda: self._on_plane("open_fermi_fit"),
            "fscorr": lambda: self._on_plane("open_fs_correction"),
            "kcut": self.open_cut_k_conversion,
            "corelevel": self.open_core_level_check,
            "kmap": lambda: self._on_contour("open_k_conversion"),
            "kzalign": lambda: self._on_contour("open_kz_processing"),
            "kzconv": lambda: self._on_contour("open_kz_conversion"),
            "info": self.show_information,
            "combine": self.combine_selected,
            "truncate": lambda: self.open_data_operations("truncate"),
            "compress": lambda: self.open_data_operations("compress"),
            "normalise": lambda: self.open_data_operations("normalise"),
            "explogformat": self.open_exp_log_format,
            "explog": self.record_exp_log,
            "log": self.show_operations_log,
        }
        try:
            return handlers[name]()
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            T.warning(self.root, self._action_title(name), str(exc))
            return None

    @staticmethod
    def _action_title(name):
        texts = dict((n, t) for n, t, _tip in LIST_OPERATIONS)
        texts.update((n, t) for n, (t, _tip) in TOOLS.items())
        texts.update((n, t) for n, (t, _tip) in DATASET_ACTIONS.items())
        return texts.get(name, name).rstrip(".")

    def _on_plane(self, method):
        """A cut's viewer, or a map's slit cut, then its tool (ARPES viewer: open_fermi_fit, ...)."""
        key = self.selected_keys()[0]
        if self.kind_of(key) == "cut":
            window = self.open_selected()
        else:
            cuts = self.open_map_cuts("slit")
            window = cuts[0] if cuts else None
        if window is None or not hasattr(window, method):
            return None
        return getattr(window, method)()

    def _on_contour(self, method):
        window = self.open_selected()
        if not isinstance(window, viewers.ContourWindow):
            return None
        return getattr(window, method)()

    def open_cut_k_conversion(self):
        from tkviewer.analysis import cut_k_conversion_blocked
        window = self.open_selected()
        if window is None:
            return None
        blocked = cut_k_conversion_blocked(window.data)
        if blocked:
            T.info(self.root, "Cut k conversion", "This cut cannot be converted: %s." % blocked)
            return None
        return window.open_cut_k_conversion()

    def open_core_level_check(self):
        from tkviewer.corelevel import CoreLevelWindow
        from tkviewer.analysis import metadata_temperature
        key = self.selected_keys()[0]
        data = self.load(key)
        if data.kind != "cut":
            T.info(self.root, "Core-level check", "The core-level check works on a cut: an angle-vs-energy "
                                                  "spectrum, integrated over its angle axis.")
            return None
        window = CoreLevelWindow(self.root, data, self.label_for(key), temperature=metadata_temperature(data))
        return window

    # ------------------------------------------------------------------
    # Under the list: Combine, Truncate, Compress, Self-normalise
    # ------------------------------------------------------------------
    def _load_selection(self, title):
        datasets, problems = [], []
        for key in self.selected_keys():
            try:
                datasets.append((self.label_for(key), self.load(key)))
            except Exception as exc:                        # noqa: BLE001
                traceback.print_exc()
                problems.append("%s: could not be read (%s)" % (self.label_for(key), exc))
        if problems:
            T.warning(self.root, title, "\n".join(problems))
            return []
        return datasets

    def list_computed(self, datasets):
        for data in datasets:
            self.add_dataset(data, getattr(data, "source_label", "computed"))
        self.say("Added %d computed dataset(s) to the list" % len(datasets))

    def open_data_operations(self, operation):
        from arpes_viewer.loader.scan import CURVE_KINDS
        from arpes_viewer.tools.processing.dataops import ARRAY_AXES, same_format
        from tkviewer.dataops import DataOperationsDialog, OPERATIONS
        title = OPERATIONS[operation][0]
        datasets = self._load_selection(title)
        if not datasets:
            return None
        problems = []
        for name, data in datasets:
            if data.kind not in ARRAY_AXES:
                problems.append("%s: %s has no axes to work on" % (name, data.kind))
            elif data.kind in CURVE_KINDS:
                problems.append("%s: a %s is a curve; use the operations of its own viewer" % (name, data.kind))
        if problems:
            T.warning(self.root, title, "These cannot be operated on:\n" + "\n".join(problems))
            return None
        shapes = [(data.kind, tuple(np.asarray(getattr(data.scan, a)).size for a in ARRAY_AXES[data.kind]))
                  for _name, data in datasets]
        if not same_format(shapes):
            listing = "\n".join("  %s: %s %s" % (name, kind, " x ".join(str(n) for n in shape))
                                for (name, _d), (kind, shape) in zip(datasets, shapes))
            T.warning(self.root, title, "The selected datasets are not the same format, so one set of bounds or "
                                        "factors cannot describe them all. Select datasets with the same kind and "
                                        "the same number of points on every axis:\n\n" + listing)
            return None
        return DataOperationsDialog(self.root, datasets, operation, on_created=self.list_computed)

    def combine_selected(self):
        from tkviewer.combine import CombineDialog
        title = "Combine datasets"
        kinds = {self.kind_of(k) for k in self.selected_keys()}
        if len(kinds) != 1:
            T.info(self.root, title, "Combine cuts with cuts, maps with maps, kz maps with kz maps.")
            return None
        datasets = self._load_selection(title)
        if len(datasets) < 2:
            return None
        try:
            return CombineDialog(self.root, datasets, on_created=lambda d: self.list_computed([d]),
                                 on_sum=self.open_sum_repeats, unique_name=self.unique_name)
        except ValueError as exc:
            T.info(self.root, title, str(exc))
            return None

    def open_sum_repeats(self, datasets):
        from tkviewer.repeats import RepeatsWindow
        try:
            return RepeatsWindow(self.root, datasets, on_created=lambda d: self.list_computed([d]),
                                 existing_names=self.names)
        except ValueError as exc:
            T.info(self.root, "Sum repeated scans", str(exc))
            return None

    # ------------------------------------------------------------------
    # The Datasets box: the experiment log, the session log
    # ------------------------------------------------------------------
    def _log_entries(self):
        return [(k, "%s   [%s]" % (self.label_for(k), self.items[k]["kind"])) for k in self.order if k in self.items]

    def _log_load(self, key):
        return self.load(key), self.items.get(key, {})

    def open_exp_log_format(self):
        """Log format...: True when a format was saved."""
        from tkviewer.explog import ExpLogFormatWindow
        window = ExpLogFormatWindow(self.root, entries=self._log_entries, load=self._log_load,
                                    selected=self.selected_keys, folder=self.folder_var.get(),
                                    keep_recording=self.keep_recording)
        self.last_exp_log_window = window
        window.wait_window()
        if not window.saved:
            return False
        self.keep_recording = window.keep_recording
        self.say("Experiment log format saved for %s%s" % (
            window.settings.path(), " -- recording each file added to the list" if self.keep_recording else ""))
        return True

    def record_exp_log(self, keys=None, quiet=False):
        """Auto Exp. log: the selected datasets (or, with nothing selected, files chosen on disk) logged."""
        from arpes_viewer.tools.output import explog
        from tkviewer.explog import record_datasets
        if not explog.load_settings().configured:
            if quiet or not self.open_exp_log_format():
                return 0
        keys = self.selected_keys() if keys is None else keys
        if not keys and not quiet:
            return self.record_exp_log_files()
        written = record_datasets(keys, self._log_load, parent=self.root, quiet=quiet, status=self.say)
        if written:
            self.session.log("EXPLOG", "%d record(s)" % written, explog.load_settings().path())
        return written

    def record_exp_log_files(self, paths=None):
        from arpes_viewer.tools.output import explog
        from tkviewer.explog import record_datasets
        from tkviewer.filebrowser import FilePickerDialog
        if paths is None:
            start = self.folder_var.get() if os.path.isdir(self.folder_var.get()) else os.path.expanduser("~")
            paths = FilePickerDialog(self.root, start, title="Files to add to the experiment log").ask()
        paths = sorted(os.path.normpath(p) for p in (paths or ()))
        if not paths:
            return 0
        keys, records = [], {}
        for path in paths:
            entries = nxs_loaders.list_entries(path) or []
            for info in entries:
                if info.get("kind") == "unknown":
                    continue
                source = info.get("path") or path
                key = (os.path.abspath(source), info.get("entry"))
                if key in records:
                    continue
                name = os.path.basename(path)
                if len(entries) > 1 and info.get("entry"):
                    name = "%s  \u00b7  %s" % (name, info["entry"])
                record = dict(info)
                record.update(path=source, name=name)
                records[key] = record
                keys.append(key)

        def load(key):
            return NxsData.acquire(key[0], key[1]), records[key]
        written = record_datasets(keys, load, parent=self.root, status=self.say)
        if written:
            self.session.log("EXPLOG", "%d record(s)" % written, explog.load_settings().path())
        return written

    def show_operations_log(self):
        rows = nxs_session.read_log(self.session.root)
        text = "\n".join(" | ".join(row[:6]) for row in rows) or "Nothing logged yet."
        return T.TextWindow(self.root, "Session log -- %s" % self.session.log_path, text)

    # ------------------------------------------------------------------
    # Adding datasets
    # ------------------------------------------------------------------
    def browse_folder(self):
        folder = filedialog.askdirectory(parent=self.root,
                                         initialdir=self.folder_var.get() or os.path.expanduser("~"))
        if folder:
            self.folder_var.set(folder)

    def pick_files(self):
        from tkviewer.filebrowser import FilePickerDialog
        start = self.folder_var.get()
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        paths = FilePickerDialog(self.root, start).ask()
        if paths:
            self.folder_var.set(os.path.dirname(paths[0]))
            self.add_files(list(paths))
        return paths

    def list_folder(self, folder):
        """Every data file of ``folder`` into the list (the Beamtime Assistant's data folder at start)."""
        from tkviewer.filebrowser import list_data_files
        self.folder_var.set(folder)
        try:
            paths = list_data_files(folder)
        except OSError as exc:
            self.say("Cannot list %s: %s" % (folder, exc))
            return []
        if paths:
            self.add_files(paths)
        return paths

    def add_files(self, paths, options=None, background=True):
        def work(report):
            scanned = []
            for index, path in enumerate(paths):
                report(index / float(len(paths)), "Reading %s (%d of %d)" % (
                    os.path.basename(path), index + 1, len(paths)))
                try:
                    scanned.append((path, nxs_loaders.list_entries(path, options)))
                except Exception:                           # noqa: BLE001
                    scanned.append((path, []))
            return scanned

        if background and len(paths) > 1:
            if T.run_job(self.root, "Loading data", work,
                         on_done=lambda scanned: self._add_scanned(scanned, options)):
                return
        self._add_scanned(work(lambda *a, **k: None), options)

    def _add_scanned(self, scanned, options=None):
        added, new_keys = 0, []
        results = [path for path, _datasets in scanned if scan_result.is_scan_result(path)]
        for path in results:                    # Python Control's own result files (json + npz)
            self.add_scan_result(path, open_first=False)
        for path, datasets in scanned:
            if path in results:
                continue
            name = os.path.basename(path)
            if not datasets:
                datasets = [{"entry": None, "kind": "unknown", "title": None, "start_time": None}]
            for info in datasets:
                source = info.get("path") or path
                key = (os.path.abspath(source), info.get("entry"))
                if key in self.items:
                    continue
                record = {"memory": None, "exported": True, "options": options}
                record.update(info)
                record["path"] = source
                record["name"] = info.get("name") or name
                self._insert(key, record)
                new_keys.append(key)
                added += 1
        self.say("Added %d dataset(s); %d in the list" % (added, len(self.items)))
        if added:
            self.session.log("ADD", "%d dataset(s)" % added, os.path.dirname(scanned[0][0]) if scanned else "")
        if self.keep_recording and new_keys:
            self.record_exp_log(new_keys, quiet=True)

    def add_scan_result(self, path, open_first=True):
        """A result of Python Control's Data acquisition (scan_results/*.json and its .npz of cuts)."""
        try:
            sets = scan_result.datasets_from_result(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            T.warning(self.root, "Scan result", "Cannot read %s:\n%s" % (os.path.basename(path), exc))
            return []
        keys = [self.add_dataset(data, name) for name, data in sets]
        if not keys:
            self.say("%s: no data this viewer can show" % os.path.basename(path))
        elif open_first:
            self._open(sets[0][1], self.items[keys[0]]["name"], keys[0])
        return keys

    def _insert(self, key, record):
        self.items[key] = record
        self.order.append(key)
        iid = "r%d" % self._counter
        self._counter += 1
        record["iid"] = iid
        where = (record.get("path") or "") if record.get("memory") is None else "computed"
        self.tree.insert("", "end", iid=iid, text=record["name"],
                         values=(record["kind"], record.get("entry") or "", where))
        self.apply_search()
        return iid

    def _key_of(self, iid):
        for key, record in self.items.items():
            if record.get("iid") == iid:
                return key
        return None

    def names(self):
        return [record["name"] for record in self.items.values()]

    def unique_name(self, base):
        return T.unique_name(base, self.names())

    def add_dataset(self, data, label=None):
        """List a dataset computed in this session (kept in memory: no auto-saved copy)."""
        kind = KIND_LABELS.get(getattr(data, "kind", ""), getattr(data, "kind", "unknown"))
        label = self.unique_name(label or getattr(data, "source_label", "computed"))
        if hasattr(data, "source_label"):
            data.source_label = label
        key = ("<computed>", "%s#%d" % (label, self._counter))
        record = {"path": getattr(data, "path", ""), "name": label, "entry": None, "kind": kind,
                  "title": None, "start_time": None, "memory": data, "exported": False}
        iid = self._insert(key, record)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)
        self.say("Added %s [%s] to the list" % (label, kind))
        self.session.log("COMPUTED", label, getattr(data, "path", "") or "", kind)
        return key

    def apply_search(self):
        """Show only the rows whose name or kind holds every word typed in the search box."""
        words = self.search_var.get().lower().split() if hasattr(self, "search_var") else []
        for index, key in enumerate(self.order):
            record = self.items.get(key)
            if record is None:
                continue
            text = ("%s %s %s" % (record["name"], record.get("kind", ""), record.get("entry") or "")).lower()
            shown = all(w in text for w in words)
            iid = record["iid"]
            if shown and not self.tree.exists(iid):
                continue
            if shown:
                self.tree.reattach(iid, "", index)
            else:
                self.tree.detach(iid)

    # ------------------------------------------------------------------
    # Selection, reading
    # ------------------------------------------------------------------
    def selected_keys(self):
        return [k for k in (self._key_of(i) for i in self.tree.selection()) if k is not None]

    def label_for(self, key):
        record = self.items.get(key)
        if record is None:
            return "(unknown)"
        if record.get("memory") is None and record.get("entry"):
            siblings = [k for k in self.items if k[0] == key[0]]
            if len(siblings) > 1:
                return "%s \u00b7 %s" % (record["name"], record["entry"])
        return record["name"]

    def entries(self):
        """``(label, key)`` for every row -- for a viewer that needs another dataset."""
        return [("%s   [%s]" % (self.label_for(k), self.items[k]["kind"]), k)
                for k in self.order if k in self.items]

    def kind_of(self, key):
        return label_kind(self.items.get(key, {}).get("kind"))

    def load(self, key):
        """The dataset behind a row: in memory, or read from its file."""
        record = self.items[key]
        if record.get("memory") is not None:
            return record["memory"]
        options = record.get("options")
        try:
            loader = (nxs_loaders.get_loader(options.loader)
                      if options is not None and getattr(options, "loader", None)
                      else nxs_loaders.detect(record["path"]))
        except Exception:                                   # noqa: BLE001
            loader = None
        if loader is not None and nxs_loaders._accepts_progress(loader.load) and not T.busy():
            def work(report):
                def progress(done, total, label):
                    report(done / float(max(1, total)), "%s  (%d of %d)" % (label, done + 1, total))
                return NxsData.acquire(record["path"], record["entry"], options=options, progress=progress)
            return T.run_blocking(self.root, "Reading %s" % os.path.basename(record["path"]), work)
        return T.with_wait_cursor(self.root, NxsData.acquire, record["path"], record["entry"], options=options)

    def on_select(self):
        self.update_tool_buttons()
        keys = self.selected_keys()
        if len(keys) != 1:
            return
        key = keys[0]
        record = self.items[key]
        if record["kind"] == "unknown":
            self.fill_axes(None)
            self.say("%s: not recognised by any loader" % record["name"])
            return
        try:
            data = self.load(key)
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            self.fill_axes(None)
            self.say("Failed to load %s: %s" % (self.label_for(key), exc))
            return
        self.fill_axes(data)
        if self.info_window is not None and self.info_window.winfo_exists():
            self.fill_info(key, data)
        self.say("%s: %s -- double-click to open it" % (self.label_for(key), data.kind))
        if record.get("memory") is None:
            self._hold(data)

    def _hold(self, data):
        previous, self._held = self._held, data
        if previous is not None and previous is not data:
            try:
                previous.close()
            except Exception:                               # noqa: BLE001
                pass

    def _release_held(self):
        self._hold(None)

    def fill_axes(self, data):
        for var in self.info_cells.values():
            var.set("")
        if data is None:
            return
        for column, attribute in DATA_INFO_AXES.get(data.kind, {}).items():
            summary = axis_summary(getattr(data.scan, attribute, None))
            if summary is None:
                continue
            for row_name, value in zip(INFO_ROWS, summary):
                self.info_cells[(row_name, column)].set(str(value) if row_name == "num" else "%.6g" % value)

    # ------------------------------------------------------------------
    # Experiment info
    # ------------------------------------------------------------------
    def show_information(self):
        keys = self.selected_keys()
        if len(keys) != 1:
            T.info(self.root, "Experiment info", "Select one dataset.")
            return None
        data = self.load(keys[0])
        if self.info_window is None or not self.info_window.winfo_exists():
            self._build_info_window()
        self.fill_info(keys[0], data)
        self.info_window.deiconify()
        self.info_window.lift()
        return self.info_window

    def _build_info_window(self):
        win = tk.Toplevel(self.root)
        win.title("Experiment info")
        win.geometry("620x640")
        self.info_window = win
        self.info_title = ttk.Label(win, text="", font=("TkDefaultFont", 10, "bold"))
        self.info_title.pack(pady=4)
        row = ttk.Frame(win)
        row.pack(fill="x", padx=6)
        ttk.Label(row, text="Filter").pack(side="left")
        self.filter_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=self.filter_var)
        entry.pack(side="left", fill="x", expand=True, padx=4)
        entry.bind("<KeyRelease>", lambda e: self.apply_filter())
        frame = ttk.Frame(win)
        frame.pack(fill="both", expand=True, padx=6, pady=4)
        self.info_table = ttk.Treeview(frame, columns=("field", "value"), show="headings")
        self.info_table.heading("field", text="Field")
        self.info_table.heading("value", text="Value")
        self.info_table.column("field", width=230)
        self.info_table.column("value", width=360)
        ys = ttk.Scrollbar(frame, orient="vertical", command=self.info_table.yview)
        self.info_table.configure(yscrollcommand=ys.set)
        self.info_table.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        ttk.Button(win, text="Export metadata (.csv)", command=self.export_metadata).pack(pady=4)

    def fill_info(self, key, data):
        self.info_key = key
        self.info_title.configure(text="%s  (kind: %s)" % (self.label_for(key), data.kind))
        self.info_rows = ([(k, v) for k, v in data.scan.info.items()]
                          + [("Motor.%s" % k, v) for k, v in (getattr(data.scan, "fourd_info", None) or {}).items()])
        self.apply_filter()

    def apply_filter(self):
        pattern = self.filter_var.get().strip().lower()
        for item in self.info_table.get_children():
            self.info_table.delete(item)
        for k, v in self.info_rows:
            if not pattern or pattern in str(k).lower() or pattern in str(v).lower():
                self.info_table.insert("", "end", values=(str(k), str(v)))

    def export_metadata(self):
        if not self.info_rows:
            return
        record = self.items.get(getattr(self, "info_key", None))
        stem = T.safe_stem(record["name"] if record else "metadata")
        path = T.save_path(self.info_window, "Export metadata as CSV", stem + "_metadata.csv", [("CSV", "*.csv")],
                           initialdir=self.folder_var.get())
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(["field", "value"])
                for k, v in self.info_rows:
                    writer.writerow([k, v])
        except OSError as exc:
            T.warning(self.info_window, "Export", "Could not write:\n%s" % exc)
            return
        self.say("Exported %d metadata rows to %s" % (len(self.info_rows), path))

    # ------------------------------------------------------------------
    # Right-click menu: the ways of opening a row
    # ------------------------------------------------------------------
    def show_menu(self, event):
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        rows = [(self.label_for(k), self.items[k]["kind"]) for k in self.selected_keys()]
        menu = tk.Menu(self.root, tearoff=0)
        for name, text, command in (("open", "Open", self.open_selected),
                                    ("slit_cut", "Open slit cut", lambda: self.open_map_cuts("slit")),
                                    ("deflector_cut", "Open deflector cut",
                                     lambda: self.open_map_cuts("deflector"))):
            enabled, reason = availability(name, rows)
            if enabled:
                menu.add_command(label=text, command=command)
            else:
                menu.add_command(label="%s   (%s)" % (text, reason[:60]), state="disabled")
        menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------------------------------
    # Opening viewers
    # ------------------------------------------------------------------
    def open_selected(self):
        keys = self.selected_keys()
        if not keys:
            return None
        key = keys[0]
        hidden = next((w for w in self.viewers if getattr(w, "list_key", None) == key
                       and isinstance(w, viewers.ContourWindow) and getattr(w, "hidden", False)), None)
        if hidden is not None:
            hidden.show_map()
            return hidden
        try:
            data = self.load(key)
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            T.warning(self.root, "Open", "Could not read %s:\n%s" % (self.label_for(key), exc))
            return None
        return self._open(data, self.label_for(key), key)

    def _open(self, data, label, key=None):
        try:
            window = viewers.open_viewer(self, data, label, self.colormap, self.flip)
        except T.JobCancelled:
            self.say("Opening %s cancelled" % label)
            return None
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            T.warning(self.root, "Open", "Could not open %s:\n%s" % (label, exc))
            return None
        if window is None:
            T.info(self.root, "Open", "'%s' (%s) has no view." % (label, data.kind))
            return None
        window.list_key = key
        self.viewers.append(window)
        self.say("Opened %s (%d window(s) open)" % (label, len(self.viewers)))
        return window

    def open_data(self, data):
        """Open a dataset a viewer has just computed (listing it first if it is not listed yet)."""
        key = next((k for k, r in self.items.items() if r.get("memory") is data), None)
        if key is None:
            key = self.add_dataset(data)
        return self._open(data, self.items[key]["name"], key)

    def open_map_cuts(self, which):
        opened = []
        for key in self.selected_keys():
            contour = next((w for w in self.viewers if getattr(w, "list_key", None) == key
                            and isinstance(w, viewers.ContourWindow)), None)
            if contour is None:
                try:
                    data = self.load(key)
                except Exception as exc:                    # noqa: BLE001
                    T.warning(self.root, "Open a map's cut", str(exc))
                    continue
                contour = self._open(data, self.label_for(key), key)
                if not isinstance(contour, viewers.ContourWindow):
                    continue
                contour.hidden = True
                contour.withdraw()
            opened.append(contour.open_cut(which))
        return opened

    def forget_viewer(self, window):
        if window in self.viewers:
            self.viewers.remove(window)
        data = getattr(window, "data", None)
        if data is not None and data is self._held and not any(
                getattr(w, "data", None) is data for w in self.viewers):
            self._release_held()
        self.root.after(300, self.update_memory_status)

    # ------------------------------------------------------------------
    # Rename, remove, save
    # ------------------------------------------------------------------
    def rename_selected(self):
        keys = self.selected_keys()
        if len(keys) != 1:
            return
        record = self.items[keys[0]]
        name = T.ask_string(self.root, "Rename dataset", "Name:", record["name"])
        if not name or name == record["name"]:
            return
        if name in self.names():
            T.warning(self.root, "Rename", "'%s' is already in the list." % name)
            return
        record["name"] = name
        if record.get("memory") is not None and hasattr(record["memory"], "source_label"):
            record["memory"].source_label = name
        self.tree.item(record["iid"], text=name)

    def remove_selected(self):
        keys = self.selected_keys()
        if not keys:
            return
        computed = [self.items[k]["name"] for k in keys if not self.items[k].get("exported")]
        detail = ""
        if computed:
            detail = ("\n\n%d of them were computed in this session and not saved; they will be gone."
                      % len(computed))
        if not T.ask_yes_no(self.root, "Remove from list", "Remove %d dataset(s) from the list?\n\nFiles on "
                                                           "disk are not deleted.%s" % (len(keys), detail)):
            return
        self._remove_keys(keys)

    def _remove_keys(self, keys):
        self._release_held()
        for key in keys:
            record = self.items.pop(key, None)
            if record is not None:
                self.session.log("REMOVE", record["name"], record.get("path") or "")
            if key in self.order:
                self.order.remove(key)
            if record is None:
                continue
            try:
                self.tree.delete(record["iid"])
            except tk.TclError:
                pass
        self.fill_axes(None)
        self.update_tool_buttons()
        self.say("Removed %d dataset(s) from the list" % len(keys))

    def clear_list(self):
        keys = list(self.items)
        if not keys:
            self.say("The list is already empty")
            return False
        pending = self.unsaved()
        if pending:
            if not self.offer_to_save("Clear list", pending, "Clear all %d dataset(s)?" % len(keys)):
                return False
        elif not T.ask_yes_no(self.root, "Clear list", "Clear all %d dataset(s) from the list?\n\nFiles on "
                                                       "disk are not deleted." % len(keys)):
            return False
        self._remove_keys(keys)
        self.say("List cleared")
        return True

    def save_selected(self, keys=None):
        """The selected datasets in ARPES viewer's own format (.nxs, read back by any ARPES viewer)."""
        keys = keys or self.selected_keys()
        if not keys:
            return False
        default = self.items[keys[0]]["name"] if len(keys) == 1 else "datasets"
        path = T.save_path(self.root, "Save dataset(s)", T.safe_stem(default) + ".nxs",
                           [("ARPES viewer data", "*.nxs")], initialdir=self.folder_var.get())
        if not path:
            return False
        if not path.lower().endswith(".nxs"):
            path += ".nxs"
        payload, problems, saved = [], [], []
        for key in keys:
            record = self.items[key]
            try:
                data = self.load(key)
                payload.append(nxs_session.scan_to_dict(data.kind, data.scan, record["name"]))
                saved.append(key)
            except Exception as exc:                        # noqa: BLE001
                problems.append("%s: %s" % (record["name"], exc))
        if not payload:
            T.warning(self.root, "Save", "Nothing could be saved:\n" + "\n".join(problems))
            return False
        try:
            T.with_wait_cursor(self.root, save_dataset, path, payload)
        except Exception as exc:                            # noqa: BLE001
            traceback.print_exc()
            T.warning(self.root, "Save", "Could not write the file:\n%s" % exc)
            return False
        for key in saved:
            record = self.items[key]
            record["exported"] = True
            self.tree.set(record["iid"], "where", "saved to %s" % path)
        self.session.log("SAVE", ", ".join(self.items[k]["name"] for k in saved), path)
        message = "Saved %d dataset(s) to %s" % (len(payload), os.path.basename(path))
        if problems:
            T.info(self.root, "Save", message + "; skipped:\n" + "\n".join(problems))
        self.say(message)
        return not problems

    # ------------------------------------------------------------------
    # Memory (ARPES viewer's Memory box)
    # ------------------------------------------------------------------
    def _open_windows(self):
        alive = []
        for window in self.viewers:
            try:
                if window.winfo_exists():
                    alive.append(window)
            except tk.TclError:
                pass
        return alive

    def update_memory_status(self, reschedule=True):
        T.flush_variables()                     # Tk variables collected in a worker thread (tkbase)
        try:
            rss, is_peak = memory_tools.process_memory()
            total, available = memory_tools.system_memory()
            if rss is not None and total:
                share = 100.0 * rss / total
                self.memory_bar["value"] = min(100.0, share)
                self.memory_head.configure(text="%s%s -- %.1f%% of RAM" % (
                    memory_tools.format_bytes(rss), " (peak)" if is_peak else "", share))
            else:
                self.memory_bar["value"] = 0
                self.memory_head.configure(text=memory_tools.format_bytes(rss))
            windows = self._open_windows()
            spem = sum(1 for w in windows if getattr(getattr(w, "data", None), "kind", "") in NO_AUTOSAVE_KINDS)
            resident = [r["memory"] for r in self.items.values() if r.get("memory") is not None]
            resident_bytes = sum(nxs_session.MemoryBudget._size_of(d) for d in resident)
            parts = ["Viewers open: %d (SPEM %d)" % (len(windows), spem),
                     "HDF5 files open: %d" % HANDLES.open_count(),
                     "Computed data in memory: %d (%s)" % (len(resident), memory_tools.format_bytes(resident_bytes))]
            if available is not None and total:
                parts.append("System free: %s of %s" % (memory_tools.format_bytes(available),
                                                        memory_tools.format_bytes(total)))
            self.memory_label.configure(text="\n".join(parts))
        except tk.TclError:
            return
        except Exception:                                   # noqa: BLE001
            traceback.print_exc()
        if reschedule:
            self.root.after(MEMORY_REFRESH_MS, self.update_memory_status)

    def free_memory(self):
        before, _ = memory_tools.process_memory()
        self._release_held()
        memory_tools.release_memory()
        after, _ = memory_tools.process_memory()
        self.update_memory_status(reschedule=False)
        change = ""
        if before is not None and after is not None:
            change = "; %s released (now %s)" % (memory_tools.format_bytes(max(0, before - after)),
                                                 memory_tools.format_bytes(after))
        self.say("Freed memory" + change)

    def close_all_viewers(self):
        windows = self._open_windows()
        if windows and not T.ask_yes_no(self.root, "Close all viewers", "Close all %d viewer window(s)? The "
                                                                        "file list is kept." % len(windows),
                                        default_no=False):
            return
        for window in windows:
            try:
                window.close()
            except tk.TclError:
                pass
        self.free_memory()

    # ------------------------------------------------------------------
    # Closing
    # ------------------------------------------------------------------
    def unsaved(self):
        return [r["name"] for r in self.items.values() if r.get("memory") is not None and not r.get("exported")]

    def offer_to_save(self, title, pending, text):
        shown = "\n".join("  \u2022 %s" % n for n in pending[:8])
        if len(pending) > 8:
            shown += "\n  \u2022 ... and %d more" % (len(pending) - 8)
        from tkinter import messagebox
        answer = messagebox.askyesnocancel(
            title, "%s\n\n%d dataset(s) computed in this session have not been saved:\n%s\n\nThey are only in "
                   "memory and are lost when the program closes.\n\nYes = save them to a file first, No = go "
                   "on without saving, Cancel = stop." % (text, len(pending), shown), parent=self.root)
        if answer is None:
            return False
        if answer is False:
            return True
        keys = [k for k, r in self.items.items() if r["name"] in pending]
        self.save_selected(keys)
        return not self.unsaved()

    def on_close(self):
        if T.busy() and not T.ask_yes_no(self.root, "Close", "Something is still running. Close anyway?"):
            return
        pending = self.unsaved()
        if pending and not self.offer_to_save("Close ARPES viewer", pending, "Close the program?"):
            return
        self.save_config()
        self._release_held()
        self.session.log("END", "", "", "session closed")
        self.root.destroy()


def parse_args(argv):
    """--live DIR (the live window of Python Control's Data acquisition: DIR = its scan_results/_live),
    --bind=<id>|<title> (the scan window that opened it), --pc-root DIR (python_version), --result FILE
    (a scan result to list and open; several allowed), --folder (listed at start), plain file names."""
    import argparse
    parser = argparse.ArgumentParser(description="ARPES viewer (ANTARES, srv12 / srv11)")
    parser.add_argument("--live", help="follow the running scan of Python Control (its scan_results/_live)")
    parser.add_argument("--bind", default=None, help="<id>|<title> of the scan window that opened the live window")
    parser.add_argument("--pc-root", default=None, help="the python_version folder (beamline follower)")
    parser.add_argument("--result", action="append", default=[], help="a scan result (.json) to open")
    parser.add_argument("--folder", default=None, help="a folder whose data files are listed at start (the "
                                                       "Beamtime Assistant's data folder)")
    parser.add_argument("files", nargs="*", help="data files to list")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.live:
        from tkviewer import live
        if live.ask("bind:" + args.bind if args.bind else "show"):
            return                              # the live window is open: bound and brought to the front
    from tkviewer import beamline
    if beamline.connected():                    # started by the Beamtime Assistant's main panel: its buttons
        beamline.install()
    root = tk.Tk()
    uiscale.apply(root)                         # ~/.antares_ui_scale: sharp and big on a remote display
    try:
        ttk.Style(root).theme_use("clam")
    except tk.TclError:
        pass
    uiscale.rows(root)
    app = App(root)
    app.session.log("START", "", "", "session opened")
    if args.folder and os.path.isdir(args.folder):
        folder = os.path.abspath(args.folder)
        root.after(200, lambda: _safe(lambda: app.list_folder(folder)))
    if args.files:
        root.after(300, lambda: _safe(lambda: app.add_files([os.path.abspath(f) for f in args.files])))
    for path in args.result:
        root.after(400, lambda p=path: _safe(lambda: app.add_scan_result(os.path.abspath(p))))
    if args.live:
        from tkviewer import live
        root.withdraw()                         # the live window alone (ARPES viewer... in it shows the main window)
        app.live = live.LiveWindow(app, args.live, args.pc_root)
        if args.bind:
            app.live.message("bind:" + args.bind)
    root.mainloop()


def _safe(function):
    try:
        function()
    except Exception:                                       # noqa: BLE001
        traceback.print_exc()


if __name__ == "__main__":
    main()
