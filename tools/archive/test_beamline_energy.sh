#!/bin/bash -l
# Server test (2026-12-03): the beamline energy configuration HU60 / HU256 - READ ONLY (tools/archive/beamline_energy_check.py).
# Python Control switches i12-m-c00/ex/beamlineenergy with ChangeConfiguration(<DevShort>) when the undulator in use is
# selected; this test reads which number is which (command descriptions, device and class properties), the state of
# the device and of both undulators, and what Python Control would send. Nothing is sent to the beamline.
# Double-click: the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it; or this file alone.
# Report: reports/beamline_energy_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/beamline_energy_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
seen=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    seen="$(zenity --entry --title="ANTARES beamline energy test" --width=640 \
        --text="Optional: what does COOX (energy bar 'Beamline / Mono') show now as the configuration, and which
undulator does the control room say is in use? If you know the numbers COOX sends with ChangeConfiguration for
HU60 and HU256, write them too. Empty = skip." 2>/dev/null)"
fi
{
    echo "=== Beamline energy configuration test (read only)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen \
            timeout 300 "$PY" "$REPO/tools/archive/beamline_energy_check.py" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES beamline energy test" --width=520 \
        --text="Done (read only). Upload the report to GitHub (ANTARES-srv, folder reports/):

$(basename "$REPORT")" 2>/dev/null
fi
