#!/bin/bash -l
# Server test (2026-11-30): the Trend launcher (launchers/apps/Trend.sh, desktop icon "Trend") must now open the
# ATK Trend (Python Control's runtime/atk_trend.py: TangoRoot's bin/linux/atktrend), not the Python window.
# Read only: the Trend only reads. Report: reports/trend_launcher_<server>_<time>.txt (ANTARES_REPORTS: elsewhere).
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/trend_launcher_$(hostname -s)_$(date +%F_%H%M%S).txt"
exec > >(tee "$REPORT") 2>&1
PC="$REPO/programs/python_control"
section() { echo; echo "=== $1"; }

section "Server"
date; hostname; echo "TANGO_HOST=$TANGO_HOST  DISPLAY=$DISPLAY  TANGO_ROOT=$TANGO_ROOT"
git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
grep '^| `programs' "$REPO/UPSTREAM.md" 2>/dev/null
echo "trend_tool in Python Control's settings: $(grep -o '"trend_tool": *"[a-z]*"' "$PC/config/settings.json")"

section "Starting the Trend launcher (as its desktop icon), waiting 25 s"
before=$(date +%s)
if [ -z "$DISPLAY" ]; then
    echo "DISPLAY is not set: nothing started (run from the X session of the PC)"
else
    ANTARES_FOREGROUND=1 timeout 60 "$REPO/launchers/apps/Trend.sh" >"$REPORTS/.trend_launcher.out" 2>&1 &
    sleep 25
    echo "--- the launcher's output"
    sed 's/^/    | /' "$REPORTS/.trend_launcher.out" | tail -20
    rm -f "$REPORTS/.trend_launcher.out"
    echo "--- Java processes of the ATK Trend now:"
    ps -eo pid,etimes,args 2>/dev/null | grep -i 'tangoatk.widget.attribute.Trend' | grep -v grep | cut -c1-160
fi

section "What Python Control wrote"
echo "--- programs/python_control/logs/atk_trend.out (the ATK Trend's own output)"
sed 's/^/    | /' "$PC/logs/atk_trend.out" 2>/dev/null | tail -15
echo "--- programs/python_control/logs/app_trend.log (last lines)"
tail -15 "$PC/logs/app_trend.log" 2>/dev/null | sed 's/^/    | /'
echo "--- operation_logs/ (ATK TREND lines of today)"
grep -h "ATK TREND" "$REPO"/operation_logs/operations_$(date +%F).log 2>/dev/null | tail -5 | sed 's/^/    | /'

section "Your answer"
question="Did the desktop icon 'Trend' (started by this test) open the ATK window 'Trends'
(the Tango tool: tree of attributes on the left, toolbar), NOT the blue ANTARES trend window?

You can add an attribute in it (right click / Add new attribute) to check it reads.
Leave it open while answering."
answer=2
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --question --title="ANTARES server test" --width=520 --text="$question" --ok-label=Yes --cancel-label=No 2>/dev/null
    answer=$?
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center -buttons "Yes:0,No:1" "$question" 2>/dev/null
    answer=$?
fi
case $answer in
    0) echo "ANSWER: YES, the Trend icon opens the ATK Trends window" ;;
    1) echo "ANSWER: NO"
       if command -v zenity >/dev/null 2>&1; then
           echo "what was seen: $(zenity --entry --title="ANTARES server test" --width=480 \
                --text="What opened? (the ANTARES trend window, an error box, nothing ...)" 2>/dev/null)"
       fi ;;
    *) echo "ANSWER: not asked (no DISPLAY / no zenity): please say it with the report" ;;
esac

section "Done"
echo "Report: $REPORT"
text="Test finished. Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES server test" --width=520 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
