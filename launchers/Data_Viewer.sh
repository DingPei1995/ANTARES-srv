#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's Data viewer (reads result files only, never Tango).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" viewer "$@"
