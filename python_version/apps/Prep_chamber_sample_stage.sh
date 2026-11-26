#!/bin/bash
# Double-click (file manager: Run) or start from a terminal. Same as Prep_chamber_sample_stage.pyw on Windows.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run_python.sh" apps/Prep_chamber_sample_stage.pyw "$@"
