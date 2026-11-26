#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Main_chamber_positions alone, on the real Tango system, reading only.
# To act on the beamline, open it from the main panel of ANTARES_Operate.sh.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run_python.sh" apps/Main_chamber_positions.pyw "$@"
