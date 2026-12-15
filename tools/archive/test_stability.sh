#!/bin/bash -l
# Server test (2026-12-15): stability check - READ ONLY (nothing written, no command).
# Done (srv12 2026-12-15 15:40, reports/stability_srv12_2026-12-15_154036.txt; archived); can be run again by hand.
# tools/archive/stability_check.py collects what the
# servers alone can tell: what Python Control ever sent to the PREVAC stage (operations logs of the last week), the
# device servers / Tango polling of the PREVAC axes, the analyser and two motors, their reading time with one and with
# five readers (a MOVING device is skipped), the analyser image read time (only when STANDBY), and the mount options
# of the network disks (hard / soft) with where a rescue file would go. Best run with COOX open and idle.
# Report: reports/stability_<server>_<time>.txt (upload it). About 1 minute.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/stability_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Stability check - READ ONLY"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 300 "$PY" -u "$REPO/tools/archive/stability_check.py" "$@" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES test: stability check (read only, about 1 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: stability check" --width=560 \
        --text="Done (read only). Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
