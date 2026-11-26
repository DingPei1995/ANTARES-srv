#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Data acquisition program on the real Tango
# system, able to MEASURE (scans move axes and drive the analyser; asked first).
export ANTARES_OPERATE=1
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run_python.sh" Data_Acquisition.pyw "$@"
