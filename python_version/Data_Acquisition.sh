#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Data acquisition program on the real Tango
# system, READING ONLY (dry runs and readings; no scan is sent). To measure: Data_Acquisition_Operate.sh.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run_python.sh" Data_Acquisition.pyw "$@"
