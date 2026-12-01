# -*- coding: utf-8 -*-
"""
The stage model of ANTARES-stage-alignment (QuickAlignment), carried in this folder so that the
interface does not depend on another installation (Ding's choice, 2026-11-12).

Copied from ANTARES-stage-alignment-main/src/quickalignment/core/ (2026-11-12):
    stage.py       motor positions -> plate position (ST, SN, SZ, SRn, SRz, PIX, PIY), beam on the plate
    geometry.py    the sample plate (standard plate) and the samples
    collision.py   analyser and optic solids, anti-collision
    calibration.py stage constants and optics reference ("configurations"); here read from
                   ../config/stage_alignment/ (the configs/ folder of ANTARES-stage-alignment)
    schematic.py   the drawing used by QuickAlignment (top view + sample plane, matplotlib)
    fileio.py      JSON reading / writing
The only change: DEFAULT_FOLDER in calibration.py. To update: copy the six files again and keep that
line, and copy the newest calibration_*.json into config/stage_alignment/.

Used here by the anti-collision check before every scan (acquisition/preflight.py). The "Stage schematic"
window of Main Chamber Positions that drew schematic.py was removed (2026-12-01); these files stay as in
ANTARES-stage-alignment (QuickAlignment).
"""
