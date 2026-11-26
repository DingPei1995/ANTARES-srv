# Changelog

The srv12 / srv11 (ANTARES beamline servers) version of the
[ARPES viewer](https://github.com/DingPei1995/ARPES-data-browser), newest
first.

## 1.3.5-srv2 — 2026-11-26

**The Beamtime Assistant's ARPES viewer, converted.** Everything without a window — the readers, every tool,
the data model — is now the Beamtime Assistant's copy of ARPES viewer (1.3.5), converted for Python 3.6 by
`devtools/port36.py arpes_viewer` (`arpes_viewer/`), instead of this port's own older copies. Only the windows
are drawn here in Tk (`tkviewer/`, formerly `ui/`).

- **The main window is laid out as the Beamtime Assistant's**: a **Tools** column on the left (Fermi edge
  fit, Fermi surface correction, k conversion (cut), Core-level check, k conversion (map), Align Fermi levels
  (kz), kz conversion; lit for what the selection can take), the **Datasets** and **Memory** boxes under it;
  Quick add with Rename / Save / Remove, a search box, the X / Y / Z / E data information.
- **New: Core-level check** (the elements of the sample, the energy reference, the peaks named).
- **Under the list, as in the Beamtime Assistant: Combine** (stack cuts into a map, join pieces taken in
  segments, sum repeated scans with their check), **Truncate, Compress, Self-normalise**.
- **Datasets box: Log format..., Auto Exp. log** (the experiment log, CSV, ANTARES columns by default; keep
  recording) and **Session log...**.
- **Window size for a remote display**: `~/.antares_ui_scale` (or `$ANTARES_UI_SCALE`) magnifies fonts,
  windows, list rows and plots.
- **Started from the Beamtime Assistant**, the data folder is listed at once.
- **h5py** (2.8, in the servers' PyTango Python) reads the files; the bundled pure-Python HDF5 reader is gone.
- **Save** writes ARPES viewer's own `.nxs` (read back by any ARPES viewer).
- Left out on the servers: BZ overlap, Remove detector grid, MDC / EDC fits; the Load-data window (Quick
  add only, as in the Beamtime Assistant).

## 1.0.3-srv12 — 2026-10-26

Brought up to date with ARPES viewer 1.0.3 and cut down to what helps decide
things quickly during an ANTARES experiment. Still Python 3.6 / numpy 1.15 /
scipy 1.5 / matplotlib 3.3, tkinter, no h5py.

**New from the full viewer**

- **ANTARES photon-energy (PhD) scans open as one kz map.** A file of
  `Phd_NNNN` entries (one MBS frame per photon energy) is listed once, entry
  `Phd_*`, as a `kz map`; frames are sorted by `hv`, each kinetic-energy axis
  referred to E_F by its own `hv` (W = 4.5 eV, recorded as
  `work_function_eV`), and resampled onto the common window only when the
  windows differ. A single frame still opens alone as a cut.
- **Map k conversion is faster and lighter**: each energy plane is sampled
  with `map_coordinates` instead of building an interpolator per slice (same
  bilinear result), energy resampling is vectorised, and a float32
  measurement converts to float32 (half the memory). The kz conversion keeps
  float32 too.
- **Converting data already on E − E_F works**: the map and cut conversions
  add the recorded E_F back as the energy offset (and say so), the result
  stays on E − E_F, and an axis that is not a kinetic energy is refused with
  a reason instead of "k axis is not monotonic".
- **The map conversion keeps the measured resolution**: kx / ky start at the
  measured numbers of deflector and slit angles (they started at 100).
  *Theta / Phi offset* are now **Γ deflector angle / Γ slit angle**, *by
  element number* is **by number of points**.
- **The kz conversion's lattice obeys the space group**: γ = 120° for
  hexagonal / trigonal groups (the default #194 was built with γ = 90°, so
  its zone lines and periods were wrong), b = a and c = a where symmetry
  says so; a *Lattice b* field for groups that leave it free.
- **A frozen slice keeps the panel's levels and gamma**, so two positions
  side by side are on one colour scale.
- **Names that say what they do** (as in the full viewer 1.0.0): *Fermi
  edge fit*, *Convert to momentum (k)*, *Align Fermi levels (kz map)*,
  *Convert to momentum (kz, k∥)*, *Straighten bands (FS correction)*,
  *Freeze slice in a new window*; Functions sections *Analysis / Transform /
  View*.
- **Version in the window**: the title bar and the foot of the main window
  show the version, the date and the full viewer's version it follows
  (`version.py`).
- *Fermi edge fit (whole map)* on a map's slit cut.

**Left out** (in the full viewer): 2-D / 3-D processing (smoothing,
derivatives, curvature, backgrounds, symmetrisation), the 3-D view, the
figure composer and slice figures, stack plots, MDC / EDC fitting,
dispersion and self-energy, cut arithmetic, de-grid, Brillouin-zone and
moiré overlays, spin analysis, curve operations and fits, the Crop / bin /
normalise dialog, and the CASSIOPEE, CASSIOPEE-spin and MAESTRO readers.
The main window lost *Process...*, *Data operations...* and *Figure...*
and the matching right-click entries.

**Tests**: `test/` -- the ANTARES reader on synthetic files (map, cut,
spatial scan, PhD scan), the conversions, every window and tool driven end
to end (`xvfb-run -a python -m pytest test`), and a source check for
anything Python 3.6 or the server lacks.

## Before 1.0.3-srv12

The tkinter + matplotlib port of the ARPES viewer for srv12 (Python 3.6, no
PyQt5 / pyqtgraph / h5py): the bundled pure-Python HDF5 reader, typed
inputs instead of mouse drags, `.npz` saving, the Loader's own file browser,
faster SPEM reading, the memory bar and panel, maps read into memory and
blitted image panels, no auto-save, and ANTARES spatial axes named and
oriented from their real actuator names.
