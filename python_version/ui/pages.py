# -*- coding: utf-8 -*-
"""
The pages of the panels (srv12 version: Tk).

GroupsPage        a panel made of groups of config/layout.json, all on ONE page
                  (no menu): each group is a box with its devices as compact
                  lines, its large red STOP, its one-key positions, drawings.
                  Groups marked "popup" are push buttons that open a window.
HomingPage        staff only: one push button per equipment; each opens its
                  procedure (instructions + motors) in its own window.
UnclassifiedPage  devices that are in no group yet.

A page factory is factory(window, holder) -> page widget (holder = its parent frame).
Every page has release(): it ends all its readings (called when the window closes).
"""
import tkinter as tk

from widgets import style, tkutil
from widgets.base import Scope
from widgets.controls import StopButton
from widgets.device_card import DeviceCard
from widgets.device_table import DeviceTable, is_simple

from .panels import ExclusiveBar, InstructionPanel, PresetPanel
from .synoptic import picture_label


def make_window(ctx, title, page_factory, parent_window, standalone=False, width=None, height=None,
                emergency=True):
    """emergency=False: a window where no motor can move; its title bar has no emergency buttons."""
    from .windows import PanelWindow
    return PanelWindow(ctx, title, page_factory, None, parent_window, standalone, width, height, emergency)


def moves_something(group):
    """True when a group (or a sub-group) has a STOP or a settable position: motors are involved."""
    if group["stop"] or any(a["editable"] and a["name"].lower() == "position" and not e["readonly"]
                            for e in group["devices"] for a in e["attrs"]):
        return True
    return any(moves_something(child) for child in group["children"])


def panel_window(ctx, panel, parent_window, standalone=False):
    """The window of one panel of config/layout.json."""
    if panel["kind"] == "vacuum":
        from .vacuum import VacuumPage
        factory = lambda w, holder: VacuumPage(holder, ctx, w)                    # noqa: E731
    elif panel["kind"] == "homing":
        factory = lambda w, holder: HomingPage(holder, panel, ctx, w)             # noqa: E731
    else:
        factory = lambda w, holder: GroupsPage(holder, panel, ctx, w)             # noqa: E731
    window = make_window(ctx, panel["title"], factory, parent_window, standalone, emergency=panel["motors"])
    if panel.get("id") == "chamber":                    # the stage axes, as in ANTARES-stage-alignment
        from .stage_schematic import schematic_button
        window.header.add_beside_title(lambda parent: schematic_button(parent, ctx, window))
    return window


class Page(tk.Frame):
    def __init__(self, parent, ctx, navigator, subtitle=""):
        tk.Frame.__init__(self, parent, background=style.BG, padx=16, pady=12)
        self.ctx, self.navigator = ctx, navigator
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        self.scopes = [self.scope]
        if subtitle:
            tkutil.label(self, subtitle, "pageSub", wraplength=1100).pack(anchor="w", pady=(0, 10))

    def new_scope(self):
        scope = Scope(self.ctx.gateway, self.ctx.poller, self.navigator, self)
        self.scopes.append(scope)
        return scope

    def release(self):
        for scope in self.scopes:
            scope.release()
        self.scopes = []


def note_label(parent, text, wraplength=900):
    return tkutil.label(parent, text, "note", wraplength=wraplength)


def devices_widget(parent, entries, scope, wide=False, framed=False):
    """Compact lines for the simple devices, cards for the devices with many values."""
    holder = tk.Frame(parent, background=style.bg_of(parent))
    simple = [e for e in entries if is_simple(e)]
    complex_ = [e for e in entries if not is_simple(e)]
    if simple:
        DeviceTable(holder, simple, scope, framed=framed).pack(fill="x", anchor="w")
    if complex_:
        if wide:
            for entry in complex_:
                DeviceCard(holder, entry, scope, columns=3).pack(fill="x", anchor="w", pady=(8, 0))
        else:
            cards = tk.Frame(holder, background=style.bg_of(parent))
            cards.pack(fill="x", anchor="w", pady=(8, 0))
            for index, entry in enumerate(complex_):          # two cards per line (Qt: a flow layout)
                DeviceCard(cards, entry, scope).grid(row=index // 2, column=index % 2, sticky="nw",
                                                     padx=(0, 10), pady=(0, 10))
    return holder


