"""Qt (PyQt5) with numbers in the standard format (1234.5) whatever the system language, as QuickAlignment and
Python Control do: QLocale.c() becomes the default locale on import, before any widget is made."""
from PyQt5 import QtCore, QtGui, QtWidgets

Signal = QtCore.pyqtSignal


def use_standard_numbers() -> None:
    locale = QtCore.QLocale.c()
    locale.setNumberOptions(QtCore.QLocale.OmitGroupSeparator | QtCore.QLocale.RejectGroupSeparator)
    QtCore.QLocale.setDefault(locale)


use_standard_numbers()


class _YesFirst(QtWidgets.QProxyStyle):
    def styleHint(self, hint, option=None, widget=None, data=None):
        if hint == QtWidgets.QStyle.SH_DialogButtonLayout:
            return QtWidgets.QDialogButtonBox.WinLayout
        return super().styleHint(hint, option, widget, data)


def yes_first(app) -> None:
    """Every dialog of the program: Yes / OK on the left, No / Cancel on the right (the usual order), whatever
    the desktop (on Linux, Qt follows GNOME / KDE, which put No first), as Python Control's windows do. Only the
    place of the buttons changes, not the default button."""
    if not isinstance(app.style(), _YesFirst):
        current = app.style().objectName() if app.style() is not None else ""
        app.setStyle(_YesFirst(current) if current else _YesFirst())    # the widget style in use is kept


def application(argv=None):
    """The QApplication (made if there is none yet), with yes_first()."""
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(list(argv or []))
    yes_first(app)
    return app


__all__ = ["QtCore", "QtGui", "QtWidgets", "Signal", "application", "use_standard_numbers", "yes_first"]
