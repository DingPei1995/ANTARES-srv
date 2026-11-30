#!/bin/bash
# Install the ANTARES programs on a beamline server (srv12, srv11): once, and again after a "git pull" that
# changes environment.yml.
#
#     ./install.sh                  the conda environment "antares" (made, or brought up to date) + desktop icons
#     ./install.sh --icons-only     only the desktop icons (e.g. after moving this folder)
#     ./install.sh --no-icons       only the environment
#
# 1. The conda environment: environment.yml, with the servers' conda (/usr/Local/miniforge3, SOLEIL's mirror of
#    conda-forge), in ~/miniforge3/envs/antares (ANTARES_ENV=<folder> for another place). srv11 and srv12 share
#    the home folder, so one installation serves both. IT's "taurus" environment is not touched.
# 2. Desktop icons directly on the desktop (ANTARES_DESKTOP=<folder>, else the XDG desktop folder, else ~/Desktop;
#    on srv11 / srv12: /home/experiences/antares/com-antares/Desktop) and in the applications menu, one per
#    launcher of launchers/, named antares-*.desktop; the icons of the former versions (~/Desktop/ANTARES/) are
#    removed. No other file of the desktop is touched.
# Then: ./check.sh (read only) and send its report.
#
# Nothing outside ~/miniforge3/envs/antares, the antares-*.desktop icons and ~/.local/share/applications is changed.
# The profile's PYTHONPATH / LD_LIBRARY_PATH (the Python 3.6 packages of /usr/Local/pyroot) are left out while
# conda runs, as run.sh does for the programs.

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PREFIX="${ANTARES_ENV:-$HOME/miniforge3/envs/antares}"
ENV_CLEAN=(env -u PYTHONPATH -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD -u CONDA_PREFIX -u CONDA_DEFAULT_ENV)
DO_ENV=1
DO_ICONS=1
case "$1" in
    --icons-only) DO_ENV=0 ;;
    --no-icons) DO_ICONS=0 ;;
    "") ;;
    *) sed -n '2,20p' "$0"; exit 2 ;;
esac

step() { echo; echo "=== $*"; }
fail() { echo; echo "FAILED: $*"; exit 1; }

find_conda() {
    local c
    for c in "$CONDA_EXE" /usr/Local/miniforge3/bin/conda "$HOME/miniforge3/bin/conda" "$(command -v conda)"; do
        if [ -n "$c" ] && [ -x "$c" ]; then echo "$c"; return 0; fi
    done
    return 1
}

if [ $DO_ENV -eq 1 ]; then
    step "conda"
    CONDA="$(find_conda)" || fail "no conda found (looked for /usr/Local/miniforge3/bin/conda). Ask IT where it is."
    echo "conda: $CONDA ($("${ENV_CLEAN[@]}" "$CONDA" --version 2>&1))"
    echo "environment: $PREFIX"

    if [ -x "$PREFIX/bin/python" ]; then
        step "Bringing the environment up to date (environment.yml)"
        "${ENV_CLEAN[@]}" "$CONDA" env update -p "$PREFIX" -f "$REPO/environment.yml" \
            || fail "conda env update (see above)"
    else
        step "Making the environment (environment.yml; a few minutes, about 2 GB)"
        mkdir -p "$(dirname "$PREFIX")"
        "${ENV_CLEAN[@]}" "$CONDA" env create -p "$PREFIX" -f "$REPO/environment.yml" \
            || fail "conda env create (see above)"
    fi

    step "What the environment holds"
    "${ENV_CLEAN[@]}" PYTHONNOUSERSITE=1 "$PREFIX/bin/python" - <<'PY' || fail "a package is missing (see above)"
import sys
print("python", sys.version.split()[0], sys.executable)
missing = []
for name in ("numpy", "scipy", "matplotlib", "h5py", "PIL", "pyqtgraph", "tango", "psutil", "yaml", "pytest"):
    try:
        m = __import__(name)
        print("  %-10s %s" % (name, getattr(m, "__version__", "")))
    except Exception as exc:
        print("  %-10s MISSING: %s" % (name, exc))
        missing.append(name)
