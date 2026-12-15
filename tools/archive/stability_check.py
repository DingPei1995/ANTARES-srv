"""Server test (2026-12-15): stability check - READ ONLY (nothing written, no command). Run by
tools/archive/test_stability.sh (done on srv12 2026-12-15, archived).

Why (owner, 2026-12-15): what happens when the communication breaks (analyser or motor lost during a scan, the
project's server lost while a file is written), whether Python Control and COOX disturb each other (the PREVAC
stage of the preparation chamber stopped once while COOX moved it and Python Control was opened), and whether the
commands can overload a device. The program was made more tolerant (acquisition/comm.py, nexus_file.py rescue,
poller serial groups); this test collects what only the servers can tell:

  1. Did Python Control (or the Beamtime Assistant) ever SEND anything to the PREVAC devices? The operations logs of
     the last week (operation_logs/ of the repository, and each program's logs/), every SENT / EMERGENCY line.
  2. The Tango side of the devices that matter: device server, class, host (devices of one server usually share
     one controller), state, ping, and the Tango POLLING of each attribute (polled attributes are served from the
     server's cache, not from the controller).
  3. Reading time: 20 reads of State + position one after the other, then 5 readers at once (as several programs
     reading the same controller): median / slowest / failed. Skipped for a device that is MOVING (nothing is ever
     added to a move in progress). The analyser image (Image32): 3 reads, only when the analyser is STANDBY.
  4. The network disks: mount options (hard / soft, timeo, retrans) of /nfs/ruche-antares, /nfs/srv5 and the home
     folder; how long a stat of each takes; where a rescue file would go (nexus_file.rescue_folders).

Nothing is written to any device; no command is sent.
"""
import glob
import json
import re
import os
import statistics
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))                  # tools/archive -> the repository
PC = os.path.join(REPO, "programs", "python_control")
PREVAC = ["i12-m-cx1/prep/prevac_mt_x", "i12-m-cx1/prep/prevac_mt_y", "i12-m-cx1/prep/prevac_mt_z",
          "i12-m-cx1/prep/prevac_mt_r1", "i12-m-cx1/prep/prevac-statecomposer"]
OTHERS = ["i12-m-cx1/ex/sample-mt_sn", "i12-m-cx1/ex/sample-mt_st", "i12-m-cx1/ex/pi", "i12-m-cx1/ex/mbs"]
# a folder INSIDE each automounted share (autofs mounts it when it is reached; its top folder alone is not enough)
DISKS = ["/nfs/ruche-antares/antares-soleil", "/nfs/srv5/spool1/tangorecorder", os.path.expanduser("~")]
ADDRESS = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")          # IP addresses are masked (the repository is public)


def section(title):
    print("\n=== %s" % title)


def operations_logs():
    section("1. What Python Control / the Beamtime Assistant SENT to the PREVAC devices (operations logs, last week)")
    folders = [os.environ.get("ANTARES_OPERATION_LOGS") or os.path.join(REPO, "operation_logs"),
               os.path.join(PC, "logs", "operations"), os.path.join(PC, "logs")]
    files = []
    for folder in folders:
        files += sorted(glob.glob(os.path.join(folder, "operations_*.log")))
    if not files:                                       # actions.log holds the same lines: only when no day file
        files = [f for f in glob.glob(os.path.join(PC, "logs", "actions.log*")) if os.path.isfile(f)]
    if not files:
        print("no operations log found in %s" % ", ".join(folders))
        return
    sent = prevac = 0
    for path in files:
        try:
            lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
        except OSError as exc:
            print("%s: not read (%s)" % (path, exc))
            continue
        acts = [l for l in lines if " SENT " in l or "EMERGENCY" in l or " FAILED " in l]
        hits = [l for l in acts if "prevac" in l.lower() or "prep/" in l.lower()]
        sent += len(acts)
        prevac += len(hits)
        print("%s: %d lines, %d sent/failed/emergency, %d to the preparation chamber" % (path, len(lines), len(acts),
                                                                                        len(hits)))
        for line in hits[-40:]:
            print("    %s" % line[:300])
    print("TOTAL: %d actions logged, %d of them to the preparation chamber (PREVAC)" % (sent, prevac))
    if not prevac:
        print("=> Python Control did not send anything to the PREVAC devices in these logs: a stop of the stage was"
              " not a command of this program.")


def timed(call):
    start = time.time()
    try:
        call()
        return time.time() - start, None
    except Exception as exc:                            # noqa: BLE001
        return time.time() - start, " ".join(str(exc).split())[:160]


def stats(values):
    if not values:
        return "no answer"
    return "median %.1f ms, slowest %.1f ms" % (statistics.median(values) * 1e3, max(values) * 1e3)


