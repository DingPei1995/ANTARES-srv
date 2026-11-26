#!/bin/bash
# Double-click (file manager: Run) or start from a terminal. Same as ANTARES_Tango_ReadOnly.pyw on Windows.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run_python.sh" ANTARES_Tango_ReadOnly.pyw "$@"
