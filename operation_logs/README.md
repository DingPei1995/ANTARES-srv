# operation_logs/: the hardware operations, one file per day

Every action sent to the beamline by the ANTARES programs started from `launchers/` (Python Control's main
panel, panels and Data acquisition, and the Beamtime Assistant): `operations_<YYYY-MM-DD>.log`, one file per
day, shared by srv11 and srv12. Python Control's gateway writes them (`OperationsLog`); `site/sitecustomize.py`
puts them here instead of each program's own `logs/operations/`.

- Each line: time, server, process, program, then what happened: `SENT` / `OK` / `FAILED` (commands, writes,
  motor moves, scans), `REFUSED` (read-only switch, interlock), `EMERGENCY`, `READ_ONLY set to ...`,
  `EXCLUSIVE ...`, `START` (a program started, with its read-only state).
- A week is kept: at the first action of a day, the files older than today and the 6 days before are deleted.
- Errors with their traceback: `error_logs/`.

The `.log` files are not committed (`.gitignore`).
