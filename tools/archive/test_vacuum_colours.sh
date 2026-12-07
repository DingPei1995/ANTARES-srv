#!/bin/bash -l
# Server test (2026-11-30): how COOX colours the vacuum readings (green normal / orange abnormal) - READ ONLY
# (tools/archive/check_vacuum_colours.py): for every gauge and ion pump, the reading and its Tango quality, the alarm limits of
# the attribute configuration, the device's own thresholds (alarmPressure ...) and database properties.
# Report: reports/vacuum_colours_<server>_<time>.txt (ANTARES_REPORTS: elsewhere). Nothing is sent to the beamline.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/vacuum_colours_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"

orange="${ANTARES_ORANGE:-}"
if [ -z "$orange" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    orange="$(zenity --entry --title="ANTARES server test: vacuum colours" --width=560 \
        --text="On the COOX vacuum screen NOW, which pressure readings are ORANGE?
(their names, e.g. PI.2 C04, JPEN.1 CX1 - or 'none'; leave empty if COOX is not open)" 2>/dev/null)"
fi

{
    echo "=== Server"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "orange on the COOX vacuum screen now (the user): ${orange:-(not given)}"
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 600 "$PY" "$REPO/tools/archive/check_vacuum_colours.py" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
