"""Server test: where the data work is done, and what it costs srv11 (tests/scan_tests/Test_Resources.sh).

Question of the owner (2026-11-30): writing the NeXus files from Data acquisition loads srv11 (memory, CPU), while the
data recorder of the SOLEIL chain worked on its own server (srv5?). Can the heavy data work move to srv5? This test
only MEASURES (nothing of the programs is changed, nothing is sent to Tango):

    1. srv11 now: memory (total, available, swap), CPUs, load
    2. which host runs each data device (Tango database, read only): the MBS analyser, the RecordingManager, the
       TangoRecorder (the data recorder), the FileTransfer, the ScanServer -> where did the recorder's work happen?
    3. the folders: how /nfs/srv5 and /nfs/ruche-antares are mounted (options from /proc/mounts)
    4. writing speed: a test file of ANTARES_RESOURCE_MB (default 50) MB written, synced and removed, in srv11's
       /tmp and in the srv5 data folder of the project (NFS): what one cut costs on each
    5. a simulated scan in this process: memory before / after / peak, time per point given to the NeXus writer,
       per point written (the background thread), the size of a cut
    6. can this account run programs on srv5? ssh with a key only (BatchMode, 5 s): hostname, CPUs, memory, Python,
       conda. Nothing is installed or started there.
ANTARES_TEST_SIMULATE=1: the simulation backend; parts 2, 4 (srv5) and 6 are skipped.
"""
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.getcwd())
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
MB = int(os.environ.get("ANTARES_RESOURCE_MB", "50"))
DEVICES = [("MBS analyser", "i12-m-cx1/ex/mbs"), ("RecordingManager", "storage/management/recordingmanager.1"),
           ("TangoRecorder (data recorder)", "storage/recorder/tangorecorder.1"),
           ("FileTransfer", "storage/postacq/filetransfer.1"), ("NexusExtractor", "storage/postacq/nexusextractor.1"),
           ("ProjectManager", "storage/management/projectmanager.1"), ("ScanServer", "i12-m-c00/ex/scan.1")]


def section(title):
    print("\n=== %s" % title, flush=True)


def meminfo():
    out = {}
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                key, value = line.split(":", 1)
                out[key] = int(value.split()[0]) / 1024.0        # MB
    except OSError:
        pass
    return out


def rss_mb():
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    return float("nan")


