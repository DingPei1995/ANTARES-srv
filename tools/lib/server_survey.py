"""Server test (2026-12-16): the servers of the beamline and the tools on them, with a backup - READ ONLY.
Run by tools/archive/test_servers.sh (done on srv12 2026-12-16, archived); kept in tools/lib/ for --show.

Owner, 2026-12-16: "check the state of the other servers and the tools there, and make a backup to use later".

1. The hosts known to the Tango database (every host with a device server: srv2, srv4 ... srv10, the cPCI crates, the
   PCs): per host its device servers and their classes (what runs where), its Starter (tango/admin/<host>: running
   and stopped servers, as Astor), whether it answers a ping and whether port 22 (ssh) is open.
2. Over ssh, ONLY where it works without a password (BatchMode: no prompt is ever shown): the OS, uptime / load,
   memory, the home folder's disk, and which tools are there (java, python3, conda, git, the Tango and PANIC tools).
   Commands are read only (uname, uptime, free, df, command -v).
3. This server: the same, plus the Python environments of ~/miniforge3/envs with the versions of PyTango, PANIC,
   fandango, taurus, numpy (asked to each environment's python, nothing installed), and the TangoRoot jars
   (Jive, Astor, ATK).
4. A BACKUP: everything above, plus the whole alarm configuration (PANIC: every PyAlarm device's properties, the
   class properties, the free properties PANIC.*: PhoneBook...) as it is now, so that an alarm edited later can be
   put back. Kept in full (addresses not masked) in ~/.antares_backups/ (shared by srv11 and srv12, readable by this
   account only), never in the repository. The report and a MASKED copy (emails and IP addresses hidden: the
   repository is public) go to reports/ for upload.

Later: python tools/lib/server_survey.py --show <backup.json.gz> [host]   (no Tango needed)
Nothing is written to any device or to the Tango database.
"""
import argparse
import datetime
import glob
import gzip
import json
import os
import re
import shutil
import socket
import subprocess
import time

EMAIL = re.compile(r"\b([\w.+\-])[\w.+\-]*@([\w\-]+(?:\.[\w\-]+)+)\b")
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
TOOLS = ("java", "python3", "conda", "git", "ssh", "rsync", "zenity", "mail", "sendmail", "curl", "jive", "astor",
         "atkpanel", "pogo", "panic", "ctalarms", "taurus", "fandango", "Starter", "tango_admin", "h5dump")
MODULES = ("tango", "panic", "fandango", "taurus", "numpy", "h5py", "PyQt5")
REMOTE = ("uname -sr; uptime; free -g | sed -n 2p; df -h ~ | tail -1; "
          "for t in %s; do p=$(command -v $t 2>/dev/null) && echo \"tool $t $p\"; done; "
          "ls -d ~/miniforge3/envs/* /usr/Local/miniforge3/envs/* 2>/dev/null | sed 's/^/env /'" % " ".join(TOOLS))
BACKUPS = os.environ.get("ANTARES_BACKUPS") or os.path.join(os.path.expanduser("~"), ".antares_backups")


def mask(text):
    text = EMAIL.sub(lambda m: "%s***@%s" % (m.group(1), m.group(2)), str(text))
    return IP.sub("x.x.x.x", text)


def masked(value):
    """A JSON value with every string masked."""
    if isinstance(value, dict):
        return {mask(k): masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v) for v in value]
    return mask(value) if isinstance(value, str) else value


def say(text=""):
    print(mask(text), flush=True)


def first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


