#!/bin/bash
# Double-click (file manager: Run) or start from a terminal. Same as Beamline_optics.pyw on Windows.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run_python.sh" apps/Beamline_optics.pyw "$@"
