# ANTARES srv12 viewer

A quick-look viewer for **SOLEIL ANTARES** nano-ARPES data, for the
beamline server (`com-antares@srv12`). It is the
[ARPES viewer](https://github.com/DingPei1995/ARPES-data-browser) cut down
to what helps decide things during an experiment: look at a **map**, a
**cut**, a **kz (photon-energy) scan** or a **real-space (SPEM) scan**,
find E_F, and **convert to momentum**. Everything for publication-grade
processing, analysis and figures is left to the full viewer.

```
python ARPES_viewer.py
```

The server has **Python 3.6.13, numpy 1.15.4, scipy 1.5.4, matplotlib
3.3.4** and no PyQt5, pyqtgraph or h5py, so this version runs on exactly
that: tkinter + matplotlib windows, and a bundled pure-Python HDF5 reader
(`compat/pyfive`) instead of h5py. It also needs an X display (`ssh -X` /
`ssh -Y`, VNC or NoMachine); check tkinter with `python -c "import tkinter"`.

Current version: see `version.py` (shown in the title bar and at the foot
of the main window). The history is in [CHANGELOG.md](CHANGELOG.md).

> **中文简要说明**
>
> 本程序是 ARPES viewer 的精简版，专门用于 ANTARES 实验现场（srv12 服务器：
> Python 3.6.13、numpy 1.15、scipy 1.5、matplotlib 3.3，无 PyQt5 / pyqtgraph /
> h5py）。界面为 tkinter + matplotlib，HDF5 用自带的纯 Python 读取器读取。
>
> **保留的功能（协助快速判断实验）：**
> - 读取 ANTARES `.nxs`：Map、Cut、SPEM（空间扫描）、以及**光子能量扫描
>   (PhD) 自动合并为一个 kz map**（每个 `Phd_NNNN` 一帧，按 hv 排序，
>   以各自的 hv 换算到 E − E_F，W = 4.5 eV）；也能打开本程序保存的 `.npz`。
> - Map 查看器（等能面 + 两个正交切面，共用光标）、Cut 查看器、kz map
>   查看器、SPEM 查看器（空间图 + 光标处谱图，区域积分两个方向）。
> - Map 转 k（默认 kx/ky 点数等于实测角度点数；Γ 偏转角 / Γ 狭缝角）、
>   Cut 转 k（可从已转换的 map 继承 Γ）、已减去 E_F 的数据转 k 时自动把
>   E_F 加回去。
> - Fermi 边拟合（并可平移能量轴到 E − E_F）、能带拉直 (FS correction)、
>   任意路径切面。
> - kz map：对齐各光子能量的 Fermi 能级、转换到 (k_z, k∥)（V0 扫描、
>   布里渊区边界、k_z 周期匹配晶面）。
> - EDC/MDC 存到列表并查看、导出图像/数据、保存 `.npz`、内存监视与释放。
>
> **去掉的功能：** curvature / 二阶导等处理、3D 查看、slice / figure
> 作图、EDC/MDC 堆叠图、MDC/EDC 拟合与色散、cut 运算、de-grid、布里渊区
> 叠加、spin 分析、CASSIOPEE / MAESTRO 读取等。需要这些请用完整版
> ARPES viewer。
>
> 计算结果只保存在内存中（服务器磁盘不足，不自动保存），需要保留的请用
> **Save...** 保存；关闭程序时会提示。

---

## What is in, and what is not

| kept (quick decisions) | left out (use the full ARPES viewer) |
|---|---|
| ANTARES `.nxs`: maps, cuts, spatial scans, **photon-energy (PhD) scans as one kz map**; this program's own `.npz` | CASSIOPEE, CASSIOPEE spin, ALS MAESTRO readers |
| Map viewer (constant-E contour + deflector / slit cuts, one shared cursor), cut viewer, kz map viewer, SPEM viewer | 3-D view, multi-slice figures, the figure composer |
| **Convert to momentum (k)** for maps and cuts | Smooth / derivative / curvature, background, symmetrise (2-D and 3-D) |
| **Fermi edge fit** (offset the energy axis to E − E_F, divide the cut-off out, fit per channel) | MDC / EDC fit, dispersion, self-energy |
| **Straighten bands (FS correction)**, **Arbitrary cut** | Stack plot (stacked EDC / MDC), cut arithmetic, combine datasets |
| kz map: **Align Fermi levels**, **Convert to momentum (kz, k∥)** with V0 scan and zone lines | Remove detector grid, Brillouin-zone / moiré overlay, spin analysis, core-level check |
| EDC / MDC to the list and a plain curve viewer; export image / data; Save `.npz`; memory bar | Crop / bin / normalise dialog, curve operations and fits |

---

## Getting data in

**Load data...** opens the Loader window:

- **Browse** -- the folder's files, listed by the program itself (the Tk
  file dialog on the server shows folders but not their files). Type or
  paste a folder and press Enter, or use *Up* / *Home* / double-click a
  folder. *Show* switches between recognised data files and all files;
  *Name filter* narrows the list (`*` / `?` wildcards). Double-click a
  file, or select several and press *Add selected*, or *Add every data file
  in this folder*. *System dialog...* is the fallback.
