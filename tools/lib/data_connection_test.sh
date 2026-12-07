#!/bin/bash -l
# Server test of the data connection (tests/scan_tests/Test_Data_connection.sh), after the scan tests: the
# connection of Data acquisition, what is on Ruche and what is still on srv5 (staging, file list, fetched copies of
# the ARPES viewers), the scan lock. READ ONLY: nothing is written, moved or deleted; nothing is sent to Tango.
# Report: reports/data_connection_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/data_connection_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Data connection test (read only)"
    date; hostname; echo "user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 ANTARES_NEXUS_FALLBACK="${ANTARES_NEXUS_FALLBACK:-$REPO/test_data}" \
            timeout 600 "$PY" "$REPO/tools/lib/data_connection_test.py" 2>&1)
        echo "exit code: $?"
    fi
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
text="Data connection test finished (read only). Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES data connection test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
