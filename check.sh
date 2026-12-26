#!/bin/bash
# Read-only check of the ANTARES programs on this server, after ./install.sh. Writes
# check_report_<host>_<date>.txt in the current folder: send it.
#
#     ./check.sh              everything (about 3 minutes)
#     ./check.sh --quick      without Python Control's read-only test of every device
#
# Nothing is sent to the beamline: every program is started with read-only forced, and in an invisible window
# (Qt "offscreen"), for 25 s, then stopped; Python Control's tools/readonly_test.py reads the devices with its
# read-only switch forced on. No file of the repository changes, apart from the programs' own logs/.

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
REPORT="$PWD/check_report_$(hostname -s)_$(date +%Y%m%d_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
QUICK=0
[ "$1" = "--quick" ] && QUICK=1
exec > >(tee "$REPORT") 2>&1

section() { echo; echo "=================== $*"; }
clean() {   # the environment as run.sh gives it to the programs
    env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD -u QT_PLUGIN_PATH ANTARES_SITE=srv \
        PYTHONPATH="$REPO/site$1" PYTHONNOUSERSITE=1 "${@:2}"
}

section "Server"
date; hostname; echo "repository: $REPO ($(git -C "$REPO" log -1 --format='%h %ad %s' --date=short 2>/dev/null \
    || echo "not a git clone: downloaded as a zip?"))"
echo "TANGO_HOST=$TANGO_HOST DISPLAY=$DISPLAY"
echo "access switch (~/.antares_access): $(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]' || true)" \
     "(missing or 'write' = write, 'read' = read only; check.sh itself always reads only)"
git -C "$REPO" status --short 2>/dev/null | head -20
cat "$REPO/UPSTREAM.md" 2>/dev/null | grep '^| `programs'

section "Python of the programs: $PY"
if [ ! -x "$PY" ]; then
    echo "MISSING: run ./install.sh first."
    exit 1
fi
clean "" "$PY" - <<'PY'
import sys
print("python", sys.version.split()[0])
for name in ("numpy", "scipy", "matplotlib", "h5py", "PIL", "pyqtgraph", "tango", "psutil", "yaml"):
    try:
        m = __import__(name)
        print("  %-10s %s" % (name, getattr(m, "__version__", "")))
    except Exception as exc:
        print("  %-10s MISSING: %s" % (name, exc))
from PyQt5 import QtCore
print("  %-10s %s (Qt %s)" % ("PyQt5", QtCore.PYQT_VERSION_STR, QtCore.QT_VERSION_STR))
print("sitecustomize loaded:", "sitecustomize" in sys.modules)
PY

section "Linux start of the Tango Java tools (site/sitecustomize.py; nothing is started)"
(cd "$REPO/programs/python_control" && clean "" "$PY" - <<'PY'
from runtime import atk, tango_tools
print("TangoRoot candidates:", atk.DEFAULT_ROOTS)
try:
    root = atk.find_tango_root({})
    print("TangoRoot:", root)
    print("ATKPanel read only:", atk.command_line("i12-m-cx1/ex/mbs", root, True))
    for tool in ("jive", "astor"):
        print("%s read only:" % tool, tango_tools.command_line(tool, root, True))
except atk.AtkError as exc:
    print("NOT FOUND:", exc)
from config import settings
import os
for access, argv in (("read", ["--tango"]), ("write", ["--tango"]), ("write", ["--tango", "--read-only"])):
    os.environ["ANTARES_ACCESS"] = access
    s = settings.load(argv)
    print("access switch %-5s %-22s backend %s, read_only %s, unlock in window %s" % (
        access, " ".join(argv), s["backend"], s["read_only"], s["allow_unlock_in_ui"]))
PY
)
(cd "$REPO/programs/beamtime_assistant" && clean ":$PWD/src" "$PY" - <<'PY'
import os
from beamtime_assistant import settings
for access in ("read", "write"):
    os.environ["ANTARES_ACCESS"] = access
    t = settings.load(None, {"backend": "tango"})["tango"]
    print("access switch %-5s Beamtime Assistant --tango: read_only %s, allow_unlock %s, agent control %s" % (
        access, t["read_only"], t["allow_unlock"], t["agent_control_enabled"]))
PY
)

