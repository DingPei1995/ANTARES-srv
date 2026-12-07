# Tango library

Snapshots of the beamline's Tango database (Jive / Astor view), made on srv11 / srv12 by `tools/archive/tango_scan.sh`
(read only; part of the desktop icon "ANTARES server test") and uploaded to `reports/`; the ones kept are moved here
(`tango_lib_<server>_<date>_<time>.json.gz`). The newest is used. `tango_lib_all_srv12_2026-12-07_160019.json.gz`
(by `tools/archive/test_recording_config.sh`) holds the WHOLE database: 455 devices, every domain but dserver; the
window Data format's *Browse...* uses it when the live database cannot be read. `../coox_recording.json` is COOX's
recording list made from it (`tools/lib/coox_recording.py`).

Offline, from the repository root:

    python tools/lib/tango_lib.py                    # summary of the newest snapshot
    python tools/lib/tango_lib.py find current       # devices / attributes / commands / properties containing "current"
    python tools/lib/tango_lib.py device tdl-i12-m/vi/tdl.1
    python tools/lib/tango_lib.py check              # Python Control's configs against the snapshot

In Python: `sys.path.insert(0, "tools"); import tango_lib; lib = tango_lib.load(); tango_lib.attribute(lib, dev, name)`.
Values are those read at the time of the snapshot (large arrays summed up: shape, min, max, sum, first values).
