#!/bin/bash -l
# Server test (2026-12-16): how long scans really take - NO BEAM NEEDED. THIS TEST MOVES S-T in 1 mm windows at -4,
# -2, +2, +4 mm (rough SPEMs), S-Z (+-0.05 mm) and PI X / PI Y (+-2 um), sets the analyser; every motor goes back where it was.
# About 15-40 min (S-T's DISABLE waits).
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/scan_timing_check.py: real scans of the Data acquisition engine (limits, anti-collision, scan lock):
#   1. the analyser in Fixed (Frames 100 ms x NoScans 10): its real time per point;
#   2. the analyser in Swept, three regions (21 / 61 steps of 0.05 eV, 31 steps of 0.1 eV): TotSteps / NoSteps and
#      the real time per sweep against steps x step time (does the sweep add the detector's energy width?);
#   3. rough SPEMs in 1 mm S-T windows at -4, -2, +2, +4, two each (step 0.2 / 0.1 / 0.05 asked at the start;
#      S-Z 3 points): S-T's DISABLE waits, the negative side against the positive; a PI SPEM 5 x 5.
# Each scan also adds its record to ~/.antares_supervision/scan_timing.jsonl (acquisition/scan_timing.py). NeXus
# files in test_data/scan_timing/. Refused when the access switch is READ or a scan runs.
# Report: reports/scan_timing_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
NEXUS="${ANTARES_NEXUS_DIR:-$REPO/test_data/scan_timing}"
mkdir -p "$REPORTS" "$NEXUS"
REPORT="$REPORTS/scan_timing_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
which="motors"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    which="$(zenity --list --radiolist --title="ANTARES scan timing test (MOVES THE SAMPLE STAGE)" --width=700 \
        --height=360 --text="This test runs real scans to measure their time, WITHOUT BEAM (15-40 minutes).
It MOVES S-T in 1 mm windows at -4, -2, +2, +4 mm (rough SPEMs), S-Z by +-0.05 mm and PI X / PI Y by +-2 um,
then puts them back. The sample must be in a safe place (not close to the zone plate / capillary).
No scan may run meanwhile.

What to measure:" --column="" --column="Part" --column="" \
        TRUE motors "motors only: rough SPEMs (S-T -4 .. +4) and PI SPEM (simulated analyser; real analyser NOT used)" \
        FALSE all "the analyser (Fixed, Swept) and rough SPEMs (S-T -4 .. +4)" \
        FALSE analyser "the analyser only (nothing moves but DeflX)" 2>/dev/null)"
    [ -z "$which" ] && exit 0                                 # Cancel: nothing sent
    if [ "$which" = motors ] || [ "$which" = all ]; then
        step="$(zenity --list --radiolist --title="ANTARES scan timing test: the S-T step" --width=520 --height=260 \
            --text="The rough SPEMs: 1 mm S-T windows at -4, -2, +2, +4, two each, with the step:" --column="" --column="S-T step (mm)" \
            --column="" TRUE 0.2 "6 lines each" FALSE 0.1 "11 lines each" FALSE 0.05 "21 lines each (long)" \
            2>/dev/null)"
        [ -z "$step" ] && exit 0
    fi
fi
step="${step:-${ANTARES_ST_STEP:-0.2}}"
extra="--st-step $step"
[ "$which" = motors ] && extra="--motors-only --st-step $step"
[ "$which" = analyser ] && extra="--skip-motors"
access=write                                                  # the access switch, as run.sh
[ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ] && access=read
{
    echo "=== Scan timing test (no beam; MOVES S-T in -5 .. +5, S-Z, PI X / PI Y a little, then back)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "parts: $which, S-T step: $step, access switch: $access, NeXus files: $NEXUS"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv \
            ANTARES_ACCESS="$access" ANTARES_NEXUS_DIR="$NEXUS" \
            timeout 2400 "$PY" -u "$REPO/tools/scan_timing_check.py" $extra "$@" 2>&1)
        echo "exit code: $?"
    fi
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES scan timing test: scans running (15-40 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES scan timing test" --width=640 \
        --text="Optional: anything seen (a motor in DISABLE / OFF, the analyser, errors)? Empty = nothing." 2>/dev/null)"
fi
{
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee -a "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES scan timing test" --width=560 \
        --text="Done. $(grep -E '^RESULT rough SPEM|^RESULT Swept fit' "$REPORT" | head -2 | cut -c1-200)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
