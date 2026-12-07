"""Server test: can a program of ours run on srv5 (the data writing moved off srv11)? tests/scan_tests/Test_srv5_environment.sh

READ ONLY: the Tango database is read, srv5 is only looked at through ssh with a key (nothing is installed, started
or changed there; no password is asked).

    1. the SOLEIL data recorder: which host runs the TangoRecorder (and the other storage devices), its device
       server (name, class, process id, Tango library version, started when), the Starter of that host (the Tango
       service that starts the device servers there: its directories of executables, the servers it runs) - what
       kind of programs srv5 already runs
    2. every device server registered on that host (Tango database), its devices, and how fast its admin device
       answers a ping (read only; slow or missing answers = a busy or stuck host) - is srv5 loaded by them?
    3. the network: the host name resolves, the ssh port answers
    4. ssh with a key (BatchMode, 5 s): system, CPUs, memory, disks (home, /spool1, /nfs), the account and its
       groups, Python / conda / Java / TangoRoot / PyTango / h5py / numpy there, the TangoRecorder process
       (command line: Java or C++, memory), can the account write in its home and in the spool, crontab / systemd
       --user, TANGO_HOST, the same home as srv11?
    5. the load of srv5 (ssh): load average over 30 s, CPU use and I/O wait (vmstat), swapping, the processes using
       most CPU and memory, the sum over the Java / Tango processes, the disk activity (iostat), the NFS server
    2b. without ssh (Tango, read only): the State / Status of the storage devices, and every attribute (not images)
       of the devices on that host that watch the host itself (ControlSystemMonitor, CompactPCICrate, FSMonitor)
    3b. without ssh (NFS, read only): srv5's spool as this server sees it (/nfs/srv5/spool1: size, free space,
       mount options)
ANTARES_TEST_SIMULATE=1: nothing is read (tests of this repository); ANTARES_SRV5_HOST: the host to try first.
"""
import os
import re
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
echo "## LOAD: load average every 5 s for 30 s (CPUs: $(nproc))"
for i in 1 2 3 4 5 6; do echo "$(date +%T) $(cut -d' ' -f1-4 /proc/loadavg)"; sleep 5; done
echo "## LOAD: vmstat 2 s x 5 (us/sy = CPU, wa = waiting for the disk, si/so = swapping)"
vmstat 2 5 2>/dev/null || echo "no vmstat"
echo "## LOAD: memory"; free -m; grep -E 'MemAvailable|SwapFree|Dirty|Writeback' /proc/meminfo
echo "## LOAD: processes by CPU"; ps -eo pid,user,pcpu,rss,etime,comm --sort=-pcpu 2>/dev/null | head -15
echo "## LOAD: processes by memory"; ps -eo pid,user,rss,pcpu,etime,comm --sort=-rss 2>/dev/null | head -15
echo "## LOAD: Java / Tango processes together"
ps -eo rss,pcpu,args 2>/dev/null | grep -iE 'java|tango|starter|ds_|device' | grep -v grep \
  | awk '{n++; rss+=$1; cpu+=$2} END {printf "%d process(es), %.0f MB, %.0f %% CPU (100 %% = one CPU)\n", n, rss/1024, cpu}'
