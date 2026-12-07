#!/bin/bash -l
# The test of the current development step: launchers/Server_test.sh (file manager: Run in terminal) runs THIS, which
# runs every .sh at the top of tools/ (owner, 2026-12-07: tools/ keeps only the file(s) of the current test; the
# finished tests are in tools/archive/, the helpers in tools/lib/). Each writes its report to reports/; a last box
# lists the files to upload.
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPO="$(cd "$HERE/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
marker="$(mktemp)"
if ! ls "$REPO"/tools/*.sh >/dev/null 2>&1; then
    text="No server test to run now: tools/ holds none (the finished ones are in tools/archive/)."
    echo "$text"
    if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
        zenity --info --title="ANTARES server test" --width=460 --text="$text" 2>/dev/null
    fi
    rm -f "$marker"
    exit 0
fi
for test in "$REPO"/tools/*.sh; do
    [ -f "$test" ] || continue
    ANTARES_NO_FINAL_BOX=1 "$test" "$@"
done
new="$(find "$REPORTS" -maxdepth 1 \( -name '*.txt' -o -name '*.json.gz' \) -newer "$marker" -printf '%f\n' | sort)"
rm -f "$marker"
text="Tests finished. Upload these reports to GitHub (ANTARES-srv, folder reports/):

$new

They are in $REPORTS"
echo "$text"
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES server test" --width=560 --text="$text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
