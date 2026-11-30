#!/bin/bash -l
# Scan test on the beamline: opens the Data acquisition program with ONE scan window (tests/scan_tests/*.sh, one
# double-click each), records in the background what the scans do, and writes a report when the program is closed.
#
#     tools/scan_test.sh <window>       window: spem, focus, map_cut, photon_energy, sequence, motor_scan, sigray_mcp
#
#  1. asks the setup of the end station (normal / beam without optic / test without beam and optic);
#  2. starts Data acquisition (on Tango, read or write as the access switch says) with that window open; set the
#     parameters there and run the scans (as many as wanted); then CLOSE the Data acquisition program;
#  3. every real scan writes ONE NeXus file, point by point, in test_data/ of this repository (a scan stopped or cut
#     keeps the points measured): acquisition/nexus_file.py;
#  4. the report reports/scan_test_<window>_<server>_<time>.txt: the setup, every line of every scan (the
#     session record), the NeXus files of this test checked (state, points, data shapes), the errors logged;
#     a last box asks what was seen (added to the report).
# Upload the report to GitHub (ANTARES-srv, folder reports/). The .nxs files stay in test_data/ (not in git).
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
DATA="${ANTARES_NEXUS_DIR:-$REPO/test_data}"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
WINDOW="${1:-spem}"
mkdir -p "$REPORTS" "$DATA"
STAMP="$(date +%F_%H%M%S)"
REPORT="$REPORTS/scan_test_${WINDOW}_$(hostname -s)_$STAMP.txt"
SESSION="$REPORTS/.scan_session_$STAMP.log"
STARTED="$(date '+%F %T')"
: > "$SESSION"

box() {   # box <kind> <text>
    if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
        zenity --"$1" --title="ANTARES scan test" --width=560 --text="$2" 2>/dev/null
    elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
        xmessage -center "$2" 2>/dev/null
    fi
}

setup="${ANTARES_SETUP:-}"
if [ -z "$setup" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    setup="$(zenity --list --radiolist --title="ANTARES scan test: $WINDOW" --width=560 --height=260 \
        --text="Setup of the end station for this test (it can still be changed in the Data acquisition window):" \
        --column="" --column="Setup" --column="Meaning" \
        TRUE no_beam_no_optic "Test: no beam, no ZP / capillary" \
        FALSE beam_no_optic "Beam, ZP and capillary parked" \
        FALSE normal "Normal: beam, ZP or capillary in place" 2>/dev/null)"
    [ -z "$setup" ] && exit 0                         # Cancel: nothing started
fi
setup="${setup:-no_beam_no_optic}"

access="WRITE"
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access="READ ONLY"
box info "Data acquisition opens with the window '$WINDOW' (setup: $setup; access: $access$([ "$access" = "READ ONLY" ] && echo ': only dry runs possible, switch the access to WRITE for real scans')).

Set the parameters, run the scan(s). Each real scan writes a NeXus file in
$DATA

When finished, CLOSE the Data acquisition program: the report is written then."

ANTARES_FOREGROUND=1 ANTARES_NEXUS_DIR="$DATA" ANTARES_SCAN_SESSION="$SESSION" \
    "$REPO/run.sh" control --module acquisition --tango --open "$WINDOW" --setup "$setup"
code=$?

{
    echo "=== Scan test: window $WINDOW"
    echo "server $(hostname)   started $STARTED   ended $(date '+%F %T')   TANGO_HOST=$TANGO_HOST"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "setup chosen: $setup    access: $access    exit code of the program: $code"
    echo "NeXus folder: $DATA"
    if [ -x "$PY" ]; then
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            "$PY" "$REPO/tools/scan_test_report.py" --session "$SESSION" --data "$DATA" --since "$STARTED" \
            --repo "$REPO" 2>&1)
    else
        echo "MISSING: $PY (run ./install.sh first)"; echo; cat "$SESSION"
    fi
} > "$REPORT" 2>&1
rm -f "$SESSION"

seen=""
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES scan test: $WINDOW" --width=620 \
        --text="What was seen? (did the scans run as expected, the Data viewer, anything strange; empty = OK)" \
        2>/dev/null)"
fi
{ echo; echo "=== What was seen (owner)"; echo "${seen:-(nothing typed)}"; echo; echo "Report: $REPORT"; } >> "$REPORT"
cat "$REPORT"
box info "Scan test finished. Report:
$REPORT

NeXus files in $DATA (listed in the report).
Upload the report to GitHub (ANTARES-srv, folder reports/) and tell Claude."
