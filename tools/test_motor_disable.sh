#!/bin/bash -l
# Server test (2026-12-16): WHY a PowerPMAC axis goes to DISABLE (S-T: "after a few moves, even short ones").
# NO BEAM NEEDED. THIS TEST MOVES ONE AXIS (S-T, or S-Z) by at most +-0.5 mm around its position, then puts it back;
# about 5-15 minutes (it waits while the axis is DISABLE).
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/motor_disable_check.py: the axis's settings (GetAdvancedAxisParams) and its PowerPMAC motor's variables
# (queries only: I2t protection, amplifier, brake), then three patterns of moves - tiny moves one after the other,
# one longer move, tiny moves with 5 s rests - with every change of State / Status logged and timed.
# Refused when the access switch is READ or a scan runs. Report: reports/motor_disable_<server>_<time>.txt.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/motor_disable_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
axis="${ANTARES_DISABLE_AXIS:-S-T}"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    axis="$(zenity --list --radiolist --title="ANTARES motor DISABLE test (MOVES ONE AXIS)" --width=640 --height=300 \
        --text="Why does an axis go DISABLE after a few moves? This test MOVES ONE AXIS by at most +-0.5 mm around
where it is now (tiny moves, one longer move, moves with rests), logs its state, then puts it back.
No beam needed. The sample must be in a safe place. No scan may run meanwhile.

Which axis:" --column="" --column="Axis" --column="" \
        TRUE S-T "the one seen DISABLE most (43-67 s)" FALSE S-Z "the vertical axis" 2>/dev/null)"
    [ -z "$axis" ] && exit 0                                  # Cancel: nothing moved
fi
access=write                                                  # the access switch, as run.sh
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access=read
{
    echo "=== Motor DISABLE test (MOVES $axis by at most +-0.5 mm, then back)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "axis: $axis, access switch: $access"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv ANTARES_ACCESS="$access" \
            timeout 2400 "$PY" -u "$REPO/tools/motor_disable_check.py" --axis "$axis" "$@" 2>&1)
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
        --text="Done. $(grep -E '^RESULT a\)' "$REPORT" | head -1 | cut -c1-200)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
