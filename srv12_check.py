#!/usr/bin/env python3
"""What srv12 offers to the Python version of ANTARES and the Beamtime Assistant.

Run it on srv12, as the user that will run the programs, with the Python that
will run them, and send back the whole output:

    python srv12_check.py > srv12_report.txt 2>&1
    python srv12_check.py --data /path/to/the/data/folder --llm host:port

It only reads.  It installs nothing, writes no file (unless its output is
redirected), and on Tango it only pings devices, reads their State, one
attribute and their access level; nothing is written or sent to a device.

Python 3.6, standard library only.
"""
import argparse
import os
import platform
import shutil
import socket
import subprocess
import sys
import time

# Read-only probes: devices of ANTARES Python Control's configuration.
DEVICES = [
    ("ans/ca/machinestatus", None),
    ("i12-m-c00/ex/beamlineenergy", None),
    ("i12-m-c04/op/mono1", None),
    ("i12-m-cx1/ex/sample-mt_st", "position"),
    ("i12-m-cx1/ex/sample-mt_srz", "position"),
    ("i12-m-cx1/ex/pi", None),
    ("i12-m-cx1/op/zp-mt_zs", "position"),
    ("i12-m-cx1/ex/scienta", None),
    ("i12-m-cx1/ex/mbs", None),
    ("i12-m-c00/ex/scan.1", None),
    ("storage/recorder/tangorecorder.1", None),
    ("tdl-i12-m/vi/tdl.1", None),
]

MODULES = ["numpy", "scipy", "matplotlib", "tkinter", "PyQt5", "PyQt5.QtCore", "pyqtgraph",
           "h5py", "PIL", "tango", "PyTango", "psutil", "packaging", "reportlab", "pytest"]

QT_LIBS = ["libxcb-xinerama", "libxcb-icccm", "libxcb-image", "libxcb-keysyms", "libxcb-randr",
           "libxcb-render-util", "libxcb-shape", "libxcb-xkb", "libxkbcommon-x11", "libxkbcommon",
           "libfontconfig", "libfreetype", "libGL.so", "libEGL", "libdbus-1", "libX11-xcb"]


def section(title):
    print("\n==== %s %s" % (title, "=" * max(0, 70 - len(title))))


def run(cmd, timeout=20):
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=timeout,
                                      universal_newlines=True, shell=isinstance(cmd, str))
        return out.strip()
    except FileNotFoundError:
        return "(not found)"
    except subprocess.CalledProcessError as exc:
        return "(exit %s) %s" % (exc.returncode, (exc.output or "").strip())
    except Exception as exc:
        return "(%s: %s)" % (type(exc).__name__, exc)


def gb(n):
    return "%.1f GB" % (n / 1e9)


def system():
    section("System")
    print("host:", socket.gethostname(), " user:", os.environ.get("USER") or os.environ.get("LOGNAME"))
    print("platform:", platform.platform())
    print("libc:", "%s %s" % platform.libc_ver())
    if os.path.exists("/etc/os-release"):
        for line in open("/etc/os-release"):
            if line.startswith(("PRETTY_NAME", "VERSION_ID")):
                print("os-release:", line.strip())
    print("cpus:", os.cpu_count())
    try:
        mem = dict(l.split(":", 1) for l in open("/proc/meminfo"))
        print("memory: total %s, available %s" % (mem["MemTotal"].strip(), mem.get("MemAvailable", "?").strip()))
    except Exception as exc:
        print("memory: ?", exc)
    for path in sorted({os.path.expanduser("~"), os.getcwd(), "/tmp"}):
        try:
            u = shutil.disk_usage(path)
            print("disk %-30s free %s of %s, writable: %s" % (path, gb(u.free), gb(u.total), os.access(path, os.W_OK)))
        except Exception as exc:
            print("disk %s: %s" % (path, exc))
    print("home quota:", run("quota -s 2>/dev/null | tail -n 3") or "(no quota command / no quota)")
    print("GPU:", run("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader") )


