#!/bin/bash
# Double-click (desktop: "ANTARES server test", or file manager: Run): the test of the current development step
# (tools/server_test.sh), read only. A box asks at the end what was seen; the report goes to reports/:
# upload it to GitHub (ANTARES-srv, folder reports/).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../tools/server_test.sh" "$@"
