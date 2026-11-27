#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's main panel on the real Tango system, able to ACT: it starts read only;
# untick its read-only switch to act (every Set and command is confirmed and logged). The panels and the
# Data acquisition program it opens can act too.
export ANTARES_OPERATE=1
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" control --tango "$@"
