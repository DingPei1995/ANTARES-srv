#!/bin/bash -l
# Server test (2026-12-16): can an alarm email in COLOUR (HTML) reach the inbox from srv12? Only %DING receives it.
# Done (srv12 2026-12-16 14:09: NO. postfix has no relayhost and srv12 cannot resolve synchrotron-soleil.fr, so both
# emails stayed in the queue; archived). Colours need IT; the alarms stay with PANIC, plain text.
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# Why: the review email went through PyAlarm (srv10), which sends plain text only: no colours. Direct SMTP from srv12
# was refused. Left to try: srv12's own mail program (sendmail / postfix), which may forward through another relay.
# Part 1, READ ONLY: tools/html_mail_check.py shows the mail program, where it forwards, its queue.
# Part 2, only if you answer Yes in the first box: TWO emails in colour to %DING only (A with the alarm system's
# sender, B with this account's own), with a TEST banner and SIMULATED values; then the queue again.
# At the end a box asks which arrived and whether the colours show. Report: reports/html_mail_<server>_<time>.txt.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/html_mail_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
TO="%DING"
send="${ANTARES_ALARM_SEND:-no}"
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    if zenity --question --title="ANTARES colour email test" --width=600 --default-cancel \
        --text="Part 1 reads the mail set-up of this server (nothing is sent).

Also send TWO test emails in colour (HTML) to $TO ONLY, through this server's own mail program?
They say TEST at the top; the values are simulated. Nobody else receives them.
Click YES to send (the default button is No)." 2>/dev/null; then
        send="yes"
    else
        send="no"
    fi
fi
{
    echo "=== Colour (HTML) alarm email test, only to $TO"
    date; hostname; echo "user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "send two test emails to $TO: $send"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            timeout 300 "$PY" -u "$HERE/html_mail_check.py" --send "$send" --to "$TO" 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT" | if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    tee /dev/stderr | sed -u 's/^/# /' | cut -c1-150 | zenity --progress --pulsate --auto-close --no-cancel --width=700 \
        --title="ANTARES test: colour email (about 1 min)" --text="starting ..." 2>/dev/null
else
    cat
fi
if [ "$send" = "yes" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    arrived="$(zenity --entry --title="ANTARES colour email test" --width=640 \
        --text="Wait a few minutes, then look in the inbox of $TO (and its spam folder) for
'ANTARES alarm email in colour (HTML), path A' and '... path B'.

Which arrived, and are the colours shown? e.g. 'A and B, colours OK', 'B only, no colours', 'none'." 2>/dev/null)"
    echo "email arrived (said by the user): ${arrived:-(no answer)}" | tee -a "$REPORT"
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: colour email" --width=560 \
        --text="Done. $(grep -E '^test email:' "$REPORT" | head -1 | cut -c1-140)

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
