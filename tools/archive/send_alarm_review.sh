#!/bin/bash -l
# Send the review of the alarm system (PANIC) THROUGH PANIC, in English and French (owner, 2026-12-16).
# Done (srv12 2026-12-16 13:48: sent to the four, plain text: PyAlarm shows no colours; archived). It sends to the
# receivers of BeamLine_Pressure_Control: next tests go to %DING only (tools/test_html_mail.sh).
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# 1. tools/alarm_review.py reads the alarm devices now (read only) and writes the email: how the alarm emails work,
#    why the same email comes several times (and the settings proposed), the other findings, the alarms now in the
#    readable bilingual form of programs/python_control/runtime/alarms.py. English first, then French.
# 2. A window shows the email (it says at the top: a TEST, not a real alarm), then the coloured HTML version of its
#    simulated example; a box asks whether to send it (the default button is No).
# 3. Yes: ONE email through PyAlarm's SendMail (srv10, the only sender the mail server accepts) to the receivers of the
#    vacuum alarm BeamLine_Pressure_Control (%STEPHANE, %PAVEL, %JOSE, %DING). Nothing in the alarms is changed.
# The email as sent: reports/alarm_review_mail_<server>_<time>.txt; the log: reports/alarm_review_<server>_<time>.txt.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
STAMP="$(hostname -s)_$(date +%F_%H%M%S)"
REPORT="$REPORTS/alarm_review_$STAMP.txt"
MAIL="$REPORTS/alarm_review_mail_$STAMP.txt"
EXAMPLE="$REPORTS/alarm_example_$STAMP.html"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
run_py() {
    (cd "$REPO" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
        timeout 300 "$PY" -u "$HERE/alarm_review.py" "$@" 2>&1)
}
send="${ANTARES_ALARM_SEND:-no}"
{
    echo "=== Alarm system review, sent through PANIC (English / French)"
    date; hostname; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        run_py --write "$MAIL" --html "$EXAMPLE"
        echo "exit code (write): $?"
    fi
} 2>&1 | tee "$REPORT"
if [ -s "$MAIL" ] && [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --text-info --title="ANTARES: the email to send through PANIC (preview)" --width=980 --height=760 \
        --filename="$MAIL" 2>/dev/null
    if [ -s "$EXAMPLE" ]; then                         # the coloured version of the example (not sent: plain text only)
        zenity --text-info --html --title="ANTARES: future alarm email, coloured version (SIMULATED example)" \
            --width=1000 --height=700 --filename="$EXAMPLE" 2>/dev/null
    fi
    to="$(sed -n 's/^To: //p' "$MAIL" | head -1)"
    if zenity --question --title="ANTARES: send through PANIC?" --width=600 --default-cancel \
        --text="Send this email (English and French) through the alarm system (PyAlarm SendMail on srv10) to:
$to

ONE email. Nothing in the alarm configuration is changed.
Click YES to send (the default button is No)." 2>/dev/null; then
        send="yes"
    else
        send="no"
    fi
fi
{
    echo
    echo "send: $send"
    if [ "$send" = "yes" ] && [ -s "$MAIL" ]; then
        run_py --send "$MAIL"
        echo "exit code (send): $?"
    fi
    echo
    echo "=== Done"
    echo "Email as written: $MAIL"
    echo "Report: $REPORT"
} 2>&1 | tee -a "$REPORT"
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES: alarm review" --width=600 \
        --text="Done. send: $send. $(grep -E '^(sent through|NOT SENT)' "$REPORT" | head -1 | cut -c1-120)

Upload to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")
$(basename "$MAIL")
$(basename "$EXAMPLE")" 2>/dev/null
fi
