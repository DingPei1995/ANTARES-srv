#!/bin/bash -l
# The tests of the current development step, started by the desktop icon "ANTARES server test"
# (launchers/Server_test.sh), one after the other. Each writes its report to reports/ and asks what was seen.
# Read only, like every test here. A last box lists the reports to upload.
#   2026-11-30 (1) find_tango_trend.sh: the ATK Trend of TangoRoot opens (srv11: YES)
#   2026-11-30 (2) test_trend_launcher.sh: the Trend icon opens the ATK Trend (pending, the user tests it later)
#   2026-11-30 (3) test_new_scans.sh (srv11 report 14:14: OK): Motor scan on S-Rn / S-Rz, Motor / SigRay vs MCP (dry runs on the real
#                  positions), the MCP camera and Cap Rz read only
#   2026-11-30 (4) test_vacuum_colours.sh (srv11 report 14:15: COOX = Tango quality): vacuum colours
#   2026-12-01 (5) ruche_access_test.sh: direct writing to Ruche, a user's login for his project folder    <- current
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
marker="$(mktemp)"
ANTARES_NO_FINAL_BOX=1 "$HERE/ruche_access_test.sh" "$@"
new="$(find "$REPORTS" -maxdepth 1 -name '*.txt' -newer "$marker" -printf '%f\n' | sort)"
rm -f "$marker"
text="Tests finished (read only). Upload these reports to GitHub (ANTARES-srv, folder reports/):

$new

They are in $REPORTS"
echo "$text"
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES server test" --width=560 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