class GroupBox(tk.Frame):
    """One group of config/layout.json drawn as a box."""

    def __init__(self, parent, group, page, scope=None, nested=False):
        self.bg = style.CARD
        if nested:
            tk.Frame.__init__(self, parent, background=self.bg, pady=4)
        else:
            tk.Frame.__init__(self, parent, background=self.bg, highlightbackground=style.BORDER,
                              highlightthickness=1, padx=12, pady=10)
        self.group, self.page, self.ctx = group, page, page.ctx
        self.scope = scope or page.scope
        self.popup_buttons = {}
        self.stop_button = None

        head = tk.Frame(self, background=self.bg)
        head.pack(fill="x")
        tkutil.label(head, group["title"], "section" if not nested else "cardTitle").pack(side="left")
        right = []
        for child in group["children"]:
            if child["popup"]:                               # a push button that opens the child in a window
                button = tkutil.button(head, child["title"], lambda c=child: self._popup(c), "command")
                tkutil.tip(button, "Opens '%s' in its own window (read only while that window is open)"
                           % child["title"])
                self.popup_buttons[child["title"]] = button
                right.append(button)
        if group["stop"]:
            self.stop_button = StopButton(head, group["stop"], [], self.scope, before=self.ctx.presets.abort)
            right.append(self.stop_button)
        for widget in reversed(right):
            widget.pack(side="right", padx=(8, 0))
        if group["note"]:
            note_label(self, group["note"]).pack(fill="x", pady=(8, 0))

        presets = group["presets"] if group["presets"] in self.ctx.presets.groups() else None
        if group["picture"]:
            # drawing on the left, axes on the right; second drawing beside the one-key positions
            row = tk.Frame(self, background=self.bg)
            row.pack(fill="x", pady=(8, 0))
            picture_label(row, group["picture"], 430, 190).pack(side="left", anchor="n", padx=(0, 14))
            devices_widget(row, group["devices"], self.scope).pack(side="left", anchor="n", fill="x", expand=True)
            if group["picture2"]:
                row = tk.Frame(self, background=self.bg)
                row.pack(fill="x", pady=(8, 0))
                side = tk.Frame(row, background=self.bg)
                side.pack(side="left", anchor="n", padx=(0, 14))
                tkutil.label(side, "Positions 1, 2, 3 on the sample holder", "cardTitle").pack(anchor="w")
                picture_label(side, group["picture2"], 430, 180).pack(anchor="w")
                tkutil.label(side, "1 = Ceramic 1,  2 = Current heater,  3 = Ceramic 2  (load positions)",
                             "muted").pack(anchor="w")
                if presets:
                    PresetPanel(row, presets, self.ctx, self.scope, show_stop=not group["stop"]).pack(
                        side="left", anchor="n", fill="x", expand=True)
                    presets = None
        elif group["devices"]:
            devices_widget(self, group["devices"], self.scope, wide=group["wide"]).pack(fill="x", pady=(8, 0))
        if presets:
            PresetPanel(self, presets, self.ctx, self.scope, show_stop=not group["stop"]).pack(fill="x", pady=(8, 0))

        if group["exclusive"] and self.ctx.gateway.interlock and \
                group["exclusive"] in self.ctx.gateway.interlock.groups:
            self.exclusive_bar = ExclusiveBar(self, group["exclusive"], self.ctx, self.scope, self._rebuild_options)
            self.exclusive_bar.pack(fill="x", pady=(8, 0))
            self.options_holder = tk.Frame(self, background=self.bg)
            self.options_holder.pack(fill="x")
            self.options_scope, self.options_widget = None, None
            self._rebuild_options()
        else:
            for child in group["children"]:
                if not child["popup"]:
                    GroupBox(self, child, page, self.scope, nested=True).pack(fill="x", pady=(8, 0))

    def _rebuild_options(self):
        """Exclusive group: draw only the child of the selected option."""
        if self.options_scope is not None:
            self.options_scope.release()
            if self.options_scope in self.page.scopes:
                self.page.scopes.remove(self.options_scope)
        if self.options_widget is not None:
            self.options_widget.destroy()
        chosen = self.ctx.gateway.interlock.selected(self.group["exclusive"])
        self.options_scope = self.page.new_scope()
        holder = tk.Frame(self.options_holder, background=self.bg)
        shown = [c for c in self.group["children"] if c["option"] in (None, chosen)]
        for child in shown:
            GroupBox(holder, child, self.page, self.options_scope, nested=True).pack(fill="x", pady=(8, 0))
        if not shown:
            tkutil.label(holder, "Select the undulator in use above to see its functions.", "muted").pack(anchor="w")
        holder.pack(fill="x")
        self.options_widget = holder
        self.ctx.poller.refresh_now()

    def _popup(self, child):
        title = "%s - %s" % (self.group["title"], child["title"])
        self.page.navigator.open_child("group:" + child["path"], lambda parent: make_window(
            self.ctx, title, lambda w, holder: SingleGroupPage(holder, child, self.ctx, w), parent,
            emergency=moves_something(child)))


