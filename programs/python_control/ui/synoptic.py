# -*- coding: utf-8 -*-
"""
The beamline as a picture.

BeamlineMap   one row, upstream on the left, downstream on the right: every
              chamber with its drawing, joined by arrows, the sector valves
              between them. Click a valve: window to open or close it. Click
              a chamber: its vacuum details.
ValveMark     a valve as a coloured mark (its state); click = ValveDialog.
The drawings and symbols are those of the COOX project (assets/images).
"""
import os

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from widgets import style
from widgets.device_card import label

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.path.join(ROOT, "assets", "images")
_cache = {}


def _trimmed(pm):
    """The picture without its white / transparent margins (so that drawings of the same height
    really look the same height)."""
    image = pm.toImage()
    w, h = image.width(), image.height()
    step = max(1, min(w, h) // 200)

    def blank(x, y):
        color = image.pixelColor(x, y)
        return color.alpha() < 20 or (color.red() > 235 and color.green() > 235 and color.blue() > 235)

    def first(points_of_line, lines):
        for index in lines:
            if not all(blank(x, y) for x, y in points_of_line(index)):
                return index
        return None
    top = first(lambda y: ((x, y) for x in range(0, w, step)), range(h))
    if top is None:
        return pm
    bottom = first(lambda y: ((x, y) for x in range(0, w, step)), range(h - 1, -1, -1))
    left = first(lambda x: ((x, y) for y in range(0, h, step)), range(w))
    right = first(lambda x: ((x, y) for y in range(0, h, step)), range(w - 1, -1, -1))
    return pm.copy(left, top, right - left + 1, bottom - top + 1)


def picture(name, width, height, same_height=False):
    """Scaled picture from assets/images, or None.
    same_height=True: margins trimmed, then scaled to exactly `height` (width follows, at most 3 x width):
    used for the chamber drawings, which must all have the same height."""
    if not name:
        return None
    key = (name.lower(), width, height, same_height)
    if key not in _cache:
        pm = QPixmap(os.path.join(IMAGES, name.lower()))
        if pm.isNull():
            _cache[key] = None
        elif same_height:
            pm = _trimmed(pm)
            scaled = pm.scaledToHeight(height, Qt.SmoothTransformation)
            if scaled.width() > 3 * width:
                scaled = pm.scaled(3 * width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            _cache[key] = scaled
        else:
            _cache[key] = pm.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return _cache[key]


def picture_label(name, width, height, fallback="", same_height=False):
    box = QLabel()
    box.setAlignment(Qt.AlignCenter)
    pm = picture(name, width, height, same_height)
    if pm is not None:
        box.setPixmap(pm)
        box.setFixedSize(pm.width(), height if same_height else pm.height())
    else:
        box.setFixedSize(width, height)
        box.setText(fallback)
        box.setObjectName("muted")
    return box


def valve_place(equipment):
    """Where a valve is, in words. Sector valves: the two chambers; others: the text of the COOX screen."""
    link = equipment.get("connects")
    if link:
        return "between %s (upstream) and %s (downstream)" % (link["upstream"], link["downstream"])
    if equipment.get("role"):
        return equipment["role"]
    return "position not given in the COOX synoptic"


def short_valve_name(equipment):
    name = equipment["name"].rsplit("_", 1)[-1] if "_" in equipment["name"] else equipment["name"]
    if name.lower() in ("valve", "") or not any(c.isdigit() for c in name):
        name = equipment["device"].rsplit("/", 1)[-1].upper()
    return name


class ValveMark(QLabel):
    """A valve: its short name on its state colour. Click: window to open or close it."""

    def __init__(self, equipment, scope, text=None, width=46):
        super(ValveMark, self).__init__(text or short_valve_name(equipment))
        self.equipment, self.scope = equipment, scope
        self.setAlignment(Qt.AlignCenter)
        self.setFixedSize(width, 22)
        self.setCursor(Qt.PointingHandCursor)
        self._paint(style.NO_ANSWER, "no answer yet")
        scope.watch_state(equipment["device"], self.on_state)

    def _paint(self, colors, state):
        self.state_text = state                         # printed in the readings (widgets/printing.py)
        self.setStyleSheet("background:%s; color:%s; border:1px solid %s; border-radius:4px;"
                           "font-size:8pt; font-weight:700;" % colors)
        self.setToolTip("%s  (%s)\nValve %s\nState: %s\nClick to open or close it" % (
            self.equipment["title"], self.equipment["device"], valve_place(self.equipment), state))

    def on_state(self, payload):
        if not payload["ok"]:
            self._paint(style.NO_ANSWER, "no answer")
        else:
            self._paint(style.STATE_STYLE.get(payload["state"], style.STATE_STYLE["UNKNOWN"]), payload["state"])

    def mousePressEvent(self, event):
        opener = getattr(self.scope.navigator, "open_valve", None)
        if opener is not None:
            opener(self.equipment)


def sector_valves(data, upstream, downstream):
    return [e for e in sorted(data["equipment"].values(), key=lambda e: e["name"])
            if e.get("connects") and e["connects"]["upstream"] == upstream
            and e["connects"]["downstream"] == downstream]


class _MapBox(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, section, picture_name, count, active):
        super(_MapBox, self).__init__()
        self.code = section["id"]
        self.setObjectName("mapBox" if active else "mapBoxOff")
        self.setFixedHeight(122)
        self.setCursor(Qt.PointingHandCursor if active else Qt.ArrowCursor)
        self.active = active
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3, 5, 3, 4)
        layout.setSpacing(2)
        drawing = picture_label(picture_name, 50, 44, "-", same_height=True)
        self.setMinimumWidth(max(92, drawing.width() + 8))     # an explicit minimum overrides the layout's
        layout.addWidget(drawing, 0, Qt.AlignHCenter)
        layout.addWidget(label(self.code, "cardTitle"), 0, Qt.AlignHCenter)
        sub = label(section["title"] or "", "device")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignHCenter)
        layout.addWidget(sub)
        self.setToolTip("%s  %s\n%d valves, pumps and gauges. Click: vacuum details of this chamber" % (
            self.code, section["title"], count) if active else "%s  %s" % (self.code, section["title"]))

    def mousePressEvent(self, event):
        if self.active:
            self.clicked.emit(self.code)


