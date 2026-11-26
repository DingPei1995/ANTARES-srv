# ARPES viewer — srv12 / srv11 version

The **Beamtime Assistant's ARPES viewer** (its experimental version, the copy in
ANTARES-beamtime-advisor `src/beamtime_assistant/_apps/arpes_viewer`) on the beamline servers:
Python 3.6.13, numpy 1.15, scipy 1.5, matplotlib 3.3, h5py 2.8, Tk 8.5 — no PyQt5, no pyqtgraph.

```
./ARPES_viewer.sh [--folder FOLDER] [files ...]       # or double-click ARPES_viewer.sh
```

The Beamtime Assistant's main panel starts it in its data folder (ARPES viewer card), with its buttons in the
SPEM and map windows; Python Control's Data viewer starts it with the live window of the running scan.

## What is what

| | |
|---|---|
| `arpes_viewer/` | Everything of that ARPES viewer without a window: the readers (`loader`), every tool (`tools`), the data model (`data_model.py`, taken out of its Qt widgets module), the rules of the list's buttons. **Converted, do not edit**: `python devtools/port36.py arpes_viewer` (from the repository root, with ANTARES-beamtime-advisor beside it); `UPSTREAM.md` records the commit. |
| `tkviewer/` | Its windows, drawn here in Tk after its own (the viewers, the tool dialogs, the Core-level check, the live window, the Beamtime Assistant's buttons). |
| `ARPES_viewer.py` | The main window. |
| `compat/` | What Python 3.6 lacks (`dataclasses`), filled in before anything is imported. |

Window size: see "Sharp windows" in the repository's README (`~/.antares_ui_scale`).

## The main window

As the Beamtime Assistant's ARPES viewer:

- **Tools** (left): Fermi edge fit, Fermi surface correction, k conversion (cut), Core-level check,
  k conversion (map), Align Fermi levels (kz), kz conversion. Each button lights up when the selection can
  take it (its tooltip says why not). Left out on the servers: BZ overlap, Remove detector grid, MDC fit,
  EDC fit.
- **Datasets**: Experiment info (the metadata, exportable as CSV); **Log format...** and **Auto Exp. log**
  (the experiment log: one CSV row per measurement from the files' own metadata, in the columns you choose,
  the ANTARES beamline log's by default; *Keep recording* logs every file added to the list); **Session
  log...** (what was listed, computed, saved and removed).
- **Memory**: this program's memory, the windows and files open, **Free RAM**, **Close all**.
- On the right: the folder, **Quick add…** with **Rename**, **Save** (ARPES viewer's own `.nxs`) and
  **Remove**, a search box, the list (double-click a row to open it; right-click for a map's cuts), under it
  **Combine...** (stack cuts into a map along an axis you name, join the pieces of a measurement taken in
  segments, or sum repeated scans after checking them), **Truncate...**, **Compress...** and
  **Self-normalise...** (several datasets of one format at once), and the data information (X, Y, Z, E:
  min, max, num, step).
- **No auto-saved copies**: what is computed (a k conversion, E − E_F …) stays in the list until the
  program closes; **Save** keeps it. Closing asks first.

The viewer windows keep their **Functions** menu (the same tools, from the window), **Slice** and **Export**.

## Tests

```
xvfb-run -a python3.6 -m pytest test
```

Synthetic ANTARES files (maps, cuts, SPEM, photon-energy scans) written with h5py; every viewer and every tool
of the Tools column is driven end to end, and every converted module must import on Python 3.6.
