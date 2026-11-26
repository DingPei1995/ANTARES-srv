#!/bin/bash
# Double-click (file manager: Run) or start from a terminal. Same as Main_chamber_positions.pyw on Windows.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run_python.sh" apps/Main_chamber_positions.pyw "$@"
