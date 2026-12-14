# -*- coding: utf-8 -*-
"""
The window "Data format" of Data acquisition: what the NeXus file of a scan records about the beamline
(acquisition/data_format.py). Two tables of Tango attributes:
    At the start of each scan step   (the snapshot, as COOX's files; every motor is always written too)
    At every point                   (e.g. the sample temperature along a SPEM; empty by default)
The list of each table offers the usual attributes and COOX's recording list ("COOX's list" adds it all: what the
SOLEIL recording chain writes at the start of a scan, or with every analyser frame); "Browse..." shows every device of the Tango database grouped
as in Jive (domain / family / member, opened one level at a time) and the attributes of a device when it is opened:
live from the database, else from the Tango library (data/tango_lib/, made by the server test tango_scan). Save keeps the choice
for the next scans (~/.antares_data_format.json, shared by srv11 / srv12); Default goes back
to config/acquisition.json. Read now reads every attribute once (to check the names). Greyed out during a scan
(ui/scan_input_lock.py): a change applies from the next scan.
"""
import os

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QCompleter, QDialog, QFrame, QHBoxLayout, QHeaderView,
                             QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from acquisition import data_format
from widgets.device_card import label

SECTIONS = (
    ("snapshot", "At the start of each scan step",
     "Read once when a scan (or a step of a sequence) starts and written into every entry's ANTARES group, as the "
     "beamline's COOX files do (ARPES viewer's experiment log reads them). Every motor of the beamline (%d) is always "
     "written as well; a motor the scan moves is written at its position read back."),
    ("per_point", "At every point",
     "Read right after each point is measured (as the SOLEIL ScanServer recorded its sensors at every point): one "
     "value per point, on the grid of the scan (scan_data/data_NN with the attribute name as long_name; NaN when a "
     "read fails). Use it for what changes during a scan: the sample temperature, the ring current... Each line "
     "costs one Tango read per point (a few ms; 'recorded' in the scan log's time per point)."),
)


COOX_TIPS = {
    "snapshot": "Adds what COOX records at the start of a scan (its RecordingManager's list 'default' with the "
                "TangoRecorder's schemas: undulators, machine, mirrors, monochromator, slits, every motor and its "
                "offset, thermocouples, project): about 100 values",
    "per_point": "Adds what COOX records with every analyser frame: the photon energy (hv), PI X / Y / Z, Phi, Theta",
}


