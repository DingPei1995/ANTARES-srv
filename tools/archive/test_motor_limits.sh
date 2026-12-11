#!/bin/bash -l
# Server test (2026-12-11): the limits of the motors as Tango knows them - READ ONLY (nothing written, no command).
# Done (srv12 2026-12-11 12:13, reports/motor_limits_srv12_2026-12-11_121303.txt; archived); can be run again by hand.
# tools/motor_limits_read.py reads, for every axis of config/acquisition.json, the attribute configuration of its
# position (min / max), the position now, the attributes and properties about limits (software limits, limit
# switches), and proposes the defaults of the staff card "Motor limits" (config/motor_limits.json).
# Report: reports/motor_limits_<server>_<time>.txt (upload it). About 1 minute.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/motor_limits_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Motor limits in Tango - READ ONLY"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 300 "$PY" -u "$REPO/tools/archive/motor_limits_read.py" "$@" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES test: motor limits in Tango (read only, about 1 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: motor limits" --width=560 \
        --text="Done (read only). Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