echo "## LOAD: disks (iostat 2 s x 3; %util near 100 = the disk is the limit)"
iostat -x 2 3 2>/dev/null | tail -n 25 || echo "no iostat"
echo "## LOAD: NFS server"; (nfsstat -s 2>/dev/null | head -20) || echo "no nfsstat"; cat /proc/fs/nfsd/threads 2>/dev/null | sed 's/^/nfsd threads: /'
echo "## LOAD: uptime"; uptime
"""


def section(title):
    print("\n=== %s" % title, flush=True)


def why(exc, width=120):
    """A short reason for an exception: for a Tango DevFailed its reason and description (str() of a DevFailed
    starts with "DevFailed[" on its own line, which says nothing)."""
    errors = getattr(exc, "args", None) or ()
    first = errors[0] if errors else None
    if hasattr(first, "reason") and hasattr(first, "desc"):
        desc = " ".join(str(first.desc).split())
        return ("%s: %s" % (first.reason, desc))[:width]
    lines = str(exc).strip().splitlines()
    return (lines[0] if lines else type(exc).__name__)[:width]


def ssh_advice(stderr):
    """What to do after a failed ssh, from its error text ("" when nothing special to say)."""
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in stderr or "Host key verification failed" in stderr:
        return ("SSH REFUSED BECAUSE THE HOST KEY OF srv5 CHANGED (not a missing key, not a password problem).\n"
                "  srv5 now presents another identity than the one this account recorded (~/.ssh/known_hosts).\n"
                "  Usually srv5 was reinstalled or its keys renewed, but ssh cannot tell that from an attack, so:\n"
                "  1. Ask IT whether srv5's host key was changed, and its new fingerprint (shown above, SHA256:...).\n"
                "  2. Only if IT confirms that fingerprint: remove the old entry with  ssh-keygen -R srv5  (also\n"
                "     ssh-keygen -R srv5.antares.rcl and ssh-keygen -R <its IP address> if they are recorded), connect\n"
                "     once by hand (ssh srv5), check the fingerprint shown is the one IT gave, answer yes; run this test\n"
                "     again. Never switch off the host key check.")
    if "Permission denied" in stderr or "password" in stderr.lower():
        return ("ssh refused: this account has no key accepted by srv5; ask IT, or run the part 4 commands (in "
                "tools/lib/srv5_env_test.py, REMOTE) on srv5 by hand.")
    return ""


WATCHERS = ("ControlSystemMonitor/", "ds_CompactPCICrate/", "ds_FSMonitor/")   # servers that watch their host
NFS_SPOOL = "/nfs/srv5/spool1"


def show_value(value, width=160):
    """One line: numbers of a spectrum as count / min / max / last (not 'np.int32(0), ...'), text as is."""
    if hasattr(value, "__iter__") and not isinstance(value, str):
        value = list(value)
        try:
            numbers = [float(v) for v in value]
        except (TypeError, ValueError):
            numbers = None
        if numbers:
            return "%d values: min %.4g, max %.4g, last %.4g" % (len(numbers), min(numbers), max(numbers),
                                                                 numbers[-1])
        value = [str(v) for v in value]
    return " ".join(str(value).split())[:width]


def process_lines(value, top=25):
    """CompactPCICrate's processesList: its process lines, the largest memory first (MEM USED in kB)."""
    rows = []
    for line in value:
        match = re.search(r"\t\s*(\d+)\s*kB", str(line))
        if match:
            rows.append((int(match.group(1)), " ".join(str(line).split())))
    rows.sort(reverse=True)
    total = sum(kb for kb, _ in rows)
    out = ["%d processes, %.1f GB together (MEM USED); the %d largest:" % (len(rows), total / 1048576.0,
                                                                         min(top, len(rows)))]
    out += ["%8.0f MB  %s" % (kb / 1024.0, line[:220]) for kb, line in rows[:top]]
    return out


def read_device(tango, name, everything):
    """State / Status (and, if everything, every scalar or spectrum attribute) of a device. Read only."""
    try:
        proxy = tango.DeviceProxy(name)
        proxy.set_timeout_millis(3000)
        print("  %s  [%s]  state %s" % (name, proxy.info().dev_class, proxy.state()))
        print("    status: %s" % show_value(proxy.status(), 1500))
        if not everything:
            return
        shown = 0
        for conf in proxy.attribute_list_query():
            if conf.name.lower() in ("state", "status") or conf.data_format == tango.AttrDataFormat.IMAGE:
                continue
            if shown >= 80:
                print("    ... (more attributes not shown)")
                break
            shown += 1
            try:
                value = proxy.read_attribute(conf.name).value
                unit = (" " + conf.unit) if conf.unit and conf.unit.lower() not in ("no unit", "") else ""
                if conf.name.lower() == "processeslist" and value is not None:
                    print("    %s:" % conf.name)
                    for line in process_lines(value):
                        print("      " + line)
                    continue
                if conf.name.lower().endswith(("log", "history")) and value is not None and len(value) > 1:
                    print("    %s (last 8 of %d):" % (conf.name, len(value)))
                    for line in list(value)[-8:]:
                        print("      " + " ".join(str(line).split())[:220])
                    continue
                print("    %-32s %s%s" % (conf.name, show_value(value), unit))
            except Exception as exc:                    # noqa: BLE001
                print("    %-32s NOT READ (%s)" % (conf.name, why(exc, 90)))
    except Exception as exc:                            # noqa: BLE001
        print("  %s  NOT READ (%s)" % (name, why(exc)))


def without_ssh_tango(tango, db, hosts):
    section("2b. Without ssh: the storage devices and the devices watching %s (Tango, read only)" % ", ".join(hosts))
    for device in STORAGE:
        read_device(tango, device, everything=False)
    for host in hosts:
        try:
            servers = list(db.get_host_server_list(host)) or list(db.get_host_server_list(host + "*"))
        except Exception as exc:                        # noqa: BLE001
            print("  servers of %s not listed (%s)" % (host, why(exc)))
            continue
        for server in sorted(servers):
            if not server.startswith(WATCHERS):
                continue
            try:
                devices = [d for d in db.get_device_class_list(server)[::2] if not d.startswith("dserver/")]
            except Exception as exc:                    # noqa: BLE001
                print("  %s: devices not listed (%s)" % (server, why(exc)))
                continue
            print("\n  -- %s" % server)
            for device in devices:
                read_device(tango, device, everything=True)