def python():
    section("Python")
    print("this python:", sys.executable, sys.version.replace("\n", " "))
    print("prefix:", sys.prefix)
    import site
    try:
        print("user site:", site.getusersitepackages(), " enabled:", site.ENABLE_USER_SITE)
    except Exception as exc:
        print("user site: ?", exc)
    for p in sys.path:
        if p.endswith("site-packages"):
            print("site-packages:", p, " writable:", os.access(p, os.W_OK))
    print("other pythons:")
    print(run("(which -a python python3 python3.6 python3.7 python3.8 python3.9 python3.10 python3.11 python3.12 "
              "conda mamba micromamba 2>/dev/null; ls -d /usr/bin/python3* /usr/local/bin/python3* "
              "/opt/*/bin/python3* 2>/dev/null) | xargs -n1 readlink -f | sort -u"))
    print("conda envs:", run("conda env list 2>/dev/null") or "(none)")
    print("pip:", run([sys.executable, "-m", "pip", "--version"]))
    print("pip config:", run([sys.executable, "-m", "pip", "config", "list"]) or "(none)")
    print("git:", run(["git", "--version"]))
    print("java:", " | ".join(l for l in run(["java", "-version"]).splitlines() if not l.startswith("Picked up")))


def modules():
    section("Modules")
    for name in MODULES:
        try:
            mod = __import__(name)
            for part in name.split(".")[1:]:
                mod = getattr(mod, part)
            ver = getattr(mod, "__version__", None)
            if name == "tkinter":
                ver = "Tk %s" % mod.TkVersion
            if name == "PyQt5.QtCore":
                ver = "Qt %s, PyQt %s" % (mod.QT_VERSION_STR, mod.PYQT_VERSION_STR)
            print("%-14s %-24s %s" % (name, ver or "(no __version__)", getattr(mod, "__file__", "")))
        except Exception as exc:
            print("%-14s MISSING  (%s: %s)" % (name, type(exc).__name__, str(exc).splitlines()[0] if str(exc) else ""))
    print("\npip list:")
    print(run([sys.executable, "-m", "pip", "list", "--format=freeze"], timeout=60))


def display():
    section("Display / Qt runtime libraries")
    for k in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "XDG_SESSION_TYPE", "QT_QPA_PLATFORM"):
        print("%s=%s" % (k, os.environ.get(k, "")))
    print("NoMachine / VNC:", run("ps -eo comm | grep -iE 'nxnode|nxserver|vnc|x2go' | sort -u") or "(none seen)")
    libs = run("ldconfig -p 2>/dev/null || /sbin/ldconfig -p")
    for lib in QT_LIBS:
        print("%-22s %s" % (lib, "found" if lib in libs else "NOT FOUND"))
    if os.environ.get("DISPLAY"):
        print("xdpyinfo:", run("xdpyinfo 2>/dev/null | grep -E 'dimensions|depth of root'") or "(xdpyinfo missing)")


def network(llm):
    section("Network")
    for url in ("https://pypi.org/simple/pip/", "https://github.com", "https://conda.anaconda.org"):
        print("%-35s %s" % (url, probe_url(url)))
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "no_proxy"):
        if os.environ.get(var):
            print("%s=%s" % (var, os.environ[var]))
    if llm:
        host, _, port = llm.rpartition(":")
        print("LLM server %s: %s" % (llm, tcp(host, int(port))))
        print("  /v1/models:", probe_url("http://%s/v1/models" % llm))


def probe_url(url):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            return "reachable (HTTP %s)" % r.status
    except Exception as exc:
        return "NOT reachable (%s)" % (getattr(exc, "reason", None) or exc)


def tcp(host, port, timeout=3):
    t = time.time()
    try:
        s = socket.create_connection((host, port), timeout)
        s.close()
        return "open (%.0f ms)" % ((time.time() - t) * 1000)
    except Exception as exc:
        return "NOT reachable (%s)" % exc


