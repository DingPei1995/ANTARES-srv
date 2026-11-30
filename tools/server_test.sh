#!/bin/bash -l
# The test of the current development step, started by the desktop icon "ANTARES server test"
# (launchers/Server_test.sh). It writes its report to reports/ and asks at the end what was seen.
# Read only, like every test here. Current test (2026-11-30): the ATK Trend of TangoRoot.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/find_tango_trend.sh" "$@"