class BeamlineMap(QFrame):
    """counts: {section id: number of vacuum items}."""
    section_clicked = pyqtSignal(str)

    @staticmethod
    def _gap(data, upstream, downstream, scope):
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        arrow = label("→")
        arrow.setAlignment(Qt.AlignCenter)
        arrow.setStyleSheet("font-size:11pt; color:#94a3b8;")
        column.addStretch(1)
        column.addWidget(arrow)
        if scope is not None:
            for equipment in sector_valves(data, upstream, downstream):
                column.addWidget(ValveMark(equipment, scope))
        column.addStretch(1)
        return box

    def __init__(self, data, counts, scope=None, parent=None):
        super(BeamlineMap, self).__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        head = QHBoxLayout()
        head.addWidget(label("Beamline map", "sectionTitle", "left = upstream (source), right = downstream (sample). "
                             "Coloured marks = sector valves: click one to open or close it. Click a chamber for its "
                             "vacuum details."))
        head.addStretch(1)
        outer.addLayout(head)
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(1)
        sections = [s for s in data["sections"] if s["id"] != "C00"]     # C00 = common devices, not a chamber
        for index, section in enumerate(sections):
            if index:
                row.addWidget(self._gap(data, sections[index - 1]["id"], section["id"], scope))
            box = _MapBox(section, data["section_pictures"].get(section["id"]),
                          counts.get(section["id"], 0), counts.get(section["id"], 0) > 0)
            box.clicked.connect(self.section_clicked.emit)
            row.addWidget(box)
        row.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedHeight(146)
        area.setWidget(row_widget)
        self.row_widget = row_widget                    # its width: the whole map (the main panel opens to it)
        outer.addWidget(area)
