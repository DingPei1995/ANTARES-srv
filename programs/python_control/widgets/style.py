# -*- coding: utf-8 -*-
"""Colours and the Qt style sheet of the interface. Change the look here."""

BG = "#f3f4f6"
CARD = "#ffffff"
BORDER = "#dfe3e8"
TEXT = "#1f2933"
MUTED = "#6b7280"
ACCENT = "#2563eb"
OK_GREEN = "#15803d"
DANGER = "#b91c1c"

# state -> (background, text, border). Hues follow the usual Tango convention
# (OPEN/ON green, CLOSE/OFF white, MOVING blue, STANDBY yellow, FAULT red, ALARM orange).
STATE_STYLE = {
    "ON": ("#16a34a", "#ffffff", "#16a34a"), "OPEN": ("#16a34a", "#ffffff", "#16a34a"),
    "EXTRACT": ("#16a34a", "#ffffff", "#16a34a"), "RUNNING": ("#166534", "#ffffff", "#166534"),
    "OFF": ("#ffffff", TEXT, "#9aa5b1"), "CLOSE": ("#ffffff", TEXT, "#9aa5b1"),
    "INSERT": ("#ffffff", TEXT, "#9aa5b1"),
    "MOVING": ("#3b82f6", "#ffffff", "#3b82f6"), "STANDBY": ("#facc15", TEXT, "#eab308"),
    "FAULT": ("#dc2626", "#ffffff", "#dc2626"), "ALARM": ("#f97316", "#ffffff", "#f97316"),
    "INIT": ("#d6c97a", TEXT, "#bfb15f"), "DISABLE": ("#c026d3", "#ffffff", "#c026d3"),
    "UNKNOWN": ("#9ca3af", "#ffffff", "#9ca3af"),
}
NO_ANSWER = ("#e5e7eb", MUTED, "#cbd5e1")
# A value read from the beamline: green, never grey (grey = an input that is disabled, or no answer). Owner 2026-12-12.
READ_BG = "#dcfce7"
READ_TRUE_BG = "#bbf7d0"                                # a TRUE reading: a stronger green
QUALITY_BG = {"VALID": READ_BG, "ALARM": "#ffedd5", "WARNING": "#fef9c3", "CHANGING": "#dbeafe",
              "INVALID": "#e5e7eb"}

