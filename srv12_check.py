#!/usr/bin/env python3
"""What srv12 already has, for a Python 3.6 / tkinter version of ANTARES Python
Control and the Beamtime Assistant (plan B: nothing is installed on srv12).

Run it on srv12, as the user that will run the programs, from a session with a
display (ssh -X / -Y, VNC or NoMachine), and send back the whole output:

    python3 srv12_check.py --data /path/to/the/data/folder > srv12_report.txt 2>&1

Options:
    --data FOLDER    the folder where the beamtime's data files appear
    --no-window      skip the Tk / matplotlib window test (about 3 s on screen)
    --llm HOST:PORT  later, once IT allows it: the local AI (llama.cpp) server

It only reads.  It installs nothing and writes no file (unless its output is
redirected).  On Tango it only pings devices and reads their State, one
attribute and their access level; nothing is written or sent to a device.
The other Pythons found on srv12 are only asked their version and which
modules they can import.

Python 3.6 (works with later versions too), standard library only, plus
numpy / scipy / matplotlib / tkinter where they exist.
"""
import argparse
import glob
import importlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time

# ---------------------------------------------------------------------------
# What to probe
# ---------------------------------------------------------------------------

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

# Modules: what the programs need, and every GUI toolkit that might already be there.
MODULES = [
    # science
    "numpy", "scipy", "matplotlib",
    # GUI toolkits (any one already installed changes the plan)
    "tkinter", "tkinter.ttk", "Tkinter", "PyQt5", "PyQt4", "PySide", "PySide2", "PySide6", "PyQt6",
    "wx", "gi", "pyqtgraph",
    # files, images, Tango
    "h5py", "tables", "netCDF4", "PIL", "tango", "PyTango", "taurus", "sardana",
    # helpers
    "psutil", "packaging", "yaml", "requests", "pytest",
    # compiled parts of the standard library
    "_tkinter", "sqlite3", "ssl", "ctypes", "lzma", "bz2", "zlib", "multiprocessing",
    "concurrent.futures", "readline",
]

# Where Pythons hide on a SOLEIL Linux server.
PYTHON_GLOBS = ["/usr/bin/python*", "/usr/local/bin/python*", "/opt/*/bin/python*",
                "/opt/*/*/bin/python*", "/usr/Local/*/bin/python*", "/usr/Local/*/*/bin/python*",
                "~/*conda*/bin/python*", "~/*/bin/python*", "/usr/Local/*conda*/envs/*/bin/python*",
                "/opt/*conda*/envs/*/bin/python*"]

# Where a PyTango may be installed for a Python that is not on the PATH.
TANGO_GLOBS = ["/usr/lib*/python*/site-packages/%s", "/usr/lib*/python*/dist-packages/%s",
               "/usr/local/lib*/python*/site-packages/%s", "/opt/*/lib/python*/site-packages/%s",
               "/usr/Local/*/lib/python*/site-packages/%s", "/usr/Local/*/*/lib/python*/site-packages/%s",
               "/opt/*conda*/envs/*/lib/python*/site-packages/%s", "~/.local/lib/python*/site-packages/%s"]

# Java Tango tools (ATK, Jive, Astor) on Linux.
JAR_GLOBS = ["/usr/Local/*/share/java/*.jar", "/usr/Local/*/*/share/java/*.jar", "/usr/share/java/*Tango*.jar",
             "/usr/share/java/ATK*.jar", "/opt/*/share/java/*.jar", "/usr/local/share/java/*.jar"]

