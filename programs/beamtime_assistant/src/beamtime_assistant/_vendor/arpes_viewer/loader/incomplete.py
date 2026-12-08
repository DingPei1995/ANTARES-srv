"""
loader/incomplete.py
====================
A map whose acquisition was stopped before its last step, read as far as it
went.

Every beamline has this case. A scan is stopped by hand, the beam is lost,
the control software crashes -- and the file that is left still has the
size the scan *planned*. At ANTARES the HDF5 datasets are created at full
length and the steps never measured keep the fill value: the image is all
zeros and the deflector readback 0 or NaN. At CASSIOPEE the last spectrum
may be written without its parameter file. Elsewhere the steps not reached
are NaN. And the step that was being measured when the scan stopped can be
there with only part of its sweeps: present, but clearly weaker than the
ones before it.

None of these frames is a measurement. Shown as one, a frame of zeros or
NaN gives an image with no intensity range (the cut viewer stopped with
"Cannot set range [nan, nan]"), and a half-measured frame is a stripe in
every constant-energy map. So :func:`trim_incomplete`, called by
:func:`loader.registry.load` for every beamline, cuts them off the end of the
scanned axis -- and says so in ``info`` -- under one rule:

* **Empty** -- no counts (all zero or all NaN), or no finite value of the
  scanned axis -- from the end backwards: the steps never reached.
* **Then clearly weaker** -- a last frame whose total intensity is below
  :data:`WEAK_FRACTION` of the median of the :data:`REFERENCE_FRAMES` frames
  before it: the step that was running when the scan stopped. Repeated, so
  more than one can go, each judged against the frames before *it*.

Only the end of the scan is looked at. A weak frame in the middle is the
sample (an edge of the deflector range, a cross-section minimum in a
photon-energy scan) and is never touched; and the comparison is with the
neighbouring frames, not the whole scan, so a slow intensity trend across a
map is not mistaken for an interruption. At least :data:`MIN_KEPT` frames
are always kept. A dataset this program saved is never trimmed: what it
holds is what someone chose to keep.

Nothing is read whole: on a map left in its file only the frames looked at
are read, one at a time.

A spatial (SPEM) scan stopped part-way is a raster with a hole at its end:
the lines before the one being measured are complete, that one is half
done, the rest empty. :func:`trim_incomplete_raster` keeps the complete
lines -- whole rows if the scan moved along x fastest, whole columns if along
y -- and drops the rest, so that every pixel shown is a measurement and a sum
over a region never meets an empty one. A pixel counts as measured when its
spectrum has counts (not all zero, not all NaN). A line is complete when its
two end pixels are measured, which holds for a scan in either direction and
for a back-and-forth (serpentine) one; the lines are looked at by bisection,
so a few dozen spectra are read, not the cube. When both rows and columns
give a complete block (the scan stopped on its last line) the larger is
kept.
"""
from __future__ import annotations

import numpy as np

__all__ = ["WEAK_FRACTION", "REFERENCE_FRAMES", "MIN_KEPT", "TRIMMED_KINDS",
           "frame_total", "incomplete_tail", "trim_incomplete",
           "complete_lines", "trim_incomplete_raster"]

#: A last frame with less than this fraction of the median total of the
#: frames before it is taken as stopped part-way. A half is "clearly lower":
#: real intensity does not halve from one step to the next of a deflector
#: or photon-energy scan, while a frame cut short by an interruption usually
#: holds a small part of its sweeps.
WEAK_FRACTION = 0.5

#: How many frames before a candidate its total is compared with (their
#: median). Few, so that a gradual trend across the scan is followed.
REFERENCE_FRAMES = 5

#: Never trim a scan below this many frames.
MIN_KEPT = 2

#: The kinds whose first axis is a scanned (acquisition) axis. (A spatial
#: line, ``spem_1d``, loses only its empty steps; see trim_incomplete.)
TRIMMED_KINDS = ("map", "kz_map", "spem_1d")


def frame_total(array, index: int) -> float:
    """The summed intensity of frame ``index`` along the first axis; NaN
    when the frame holds no finite value. Reads only that frame from a lazy
    (on-disk) array."""
    frame = np.asarray(array[index], dtype=float)
    finite = np.isfinite(frame)
    if not finite.any():
        return float("nan")
    return float(frame[finite].sum())


