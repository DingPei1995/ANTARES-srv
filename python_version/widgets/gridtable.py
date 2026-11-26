# -*- coding: utf-8 -*-
"""
GridTable: an editable table for Tk 8.5 (Qt's QTableWidget with cell widgets, as the scan forms
use it). One row per record, one column per field:

    "bool"     a check box
    "option"   a drop-down (choices fixed, or typed when `editable`)
    anything else  a text field

Row numbers on the left; the row whose cell has the keyboard focus is the current row
(`current_row()`, `on_current(row)`). `set_usable(row, key, flag)` greys and locks a cell (the
cells the acquisition mode of that row does not use).
"""
import tkinter as tk
from tkinter import ttk

from . import style, tkutil

GREY, WHITE = "#d1d5db", "#ffffff"


class GridTable(tk.Frame):
    def __init__(self, parent, columns, combo=None, on_current=None, on_change=None, max_rows=100, field_width=9):
        """columns: [{"key", "label", "type", ...}]. combo(column, value, parent) -> ttk.Combobox for
        "option" columns. on_change(row, key) after a drop-down changed."""
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1)
        self.columns, self.combo_factory = columns, combo
        self.on_current, self.on_change = on_current, on_change
        self.max_rows, self.field_width = max_rows, field_width
        self.rows = []                                  # [{key: (widget, variable)}]
        self.row_labels = []
        self.current = -1
        tkutil.label(self, "", "tableHead", background=style.CARD).grid(row=0, column=0)
        for col, column in enumerate(columns, 1):
            tkutil.label(self, column["label"], "tableHead", background="#f8fafc", anchor="center",
                         wraplength=110).grid(row=0, column=col, sticky="nsew", padx=1, pady=(0, 2))

    def row_count(self):
        return len(self.rows)

    def add_row(self, values=None):
        """values: {key: value}. -> False when the table is full."""
        values = values or {}
        if len(self.rows) >= self.max_rows:
            return False
        r = len(self.rows)
        number = tkutil.label(self, str(r + 1), "muted", background=style.CARD, width=3, anchor="e")
        number.grid(row=r + 1, column=0, padx=(2, 4))
        self.row_labels.append(number)
        cells = {}
        for col, column in enumerate(self.columns, 1):
            value = values.get(column["key"], column.get("default"))
            if column["type"] == "bool":
                var = tk.BooleanVar(value=bool(value) if value not in ("false", "False") else False)
                widget = tk.Checkbutton(self, variable=var, background=WHITE, activebackground=WHITE,
                                        highlightthickness=0)
            elif column["type"] == "option":
                widget = self.combo_factory(column, value, self) if self.combo_factory else \
                    ttk.Combobox(self, values=list(column.get("choices") or []), width=self.field_width)
                var = None
                if column["key"] == "mode" or self.on_change:
                    widget.bind("<<ComboboxSelected>>", lambda _e, w=widget, k=column["key"]:
                                self._combo_changed(w, k))
            else:
                var = tk.StringVar(value="" if value is None else str(value))
                widget = tk.Entry(self, textvariable=var, width=self.field_width, relief="solid", borderwidth=1,
                                  highlightthickness=0, font=style.font("mono"), background=WHITE,
                                  disabledbackground=GREY)
            widget.grid(row=r + 1, column=col, sticky="nsew", padx=1, pady=1)
            widget.bind("<FocusIn>", lambda _e, w=widget: self._focus(w), add="+")
            cells[column["key"]] = (widget, var)
        self.rows.append(cells)
        return True

    def remove_last(self):
        if not self.rows:
            return
        for widget, _var in self.rows.pop().values():
            widget.destroy()
        self.row_labels.pop().destroy()
        if self.current >= len(self.rows):
            self.current = len(self.rows) - 1

    def clear(self):
        while self.rows:
            self.remove_last()
        self.current = -1

    def _row_of(self, widget):
        for r, cells in enumerate(self.rows):
            if any(w is widget for w, _ in cells.values()):
                return r
        return -1

    def _focus(self, widget):
        r = self._row_of(widget)
        if r >= 0 and r != self.current:
            self.current = r
            for i, label in enumerate(self.row_labels):
                label.configure(foreground=style.ACCENT if i == r else style.MUTED,
                                font=style.font("bold" if i == r else "plain"))
            if self.on_current is not None:
                self.on_current(r)

    def select_row(self, r):
        if 0 <= r < len(self.rows):
            first = next(iter(self.rows[r].values()))[0]
            self._focus(first)

    def _combo_changed(self, widget, key):
        r = self._row_of(widget)
        if self.on_change is not None and r >= 0:
            self.on_change(r, key)

    def current_row(self):
        return self.current if 0 <= self.current < len(self.rows) else (0 if self.rows else -1)

    def cell(self, r, key):
        return self.rows[r][key][0]

    def get(self, r, key):
        widget, var = self.rows[r][key]
        column = next(c for c in self.columns if c["key"] == key)
        if column["type"] == "bool":
            return bool(var.get())
        if column["type"] == "option":
            return widget.get().strip()
        return var.get().strip()

    def set(self, r, key, value):
        widget, var = self.rows[r][key]
        column = next(c for c in self.columns if c["key"] == key)
        if column["type"] == "bool":
            var.set(bool(value))
        elif column["type"] == "option":
            widget.set("" if value is None else str(value))
        else:
            var.set("" if value is None else str(value))

    def values(self):
        return [{c["key"]: self.get(r, c["key"]) for c in self.columns} for r in range(len(self.rows))]

    def set_usable(self, r, key, usable, why=""):
        widget, _ = self.rows[r][key]
        try:
            if isinstance(widget, ttk.Combobox):
                widget.configure(state=("normal" if getattr(widget, "_editable", False) else "readonly")
                                 if usable else "disabled")
            else:
                widget.configure(state="normal" if usable else "disabled")
                if isinstance(widget, tk.Checkbutton):
                    widget.configure(background=WHITE if usable else GREY)
        except tk.TclError:
            pass
        tkutil.tip(widget, "" if usable else why)

    def is_usable(self, r, key):
        widget, _ = self.rows[r][key]
        return str(widget.cget("state")) not in ("disabled",)