# Every numpy / scipy / matplotlib / standard-library name the two programs use
# ("module:attribute  programs": c = Python Control, a = Beamtime Assistant,
# including the programs it carries).  Generated from their sources, 2026-11-26.
USES = """
argparse ac | argparse:ArgumentParser ac | argparse:RawDescriptionHelpFormatter c | atexit a
atexit:register a | base64 ac | base64:b64decode a | base64:b64encode ac | collections:OrderedDict a
collections:defaultdict c | collections:deque a | concurrent.futures:ThreadPoolExecutor ac | configparser a
configparser:ConfigParser a | contextlib a | contextlib:contextmanager a | contextlib:redirect_stderr a
contextlib:redirect_stdout a | copy a | copy:copy a | copy:deepcopy a | csv ac | csv:reader a
csv:writer ac | ctypes ac | ctypes.windll.kernel32:GetCurrentProcess a
ctypes.windll.kernel32:GlobalMemoryStatusEx a | ctypes.windll.psapi:GetProcessMemoryInfo a
ctypes.windll.user32:MessageBoxW ac | ctypes.windll:kernel32 ac | ctypes.windll:psapi a
ctypes.windll:user32 ac | ctypes.wintypes:BOOL a | ctypes.wintypes:DWORD a | ctypes.wintypes:HANDLE a
ctypes.wintypes:HWND a | ctypes:CDLL a | ctypes:Structure a | ctypes:WinDLL a | ctypes:byref ac
ctypes:c_int a | ctypes:c_size_t a | ctypes:c_ulong ac | ctypes:c_ulonglong a | ctypes:c_void_p a
ctypes:create_unicode_buffer a | ctypes:sizeof a | ctypes:windll ac | ctypes:wintypes a | dataclasses a
dataclasses:asdict ac | dataclasses:dataclass ac | dataclasses:field ac | dataclasses:fields ac
dataclasses:is_dataclass a | dataclasses:replace ac | datetime a | datetime.datetime:now ac
datetime:datetime ac | difflib c | difflib:get_close_matches c | faulthandler ac | faulthandler:enable ac
fnmatch ac | fnmatch:fnmatch ac | functools a | functools:wraps a | gc a | gc:collect a | gc:disable a
gc:enable a | gc:get_count a | gc:get_threshold a | getpass ac | getpass:getuser ac | glob ac
glob:glob ac | html a | html:escape a | http.server:BaseHTTPRequestHandler c
http.server:ThreadingHTTPServer c | importlib ac | importlib.util a | importlib.util:find_spec a
importlib:import_module ac | importlib:util a | inspect ac | inspect.Parameter:VAR_KEYWORD a
inspect:Parameter a | inspect:getdoc ac | inspect:getmembers ac | inspect:isfunction ac
inspect:signature ac | io ac | io:BytesIO a | io:StringIO a | io:TextIOWrapper c | itertools a
itertools:combinations a | itertools:count a | itertools:permutations a | itertools:product a | json ac
json:JSONDecodeError ac | json:dump ac | json:dumps ac | json:load ac | json:loads ac | logging ac
logging.handlers ac | logging.handlers:RotatingFileHandler ac | logging:ERROR ac | logging:Formatter ac
logging:INFO ac | logging:basicConfig c | logging:getLogger ac | logging:handlers ac | math ac
math:atan2 a | math:ceil ac | math:cos ac | math:degrees a | math:exp ac | math:floor ac | math:hypot a
math:isfinite ac | math:log a | math:log10 ac | math:nan a | math:pi a | math:radians ac | math:sin ac
math:sqrt ac | math:tan ac | matplotlib ac | matplotlib.backends.backend_agg:FigureCanvasAgg a
matplotlib.cm a | matplotlib.cm:get_cmap a | matplotlib.figure:Figure ac | matplotlib.lines:Line2D ac
matplotlib.patches:Circle ac | matplotlib.patches:FancyArrowPatch c | matplotlib.patches:FancyBboxPatch c
matplotlib.patches:Polygon ac | matplotlib.patches:Rectangle a | matplotlib.pyplot c
matplotlib.pyplot:close c | matplotlib.pyplot:subplots c | matplotlib:colormaps a | matplotlib:use c
numpy ac | numpy.add:at a | numpy.char:decode a | numpy.fft:fft2 a | numpy.fft:fftfreq a
numpy.fft:fftshift a | numpy.linalg:LinAlgError a | numpy.linalg:det a | numpy.linalg:eigh a
numpy.linalg:inv a | numpy.linalg:lstsq a | numpy.linalg:norm ac | numpy.linalg:pinv a | numpy.linalg:qr a
numpy.linalg:solve a | numpy.linalg:svd a | numpy.maximum:reduce ac | numpy.multiply:outer a
numpy.random:default_rng a | numpy:abs ac | numpy:add a | numpy:all a | numpy:allclose a | numpy:angle a
numpy:any a | numpy:append a | numpy:apply_along_axis a | numpy:arange ac | numpy:arccos a | numpy:arcsin a
numpy:arctan a | numpy:arctan2 a | numpy:argmax ac | numpy:argmin a | numpy:argsort a | numpy:argwhere a
numpy:array ac | numpy:array_equal a | numpy:array_split a | numpy:asarray ac | numpy:ascontiguousarray ac
numpy:asfortranarray a | numpy:atleast_1d a | numpy:atleast_2d a | numpy:bool_ a | numpy:broadcast a
numpy:broadcast_to a | numpy:bytes_ a | numpy:c_ a | numpy:cbrt a | numpy:ceil a | numpy:char a
numpy:clip ac | numpy:column_stack ac | numpy:concatenate a | numpy:conj a | numpy:convolve a
numpy:cos ac | numpy:cross ac | numpy:cumsum a | numpy:deg2rad a | numpy:degrees a | numpy:diag a
numpy:diff a | numpy:dot a | numpy:dtype ac | numpy:einsum ac | numpy:empty a | numpy:empty_like a
numpy:errstate ac | numpy:exp a | numpy:eye a | numpy:fft a | numpy:fill_diagonal a | numpy:finfo a
numpy:flatnonzero a | numpy:flip a | numpy:float16 a | numpy:float32 ac | numpy:float64 a
numpy:floating a | numpy:floor a | numpy:frombuffer ac | numpy:full a | numpy:full_like ac | numpy:gcd a
numpy:generic ac | numpy:gradient a | numpy:hanning a | numpy:histogram a | numpy:hstack a | numpy:hypot a
numpy:inf a | numpy:int32 ac | numpy:int64 ac | numpy:integer a | numpy:interp a | numpy:intp ac
numpy:isclose a | numpy:isfinite ac | numpy:isinf a | numpy:isnan a | numpy:isscalar a | numpy:issubdtype a
numpy:ix_ a | numpy:linalg ac | numpy:linspace ac | numpy:load ac | numpy:log a | numpy:log10 a
numpy:max a | numpy:maximum ac | numpy:may_share_memory a | numpy:mean a | numpy:median a | numpy:memmap a
numpy:meshgrid ac | numpy:mgrid a | numpy:min a | numpy:minimum ac | numpy:mod a | numpy:moveaxis a
numpy:multiply a | numpy:nan a | numpy:nan_to_num ac | numpy:nanargmax a | numpy:nanargmin a
numpy:nanmax ac | numpy:nanmean a | numpy:nanmedian a | numpy:nanmin ac | numpy:nanpercentile a
numpy:nansum a | numpy:ndarray ac | numpy:ndim a | numpy:ndindex a | numpy:nonzero a | numpy:number a
numpy:ones a | numpy:ones_like a | numpy:outer a | numpy:pad a | numpy:percentile ac | numpy:pi ac
numpy:polyder a | numpy:polyfit a | numpy:polyval a | numpy:power a | numpy:prod a | numpy:ptp a
numpy:radians ac | numpy:random a | numpy:ravel a | numpy:real a | numpy:repeat a | numpy:rint a
numpy:roll a | numpy:roots a | numpy:round ac | numpy:save ac | numpy:savetxt a | numpy:savez_compressed a
numpy:searchsorted a | numpy:shape a | numpy:sign a | numpy:sin ac | numpy:size a | numpy:sort a
numpy:sqrt ac | numpy:squeeze a | numpy:stack a | numpy:std a | numpy:subtract a | numpy:sum a
numpy:take a | numpy:tan a | numpy:tanh a | numpy:transpose a | numpy:trapezoid a | numpy:ubyte a
numpy:uint16 a | numpy:uint8 ac | numpy:unique a | numpy:unravel_index a | numpy:vander a | numpy:vstack ac
numpy:where a | numpy:zeros ac | numpy:zeros_like a | os ac | os.environ:get ac | os.environ:pop ac
os.environ:setdefault ac | os.path:abspath ac | os.path:basename ac | os.path:dirname ac
os.path:exists ac | os.path:expanduser ac | os.path:getmtime ac | os.path:getsize ac | os.path:isabs ac
os.path:isdir a | os.path:isfile ac | os.path:join ac | os.path:normcase a | os.path:normpath ac
os.path:relpath ac | os.path:sep a | os.path:split a | os.path:splitext ac | os:PathLike a | os:W_OK a
os:access a | os:chdir ac | os:chmod ac | os:environ ac | os:fdopen ac | os:getcwd a | os:getpid ac
os:kill ac | os:listdir ac | os:makedirs ac | os:name ac | os:path ac | os:pathsep a | os:remove ac
os:replace ac | os:sep a | os:startfile ac | os:stat a | os:unlink ac | pathlib:Path ac | platform c
platform:node c | platform:platform c | platform:python_version c | platform:release c | queue ac
queue:PriorityQueue ac | queue:Queue a | random ac | random:Random ac | re ac | re:I ac | re:IGNORECASE a
re:S ac | re:compile ac | re:escape a | re:findall a | re:finditer ac | re:fullmatch a | re:match ac
re:search ac | re:split ac | re:sub ac | scipy.fft:fft2 a | scipy.fft:fftfreq a | scipy.fft:ifft2 a
scipy.interpolate:CubicSpline a | scipy.interpolate:LinearNDInterpolator a
scipy.interpolate:PchipInterpolator a | scipy.interpolate:RegularGridInterpolator a
scipy.ndimage:binary_dilation a | scipy.ndimage:convolve1d a | scipy.ndimage:distance_transform_edt a
scipy.ndimage:gaussian_filter a | scipy.ndimage:gaussian_filter1d a | scipy.ndimage:label a
scipy.ndimage:map_coordinates a | scipy.ndimage:maximum_filter a | scipy.ndimage:median_filter a
scipy.ndimage:shift a | scipy.ndimage:uniform_filter a | scipy.optimize:curve_fit a
scipy.optimize:least_squares a | scipy.optimize:lsq_linear a | scipy.optimize:minimize_scalar a
scipy.signal:find_peaks a | scipy.signal:peak_widths a | scipy.signal:savgol_filter a
scipy.spatial:ConvexHull a | scipy.spatial:HalfspaceIntersection a | scipy.spatial:QhullError a
scipy.spatial:Voronoi a | scipy.special:expit a | scipy.special:ndtr a | scipy.special:wofz a | scipy:fft a
scipy:ndimage a | scipy:optimize a | scipy:signal a | secrets ac | secrets:token_hex ac | shutil ac
shutil:copy2 a | shutil:copyfile c | shutil:rmtree a | shutil:which ac | socket ac | socket:MSG_PEEK ac
socket:create_connection ac | socket:error c | socket:gethostbyname c | socket:gethostname c
socket:timeout ac | struct ac | struct:error c | struct:pack a | struct:pack_into a | struct:unpack ac
subprocess ac | subprocess:DEVNULL ac | subprocess:PIPE c | subprocess:Popen ac | subprocess:STDOUT c
subprocess:TimeoutExpired a | subprocess:run c | sys ac | sys.executable:replace a | sys.path:append a
sys.path:insert ac | sys.platform:startswith a | sys.stderr:write a | sys.stdin:buffer c
sys.stdin:isatty c | sys.stdout:buffer c | sys.stdout:flush c | sys.version:split a | sys:__excepthook__ ac
sys:argv ac | sys:executable ac | sys:exit ac | sys:modules a | sys:path ac | sys:platform ac
sys:stderr ac | sys:stdin ac | sys:stdout ac | sys:version a | tempfile ac | tempfile:gettempdir a
tempfile:mkdtemp a | tempfile:mkstemp ac | threading ac | threading:Event ac | threading:Lock ac
threading:RLock ac | threading:Thread ac | time ac | time:localtime ac | time:monotonic a
time:perf_counter a | time:sleep ac | time:strftime ac | time:time ac | traceback ac
traceback:format_exc ac | traceback:format_exception ac | traceback:format_exception_only ac
traceback:print_exc a | types:SimpleNamespace a | typing:Callable a | typing:Optional a | urllib.error ac
urllib.error:HTTPError ac | urllib.error:URLError a | urllib.parse:parse_qs c | urllib.parse:unquote c
urllib.parse:urlparse c | urllib.request ac | urllib.request:Request ac | urllib.request:urlopen ac
urllib:error ac | urllib:request ac | uuid a | uuid:uuid4 a | warnings a | warnings:catch_warnings a
warnings:filterwarnings a | warnings:simplefilter a | warnings:warn a | weakref a | weakref:ref a
zipfile ac | zipfile:ZIP_DEFLATED ac | zipfile:ZIP_STORED a | zipfile:ZipFile ac | zipfile:is_zipfile a
zlib a | zlib:compress a | zlib:crc32 a | zlib:decompress a
"""

