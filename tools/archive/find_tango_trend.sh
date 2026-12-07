#!/bin/bash -l
# Finds the trend of the Tango Java tools (ATK) on this server and opens it once on a few beamline values.
# Read only: it only reads files of TangoRoot and starts the ATK Trend window, which reads attributes and
# cannot write any. Nothing of the repository changes apart from logs/tango_trend_test/.
#
#     double-click launchers/Server_test.sh (desktop: "ANTARES server test"), or tools/archive/find_tango_trend.sh
#
# What it looks for: the class fr.esrf.tangoatk.widget.attribute.Trend in the ATKWidget jar of TangoRoot
# (the trend that ATKPanel and Jive use; it has its own main(): "Trends" window, optional settings file),
# any trend / monitor start script in TangoRoot's bin/linux, and the Java that the atkpanel script uses.
# Then it writes a settings file (machine current on Y1, CX1 Penning pressure on Y2, log scale) and opens the
# Trend with it: first with TangoRoot's own start script bin/linux/atktrend (found on srv11, 2026-11-30), else
# a copy of its atkpanel script with the Trend class (common.sh still taken from TangoRoot), else
# java -cp <TangoRoot>/share/java/* (the Java 8 jars, not share/java6). It stops at the first that opens.
# At the end a box asks whether the window opened with moving curves; the answer goes into the report:
# reports/trend_<server>_<time>.txt (ANTARES_REPORTS: another folder). Upload it to GitHub, folder reports/.
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
OUT="$REPO/logs/tango_trend_test"
mkdir -p "$OUT"
STAMP="$(date +%F_%H%M%S)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/trend_$(hostname -s)_$STAMP.txt"
exec > >(tee "$REPORT") 2>&1
CLASS="fr.esrf.tangoatk.widget.attribute.Trend"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"

section() { echo; echo "=== $1"; }

section "Server"
date; hostname; echo "TANGO_HOST=$TANGO_HOST  DISPLAY=$DISPLAY  TANGO_ROOT=$TANGO_ROOT"

