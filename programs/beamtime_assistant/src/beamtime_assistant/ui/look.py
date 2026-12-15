"""The look of the Assistant's own windows: Python Control's (its style sheet and the names of its parts), so that the
AI assistant, the agent's window and the digital twin look like the main panel and Python Control's pages (owner,
2026-12-15).

    page title (pageTitle) and a short grey line under it (muted)
    cards: white frames with a rounded border (card), a title (sectionTitle) whose tooltip holds the explanation
    buttons: go (blue, the main action), stop (red), command (bold), the others plain

No long explanatory texts on the windows: what the user guide says goes into tooltips (owner, 2026-12-14).
"""
from __future__ import annotations

from ._qt import QtCore, QtWidgets


def sheet() -> str:
    """Python Control's style sheet (widgets/style.py), or "" when Python Control cannot be found."""
    try:
        from .. import python_control
        python_control.ensure()
        from widgets import style
        return style.SHEET
    except Exception:                                   # noqa: BLE001 (a plain look is better than no window)
        return ""


def apply(window: QtWidgets.QWidget, page: QtWidgets.QWidget | None = None) -> None:
    """The style sheet on `window` (its children and dialogs follow); `page`: the widget painted as a page."""
    window.setStyleSheet(sheet())
    if page is not None:
        page.setObjectName("page")
        page.setAttribute(QtCore.Qt.WA_StyledBackground, True)


def label(text: str, name: str = "", tip: str = "") -> QtWidgets.QLabel:
    out = QtWidgets.QLabel(text)
    if name:
        out.setObjectName(name)
    if tip:
        out.setToolTip(tip)
    return out


def title_bar(title: str, sub: str = "", tip: str = "") -> QtWidgets.QWidget:
    """The page title and its short grey line, as at the top of the main panel."""
    holder = QtWidgets.QWidget()
    box = QtWidgets.QVBoxLayout(holder)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(2)
    box.addWidget(label(title, "pageTitle", tip))
    if sub:
        line = label(sub, "muted", tip)
        line.setWordWrap(True)
        box.addWidget(line)
    return holder


def card(title: str = "", tip: str = "", spacing: int = 6):
    """(frame, its vertical layout): a card as on the main panel, with its title (the explanation in its tooltip)."""
    frame = QtWidgets.QFrame()
    frame.setObjectName("card")
    box = QtWidgets.QVBoxLayout(frame)
    box.setContentsMargins(14, 10, 14, 12)
    box.setSpacing(spacing)
    if title:
        head = label(title, "sectionTitle", tip)
        box.addWidget(head)
        frame.title = head
    return frame, box


def button(text: str, name: str = "", tip: str = "") -> QtWidgets.QPushButton:
    """A push button; name: "go" (the main action, blue), "stop" (red), "command" (bold) or "" (plain)."""
    out = QtWidgets.QPushButton(text)
    if name:
        out.setObjectName(name)
    if tip:
        out.setToolTip(tip)
    return out