WINDOWS_ONLY = ("ctypes.windll", "ctypes:windll", "ctypes:WinDLL", "os:startfile")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def section(title):
    print("\n==== %s %s" % (title, "=" * max(0, 70 - len(title))))
    sys.stdout.flush()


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


def first_line(exc):
    text = str(exc).strip()
    return "%s: %s" % (type(exc).__name__, text.splitlines()[0] if text else "")


def gb(n):
    return "%.1f GB" % (n / 1e9)


def expand(patterns):
    found = []
    for pattern in patterns:
        found.extend(glob.glob(os.path.expanduser(pattern)))
    return sorted(set(found))


def tcp(host, port, timeout=3):
    t = time.time()
    try:
        s = socket.create_connection((host, port), timeout)
        s.close()
        return "open (%.0f ms)" % ((time.time() - t) * 1000)
    except Exception as exc:
        return "NOT reachable (%s)" % exc


def probe_url(url):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            return "reachable (HTTP %s)" % r.status
    except Exception as exc:
        return "NOT reachable (%s)" % (getattr(exc, "reason", None) or exc)


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def system():
    section("System")
    print("host:", socket.gethostname(), " user:", os.environ.get("USER") or os.environ.get("LOGNAME"))
    print("platform:", platform.platform())
    print("libc:", "%s %s" % platform.libc_ver())
    if os.path.exists("/etc/os-release"):
        for line in open("/etc/os-release"):
            if line.startswith(("PRETTY_NAME", "VERSION_ID")):
                print("os-release:", line.strip())
    print("cpus:", os.cpu_count(), " load:", run("cat /proc/loadavg"))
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
    print("git:", run(["git", "--version"]), " github:", probe_url("https://github.com"))


