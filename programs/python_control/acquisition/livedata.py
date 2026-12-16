# -*- coding: utf-8 -*-
"""
The 2D analyser cuts that go to the Data viewer.

The analyser image (MBS Image32) is [slices][energy steps]: rows = detector slices (angle axis,
XScale* of the device), columns = energy steps (EScale*). 800 x 983 values were seen on the
beamline (2026-11-12): about 3 MB in float32, read in 0.01-0.05 s. Such arrays are far too big
for the JSON live file, so they travel as .npy files next to it:

    scan_results/_live/live.jsonl          the records (start, log, point, frame, status, end)
    scan_results/_live/frame.npy           the cut being integrated NOW (overwritten, full size)
    scan_results/_live/cut_00012.npy       the cut of point 12 (reduced, see reduce_cut)

A record names its file ("frame": "frame.npy", "cut": "cut_00012.npy") and carries the axes as
[first value, step, number of values]: "energies" (eV, kinetic) and "angles" (degrees).

Files are written to a temporary name and then renamed, so the viewer never reads half a file.
numpy is needed here (it is installed on the operation PC with the scientific packages).
"""
import os

try:
    import numpy as np
except ImportError:                                     # the control windows never need this module
    np = None

# a point's cut is kept reduced to at most this size (angle x energy); the frame keeps its full size
DEFAULT_MAX_ANGLES = 200
DEFAULT_MAX_ENERGIES = 500


ANGLE_AXIS = "Angle (deg)"
POSITION_AXIS = "Position along slit (mm)"


def is_spatial(lens_mode):
    """A spatial lens mode of the MBS analyser (L4MSpat5 ...): the detector shows the position along the slit, not
    the emission angle (A1Soft lens table 'Position(mm)'; A1Soft also sets DeflX to 0 in these modes)."""
    return "spat" in str(lens_mode or "").lower()


def slit_axis_label(name=None, lens_mode=None):
    """The label of the detector axis along the slit: from the analyser's XScaleName when it was read ('Y
    Angle(Degrees)' -> 'Angle (deg)', 'Y Position(mm)' -> 'Position along slit (mm)'), else from the lens mode."""
    text = str(name or "").strip()
    low = text.lower()
    if "position" in low:
        unit = text[text.index("(") + 1:text.rindex(")")].strip() if "(" in text and ")" in text else "mm"
        return "Position along slit (%s)" % (unit or "mm")
    if "angle" in low:
        return ANGLE_AXIS
    if text:
        return text
    return POSITION_AXIS if is_spatial(lens_mode) else ANGLE_AXIS


def as_image(value):
    """Image32 as read (list of lists, numpy array, or a 1D spectrum) -> 2D float32 array
    [slices][energies], or None if there is nothing."""
    if np is None or value is None:
        return None
    try:
        arr = np.asarray(value, dtype=np.float32)
    except (TypeError, ValueError):
        return None
    if arr.size == 0:
        return None
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2:
        return None
    return arr


def axis(first, step, count):
    """[first, step, count] or None when a value is missing."""
    try:
        first, step, count = float(first), float(step), int(count)
    except (TypeError, ValueError):
        return None
    if count < 1:
        return None
    return [first, step if step else 1.0, count]


def axis_values(spec, count=None):
    """[first, step, n] -> list of n values (n = count if given)."""
    if not spec:
        n = int(count or 0)
        return [float(i) for i in range(n)]
    first, step, n = float(spec[0]), float(spec[1]), int(count if count is not None else spec[2])
    return [first + i * step for i in range(n)]


def _bin_axis(arr, ax, factor):
    if factor <= 1:
        return arr
    n = (arr.shape[ax] // factor) * factor
    if n == 0:
        return arr
    arr = arr.take(range(n), axis=ax)
    shape = list(arr.shape)
    shape[ax:ax + 1] = [n // factor, factor]
    return arr.reshape(shape).mean(axis=ax + 1)


def reduce_cut(image, angles=None, energies=None, max_angles=DEFAULT_MAX_ANGLES, max_energies=DEFAULT_MAX_ENERGIES):
    """Bin a cut to at most max_angles x max_energies (mean of neighbours, so counts per pixel keep
    their scale). Returns (array, angles, energies) with the axes changed to match."""
    arr = as_image(image)
    if arr is None:
        return None, angles, energies
    fa = max(1, -(-arr.shape[0] // max(1, int(max_angles))))
    fe = max(1, -(-arr.shape[1] // max(1, int(max_energies))))
    out = _bin_axis(_bin_axis(arr, 0, fa), 1, fe).astype(np.float32)

    def scaled(spec, factor, n):
        if not spec:
            return None
        first, step = float(spec[0]), float(spec[1])
        return [first + (factor - 1) * step / 2.0, step * factor, n]
    return out, scaled(angles, fa, out.shape[0]), scaled(energies, fe, out.shape[1])


def save_array(path, arr):
    """Write atomically (temporary file, then rename). Returns True on success."""
    if np is None or arr is None:
        return False
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as fh:
            np.save(fh, np.asarray(arr, dtype=np.float32))
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def load_array(path):
    """The array, or None (missing, being replaced, numpy absent)."""
    if np is None:
        return None
    try:
        return np.load(path, allow_pickle=False)
    except (OSError, ValueError, EOFError):
        return None


OWNER_FILE = "owner.json"


def pid_alive(pid):
    """True if the process exists. Never sends anything to it (on Windows os.kill would TERMINATE it)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259                              # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def claim(folder, info):
    """Mark the live folder as written by this process (a scan of the Data acquisition program)."""
    try:
        import json
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, OWNER_FILE), "w", encoding="utf-8") as fh:
            json.dump(dict(info, pid=os.getpid()), fh)
    except OSError:
        pass


def release(folder):
    try:
        path = os.path.join(folder, OWNER_FILE)
        with open(path, "r", encoding="utf-8") as fh:
            import json
            mine = json.load(fh).get("pid") == os.getpid()
        if mine:
            os.remove(path)
    except (OSError, ValueError):
        pass


def owner(folder):
    """The mark of the process that writes the live folder now ({"by", "scan", "pid"...}), or None when nobody
    (or a process that has ended) holds it."""
    try:
        import json
        with open(os.path.join(folder, OWNER_FILE), "r", encoding="utf-8") as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        return None
    return info if pid_alive(info.get("pid")) else None


def purge(folder):
    """Remove the .npy files of the previous scan from the live folder."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.endswith(".npy") or name.endswith(".npy.tmp"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


# ---- the Data viewer's cursor, for the scan windows (owner, 2026-12-16) ----------------------------------------------
# The viewer writes the point its cursor is on (what it shows, the motors of that point) to a small file next to the
# live folder whenever the cursor moves; Map/Cut's "Add the Data viewer's cursor (SPEM)" reads it. The viewer's pid
# says whether it still runs (a closed viewer's file is not used).
CURSOR_FILE = "viewer_cursor.json"


def cursor_path(live_dir):
    return os.path.join(os.path.dirname(os.path.abspath(live_dir)), CURSOR_FILE)


def write_cursor(live_dir, info):
    """{"view", "scan", "title", "point", "moves": [[axis, value], ...]} -> the file (atomic); errors ignored."""
    import json
    path = cursor_path(live_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dict(info, pid=os.getpid()), fh)
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        pass


def read_cursor(live_dir):
    """The cursor of the Data viewer that runs now, or None (no file, or its viewer closed)."""
    import json
    try:
        with open(cursor_path(live_dir), "r", encoding="utf-8") as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not pid_alive(info.get("pid")):
        return None
    return info
