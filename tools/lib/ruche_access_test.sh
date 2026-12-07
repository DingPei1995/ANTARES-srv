#!/bin/bash -l
# Server test (tests/scan_tests/Test_Ruche_access.sh): can srv11 / srv12 write the data DIRECTLY to Ruche
# (/nfs/ruche-antares), and could a user's login open his project folder? The NFS mounts (sec=sys or krb5), the
# roots and project folders (owner, group, rights), the data storage's project (Tango, read only), the identity
# services (LDAP / sssd / Kerberos), optionally one proposal login: LDAP bind, su (a probe as that user), SMB
# (password asked in a window, never written). Personal data of the main proposer is not printed.
# The ONLY change: a probe folder + 4 MB file in the current Ruche project and in antares-soleil/com-antares,
# removed at once. Report: reports/ruche_access_<server>_<time>.txt
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
REPORTS="${ANTARES_REPORTS:-$REPO/reports}"
mkdir -p "$REPORTS"
REPORT="$REPORTS/ruche_access_$(hostname -s)_$(date +%F_%H%M%S).txt"
PY="${ANTARES_PYTHON:-$HOME/miniforge3/envs/antares/bin/python}"
login="${ANTARES_TEST_LOGIN:-}"
if [ -z "$login" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    login="$(zenity --entry --title="ANTARES Ruche access test" --width=620 \
        --text="Optional: a SOLEIL proposal login (e.g. 20260700), to check whether its password could open its
project folder antares-users/<login>: LDAP (as the ProjectManager), su (a process as that user, a probe file
made and removed), SMB on ruche-antares, whether that user can run our programs and the ARPES viewer (small test
windows appear for a moment; nothing of com-antares is changed), and a transfer helper as that
user (a 100 MB probe saved into a sample subfolder, fetched back to srv5, removed). The password is asked next, never written.
Empty = skip this part." 2>/dev/null)"
fi
{
    echo "=== Ruche access test (from $(hostname))"
    date; echo "TANGO_HOST=$TANGO_HOST  user $(id -un)"
    git -C "$REPO" log -1 --format='repository: %h %ad %s' --date=short 2>/dev/null
    if [ ! -x "$PY" ]; then
        echo "MISSING: $PY (run ./install.sh first)"
    else
        env -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_PRELOAD PYTHONPATH="$REPO/site" PYTHONNOUSERSITE=1 \
            ANTARES_TEST_LOGIN="$login" timeout 900 "$PY" "$REPO/tools/lib/ruche_access_test.py" 2>&1
        echo "exit code: $?"
    fi
    echo "Report: $REPORT"
} 2>&1 | tee "$REPORT"
text="Ruche access test finished. Report:
$REPORT

Upload it to GitHub (ANTARES-srv, folder reports/) and tell Claude."
if [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v zenity >/dev/null 2>&1; then
    zenity --info --title="ANTARES Ruche access test" --width=520 --text="$text" 2>/dev/null
elif [ -z "$ANTARES_NO_FINAL_BOX" ] && [ -n "$DISPLAY" ] && command -v xmessage >/dev/null 2>&1; then
    xmessage -center "$text" 2>/dev/null
fi
