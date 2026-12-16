# ANTARES Snip - a screenshot tool for srv11 / srv12

A standalone program (owner, 2026-12-16): nothing is shared with the other programs of this repository.

**Install once:** double-click `Install_Snip.sh` (file manager: Run). The icon **ANTARES Snip** appears on the
desktop (and in the applications menu); if the desktop asks, answer "Trust and launch" once.

**Use:** double-click the icon. The window stays open:

- **New** (Ctrl+N): the screen freezes, drag a rectangle (a click: the whole screen; Esc: cancel). **Full screen**
  takes everything. A **delay** (3, 5, 10 s) leaves time to open a menu first.
- The capture is shown, and already on the clipboard.
- Marks: **Pen**, **Highlighter**, **Rectangle**, **Arrow**, **Text**; six colours and **Other...**; width 2 / 4 / 8
  / 14 px; **Undo** (Ctrl+Z), **Redo** (Ctrl+Y), **Clear marks** (Undo brings them back).
- **Save...** (Ctrl+S, PNG or JPG), **Quick save** (Ctrl+Shift+S: `~/Pictures/Screenshots/snip_<date>_<time>.png`),
  **Copy** (Ctrl+C, with the marks), **Print...** (Ctrl+P: a printer, or "Print to File" for a PDF; fitted to the
  page). **Fit**: the capture fitted to the window or at 100 %.

Python: `$SNIP_PYTHON`, else `~/miniforge3/envs/antares/bin/python`, else `/usr/bin/python3` (the first with PyQt5).
Messages: `snip.log` here. Test: `QT_QPA_PLATFORM=offscreen python test_snip.py`.
