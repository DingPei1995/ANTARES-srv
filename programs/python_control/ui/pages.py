# -*- coding: utf-8 -*-
"""
The pages of the panels. All are built with layouts (no fixed positions).

GroupsPage        a panel made of groups of config/layout.json, all on ONE page
                  (no menu): each group is a box with its devices as compact
                  lines, its large red STOP, its one-key positions, drawings.
                  Groups marked "popup" are push buttons that open a window.
HomingPage        staff only: one push button per equipment; each opens its
                  procedure (instructions, one-key homing, motors) in its own window.
UnclassifiedPage  devices that are in no group yet.

Every page has release(): it ends all its readings (called when the window closes).
"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout,
                             QWidget)

from widgets.base import Scope
from widgets.controls import StopButton
from widgets.device_card import DeviceCard, label
from widgets.device_table import DeviceTable, is_simple
from widgets.flow_layout import FlowLayout

from .panels import ExclusiveBar, HomingPanel, InstructionPanel, PresetPanel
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
        factory = lambda w: VacuumPage(ctx, w)                    # noqa: E731
    elif panel["kind"] == "homing":
        factory = lambda w: HomingPage(panel, ctx, w)             # noqa: E731
    else:
        factory = lambda w: GroupsPage(panel, ctx, w)             # noqa: E731
    return make_window(ctx, panel["title"], factory, parent_window, standalone, emergency=panel["motors"])


class Page(QWidget):
    def __init__(self, ctx, navigator, subtitle=""):
        super(Page, self).__init__()
        self.setObjectName("page")
        self.ctx, self.navigator = ctx, navigator
        self.scope = Scope(ctx.gateway, ctx.poller, navigator, self)
        self.scopes = [self.scope]
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 8, 12, 10)
        self.body.setSpacing(6)
        if subtitle:
            sub = label(subtitle, "pageSub")
            sub.setWordWrap(True)
            self.body.addWidget(sub)

    def new_scope(self):
        scope = Scope(self.ctx.gateway, self.ctx.poller, self.navigator, self)
        self.scopes.append(scope)
        return scope

    def release(self):
        for scope in self.scopes:
            scope.release()
        self.scopes = []


def note_label(text):
    box = QLabel(text)
    box.setObjectName("note")
    box.setWordWrap(True)
    return box


def devices_widget(entries, scope, wide=False, framed=False):
    """Compact lines for the simple devices, cards for the devices with many values."""
    holder = QWidget()
    column = QVBoxLayout(holder)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(5)
    simple = [e for e in entries if is_simple(e)]
    complex_ = [e for e in entries if not is_simple(e)]
    if simple:
        column.addWidget(DeviceTable(simple, scope, framed=framed))
    if complex_:
        if wide:
            for entry in complex_:
                column.addWidget(DeviceCard(entry, scope, columns=3))
        else:
            cards = QWidget()
            flow = FlowLayout(cards, 0, 10)
            for entry in complex_:
                flow.addWidget(DeviceCard(entry, scope))
            column.addWidget(cards)
    return holder


class GroupBox(QFrame):
    """One group of config/layout.json drawn as a box."""

    def __init__(self, group, page, scope=None, nested=False):
        super(GroupBox, self).__init__()
        self.group, self.page, self.ctx = group, page, page.ctx
        self.scope = scope or page.scope
        if not nested:
            self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*((10, 6, 10, 8) if not nested else (0, 2, 0, 0)))
        outer.setSpacing(5)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label(group["title"], "sectionTitle" if not nested else "cardTitle"))
        head.addStretch(1)
        for child in group["children"]:
            if child["popup"]:                               # a push button that opens the child in a window
                button = QPushButton(child["title"])
                button.setObjectName("command")
                button.setToolTip("Opens '%s' in its own window (read only while that window is open)" % child["title"])
                button.clicked.connect(lambda _=False, c=child: self._popup(c))
                head.addWidget(button)
        if group["stop"]:
            head.addWidget(StopButton(group["stop"], [], self.scope, before=self.ctx.abort_one_key))
        outer.addLayout(head)
        if group["note"]:
            outer.addWidget(note_label(group["note"]))

        presets = group["presets"] if group["presets"] in self.ctx.presets.groups() else None
        if group["picture"]:
            # drawing on the left, axes on the right; second drawing beside the one-key positions
            row = QHBoxLayout()
            row.setSpacing(14)
            row.addWidget(picture_label(group["picture"], 430, 190), 0, Qt.AlignTop)
            row.addWidget(devices_widget(group["devices"], self.scope), 1, Qt.AlignTop)
            outer.addLayout(row)
            if group["picture2"]:
                row = QHBoxLayout()
                row.setSpacing(14)
                side = QVBoxLayout()
                side.addWidget(label("Positions 1, 2, 3 on the sample holder", "cardTitle"))
                side.addWidget(picture_label(group["picture2"], 430, 180))
                side.addWidget(label("1 = Ceramic 1,  2 = Current heater,  3 = Ceramic 2  (load positions)", "muted"))
                side.addStretch(1)
                row.addLayout(side)
                if presets:
                    row.addWidget(PresetPanel(presets, self.ctx, self.scope, show_stop=not group["stop"]), 1, Qt.AlignTop)
                    presets = None
                outer.addLayout(row)
        elif group["devices"]:
            outer.addWidget(devices_widget(group["devices"], self.scope, wide=group["wide"]))
        if presets:
            outer.addWidget(PresetPanel(presets, self.ctx, self.scope, show_stop=not group["stop"]))

        if group["exclusive"] and self.ctx.gateway.interlock and \
                group["exclusive"] in self.ctx.gateway.interlock.groups:
            outer.addWidget(ExclusiveBar(group["exclusive"], self.ctx, self.scope, self._rebuild_options))
            self.options_holder = QVBoxLayout()
            outer.addLayout(self.options_holder)
            self.options_scope, self.options_widget = None, None
            self._rebuild_options()
        else:
            for child in group["children"]:
                if not child["popup"]:
                    outer.addWidget(GroupBox(child, page, self.scope, nested=True))
        outer.addStretch(1)

    def _rebuild_options(self):
        """Exclusive group: draw only the child of the selected option."""
        if self.options_scope is not None:
            self.options_scope.release()
            if self.options_scope in self.page.scopes:
                self.page.scopes.remove(self.options_scope)
        if self.options_widget is not None:
            self.options_widget.setParent(None)
            self.options_widget.deleteLater()
        chosen = self.ctx.gateway.interlock.selected(self.group["exclusive"])
        self.options_scope = self.page.new_scope()
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        shown = [c for c in self.group["children"] if c["option"] in (None, chosen)]
        for child in shown:
            column.addWidget(GroupBox(child, self.page, self.options_scope, nested=True))
        if not shown:
            column.addWidget(label("Select the undulator in use above to see its functions.", "muted"))
        self.options_widget = holder
        self.options_holder.addWidget(holder)
        self.ctx.poller.refresh_now()

    def _popup(self, child):
        title = "%s - %s" % (self.group["title"], child["title"])
        self.page.navigator.open_child("group:" + child["path"], lambda parent: make_window(
            self.ctx, title, lambda w: SingleGroupPage(child, self.ctx, w), parent,
            emergency=moves_something(child)))


class GroupsPage(Page):
    """All the groups of a panel on one page, in one or two columns."""

    def __init__(self, panel, ctx, navigator):
        super(GroupsPage, self).__init__(ctx, navigator)   # its description: the main panel's card, the README
        columns = max(1, panel["columns"])
        if any(g["column"] is not None for g in panel["groups"]):
            # the groups of each column are stacked: left column, right column
            row = QHBoxLayout()
            row.setSpacing(8)
            for index in range(columns):
                side = QVBoxLayout()
                side.setSpacing(6)
                if index < len(panel["column_titles"]):
                    side.addWidget(label(panel["column_titles"][index], "pageTitle"))
                for group in panel["groups"]:
                    if (group["column"] or 0) == index:
                        side.addWidget(GroupBox(group, self))
                side.addStretch(1)
                row.addLayout(side, 1)
            self.body.addLayout(row)
            self.body.addStretch(1)
            return
        grid = QGridLayout()
        grid.setSpacing(6)
        row = column = 0
        for group in panel["groups"]:
            span = min(columns, group["span"])
            if column + span > columns:
                row, column = row + 1, 0
            grid.addWidget(GroupBox(group, self), row, column, 1, span)
            column += span
            if column >= columns:
                row, column = row + 1, 0
        for c in range(columns):
            grid.setColumnStretch(c, 1)
        self.body.addLayout(grid)
        self.body.addStretch(1)


class SingleGroupPage(Page):
    """A group opened in its own window (M1 temperature, M1 cooling...)."""

    def __init__(self, group, ctx, navigator):
        super(SingleGroupPage, self).__init__(ctx, navigator)
        self.body.addWidget(GroupBox(dict(group, popup=False), self))
        self.body.addStretch(1)


class HomingProcedurePage(Page):
    """One homing procedure in its own window: instructions on the left, the motors on the right."""

    def __init__(self, group, ctx, navigator):
        super(HomingProcedurePage, self).__init__(ctx, navigator)
        row = QHBoxLayout()
        row.setSpacing(12)
        procedure_id = group.get("instructions") or ""
        procedure = ctx.homing_runner.procedures().get(procedure_id)
        if procedure:
            left = QVBoxLayout()
            panel = InstructionPanel(procedure)
            panel.setMinimumWidth(430)
            panel.setMaximumWidth(600)
            left.addWidget(panel)
            if procedure.get("auto"):
                homing = HomingPanel(procedure_id, ctx, self.scope)
                homing.setMinimumWidth(430)
                homing.setMaximumWidth(600)
                left.addWidget(homing)
            left.addStretch(1)
            row.addLayout(left, 0)
        row.addWidget(GroupBox(group, self), 1, Qt.AlignTop)
        self.body.addLayout(row)
        self.body.addStretch(1)


class HomingPage(Page):
    """Staff only: one push button per equipment; each opens its procedure in its own window."""

    def __init__(self, panel, ctx, navigator):
        super(HomingPage, self).__init__(ctx, navigator)
        staff = note_label("STAFF ONLY.")
        staff.setToolTip("Each window shows the written procedure of COOX and, where there is one, a one-key homing "
                         "that follows it (not the older COOX sequence). The Wolter mirrors have no written procedure, "
                         "hence no one-key homing. The expert commands (InitializeReferencePosition, DefinePosition, "
                         "Forward, Backward...) are also in the ATK panel of each motor.")
        self.body.addWidget(staff)
        holder = QWidget()
        flow = FlowLayout(holder, 0, 10)
        for group in panel["groups"]:
            button = QPushButton(group["title"])
            button.setObjectName("panelButton")
            button.clicked.connect(lambda _=False, g=group: navigator.open_child(
                "group:" + g["path"], lambda parent: make_window(
                    ctx, "Homing - %s" % g["title"], lambda w: HomingProcedurePage(g, ctx, w), parent)))
            flow.addWidget(button)
        self.body.addWidget(holder)
        self.body.addStretch(1)
        self.setMinimumWidth(900)


class UnclassifiedPage(Page):
    def __init__(self, ctx, navigator):
        super(UnclassifiedPage, self).__init__(
            ctx, navigator, "Devices of the COOX project that are in no panel yet. Put them in a group of "
                            "config/layout.json, or in its 'exclude' list.")
        entries = ctx.layout["unclassified"]
        if entries:
            self.body.addWidget(devices_widget(entries, self.scope, framed=True))
        else:
            self.body.addWidget(label("Every device is classified.", "muted"))
        self.body.addStretch(1)
