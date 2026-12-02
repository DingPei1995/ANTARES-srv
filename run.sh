#!/bin/bash -l
# Start one ANTARES program on a beamline server (srv12, srv11) with the conda environment "antares".
#
#     ./run.sh control  [options of Python Control's main.py]      e.g. --tango --read-only, --module vacuum
#     ./run.sh viewer                                              Python Control's Data viewer
#     ./run.sh assistant [options of the Beamtime Assistant]       e.g. --tango --motors tango
#     ./run.sh arpes                                               ARPES viewer
#
# Every launcher of launchers/ calls this script. It is a login shell (bash -l), so TANGO_HOST and the rest of
# the login profile are set even for a double-click. Then:
#   * PYTHONPATH and LD_LIBRARY_PATH of the profile are cleared: they point to the Python 3.6 packages of
#     /usr/Local/pyroot, which break the environment's numpy; PYTHONPATH becomes site/ (sitecustomize.py:
#     what the servers need on top of the programs, see there);
#   * the window scale: ~/.antares_ui_scale (e.g. 1.5), or ANTARES_UI_SCALE, gives QT_SCALE_FACTOR;
#   * the program is detached from the terminal (closing it leaves the program running); its messages go to
#     logs/launcher_errors.log; ANTARES_FOREGROUND=1 keeps it in the terminal (debugging).
# Python: $ANTARES_PYTHON if set, else ~/miniforge3/envs/antares/bin/python (made by install.sh).

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
LOGS="$HERE/logs"

if [ -z "$ANTARES_FOREGROUND" ] && [ -z "$ANTARES_DETACHED" ]; then
    export ANTARES_DETACHED=1
    mkdir -p "$LOGS"
    if command -v setsid >/dev/null 2>&1; then
        setsid "$HERE/run.sh" "$@" </dev/null >>"$LOGS/launcher_errors.log" 2>&1 &
    else
        nohup "$HERE/run.sh" "$@" </dev/null >>"$LOGS/launcher_errors.log" 2>&1 &
    fi
    exit 0
fi

PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
export ANTARES_SITE=srv                 # Python Control's site switch (programs/python_control/config/site.py)
unset PYTHONHOME PYTHONSTARTUP LD_PRELOAD QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
export PYTHONPATH="$HERE/site"
unset LD_LIBRARY_PATH
export PYTHONNOUSERSITE=1
# the access switch (launchers/Access_switch.sh): "read" in ~/.antares_access = read only; write otherwise (no file:
# write, the default since 2026-11-30) (site/sitecustomize.py)
if [ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = read ]; then
    export ANTARES_ACCESS=read
else
    export ANTARES_ACCESS=write
fi

scale="${ANTARES_UI_SCALE:-$(head -c 20 "$HOME/.antares_ui_scale" 2>/dev/null | tr -d '[:space:]')}"
if [[ "$scale" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
    export QT_SCALE_FACTOR="$scale"
fi

program="$1"
shift
case "$program" in
    control)   cd "$HERE/programs/python_control" && set -- main.py "$@" ;;
    viewer)    cd "$HERE/programs/python_control" && set -- Data_Viewer.pyw "$@" ;;
    assistant) cd "$HERE/programs/beamtime_assistant" && export PYTHONPATH="$PYTHONPATH:$PWD/src" \
                   && set -- -m beamtime_assistant "$@" ;;
    arpes)     cd "$HERE/programs/beamtime_assistant" && export PYTHONPATH="$PYTHONPATH:$PWD/src" \
                   && set -- -m beamtime_assistant.viewer_app "$@" ;;
    *) echo "usage: run.sh control|viewer|assistant|arpes [options]" >&2; exit 2 ;;
esac

mkdir -p "$LOGS"
if [ ! -x "$PY" ]; then
    text="The Python of the ANTARES programs is missing: $PY
Run $HERE/install.sh once (it makes the conda environment 'antares')."
else
    echo "$(date '+%F %T') $program: $PY $*" >>"$LOGS/launcher_errors.log"
    "$PY" "$@" 2>>"$LOGS/launcher_errors.log"
    code=$?
    [ $code -eq 0 ] || [ $code -eq 130 ] && exit $code
    text="ANTARES ($program) stopped with an error (exit code $code).
Details: $LOGS/launcher_errors.log and the logs/ folder of the program."
fi
echo "$text" >&2
if command -v zenity >/dev/null 2>&1; then
    zenity --error --title="ANTARES" --text="$text" 2>/dev/null
elif command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
exit 1