def incomplete_tail(array, axis0=None, weak_fraction: float = WEAK_FRACTION,
                    reference_frames: int = REFERENCE_FRAMES,
                    min_kept: int = MIN_KEPT):
    """How many frames at the end of ``array`` (along its first axis) were
    not measured, or not measured to the end, and why.

    Returns ``(dropped, reasons, totals)``: the number of trailing frames to
    cut, one short reason per cut frame (last frame first), and the totals
    that were read (``{index: total}``) for the record. ``axis0`` is the
    scanned axis' values, if known; a frame whose value is not finite was
    not reached.
    """
    n = int(np.shape(array)[0]) if np.ndim(array) else 0
    totals = {}

    def total(i):
        if i not in totals:
            totals[i] = frame_total(array, i)
        return totals[i]

    def axis_missing(i):
        if axis0 is None:
            return False
        values = np.asarray(axis0, dtype=float).ravel()
        return values.size == n and not np.isfinite(values[i])

    reasons = []
    last = n - 1
    # The steps never reached: nothing counted, or no axis value.
    while last >= min_kept:
        t = total(last)
        if axis_missing(last):
            reasons.append("no value of the scanned axis")
        elif not np.isfinite(t):
            reasons.append("no finite counts (NaN)")
        elif t == 0:
            reasons.append("no counts")
        else:
            break
        last -= 1
    # The step running when the scan stopped: clearly weaker than the ones
    # before it.
    while last >= min_kept:
        first = max(0, last - int(reference_frames))
        before = [total(i) for i in range(first, last)]
        before = [b for b in before if np.isfinite(b)]
        if not before:
            break
        reference = float(np.median(before))
        t = total(last)
        if reference <= 0 or t >= weak_fraction * reference:
            break
        reasons.append(f"{t / reference:.0%} of the frames before it")
        last -= 1
    return n - 1 - last, reasons, totals


def _trim_info(info: dict, n: int, keep: int) -> None:
    """Cut the per-frame arrays a loader put in ``info`` (the readbacks of
    the scanned axis) to the frames kept."""
    for key, value in list(info.items()):
        if "axis0" in key and isinstance(value, np.ndarray) \
                and value.ndim == 1 and value.size == n:
            info[key] = value[:keep]


def _describe_steps(n: int, reasons) -> str:
    """``"steps 101-151 (no counts)"``: the cut steps, numbered from 1 as a
    scan counts them, runs of the same reason told once."""
    runs = []                                  # [first step, last step, reason]
    for i, reason in enumerate(reasons):       # last frame first
        step = n - i
        if runs and runs[-1][2] == reason and runs[-1][0] == step + 1:
            runs[-1][0] = step
        else:
            runs.append([step, step, reason])
    parts = [(f"step {a}" if a == b else f"steps {a}-{b}") + f" ({reason})"
             for a, b, reason in reversed(runs)]
    return ", ".join(parts)


def trim_incomplete(scan, weak_fraction: float = WEAK_FRACTION):
    """Cut the frames at the end of ``scan`` that were not, or not fully,
    measured (see the module's docstring), in place, and return the scan.

    What was done is written into ``scan.info``: ``incomplete.frames_dropped``
    (how many), ``incomplete.frames_kept`` and ``incomplete.note`` (which
    steps and why, in words). A scan with nothing to cut is returned as it
    came, with nothing added.
    """
    kind = getattr(scan, "kind", None)
    if kind == "spem_4d":
        return trim_incomplete_raster(scan)
    if kind not in TRIMMED_KINDS:
        return scan
    info = scan.info if isinstance(scan.info, dict) else {}
    if info.get("_case") == 5:
        return scan                 # this program's own dataset, in a .nxs
    array = scan.value
    if array is None or np.ndim(array) != 3:
        return scan
    n = int(np.shape(array)[0])
    axis0 = scan.x
    if axis0 is not None and np.size(axis0) != n:
        axis0 = None
    if kind == "spem_1d":
        # A line across a sample: a weaker end is the edge of the sample,
        # not an interruption. Only the steps never reached go.
        weak_fraction = 0.0
    dropped, reasons, totals = incomplete_tail(array, axis0,
                                               weak_fraction=weak_fraction)
    if not dropped:
        return scan
    keep = n - dropped
    # A map left in its file stays there: ``head`` cuts it without reading.
    scan.value = array.head(keep) if hasattr(array, "head") else array[:keep]
    if scan.x is not None and np.size(scan.x) == n:
        scan.x = np.asarray(scan.x)[:keep]
    if scan.kx is not None and np.ndim(scan.kx) >= 1 and np.shape(scan.kx)[0] == n:
        scan.kx = np.asarray(scan.kx)[:keep]
    _trim_info(info, n, keep)
    steps = _describe_steps(n, reasons)
    info["incomplete.frames_dropped"] = dropped
    info["incomplete.frames_kept"] = keep
    info["incomplete.frames_planned"] = n
    info["incomplete.note"] = (
        f"the scan was stopped before its end: the last {dropped} of {n} "
        f"steps were left out -- {steps}")
    return scan


