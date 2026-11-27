#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's Data acquisition program on Tango, able to measure: it starts
# read only; untick its read-only switch to act.
export ANTARES_OPERATE=1
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" control --module acquisition --tango "$@"