SHEET = """
* { font-family: "Segoe UI", "Arial"; font-size: 9pt; color: %(text)s; }
QMainWindow, QDialog, QScrollArea, #page { background: %(bg)s; }
QScrollArea { border: none; }
#header { background: #ffffff; border-bottom: 1px solid %(border)s; }
#appTitle { font-size: 12pt; font-weight: 600; }
#pageTitle { font-size: 13pt; font-weight: 600; }
#pageSub, #muted { color: %(muted)s; }
#card { background: %(card)s; border: 1px solid %(border)s; border-radius: 8px; }
#mapBox { background: #ffffff; border: 1px solid %(border)s; border-radius: 6px; }
#mapBox:hover { border-color: %(accent)s; background: #f5f8ff; }
#mapBoxOff { background: #f1f3f5; border: 1px dashed %(border)s; border-radius: 6px; }
QGroupBox { background: %(card)s; border: 1px solid %(border)s; border-radius: 8px; margin-top: 8px; padding: 6px 6px 4px 6px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QProgressBar { border: 1px solid %(border)s; border-radius: 4px; text-align: center; background: #f8fafc; height: 16px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 3px; }
#cardTitle { font-size: 10pt; font-weight: 600; }
#sectionTitle { font-size: 11pt; font-weight: 600; }
#badge { color: %(muted)s; font-size: 8pt; font-weight: 600; }
#device { color: %(muted)s; font-size: 8pt; }
#note { background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 3px 6px; color: #78350f; }
#value { font-family: "Consolas", "Courier New"; font-size: 9.5pt; border: 1px solid %(border)s;
         border-radius: 4px; padding: 1px 5px; }
QPushButton { background: #ffffff; border: 1px solid #c5ccd6; border-radius: 5px; padding: 2px 8px; }
QPushButton:hover { background: #eef2ff; border-color: %(accent)s; }
QPushButton:pressed { background: #dbeafe; }
QPushButton:disabled { background: #f3f4f6; color: #a0a7b3; border-color: #e1e4e8; }
QPushButton#command { font-weight: 600; }
QPushButton#atk { color: #6d28d9; font-weight: 600; padding: 3px 4px; }
QPushButton#atk:disabled { color: #b6bcc6; }
QPushButton#go { background: #1d4ed8; color: #ffffff; border-color: #1d4ed8; font-weight: 600; padding: 3px 12px; }
QPushButton#go:hover { background: #1e40af; }
QPushButton#go:disabled { background: #e5e7eb; color: #9ca3af; border-color: #e1e4e8; }
QPushButton#stop { background: #dc2626; color: #ffffff; border: 2px solid #991b1b; border-radius: 6px;
                   font-weight: 700; font-size: 11pt; padding: 4px 14px; min-height: 22px; min-width: 76px; }
QPushButton#stop:hover { background: #b91c1c; border-color: #7f1d1d; }
QPushButton#stop:pressed { background: #7f1d1d; }
QPushButton#stop:disabled { background: #f0a3a3; color: #ffffff; border-color: #e58a8a; }
QPushButton#emergencyStop { background: #dc2626; color: #ffffff; border: 2px solid #7f1d1d; border-radius: 6px;
                   font-weight: 800; font-size: 11pt; padding: 5px 12px; min-height: 24px; }
QPushButton#emergencyStop:hover { background: #b91c1c; }
QPushButton#emergencyStop:disabled { background: #fecaca; color: #ffffff; border-color: #fca5a5; }
QPushButton#emergencyFrontEnd { background: #7f1d1d; color: #fde047; border: 2px solid #450a0a; border-radius: 6px;
                   font-weight: 800; font-size: 11pt; padding: 5px 12px; min-height: 24px; }
QPushButton#emergencyFrontEnd:hover { background: #450a0a; }
QPushButton#emergencyFrontEnd:disabled { background: #d6b4b4; color: #fff7c2; border-color: #c9a3a3; }
QPushButton#panelButton { background: #ffffff; border: 1px solid #b6c2d2; border-radius: 8px; font-size: 10.5pt;
                   font-weight: 600; padding: 8px 12px; min-width: 150px; min-height: 26px; }
QPushButton#panelButton:hover { background: #eef2ff; border-color: %(accent)s; }
QPushButton#panelButton:checked { background: #dbeafe; border-color: %(accent)s; }
#synBox { background: #ffffff; border: 1px solid #b6c2d2; border-radius: 6px; }
#synTitle { font-size: 10pt; font-weight: 700; }
#pipe { background: #94a3b8; }
#rowName { font-weight: 600; }
#warn { background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; padding: 3px 6px; color: #991b1b; font-weight: 600; }
#mono { font-family: "Consolas", "Courier New"; font-size: 9.5pt; }
#tableHead { color: %(muted)s; font-size: 8pt; font-weight: 600; }
QPushButton#link { border: none; color: %(accent)s; padding: 2px 4px; background: transparent; }
QPushButton#link:hover { text-decoration: underline; }
QTreeWidget { background: #ffffff; border: none; border-right: 1px solid %(border)s; padding: 4px; }
QTreeWidget::item { padding: 1px 2px; }
QTreeWidget::item:selected { background: #dbeafe; color: %(text)s; }
QLineEdit { background: #ffffff; border: 1px solid #c5ccd6; border-radius: 5px; padding: 2px 5px; }
QLineEdit:disabled { background: #f3f4f6; color: #a0a7b3; border-color: #e1e4e8; }
QTabWidget::pane { border: 1px solid %(border)s; background: %(bg)s; border-radius: 6px; }
QTabBar { font-weight: 600; }
QTabBar::tab { background: #e5e7eb; border: 1px solid %(border)s; border-bottom: none; padding: 4px 12px;
               margin-right: 2px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #ffffff; color: %(accent)s; }
QTableWidget { background: #ffffff; border: none; gridline-color: #eef0f3; }
QHeaderView::section { background: #f8fafc; border: none; border-bottom: 1px solid %(border)s; padding: 2px 4px; }
#nav { background: #eef1f5; border-right: 1px solid %(border)s; }
#navSection { color: %(muted)s; font-size: 9pt; font-weight: 600; padding: 8px 0 2px 4px; }
QPushButton#navItem { background: transparent; border: none; border-radius: 5px; text-align: left; padding: 5px 6px;
    font-size: 10.5pt; }
QPushButton#navItem:hover { background: #dde3ec; }
QPushButton#navItem:checked { background: %(accent)s; color: #ffffff; font-weight: 600; }
QPushButton#navItem:disabled { color: #a0a7b3; background: transparent; }
QPushButton#navChild { background: transparent; border: none; border-radius: 5px; text-align: left; padding: 3px 6px 3px 18px;
    font-size: 10pt; }
QPushButton#navChild:hover { background: #dde3ec; }
QPushButton#navChild:checked { background: %(accent)s; color: #ffffff; font-weight: 600; }
QToolButton#navClose { border: none; background: transparent; color: %(muted)s; padding: 0 4px; }
QToolButton#navClose:hover { color: #b91c1c; }
#card[clickable="true"]:hover { border-color: %(accent)s; background: #f5f8ff; }
#card[clickable="true"] #sectionTitle { font-size: 12.5pt; }
#card[clickable="true"] #muted { font-size: 10pt; }
QPushButton#back { font-size: 10.5pt; font-weight: 600; padding: 4px 18px; }
#pageTitleBar { background: #ffffff; border-bottom: 1px solid %(border)s; }
""" % {"bg": BG, "card": CARD, "border": BORDER, "text": TEXT, "muted": MUTED, "accent": ACCENT}


# Pressure colours (config/vacuum.json gives the limits): level -> (background, text)
LEVEL_STYLE = {"good": ("#dcfce7", "#14532d"), "alarm": ("#fdba74", "#7c2d12"), "warning": ("#fef08a", "#713f12"),
               "bad": ("#fecaca", "#7f1d1d"), "unknown": ("#e5e7eb", MUTED)}


def pill(colors, extra=""):
    return ("background:%s; color:%s; border:1px solid %s; border-radius:10px; padding:1px 8px;"
            "font-weight:600; font-size:8.5pt; %s" % (colors[0], colors[1], colors[2], extra))


def install_dialog_order(app):
    """Every confirmation box and dialog of the program: Yes / OK on the left, No / Cancel on the right (the
    usual order, as on Windows), whatever the desktop of the computer (on Linux, Qt follows GNOME / KDE,
    which put No first). Only the place of the buttons changes: the default button stays the same."""
    from PyQt5.QtWidgets import QDialogButtonBox, QProxyStyle, QStyle

    class YesFirst(QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, data=None):
            if hint == QStyle.SH_DialogButtonLayout:
                return QDialogButtonBox.WinLayout
            return super(YesFirst, self).styleHint(hint, option, widget, data)

    style = YesFirst()
    app.setStyle(style)
    return style