def this_python():
    section("This Python")
    print("python:", sys.executable, sys.version.replace("\n", " "))
    print("prefix:", sys.prefix)
    print("bits: %s (%s); largest array index %d; ulimit -v %s" % (
        platform.architecture()[0], platform.machine(), sys.maxsize, run("ulimit -v")))
    for k in ("PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH"):
        print("%s=%s" % (k, os.environ.get(k, "")))
    import site
    try:
        print("user site:", site.getusersitepackages(), " enabled:", site.ENABLE_USER_SITE)
    except Exception as exc:
        print("user site: ?", exc)
    for name in MODULES:
        try:
            mod = importlib.import_module(name)
            ver = getattr(mod, "__version__", None)
            if name in ("tkinter", "Tkinter"):
                ver = "Tk %s" % mod.TkVersion
            if name == "ssl":
                ver = mod.OPENSSL_VERSION
            if name == "sqlite3":
                ver = "SQLite %s" % mod.sqlite_version
            if name in ("PyQt5", "PyQt4"):
                core = importlib.import_module(name + ".QtCore")
                ver = "Qt %s, PyQt %s" % (core.QT_VERSION_STR, core.PYQT_VERSION_STR)
            if not isinstance(ver, str):
                ver = None
            print("  %-20s %-26s %s" % (name, ver or "yes", getattr(mod, "__file__", "") or ""))
        except Exception as exc:
            print("  %-20s --  (%s)" % (name, first_line(exc)))
    print("\npip list:")
    print(run([sys.executable, "-m", "pip", "list", "--format=freeze"], timeout=60))


