#!/bin/bash -l
# Server test (tests/scan_tests/Test_Resources.sh): where the data work is done and what it costs srv11 (memory,
# CPU, disk), the hosts of the data devices, the writing speed to srv5 (NFS), whether srv5 can run programs (ssh).
# MEASURES ONLY: the programs are not changed, nothing is sent to Tango; a test file of ANTARES_RESOURCE_MB MB
# (default 50) is written and removed in /tmp and in the srv5 data folder. Report: reports/resources_<server>_<time>.txt
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/resources_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Resources test"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 900 "$PY" "$REPO/tools/lib/resource_test.py" 2>&1)
        echo "exit code: $?"
    fi
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
text="Resources test finished (measures only). Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES resources test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
