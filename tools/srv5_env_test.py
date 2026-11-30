"""Server test: can a program of ours run on srv5 (the data writing moved off srv11)? tests/scan_tests/Test_srv5_environment.sh

READ ONLY: the Tango database is read, srv5 is only looked at through ssh with a key (nothing is installed, started
or changed there; no password is asked).

    1. the SOLEIL data recorder: which host runs the TangoRecorder (and the other storage devices), its device
       server (name, class, process id, Tango library version, started when), the Starter of that host (the Tango
       service that starts the device servers there: its directories of executables, the servers it runs) - what
       kind of programs srv5 already runs
    2. every device server registered on that host (Tango database)
    3. the network: the host name resolves, the ssh port answers
    4. ssh with a key (BatchMode, 5 s): system, CPUs, memory, disks (home, /spool1, /nfs), the account and its
       groups, Python / conda / Java / TangoRoot / PyTango / h5py / numpy there, the TangoRecorder process
       (command line: Java or C++, memory), can the account write in its home and in the spool, crontab / systemd
       --user, TANGO_HOST, the same home as srv11?
ANTARES_TEST_SIMULATE=1: nothing is read (tests of this repository); ANTARES_SRV5_HOST: the host to try first.
"""
import os
import socket
import subprocess
import sys

SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
STORAGE = ["storage/recorder/tangorecorder.1", "storage/management/recordingmanager.1",
           "storage/postacq/filetransfer.1", "storage/postacq/nexusextractor.1", "storage/management/fsmonitor.1",
           "storage/management/projectmanager.1"]
REMOTE = r"""
echo "## system"; uname -a; cat /etc/os-release 2>/dev/null | grep -E '^(PRETTY_NAME|VERSION_ID)='
echo "## cpu / memory"; nproc; free -m
echo "## disks"; df -h ~ /spool1 /nfs/srv5 2>/dev/null; df -h 2>/dev/null | grep -E 'spool|nfs|home' | head -20
echo "## account"; id; echo "HOME=$HOME  shell=$SHELL"; ls -ld ~
echo "## programs"
for p in python3 python python2 java conda mamba gcc make h5dump; do printf '%-8s ' $p; (command -v $p && $p --version 2>&1 | head -1) || echo '-'; done
ls -d /usr/Local/miniforge3 /usr/Local/TangoRoot /usr/Local/pyroot /usr/Local/configFiles 2>/dev/null
ls /usr/Local 2>/dev/null | head -40 | tr '\n' ' '; echo
echo "## python modules"
for py in python3 /usr/Local/miniforge3/bin/python /usr/Local/pyroot/bin/python; do
  command -v $py >/dev/null 2>&1 || [ -x $py ] || continue
  $py - <<'PY' 2>&1
import sys
print(sys.executable, sys.version.split()[0])
for m in ("tango", "PyTango", "h5py", "numpy"):
    try:
        mod = __import__(m)
        print("  %-8s %s" % (m, getattr(mod, "__version__", "yes")))
    except Exception as e:
        print("  %-8s no (%s)" % (m, type(e).__name__))
PY
done
echo "## Tango"; echo "TANGO_HOST=$TANGO_HOST"
echo "## the data recorder and other Tango processes"
ps -eo pid,user,rss,pcpu,etime,args --sort=-rss 2>/dev/null | grep -iE 'recorder|tango|starter|java|nexus|transfer' | grep -v grep | cut -c1-300 | head -20
echo "## can the account write"
for d in ~ /spool1 /nfs/srv5/spool1/tangorecorder /tmp; do [ -d $d ] && { touch $d/._antares_probe_$$ 2>/dev/null && rm -f $d/._antares_probe_$$ && echo "$d: writable" || echo "$d: NOT writable"; }; done
echo "## background jobs allowed?"; (crontab -l >/dev/null 2>&1 && echo "crontab: yes (has one)") || echo "crontab: $(crontab -l 2>&1 | head -1)"
systemctl --user is-system-running 2>&1 | head -1 | sed 's/^/systemd --user: /'
echo "## same home as srv11?"; ls -la ~/.antares_data_paths.json ~/.antares_access 2>&1 | head -3
"""