PROBE = r"""
import sys, json
import platform
r = {"version": sys.version.split()[0] + "/" + platform.architecture()[0]}
for m in ("tkinter", "Tkinter", "numpy", "scipy", "matplotlib", "h5py", "PIL", "tango", "PyTango",
          "PyQt5", "PyQt4", "PySide2", "wx", "pyqtgraph"):
    try:
        mod = __import__(m)
        r[m] = str(getattr(mod, "__version__", "yes"))
    except Exception:
        pass
print(json.dumps(r))
"""


def other_pythons():
    section("Every Python on srv12")
    paths = run("which -a python python2 python3 2>/dev/null").splitlines()
    paths += expand(PYTHON_GLOBS)
    seen = {}
    for p in paths:
        if not re.search(r"/python[0-9.]*m?$", p) or not os.access(p, os.X_OK):
            continue
        real = os.path.realpath(p)
        seen.setdefault(real, []).append(p)
    if os.path.isdir("/usr/Local"):
        print("/usr/Local:", " ".join(sorted(os.listdir("/usr/Local"))))
    for real in sorted(seen):
        out = run([real, "-c", PROBE], timeout=60)
        try:
            info = json.loads(out.splitlines()[-1])
            version = info.pop("version")
            mods = ", ".join("%s %s" % (k, v) for k, v in sorted(info.items()))
        except Exception:
            version, mods = "?", out[:200]
        print("  %-45s %-14s %s" % (real, version, mods))
        names = sorted(set(seen[real]) - {real})
        if names:
            print("  %-45s (also %s)" % ("", ", ".join(names)))
    for name in ("tango", "PyTango"):
        hits = expand([g % name for g in TANGO_GLOBS])
        print("%s installed in: %s" % (name, ", ".join(hits) or "(not found in the usual places)"))
    print("conda:", run("conda env list 2>/dev/null") or "(no conda on the PATH)")
    print("modules (environment modules):", run("bash -lc 'module avail 2>&1 | head -40'") or "(none)")