def tango_devices():
    try:
        import tango
    except ImportError as exc:
        section("2-3. Tango")
        print("PyTango not available: %s" % exc)
        return
    section("2. The devices: server, host, state, polling")
    db = tango.Database()
    servers = {}
    for name in PREVAC + OTHERS:
        print("\n--- %s" % name)
        try:
            info = db.get_device_info(name)
            print("class %s, server %s, host %s, exported %s" % (info.class_name, info.ds_full_name, info.host,
                                                                 bool(info.exported)))
            servers.setdefault(info.ds_full_name, []).append(name)
        except Exception as exc:                        # noqa: BLE001
            print("database: %s" % " ".join(str(exc).split())[:200])
        try:
            proxy = tango.DeviceProxy(name)
            proxy.set_timeout_millis(3000)
            print("state %s, ping %d us" % (proxy.state(), proxy.ping()))
            polled = proxy.polling_status()
            print("Tango polling: %s" % ("none (every read goes to the device)" if not polled else ""))
            for block in polled:
                lines = [l.strip() for l in str(block).splitlines() if l.strip()]
                print("    " + " | ".join(lines[:3]))
        except Exception as exc:                        # noqa: BLE001
            print("not reached: %s" % " ".join(str(exc).split())[:200])
    print("\nDevices per device server (one server usually = one controller):")
    for server, names in sorted(servers.items()):
        try:
            all_devices = list(db.get_device_class_list(server))[::2]
        except Exception:                               # noqa: BLE001
            all_devices = []
        print("  %s: %s%s" % (server, ", ".join(names), "  (the server has %d devices)" % len(all_devices)
                              if all_devices else ""))

    section("3. Reading time (read only; a MOVING device is skipped)")
    for name in PREVAC + OTHERS[:2]:
        try:
            proxy = tango.DeviceProxy(name)
            proxy.set_timeout_millis(3000)
            state = str(proxy.state())
        except Exception as exc:                        # noqa: BLE001
            print("%s: not reached (%s)" % (name, " ".join(str(exc).split())[:120]))
            continue
        if state in ("MOVING", "RUNNING"):
            print("%s: %s now - skipped (nothing is added to a move in progress)" % (name, state))
            continue
        attribute = "position" if "statecomposer" not in name else None

        def one():
            proxy.state()
            if attribute:
                proxy.read_attribute(attribute)
        times, errors = [], []
        for _ in range(20):
            t, e = timed(one)
            (errors if e else times).append(e or t)
            time.sleep(0.05)
        print("%s one reader: %s, %d failed%s" % (name, stats(times), len(errors), (": " + errors[0]) if errors else ""))
        para, perr = [], []

        def reader():
            p = tango.DeviceProxy(name)
            p.set_timeout_millis(3000)
            for _ in range(10):
                t, e = timed(lambda: (p.state(), p.read_attribute(attribute) if attribute else None))
                (perr if e else para).append(e or t)
        threads = [threading.Thread(target=reader) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        print("%s five readers at once: %s, %d failed%s" % (name, stats(para), len(perr),
                                                            (": " + perr[0]) if perr else ""))
    try:
        mbs = tango.DeviceProxy("i12-m-cx1/ex/mbs")
        mbs.set_timeout_millis(10000)
        state = str(mbs.state())
        if state != "STANDBY":
            print("analyser i12-m-cx1/ex/mbs: %s - Image32 not read" % state)
        else:
            times = []
            for _ in range(3):
                t, e = timed(lambda: mbs.read_attribute("Image32"))
                times.append("%.0f ms%s" % (t * 1e3, " FAILED " + e if e else ""))
            print("analyser Image32 (whole image), 3 reads with a 10 s timeout: %s (Python Control's timeout: "
                  "timeout_ms of config/settings.json, 3000 ms)" % ", ".join(times))
    except Exception as exc:                            # noqa: BLE001
        print("analyser not reached: %s" % " ".join(str(exc).split())[:200])


def stat_time(path, timeout_s=10.0):
    out = {}

    def probe():
        start = time.time()
        try:
            os.stat(path)
            out["t"] = time.time() - start
        except OSError as exc:
            out["e"] = str(exc)
    thread = threading.Thread(target=probe, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return "NO ANSWER in %g s" % timeout_s
    return ("%.1f ms" % (out["t"] * 1e3)) if "t" in out else "error: %s" % out.get("e")


def disks():
    section("4. Network disks: mount options and answer time")
    try:
        mounts = [l.split() for l in open("/proc/mounts").read().splitlines()]
    except OSError:
        mounts = []
    for path in DISKS + [os.path.join(PC, "scan_results"), REPO, "/var/tmp"]:
        real = os.path.realpath(path)
        best = None
        for m in mounts:
            if len(m) > 3 and (real == m[1] or real.startswith(m[1].rstrip("/") + "/")):
                if best is None or len(m[1]) > len(best[1]):
                    best = m
        where = "%s on %s (%s) options %s" % (best[1], best[0], best[2], best[3]) if best else "mount not found"
        where = ADDRESS.sub("<internal>", where)
        hard = ""
        if best and best[2].startswith("nfs"):
            hard = "  -> %s mount" % ("SOFT" if "soft" in best[3].split(",") else "HARD (a lost server blocks the "
                                                                                 "program's calls until it is back)")
        print("%s: stat %s; %s%s" % (path, stat_time(path), where, hard))
    try:
        sys.path.insert(0, PC)
        with open(os.path.join(PC, "config", "acquisition.json"), encoding="utf-8") as fh:
            config = json.load(fh)
        from acquisition import nexus_file
        print("rescue folders (nexus_file.rescue_folders, in this order): %s" % ", ".join(
            nexus_file.rescue_folders(config)))
        print("communication.grace_s %s, analyser.comm_grace_s %s, nexus_file.stall_s %s, probe_timeout_s %s" % (
            config.get("communication", {}).get("grace_s"), config.get("analyser", {}).get("comm_grace_s"),
            config.get("nexus_file", {}).get("stall_s"), config.get("nexus_file", {}).get("probe_timeout_s")))
    except Exception as exc:                            # noqa: BLE001
        print("configuration not read: %s" % exc)


def main():
    print("TANGO_HOST=%s" % os.environ.get("TANGO_HOST", "?"))
    operations_logs()
    tango_devices()
    disks()
    return 0


if __name__ == "__main__":
    sys.exit(main())
