# Helpers of the server tests (not to click)

- `server_test.sh`: what `launchers/Server_test.sh` runs: every `.sh` at the top of `tools/` (the current test only).
- `pi_timing_test.py`: the Python of `tools/archive/test_pi_timing.sh`.
- `tango_lib.py` (offline: `python tools/lib/tango_lib.py [find|device|check]`), `tango_scan.py`: the Tango library.
- `scan_test.sh`, `scan_test_report.py`, `data_connection_test.*`, `resource_test.*`, `ruche_access_test.*`,
  `srv5_env_test.*`: started by the launchers of `tests/scan_tests/` (the scan tests that open Data acquisition).
- `coox_recording.py`: COOX's recording list (`programs/python_control/data/coox_recording.json`) from a report of
  `tools/archive/test_recording_config.sh` and the Tango library: run again when COOX's recording configuration changes.
- `server_survey.py`: the servers survey and backup (`tools/archive/test_servers.sh`); offline
  `python tools/lib/server_survey.py --show <backup or report .json.gz> [host]`.
