"""The srv12 / srv11 build of ARPES viewer, and the ARPES viewer it is converted from.

Everything without a window (``arpes_viewer``: the readers, the tools, the data model) is the Beamtime
Assistant's copy of ARPES viewer, converted for Python 3.6 by ``devtools/port36.py arpes_viewer``
(``UPSTREAM.md`` records the commit); its windows are drawn here in Tk (``tkviewer``), after that copy's own,
since the servers have neither PyQt5 nor pyqtgraph. ``SRV`` counts the changes of the Tk windows.
"""
from arpes_viewer import version as _upstream

SRV = "2"
UPDATED = "2026-11-26"
BASED_ON = _upstream.VERSION
VERSION = "%s-srv%s" % (BASED_ON, SRV)
REPOSITORY = "https://github.com/DingPei1995/ANTARES-srv12-viewer"


def title():
    """``"ARPES viewer v1.3.5-srv2 (srv12 / srv11)"``."""
    return "ARPES viewer v%s (srv12 / srv11)" % VERSION


def footer():
    """The line at the foot of the main window."""
    return "ARPES viewer %s for srv12 / srv11 (Tk), updated %s" % (VERSION, UPDATED)