def uses():
    section("Names the two programs use, missing in this Python")
    missing = {"c": [], "a": []}
    windows = []
    total = 0
    for line in USES.strip().splitlines():
        for item in line.split(" | "):
            key, progs = item.rsplit(" ", 1)
            total += 1
            if key.startswith(WINDOWS_ONLY):
                windows.append(key)
                continue
            why = resolve(key)
            if why:
                for p in progs:
                    missing[p].append("%s (%s)" % (key, why))
    print("%d names checked (numpy, scipy, matplotlib, standard library)." % total)
    for p, label in (("c", "Python Control"), ("a", "Beamtime Assistant")):
        print("%s: %d missing" % (label, len(missing[p])))
        for m in missing[p]:
            print("    " + m)
    print("Windows only, replaced on Linux anyway: %s" % ", ".join(sorted(set(windows))))


def resolve(key):
    """'' if module:attribute exists in this Python, else why not."""
    mod, _, attr = key.partition(":")
    parts = mod.split(".")
    obj = None
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
            rest = parts[i:]
            break
        except Exception:
            continue
    if obj is None:
        return "no module %s" % parts[0]
    for name in rest + ([attr] if attr else []):
        if hasattr(obj, name):
            obj = getattr(obj, name)
            continue
        try:
            obj = importlib.import_module(obj.__name__ + "." + name)
        except Exception:
            return "no %s" % name
    return ""


