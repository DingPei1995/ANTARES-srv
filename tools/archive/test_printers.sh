#!/bin/bash -l
# Server test (2026-12-16): the printers this server can use, and printing to PDF - READ ONLY, except ONE test page
# on paper if you answer Yes in the first box (the default button is No).
# Done (srv12 2026-12-16 15:26: antares-printer1 printed the page in colour on A4; archived).
# Double-click this file, or the desktop icon "ANTARES server test" (tools/lib/server_test.sh) runs it.
# tools/archive/printer_check.py: CUPS (running? which server, printers, default), the printers Qt sees (the programs' print
# dialog), a test page written to PDF (reports/print_test_<server>_<time>.pdf). Report: reports/printers_<server>_<time>.txt.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
STAMP="$(hostname -s)_$(date +%F_%H%M%S)"
REPORT="$REPORTS/printers_$STAMP.txt"
PDF="$REPORTS/print_test_$STAMP.pdf"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
paper="${ANTARES_PRINT_TEST:-no}"
printer=""
if [ -z "$ANTARES_NO_QUESTION" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    if zenity --question --title="ANTARES printer test" --width=600 --default-cancel \
        --text="This test lists the printers this server can use and writes a test page as PDF (nothing printed).

Also print ONE test page on paper (default printer, or the one you name next)?
Click YES to print (the default button is No)." 2>/dev/null; then
        paper="yes"
        printer="$(zenity --entry --title="ANTARES printer test" --width=520 \
            --text="Printer name (empty = the default printer):" 2>/dev/null)"
    fi
fi
{
    echo "=== Printers and PDF (read only; one test page on paper only if asked)"
    date; hostname; echo "user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    echo "test page on paper: $paper ${printer:+(printer $printer)}"
    echo
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        (cd "$REPO" && env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            QT_QPA_PLATFORM=offscreen timeout 120 "$PY" -u "$HERE/printer_check.py" --pdf "$PDF" --print "$paper" \
            ${printer:+--printer "$printer"} 2>&1)
        echo "exit code: $?"
    fi
    echo
    echo "=== Done"
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
if [ "$paper" = "yes" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    came="$(zenity --entry --title="ANTARES printer test" --width=600 \
        --text="Did the test page come out of the printer, readable and in colour? (e.g. 'yes, printer X', 'no')" 2>/dev/null)"
    echo "test page (said by the user): ${came:-(no answer)}" | tee -a "$REPORT"
fi
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES test: printers" --width=560 \
        --text="Done. $(grep -E '^printers:' "$REPORT" | head -1)
Open the PDF to check it: $PDF

Upload the report to GitHub (ANTARES-srv, folder reports/):
$(basename "$REPORT")" 2>/dev/null
fi
