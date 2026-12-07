#!/bin/bash -l
# Server test (2026-12-07): the beam is DOWN now - read the instrument; the report proposes the beam-loss settings.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# READ ONLY on the beamline (nothing is sent): tools/archive/beam_down_check.py reads the front end (tdl-i12-m/vi/tdl.1:
# state, status, ring current), the machine status, VS.10 and the piezo stage, decides what the beam watch of
# "Restart the scan after a beam loss" must know, and prints it as a PROPOSED change (nothing written on the server).
# Upload the report: the change then goes into config/acquisition.json on main. Report: reports/beam_down_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/beam_down_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
seen="" answer=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    if zenity --question --title="ANTARES beam down test" --width=560 \
        --text="Is the beam DOWN now (beam loss or machine shutdown, no stored beam)?

Only used if the ring current cannot be read. Nothing is sent to the beamline." 2>/dev/null; then
        answer="yes"
    else
        answer="no"
    fi
    seen="$(zenity --entry --title="ANTARES beam down test" --width=640 \
        --text="Optional: what do COOX / the front-end ATK panel show now (front end state and colour, ring current),
and what did the control room say (beam loss, shutdown, until when)? Empty = skip." 2>/dev/null)"
fi
{
    echo "=== Beam down test (read only; nothing written on the server)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "beam down by the user: ${answer:-(not asked)}"
    echo "seen by the user: ${seen:-(nothing written)}"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 QT_QPA_PLATFORM=offscreen ANTARES_SITE=srv \
            timeout 300 "$PY" "$REPO/tools/archive/beam_down_check.py" --beam-down "$answer" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES beam down test" --width=560 \
        --text="Done. $(grep -E '^beam down:' "$REPORT" | head -1)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