def tk_and_display(window):
    section("Display, Tk, matplotlib")
    for k in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "XDG_SESSION_TYPE", "LANG", "LC_ALL"):
        print("%s=%s" % (k, os.environ.get(k, "")))
    print("NoMachine / VNC / X2Go running:",
          run("ps -eo comm | grep -iE 'nxnode|nxserver|nxagent|vnc|x2go' | sort -u") or "(none seen)")
    try:
        import matplotlib
        print("matplotlib", matplotlib.__version__, "default backend", matplotlib.get_backend(),
              " use_locale", matplotlib.rcParams.get("axes.formatter.use_locale"))
        import matplotlib.backends.backend_tkagg  # noqa: F401
        print("TkAgg backend: importable")
    except Exception as exc:
        print("matplotlib / TkAgg:", first_line(exc))
    try:
        import tkinter
        from tkinter import ttk, font
    except Exception as exc:
        print("tkinter:", first_line(exc))
        return
    print("Tk", tkinter.TkVersion, "Tcl", tkinter.TclVersion)
    if not os.environ.get("DISPLAY"):
        print("No DISPLAY: start this from ssh -X / -Y, VNC or NoMachine for the window checks.")
        return
    try:
        root = tkinter.Tk()
    except Exception as exc:
        print("Tk window: FAILED", first_line(exc))
        return
    try:
        root.title("srv12_check: window test (closes by itself)")
        print("Tk patchlevel:", root.tk.call("info", "patchlevel"))
        print("screen: %d x %d px, %.0f dpi, tk scaling %.2f, depth %d" % (
            root.winfo_screenwidth(), root.winfo_screenheight(), root.winfo_fpixels("1i"),
            float(root.tk.call("tk", "scaling")), root.winfo_screendepth()))
        style = ttk.Style(root)
        print("ttk themes:", ", ".join(style.theme_names()), " in use:", style.theme_use())
        for widget in ("ttk::spinbox", "ttk::combobox", "ttk::treeview", "ttk::notebook",
                       "ttk::panedwindow", "ttk::progressbar", "ttk::scale"):
            ok = root.tk.call("info", "commands", widget)
            print("  %-18s %s" % (widget, "yes" if ok else "no"))
        try:
            tkinter.PhotoImage(master=root, data=PNG_1PX)
            print("PhotoImage PNG: yes")
        except Exception as exc:
            print("PhotoImage PNG: no (%s)" % first_line(exc))
        families = sorted(set(font.families(root)))
        print("fonts: %d families; default %s" % (len(families), font.Font(root=root, name="TkDefaultFont", exists=True).actual()))
        wanted = [f for f in families if re.search(r"dejavu|liberation|noto|helvetica|arial|courier|mono|"
                                                   r"wqy|cjk|ming|song|hei", f, re.I)]
        print("  useful:", ", ".join(wanted[:40]) or "(none of DejaVu / Liberation / Noto / Helvetica)")
        # The labels the programs draw: does the default font show them?
        label = tkinter.Label(root, text=u"µm Å Γ k∥ ° − ± E−E_F")
        label.pack()
        root.update()
        print("text sample shown in the window: %s (look whether it is drawn correctly)" % label.cget("text"))
        t = time.time()
        for i in range(20):
            label.configure(text=str(i))
            root.update()
        print("Tk round trip: %.1f ms per update (X over the network makes this large)" % ((time.time() - t) * 50))
        if window:
            matplotlib_in_tk(root)
    finally:
        root.destroy()


PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def matplotlib_in_tk(root):
    try:
        import numpy as np
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    except Exception as exc:
        print("matplotlib in Tk:", first_line(exc))
        return
    fig = Figure(figsize=(5, 4), dpi=100)
    ax = fig.add_subplot(111)
    data = np.random.rand(500, 500).astype(np.float32)
    im = ax.imshow(data, cmap="viridis", origin="lower", aspect="auto")
    ax.set_xlabel(u"k∥ (Å$^{-1}$)")
    ax.set_ylabel(u"E − E$_F$ (eV)")
    canvas = FigureCanvasTkAgg(fig, master=root)
    canvas.get_tk_widget().pack()
    canvas.draw()
    root.update()
    n = 10
    t = time.time()
    for i in range(n):
        im.set_data(np.roll(data, i * 7, axis=0))
        canvas.draw()
        root.update()
    full = (time.time() - t) / n
    im.set_animated(True)
    canvas.draw()
    background = canvas.copy_from_bbox(ax.bbox)
    t = time.time()
    for i in range(n):
        im.set_data(np.roll(data, i * 7, axis=1))
        canvas.restore_region(background)
        ax.draw_artist(im)
        canvas.blit(ax.bbox)
        root.update()
    blit = (time.time() - t) / n
    print("matplotlib in Tk, 500 x 500 image: full redraw %.0f ms, blit %.0f ms per frame" % (full * 1e3, blit * 1e3))
    root.after(1500, root.quit)
    root.mainloop()


def science():
    section("numpy / scipy speed (the conversions run here)")
    try:
        import numpy as np
        a = np.random.rand(1000, 1000)
        t = time.time()
        np.dot(a, a)
        print("numpy 1000x1000 matrix product: %.2f s" % (time.time() - t))
        from scipy import ndimage
        cube = np.random.rand(100, 200, 300).astype(np.float32)
        coords = np.indices((200, 300)).astype(np.float32) * 0.9
        t = time.time()
        for k in range(100):
            ndimage.map_coordinates(cube[k], coords, order=1)
        print("scipy map_coordinates, 100 planes of 200 x 300: %.2f s" % (time.time() - t))
    except Exception as exc:
        print("speed test:", first_line(exc))


