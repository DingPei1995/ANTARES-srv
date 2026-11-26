"""
tkviewer/repeats.py
===================
"Sum repeated scans" (Combine... -> Sum repeated scans), in Tk, after ARPES viewer's ui/panels/repeats.py:
a measurement taken in batches, checked and added back together. Its three steps are three boxes of one
window, top to bottom:

1. **Are these repeats?** -- the grid and the recorded conditions of every scan against the first (a value
   that differs is marked).
2. **Has the sample changed?** -- **Compare the scans**: each scan against the sum of the others: chi2 per
   point, count rate and energy shift, the changed ones flagged; click a row for its EDC against the rest.
3. **Sum** -- which scans go in (the changed ones start unticked), whether the energy shifts are undone, sum
   or mean, the name; **Sum to list**.

The arithmetic is ARPES viewer's ``tools.processing.repeats`` (converted).
"""
import numpy as np
import tkinter as tk
from tkinter import ttk

from arpes_viewer.loader.scan import axis_slots
from arpes_viewer.tools.processing import cutops
from arpes_viewer.tools.processing import process as P
from arpes_viewer.tools.processing import repeats as R
from tkviewer import tkbase as T
from tkviewer.data import MemoryData


class RepeatsWindow(tk.Toplevel):
    """Sum repeats of one measurement: ``datasets`` is ``[(name, data), ...]``, all of one kind."""

    def __init__(self, parent, datasets, on_created=None, existing_names=None):
        self.datasets = list(datasets)
        self.names = [name for name, _ in self.datasets]
        self.kind = self.datasets[0][1].kind
        if any(data.kind != self.kind for _, data in self.datasets):
            raise ValueError("Repeated scans are one measurement taken again: select datasets of one kind only.")
        tk.Toplevel.__init__(self, parent)
        self.title("Sum repeated scans")
        self.geometry("1000x860")
        self.on_created = on_created
        self._existing = existing_names or (lambda: [])
        self.slots = axis_slots(self.kind, "constructor")
        self.axes = [tuple(np.asarray(getattr(data.scan, s), dtype=float) for s in self.slots)
                     for _, data in self.datasets]
        self.labels = dict(self.datasets[0][1].scan.labels or {})
        self.energy_dim = len(self.slots) - 1
        self.diagnosis = None
        self.result = None
        try:
            self.plan = R.grid_plan(self.axes)
            self.plan_problem = ""
        except ValueError as exc:
            self.plan, self.plan_problem = None, str(exc)
        self._build_check()
        self._build_compare()
        self._build_sum()
        self.status = ttk.Label(self, text="", anchor="w", relief="sunken")
        self.status.pack(side="bottom", fill="x")

    def values(self, i):
        data = self.datasets[i][1]
        return np.asarray(data.cut_frame if self.kind == "cut" else data.scan.value, dtype=float)

    # -- 1 ---------------------------------------------------------------------------------
    def _build_check(self):
        box = ttk.LabelFrame(self, text="1. Are these repeats?", padding=4)
        box.pack(fill="x", padx=6, pady=4)
        infos = [dict(data.scan.info or {}) for _, data in self.datasets]
        quantities = [row[0] for row in cutops.metadata_differences(infos[0], infos[0])]
        for info in infos[1:]:
            for row in cutops.metadata_differences(infos[0], info):
                if row[0] not in quantities:
                    quantities.append(row[0])
        columns = ["scan", "points"] + ["q%d" % i for i in range(len(quantities))]
        table = ttk.Treeview(box, columns=columns, show="headings", height=min(6, len(self.names)))
        table.heading("scan", text="Scan")
        table.heading("points", text="Points")
        table.column("scan", width=220)
        table.column("points", width=90)
        for i, quantity in enumerate(quantities):
            table.heading("q%d" % i, text=quantity)
            table.column("q%d" % i, width=90)
        table.tag_configure("differs", background="#ffe2b8")
        for i, name in enumerate(self.names):
            rows = {r[0]: r for r in cutops.metadata_differences(infos[0], infos[i])}
            cells, differs = [name, " × ".join(str(a.size) for a in self.axes[i])], False
            for quantity in quantities:
                row = rows.get(quantity)
                cells.append("" if row is None or row[2] is None else str(row[2]))
                differs = differs or bool(row is not None and row[3])
            table.insert("", "end", values=cells, tags=("differs",) if differs else ())
        table.pack(fill="x")
        if self.plan_problem:
            text = "Cannot be summed: %s" % self.plan_problem
        elif self.plan["exact"]:
            text = "All scans are on the same grid, point for point: they are added as measured."
        else:
            text = "Grids differ: %s." % "; ".join(self.plan["notes"])
        ttk.Label(box, text=text + "  (Orange: a recorded value that differs from the first scan's -- a "
                                   "different position or photon energy is a different measurement: leave it "
                                   "out in 3.)", wraplength=950, justify="left").pack(anchor="w")

    # -- 2 ---------------------------------------------------------------------------------
    def _build_compare(self):
        box = ttk.LabelFrame(self, text="2. Has the sample changed?", padding=4)
        box.pack(fill="both", expand=True, padx=6, pady=4)
        top = ttk.Frame(box)
        top.pack(fill="x")
        button = ttk.Button(top, text="Compare the scans", command=self.compare)
        button.pack(side="left")
        if self.plan is None:
            button.state(["disabled"])
        self.compare_status = ttk.Label(top, text="", wraplength=780, justify="left")
        self.compare_status.pack(side="left", padx=6)
        row = ttk.Frame(box)
        row.pack(fill="both", expand=True)
        columns = (("scan", "Scan", 220), ("counts", "Counts (rel.)", 90), ("chi2", "χ² / point", 90),
                   ("shift", "E shift (meV)", 90), ("verdict", "Verdict", 90))
        self.diag_table = ttk.Treeview(row, columns=[c[0] for c in columns], show="headings", height=6,
                                       selectmode="browse")
        for key, text, width in columns:
            self.diag_table.heading(key, text=text)
            self.diag_table.column(key, width=width)
        self.diag_table.tag_configure("changed", background="#f7c6c5")
        self.diag_table.bind("<<TreeviewSelect>>", lambda e: self._show_scan())
        self.diag_table.pack(side="left", fill="y")
        self.plot = T.PlotFrame(row, figsize=(5.5, 3.0), toolbar=False)
        self.plot.pack(side="left", fill="both", expand=True)
        self.ax_trend = self.plot.figure.add_subplot(121)
        self.ax_edc = self.plot.figure.add_subplot(122)
        self.plot.figure.subplots_adjust(left=0.1, right=0.98, bottom=0.18, top=0.92, wspace=0.35)

    def compare(self, background=True):
        if self.plan is None:
            return None

        def work(report=None):
            return R.diagnose(self.values, len(self.datasets), self.axes, self.energy_dim, self.plan,
                              progress=report)
        if background:
            try:
                self.diagnosis = T.run_blocking(self, "Comparing the scans", work)
            except T.JobCancelled:
                return None
        else:
            self.diagnosis = work()
        self._fill_diagnosis()
        return self.diagnosis

    def _fill_diagnosis(self):
        d = self.diagnosis
        self.diag_table.delete(*self.diag_table.get_children())
        for i, name in enumerate(self.names):
            self.diag_table.insert("", "end", iid="s%d" % i, tags=("changed",) if d.flags[i] else (), values=(
                name, "%.3f" % d.relative_totals[i], "%.2f" % d.chi2[i], "%+.1f" % (d.shifts[i] * 1000),
                "changed" if d.flags[i] else "consistent"))
        flagged = sum(d.flags)
        self.compare_status.configure(text=(
            "%d of %d scans look changed; they are left out in 3 unless you tick them back in." % (
                flagged, len(self.names)) if flagged else "No scan stands out from the others.")
            + ("" if not d.notes else " Note: " + "; ".join(d.notes) + "."))
        ax = self.ax_trend
        ax.clear()
        x = np.arange(1, len(self.names) + 1)
        ax.plot(x, d.chi2, "o-", color="#1f6f8b", label="χ² / point")
        ax.plot(x, d.relative_totals, "s-", color="#999999", label="counts rel.")
        for i in np.flatnonzero(d.flags):
            ax.plot([x[i]], [d.chi2[i]], "o", ms=12, mfc="none", mec="#d9534f", mew=2)
        ax.set_xlabel("scan", fontsize=8)
        ax.legend(fontsize=7)
        ax.tick_params(labelsize=7)
        for i, var in enumerate(self.include_vars):
            var.set(not d.flags[i])
        self._enter_sum()
        worst = int(np.argmax(np.where(np.isfinite(d.chi2), d.chi2, -1)))
        self.diag_table.selection_set("s%d" % worst)
        self._show_scan()

    def _show_scan(self):
        selected = self.diag_table.selection()
        if not selected or self.diagnosis is None:
            return
        i = int(selected[0][1:])
        target = self.plan["target"]
        profiles = [R.edc_profile(R.onto_grid(self.values(j), self.axes[j], target), self.energy_dim)
                    for j in range(len(self.names))]
        mine = profiles[i]
        rest = np.sum(profiles, axis=0) - mine
        energy = target[self.energy_dim]
        ax = self.ax_edc
        ax.clear()
        scale = lambda c: c / (np.nanmax(c) or 1.0)          # noqa: E731
        ax.plot(energy, scale(rest), color="#888888", lw=2, label="the others")
        ax.plot(energy, scale(mine), color="#d9534f", lw=1.5, label=self.names[i][:30])
        ax.set_xlabel(self.labels.get(self.slots[-1], "Energy"), fontsize=8)
        ax.set_title("EDC (normalised)", fontsize=8)
        ax.legend(fontsize=7)
        ax.tick_params(labelsize=7)
        self.plot.draw()

    # -- 3 ---------------------------------------------------------------------------------
    def _build_sum(self):
        box = ttk.LabelFrame(self, text="3. Sum", padding=4)
        box.pack(fill="x", padx=6, pady=4)
        ticks = ttk.Frame(box)
        ticks.pack(fill="x")
        self.include_vars = []
        for i, name in enumerate(self.names):
            var = tk.BooleanVar(value=True)
            ttk.Checkbutton(ticks, text=name, variable=var, command=self._summary).grid(
                row=i // 3, column=i % 3, sticky="w", padx=4)
            self.include_vars.append(var)
        self.align = tk.BooleanVar(value=False)
        ttk.Checkbutton(box, text="Undo the energy shifts before summing (the energy axis is then cropped to the "
                                  "range all scans still cover)", variable=self.align,
                        command=self._summary).pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="Combine as").pack(side="left")
        self.mode = tk.StringVar(value="Sum (counts stay counts)")
        ttk.Combobox(row, textvariable=self.mode, state="readonly", width=24,
                     values=["Sum (counts stay counts)", "Mean"]).pack(side="left", padx=4)
        ttk.Label(row, text="Name").pack(side="left", padx=(12, 2))
        self.name_var = tk.StringVar(value=self._default_name())
        ttk.Entry(row, textvariable=self.name_var, width=50).pack(side="left", fill="x", expand=True)
        self.sum_summary = ttk.Label(box, text="")
        self.sum_summary.pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Sum to list", command=self.sum_to_list).pack(side="left")
        ttk.Button(row, text="Close", command=self.destroy).pack(side="right")
        self._summary()

    def _default_name(self):
        base = "%s [combined ×%d summed]" % (self.names[0], len(self.names))
        taken = set(self._existing())
        name, n = base, 2
        while name in taken:
            name = "%s %d" % (base, n)
            n += 1
        return name

    def _enter_sum(self):
        if self.diagnosis is not None:
            step = R._step(self.plan["target"][self.energy_dim])
            kept = [abs(s) for s, flagged in zip(self.diagnosis.shifts, self.diagnosis.flags) if not flagged] \
                or [0.0]
            self.align.set(bool(np.nanmax(kept) > step / 3))
        self._summary()

    def included(self):
        return [i for i, var in enumerate(self.include_vars) if var.get()]

    def _summary(self):
        chosen = self.included()
        left = [self.names[i] for i in range(len(self.names)) if i not in chosen]
        self.sum_summary.configure(text="%d of %d scans go in.%s" % (
            len(chosen), len(self.names), " Left out: %s." % ", ".join(left) if left else ""))

    def build(self):
        """The summed dataset (not yet listed)."""
        include = self.included()
        if not include:
            raise ValueError("Tick at least one scan.")
        if self.plan is None:
            raise ValueError(self.plan_problem)
        shifts = self.diagnosis.shifts if (self.align.get() and self.diagnosis is not None) else None
        mode = "mean" if self.mode.get() == "Mean" else "sum"
        axes, values, notes = R.sum_repeats(self.values, self.axes, include, self.energy_dim, shifts=shifts,
                                            mode=mode)
        first = self.datasets[include[0]][1]
        name = self.name_var.get().strip() or self._default_name()
        members = [self.names[i] for i in include]
        left = [self.names[i] for i in range(len(self.names)) if i not in include]
        parameters = {"members": members, "left_out": left, "mode": mode, "aligned": shifts is not None,
                      "notes": " ".join(notes)}
        if self.diagnosis is not None:
            parameters["chi2"] = np.asarray(self.diagnosis.chi2, dtype=float)
            parameters["shift_eV"] = np.asarray(self.diagnosis.shifts, dtype=float)
        info = P.record_step(dict(first.scan.info or {}), P.Step(
            "sum_repeats", {"n": len(members), "mode": mode, "aligned": shifts is not None},
            source=", ".join(members)))
        return MemoryData(self.kind, axes, values, dict(first.scan.labels or {}), source_label=name,
                          parameters=parameters, prefix="repeats", source_path=getattr(first, "path", ""),
                          source_info=info, source_motors=dict(getattr(first.scan, "fourd_info", {}) or {}))

    def sum_to_list(self):
        try:
            self.result = T.with_wait_cursor(self, self.build)
        except ValueError as exc:
            self.status.configure(text=str(exc))
            return None
        if self.on_created is not None:
            self.on_created(self.result)
        self.status.configure(text="Added %s to the list." % self.result.source_label)
        return self.result
