#!/bin/bash -l
# Server test (2026-11-30): the new scans of Data acquisition on the real positions - READ ONLY, dry runs only
# (tools/archive/check_new_scans.py): Motor scan on S-Rn / S-Rz (the S-T / S-N / S-Z computed to keep the sample point, the
# anti-collision check), Motor scan 1D / 2D (the size check), SigRay vs MCP, and a read-only look at the MCP camera.
# Report: reports/new_scans_<server>_<time>.txt (ANTARES_REPORTS: elsewhere). Nothing is sent to the beamline.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/new_scans_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"

optic="${ANTARES_OPTIC:-}"
if [ -z "$optic" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    optic="$(zenity --list --radiolist --title="ANTARES server test" --width=460 --height=220 \
        --text="Which focusing optic is mounted now? (used for the anti-collision model)" \
        --column="" --column="Optic" TRUE ZP FALSE Capillary 2>/dev/null)"
fi

{
    echo "=== Server"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  DISPLAY=$DISPLAY"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    grep '^| `programs' "$REPO/UPSTREAM.md" 2>/dev/null
    echo "optic chosen: ${optic:-(not asked: config default)}"
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_OPTIC="$optic" \
            timeout 900 "$PY" "$REPO/tools/archive/check_new_scans.py" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"

[ -n "$ANTARES_NO_FINAL_BOX" ] && exit 0
text="Test finished (read only, dry runs). Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES server test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