def run(args, timeout=10):
    """(exit code, output) of a local command; never raises."""
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return out.returncode, (out.stdout + out.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def port_open(host, port, timeout=2.0):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def short(host):
    return str(host or "?").split(".")[0].lower()


# ---- 1. the Tango view -------------------------------------------------------------------------------------------
def tango_hosts(tango, db, log=say):
    """{host: {"servers": {server: [classes]}, "starter": {...}}} from the Tango database."""
    hosts = {}
    try:
        names = list(db.get_host_list("*"))
    except Exception as exc:                            # noqa: BLE001
        log("  host list not read: %s" % first_line(exc))
        names = []
    for host in sorted({short(h) for h in names if h and h.lower() != "nada"}):
        entry = hosts.setdefault(host, {"servers": {}, "starter": {}})
        for full in [h for h in names if short(h) == host]:
            try:
                servers = list(db.get_host_server_list(full))
            except Exception as exc:                    # noqa: BLE001
                entry["error"] = first_line(exc)
                continue
            for server in servers:
                try:
                    classes = sorted(set(db.get_server_class_list(server)) - {"DServer"})
                except Exception:                       # noqa: BLE001
                    classes = []
                entry["servers"][server] = classes
    for host, entry in hosts.items():
        entry["starter"] = starter(tango, host)
    return hosts


def starter(tango, host, attempts=3):
    """The Starter of a host (tango/admin/<host>), as Astor shows it: state, running and stopped servers."""
    out = {}
    for attempt in range(attempts):
        try:
            proxy = tango.DeviceProxy("tango/admin/%s" % host)
            proxy.set_timeout_millis(3000)
            out["state"] = str(proxy.state())
            for name in ("RunningServers", "StoppedServers"):
                try:
                    out[name] = sorted(proxy.read_attribute(name).value or [])
                except Exception as exc:                # noqa: BLE001
                    out[name + "_error"] = first_line(exc)
            return out
        except Exception as exc:                        # noqa: BLE001
            out = {"error": first_line(exc)}
            if "delayed" in out["error"]:               # "the last connection request was done less than 1000 ms ago"
                time.sleep(1.2)
                continue
            return out
    return out


# ---- 2. / 3. the hosts themselves ---------------------------------------------------------------------------------
def probe(host):
    """Ping, ssh port, and (only without a password) a few read-only commands on the host."""
    out = {"host": host}
    code, _ = run(["ping", "-c", "1", "-W", "1", host], timeout=4)
    out["ping"] = code == 0
    out["ssh_port"] = port_open(host, 22)
    if out["ssh_port"]:
        code, text = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=no",
                          "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", host, REMOTE], timeout=20)
        out["ssh"] = "no password needed" if code == 0 else "needs a password or refused"
        if code == 0:
            out.update(parse_remote(text))
    return out


def parse_remote(text):
    lines = [l for l in text.splitlines() if l.strip()]
    tools = {l.split()[1]: l.split()[2] for l in lines if l.startswith("tool ") and len(l.split()) >= 3}
    envs = [l[4:].strip() for l in lines if l.startswith("env ")]
    other = [l for l in lines if not l.startswith(("tool ", "env "))]
    return {"system": other[:4], "tools": tools, "envs": envs}


