#!/bin/bash -l
# Start a Python program of this folder on a beamline server (srv12, srv11).
#
#     ./run_python.sh ANTARES.pyw [options]
#
# Every .sh launcher of this folder (double-click in the file manager, or from a terminal) calls
# this script. It is a login shell (bash -l), so TANGO_HOST and the rest of the login profile are
# set even when the launcher is started by a double-click.
#
# Python: $ANTARES_PYTHON if set, else the PyTango Python of the beamline servers
# (/usr/Local/pyroot/PyTango3Root/bin/python3.6: PyTango, numpy, scipy, matplotlib, tkinter),
# else python3. The pyroot folders that hold numpy / scipy / matplotlib / h5py are added to
# PYTHONPATH (and their libraries to LD_LIBRARY_PATH) when the profile did not add them.
# Messages of a program that cannot start go to logs/launcher_errors.log, and a box says so.

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYROOT=/usr/Local/pyroot

if [ -n "$ANTARES_PYTHON" ]; then
    PY="$ANTARES_PYTHON"
elif [ -x "$PYROOT/PyTango3Root/bin/python3.6" ]; then
    PY="$PYROOT/PyTango3Root/bin/python3.6"
else
    PY=python3
fi

for root in PyNeXus3Root PyScientific3Root; do
    sp="$PYROOT/$root/lib/python3.6/site-packages"
    if [ -d "$sp" ] && [[ ":$PYTHONPATH:" != *":$sp:"* ]]; then
        PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$sp"
    fi
done
for root in PyNeXus3Root PyCommand3Root PyTango3Root; do
    lib="$PYROOT/$root/lib"
    if [ -d "$lib" ] && [[ ":$LD_LIBRARY_PATH:" != *":$lib:"* ]]; then
        LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}$lib"
    fi
done
export PYTHONPATH LD_LIBRARY_PATH

script="$1"
shift
cd "$HERE" || exit 1
mkdir -p logs
"$PY" "$script" "$@" 2>>logs/launcher_errors.log
code=$?
if [ $code -ne 0 ] && [ $code -ne 130 ]; then
    text="$(basename "$script") stopped with an error (exit code $code).
Python: $PY
Details: $HERE/logs/launcher_errors.log and logs/"
    echo "$text" >&2
    if command -v zenity >/dev/null 2>&1; then
        zenity --error --title="ANTARES" --text="$text" 2>/dev/null
    elif command -v xmessage >/dev/null 2>&1; then
        xmessage -center "$text" 2>/dev/null
    fi
fi
exit $code
