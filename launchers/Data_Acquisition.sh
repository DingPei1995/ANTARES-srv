#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's Data acquisition program on Tango, READING only (dry runs, readings).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" control --module acquisition --tango --read-only "$@"
