# -*- coding: utf-8 -*-
"""
The window "Data format" of Data acquisition: what the NeXus file of a scan records about the beamline
(acquisition/data_format.py). Two tables of Tango attributes:
    At the start of each scan step   (the snapshot, as COOX's files; every motor is always written too)
    At every point                   (e.g. the sample temperature along a SPEM; empty by default)
Save keeps the choice for the next scans (~/.antares_data_format.json, shared by srv11 / srv12); Default goes back
to config/acquisition.json. Read now reads every attribute once (to check the names). Greyed out during a scan
(ui/scan_input_lock.py): a change applies from the next scan.
"""
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QMessageBox,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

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


class DataFormatPage(QWidget):
    def __init__(self, ctx, window=None):
        super(DataFormatPage, self).__init__()
        self.setObjectName("page")
        self.ctx, self.config = ctx, ctx.scans.config
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 14, 18, 14)
        body.setSpacing(10)
        sub = label("What the NeXus file of each scan records about the beamline besides the analyser's data and the "
                    "scanned positions. The default is the configuration (config/acquisition.json, nexus_file); Save "
                    "keeps your choice for the next scans (srv11 and srv12 share it). A running scan keeps what it "
                    "started with.", "pageSub")
        sub.setWordWrap(True)
        body.addWidget(sub)
        self.tables, self.pickers = {}, {}
        motors = len(((self.config.get("motors") or {}).get("axes") or {}))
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
            picker.setToolTip("Choose a known attribute, or type a Tango attribute: domain/family/member/attribute")
            for text_, device, attribute in data_format.suggestions(self.config):
                picker.addItem("%s   (%s/%s)" % (text_, device, attribute), (text_, device, attribute))
            picker.setCurrentIndex(-1)
            picker.lineEdit().setPlaceholderText("a known attribute, or domain/family/member/attribute")
            row.addWidget(picker, 1)
            add = QPushButton("Add")
            add.clicked.connect(lambda _=False, k=key: self.add(k))
            row.addWidget(add)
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
