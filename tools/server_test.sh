#!/bin/bash -l
# The test of the current development step, started by the desktop icon "ANTARES server test"
# (launchers/Server_test.sh), 2026-12-07: test_beam_down.sh (during a beam down: the front end and the ring current;
# the report proposes the beam-loss settings) and tango_scan.sh (the Tango library: Jive / Astor view of the
# beamline, for offline work; a .json.gz beside its report). Both read only. The earlier ones
# (test_beamline_energy.sh, ruche_access_test.sh, test_one_key.sh) stay in tools/ and can be started by hand.
# It writes its report to reports/ and asks what was seen. Read only, like every test here. A last box lists the
# reports to upload. The earlier tests (find_tango_trend.sh, test_trend_launcher.sh, test_new_scans.sh,
# test_vacuum_colours.sh) stay in tools/ and can be started by hand.
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
marker="$(mktemp)"
ANTARES_NO_FINAL_BOX=1 "$HERE/test_beam_down.sh"
ANTARES_NO_FINAL_BOX=1 "$HERE/tango_scan.sh" "$@"
new="$(find "$REPORTS" -maxdepth 1 \( -name '*.txt' -o -name '*.json.gz' \) -newer "$marker" -printf '%f\n' | sort)"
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
