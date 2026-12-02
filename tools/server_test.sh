#!/bin/bash -l
# The test of the current development step, started by the desktop icon "ANTARES server test"
# (launchers/Server_test.sh): ruche_access_test.sh (direct writing to Ruche, a user's login for his project folder),
# then test_one_key.sh (2026-12-02: the one-key positions and one-key homing, read only).
# It writes its report to reports/ and asks what was seen. Read only, like every test here. A last box lists the
# reports to upload. The earlier tests (find_tango_trend.sh, test_trend_launcher.sh, test_new_scans.sh,
# test_vacuum_colours.sh) stay in tools/ and can be started by hand.
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
marker="$(mktemp)"
ANTARES_NO_FINAL_BOX=1 "$HERE/ruche_access_test.sh" "$@"
"$HERE/test_one_key.sh"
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
