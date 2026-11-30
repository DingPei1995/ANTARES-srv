# error_logs/: errors of hardware write operations

Every command or attribute write sent to the beamline (set-points, motor moves, scans, emergency stops) that
**fails** or is **refused** is written here, by every ANTARES program started from `launchers/` (Python Control's
main panel, panels and Data acquisition, and the Beamtime Assistant). `site/sitecustomize.py` does it; the
programs in `programs/` are unchanged.

- One file per day: `write_errors_<YYYY-MM-DD>.log`, shared by srv11 and srv12 (shared home).
- Each entry: time, `FAILED` (Tango answered with an error: with the Tango reason and the Python traceback) or
  `REFUSED` (stopped before sending: read-only switch, or an exclusive group / interlock), what was sent, the
  server, process and program, and the access mode.
- Successful actions are not here: Python Control logs every action (SENT / OK / FAILED) in
  `programs/python_control/logs/actions.log`; the Beamtime Assistant in its data folder's `logs/actions.log`.

The `.log` files are not committed (`.gitignore`); send them with the check report when something goes wrong.
