# -*- coding: utf-8 -*-
"""
"What to read?" when the Trend opens (owner, 2026-12-16): the saved trends of config/trends/library/ (the ATK Trend's
own files and the attribute lists, runtime/trend_library.py) in one list, with a filter and the curves of the one
chosen; Open trend, Empty trend or Cancel. The last choice is chosen again next time (~/.antares_trend_choice).
Curves that are not in the Tango library (a device removed, a server stopped) are marked.
"""
import os

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout)

from runtime import trend_library

LAST = os.environ.get("ANTARES_TREND_CHOICE_FILE") or os.path.join(os.path.expanduser("~"), ".antares_trend_choice")
GROUPS = (("atk", "Saved trends (ATK)"), ("list", "Attribute lists"))
AXES = {"y1": "left", "y2": "right", "x": "x"}


def last_choice():
    try:
        with open(LAST, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def remember(entry_id):
    try:
        with open(LAST, "w", encoding="utf-8") as fh:
            fh.write(entry_id or "")
    except OSError:
        pass


class TrendChooser(QDialog):
    """result: "open" with .entry, "empty", or rejected (Cancel)."""

    def __init__(self, parent=None, entries=None):
        super(TrendChooser, self).__init__(parent)
        self.setWindowTitle("Trend: what to read?")
        self.resize(900, 560)
        self.entries = entries if entries is not None else trend_library.catalogue(
            known=trend_library.known_attributes())
        self.entry, self.choice = None, None
        layout = QVBoxLayout(self)
        head = QLabel("Choose a saved trend (double-click opens it), or an empty trend to add the curves yourself.")
        head.setWordWrap(True)
        layout.addWidget(head)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter: a name, a device or an attribute (e.g. pressure, CX1, M1, pi.2)")
        self.filter.textChanged.connect(self._fill)
        layout.addWidget(self.filter)
        row = QHBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Trend", "Curves"])
        self.tree.setColumnWidth(0, 330)
        self.tree.currentItemChanged.connect(self._picked)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._open() if item.data(0, Qt.UserRole) else None)
        row.addWidget(self.tree, 1)
        right = QVBoxLayout()
        self.what = QLabel("")
        self.what.setWordWrap(True)
        right.addWidget(self.what)
        self.curves = QListWidget()
        right.addWidget(self.curves, 1)
        row.addLayout(right, 1)
        layout.addLayout(row, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.open_button = QPushButton("Open trend")
        self.open_button.setDefault(True)
        self.open_button.clicked.connect(self._open)
        empty = QPushButton("Empty trend")
        empty.setToolTip("The trend without curves: add them in the trend")
        empty.clicked.connect(self._empty)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for button in (self.open_button, empty, cancel):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self._fill()

    def _matches(self, entry, text):
        if not text:
            return True
        words = text.lower().split()
        hay = " ".join([entry["title"].lower()] + ["%s/%s %s" % (c["device"], c["attribute"].lower(),
                                                                  c.get("label", "").lower()) for c in entry["curves"]])
        return all(w in hay for w in words)

    def _fill(self, *_):
        text, wanted = self.filter.text().strip(), self.entry["id"] if self.entry else last_choice()
        self.tree.clear()
        chosen = None
        for kind, title in GROUPS:
            group = QTreeWidgetItem([title, ""])
            group.setFlags(Qt.ItemIsEnabled)
            for entry in self.entries:
                if entry["kind"] != kind or not self._matches(entry, text):
                    continue
                marks = " (!)" if entry.get("unknown") else ""
                item = QTreeWidgetItem([entry["title"] + marks, str(len(entry["curves"]))])
                item.setData(0, Qt.UserRole, entry["id"])
                if entry.get("unknown"):
                    item.setToolTip(0, "%d curve(s) not in the Tango library" % len(entry["unknown"]))
                group.addChild(item)
                if entry["id"] == wanted:
                    chosen = item
            if group.childCount():
                self.tree.addTopLevelItem(group)
                group.setExpanded(True)
        if chosen is None and self.tree.topLevelItemCount():
            chosen = self.tree.topLevelItem(0).child(0)
        if chosen is not None:
            self.tree.setCurrentItem(chosen)
        else:
            self._picked(None, None)

    def _picked(self, item, _previous):
        entry_id = item.data(0, Qt.UserRole) if item is not None else None
        self.entry = next((e for e in self.entries if e["id"] == entry_id), None)
        self.curves.clear()
        self.open_button.setEnabled(self.entry is not None)
        if self.entry is None:
            self.what.setText("")
            return
        e = self.entry
        self.what.setText("%s: %d curve(s)%s. %s" % (
            e["title"], len(e["curves"]),
            ", %d not in the Tango library (!)" % len(e["unknown"]) if e.get("unknown") else "",
            "The ATK Trend's own settings file." if e["kind"] == "atk" else
            "A list of attributes: pressures on the left (log), the other values on the right."))
        unknown = set(e.get("unknown") or [])
        for c in e["curves"]:
            name = "%s/%s" % (c["device"], c["attribute"])
            self.curves.addItem("%-5s  %s%s%s" % (AXES.get(c["axis"], c["axis"]), name,
                                                  ("   - %s" % c["label"]) if c.get("label") else "",
                                                  "   (!) not in the Tango library" if name in unknown else ""))

    def _open(self):
        if self.entry is None:
            return
        remember(self.entry["id"])
        self.choice = "open"
        self.accept()

    def _empty(self):
        self.entry, self.choice = None, "empty"
        self.accept()


def choose(parent=None):
    """("open", entry) / ("empty", None) / (None, None) for Cancel."""
    dialog = TrendChooser(parent)
    if dialog.exec_() != QDialog.Accepted:
        return None, None
    return dialog.choice, dialog.entry
