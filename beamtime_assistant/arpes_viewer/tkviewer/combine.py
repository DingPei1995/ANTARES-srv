"""
tkviewer/combine.py
===================
**Combine...** (under the main list), in Tk, after ARPES viewer's combine_selected (app.py) and
CombineCutsDialog (ui/panels/stackcuts.py). Two or more datasets of one kind, three ways:

- **Stack** (cuts only): each cut one slice of a new map, along an axis you name (temperature, gate
  voltage, photon energy ...: role, name, unit, start, step), the value of each cut shown beside its name.
  Cuts whose energy windows differ are cut to the range they share first.
- **Join** (cuts, maps, kz maps, k-maps): the pieces of one measurement end to end along one of their own
  axes; the range of each piece and the result are shown before anything is done.
- **Sum repeated scans**: the repeated-scans window (tkviewer/repeats.py).

The order can be changed (Move up / Move down / Reverse). The computing is ARPES viewer's
(``arpes_viewer.combine_model``, ``tools.processing.stackcuts`` / ``combine``, converted).
"""
import numpy as np
import tkinter as tk
from tkinter import ttk

from arpes_viewer.combine_model import ROLES, combined_dataset, joined_dataset
from arpes_viewer.loader.registry import AXIS_ROLES
from arpes_viewer.loader.scan import CUBE_KINDS, axis_slots
from arpes_viewer.tools.processing import combine as C
from arpes_viewer.tools.processing import stackcuts
from tkviewer import tkbase as T


def describe(datasets):
    """What the dialog needs of ``datasets`` ([(name, data), ...], one kind):
    ``(kind, pieces, stack_problem, truncation)``."""
    kind = datasets[0][1].kind
    if kind != "cut" and kind not in CUBE_KINDS:
        raise ValueError("A %s cannot be combined; cuts, maps, kz maps and k-maps can." % kind)
    slots = axis_slots(kind, "constructor")
    pieces = []
    for _name, data in datasets:
        labels = dict(data.scan.labels or {})
        pieces.append((tuple(np.asarray(getattr(data.scan, slot), dtype=float) for slot in slots),
                       [labels.get(slot, slot) for slot in slots]))
    stack_problem, truncation = "", None
    if kind == "cut":
        described = [(name, (data.scan.x, data.scan.y), data.cut_frame, dict(data.scan.labels or {}))
                     for name, data in datasets]
        stack_problem = stackcuts.compatibility(described)
        if stack_problem:
            try:
                truncation = stackcuts.truncation_plan(described)
            except ValueError as exc:
                stack_problem = ("Stacking needs cuts with at least one axis the same, point for point, and "
                                 "overlapping ranges on the other: %s (%s)" % (exc, stack_problem))
            else:
                stack_problem = ""
    else:
        stack_problem = "only cuts are stacked"
    return kind, pieces, stack_problem, truncation


