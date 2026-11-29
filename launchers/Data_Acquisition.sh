#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Python Control's Data acquisition program on Tango, read only, or able to measure and move motors when the access switch (Access_switch.sh) is on WRITE.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" control --module acquisition --tango "$@"