# --------------------------------------------------------------------------
# Spatial scans: keep the complete rows or columns
# --------------------------------------------------------------------------
def _pixel_measured(cube, y: int, x: int) -> bool:
    """Whether the spectrum at pixel (y, x) of a (y, x, k, E) cube has
    counts. Reads that one spectrum."""
    spectrum = np.asarray(cube[y, x], dtype=float)
    finite = spectrum[np.isfinite(spectrum)]
    return finite.size > 0 and bool(np.any(finite != 0))


def _leading(n: int, complete) -> int:
    """How many of lines 0..n-1 are complete, the complete ones coming
    first: a bisection on ``complete(i)``."""
    if n == 0 or not complete(0):
        return 0
    lo, hi = 0, n                    # complete(lo) holds; hi: none known past
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if complete(mid):
            lo = mid
        else:
            hi = mid
    return lo + 1


def complete_lines(cube):
    """``(rows, columns)``: how many leading rows, and how many leading
    columns, of a (y, x, ...) cube are completely measured -- ``(ny, nx)``
    for a complete scan. Reads a few spectra, not the cube."""
    ny, nx = (int(n) for n in np.shape(cube)[:2])
    if ny == 0 or nx == 0:
        return ny, nx
    seen = {}

    def measured(y, x):
        if (y, x) not in seen:
            seen[(y, x)] = _pixel_measured(cube, y, x)
        return seen[(y, x)]

    if measured(ny - 1, nx - 1) and measured(ny - 1, 0) and measured(0, nx - 1):
        return ny, nx
    rows = _leading(ny, lambda y: measured(y, 0) and measured(y, nx - 1))
    columns = _leading(nx, lambda x: measured(0, x) and measured(ny - 1, x))
    return rows, columns


def _cut_cube(cube, rows: int, columns: int):
    """The first ``rows`` x ``columns`` pixels of a (y, x, ...) cube, left in
    its file when it is there; None when this kind of cube cannot be cut
    without reading it."""
    ny, nx = (int(n) for n in np.shape(cube)[:2])
    if isinstance(cube, np.ndarray):
        return cube[:rows, :columns]
    if rows < ny:
        if not hasattr(cube, "head"):
            return None
        cube = cube.head(rows)
    if columns < nx:
        if not hasattr(cube, "first_columns"):
            return None
        cube = cube.first_columns(columns)
    return cube


def trim_incomplete_raster(scan, min_kept: int = MIN_KEPT):
    """Cut a spatial (``spem_4d``) scan stopped part-way to its complete
    rows or columns (see the module's docstring), in place, and return it.

    Written into ``scan.info``: ``incomplete.pixels_planned`` ("ny x nx"),
    ``incomplete.pixels_kept`` and ``incomplete.note``. A complete scan, or
    one with fewer than ``min_kept`` complete lines either way (nothing
    sensible to keep), is returned as it came.
    """
    info = scan.info if isinstance(scan.info, dict) else {}
    if info.get("_case") == 5:
        return scan                 # this program's own dataset
    cube = scan.value4d
    if cube is None or np.ndim(cube) != 4:
        return scan
    ny, nx = (int(n) for n in np.shape(cube)[:2])
    rows, columns = complete_lines(cube)
    if (rows, columns) == (ny, nx):
        return scan
    options = []
    if rows >= min_kept:
        options.append((rows * nx, rows, nx))
    if columns >= min_kept:
        options.append((ny * columns, ny, columns))
    if not options:
        return scan
    _, keep_y, keep_x = max(options)
    cut = _cut_cube(cube, keep_y, keep_x)
    if cut is None:
        return scan
    if scan.value is cube:
        scan.value = cut
    scan.value4d = cut
    if scan.y is not None and np.size(scan.y) == ny:
        scan.y = np.asarray(scan.y)[:keep_y]
    if scan.x is not None and np.size(scan.x) == nx:
        scan.x = np.asarray(scan.x)[:keep_x]
    # The reduced cubes the overview comes from: cut the same way (they are
    # small, so read now).
    previews = {}
    for name, (dset, perm) in getattr(scan, "previews", {}).items():
        try:
            preview = np.transpose(dset[()], perm)
            previews[name] = (preview[:keep_y, :keep_x], tuple(range(preview.ndim)))
        except Exception:
            continue                 # the overview is then read from the cube
    scan.previews = previews
    if keep_y < ny:
        lost = (f"the last {ny - keep_y} of {ny} rows were left out "
                f"(the row being measured and any after it)")
    else:
        lost = (f"the last {nx - keep_x} of {nx} columns were left out "
                f"(the column being measured and any after it)")
    info["incomplete.pixels_planned"] = f"{ny} x {nx}"
    info["incomplete.pixels_kept"] = f"{keep_y} x {keep_x}"
    info["incomplete.note"] = (
        f"the spatial scan was stopped before its end: {lost}")
    return scan