class CombineDialog(tk.Toplevel):
    """How to combine ``datasets`` and in which order; ``on_created(data)`` lists the result,
    ``on_sum(datasets)`` opens the repeated-scans window."""

    def __init__(self, parent, datasets, on_created=None, on_sum=None, unique_name=None):
        tk.Toplevel.__init__(self, parent)
        self.title("Combine datasets")
        self.geometry("560x640")
        self.datasets = list(datasets)
        self.names = [name for name, _ in self.datasets]
        self.on_created, self.on_sum = on_created, on_sum
        self.unique_name = unique_name or (lambda name: name)
        self.kind, self.pieces, self.stack_problem, self.truncation = describe(self.datasets)
        self.result = None
        self._order = list(range(len(self.names)))

        frame = ttk.Frame(self, padding=8)
        frame.pack(fill="both", expand=True)
        how = ttk.LabelFrame(frame, text="How to combine", padding=4)
        how.pack(fill="x")
        can_stack = self.kind == "cut" and not self.stack_problem
        self.mode = tk.StringVar(value="stack" if can_stack else "join")
        stack = ttk.Radiobutton(how, text="Stack cuts into a new map, along an axis you name", variable=self.mode,
                                value="stack", command=self._mode_changed)
        stack.pack(anchor="w")
        if not can_stack:
            stack.state(["disabled"])
        ttk.Radiobutton(how, text="Join pieces end to end (data taken in segments)", variable=self.mode,
                        value="join", command=self._mode_changed).pack(anchor="w")
        ttk.Radiobutton(how, text="Sum repeated scans (the same measurement taken again and again)",
                        variable=self.mode, value="sum", command=self._mode_changed).pack(anchor="w")
        note = (self.stack_problem if self.kind == "cut" else "") or (self.truncation or {}).get("note", "")
        if note:
            ttk.Label(how, text=note, wraplength=500, foreground="#8a4b00", justify="left").pack(anchor="w")

        # the new axis of a stack
        self.stack_page = ttk.Frame(frame, padding=(0, 6))
        self.role_var = tk.StringVar()
        self.role_names = {}
        for role in ROLES:
            label, unit, _ = AXIS_ROLES[role]
            self.role_names["%s (%s)" % (label, unit) if unit else label] = role
        self.vars = {k: tk.StringVar() for k in ("name", "unit", "start", "step")}
        self.vars["start"].set("0")
        self.vars["step"].set("1")
        ttk.Label(self.stack_page, text="New axis is").grid(row=0, column=0, sticky="w")
        combo = ttk.Combobox(self.stack_page, textvariable=self.role_var, state="readonly", width=28,
                             values=list(self.role_names))
        combo.grid(row=0, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self._role_changed())
        for row, (key, text) in enumerate((("name", "Name"), ("unit", "Unit"), ("start", "Start"),
                                           ("step", "Step")), 1):
            ttk.Label(self.stack_page, text=text).grid(row=row, column=0, sticky="w")
            entry = ttk.Entry(self.stack_page, textvariable=self.vars[key], width=20)
            entry.grid(row=row, column=1, sticky="w")
            entry.bind("<KeyRelease>", lambda e: self.show())
        self.role_var.set(next(iter(self.role_names)))

        # what a join is along
        self.join_page = ttk.Frame(frame, padding=(0, 6))
        labels = self.pieces[0][1]
        self.join_labels = [label or "axis %d" % (i + 1) for i, label in enumerate(labels)]
        self.join_var = tk.StringVar(value=self.join_labels[C.guess_join_axis([a for a, _ in self.pieces])])
        ttk.Label(self.join_page, text="Join along").grid(row=0, column=0, sticky="w")
        combo = ttk.Combobox(self.join_page, textvariable=self.join_var, state="readonly", width=30,
                             values=self.join_labels)
        combo.grid(row=0, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self.show())
        self.overlaps = {"Average them": "average", "Keep the earlier piece (in the order below)": "first",
                         "Keep the later piece (in the order below)": "last"}
        self.overlap_var = tk.StringVar(value="Average them")
        ttk.Label(self.join_page, text="Where pieces overlap").grid(row=1, column=0, sticky="w")
        combo = ttk.Combobox(self.join_page, textvariable=self.overlap_var, state="readonly", width=40,
                             values=list(self.overlaps))
        combo.grid(row=1, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self.show())
        self.join_summary = ttk.Label(self.join_page, text="", wraplength=500, justify="left")
        self.join_summary.grid(row=2, column=0, columnspan=2, sticky="w", pady=4)

        self.sum_page = ttk.Label(frame, text="Combine opens the repeated-scans window: it checks the selected "
                                              "datasets are one measurement on one grid, gives each scan's "
                                              "χ² against the others, can line up a drifting energy "
                                              "scale, and sums the scans you keep.", wraplength=500,
                                  justify="left")

        self.order_frame = ttk.Frame(frame)
        self.order_frame.pack(side="bottom", fill="both", expand=True)
        ttk.Label(self.order_frame, text="Order:").pack(anchor="w")
        self.listbox = tk.Listbox(self.order_frame, height=8, exportselection=False)
        self.listbox.pack(fill="both", expand=True)
        row = ttk.Frame(self.order_frame)
        row.pack(fill="x", pady=2)
        ttk.Button(row, text="Move up", command=lambda: self.move(-1)).pack(side="left")
        ttk.Button(row, text="Move down", command=lambda: self.move(1)).pack(side="left", padx=2)
        ttk.Button(row, text="Reverse", command=self.reverse).pack(side="left")
        buttons = ttk.Frame(self.order_frame)
        buttons.pack(fill="x", pady=(6, 0))
        self.ok = ttk.Button(buttons, text="Combine", command=self.combine)
        self.ok.pack(side="left")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        self._role_changed()
        self._mode_changed()

    # -- choices --------------------------------------------------------------------------
    def _role_changed(self):
        role = self.role_names[self.role_var.get()]
        label, unit, _ = AXIS_ROLES[role]
        self.vars["name"].set(label)
        self.vars["unit"].set(unit)
        self.show()

    def _mode_changed(self):
        mode = self.mode.get()
        for page, wanted in ((self.stack_page, "stack"), (self.join_page, "join"), (self.sum_page, "sum")):
            if mode == wanted:
                page.pack(fill="x", before=self.order_frame)
            else:
                page.pack_forget()
        self.show()

    def order(self):
        return list(self._order)

    def set_order(self, order):
        self._order = list(order)
        self.show()

    def move(self, delta):
        selected = self.listbox.curselection()
        if not selected:
            return
        row = selected[0]
        target = row + delta
        if not 0 <= target < len(self._order):
            return
        self._order[row], self._order[target] = self._order[target], self._order[row]
        self.show()
        self.listbox.selection_set(target)

    def reverse(self):
        self.set_order(self._order[::-1])

    def join_axis(self):
        return self.join_labels.index(self.join_var.get())

    def overlap(self):
        return self.overlaps[self.overlap_var.get()]

    def stack_values(self):
        start = float(self.vars["start"].get())
        step = float(self.vars["step"].get())
        if step == 0:
            raise ValueError("the step is zero")
        return stackcuts.stack_axis(len(self._order), start, step)

    def join_plan(self):
        try:
            return C.plan([self.pieces[i][0] for i in self._order], self.join_axis(),
                          [self.names[i] for i in self._order])
        except ValueError as exc:
            return str(exc)

    def show(self):
        if not hasattr(self, "listbox"):
            return
        self.listbox.delete(0, "end")
        mode, ok = self.mode.get(), True
        if mode == "stack":
            try:
                values = self.stack_values()
            except ValueError:
                values, ok = [None] * len(self._order), False
            unit = self.vars["unit"].get().strip()
            for value, i in zip(values, self._order):
                prefix = ("%g %s" % (value, unit)).rstrip() + "   ←  " if value is not None else ""
                self.listbox.insert("end", prefix + self.names[i])
        elif mode == "join":
            axis = self.join_axis()
            for i in self._order:
                values = np.asarray(self.pieces[i][0][axis], dtype=float)
                self.listbox.insert("end", "%.4g to %.4g (%d pts)   ←  %s" % (
                    values.min(), values.max(), values.size, self.names[i]))
            plan = self.join_plan()
            ok = isinstance(plan, dict)
            if not ok:
                self.join_summary.configure(text="Cannot join: %s" % plan, foreground="#c00000")
            else:
                joined = plan["axes"][axis]
                text = "Result: %.4g to %.4g along the joined axis, %s points%s" % (
                    joined[0], joined[-1], " × ".join(str(a.size) for a in plan["axes"]),
                    ", values copied as measured." if plan["exact"] and not plan["resampled"] else ".")
                if plan["notes"]:
                    text += "\n" + "\n".join("• %s" % n for n in plan["notes"])
                self.join_summary.configure(text=text, foreground="#222")
        else:
            for i in self._order:
                self.listbox.insert("end", self.names[i])
        self.ok.state(["!disabled"] if ok else ["disabled"])

    # -- doing it -------------------------------------------------------------------------
    def combine(self):
        mode, order = self.mode.get(), self.order()
        if mode == "sum":
            datasets = [self.datasets[i] for i in order]
            self.destroy()
            return self.on_sum(datasets) if self.on_sum is not None else None
        first = self.names[order[0]]
        try:
            if mode == "stack":
                role = self.role_names[self.role_var.get()]
                name = self.vars["name"].get().strip()
                label = self.unique_name("%s + %d [combined %s]" % (first, len(order) - 1, name or "stack"))
                result = T.with_wait_cursor(self, combined_dataset, self.datasets, order, role, name,
                                            self.vars["unit"].get().strip(), self.stack_values(), label,
                                            self.truncation)
            else:
                plan = self.join_plan()
                if not isinstance(plan, dict):
                    T.info(self, "Combine datasets", "Cannot join: %s" % plan)
                    return None
                label = self.unique_name("%s + %d [combined joined]" % (first, len(order) - 1))
                result = T.with_wait_cursor(self, joined_dataset, self.datasets, order, self.join_axis(),
                                            self.overlap(), label)
        except ValueError as exc:
            T.warning(self, "Combine datasets", str(exc))
            return None
        self.result = result
        if self.on_created is not None:
            self.on_created(result)
        self.destroy()
        return result