class DataFormatPage(QWidget):
    def __init__(self, ctx, window=None):
        super(DataFormatPage, self).__init__()
        self.setObjectName("page")
        self.ctx, self.config = ctx, ctx.scans.config
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(10)
        self.setToolTip("What the NeXus file of each scan records about the beamline besides the analyser's data and "
                        "the scanned positions. The default is the configuration (config/acquisition.json, nexus_file); "
                        "Save keeps your choice for the next scans (srv11 and srv12 share it). A running scan keeps "
                        "what it started with.")      # the user guide describes it (8b): no text on the page
        self.tables, self.pickers = {}, {}
        motors = len(((self.config.get("motors") or {}).get("axes") or {}))
        suggestions = data_format.suggestions(self.config, with_library=False)
        for key, title, text in SECTIONS:
            frame = QFrame()
            frame.setObjectName("card")
            box = QVBoxLayout(frame)
            box.setContentsMargins(14, 10, 14, 10)
            box.addWidget(label(title, "sectionTitle"))
            note = label(text % motors if "%d" in text else text, "muted")
            note.setWordWrap(True)
            box.addWidget(note)
            table = QTableWidget(0, 3)
            table.setHorizontalHeaderLabels(["Name (free text)", "Tango attribute (domain/family/member/attribute)",
                                             "Value now"])
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.verticalHeader().setVisible(False)
            table.setMinimumHeight(150)
            box.addWidget(table)
            row = QHBoxLayout()
            picker = QComboBox()
            picker.setEditable(True)
            picker.setInsertPolicy(QComboBox.NoInsert)
            picker.setMaxVisibleItems(25)
            picker.setToolTip("The usual attributes (type any part of the name to search), or type a whole Tango "
                              "attribute: domain/family/member/attribute. Every other attribute: 'Browse...'.")
            for text_, device, attribute in suggestions:
                shown = text_ if text_.lower().startswith(("%s/%s" % (device, attribute)).lower()) else \
                    "%s   (%s/%s)" % (text_, device, attribute)
                picker.addItem(shown, (text_, device, attribute))
            completer = QCompleter(picker.model(), picker)
            completer.setFilterMode(Qt.MatchContains)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setCompletionMode(QCompleter.PopupCompletion)
            completer.setMaxVisibleItems(25)
            picker.setCompleter(completer)
            picker.setCurrentIndex(-1)
            picker.lineEdit().setPlaceholderText("a known attribute, or domain/family/member/attribute")
            row.addWidget(picker, 1)
            add = QPushButton("Add")
            add.clicked.connect(lambda _=False, k=key: self.add(k))
            row.addWidget(add)
            browse = QPushButton("Browse...")
            browse.setToolTip("Every device of the Tango database, grouped as in Jive (domain / family / member), "
                              "and its attributes")
            browse.clicked.connect(lambda _=False, k=key: self.browse(k))
            row.addWidget(browse)
            coox = QPushButton("COOX's list")
            coox.setToolTip(COOX_TIPS[key])
            coox.clicked.connect(lambda _=False, k=key: self.add_coox(k))
            row.addWidget(coox)
            remove = QPushButton("Remove selected")
            remove.clicked.connect(lambda _=False, k=key: self.remove(k))
            row.addWidget(remove)
            box.addLayout(row)
            body.addWidget(frame)
            self.tables[key], self.pickers[key] = table, picker
        row = QHBoxLayout()
        self.state = label("", "muted")
        self.state.setWordWrap(True)
        row.addWidget(self.state, 1)
        read = QPushButton("Read now")
        read.setToolTip("Reads every attribute of both tables once (nothing is written to the beamline)")
        read.clicked.connect(self.read_now)
        row.addWidget(read)
        default = QPushButton("Default")
        default.setToolTip("Back to the configuration (config/acquisition.json): your saved choice is removed")
        default.clicked.connect(self.default)
        row.addWidget(default)
        save = QPushButton("Save")
        save.setObjectName("command")
        save.clicked.connect(self.save)
        row.addWidget(save)
        body.addLayout(row)
        body.addStretch(1)
        self.fill(data_format.current(self.config))

    # ---- the tables ---------------------------------------------------------------------------------------
    def fill(self, values):
        for key, table in self.tables.items():
            table.setRowCount(0)
            for item in values.get(key) or []:
                self._row(key, item.get("label", ""), data_format.name_of(item))
        self._state()

    def _row(self, key, text, name):
        table = self.tables[key]
        n = table.rowCount()
        table.insertRow(n)
        table.setItem(n, 0, QTableWidgetItem(text))
        table.setItem(n, 1, QTableWidgetItem(name))
        value = QTableWidgetItem("")
        value.setFlags(value.flags() & ~2)              # Qt.ItemIsEditable: read only
        table.setItem(n, 2, value)

    def values(self):
        """{"snapshot": [...], "per_point": [...]} from the tables; ValueError names a wrong row."""
        out = {}
        for key, table in self.tables.items():
            items = []
            for r in range(table.rowCount()):
                name = (table.item(r, 1).text() if table.item(r, 1) else "").strip()
                text = (table.item(r, 0).text() if table.item(r, 0) else "").strip()
                if not name:
                    continue
                try:
                    device, attribute = data_format.parse(name)
                except ValueError as exc:
                    raise ValueError("%s, row %d: %s" % (dict((s[0], s[1]) for s in SECTIONS)[key], r + 1, exc))
                items.append(dict({"device": device, "attribute": attribute}, **({"label": text} if text else {})))
            out[key] = data_format.clean(items)
        return out

    def add(self, key):
        picker = self.pickers[key]
        data = picker.currentData() if picker.currentIndex() >= 0 and \
            picker.currentText() == picker.itemText(picker.currentIndex()) else None
        if data:
            text, name = data[0], "%s/%s" % (data[1], data[2])
        else:
            text, name = "", picker.currentText().strip()
            try:
                data_format.parse(name)
            except ValueError as exc:
                QMessageBox.information(self, "Data format", str(exc))
                return
        table = self.tables[key]
        if any(table.item(r, 1) and table.item(r, 1).text().strip().lower() == name.lower()
               for r in range(table.rowCount())):
            QMessageBox.information(self, "Data format", "%s is already in this table." % name)
            return
        self._row(key, text, name)
        picker.setCurrentIndex(-1)
        picker.clearEditText()
        self._state(changed=True)

    def add_name(self, key, name, text=""):
        """Add device/attribute to a table (no repeat). True when added."""
        table = self.tables[key]
        if any(table.item(r, 1) and table.item(r, 1).text().strip().lower() == name.lower()
               for r in range(table.rowCount())):
            return False
        self._row(key, text, name)
        self._state(changed=True)
        return True

    def add_coox(self, key):
        """COOX's recording list for this table (data_format.coox_list). The number added."""
        items = data_format.coox_list(key)
        added = sum(1 for item in items if self.add_name(key, data_format.name_of(item), item.get("label", "")))
        self._log("COOX's list: %d added (%d already there)" % (added, len(items) - added))
        if not items:
            QMessageBox.information(self, "COOX's list", "COOX's recording list is not available here "
                                    "(data/coox_recording.json).")
        return added

    def browse(self, key="per_point"):
        dialog = TangoBrowser(self, self.ctx.gateway, key)
        dialog.exec_()

    def remove(self, key):
        table = self.tables[key]
        for r in sorted({i.row() for i in table.selectedIndexes()}, reverse=True):
            table.removeRow(r)
        self._state(changed=True)

    # ---- the buttons ---------------------------------------------------------------------------------------
    def save(self):
        try:
            values = self.values()
        except ValueError as exc:
            QMessageBox.warning(self, "Data format", "Not saved:\n%s" % exc)
            return False
        try:
            if values == data_format.defaults(self.config):
                data_format.reset()                     # the same as the configuration: no file of its own
            else:
                data_format.save(values)
        except OSError as exc:
            QMessageBox.warning(self, "Data format", "Not saved: %s" % exc)
            return False
        self._log("Data format saved: start %s; every point %s" % (
            ", ".join(map(data_format.name_of, values["snapshot"])) or "-",
            ", ".join(map(data_format.name_of, values["per_point"])) or "-"))
        self.fill(data_format.current(self.config))
        return True

    def default(self):
        data_format.reset()
        self._log("Data format: back to the default (config/acquisition.json)")
        self.fill(data_format.current(self.config))

    def read_now(self):
        gateway = self.ctx.gateway
        for table in self.tables.values():
            for r in range(table.rowCount()):
                name = (table.item(r, 1).text() if table.item(r, 1) else "").strip()
                try:
                    device, attribute = data_format.parse(name)
                    value = gateway.read_attribute(device, attribute)["value"]
                    text = ("%.6g" % value) if isinstance(value, float) else str(value)
                except Exception as exc:                # noqa: BLE001 (shown in the cell)
                    text = "NOT READ: %s" % str(exc).splitlines()[0][:80] if str(exc) else "NOT READ"
                table.item(r, 2).setText(text)

    def _state(self, changed=False):
        if changed:
            text, style = "Changed: press Save to use it for the next scans.", "warn"
        elif data_format.is_default(self.config):
            text, style = "Default (config/acquisition.json).", "muted"
        else:
            text, style = "Your choice, saved in %s (Default goes back to the configuration)." % (
                data_format.settings_file()), "muted"
        self.state.setText(text)
        self.state.setObjectName(style)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)

    def _log(self, text):
        try:
            self.ctx.gateway.log_action(text)
        except Exception:                               # noqa: BLE001
            pass

    def release(self):
        pass


