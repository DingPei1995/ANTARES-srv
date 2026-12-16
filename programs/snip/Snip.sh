#!/bin/bash -l
# ANTARES Snip: double-click (or the desktop icon made by Install_Snip.sh). A standalone screenshot tool: nothing
# here is shared with the other ANTARES programs. Python: $SNIP_PYTHON, else the first of the list below that has
# PyQt5. The login profile's PYTHONPATH / LD_LIBRARY_PATH (Python 3.6 packages of /usr/Local/pyroot) are cleared.
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
unset PYTHONPATH PYTHONHOME LD_LIBRARY_PATH LD_PRELOAD QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
export PYTHONNOUSERSITE=1
for py in "$SNIP_PYTHON" "$HOME/miniforge3/envs/antares/bin/python" /usr/bin/python3; do
    if [ -n "$py" ] && [ -x "$py" ] && "$py" -c "import PyQt5.QtWidgets" 2>/dev/null; then
        if [ -n "$SNIP_FOREGROUND" ]; then
            exec "$py" "$HERE/antares_snip.py" "$@"
        fi
        setsid "$py" "$HERE/antares_snip.py" "$@" </dev/null >>"$HERE/snip.log" 2>&1 &
        exit 0
    fi
done
text="ANTARES Snip: no Python with PyQt5 found (set SNIP_PYTHON to one)."
echo "$text" >&2
command -v zenity >/dev/null 2>&1 && zenity --error --title="ANTARES Snip" --text="$text" 2>/dev/null
exit 1