section "Each program, started read only in an invisible window for 25 s"
PC="$REPO/programs/python_control"
BA="$REPO/programs/beamtime_assistant"
start() {   # title, folder, extra PYTHONPATH, command...
    local title="$1" dir="$2" extra="$3"
    shift 3
    local log snap
    log="$(mktemp)"
    snap="$(mktemp)"
    find "$PC/logs" "$BA/logs" -name '*.log' -printf '%p %s\n' 2>/dev/null >"$snap"
    (cd "$dir" && QT_QPA_PLATFORM=offscreen timeout 25 env -u ANTARES_ACCESS -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
        ANTARES_SITE=srv PYTHONPATH="$REPO/site$extra" PYTHONNOUSERSITE=1 "$@" >"$log" 2>&1)
    local code=$?
    local news
    news="$(find "$PC/logs" "$BA/logs" -name '*.log' -printf '%p %s\n' 2>/dev/null | while read -r f size; do
        old=$(awk -v f="$f" '$1 == f {print $2}' "$snap"); tail -c +$(( ${old:-0} + 1 )) "$f"; done \
        | grep -E -A3 'Traceback|Error|ERROR|error:' | head -12)"
    [ $code -eq 124 ] && [ -n "$news" ] && code=125
    case $code in
        124) echo "OK       $title (still running after 25 s, stopped)" ;;
        125) echo "ERRORS   $title (still running after 25 s, but its logs report errors)"
             echo "$news" | sed 's/^/         | /' ;;
        0)   echo "ENDED    $title (exit 0 within 25 s: already open on this display, or nothing to show)" ;;
        *)   echo "FAILED   $title (exit code $code)" ;;
    esac
    grep -v -E 'propagateSizeHints|XDG_RUNTIME_DIR|This plugin does not support' "$log" | tail -15 | sed 's/^/         | /'
    rm -f "$log" "$snap"
}
start "Python Control main panel" "$PC" "" "$PY" main.py --tango --read-only
start "Data acquisition" "$PC" "" "$PY" main.py --module acquisition --tango --read-only
start "Main Chamber Positions" "$PC" "" "$PY" main.py --module chamber --tango --read-only
start "Data viewer" "$PC" "" "$PY" Data_Viewer.pyw
start "Beamtime Assistant" "$BA" ":$BA/src" "$PY" -m beamtime_assistant --tango --motors tango
start "ARPES viewer" "$BA" ":$BA/src" "$PY" -m beamtime_assistant.viewer_app

if [ $QUICK -eq 0 ]; then
    section "Python Control's read-only test of every device (tools/readonly_test.py)"
    # imported as tools.readonly_test (not run as a script, whose module is __main__), so that
    # site/sitecustomize.py adds the WARNING_CATEGORIES it lacks upstream
    (cd "$PC" && clean "" timeout 600 "$PY" -c 'import sys, tools.readonly_test as t; sys.exit(t.main())' 2>&1 \
        | tail -40)
    for f in "$PC"/logs/tango_test/error_log_latest.log; do
        [ -f "$f" ] && { echo "--- ${f#$REPO/} (first 60 lines)"; head -60 "$f"; }
    done
fi

section "Hardware write errors (error_logs/, the last 3 days)"
found=0
for f in $(ls -1 "$REPO"/error_logs/write_errors_*.log 2>/dev/null | tail -3); do
    found=1
    echo "--- ${f#$REPO/}: $(grep -c -E '^[0-9-]+ [0-9:.]+ FAILED' "$f") failed, $(grep -c -E '^[0-9-]+ [0-9:.]+ REFUSED' "$f") refused (last 40 lines)"
    tail -40 "$f"
done
[ $found -eq 0 ] && echo "none"

section "Hardware operations (operation_logs/, one file per day, a week kept)"
ls -1 "$REPO"/operation_logs/operations_*.log 2>/dev/null | while read -r f; do
    echo "${f#$REPO/}: $(wc -l <"$f") lines"
done
last="$(ls -1 "$REPO"/operation_logs/operations_*.log 2>/dev/null | tail -1)"
[ -n "$last" ] && { echo "--- ${last#$REPO/} (last 20 lines)"; tail -20 "$last"; } || echo "none"

section "Done"
echo "Report: $REPORT"
