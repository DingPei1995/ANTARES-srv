#!/bin/bash -l
# Server test of the data sync (tests/scan_tests/Test_Data_sync.sh), after the scan tests: where the data storage
# writes (RecordingManager, read only), the folders under /nfs/srv5 (spool) and /nfs/ruche-antares, the sync of the
# NeXus files of test_data/ to <spool project>/python_control (checksums), and whether they reach Ruche.
# Report: reports/data_sync_<server>_<time>.txt (ANTARES_REPORTS: elsewhere). Nothing is sent to Tango.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/data_sync_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Data sync test"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un) ($(id -Gn))"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "mounts:"; mount 2>/dev/null | grep -E "srv5|ruche" | sed 's/^/  /' || true
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 900 "$PY" "$REPO/tools/data_sync_test.py" 2>&1)
        echo "exit code: $?"
    fi
} 2>&1 | tee "$REPORT"
seen=""
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES data sync test" --width=620 \
        --text="Anything to add? (e.g. the files seen in the folders; empty = nothing)" 2>/dev/null)"
fi
{ echo; echo "=== What was seen (owner)"; echo "${seen:-(nothing typed)}"; echo "Report: $REPORT"; } >> "$REPORT"
text="Data sync test finished. Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES data sync test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
