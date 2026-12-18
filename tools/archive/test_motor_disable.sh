#!/bin/bash -l
# Server test (2026-12-16): WHY S-T goes to DISABLE during a rough SPEM ("after a few moves, even short ones").
# NO BEAM NEEDED. THIS TEST MOVES S-T OVER -5 .. +5 mm (its usual range) in steps of 0.2, 0.1 and 0.05 mm, then puts
# it back; about 10-30 minutes (it waits while S-T is DISABLE).
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/motor_disable_check.py: the axis's settings (GetAdvancedAxisParams) and its PowerPMAC motor's variables
# (queries only: I2t protection, amplifier, brake), then the moves - steps of 0.2 / 0.1 / 0.05 mm one after another,
# one long move, steps with 5 s rests - with every change of State / Status logged and timed.
# Refused when the access switch is READ or a scan runs. Report: reports/motor_disable_<server>_<time>.txt.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/motor_disable_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
axis="S-T"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --question --title="ANTARES motor DISABLE test (MOVES S-T)" --width=620 \
        --text="Why does S-T go DISABLE during a rough SPEM? This test MOVES S-T OVER -5 .. +5 mm in steps of
0.2, 0.1 and 0.05 mm (as a rough SPEM does), one long move, steps with rests; it logs the state, then puts S-T back.
About 10-30 minutes. No beam needed. The sample must be in a safe place (S-T only moves). No scan may run.

Start?" 2>/dev/null || exit 0                                # No: nothing moved
fi
access=write                                                  # the access switch, as run.sh
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access=read
{
    echo "=== Motor DISABLE test (MOVES $axis over -5 .. +5 mm, then back)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "axis: $axis, access switch: $access"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv ANTARES_ACCESS="$access" \
            timeout 2400 "$PY" -u "$REPO/tools/archive/motor_disable_check.py" --axis "$axis" "$@" 2>&1)
        echo "exit code: $?"
    fi
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES motor DISABLE test: $axis moving" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES motor DISABLE test" --width=640 \
        --text="Optional: what did the ATK panel of $axis show (colour, status text) while DISABLE? Empty = nothing." 2>/dev/null)"
fi
{
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee -a "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES motor DISABLE test" --width=560 \
        --text="Done. $(grep -E '^RESULT (negative|positive) side' "$REPORT" | head -2 | cut -c1-200)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