def without_ssh_nfs(path=NFS_SPOOL):
    section("3b. Without ssh: srv5's spool seen over NFS from this server (read only)")
    if not os.path.isdir(path):
        print("  %s: not mounted here" % path)
        return
    try:
        st = os.statvfs(path)
        size, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        print("  %s: %.1f GB, %.1f GB free (%.1f %% used); files: %d free of %d" % (
            path, size / 1e9, free / 1e9, 100.0 * (size - free) / size if size else float("nan"),
            st.f_favail, st.f_files))
    except Exception as exc:                            # noqa: BLE001
        print("  %s: %s" % (path, exc))
    try:
        with open("/proc/mounts") as handle:
            for line in handle:
                fields = line.split()
                if len(fields) > 3 and fields[1].startswith("/nfs/srv5"):
                    print("  mount: %s on %s type %s (%s)" % (fields[0], fields[1], fields[2], fields[3][:300]))
    except Exception as exc:                            # noqa: BLE001
        print("  /proc/mounts not read (%s)" % exc)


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
                short = host.split(".")[0]              # srv5.antares.rcl -> srv5 (once per host)
                if short and short not in hosts:
                    hosts.append(short)
            except Exception as exc:                    # noqa: BLE001
                print("  %-40s NOT FOUND (%s)" % (device, why(exc)))
        for host in list(hosts):
            starter = "tango/admin/%s" % host
            stopped = set()                             # servers the Starter keeps stopped on purpose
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
                        if name == "StoppedServers" and value is not None:
                            stopped = {str(v).lower() for v in value}
                        print("  attr %-24s %s" % (name, list(value) if hasattr(value, "__iter__") and not
                                                   isinstance(value, str) else value))
                    except Exception as exc:            # noqa: BLE001
                        print("  attr %-24s NOT READ (%s)" % (name, why(exc, 100)))
            except Exception as exc:                    # noqa: BLE001
                print("  no Starter read (%s)" % why(exc, 160))

            section("2. Every device server registered on %s, its devices, the answer time of its admin device" % host)
            try:
                servers = list(db.get_host_server_list(host)) or list(db.get_host_server_list(host + "*"))
            except Exception as exc:                    # noqa: BLE001
                servers = []
                print("  not listed (%s)" % why(exc))
            times, silent, idle, devices_total = [], [], [], 0
            for server in sorted(servers):
                try:
                    devices = [d for d in db.get_device_class_list(server)[::2] if not d.startswith("dserver/")]
                except Exception:                       # noqa: BLE001
                    devices = []
                devices_total += len(devices)
                try:
                    admin = tango.DeviceProxy("dserver/" + server)
                    admin.set_timeout_millis(3000)
                    micro = admin.ping()                # read only: "are you there", in microseconds
                    times.append(micro / 1000.0)
                    answer = "%.1f ms" % (micro / 1000.0)
                except Exception as exc:                # noqa: BLE001
                    if server.lower() in stopped:
                        idle.append(server)
                        answer = "not running (stopped by the Starter: expected)"
                    else:
                        silent.append(server)
                        answer = "NO ANSWER (%s)" % why(exc, 90)
                print("  %-45s %3d device(s)  ping %s" % (server, len(devices), answer))
            if servers:
                times.sort()
                print("  %d server(s), %d device(s); %d running, ping median %.1f ms, slowest %.1f ms; %d stopped by "
                      "the Starter%s; %d running but NOT answering%s" % (
                          len(servers), devices_total, len(times), times[len(times) // 2] if times else float("nan"),
                          times[-1] if times else float("nan"), len(idle), (" (" + ", ".join(idle) + ")") if idle
                          else "", len(silent), (": " + ", ".join(silent)) if silent else ""))
        without_ssh_tango(tango, db, hosts)
    except Exception as exc:                            # noqa: BLE001
        print("Tango database not read: %s" % why(exc))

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
    without_ssh_nfs()

    section("4 and 5. srv5 seen through ssh with a key: its environment, then its load (read only; nothing installed "
            "or started)")
    for host in reachable:
        try:
            out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, "bash -s"],
                                 input=REMOTE, capture_output=True, text=True, timeout=240)
            print("-- %s: exit %d" % (host, out.returncode))
            print(out.stdout.rstrip()[:20000])
            if out.stderr.strip():
                print("stderr: %s" % out.stderr.strip()[:1500])
            advice = ssh_advice(out.stderr) if out.returncode != 0 else ""
            if advice:
                print("\n" + advice)
            if out.returncode == 0:
                break
        except Exception as exc:                        # noqa: BLE001
            print("-- %s: %s" % (host, exc))
    else:
        if not reachable:
            print("no host reachable over ssh")
    return 0


if __name__ == "__main__":
    sys.exit(main())
