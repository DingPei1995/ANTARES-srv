#!/bin/bash
# Double-click (desktop: "ANTARES server test", or file manager: Run): the test of the current development step
# (tools/lib/server_test.sh runs the .sh at the top of tools/: only the current test is there). The report goes to reports/:
# upload it to GitHub (ANTARES-srv, folder reports/).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../tools/lib/server_test.sh" "$@"