DEVICE, ATTRIBUTE = 1, 2                                # the kinds of the browser's tree items (Qt.UserRole + 1)


class TangoBrowser(QDialog):
    """Jive's view, read only: the devices of the Tango database as a tree domain / family / member, one level
    opened at a time; a device opened shows its single-value attributes (live, with type and unit; else from the
    Tango library). The attributes chosen go into one of the two tables of the Data format window."""

    def __init__(self, page, gateway, key="per_point"):
        super(TangoBrowser, self).__init__(page)
        self.page, self.gateway = page, gateway
        self.setWindowTitle("Browse the Tango database (read only)")
        self.resize(900, 680)
        body = QVBoxLayout(self)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("find a device: any part of its name (e.g. tc.2, cx1/ex, storage), Enter")
        self.filter.returnPressed.connect(self.fill)
        row.addWidget(self.filter, 1)
        find = QPushButton("Find")
        find.clicked.connect(self.fill)
        row.addWidget(find)
        body.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Device / attribute", "Type, unit"])
        self.tree.setColumnWidth(0, 520)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemExpanded.connect(self._expanded)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.add(self.target) if
                                            item.data(0, Qt.UserRole + 1) == ATTRIBUTE else None)
        body.addWidget(self.tree, 1)
        self.source = label("", "muted")
        self.source.setWordWrap(True)
        body.addWidget(self.source)
        row = QHBoxLayout()
        row.addStretch(1)
        self.target = key
        for k, title, _text in SECTIONS:
            button = QPushButton("Add to: %s" % title)
            button.clicked.connect(lambda _=False, kk=k: self.add(kk))
            row.addWidget(button)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        body.addLayout(row)
        self.names, self.where = self._devices()
        self.fill()

    # ---- the devices ---------------------------------------------------------------------------------------
    def _backend(self):
        return getattr(self.gateway, "backend", None)

    def _devices(self):
        """Every device name (lower case), live from the database (exported devices), else from the library."""
        finder = getattr(self._backend(), "find_devices", None)
        note = ""
        if finder is not None:
            try:
                names = sorted({str(n).lower() for n in finder("*")})
                if names:
                    return names, "the Tango database, live (exported devices)"
            except Exception as exc:                    # noqa: BLE001 (no database: the library)
                note = "; the database did not answer (%s)" % str(exc).splitlines()[0][:100]
        return data_format.library_devices("*"), "the Tango library %s%s" % (
            os.path.basename(data_format.library_file() or "(none)"), note)

    def fill(self):
        """The tree of the devices whose name contains the filter: domains closed (all) or opened (a filter)."""
        text = self.filter.text().strip().lower()
        names = [n for n in self.names if text in n] if text else self.names
        self.tree.clear()
        nodes = {}
        for name in names:
            parts = name.split("/")
            if len(parts) != 3:
                continue
            parent = None
            for depth in range(3):
                path = "/".join(parts[:depth + 1])
                if path not in nodes:
                    item = QTreeWidgetItem([parts[depth] if depth else path])
                    if depth == 2:
                        item.setToolTip(0, path)
                        item.setData(0, Qt.UserRole, path)
                        item.setData(0, Qt.UserRole + 1, DEVICE)
                        item.addChild(QTreeWidgetItem(["(opening reads its attributes)"]))
                    if parent is None:
                        self.tree.addTopLevelItem(item)
                    else:
                        parent.addChild(item)
                    nodes[path] = item
                parent = nodes[path]
        for path, item in nodes.items():                # the number of devices under a domain / family
            if path.count("/") < 2:
                item.setText(1, "%d device(s)" % sum(1 for n in names if n.startswith(path + "/")))
        if text and len(names) <= 60:                   # a search: its branches open (not the devices)
            for path, item in nodes.items():
                if path.count("/") < 2:
                    item.setExpanded(True)
        self.source.setText("%d device(s) %sfrom %s. Open a device to see its attributes; choose them (Ctrl / Shift "
                            "for several) and Add (double-click: add to '%s')." % (
                                len(names), "containing '%s' " % text if text else "", self.where,
                                dict((s[0], s[1]) for s in SECTIONS)[self.target]))

    # ---- the attributes of a device, when it is opened ---------------------------------------------------
    def _expanded(self, item):
        if item.data(0, Qt.UserRole + 1) != DEVICE or item.data(0, Qt.UserRole + 2):
            return
        item.setData(0, Qt.UserRole + 2, True)          # read once
        device = item.data(0, Qt.UserRole)
        rows, where = self._attributes(device)
        item.takeChildren()
        for name, text in sorted(rows, key=lambda r: r[0].lower()):
            if name.lower() in ("state", "status"):
                continue
            child = QTreeWidgetItem([name, text])
            child.setData(0, Qt.UserRole, "%s/%s" % (device, name))
            child.setData(0, Qt.UserRole + 1, ATTRIBUTE)
            item.addChild(child)
        if not item.childCount():
            item.addChild(QTreeWidgetItem(["(no single-value attribute)"]))
        self.source.setText("%s: %d single-value attribute(s), from %s." % (device, item.childCount(), where))

    def _attributes(self, device):
        """[(attribute, "type, unit")] of one device: live, else the library."""
        try:
            infos = getattr(self._backend(), "attribute_infos", None)
            if infos is not None:
                rows = [(spec["name"], ", ".join(t for t in (str(spec.get("type") or "").lower(), spec.get("unit") or "")
                                                 if t))
                        for spec in infos(device).values() if spec.get("data_format", "SCALAR") == "SCALAR"]
            else:
                rows = [(name, "") for name in self.gateway.list_attributes(device)]
            if rows:
                return rows, "the device, live"
            where = "the library"
        except Exception as exc:                        # noqa: BLE001 (device off: the library)
            where = "the library (the device did not answer: %s)" % str(exc).splitlines()[0][:100]
        return [(a, t) for d, a, t in data_format.library_attributes() if d == device.lower()], where

    def add(self, key):
        names = [i.data(0, Qt.UserRole) for i in self.tree.selectedItems()
                 if i.data(0, Qt.UserRole + 1) == ATTRIBUTE]
        added = [n for n in names if self.page.add_name(key, n)]
        self.source.setText("Added to '%s': %s" % (dict((s[0], s[1]) for s in SECTIONS)[key],
                                                    ", ".join(added) or "nothing (already there, or no attribute "
                                                    "chosen)"))
