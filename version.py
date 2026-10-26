"""The program's version and the date it was last updated.

Shown in the launcher's title bar and footer, so that a user (and a bug
report) can say which build is in use. Bump both with every change that
reaches users, and give the CHANGELOG entry the same version.

``BASED_ON`` is the version of the full ARPES viewer
(https://github.com/DingPei1995/ARPES-data-browser) this cut-down srv12
build was last brought up to date with.
"""
VERSION = "1.0.3-srv12"
UPDATED = "2026-10-26"
BASED_ON = "1.0.3"
REPOSITORY = "https://github.com/DingPei1995/ANTARES-srv12-viewer"


def title():
    """``"ANTARES srv12 viewer v1.0.3-srv12 (updated 2026-10-26)"``."""
    return "ANTARES srv12 viewer v%s (updated %s)" % (VERSION, UPDATED)


def footer():
    """The line at the foot of the main window."""
    return ("v%s, updated %s (from ARPES viewer %s) -- bug reports and the "
            "latest version: %s" % (VERSION, UPDATED, BASED_ON, REPOSITORY))
