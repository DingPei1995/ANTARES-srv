#!/bin/bash -l
# Server test (2026-12-16): the HEASON anticollision of the main chamber and the limits of its 11 motors - READ ONLY.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/heason_check.py reads pbr.antares/ca/heason-anticollision-ctrl_dataviewer (on / off, and per axis the position
# and the soft limits the PowerPMAC controller applies), the 11 motors (SN SRz SRn ST SZ, OSA OS OX OZ, ZP ZS ZX ZZ:
# position, software limits, attribute range) and Python Control's motor limits, side by side. Nothing is written and
# the anticollision is NOT switched on or off. Report: reports/heason_<server>_<time>.txt (upload it). About 10 s.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/heason_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== HEASON anticollision and motor limits (read only)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 120 "$PY" -u "$HERE/heason_check.py" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: HEASON anticollision" --width=560 \
        --text="Done (read only). $(grep -E '^heason:' "$REPORT" | head -1)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
