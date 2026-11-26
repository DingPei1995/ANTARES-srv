#!/bin/bash
# Put double-click icons of the ANTARES programs on the desktop of this user (srv12, srv11).
#
#     ./install_desktop_icons.sh                 icons in ~/Desktop/ANTARES (and the applications menu)
#     ./install_desktop_icons.sh <folder>        icons in <folder>
#
# Each icon is a .desktop file that starts one .sh launcher of this repository, with the full path
# of this checkout: run this script again after moving the repository. The launchers themselves
# (python_version/*.sh, python_version/apps/*.sh, beamtime_assistant/arpes_viewer/ARPES_viewer.sh)
# can also be double-clicked directly in the file manager ("Run"), or started from a terminal.
# Nothing else is changed: no file outside the destination folder and ~/.local/share/applications.

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${1:-$HOME/Desktop/ANTARES}"
MENU="$HOME/.local/share/applications"
mkdir -p "$DEST" "$MENU"

icon() {   # file name, title, launcher (relative to the repository), comment
    local file="$DEST/$1.desktop"
    cat > "$file" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$2
Comment=$4
Exec="$REPO/$3"
Path=$(dirname "$REPO/$3")
Terminal=false
Icon=applications-science
Categories=Science;
EOF
    chmod +x "$file"
    command -v gio >/dev/null 2>&1 && gio set "$file" metadata::trusted true 2>/dev/null
    cp "$file" "$MENU/antares-$1.desktop"
    echo "  $1  ->  $3"
}

echo "Icons in $DEST:"
rm -f "$DEST/ANTARES_Tango_ReadOnly.desktop" "$DEST/Data_Acquisition_Tango_ReadOnly.desktop" \
      "$MENU/antares-ANTARES_Tango_ReadOnly.desktop" "$MENU/antares-Data_Acquisition_Tango_ReadOnly.desktop"
icon ANTARES "ANTARES main panel (read)" python_version/ANTARES.sh "Main panel on Tango, reading only"
icon ANTARES_Operate "ANTARES main panel (OPERATE)" python_version/ANTARES_Operate.sh \
     "Main panel on Tango, able to act on the beamline"
icon Data_Acquisition "Data acquisition (read)" python_version/Data_Acquisition.sh "Scans: dry runs and readings"
icon Data_Acquisition_Operate "Data acquisition (OPERATE)" python_version/Data_Acquisition_Operate.sh \
     "Scans and data recording on the beamline"
icon Data_Viewer "Data viewer (live)" python_version/Data_Viewer.sh "The live window of the running scan"
icon Vacuum "Vacuum" python_version/apps/Vacuum.sh "Vacuum synoptic"
icon Prep_chamber_sample_stage "Prep chamber sample stage" python_version/apps/Prep_chamber_sample_stage.sh \
     "PREVAC manipulator"
icon Undulator "Undulator" python_version/apps/Undulator.sh "Machine, undulator, beamline energy"
icon Beamline_optics "Beamline optics" python_version/apps/Beamline_optics.sh "M1, slits, Wolter mirrors, monochromator"
icon Main_chamber_positions "Main Chamber Positions" python_version/apps/Main_chamber_positions.sh \
     "Optics and sample stage of the main chamber"
icon Homing "Homing (staff only)" python_version/apps/Homing.sh "Homing procedures"
icon ARPES_viewer "ARPES viewer" beamtime_assistant/arpes_viewer/ARPES_viewer.sh "Quick look at ANTARES data"
for extra in beamtime_assistant/BeamtimeAssistant.sh; do
    [ -x "$REPO/$extra" ] && icon BeamtimeAssistant "Beamtime Assistant" "$extra" "ANTARES beamtime assistant"
done
echo "Done. If the desktop asks whether to trust a launcher, answer 'Trust and launch' once."