class GroupsPage(Page):
    """All the groups of a panel on one page, in one or two columns."""

    def __init__(self, parent, panel, ctx, navigator):
        Page.__init__(self, parent, ctx, navigator, panel["description"])
        columns = max(1, panel["columns"])
        self.boxes = []
        grid = tk.Frame(self, background=style.BG)
        grid.pack(fill="both", expand=True)
        if any(g["column"] is not None for g in panel["groups"]):
            # the groups of each column are stacked: left column, right column
            for index in range(columns):
                side = tk.Frame(grid, background=style.BG)
                side.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 6, 6))
                grid.columnconfigure(index, weight=1)
                if index < len(panel["column_titles"]):
                    tkutil.label(side, panel["column_titles"][index], "pageTitle").pack(anchor="w", pady=(0, 6))
                for group in panel["groups"]:
                    if (group["column"] or 0) == index:
                        box = GroupBox(side, group, self)
                        box.pack(fill="x", pady=(0, 10))
                        self.boxes.append(box)
            return
        row = column = 0
        for group in panel["groups"]:
            span = min(columns, group["span"])
            if column + span > columns:
                row, column = row + 1, 0
            box = GroupBox(grid, group, self)
            box.grid(row=row, column=column, columnspan=span, sticky="nsew", padx=5, pady=5)
            self.boxes.append(box)
            column += span
            if column >= columns:
                row, column = row + 1, 0
        for c in range(columns):
            grid.columnconfigure(c, weight=1, uniform="col")


class SingleGroupPage(Page):
    """A group opened in its own window (M1 temperature, M1 cooling...)."""

    def __init__(self, parent, group, ctx, navigator):
        Page.__init__(self, parent, ctx, navigator)
        self.box = GroupBox(self, dict(group, popup=False), self)
        self.box.pack(fill="x")


class HomingProcedurePage(Page):
    """One homing procedure in its own window: instructions on the left, the motors on the right."""

    def __init__(self, parent, group, ctx, navigator):
        Page.__init__(self, parent, ctx, navigator)
        procedure = ctx.homing.get(group.get("instructions") or "")
        if procedure:
            InstructionPanel(self, procedure).pack(side="left", anchor="n", padx=(0, 12))
        GroupBox(self, group, self).pack(side="left", anchor="n", fill="x", expand=True)


class HomingPage(Page):
    """Staff only: one push button per equipment; each opens its procedure in its own window."""

    def __init__(self, parent, panel, ctx, navigator):
        Page.__init__(self, parent, ctx, navigator, panel["description"])
        note_label(self,
                   "STAFF ONLY. The one-button automatic homing of COOX is not available here (its Passerelle "
                   "sequence files are not in the project). The expert commands of the manual procedures "
                   "(InitializeReferencePosition, DefinePosition, Forward, Backward...) are in the ATK panel of "
                   "each motor.").pack(fill="x", pady=(0, 10))
        holder = tk.Frame(self, background=style.BG)
        holder.pack(fill="x")
        self.buttons = {}
        for index, group in enumerate(panel["groups"]):
            button = tkutil.button(holder, group["title"], lambda g=group: navigator.open_child(
                "group:" + g["path"], lambda parent: make_window(
                    ctx, "Homing - %s" % g["title"], lambda w, h: HomingProcedurePage(h, g, ctx, w), parent)),
                "panelButton", width=18)
            button.grid(row=index // 4, column=index % 4, padx=(0, 10), pady=(0, 10), sticky="w")
            self.buttons[group["title"]] = button


class UnclassifiedPage(Page):
    def __init__(self, parent, ctx, navigator):
        Page.__init__(self, parent, ctx, navigator,
                      "Devices of the COOX project that are in no panel yet. Put them in a group of "
                      "config/layout.json, or in its 'exclude' list.")
        entries = ctx.layout["unclassified"]
        if entries:
            devices_widget(self, entries, self.scope, framed=True).pack(fill="x")
        else:
            tkutil.label(self, "Every device is classified.", "muted").pack(anchor="w")
