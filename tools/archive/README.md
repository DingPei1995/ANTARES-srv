# Finished server tests

Server tests whose reports were read and acted on (see CHANGELOG.md and `reports/`). Moved here on 2026-12-07 (owner:
`tools/` keeps only the file of the current test, so that no finished test is started by mistake). They still work
(each finds the repository two levels up) and can be started by hand if a test must be repeated:

| file | what it read | done |
|---|---|---|
| `test_motor_disable.sh` (`motor_disable_check.py`) | S-T PowerPMAC settings (I2tSet/Trip/Fault = 0) and DISABLE behaviour across -4, -2, +2, +4 mm (steps 0.2 / 0.1 / 0.05 mm and 5 s rests): per-move DISABLE on every move (24/24 passes, mean 20 s negative / 29 s positive) | srv12 2026-12-18 |
| `test_alarms.sh` (`alarm_check.py`) | the PANIC alarm devices (formulas, receivers, cycle settings, what they send), the PhoneBook, every formula's values; run again after editing alarms in Jive | srv12 2026-12-16 |
| `test_servers.sh` (uses `../lib/server_survey.py`) | every host of the Tango database (servers, Starter, ping, ssh), this server's tools and Python environments; writes a private backup of PANIC alarm config in `~/.antares_backups/` (run again for a new backup after edits) | srv12 2026-12-16 |
| `test_recording_config.sh` (`recording_config_test.py`) | RecordingManager's recording lists and the TangoRecorder's schemas (-> `tools/lib/coox_recording.py`, Data format's "COOX's list"), the whole database as a Tango library | srv12 2026-12-07 |
| `test_pi_timing.sh` (uses `../lib/pi_timing_test.py`) | PI X / PI Y settle after a write (can be run again WITH BEAM) | srv12 2026-12-07 |
| `test_beam_down.sh` (`beam_down_check.py`) | front end and ring current at a beam down (beam loss not yet verified on real beam) | srv12 2026-12-07 |
| `tango_scan.sh` (uses `../lib/tango_scan.py`) | the Tango library (Jive / Astor) | srv12 2026-12-07 |
