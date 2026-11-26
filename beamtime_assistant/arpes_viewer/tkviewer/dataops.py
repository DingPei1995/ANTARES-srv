"""
tkviewer/dataops.py
===================
**Truncate...**, **Compress...** and **Self-normalise...** (the buttons under the main list), in Tk, after
ARPES viewer's DataOperationsDialog (ui/viewers/windows.py): one window per operation, driving every selected
dataset at once (they must have the same kind and axis lengths, which the main window checks first). Each
result is listed under the original's name with a suffix (`` [crop]``, `` [norm]``, `` [bin]``).

The computing is ARPES viewer's ``tools.processing.dataops`` (converted).
"""
import numpy as np
import tkinter as tk
from tkinter import ttk

from arpes_viewer.tools.processing.dataops import (ARRAY_AXES, CONSTRUCTOR_AXES, compress, normalise_presets,
                                                   self_normalize, truncate)
from tkviewer import tkbase as T
from tkviewer.data import MemoryData

#: operation -> (window title, suffix of the results, prefix of their recorded settings)
OPERATIONS = {"truncate": ("Truncate (crop)", " [crop]", "trunc"),
              "normalise": ("Self-normalise", " [norm]", "snorm"),
              "compress": ("Compress (bin)", " [bin]", "compress")}


def values_and_axes(data, axis_names):
    scan = data.scan
    values = scan.value4d if data.kind == "spem_4d" else scan.value
    if hasattr(values, "materialise"):
        values = values.materialise()
    return (np.asarray(values, dtype=float),
            [np.asarray(getattr(scan, name), dtype=float) for name in axis_names])


def number(text):
    text = str(text).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        raise ValueError("%r is not a number" % text)


