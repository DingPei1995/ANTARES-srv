#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: switches the ANTARES programs of Python Control
# (main panel, every panel, Data acquisition with its motors and scans) between
#   READ   locked read only, nothing can be sent to the beamline (the default);
#   WRITE  they start with control enabled: Sets, commands, motor moves and scans are sent (each one still
#          confirmed and logged by Python Control; the switch in the window can lock it again).
#
#     launchers/Access_switch.sh          shows the current mode and asks whether to change it
#     launchers/Access_switch.sh read     sets READ  without asking
#     launchers/Access_switch.sh write    sets WRITE without asking
#
# The mode is the word "read" or "write" in ~/.antares_access (missing = write, the default since 2026-11-30). srv11 and srv12 share the home
# folder: it holds for both. Windows already open keep their mode until they are closed and started again.
# On WRITE the Beamtime Assistant may act too (each move and scan through its safety checks, approved in its window);
# the viewers stay read only. Every change: logs/access_switch.log. Failed or refused writes: error_logs/.
FILE="$HOME/.antares_access"
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"

current() { [ "$(head -c 20 "$FILE" 2>/dev/null | tr -d '[:space:]')" = read ] && echo read || echo write; }
label() { [ "$1" = write ] && echo "WRITE (control enabled)" || echo "READ ONLY"; }

ask() {   # question text -> 0 = yes
    if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
        zenity --question --title="ANTARES access" --width=460 --text="$1" --ok-label="Switch" --cancel-label="Cancel" 2>/dev/null
    elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
        xmessage -center -buttons "Switch:0,Cancel:1" -default Cancel "$1" 2>/dev/null
    elif [ -t 0 ]; then
        echo "$1"; read -r -p "Switch? [y/N] " answer; [[ "$answer" =~ ^[yY] ]]
    else
        return 0      # nothing to ask with: the icon's name shows the new mode
    fi
}

tell() {
    if [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
        zenity --info --title="ANTARES access" --width=420 --text="$1" 2>/dev/null
    elif [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
        xmessage -center "$1" 2>/dev/null
    else
        echo "$1"
    fi
}

old="$(current)"
case "$1" in
    read|write) new="$1" ;;
    "") new=$([ "$old" = write ] && echo read || echo write)
        if [ "$new" = write ]; then
            text="Now: READ ONLY.

Switch to WRITE? The ANTARES programs started from now on (main panel, panels, Data acquisition,
Beamtime Assistant) can then move motors, change set-points, send commands and run scans on the beamline.
Each action is still confirmed and logged; failed writes go to error_logs/. Windows already open keep
their mode until restarted."
        else
            text="Now: WRITE (control enabled).

Switch back to READ ONLY? The programs started from now on can send nothing to the beamline.
Windows already open keep WRITE until they are closed: close them, or lock them with their read-only switch."
        fi
        ask "$text" || exit 0 ;;
    *) echo "usage: $0 [read|write]" >&2; exit 2 ;;
esac

echo "$new" >"$FILE"
mkdir -p "$REPO/logs"
echo "$(date '+%F %T') $(hostname -s) $USER: $old -> $new" >>"$REPO/logs/access_switch.log"

# the name of the switch's icon shows the mode (desktop and applications menu)
name="Name=ANTARES access: $(label "$new") - double-click to change"
for f in "${ANTARES_DESKTOP:-$(xdg-user-dir DESKTOP 2>/dev/null)}" "$HOME/Desktop" "$HOME/.local/share/applications"; do
    [ -n "$f" ] && [ -f "$f/antares-Access_switch.desktop" ] && sed -i "s/^Name=.*/$name/" "$f/antares-Access_switch.desktop"
done

[ -z "$1" ] && tell "ANTARES access is now: $(label "$new").

It holds for the programs started from now on (srv11 and srv12)."
echo "ANTARES access: $(label "$new")"