def section(title):
    print("\n=== %s" % title, flush=True)


def main():
    if SIMULATE:
        print("(simulation: nothing read)")
        return 0
    hosts = []
    section("1. The SOLEIL data recorder and the storage devices (Tango database, read only)")
    try:
        import tango
        db = tango.Database()
        for device in STORAGE:
            try:
                info = db.get_device_info(device)
                server = info.ds_full_name
                sinfo = db.get_server_info(server)
                host = sinfo.host or ""
                print("  %-40s class %-22s server %-32s host %-18s pid %s, started %s, Tango %s" % (
                    device, info.class_name, server, host, info.pid, info.started_date, info.version))
                if host and host not in hosts:
                    hosts.append(host.split(".")[0] if host else host)
            except Exception as exc:                    # noqa: BLE001
                print("  %-40s NOT FOUND (%s)" % (device, str(exc).strip().splitlines()[0][:120]))
        for host in list(hosts):
            starter = "tango/admin/%s" % host
            print("\nStarter of %s (%s): the Tango service that starts the device servers there" % (host, starter))
            try:
                props = db.get_device_property(starter, list(db.get_device_property_list(starter, "*")))
                for key in sorted(props):
                    print("  prop %-24s %s" % (key, " | ".join(str(v) for v in props[key])[:400]))
                proxy = tango.DeviceProxy(starter)
                proxy.set_timeout_millis(5000)
                for name in ("RunningServers", "StoppedServers", "HostState"):
                    try:
                        value = proxy.read_attribute(name).value
                        print("  attr %-24s %s" % (name, list(value) if hasattr(value, "__iter__") and not
                                                   isinstance(value, str) else value))
                    except Exception as exc:            # noqa: BLE001
                        print("  attr %-24s NOT READ (%s)" % (name, str(exc).strip().splitlines()[0][:100]))
            except Exception as exc:                    # noqa: BLE001
                print("  no Starter read (%s)" % str(exc).strip().splitlines()[0][:160])

            section("2. Every device server registered on %s (Tango database)" % host)
            try:
                servers = list(db.get_host_server_list(host)) or list(db.get_host_server_list(host + "*"))
                print("  %d server(s): %s" % (len(servers), ", ".join(servers)[:3000]))
            except Exception as exc:                    # noqa: BLE001
                print("  not listed (%s)" % exc)
    except Exception as exc:                            # noqa: BLE001
        print("Tango database not read: %s" % exc)

    first = os.environ.get("ANTARES_SRV5_HOST")
    candidates = [h for h in ([first] if first else []) + hosts + ["srv5"] if h]
    candidates = list(dict.fromkeys(candidates))
    section("3. The network: %s" % ", ".join(candidates))
    reachable = []
    for host in candidates:
        try:
            address = socket.gethostbyname(host)
            with socket.create_connection((host, 22), timeout=5):
                pass
            print("  %-20s %s, ssh port answers" % (host, address))
            reachable.append(host)
        except Exception as exc:                        # noqa: BLE001
            print("  %-20s %s" % (host, exc))

    section("4. srv5 seen through ssh with a key (read only; nothing installed or started)")
    for host in reachable:
        try:
            out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, "bash -s"],
                                 input=REMOTE, capture_output=True, text=True, timeout=120)
            print("-- %s: exit %d" % (host, out.returncode))
            print(out.stdout.rstrip()[:20000])
            if out.stderr.strip():
                print("stderr: %s" % out.stderr.strip()[:1500])
            if out.returncode == 0:
                break
        except Exception as exc:                        # noqa: BLE001
            print("-- %s: %s" % (host, exc))
    else:
        if not reachable:
            print("no host reachable over ssh")
    print("\nIf ssh asks for a password or is refused: this account has no key for srv5; ask IT, or run the part "
          "4 commands (in this file, REMOTE) on srv5 by hand.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
