#!/bin/bash -l
# Server test (tests/scan_tests/Test_srv5_environment.sh): can a program of ours run on srv5? The SOLEIL data
# recorder there (host, kind of server, its Starter, every server of that host: Tango database), the network, and
# srv5 through ssh with a key (system, memory, disks, Python / Java / Tango / h5py, the recorder's process, rights).
# READ ONLY: nothing is installed, started or changed on srv5; no password is asked.
# Report: reports/srv5_environment_<server>_<time>.txt
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/srv5_environment_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
{
    echo "=== srv5 environment test (from $(hostname))"
    date; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 600 "$PY" "$REPO/tools/lib/srv5_env_test.py" 2>&1
        echo "exit code: $?"
    fi
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
text="srv5 environment test finished (read only). Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES srv5 environment test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
