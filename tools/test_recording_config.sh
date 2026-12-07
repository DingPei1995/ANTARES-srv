#!/bin/bash -l
# Server test (2026-12-07): the recording configurations of COOX's RecordingManager and the whole Tango database -
# READ ONLY (nothing written, no command that changes anything). Double-click this file, or the desktop icon "ANTARES
# server test" (tools/lib/server_test.sh) runs it. tools/lib/recording_config_test.py reads the RecordingManager
# (storage/management/recordingmanager.1) in full: properties, attributes, commands, the answers of its read-only
# commands (its recording configurations and schemas), the other storage/* devices, the files they name, every
# domain of the database, and makes the Tango library of the WHOLE database (as Jive) for the window Data format.
# Output: reports/recording_config_<server>_<time>.txt (the report) and reports/tango_lib_all_<server>_<time>.json.gz
# (the library): upload BOTH. About 5 to 25 minutes.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
STAMP="$(hostname -s)_$(date +%F_%H%M%S)"
REPORT="$REPORTS/recording_config_$STAMP.txt"
LIB="$REPORTS/tango_lib_all_$STAMP.json.gz"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Recording configurations (RecordingManager) and the whole Tango database - READ ONLY"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 1800 "$PY" -u "$REPO/tools/lib/recording_config_test.py" --out "$LIB" "$@" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
    echo "Library: $LIB"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=760 \
        --title="ANTARES test: RecordingManager and the Tango database (read only, 5 to 25 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: RecordingManager" --width=560 \
        --text="Done (read only). Upload BOTH files to GitHub (ANTARES-srv, folder reports/):

$(basename "$REPORT")
$(basename "$LIB")" 2>/dev/null
fi
