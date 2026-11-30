#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Trend on the real Tango system = the ATK Trend of TangoRoot (read only;
# Python Control's runtime/atk_trend.py); Python Control's own trend window when the ATK Trend cannot start.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../run.sh" control --module trend --tango "$@"
