#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the main panel on the real Tango system,
# READING ONLY (nothing can be sent; the read-only switch is locked). To act on the beamline: ANTARES_Operate.sh.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run_python.sh" ANTARES.pyw "$@"
