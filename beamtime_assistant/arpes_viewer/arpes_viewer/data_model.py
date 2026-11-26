"""The data model of ARPES viewer's windows (NxsData, MemoryData, KMapData and the array
helpers they use), taken out of arpes_viewer/ui/viewers/widgets.py, which also holds its
Qt widgets, by devtools/port36.py (target arpes_viewer): do not edit."""
pass  # (from __future__ import annotations: Python 3.7+)

import os
import weakref
import warnings

import numpy as np

from arpes_viewer.loader.cubecache import widen
from arpes_viewer.loader.scan import to_kspace_cube, NxsScan, CUBE_KINDS
from arpes_viewer.loader.native import save_dataset
from arpes_viewer.loader.beamlines.antares import load_soleil_nxs

def _convolve1d(array: 'np.ndarray', kernel: 'np.ndarray', axis: 'int') -> 'np.ndarray':
    """Separable 1D convolution with edge padding, using only numpy (scipy
    is not a dependency of this app)."""
    pad = len(kernel) // 2
    widths = [(pad, pad) if i == axis else (0, 0) for i in range(array.ndim)]
    padded = np.pad(array, widths, mode="edge")
    out = np.zeros_like(array, dtype=float)
    for offset, weight in enumerate(kernel):
        sl = [slice(None)] * array.ndim
        sl[axis] = slice(offset, offset + array.shape[axis])
        out += weight * padded[tuple(sl)]
    return out


#: A displayed image is resampled up to about this many samples along each
#: axis before it is drawn, which is what turns a coarse scan from a wall of
#: rectangles into a continuous picture.
INTERP_TARGET = 500
#: ... but never by more than this, so a tiny array cannot blow up into a
#: huge texture.
MAX_INTERP_FACTOR = 16


def interp_factor(n: 'int', target: 'int' = INTERP_TARGET) -> 'int':
    """How many display samples to put between each pair of data points.

    Data that is already dense gets 1 (no resampling): there is nothing to
    gain from interpolating a 500-point axis onto 500 points.
    """
    if n < 2:
        return 1
    return int(np.clip(int(np.ceil(target / n)), 1, MAX_INTERP_FACTOR))


