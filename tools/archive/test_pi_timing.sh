#!/bin/bash -l
# Server test (2026-12-07): timing of the piezo stage PI X / PI Y - THIS TEST MOVES PI X AND PI Y (then puts them
# back). Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/lib/pi_timing_test.py writes PI X / PI Y in steps of 0.1 .. max um around their position (inside 0..300 um),
# reads the stage's own read-back (Xmao / Ymao, State) after every write, puts both back where they were, and the
# report proposes the delay after a PI move set by the step size (motors.axes.PI X / PI Y .settle). Refused when the
# access switch is READ or a scan runs. Report: reports/pi_timing_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/pi_timing_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
max="${ANTARES_PI_MAX_STEP:-}"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    max="$(zenity --list --radiolist --title="ANTARES PI timing test (MOVES PI X / PI Y)" --width=600 --height=300 \
        --text="This test MOVES PI X and PI Y (the piezo stage, lateral only) over up to their whole range, about 2 minutes,
then puts them back. Nothing else moves. No scan may run meanwhile.

Largest step (the fast axis' line return of a SPEM is about its range):" \
        --column="" --column="Largest step (um)" --column="" \
        FALSE 50 "small ranges" FALSE 100 "middle ranges" TRUE 300 "full range: 0 / 300 line return (0 <-> 300 um)" 2>/dev/null)"
    [ -z "$max" ] && exit 0                                   # Cancel: nothing moved
fi
max="${max:-300}"
access=write                                                  # the access switch, as run.sh
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access=read
{
    echo "=== PI X / PI Y timing test (WRITES PI X / PI Y, then puts them back)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "largest step: $max um, access switch: $access"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv ANTARES_ACCESS="$access" \
            timeout 900 "$PY" -u "$REPO/tools/lib/pi_timing_test.py" --max-step "$max" "$@" 2>&1)
        echo "exit code: $?"
    fi
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    # a window that shows the line being done (the test takes about a minute; nothing else opens)
    tee /dev/stderr | sed -u 's/^/# /' | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES PI timing test: PI X / PI Y moving (about 2 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES PI timing test" --width=600 \
        --text="Optional: anything seen (the stage, COOX, errors)? Empty = nothing." 2>/dev/null)"
fi
{
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee -a "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES PI timing test" --width=560 \
        --text="Done. $(grep -E '^proposed' "$REPORT" | head -1 | cut -c1-200)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
