#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the main panel on the real Tango system, able to
# ACT on the beamline (commands, set-points, scans; asked first; the read-only switch locks it again).
# The panels and the Data acquisition program it opens act too.
export ANTARES_OPERATE=1
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run_python.sh" ANTARES.pyw "$@"
