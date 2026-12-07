#!/bin/bash -l
# Server test (2026-12-02): the one-key positions and the one-key homing of Python Control - READ ONLY
# (tools/archive/one_key_check.py): states and positions of every axis, the commands each homing step needs, the SN velocity
# the sample homing checks, and every plan as its confirmation box shows it. Nothing is sent to the beamline.
# Report: reports/one_key_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/one_key_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Server"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 600 "$PY" "$REPO/tools/archive/one_key_check.py" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
