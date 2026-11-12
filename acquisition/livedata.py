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