from PyQt5 import QtCore
print("  %-10s %s (Qt %s)" % ("PyQt5", QtCore.PYQT_VERSION_STR, QtCore.QT_VERSION_STR))
sys.exit(1 if missing else 0)
PY
fi

if [ $DO_ICONS -eq 1 ]; then
    DEST="${ANTARES_DESKTOP:-$(xdg-user-dir DESKTOP 2>/dev/null)}"
    [ -n "$DEST" ] && [ "$DEST" != "$HOME" ] && [ -d "$DEST" ] || DEST="$HOME/Desktop"
    MENU="$HOME/.local/share/applications"
    step "Desktop icons in $DEST"
    mkdir -p "$DEST" "$MENU"
    rm -f "$DEST"/antares-*.desktop "$MENU"/antares-*.desktop   # our own icons only
    if [ -d "$DEST/ANTARES" ]; then                              # the former folder of icons
        rm -f "$DEST/ANTARES"/*.desktop
        rmdir "$DEST/ANTARES" 2>/dev/null
    fi
    icon() {   # file name, title, launcher (relative to the repository), comment
        local file="$DEST/antares-$1.desktop"
        cat > "$file" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$2
Comment=$4
Exec="$REPO/$3"
Path=$REPO
Terminal=false
Icon=applications-science
Categories=Science;
EOF
        chmod +x "$file"
        command -v gio >/dev/null 2>&1 && gio set "$file" metadata::trusted true 2>/dev/null
        cp "$file" "$MENU/"
        echo "  $2  ->  $3"
    }
    if [ "$(head -c 20 "$HOME/.antares_access" 2>/dev/null | tr -d '[:space:]')" = write ]; then
        mode="WRITE (control enabled)"
    else
        mode="READ ONLY"
    fi
    icon Access_switch "ANTARES access: $mode - double-click to change" launchers/Access_switch.sh \
         "Switches the ANTARES programs between read only and write (motors, scans, set-points)"
    icon ANTARES "ANTARES main panel" launchers/ANTARES.sh "Python Control on Tango (read or write: the access switch)"
    icon Data_Acquisition "Data acquisition" launchers/Data_Acquisition.sh \
         "Scans and data recording (read or write: the access switch)"
    icon Data_Viewer "Data viewer" launchers/Data_Viewer.sh "Result files of Python Control's scans"
    icon Vacuum "Vacuum" launchers/apps/Vacuum.sh "Vacuum synoptic"
    icon Prep_chamber_sample_stage "Prep chamber sample stage" launchers/apps/Prep_chamber_sample_stage.sh \
         "PREVAC manipulator"
    icon Undulator "Undulator" launchers/apps/Undulator.sh "Machine, undulator, beamline energy"
    icon Beamline_optics "Beamline optics" launchers/apps/Beamline_optics.sh "M1, slits, Wolter mirrors, monochromator"
    icon Main_chamber_positions "Main Chamber Positions" launchers/apps/Main_chamber_positions.sh \
         "Optics and sample stage of the main chamber"
    icon Homing "Homing (staff only)" launchers/apps/Homing.sh "Homing procedures"
    icon Trend "Trend" launchers/apps/Trend.sh "Trend of Tango attributes (the ATK Trend of TangoRoot)"
    icon ARPES_viewer "ARPES viewer" launchers/ARPES_viewer.sh "ANTARES data"
    icon BeamtimeAssistant "Beamtime Assistant" launchers/BeamtimeAssistant.sh "ANTARES beamtime assistant (read only)"
    icon Server_test "ANTARES server test" launchers/Server_test.sh \
         "The test of the current development step (read only); report in reports/"
    echo "If the desktop asks whether to trust a launcher, answer 'Trust and launch' once."
fi

echo
echo "Done. Next: $REPO/check.sh (read only), then send the report it writes."
