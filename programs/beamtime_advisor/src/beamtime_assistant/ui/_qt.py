"""Qt (PyQt5) with numbers in the standard format (1234.5) whatever the system language, as QuickAlignment and
Python Control do: QLocale.c() becomes the default locale on import, before any widget is made."""
from PyQt5 import QtCore, QtGui, QtWidgets

Signal = QtCore.pyqtSignal


def use_standard_numbers() -> None:
    locale = QtCore.QLocale.c()
    locale.setNumberOptions(QtCore.QLocale.OmitGroupSeparator | QtCore.QLocale.RejectGroupSeparator)
    QtCore.QLocale.setDefault(locale)


use_standard_numbers()

__all__ = ["QtCore", "QtGui", "QtWidgets", "Signal", "use_standard_numbers"]