def _upsample_axis(array: 'np.ndarray', factor: 'int', axis: 'int') -> 'np.ndarray':
    """Linear interpolation along one axis onto ``factor`` times as many
    samples, covering exactly the same extent.

    Sample j of the output sits at index ``-0.5 + (j + 0.5)/factor`` of the
    input, i.e. the output pixels tile the input's outer bounds (each input
    pixel is centred on its axis value and spans half a step either side).
    That keeps the image in exactly the same place on the axes, so only the
    ``scale`` passed to setImage changes.
    """
    if factor <= 1:
        return array
    n = array.shape[axis]
    pos = np.clip(-0.5 + (np.arange(n * factor) + 0.5) / factor, 0, n - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    w = (pos - i0).reshape([-1 if d == axis else 1 for d in range(array.ndim)])
    return np.take(array, i0, axis=axis) * (1 - w) + np.take(array, i1, axis=axis) * w


def upsample2d(array: 'np.ndarray', factors) -> 'np.ndarray':
    """Bilinear resampling of a 2D array, NaN-aware.

    This is what makes a coarse scan look continuous where a plain image of
    it looks like a mosaic: a deflector map is
    typically only a few tens of points across, so each data point covers a
    big block of screen. Blurring alone cannot fix that -- a Gaussian on the
    coarse grid just makes softer *blocks* -- so the array is resampled onto
    a finer grid first.

    Missing points are carried by the same weights as the values, so a NaN
    pulls in its neighbours instead of spreading a hole the size of the
    interpolation kernel.
    """
    fy, fx = (int(max(1, f)) for f in factors)
    if fy <= 1 and fx <= 1:
        return array
    data = np.asarray(array, dtype=float)
    finite = np.isfinite(data)
    if finite.all():
        out = _upsample_axis(_upsample_axis(data, fy, 0), fx, 1)
        return out
    filled = np.where(finite, data, 0.0)
    num = _upsample_axis(_upsample_axis(filled, fy, 0), fx, 1)
    den = _upsample_axis(_upsample_axis(finite.astype(float), fy, 0), fx, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    return np.where(den > 1e-9, out, np.nan)


def smooth2d(array: 'np.ndarray', sigma: 'float' = 1.0) -> 'np.ndarray':
    """Gaussian-smooth a 2D array for *display*, to take the staircase edges
    off sparsely-sampled scans.

    NaN-aware: missing points are excluded from both the weighted sum and
    its normalisation, so a gap pulls in its neighbours' values instead of
    poisoning the whole neighbourhood (plain convolution would spread the
    NaN). Pixels with no finite neighbour at all stay NaN.

    This never touches stored data -- callers keep the raw array and smooth
    only what they hand to setImage, so exports stay unsmoothed.
    """
    data = np.asarray(array, dtype=float)
    if sigma <= 0 or data.ndim != 2:
        return data
    radius = max(1, int(np.ceil(2 * sigma)))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()

    finite = np.isfinite(data)
    filled = np.where(finite, data, 0.0)
    numerator = _convolve1d(_convolve1d(filled, kernel, 0), kernel, 1)
    denominator = _convolve1d(_convolve1d(finite.astype(float), kernel, 0), kernel, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = numerator / denominator
    return np.where(denominator > 0, out, np.nan)


# --------------------------------------------------------------------------
# Data wrapper
# --------------------------------------------------------------------------
def _options_key(options):
    """A hashable identity for a set of load options, for the shared-handle
    registry. None and the default options are the same thing."""
    if options is None:
        return None
    key = (getattr(options, "loader", None),
           tuple(options.permutation) if getattr(options, "permutation", None) else None,
           getattr(options, "axis0_role", "angle") or "angle",
           getattr(options, "axis0_label", "") or "",
           bool(getattr(options, "trim_incomplete", True)))
    return None if key == (None, None, "angle", "", True) else key


def _drawable(image):
    """An image pyqtgraph can draw: one with no finite value at all (a frame
    a stopped scan never measured, all NaN) is shown blank, as zeros. Drawn
    as it is, its automatic levels are [nan, nan] and pyqtgraph raises
    "Cannot set range [nan, nan]" from inside the viewer."""
    array = np.asarray(image)
    if array.size and array.dtype.kind in "fc" and not np.isfinite(array).any():
        return np.zeros(array.shape)
    return image


def spatial_profile(value4d, along: 'str', index: 'int', kslice, eslice,
                    keep: 'str') -> 'np.ndarray':
    """A spectrum against one spatial axis of a (y, x, k, E) spatial scan.

    ``along`` is the spatial axis the result runs along: ``"x"`` takes the
    row at y index ``index``, ``"y"`` the column at x index ``index``. Only
    the (k, E) window ``kslice`` x ``eslice`` is read, which is the point:
    on a file-backed cube this is one line of pixels and a band of each
    spectrum, not the whole cube. ``keep`` says which spectral axis stays:
    ``"E"`` sums over k (energy against position), ``"k"`` over E.
    Returns ``(n_position, n_kept)``.
    """
    if along == "x":
        block = value4d[int(index), :, kslice, eslice]
    elif along == "y":
        block = value4d[:, int(index), kslice, eslice]
    else:
        raise ValueError(f"along must be 'x' or 'y', not {along!r}")
    block = np.asarray(block, dtype=np.float64)
    if keep == "E":
        return block.sum(axis=1)
    if keep == "k":
        return block.sum(axis=2)
    raise ValueError(f"keep must be 'E' or 'k', not {keep!r}")


class NxsData:
    """Loads one data file through the loader registry (:mod:`loader.registry`)
    and exposes the GUI-friendly derived views on top of it. ``self.scan`` is
    the raw :class:`~loader.scan.NxsScan`."""

    #: path -> the single open NxsData for it (see acquire()).
    _open_files: 'dict' = {}

    def __init__(self, nxs_path: 'str', entry: 'str' = None, options=None,
                 progress=None):
        self.path = nxs_path
        self.options = options
        # Through the loader registry rather than straight to the SOLEIL
        # reader: which beamline wrote this, and the axis choices made at
        # load time, are settings now (see loader.registry / ui.launcher.loader_dialog).
        # Falling back to the old direct call keeps a file opening even if
        # no loader recognises it but the SOLEIL reader can cope.
        from arpes_viewer.loader import registry
        try:
            self.scan: 'NxsScan' = registry.load(nxs_path, entry=entry,
                                                  options=options,
                                                  progress=progress)
        except ValueError:
            if options is not None and getattr(options, "loader", None):
                raise
            # Only an HDF5 file can be rescued by the SOLEIL reader. For a
            # text spectrum it would only replace the loader's real reason
            # with "Not an HDF5/NeXus file".
            if not nxs_path.lower().endswith(
                    (".nxs", ".h5", ".hdf5", ".hdf", ".nx5")):
                raise
            self.scan = load_soleil_nxs(nxs_path, entry=entry)
            from arpes_viewer.loader.incomplete import trim_incomplete
            trim_incomplete(self.scan)
        self.kind = self.scan.kind
        # Where the measurement was first read: every dataset made from it
        # copies this info forward, so a figure of a k-converted, cut-out
        # plane can still name (and copy) the file it began as. A file this
        # program wrote keeps the origin it already carries.
        info = self.scan.info
        if isinstance(info, dict) and not info.get("origin.path"):
            info["origin.path"] = os.path.abspath(nxs_path)
            info["origin.entry"] = str(entry or "")
        self.entry = entry
        self._overview = None
        self._key = None
        self._refs = 1

    @classmethod
    def is_open(cls, nxs_path: 'str', entry: 'str' = None, options=None) -> 'bool':
        """Whether :meth:`acquire` would hand back a dataset already open
        (and so read nothing) rather than read the file."""
        key = (os.path.abspath(nxs_path), entry, _options_key(options))
        existing = cls._open_files.get(key)
        return existing is not None and existing.alive()

    @classmethod
    def acquire(cls, nxs_path: 'str', entry: 'str' = None, options=None,
                progress=None) -> "NxsData":
        """Get the shared NxsData for a file, opening it if needed.

        HDF5 keeps one underlying handle per file per process, so two
        independently opened h5py.File objects for the same path are *not*
        independent -- closing either one invalidates both, and a second
        window on the same scan would kill the first window's lazy reads.
        Callers therefore share one instance and each release it with
        :meth:`close`; the file is only really closed when the last user has
        let go.

        The load options are part of the identity: the same file read with
        its axes in a different order is a different dataset, and handing
        back the cached one would quietly ignore what was asked for.
        """
        key = (os.path.abspath(nxs_path), entry, _options_key(options))
        existing = cls._open_files.get(key)
        if existing is not None and existing.alive():
            existing._refs += 1
            return existing
        if existing is not None:
            # Its file handle died under it. Handing it out again is the
            # "identifier is not of specified type" crash on the first read;
            # drop it and open the file afresh instead.
            cls._open_files.pop(key, None)
            existing._key = None
        data = cls(nxs_path, entry, options=options, progress=progress)
        data._key = key
        cls._open_files[key] = data
        return data

    def retain(self):
        """Take one more reference (released by :meth:`close`) and return
        self. For a holder that did not get this object from
        :meth:`acquire` -- the memory budget handing out what it caches --
        so that every holder owns exactly one reference and closes exactly
        once."""
        self._refs += 1
        return self

    def alive(self) -> 'bool':
        """Whether this dataset can still be read: an in-memory one always
        can; a lazy one only while its HDF5 dataset is open."""
        for value in (getattr(self.scan, "value", None),
                      getattr(self.scan, "value4d", None)):
            dset = getattr(value, "_dset", None)
            if dset is not None:
                try:
                    if not dset.id.valid:
                        return False
                except Exception:                           # noqa: BLE001
                    return False
        return self._refs > 0

    def close(self):
        """Release one reference; the file closes when the last one goes."""
        self._refs -= 1
        if self._refs > 0:
            return
        if self._key is not None:
            NxsData._open_files.pop(self._key, None)
            self._key = None
        self.scan.close()

    # -- spem_4d --------------------------------------------------------
    def _overview_from_preview(self):
        """Spatial overview from one of the file's reduced preview cubes.

        ``data_11`` is the cube already summed over energy and ``data_01``
        over the slit angle, so summing either one's last axis gives the same
        map as summing the whole cube -- at a thousandth of the data volume,
        which is the difference between opening a scan instantly and reading
        a gigabyte off a network share.

        The result is checked against the real cube on a few pixels before
        being trusted; returns None if no preview is present or the check
        fails, and the caller streams the cube instead.
        """
        for name in ("data_11", "data_01"):
            entry = self.scan.previews.get(name)
            if entry is None:
                continue
            dset, perm = entry
            try:
                preview = np.transpose(dset[()], perm)       # (y, x, other)
                overview = preview.sum(axis=2, dtype=np.float64)
            except Exception as exc:
                warnings.warn(f"{name}: could not be read as a preview ({exc})")
                continue

            ny, nx = overview.shape
            samples = [(0, 0), (ny // 2, nx // 2), (ny - 1, nx - 1)]
            ok = True
            for yi, xi in samples:
                true_sum = float(np.asarray(self.scan.value4d[yi, xi], dtype=np.float64).sum())
                claimed = float(overview[yi, xi])
                scale = max(abs(true_sum), abs(claimed), 1.0)
                if abs(true_sum - claimed) / scale > 1e-3:
                    ok = False
                    break
            if ok:
                return overview
            warnings.warn(
                f"{name}: does not reproduce the cube's own sums, so it is not "
                f"a plain projection in this file; falling back to reading the "
                f"cube for the spatial overview.")
        return None

    def _overview_by_streaming(self, progress=None):
        """Fallback: sum the cube one spatial row at a time, so peak memory
        stays at one row rather than the whole gigabyte."""
        ny, nx = self.scan.value4d.shape[:2]
        overview = np.empty((ny, nx), dtype=np.float64)
        for yi in range(ny):
            row = np.asarray(self.scan.value4d[yi], dtype=np.float64)   # (x, k, E)
            overview[yi] = row.sum(axis=(1, 2))
            if progress is not None:
                progress(yi + 1, ny)
        return overview

    # -- spem_4d --------------------------------------------------------
    def spatial_overview_computed(self, progress=None) -> 'np.ndarray':
        """(y, x) map, summed over (k, E). Uses the file's reduced preview
        cube when it checks out, and otherwise streams the real cube."""
        assert self.kind == "spem_4d"
        if self._overview is None:
            overview = self._overview_from_preview()
            if overview is None:
                overview = self._overview_by_streaming(progress)
            self._overview = overview
        return self._overview

    @property
    def spatial_overview(self) -> 'np.ndarray':
        return self.spatial_overview_computed()

    def frame_at(self, yi: 'int', xi: 'int') -> 'np.ndarray':
        """(k, E) spectrum at spatial pixel (yi, xi)."""
        assert self.kind == "spem_4d"
        return self.scan.value4d[yi, xi]

    def frame_over_region(self, yslice, xslice) -> 'np.ndarray':
        """(k, E) spectrum summed over a rectangular spatial region, read one
        spatial row at a time so a large selection never has to fit in
        memory all at once."""
        assert self.kind == "spem_4d"
        rows = range(*yslice.indices(self.scan.value4d.shape[0]))
        total = None
        for yi in rows:
            block = np.asarray(self.scan.value4d[yi, xslice], dtype=np.float64)
            block = block.sum(axis=0)
            total = block if total is None else total + block
        return total

    def spatial_over_region(self, kslice, eslice, progress=None) -> 'np.ndarray':
        """(y, x) map summed over a rectangular (k, E) region -- the inverse
        selection: pick a feature in the spectrum, see where on the sample it
        comes from.

        This one genuinely has to touch every spatial pixel, but only inside
        the selected (k, E) window, and it reads a row at a time.
        """
        assert self.kind == "spem_4d"
        ny, nx = self.scan.value4d.shape[:2]
        out = np.empty((ny, nx), dtype=np.float64)
        for yi in range(ny):
            block = np.asarray(self.scan.value4d[yi, :, kslice, eslice], dtype=np.float64)
            out[yi] = block.sum(axis=(1, 2))
            if progress is not None:
                progress(yi + 1, ny)
        return out

    def spatial_profile(self, along: 'str', index: 'int', kslice, eslice,
                        keep: 'str') -> 'np.ndarray':
        """A spectrum against one spatial axis; see :func:`spatial_profile`."""
        assert self.kind == "spem_4d"
        return spatial_profile(self.scan.value4d, along, index, kslice, eslice, keep)

    # -- spem_1d ----------------------------------------------------------
    @property
    def line_kmap(self) -> 'np.ndarray':
        """(x, k) map, summed over E, for a real-space *line* scan."""
        assert self.kind == "spem_1d"
        # np.asarray rather than .sum() straight off scan.value: a scan's
        # array may be a LazyCube/LazyArray, which forwards indexing and
        # np.asarray but not ndarray's own methods.
        return np.asarray(self.scan.value).sum(axis=2)

    def frame_at_x(self, xi: 'int') -> 'np.ndarray':
        assert self.kind == "spem_1d"
        return self.scan.value[xi]

    # -- cut ----------------------------------------------------------
    @property
    def cut_frame(self) -> 'np.ndarray':
        assert self.kind == "cut"
        return self.scan.value

    # -- map (angle/angle/E cube) ---------------------------------------
    @property
    def angle_cube(self):
        """The three axes and the cube, for the Map viewer.

        Named for the angle map it was written for, but a k-map saved to a
        file and read back arrives here too -- same shape, same viewer, axes
        that are momenta and labelled as such. Returns (x, y, E, cube).
        """
        assert self.kind in CUBE_KINDS, self.kind
        return self.scan.x, self.scan.k, self.scan.z, self.scan.value

    def kcube(self, kinetic_energy_eV=None):
        """Optional, NOT used by the GUI by default: converts the
        deflector-angle axis to momentum via loader.scan.to_kspace_cube
        (small-angle free-electron approximation). Returns
        (kx, ky, E, cube). Available for scripted/offline analysis."""
        assert self.kind == "map"
        return to_kspace_cube(self.scan, kinetic_energy_eV=kinetic_energy_eV)


class _MemScan:
    """The subset of :class:`loader.scan.NxsScan` that a computed dataset
    needs to expose.

    A converted k-map, an arbitrary-direction cut and a Fermi-corrected map
    are all computed rather than read: no file, no HDF5 entry, no lazy cube
    behind them. The viewers only ever touch these few attributes, so
    presenting them is enough for a computed dataset to be displayed,
    exported and saved exactly like a measured one.

    Which attributes carry the axes depends on the kind, matching the file
    parser: a 2D ``cut`` uses ``x``/``y``, a 3D ``map``/``k_map`` uses
    ``x``/``k``/``z``.
    """

    def __init__(self, kind, axes, value, labels, info, fourd_info=None):
        from arpes_viewer.loader.scan import axis_slots

        self.kind = kind
        self.labels = labels
        self.info = info
        self.fourd_info = dict(fourd_info or {})
        self.previews = {}
        self.value = value
        self.value4d = None
        self.x = self.y = self.k = self.z = None

        # Which slots this kind fills comes from loader.scan.AXIS_SLOTS,
        # the one table that says so -- this used to be one of five
        # hand-written copies of it.
        slots = axis_slots(kind, "constructor")
        if not slots:
            slots = ("x", "y")             # unknown 2-D-ish kind: best effort
        if len(axes) != len(slots):
            raise ValueError(
                f"a {kind} takes {len(slots)} axes {slots}, got {len(axes)}")
        for slot, values in zip(slots, axes):
            setattr(self, slot, values)

        if kind == "spem_4d":
            # The cube lives in value4d, where the viewer looks for it, and
            # value mirrors it so the generic paths (saving, the data
            # operations) need no special case.
            self.value4d = value
        elif kind in CUBE_KINDS:
            # A map's second axis is the analyser's, which the viewers reach
            # as either .k or .y depending on which of them is asking.
            self.y = self.k

    def close(self):
        pass


class MemoryData:
    """A dataset computed in this session, quacking like :class:`NxsData`.

    Everything the viewers use -- ``kind``, ``scan``, ``cut_frame`` /
    ``angle_cube``, ``path``, ``close`` -- is here, so a computed dataset
    opens through exactly the same window as the measurement it came from,
    is exported by the same code, and is written by ``save_dataset`` in the
    same format. ``info`` records where it came from and the settings that
    produced it, so a dataset saved now still says how it was made.
    """

    def __init__(self, kind, axes, value, labels, *, source_label,
                 parameters=None, prefix="calc", source_path="",
                 source_info=None, source_motors=None):
        info = dict(source_info or {})
        info["_kind"] = kind
        info["_source"] = source_label
        for key, val in (parameters or {}).items():
            info[f"{prefix}.{key}"] = val

        self.path = source_path
        self.kind = kind
        self.source_label = source_label
        self.parameters = dict(parameters or {})
        self.scan = _MemScan(kind, axes, value, labels, info, source_motors)

    # -- what the viewers ask for -----------------------------------------
    @property
    def cut_frame(self):
        assert self.kind == "cut", self.kind
        return self.scan.value

    # -- spatial scan, for a SPEM computed in this session ------------------
    def spatial_overview_computed(self, progress=None) -> 'np.ndarray':
        """(y, x) map, summed over (k, E). In memory the whole cube is here
        already, so there is nothing to stream or approximate."""
        assert self.kind == "spem_4d", self.kind
        if getattr(self, "_overview", None) is None:
            self._overview = np.asarray(self.scan.value4d, dtype=np.float64).sum(axis=(2, 3))
        return self._overview

    @property
    def spatial_overview(self) -> 'np.ndarray':
        return self.spatial_overview_computed()

    def frame_at(self, yi: 'int', xi: 'int') -> 'np.ndarray':
        assert self.kind == "spem_4d", self.kind
        return np.asarray(self.scan.value4d[yi, xi], dtype=float)

    def frame_over_region(self, yslice, xslice) -> 'np.ndarray':
        assert self.kind == "spem_4d", self.kind
        return np.asarray(self.scan.value4d[yslice, xslice],
                          dtype=np.float64).sum(axis=(0, 1))

    def spatial_over_region(self, kslice, eslice, progress=None) -> 'np.ndarray':
        assert self.kind == "spem_4d", self.kind
        return np.asarray(self.scan.value4d[:, :, kslice, eslice],
                          dtype=np.float64).sum(axis=(2, 3))

    def spatial_profile(self, along: 'str', index: 'int', kslice, eslice,
                        keep: 'str') -> 'np.ndarray':
        assert self.kind == "spem_4d", self.kind
        return spatial_profile(self.scan.value4d, along, index, kslice, eslice, keep)

    @property
    def line_kmap(self) -> 'np.ndarray':
        assert self.kind == "spem_1d", self.kind
        return np.asarray(self.scan.value, dtype=float).sum(axis=2)

    def frame_at_x(self, xi: 'int') -> 'np.ndarray':
        assert self.kind == "spem_1d", self.kind
        return np.asarray(self.scan.value[xi], dtype=float)

    @property
    def angle_cube(self):
        """(x, y, E, cube) -- the Map viewer's accessor. Keeps the name for
        a k-map, whose axes are momenta: renaming it would mean forking the
        viewer for no gain, and the axis *labels* say A^-1, which is what
        the user reads."""
        assert self.kind in CUBE_KINDS, self.kind
        return self.scan.x, self.scan.k, self.scan.z, self.scan.value

    def close(self):
        pass

    def retain(self):
        """Nothing to count for an in-memory dataset; see NxsData.retain."""
        return self

    def alive(self) -> 'bool':
        return True


def KMapData(kx, ky, energy, cube, *, source_label: 'str', parameters: 'dict',
             source_path: 'str' = "", source_info: 'dict' = None,
             source_motors: 'dict' = None) -> 'MemoryData':
    """A Map converted to momentum space, held in memory.

    A thin front for :class:`MemoryData` with the k-map's labels and the
    ``kconv.*`` parameter prefix that records the conversion.
    """
    return MemoryData("k_map", (kx, ky, energy), cube,
                      {"x": "kx (\u00c5\u207b\u00b9)", "k": "ky (\u00c5\u207b\u00b9)",
                       "z": "Energy (eV)"},
                      source_label=source_label, parameters=parameters,
                      prefix="kconv", source_path=source_path,
                      source_info=source_info, source_motors=source_motors)


# --------------------------------------------------------------------------
# Shared interaction: readout cursor + rectangle selection
# --------------------------------------------------------------------------