section "TangoRoot candidates"
roots=()
for r in "$TANGO_ROOT" /usr/Local/TangoRoot /usr/Local/*[Tt]ango*; do
    [ -n "$r" ] && [ -d "$r" ] && [[ ! " ${roots[*]} " =~ " $r " ]] && roots+=("$r")
done
[ ${#roots[@]} -eq 0 ] && echo "none found (set TANGO_ROOT=... and run again)"
for r in "${roots[@]}"; do
    echo "--- $r"
    echo "bin/linux: $(ls "$r/bin/linux" 2>/dev/null | tr '\n' ' ')"
    echo "trend / monitor scripts: $(ls "$r/bin/linux" "$r/bin" 2>/dev/null | grep -i -E 'trend|moni' | tr '\n' ' ')"
    echo "ATK jars: $(ls "$r/share/java" 2>/dev/null | grep -i -E 'atk|tangorb|jtango' | tr '\n' ' ')"
done

section "The Trend class in the jars (and every class with 'trend' and a main in its name list)"
jars=()
for r in "${roots[@]}"; do
    while IFS= read -r j; do jars+=("$j"); done < <(find "$r" -maxdepth 4 -iname '*ATK*.jar' 2>/dev/null)
done
"$PY" - "${jars[@]}" <<'PY'
import sys, zipfile
found = False
for jar in sys.argv[1:]:
    try:
        names = zipfile.ZipFile(jar).namelist()
    except Exception as exc:
        print("cannot read %s: %s" % (jar, exc))
        continue
    if "fr/esrf/tangoatk/widget/attribute/Trend.class" in names:
        print("FOUND %s in %s" % ("fr.esrf.tangoatk.widget.attribute.Trend", jar))
        found = True
    others = sorted(n for n in names if "trend" in n.lower() and n.endswith(".class") and "$" not in n
                    and "/attribute/" not in n)
    if others:
        print("  other trend classes in %s: %s" % (jar.rsplit("/", 1)[-1], ", ".join(o[:-6].replace("/", ".") for o in others[:10])))
print("RESULT: the ATK Trend class is %s" % ("there" if found else "NOT found"))
PY
# the ATKWidget of share/java (Java 8, ATK 9), not the old one of share/java6
widget="$(printf '%s\n' "${jars[@]}" | grep -i '/share/java/.*ATKWidget' | head -1)"

section "Java"
for r in "${roots[@]}"; do
    if [ -f "$r/bin/linux/atktrend" ]; then
        echo "--- $r/bin/linux/atktrend (TangoRoot's own start script of the Trend)"
        cat "$r/bin/linux/atktrend"
        break
    fi
done
for r in "${roots[@]}"; do
    if [ -f "$r/bin/linux/atkpanel" ]; then
        echo "--- $r/bin/linux/atkpanel (how TangoRoot starts ATKPanel)"
        cat "$r/bin/linux/atkpanel"
    fi
done
echo "--- java on the PATH: $(command -v java || echo none)"
java -version 2>&1 | head -3

section "Settings file of the test trend"
SETTINGS="$OUT/antares_test_trend.txt"
cat >"$SETTINGS" <<'EOF'
graph_title:'ANTARES trend test (read only)'
toolbar_visible:true
tree_visible:true
date_visible:true
show_device_name:2
refresh_time:1000
y1autoscale:true
y1scale:0
y1title:'mA'
y2autoscale:true
y2scale:1
y2title:'mbar'
dv_number:2
dv0_name:'ans/ca/machinestatus/current'
dv0_selected:2
dv0_linecolor:220,38,38
dv0_linewidth:2
dv1_name:'i12-m-cx1/vi/jpen.1/pressure'
dv1_selected:3
dv1_linecolor:37,99,235
dv1_linewidth:2
EOF
cat "$SETTINGS"

section "Opening the Trend (look at it: two curves, current on the left axis, pressure on the right, log)"
started=0
try_start() {   # title, command...
    local title="$1" log="$OUT/java_${STAMP}_$2.out"
    shift 2
    echo "--- $title"
    echo "command: $*"
    "$@" >"$log" 2>&1 &
    local pid=$!
    sleep 20
    if kill -0 $pid 2>/dev/null; then
        echo "STARTED: still running after 20 s (pid $pid), left open: close it by hand"
        started=1
    else
        echo "ENDED within 20 s"
    fi
    echo "its output (last 25 lines of ${log#$REPO/}):"
    tail -25 "$log" | sed 's/^/    | /'
}
if [ -z "$DISPLAY" ]; then
    echo "DISPLAY is not set: nothing opened (run from the X session of the PC)"
else
    for r in "${roots[@]}"; do
        if [ $started -eq 0 ] && [ -x "$r/bin/linux/atktrend" ]; then
            try_start "0: TangoRoot's own $r/bin/linux/atktrend" "0_$(basename "$r")" "$r/bin/linux/atktrend" "$SETTINGS"
        fi
    done
    for r in "${roots[@]}"; do
        if [ $started -eq 0 ] && grep -q 'atkpanel.MainPanel' "$r/bin/linux/atkpanel" 2>/dev/null; then
            # its common.sh stays the one of TangoRoot ($(dirname $0) would be this folder)
            sed -e "s/atkpanel\.MainPanel/$CLASS/g" -e "s|\$(dirname \$0)|$r/bin/linux|g" \
                "$r/bin/linux/atkpanel" >"$OUT/atktrend_from_atkpanel.sh"
            chmod +x "$OUT/atktrend_from_atkpanel.sh"
            try_start "A: a copy of $r/bin/linux/atkpanel with the Trend class" "a_$(basename "$r")" \
                "$OUT/atktrend_from_atkpanel.sh" "$SETTINGS"
        fi
    done
    if [ $started -eq 0 ] && [ -n "$widget" ] && command -v java >/dev/null 2>&1; then
        root="$(dirname "$widget")"
        try_start "B: java -cp $root/* $CLASS" b java -DTANGO_HOST="$TANGO_HOST" -cp "$root/*" "$CLASS" "$SETTINGS"
    fi
    [ $started -eq 0 ] && echo "RESULT: the Trend could not be opened (see above)"
fi

section "Your answer"
ask_yes_no() {   # question -> 0 yes, 1 no, 2 nobody to ask
    if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
        zenity --question --title="ANTARES server test" --width=480 --text="$1" --ok-label=Yes --cancel-label=No 2>/dev/null
    elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
        xmessage -center -buttons "Yes:0,No:1" "$1" 2>/dev/null
    else
        return 2
    fi
}
ask_yes_no "Did a window 'Trends' open, with two curves that move:
machine current (left axis) and CX1 Penning pressure (right axis, log)?

(Leave the Trends window open while answering; close it afterwards.)"
case $? in
    0) echo "ANSWER: YES, the Trends window opened with the two curves moving" ;;
    1) echo "ANSWER: NO"
       if command -v zenity >/dev/null 2>&1; then
           seen="$(zenity --entry --title="ANTARES server test" --width=480 \
                   --text="What did you see? (nothing, an error box, an empty window ...)" 2>/dev/null)"
           echo "what was seen: $seen"
       fi ;;
    *) echo "ANSWER: not asked (no DISPLAY / no zenity): please say it with the report" ;;
esac

section "Done"
echo "Report: $REPORT"
done_text="Test finished. Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES server test" --width=520 --text="$done_text" 2>/dev/null
elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$done_text" 2>/dev/null
fi
