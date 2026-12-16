#!/bin/bash -l
# Server test (2026-12-16): the servers of the beamline and the tools on them, with a backup - READ ONLY.
# Done (srv12 2026-12-16 12:59, reports/servers_srv12_2026-12-16_125920.txt; archived); run it again for a new backup.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/lib/server_survey.py: every host of the Tango database (srv2, srv4 ... srv10, crates, PCs): its device servers and
# classes, its Starter (running / stopped servers, as Astor), ping, ssh port; over ssh only where no password is
# needed (no prompt is ever shown): system, load, disk, tools. This server: tools, Python environments (PyTango,
# PANIC, taurus ... versions), TangoRoot jars. Nothing is written to any device or to the Tango database.
# Backup (to use later, e.g. to put an alarm back after an edit): the full survey and the whole PANIC alarm
# configuration in ~/.antares_backups/ (private, never in the repository). Report: reports/servers_<server>_<time>.txt
# and a masked reports/server_survey_<server>_<time>.json.gz (upload both). About 1-3 min.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/servers_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== Servers and tools (read only), with a backup"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 600 "$PY" -u "$REPO/tools/lib/server_survey.py" --reports "$REPORTS" "$@" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES test: servers and tools (read only, 1-3 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: servers and tools" --width=600 \
        --text="Done (read only). $(grep -E '^survey:' "$REPORT" | head -1)
Backup kept in ~/.antares_backups/ (private).

Upload to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")
and the server_survey_*.json.gz of the same time." 2>/dev/null
fi
