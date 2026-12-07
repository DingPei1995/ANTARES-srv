#!/bin/bash
# Double-click (file manager: Run): can srv11 / srv12 write the data directly to Ruche, and could a user's login
# open his project folder? Report: reports/ruche_access_<server>_<time>.txt (tools/lib/ruche_access_test.sh).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/lib/ruche_access_test.sh" "$@"