def local():
    """This server: system, tools, Python environments with their module versions, TangoRoot jars."""
    out = {"host": short(socket.gethostname()), "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    code, text = run(["bash", "-c", REMOTE], timeout=20)
    out.update(parse_remote(text))
    out["java_version"] = run(["java", "-version"])[1].splitlines()[:1]
    envs = {}
    for folder in sorted(set(glob.glob(os.path.expanduser("~/miniforge3/envs/*"))
                             + glob.glob("/usr/Local/miniforge3/envs/*"))):
        python = os.path.join(folder, "bin", "python")
        if not os.path.exists(python):
            continue
        probe_code = ("import importlib,sys;print('python',sys.version.split()[0])\n"
                      "for m in %r:\n try:\n  x=importlib.import_module(m);print(m,getattr(x,'__version__','yes'))\n"
                      " except Exception:print(m,'-')"
                      % (MODULES,))
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH")}
        try:
            result = subprocess.run([python, "-c", probe_code], capture_output=True, text=True, timeout=60, env=env,
                                    stdin=subprocess.DEVNULL)
            envs[folder] = dict(l.split(" ", 1) for l in result.stdout.splitlines() if " " in l)
        except (OSError, subprocess.SubprocessError) as exc:
            envs[folder] = {"error": str(exc)}
    out["python_envs"] = envs
    jars, seen = [], set()
    for root in filter(None, [os.environ.get("TANGO_ROOT"), "/usr/Local/tango-root", "/usr/Local/TangoRoot",
                              os.path.expanduser("~/TangoRoot"), "/opt/tango-root"]):
        for path in sorted(glob.glob(os.path.join(root, "share", "java", "*.jar"))):
            if re.search(r"jive|astor|atk|pogo|panic", os.path.basename(path), re.I) \
                    and os.path.realpath(path) not in seen:     # one folder under two names (a link): once
                seen.add(os.path.realpath(path))
                jars.append(os.path.basename(path))
    out["tango_jars"] = jars
    return out


# ---- 4. the alarm configuration (PANIC) ---------------------------------------------------------------------------
def alarm_config(tango, db):
    """Every PyAlarm device's properties, the class properties and the free properties PANIC.* (full: the backup)."""
    out = {"devices": {}, "class": {}, "panic": {}}
    try:
        names = list(db.get_device_exported_for_class("PyAlarm")) or []
    except Exception:                                   # noqa: BLE001
        names = []
    try:
        names += [n for n in db.get_device_name("*", "PyAlarm") if n not in names]
    except Exception:                                   # noqa: BLE001
        pass
    try:                                                # every device of every PyAlarm/* server (one not exported)
        for server in db.get_server_list("PyAlarm/*"):
            pairs = list(db.get_device_class_list(server))
            names += [pairs[i] for i in range(0, len(pairs) - 1, 2) if pairs[i + 1] == "PyAlarm"]
    except Exception:                                   # noqa: BLE001
        pass
    for name in sorted({n.upper(): n for n in names}.values(), key=str.lower):
        try:
            keys = list(db.get_device_property_list(name, "*"))
            out["devices"][name] = {k: list(v) for k, v in db.get_device_property(name, keys).items()}
            info = db.get_device_info(name)
            out["devices"][name]["__server__"] = [getattr(info, "ds_full_name", ""), getattr(info, "host", "")]
        except Exception as exc:                        # noqa: BLE001
            out["devices"][name] = {"__error__": [first_line(exc)]}
    try:
        keys = list(db.get_class_property_list("PyAlarm"))
        out["class"] = {k: list(v) for k, v in db.get_class_property("PyAlarm", keys).items()}
    except Exception as exc:                            # noqa: BLE001
        out["class"] = {"__error__": [first_line(exc)]}
    try:
        keys = list(db.get_object_property_list("PANIC", "*"))
        out["panic"] = {k: list(v) for k, v in db.get_property("PANIC", keys).items()}
    except Exception as exc:                            # noqa: BLE001
        out["panic"] = {"__error__": [first_line(exc)]}
    return out


# ---- the report ---------------------------------------------------------------------------------------------------
def report(survey, log=say):
    log("\n=== 1. Hosts of the Tango database (%d): what runs where" % len(survey["hosts"]))
    for host, entry in sorted(survey["hosts"].items()):
        net = survey["network"].get(host, {})
        start = entry.get("starter", {})
        classes = sorted({c for cs in entry["servers"].values() for c in cs})
        log("\n--- %s  ping %s, ssh port %s%s" % (host, "yes" if net.get("ping") else "NO",
                                                 "open" if net.get("ssh_port") else "closed",
                                                 (", ssh: " + net["ssh"]) if net.get("ssh") else ""))
        log("  Starter: %s" % (start.get("state") or start.get("error") or "-"))
        if start.get("StoppedServers"):
            log("  STOPPED servers: %s" % ", ".join(start["StoppedServers"]))
        log("  %d device servers, classes: %s" % (len(entry["servers"]), ", ".join(classes[:30])
                                                  + (" ..." if len(classes) > 30 else "")))
        if net.get("system"):
            log("  system: %s" % " | ".join(net["system"]))
            log("  tools: %s" % (", ".join(sorted(net.get("tools", {}))) or "-"))
    log("\n=== 2. This server (%s)" % survey["local"]["host"])
    for line in survey["local"].get("system", []):
        log("  %s" % line)
    log("  java: %s" % " ".join(survey["local"].get("java_version") or ["-"]))
    log("  tools in the PATH: %s" % (", ".join("%s (%s)" % kv for kv in sorted(survey["local"]["tools"].items()))
                                     or "-"))
    log("  TangoRoot jars: %s" % (", ".join(survey["local"]["tango_jars"]) or "none found"))
    for folder, modules in sorted(survey["local"]["python_envs"].items()):
        log("  env %s: %s" % (folder, ", ".join("%s %s" % kv for kv in sorted(modules.items()))))
    alarms = survey.get("alarms", {})
    log("\n=== 3. Alarm configuration saved (PANIC): %d PyAlarm devices, %d class properties, %d PANIC properties"
        % (len(alarms.get("devices", {})), len(alarms.get("class", {})), len(alarms.get("panic", {}))))
    for name, props in sorted(alarms.get("devices", {}).items()):
        log("  %s: %d properties, %d alarms" % (name, len(props), len(props.get("AlarmList", []))))


def show(path, host=None):
    """Offline: the summary of a backup (or a report copy), or everything about one host."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        survey = json.load(fh)
    if host:
        host = short(host)
        print(json.dumps({"tango": survey["hosts"].get(host), "network": survey["network"].get(host),
                          "local": survey["local"] if survey["local"]["host"] == host else None},
                         indent=1, default=str))
        return 0
    report(survey, log=print)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--show", help="a backup or report .json.gz: print it (offline)")
    parser.add_argument("host", nargs="?", help="with --show: one host")
    parser.add_argument("--reports", default=os.environ.get("ANTARES_REPORTS") or "reports")
    parser.add_argument("--no-ssh", action="store_true", help="ping and port only")
    args = parser.parse_args(argv)
    if args.show:
        return show(args.show, args.host)
    try:
        import tango
    except ImportError as exc:
        print("PyTango is not available here (%s): run this on srv11 / srv12 (tools/test_servers.sh)." % exc)
        return 0
    start = time.time()
    db = tango.Database()
    say("=== Reading the Tango database and the Starters ...")
    hosts = tango_hosts(tango, db)
    for name in ("srv11", "srv12"):                     # ours, even without a device server
        hosts.setdefault(name, {"servers": {}, "starter": {}})
    say("=== Ping / ssh of %d hosts ..." % len(hosts))
    network = {}
    for host in sorted(hosts):
        if host == short(socket.gethostname()):
            network[host] = {"host": host, "ping": True, "ssh_port": True, "ssh": "this server"}
            continue
        network[host] = probe(host) if not args.no_ssh else {"host": host, "ping": run(
            ["ping", "-c", "1", "-W", "1", host], timeout=4)[0] == 0, "ssh_port": port_open(host, 22)}
    survey = {"time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "by": short(socket.gethostname()),
              "tango_host": os.environ.get("TANGO_HOST", ""), "hosts": hosts, "network": network,
              "local": local(), "alarms": alarm_config(tango, db)}
    survey["seconds"] = round(time.time() - start, 1)
    report(survey)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    os.makedirs(BACKUPS, exist_ok=True)
    os.chmod(BACKUPS, 0o700)
    full = os.path.join(BACKUPS, "server_survey_%s_%s.json.gz" % (survey["by"], stamp))
    with gzip.open(full, "wt", encoding="utf-8") as fh:
        json.dump(survey, fh, indent=1, default=str)
    os.chmod(full, 0o600)
    alarms = os.path.join(BACKUPS, "alarm_config_%s.json" % stamp)
    with open(alarms, "w", encoding="utf-8") as fh:
        json.dump(survey["alarms"], fh, indent=1)
    os.chmod(alarms, 0o600)
    os.makedirs(args.reports, exist_ok=True)
    public = os.path.join(args.reports, "server_survey_%s_%s.json.gz" % (survey["by"], stamp))
    with gzip.open(public, "wt", encoding="utf-8") as fh:
        json.dump(masked(survey), fh, indent=1, default=str)
    say("\n=== Backup")
    print("  full (private, not for the repository): %s" % full)
    print("  alarm configuration alone (to put an alarm back after an edit): %s" % alarms)
    print("  masked copy to upload: %s" % public)
    print("  later: python tools/lib/server_survey.py --show <file> [host]")
    total = shutil.disk_usage(BACKUPS)
    print("  %s: %.1f GB free" % (BACKUPS, total.free / 1e9))
    print("\nsurvey: %d hosts, %.0f s" % (len(hosts), survey["seconds"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