def peak_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def write_speed(folder, mb):
    """(seconds to write + fsync `mb` MB, MB/s) in `folder`; the file is removed."""
    path = os.path.join(folder, "._antares_speed_test_%d" % os.getpid())
    block = os.urandom(1 << 20)
    start = time.time()
    try:
        with open(path, "wb") as fh:
            for _ in range(mb):
                fh.write(block)
            fh.flush()
            os.fsync(fh.fileno())
        seconds = time.time() - start
        return seconds, mb / seconds if seconds > 0 else float("inf")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def main():
    section("1. srv11 now (%s)" % os.uname().nodename)
    m = meminfo()
    print("memory %.0f MB, available %.0f MB, swap used %.0f of %.0f MB; %d CPU(s); load %s" % (
        m.get("MemTotal", 0), m.get("MemAvailable", 0), m.get("SwapTotal", 0) - m.get("SwapFree", 0),
        m.get("SwapTotal", 0), os.cpu_count() or 0, " ".join(open("/proc/loadavg").read().split()[:3])
        if os.path.exists("/proc/loadavg") else "?"))
    try:
        top = subprocess.run(["ps", "-eo", "rss,pcpu,comm", "--sort=-rss"], capture_output=True, text=True,
                             timeout=10).stdout.splitlines()[:9]
        print("largest processes (RSS kB, %CPU, name):\n  " + "\n  ".join(top))
    except Exception as exc:                            # noqa: BLE001
        print("ps: %s" % exc)

    from acquisition import engine, ruche_link
    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from ui.app import _load_data
    settings = settings_module.load(["--simulate" if SIMULATE else "--tango", "--read-only"])
    gateway = make_gateway(settings, _load_data())
    config = engine.ScanManager(gateway).config

    section("2. Which host runs each data device (Tango database, read only)")
    if SIMULATE:
        print("(simulation: not read)")
    else:
        try:
            import tango
            db = tango.Database()
            for label, device in DEVICES:
                try:
                    info = db.get_device_info(device)
                    server = info.ds_full_name
                    host = db.get_server_info(server).host if server else "?"
                    print("  %-30s %-42s server %-40s host %s" % (label, device, server, host))
                except Exception as exc:                # noqa: BLE001
                    print("  %-30s %-42s NOT FOUND (%s)" % (label, device, str(exc).strip().splitlines()[0][:100]))
        except Exception as exc:                        # noqa: BLE001
            print("Tango database not read: %s" % exc)

    section("3. Mounts of the data folders (/proc/mounts)")
    try:
        lines = [l.strip() for l in open("/proc/mounts") if "srv5" in l or "ruche" in l]
        print("\n".join("  " + l for l in lines) or "  (no mount of srv5 or ruche on this computer)")
    except OSError as exc:
        print("  %s" % exc)

    section("4. Writing speed (%d MB written, synced, removed)" % MB)
    spool = ruche_link.SPOOL_ROOT                       # where a proposal's file is written first (staging)
    ruche = os.path.join(ruche_link.SOLEIL_ROOT, "com-antares")     # where com-antares files are written
    for label, folder in (("srv11 local /tmp", tempfile.gettempdir()), ("srv5 spool (NFS)", spool),
                          ("Ruche com-antares (NFS)", ruche)):
        if not folder or not os.path.isdir(folder) or (SIMULATE and "NFS" in label):
            print("  %-24s %s: not reachable" % (label, folder or "?"))
            continue
        try:
            seconds, speed = write_speed(folder, MB)
            print("  %-24s %s: %.2f s, %.0f MB/s" % (label, folder, seconds, speed))
        except OSError as exc:
            print("  %-24s %s: NOT written (%s)" % (label, folder, exc))

    section("5. A simulated scan in this process (memory and time of the NeXus writing)")
    from acquisition import nexus_file
    import numpy as np
    folder = tempfile.mkdtemp(prefix="antares_resource_")
    try:
        cut = np.random.randint(0, 1000, size=(800, 1000)).astype(np.int32)      # 800 slices x 1000 channels
        print("one cut 800 x 1000 int32: %.1f MB" % (cut.nbytes / 1e6))

        class Step(object):
            id, title = "map_cut", "Map/Cut Scan"
        before, start = rss_mb(), time.time()
        writer = nexus_file.NexusFile(config, folder, "RESOURCE")
        writer.begin(Step(), {}, {})
        handed = []
        for k in range(1, 21):
            t = time.time()
            writer.point(k, {"x": float(k), "region": 1, "image": cut, "energies": [90.0, 0.01, 1000],
                             "angles": [-15.0, 0.0375, 800]})
            handed.append(time.time() - t)
        writer.wait()
        total = time.time() - start
        writer.end("finished", "")
        size = os.path.getsize(writer.path) / 1e6
        print("20 points: handed to the writer in %.1f ms each (the scan's cost), all written after %.2f s "
              "(%.0f ms per point, background thread); file %.1f MB (gzip level 4)" % (
                  1000 * sum(handed) / len(handed), total, 1000 * total / 20, size))
        print("memory of this process: %.0f MB before, %.0f MB after, peak %.0f MB" % (before, rss_mb(), peak_mb()))
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    section("6. Can this account run programs on srv5? (ssh with a key only, nothing started)")
    if SIMULATE:
        print("(simulation: not tried)")
    else:
        for host in ("srv5", "srv5.antares", "srv5.synchrotron-soleil.fr"):
            try:
                out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host,
                                      "hostname; nproc; free -m | head -2; python3 --version; "
                                      "ls -d /usr/Local/miniforge3 2>/dev/null || echo no-miniforge"],
                                     capture_output=True, text=True, timeout=20)
                text = (out.stdout + out.stderr).strip().replace("\n", " | ")
                print("  %-30s exit %d: %s" % (host, out.returncode, text[:400]))
                if out.returncode == 0:
                    break
            except Exception as exc:                    # noqa: BLE001
                print("  %-30s %s" % (host, exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