class DataOperationsDialog(tk.Toplevel):
    """One of the three operations on ``datasets`` ([(name, data), ...], all of one format)."""

    def __init__(self, parent, datasets, operation, on_created=None):
        tk.Toplevel.__init__(self, parent)
        self.datasets = list(datasets)
        self.operation = operation
        self.on_created = on_created
        title, self.suffix, self.prefix = OPERATIONS[operation]
        self.title(title)
        self.created = []
        kind = self.kind = self.datasets[0][1].kind
        self.axis_names = ARRAY_AXES.get(kind, ())
        scan = self.datasets[0][1].scan
        self.axes = [np.asarray(getattr(scan, name), dtype=float) for name in self.axis_names]
        self.axis_labels = [scan.labels.get(name, name) for name in self.axis_names]

        frame = ttk.Frame(self, padding=8)
        frame.pack(fill="both", expand=True)
        names = ", ".join(name for name, _ in self.datasets[:4])
        if len(self.datasets) > 4:
            names += ", ... (%d in all)" % len(self.datasets)
        ttk.Label(frame, text="%d dataset(s) of kind %s, %s points\n%s" % (
            len(self.datasets), kind, " x ".join(str(a.size) for a in self.axes), names),
            wraplength=560, justify="left", font=("TkDefaultFont", 9, "bold")).pack(anchor="w")
        body = ttk.Frame(frame, padding=(0, 6))
        body.pack(fill="both", expand=True)
        {"truncate": self._truncate_page, "normalise": self._normalise_page,
         "compress": self._compress_page}[operation](body)
        self.note = ttk.Label(frame, text="", wraplength=560, justify="left", foreground="#225")
        self.note.pack(fill="x")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Apply", command=self.apply).pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")

    def _caption(self, i):
        axis = self.axes[i]
        return "%s  [%.4g .. %.4g, %d pts]" % (self.axis_labels[i], axis.min(), axis.max(), axis.size)

    def _short(self, i):
        return self.axis_labels[i].split(" (")[0]

    # -- the three pages ----------------------------------------------------------------
    def _truncate_page(self, body):
        self.trunc_vars = []
        for i in range(len(self.axes)):
            ttk.Label(body, text=self._caption(i)).grid(row=i, column=0, sticky="w", padx=(0, 6))
            lo, hi = tk.StringVar(), tk.StringVar()
            ttk.Entry(body, textvariable=lo, width=10).grid(row=i, column=1)
            ttk.Entry(body, textvariable=hi, width=10).grid(row=i, column=2, padx=2)
            self.trunc_vars.append((lo, hi))
        ttk.Label(body, text="from / to (blank: the end of the data)", foreground="#555").grid(
            row=len(self.axes), column=1, columnspan=2, sticky="w")
        self.by_index = tk.BooleanVar(value=False)
        mode = ttk.Frame(body)
        mode.grid(row=len(self.axes) + 1, column=0, columnspan=3, sticky="w", pady=4)
        ttk.Label(mode, text="Bounds mean").pack(side="left")
        ttk.Radiobutton(mode, text="by value", variable=self.by_index, value=False,
                        command=self._retype_truncate).pack(side="left", padx=4)
        ttk.Radiobutton(mode, text="by index (1-based)", variable=self.by_index, value=True,
                        command=self._retype_truncate).pack(side="left")
        self._index_mode = False

    @staticmethod
    def _retype(var, axis, to_index):
        """A typed bound rewritten for the other reading (a value as the 1-based index of the nearest point,
        an index as that point's value), so switching keeps pointing at the same data."""
        try:
            value = float(var.get())
        except ValueError:
            return
        if to_index:
            var.set(str(int(np.argmin(np.abs(axis - value))) + 1))
        else:
            i = int(np.clip(round(value), 1, axis.size)) - 1
            var.set("%.6g" % axis[i])

    def _retype_truncate(self):
        to_index = bool(self.by_index.get())
        if to_index == self._index_mode:
            return
        self._index_mode = to_index
        for axis, (lo, hi) in zip(self.axes, self.trunc_vars):
            self._retype(lo, axis, to_index)
            self._retype(hi, axis, to_index)

    def _normalise_page(self, body):
        self.presets = list(normalise_presets(self.kind, len(self.axes)))
        ttk.Label(body, text="Normalise").grid(row=0, column=0, sticky="w")
        self.preset_var = tk.StringVar()
        names = [text for text, _ in self.presets] + ["custom (tick the axes below)"]
        combo = ttk.Combobox(body, textvariable=self.preset_var, values=names, state="readonly", width=42)
        combo.grid(row=0, column=1, columnspan=3, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self._preset_chosen())
        ttk.Label(body, text="Summed over").grid(row=1, column=0, sticky="w")
        ticks = ttk.Frame(body)
        ticks.grid(row=1, column=1, columnspan=3, sticky="w")
        self.norm_checks = []
        for i in range(len(self.axes)):
            var = tk.BooleanVar(value=False)
            ttk.Checkbutton(ticks, text=self._short(i), variable=var, command=self._ticks_changed).pack(
                side="left", padx=2)
            self.norm_checks.append(var)
        self.explain = ttk.Label(body, text="", wraplength=520, foreground="#444", justify="left")
        self.explain.grid(row=2, column=0, columnspan=4, sticky="w", pady=2)
        ttk.Label(body, text="Sum only over").grid(row=3, column=0, sticky="w")
        self.window_axis = tk.StringVar()
        self.window_combo = ttk.Combobox(body, textvariable=self.window_axis, state="readonly", width=16)
        self.window_combo.grid(row=3, column=1, sticky="w")
        self.norm_from, self.norm_to = tk.StringVar(), tk.StringVar()
        ttk.Entry(body, textvariable=self.norm_from, width=9).grid(row=3, column=2)
        ttk.Entry(body, textvariable=self.norm_to, width=9).grid(row=3, column=3, padx=2)
        self.norm_by_index = tk.BooleanVar(value=False)
        mode = ttk.Frame(body)
        mode.grid(row=4, column=1, columnspan=3, sticky="w")
        ttk.Radiobutton(mode, text="by value", variable=self.norm_by_index, value=False).pack(side="left")
        ttk.Radiobutton(mode, text="by index", variable=self.norm_by_index, value=True).pack(side="left", padx=4)
        ttk.Label(body, text="(optional window: blank = all the points)", foreground="#555").grid(
            row=5, column=1, columnspan=3, sticky="w")
        self.to_peak = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="normalise to the peak instead of the sum", variable=self.to_peak,
                        command=self._ticks_changed).grid(row=6, column=0, columnspan=4, sticky="w", pady=4)
        self.preset_var.set(names[0])
        self._preset_chosen()

    def _dims(self):
        return [i for i, var in enumerate(self.norm_checks) if var.get()]

    def _preset_chosen(self):
        text = self.preset_var.get()
        for name, dims in self.presets:
            if name == text:
                for i, var in enumerate(self.norm_checks):
                    var.set(i in dims)
        self._ticks_changed()

    def _ticks_changed(self):
        dims = self._dims()
        match = next((name for name, preset in self.presets if tuple(preset) == tuple(dims)),
                     "custom (tick the axes below)")
        self.preset_var.set(match)
        labels = [self._short(d) for d in dims]
        self.window_combo.configure(values=labels)
        if self.window_axis.get() not in labels:
            self.window_axis.set(labels[-1] if labels else "")
        what = "maximum" if self.to_peak.get() else "total"
        if not dims:
            text = "Tick the axes to sum over, or pick a preset above."
        elif len(dims) > 2:
            text = "Sum over one axis (lines) or two (planes), not three."
        elif len(dims) == len(self.norm_checks):
            text = "The whole dataset is divided by its own %s." % what
        else:
            kept = [self._short(i) for i in range(len(self.norm_checks)) if i not in dims]
            text = "Each %s over %s is divided by its own %s — one factor for every %s." % (
                "line" if len(dims) == 1 else "plane", " × ".join(labels), what, " and ".join(kept))
        self.explain.configure(text=text)

    def _compress_page(self, body):
        self.factors = []
        for i, axis in enumerate(self.axes):
            ttk.Label(body, text=self._caption(i)).grid(row=i, column=0, sticky="w", padx=(0, 6))
            var = tk.StringVar(value="1")
            box = tk.Spinbox(body, from_=1, to=max(1, int(axis.size)), textvariable=var, width=6,
                             command=self._compress_note)
            box.grid(row=i, column=1, sticky="w")
            box.bind("<KeyRelease>", lambda e: self._compress_note())
            self.factors.append(var)
        self.compress_label = ttk.Label(body, text="")
        self.compress_label.grid(row=len(self.axes), column=0, columnspan=2, sticky="w", pady=4)
        self._compress_note()

    def _factor_values(self):
        try:
            return [max(1, int(float(v.get()))) for v in self.factors]
        except ValueError:
            raise ValueError("The factors are whole numbers (1 leaves an axis alone).")

    def _compress_note(self):
        try:
            factors = self._factor_values()
        except ValueError:
            return
        sizes = [axis.size // f for axis, f in zip(self.axes, factors)]
        before = int(np.prod([axis.size for axis in self.axes]))
        after = int(np.prod(sizes)) if all(sizes) else 0
        self.compress_label.configure(text="Result: %s  (%.1f%% of the points)" % (
            " x ".join(str(s) for s in sizes), 100.0 * after / before if before else 0))

    # -- applying -----------------------------------------------------------------------
    def settings_and_run(self):
        """``(settings recorded with the results, run(values, axes) -> (values, axes))``, read now."""
        if self.operation == "truncate":
            bounds = [(number(lo.get()), number(hi.get())) for lo, hi in self.trunc_vars]
            by_index = bool(self.by_index.get())
            if all(lo is None and hi is None for lo, hi in bounds):
                raise ValueError("Set at least one bound to truncate.")
            return ({"bounds": [list(b) for b in bounds], "by": "index" if by_index else "value"},
                    lambda values, axes: truncate(values, axes, bounds, by_index=by_index))
        if self.operation == "normalise":
            dims = self._dims()
            if not dims:
                raise ValueError("Tick the axis (or two axes) to sum over.")
            if len(dims) > 2:
                raise ValueError("Sum over one axis (lines) or two (planes), not three.")
            window = (number(self.norm_from.get()), number(self.norm_to.get()))
            labels = [self._short(d) for d in dims]
            window_dim = dims[labels.index(self.window_axis.get())] if self.window_axis.get() in labels else None
            by_index, to_peak = bool(self.norm_by_index.get()), bool(self.to_peak.get())
            settings = {"along": [self.axis_names[d] for d in dims], "window": list(window),
                        "by": "index" if by_index else "value", "to_peak": to_peak}
            if window != (None, None) and window_dim is not None:
                settings["window_on"] = self.axis_names[window_dim]
            return (settings, lambda values, axes: (self_normalize(values, axes, dims, window=window,
                                                                   by_index=by_index, to_peak=to_peak,
                                                                   window_dim=window_dim), axes))
        factors = self._factor_values()
        if all(f == 1 for f in factors):
            raise ValueError("Set a factor above 1 on at least one axis.")
        return {"factors": factors}, lambda values, axes: compress(values, axes, factors)

    def apply(self):
        try:
            settings, run = self.settings_and_run()
        except ValueError as exc:
            T.warning(self, self.title(), str(exc))
            return None
        if self.kind == "spem_4d":
            gigabytes = int(np.prod([a.size for a in self.axes])) * len(self.datasets) * 8 / 1e9
            if gigabytes >= 2.0 and not T.ask_yes_no(
                    self, self.title(), "This reads about %.1f GB of cube into memory (%d spatial scan(s)). "
                                        "Continue?" % (gigabytes, len(self.datasets))):
                return None
        datasets, names = list(self.datasets), self.axis_names

        def work(report):
            out = []
            for index, (name, data) in enumerate(datasets):
                report(index / float(len(datasets)), "%s (%d of %d)" % (name, index + 1, len(datasets)))
                try:
                    values, axes = values_and_axes(data, names)
                    out.append(run(values, axes))
                except Exception as exc:                    # noqa: BLE001
                    raise ValueError("%s: %s" % (name, exc))
            return out
        try:
            results = T.run_blocking(self, self.title(), work)
        except T.JobCancelled:
            return None
        except ValueError as exc:
            T.warning(self, self.title(), str(exc))
            return None
        created = []
        for (name, data), (new_values, new_axes) in zip(datasets, results):
            by_name = dict(zip(names, new_axes))
            order = CONSTRUCTOR_AXES.get(data.kind, names)
            created.append(MemoryData(
                data.kind, tuple(by_name[n] for n in order), new_values, dict(data.scan.labels),
                source_label="%s%s" % (name, self.suffix), parameters=settings, prefix=self.prefix,
                source_path=getattr(data, "path", ""), source_info=dict(data.scan.info),
                source_motors=dict(getattr(data.scan, "fourd_info", None) or {})))
        self.created = created
        if self.on_created is not None:
            self.on_created(created)
        self.note.configure(text="Created %d dataset(s) ending in “%s”: %s" % (
            len(created), self.suffix.strip(), " x ".join(str(a.size) for a in results[0][1])))
        return created