def tango_check():
    section("Tango")
    host = os.environ.get("TANGO_HOST", "")
    print("TANGO_HOST=%s" % host)
    for k in ("TANGO_ROOT", "TANGOROOT", "TANGO_HOME", "ORBendPoint", "ORBnativeCharCodeSet", "LD_LIBRARY_PATH"):
        if os.environ.get(k):
            print("%s=%s" % (k, os.environ[k]))
    for h in [x for x in host.split(",") if ":" in x]:
        name, port = h.strip().rsplit(":", 1)
        print("database %s: %s" % (h.strip(), tcp(name, int(port))))
    print("tools on the PATH:", run("which jive astor atkpanel atkmoni atktuning tango_admin "
                                    "tg_devtest 2>/dev/null || true").replace("\n", ", ") or "(none)")
    print("tango_admin --ping-database:", run("tango_admin --ping-database 5 2>&1; echo exit=$?").replace("\n", " "))
    jars = expand(JAR_GLOBS)
    print("Java Tango jars: %d %s" % (len(jars), ", ".join(os.path.basename(j) for j in jars[:25])))
    print("java:", " | ".join(l for l in run(["java", "-version"]).splitlines() if not l.startswith("Picked up")))
    tango = None
    for name in ("tango", "PyTango"):
        try:
            tango = importlib.import_module(name)
            break
        except Exception as exc:
            print("import %s in this Python: %s" % (name, first_line(exc)))
    if tango is None:
        print("PyTango is not in this Python. If 'Every Python on srv12' shows one that has it, "
              "run this script again with that Python.")
        return
    print("PyTango", getattr(tango, "__version__", "?"), "from", tango.__file__)
    try:
        print("cppTango", tango.constants.TgLibVers)
    except Exception:
        pass
    try:
        db = tango.Database()
        print("Database:", db.get_db_host(), db.get_db_port())
        print("  info:", " | ".join(db.get_info().splitlines()[:4]))
        print("  i12 devices exported:", len(db.get_device_exported("i12*")))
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
        return first_line(exc)


def data_folder(path):
    section("Data folder")
    if not path:
        print("(not given: --data /path/to/the/beamtime/data)")
        return
    print(path, "exists:", os.path.isdir(path), " readable:", os.access(path, os.R_OK),
          " writable:", os.access(path, os.W_OK))
    print(run("df -h '%s'" % path))
    try:
        names = sorted(os.listdir(path), key=lambda n: os.path.getmtime(os.path.join(path, n)))[-15:]
        print("newest entries:")
        for n in names:
            p = os.path.join(path, n)
            print("  %-50s %s  %s" % (n, "dir" if os.path.isdir(p) else "%.1f MB" % (os.path.getsize(p) / 1e6),
                                      time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p)))))
    except Exception as exc:
        print("listing failed:", exc)


def local_ai(llm):
    section("Local AI (for the discussion with IT)")
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "no_proxy"):
        if os.environ.get(var):
            print("%s=%s" % (var, os.environ[var]))
    if not llm:
        print("(not checked: --llm host:port once IT has opened the way)")
        return
    host, _, port = llm.rpartition(":")
    print("server %s: %s" % (llm, tcp(host, int(port))))
    print("  /v1/models:", probe_url("http://%s/v1/models" % llm))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", help="the folder where the beamtime's data files appear")
    ap.add_argument("--no-window", action="store_true", help="skip the Tk / matplotlib window test")
    ap.add_argument("--llm", help="host:port of the local AI server, once IT allows it")
    args = ap.parse_args()
    print("srv12_check (plan B: nothing installed)", time.strftime("%Y-%m-%d %H:%M:%S"))
    steps = (system, this_python, other_pythons, uses, lambda: tk_and_display(not args.no_window),
             science, tango_check, lambda: data_folder(args.data), lambda: local_ai(args.llm))
    for step in steps:
        try:
            step()
        except Exception as exc:
            print("!! this check failed:", first_line(exc))
        sys.stdout.flush()


if __name__ == "__main__":
    main()
