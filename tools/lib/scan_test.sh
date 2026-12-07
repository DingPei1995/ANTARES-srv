#!/bin/bash -l
# Scan test on the beamline: opens the Data acquisition program with ONE scan window (tests/scan_tests/*.sh, one
# double-click each), records in the background what the scans do, and writes a report when the program is closed.
#
#     tools/lib/scan_test.sh <window>       window: spem, focus, map_cut, photon_energy, sequence, motor_scan, sigray_mcp
#
#  1. asks the setup of the end station (normal / beam without optic / test without beam and optic);
#  2. starts Data acquisition (on Tango, read or write as the access switch says) with that window open; set the
#     parameters there and run the scans (as many as wanted); then CLOSE the Data acquisition program;
#  3. the scans need the data connection first (Data storage: project com-antares, no password, or a proposal
#     number + its password; acquisition/ruche_link.py). Every real scan writes ONE NeXus file, point by point:
#     com-antares straight into /nfs/ruche-antares/antares-soleil/com-antares/<sample folder>; a proposal in a srv5
#     staging folder, checked, then moved to /nfs/ruche-antares/antares-users/<proposal>/<sample folder>;
#  4. the report reports/scan_test_<window>_<server>_<time>.txt: the setup, every line of every scan (the
#     session record), the NeXus files of this test checked (state, points, data shapes), the errors logged;
#     a last box asks what was seen (added to the report). Also srv11's load every 5 s while the test runs (memory of
#     Data acquisition and of the Data viewer, memory available, load): measured only.
# Upload the report to GitHub (ANTARES-srv, folder reports/). The .nxs files stay in test_data/ (not in git).
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
DATA="${ANTARES_NEXUS_FALLBACK:-$REPO/test_data}"   # only when srv5 cannot be written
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

if [ "$WINDOW" = photon_energy ] && ! grep -A3 '"energy_dependent_scans"' "$REPO/programs/python_control/config/acquisition.json" \
        | grep -q '"available": *true'; then
    box info "Photon Energy Scan: WAITING FOR CALIBRATION (greyed in Data acquisition; see HANDOFF.md, open point of
2026-12-02). Nothing follows the focus of the zone plate / capillary, HU60 / HU256 or the optics yet, so this test
cannot run a scan. Data acquisition still opens: the report only records that the window was greyed."
fi

access="WRITE"
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access="READ ONLY"
box info "Data acquisition opens with the window '$WINDOW' (setup: $setup; access: $access$([ "$access" = "READ ONLY" ] && echo ': only dry runs possible, switch the access to WRITE for real scans')).

FIRST connect the data: Data storage > Data connection: project com-antares (tests: no password)
or a proposal number with its password, and a sample folder. Until then the scan windows are locked.

Set the parameters, run the scan(s). Each real scan writes a NeXus file on Ruche
(com-antares: antares-soleil/com-antares/<sample folder>; a proposal: antares-users/<proposal>/<sample folder>).

When finished, CLOSE the Data acquisition program: the report is written then."

# srv11's load while the test runs, every 5 s: memory of the Data acquisition program (and the Data viewer), memory
# available, load (measured only)
MEMLOG="$SESSION.mem"
(
    while true; do
        acq=$(pgrep -f "module acquisition" | xargs -r ps -o rss= -p 2>/dev/null | awk '{s+=$1} END {print int(s/1024)}')
        view=$(pgrep -f "Data_Viewer.pyw" | xargs -r ps -o rss= -p 2>/dev/null | awk '{s+=$1} END {print int(s/1024)}')
        avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
        echo "$(date +%T) acquisition_MB=${acq:-0} viewer_MB=${view:-0} available_MB=$avail load=$(cut -d' ' -f1 /proc/loadavg)"
        sleep 5
    done
) > "$MEMLOG" 2>/dev/null &
SAMPLER=$!

ANTARES_FOREGROUND=1 ANTARES_NEXUS_FALLBACK="$DATA" ANTARES_SCAN_SESSION="$SESSION" \
    "$REPO/run.sh" control --module acquisition --tango --open "$WINDOW" --setup "$setup"
code=$?
kill "$SAMPLER" 2>/dev/null

{
    echo "=== Scan test: window $WINDOW"
    echo "server $(hostname)   started $STARTED   ended $(date '+%F %T')   TANGO_HOST=$TANGO_HOST"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "setup chosen: $setup    access: $access    exit code of the program: $code"
    echo "NeXus files: on Ruche (the project of the data connection, sample folder); fallback folder: $DATA"
    if [ -x "$PY" ]; then
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            "$PY" "$REPO/tools/lib/scan_test_report.py" --session "$SESSION" --data "$DATA" --since "$STARTED" \
            --repo "$REPO" 2>&1)
    else
        echo "MISSING: $PY (run ./install.sh first)"; echo; cat "$SESSION"
    fi
    echo
    echo "=== srv11 load during the test (every 5 s; measured only)"
    awk '{for (i = 2; i <= NF; i++) {split($i, kv, "="); v = kv[2] + 0
            if (!(kv[1] in max) || v > max[kv[1]]) max[kv[1]] = v
            if (!(kv[1] in min) || v < min[kv[1]]) min[kv[1]] = v}; n++}
         END {printf "%d samples; Data acquisition up to %d MB, Data viewer up to %d MB, memory available down to %d MB, load up to %s\n",
              n, max["acquisition_MB"], max["viewer_MB"], min["available_MB"], max["load"]}' "$MEMLOG" 2>/dev/null
    tail -n 60 "$MEMLOG" 2>/dev/null
} > "$REPORT" 2>&1
rm -f "$SESSION" "$MEMLOG"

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

NeXus files: on Ruche, listed in the report.
Upload the report to GitHub (ANTARES-srv, folder reports/) and tell Claude."