def tango_check():
    section("Tango")
    host = os.environ.get("TANGO_HOST", "")
    print("TANGO_HOST=%s" % host)
    for k in ("TANGO_ROOT", "TANGOROOT", "ORBendPoint", "ORBnativeCharCodeSet", "LD_LIBRARY_PATH"):
        if os.environ.get(k):
            print("%s=%s" % (k, os.environ[k]))
    for h in [x for x in host.split(",") if ":" in x]:
        name, port = h.strip().rsplit(":", 1)
        print("database %s: %s" % (h.strip(), tcp(name, int(port))))
    print("tango tools:", run("which jive astor atkpanel atkmoni tango_admin 2>/dev/null") or "(none on PATH)")
    print("tango_admin --ping-database:", run("tango_admin --ping-database 5 2>&1; echo exit=$?"))
    tango = None
    for name in ("tango", "PyTango"):
        try:
            tango = __import__(name)
            break
        except Exception as exc:
            print("import %s: %s" % (name, exc))
    if tango is None:
        print("PyTango is not installed for this Python: nothing more to check.")
        return
    print("PyTango", getattr(tango, "__version__", "?"), "file", tango.__file__)
    try:
        print("cppTango", tango.constants.TgLibVers)
    except Exception:
        pass
    try:
        db = tango.Database()
        print("Database:", db.get_db_host(), db.get_db_port())
        print("  info:", " | ".join(db.get_info().splitlines()[:4]))
        print("  i12 devices:", len(db.get_device_exported("i12*")))
    except Exception as exc:
        print("Database: FAILED", short(exc))
        return
    for dev, attr in DEVICES:
        t = time.time()
        try:
            p = tango.DeviceProxy(dev)
            p.set_timeout_millis(3000)
            ping = p.ping()
            info = p.info()
            line = "ping %d us, State %s, server %s on %s, access %s" % (
                ping, p.state(), info.server_id, info.server_host, p.get_access_control())
            if attr:
                line += ", %s = %s" % (attr, p.read_attribute(attr).value)
            print("  %-36s %s" % (dev, line))
        except Exception as exc:
            print("  %-36s FAILED after %.1f s: %s" % (dev, time.time() - t, short(exc)))


def short(exc):
    try:
        return "%s: %s" % (exc.args[0].reason, exc.args[0].desc.strip().splitlines()[0])
    except Exception:
        return "%s: %s" % (type(exc).__name__, str(exc).strip().splitlines()[0] if str(exc).strip() else "")


def data_folder(path):
    section("Data folder")
    if not path:
        print("(not given: --data /path/to/the/beamtime/data)")
        return
    print(path, "exists:", os.path.isdir(path), " readable:", os.access(path, os.R_OK),
          " writable:", os.access(path, os.W_OK))
    print(run("df -h %s; mount | grep -F \"$(df -P %s | tail -1 | awk '{print $1}')\"" % (path, path)))
    try:
        names = sorted(os.listdir(path))[-15:]
        for n in names:
            p = os.path.join(path, n)
            print("  %-50s %s" % (n, "dir" if os.path.isdir(p) else "%.1f MB" % (os.path.getsize(p) / 1e6)))
    except Exception as exc:
        print("listing failed:", exc)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", help="the folder where the beamtime's data files appear")
    ap.add_argument("--llm", help="host:port of the llama.cpp / OpenAI-style model server, if any")
    args = ap.parse_args()
    print("srv12_check", time.strftime("%Y-%m-%d %H:%M:%S"))
    for step in (system, python, modules, display, lambda: network(args.llm), tango_check,
                 lambda: data_folder(args.data)):
        try:
            step()
        except Exception as exc:
            print("!! this check failed:", type(exc).__name__, exc)


if __name__ == "__main__":
    main()
