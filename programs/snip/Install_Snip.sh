#!/bin/bash
# Double-click once: puts the "ANTARES Snip" icon on the desktop (and in the applications menu). Standalone: it
# touches only ANTARES_Snip.desktop. The desktop: $SNIP_DESKTOP, else the XDG desktop folder, else ~/Desktop.
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
DEST="${SNIP_DESKTOP:-$(xdg-user-dir DESKTOP 2>/dev/null)}"
[ -n "$DEST" ] && [ "$DEST" != "$HOME" ] && [ -d "$DEST" ] || DEST="$HOME/Desktop"
MENU="${SNIP_MENU:-$HOME/.local/share/applications}"
mkdir -p "$DEST" "$MENU"
chmod +x "$HERE/Snip.sh"
file="$DEST/ANTARES_Snip.desktop"
cat > "$file" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=ANTARES Snip
Comment=Screenshot: drag a rectangle, mark it (pen, colours, widths), save or copy; stays open for the next one
Exec="$HERE/Snip.sh"
Path=$HERE
Terminal=false
Icon=applets-screenshooter
Categories=Utility;Graphics;
DESKTOP
chmod +x "$file"
command -v gio >/dev/null 2>&1 && gio set "$file" metadata::trusted true 2>/dev/null
cp "$file" "$MENU/"
text="The icon 'ANTARES Snip' is on the desktop ($DEST).
If the desktop asks whether to trust it, answer 'Trust and launch' once."
echo "$text"
if [ -z "$SNIP_QUIET" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES Snip" --width=460 --text="$text" 2>/dev/null
fi