- **Reader** -- detected automatically; files this program saved are always
  recognised.
- **Datasets found** -- what is inside, before anything is read. A `.nxs`
  file often holds several measurements; each gets its own row.
- **Axis order** and **First axis of a map is** (angle by default; photon
  energy, temperature, ... -- only an angle axis is offered a k conversion).

**Quick add files...** skips the options.

### Photon-energy (PhD) scans

An ANTARES photon-energy scan is one top-level entry per photon energy
(`Phd_0002`, `Phd_0003`, ...), each a single MBS frame with its own scales
and `hv`. The list shows such a file as **one `kz map` row, entry `Phd_*`**:
the frames are sorted by `hv`, each kinetic-energy axis is referred to E_F
by its own photon energy (`E − E_F = E_kin − hv + W`, W = 4.5 eV, recorded
as `work_function_eV` for the k_z conversion), and the frames are resampled
onto their common window only when the windows differ. A small jitter in
the monochromator's read-back is straightened when the scan is plainly an
even one. A single frame can still be opened alone, by its own entry name,
as a cut.

## The main window

One row per dataset. Click a row for its axes (*Data information*),
**double-click** (or *Open*) to open it, **Information...** for all the
metadata (filter, CSV export). Right-click for: Open, Open slit cut / Open
deflector cut (of a map, without its contour), Show information, Rename,
Save, Remove, Session log. The buttons: Open, Information, Save, Remove.
The default colormap (with *apply to open windows*) is in the top row.

| kind | shape | what it is |
|---|---|---|
| `cut` | (angle, E) | one spectrum |
| `map` | (deflector, slit, E) | a deflector scan |
| `k_map` | (kx, ky, E) | a map converted to momentum |
| `kz_map` | (hv, slit, E) | a photon-energy scan |
| `kz_map_k` | (k_z, k_par, E) | that scan converted to momentum |
| `spem_1d` / `spem_4d` | (x, k, E) / (x, y, k, E) | real-space scans |
| `edc` / `mdc` | (axis, channel) | curves taken off a viewer |

## The viewers

Every viewer has a menu bar -- **Functions** (its tools), **Slice** (save
the slice on screen to the list, *Freeze slice in a new window*) and
**Export** (the panel as an image, or its data) -- and its own colormap.
Under every image:

- **Levels min / max** (empty = automatic; a typed window stays while the
  slice moves, and a frozen slice takes it along), **gamma**, display
  interpolation and smoothing, grid, **1:1**;
- the **Cursor** (typed, or click the image) with **EDC ±** / **MDC ±**
  half-widths, **EDC → list** / **MDC → list**;
- the **Box** `x0 x1 y0 y1` (typed or *From zoom*), for the tools that need
  a region.

