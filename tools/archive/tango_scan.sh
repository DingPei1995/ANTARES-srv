#!/bin/bash -l
# Server test (2026-12-07): the Tango library - READ ONLY. Every device of the beamline (i12-*), its front end
# (tdl-i12-*) and the machine status (ans/ca/*) as Jive and Astor show them: class, server, properties, attributes
# (type, unit, limits, value now), commands (argument types, descriptions), servers and Starters. Nothing is written.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# Output: reports/tango_lib_<server>_<time>.json.gz (the library: upload it too) and reports/tango_lib_<...>.txt (the
# report: summary + Python Control's configs checked against the library). Offline: python tools/lib/tango_lib.py.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
BASE="$REPORTS/tango_lib_$(hostname -s)_$(date +%F_%H%M%S)"
REPORT="$BASE.txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Tango library scan (read only; Jive / Astor view of the beamline)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 1800 "$PY" "$REPO/tools/lib/tango_scan.py" --out "$BASE.json.gz" "$@" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
    echo "Library: $BASE.json.gz"
} 2>&1 | tee "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES Tango library" --width=560 \
        --text="Done (read only). Upload BOTH files to GitHub (ANTARES-srv, folder reports/):

$(basename "$REPORT")
$(basename "$BASE.json.gz")" 2>/dev/null
fi
