#!/bin/bash -l
# Server test (2026-12-16): the M1A correction from the photodiode ("Keep the beam intensity constant", acquisition/
# position_lock.py) - THIS TEST MOVES M1A (by at most a few hundred UU), then puts it back where it was.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/m1a_lock_check.py, with the same code as a scan: reads the beam (no beam: nothing moves, the beam-down
# protection), takes the reference (M1A one step down and up), moves M1A by an offset as a heated mirror would, runs
# the check and the correction (the short M1A scan, M1A where the diode gives the reference again), reports, and puts
# M1A back. Needs the BEAM (front end open). Refused when the access switch is READ or a scan runs.
# Report: reports/m1a_lock_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/m1a_lock_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
offset="${ANTARES_M1A_OFFSET:-}"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    offset="$(zenity --list --radiolist --title="ANTARES M1A correction test (MOVES M1A)" --width=640 --height=330 \
        --text="This test MOVES M1A (mirror M1, i12-m-c02/op/mir1-mt_rz.2), about 2 minutes, then puts it back.
It needs the BEAM (front end open); without beam it moves nothing (and checks that).
No scan may run meanwhile. Note the M1A position now (COOX) in case it must be set by hand.

The offset that imitates a heated mirror (M1A units, UU; the usual M1A scan steps by 20):" \
        --column="" --column="Offset (UU)" --column="" \
        FALSE 20 "small (may stay within the 5 % tolerance: a forced correction then)" \
        TRUE 40 "middle" FALSE 80 "large" 2>/dev/null)"
    [ -z "$offset" ] && exit 0                                # Cancel: nothing moved
fi
offset="${offset:-40}"
access=write                                                  # the access switch, as run.sh
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access=read
{
    echo "=== M1A correction test (MOVES M1A, then puts it back)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "offset: $offset UU, access switch: $access"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv ANTARES_ACCESS="$access" \
            timeout 900 "$PY" -u "$REPO/tools/m1a_lock_check.py" --offset "$offset" "$@" 2>&1)
        echo "exit code: $?"
    fi
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES M1A correction test: M1A moving (about 2 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES M1A correction test" --width=640 \
        --text="Optional: what did COOX / the diode trend show (the diode during the test, M1A at the end)? Empty = nothing." 2>/dev/null)"
fi
{
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee -a "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES M1A correction test" --width=560 \
        --text="Done. $(grep -E '^RESULT' "$REPORT" | head -1 | cut -c1-200)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
