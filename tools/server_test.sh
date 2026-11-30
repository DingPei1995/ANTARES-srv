#!/bin/bash -l
# The test of the current development step, started by the desktop icon "ANTARES server test"
# (launchers/Server_test.sh). It writes its report to reports/ and asks at the end what was seen.
# Read only, like every test here.
#   2026-11-30 (1) find_tango_trend.sh: the ATK Trend of TangoRoot opens (srv11: YES)
#   2026-11-30 (2) test_trend_launcher.sh: the Trend icon now opens the ATK Trend      <- current
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/test_trend_launcher.sh" "$@"
