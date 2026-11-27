#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's main panel on the real Tango system, READING only (locked).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" control --tango --read-only "$@"