The toolbar above each plot is matplotlib's (home, back / forward, pan,
zoom, save); while zoom or pan is on, clicks belong to it.

- **Map / kz map / k-map**: the constant-energy contour with an energy
  slider (Pos / Ind / ± / mean-sum); **Deflector cut** and **Slit cut** open
  the orthogonal cuts. The three share one point of the cube, so moving the
  cursor or a slider in any of them re-slices the others.
- **Cut**: the E-vs-k spectrum with EDC and MDC.
- **Spatial scan (SPEM)**: the real-space map and the spectrum at the
  cursor; *Integrate map box → spectrum* and *Integrate spectrum box → map*.
  ANTARES stages are named on the axes ("ST (mm)", "SZ (mm)", "PIX (µm)",
  "PIY (µm)") and the map opens the way the beamline draws it (coarse: ST
  across, large to small, SZ downwards; fine: PIX across, large to small,
  PIY decreasing downwards); **Swap X/Y** and **Reverse ...** change that.

## Functions

| viewer | Functions menu |
|---|---|
| map | Transform: Arbitrary cut, Convert to momentum (k) |
| kz map | Transform: Arbitrary cut, Align Fermi levels (kz map), Convert to momentum (kz, k∥) |
| k-map, kz map (k) | Transform: Arbitrary cut |
| slit cut of a map | Analysis: Fermi edge fit (whole map); Transform: Straighten bands (FS correction, whole map); View: Show the map |
| cut | Analysis: Fermi edge fit; Transform: Straighten bands (FS correction), Convert to momentum (k) |

- **Convert to momentum (k)**, map -- the **Γ deflector / Γ slit angles**
  (the point that becomes k = 0; initially the contour's cursor, *Read
  cursor* copies it again), sample rotation (typed, or from two points along
  a direction that should end up vertical), energy offset, and the output
  grid **by number of points** (starting at the measured numbers of
  deflector and slit angles, so no resolution is thrown away) or by step.
- **Convert to momentum (k)**, cut -- Γ's angles inherited from a converted
  map in the list (*From a converted map...*) or typed; the cut's deflector
  angle from the file. A cut or map already shifted to **E − E_F** gets its
  E_F back as the energy offset automatically (the conversion needs kinetic
  energies) and the result stays on E − E_F; an axis that is not a kinetic
  energy is refused with a reason.
- **Fermi edge fit** -- the EDC summed over an angle range, fitted over an
  energy window (typed or *From the box*), temperature held by default; then
  *Offset energy axis* (E − E_F), *Divide the Fermi cut-off out*, or *Fit
  E_F channel by channel* (drawn on the image).
- **Straighten bands (FS correction)** -- points along a feature that
  should be flat (typed, clicked, or a Fermi edge measured channel by
  channel), a polynomial, every column shifted.
- **Arbitrary cut** -- a path of up to six points across the contour.
- **Align Fermi levels (kz map)** -- the Fermi edge of every spectrum fitted
  in one box (by detector index), each shifted to put its edge at zero, and
  cropped to the range all still cover.
