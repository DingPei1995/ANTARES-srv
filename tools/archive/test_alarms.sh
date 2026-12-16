#!/bin/bash -l
# Server test (2026-12-16): the beamline's alarm system (PANIC / PyAlarm on srv10) and ONE test email to %DING.
# Done (srv12 2026-12-16 13:14, reports/alarms_srv12_2026-12-16_131409.txt: A arrived, B 'Relay access denied';
# archived); run it again after an alarm is edited.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# Part 1, READ ONLY: tools/archive/alarm_check.py reads every alarm device I12-M/CA/ALARM.* (formulas, receivers, settings,
# active / failed alarms, last emails), the mail settings and the PhoneBook (addresses masked in the report), and
# every attribute of every formula now (a NaN or unreadable value means that alarm cannot fire).
# Part 2, only if you answer Yes in the first box: the test email to %DING by two paths: A through the PyAlarm command
# SendMail of the test device ALARM.1 (the path of a real alarm), B directly from this server to the same mail server.
# No alarm, property or receiver is changed; nothing else is sent.
# At the end a box asks whether the email arrived. Report: reports/alarms_<server>_<time>.txt (upload it). About 1 min.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/alarms_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
TO="${ANTARES_ALARM_TO:-%DING}"
send="${ANTARES_ALARM_SEND:-no}"
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    if zenity --question --title="ANTARES alarm test" --width=600 --default-cancel \
        --text="Part 1 reads the alarm system (nothing is changed).

Also send the test email to $TO, by two paths (to tell which one fails)?
  A: through the beamline's alarm system (PyAlarm SendMail on srv10), as a real alarm
  B: directly from this server to the same mail server
Only $TO receives them (2 emails). No alarm, receiver or setting is changed.
Click YES to send (the default button is No)." 2>/dev/null; then
        send="yes"
    else
        send="no"
    fi
fi
{
    echo "=== Alarm system test (part 1 read only; part 2: one test email to $TO only if asked)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "send a test email to $TO: $send"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO/programs/python_control" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD \
            PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 300 "$PY" -u "$REPO/tools/archive/alarm_check.py" --send "$send" --to "$TO" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES test: alarm system (about 1 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ "$send" = "yes" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    arrived="$(zenity --entry --title="ANTARES alarm test" --width=640 \
        --text="Wait a few minutes, then look in the inbox of $TO (and its spam folder) for
'ANTARES alarm test A (PyAlarm) ...' and 'ANTARES alarm test B (direct SMTP ...) ...'.

Which arrived? Write e.g. 'A and B', 'B only', 'none'." 2>/dev/null)"
    echo "email arrived (said by the user): ${arrived:-(no answer)}" | tee -a "$REPORT"
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: alarm system" --width=560 \
        --text="Done. $(grep -E '^test email:' "$REPORT" | head -1)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
