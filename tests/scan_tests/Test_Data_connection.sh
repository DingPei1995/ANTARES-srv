#!/bin/bash
# Double-click (file manager: Run), after the scan tests: the data connection (what is on Ruche, what is still on
# srv5, the fetched copies, the scan lock). Read only. Report: reports/data_connection_<server>_<time>.txt
# (tools/lib/data_connection_test.sh).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/lib/data_connection_test.sh" "$@"