- **Convert to momentum (kz, k∥)** -- inner potential V0 (with *Scan V0*,
  which finds where the k_z period equals the lattice's), work function,
  zone lines from the space group and cell (the angles the space group
  fixes are applied: γ = 120° for hexagonal / trigonal, c = a for cubic),
  and *Measure a k_z period* (two points one zone apart → the matching
  lattice planes).

Conversions and fits over many spectra run on a worker thread with a
progress window and a working Cancel. Everything computed is added to the
list (and can be opened, saved or converted further).

## Saving (no auto-save)

Computed datasets live in memory only -- the server is short of disk space
(`AUTOSAVE` in `ARPES_viewer.py` turns auto-saving back on). Closing the
program or clearing the list with unsaved results asks first. **Save...**
writes the selected datasets to one `.npz` file that this program opens
again, metadata included.

## Memory

The line at the bottom of the main window shows this program's memory and
how full the server is. **Free memory** returns the reader's caches and
garbage; **Memory...** shows the largest processes on the server, the
datasets and windows held, and the low-memory warnings. Maps and cuts are
read into memory when their window opens (with a progress window), so the
sliders slice an array instead of the file; a 4-D spatial scan, or a map
larger than half the available memory, stays in its file. Closing a window
gives its memory back.

## Layout of the code

```
ARPES_viewer.py   the launcher: the dataset list
version.py        the version shown in the window
loader/           reading data in            (no GUI)
tools/            the algorithms             (no GUI)
ui/               the windows (tkinter + matplotlib)
compat/           what the server lacks: the dataclasses backport, the
                  pure-Python HDF5 reader (pyfive, patched), numpy helpers
test/             the tests
```

| File | Role |
|---|---|
| `loader/nxs_file.py` | The ANTARES parser (maps, cuts, spatial scans, PhD scans), `NxsScan`, lazy arrays, the `.npz` format. |
| `loader/soleil.py`, `native.py`, `registry.py` | The two readers, and which one opens a file. |
| `tools/kspace.py`, `cutk.py`, `kzconv.py` | Angle → momentum for a map, a cut, a kz map. |
| `tools/fermi.py`, `kzmap.py`, `analysis.py` | Fermi edge, kz alignment, arbitrary cut and FS correction. |
| `tools/lattice.py`, `spacegroups.py`, `cleavage.py` | The cell and its planes, for the kz conversion's zone lines and period matching. |
| `tools/memory.py`, `steps.py`, `curves.py`, `dataops.py`, `colormaps.py`, `system.py` | Memory, provenance, curve tables, axis helpers, colormaps. |
| `ui/tkbase.py` | Forms, the worker thread, the image panel, the slice slider. |
| `ui/viewers.py` | Cut, contour + cuts, spatial scan, frozen slices. |
| `ui/analysis.py`, `kzmap.py`, `kzconv.py`, `curves.py` | The tool windows and the curve viewer. |
| `ui/loader_dialog.py`, `filebrowser.py`, `memory.py`, `tktext.py`, `data.py`, `list_actions.py` | Loading, memory, Tk text fallback, dataset objects, the list's menu rules. |

## Keeping up with the full ARPES viewer

This version follows the full viewer's loaders and conversions; its windows
are its own (tkinter). When the full viewer changes something this version
keeps (the ANTARES reader, a conversion, a default), port it here by hand
in Python 3.6 / numpy 1.15 terms -- no `from __future__ import
annotations`, no walrus, `compat.dataclasses` instead of `dataclasses`,
`compat.numpy_compat` for numpy features newer than 1.15 -- and bump
`version.py` (`BASED_ON` names the full viewer's version).

## Tests

```
pip install pytest h5py        # on a development machine, not on srv12
xvfb-run -a python -m pytest test
```

`h5py` is used only to write the synthetic test files; the program reads
them through `compat/pyfive`. `test/test_gui.py` opens every kind of window
and runs every tool on synthetic ANTARES files (a map, a cut, a PhD scan, a
spatial scan) and needs a display (`xvfb-run`); `test/test_compat.py` checks
the source for anything Python 3.6 or the server does not have.

## Assumptions worth knowing about

**Axis order in `.nxs` files** is matched to the calibration arrays by
length (`loader.nxs_file.align_and_transpose`), with a warning if two axes
have the same length. To look at a new file:

```python
from loader.nxs_file import inspect_nxs
inspect_nxs("your_file.nxs")
```

**HDF5 files the bundled reader cannot open**: files written with
`libver="latest"` chunk indexes, or compressed with filters other than
gzip / shuffle / fletcher32, give a clear error. ANTARES DataRecorder files
are readable.

**PhD scans** assume a work function of 4.5 eV when referring kinetic
energies to E_F (the files do not record one); a wrong value is a rigid
shift that *Align Fermi levels* or the Fermi edge fit corrects.
