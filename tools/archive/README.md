# Finished server tests

Server tests whose reports were read and acted on (see CHANGELOG.md and `reports/`). Moved here on 2026-12-07 (owner:
`tools/` keeps only the file of the current test, so that no finished test is started by mistake). They still work
(each finds the repository two levels up) and can be started by hand if a test must be repeated:

| file | what it read | done |
|---|---|---|
| `test_printers.sh` (`printer_check.py`) | CUPS and the printers Qt sees, a PDF test page, one page on paper: `antares-printer1` (HP Color LaserJet M554) prints in colour on A4 | srv12 2026-12-16 |
| `test_html_mail.sh` (`html_mail_check.py`) | srv12's own mail program and two colour (HTML) test emails to %DING: none arrived (postfix without relayhost, no DNS for synchrotron-soleil.fr) | srv12 2026-12-16 |
| `send_alarm_review.sh` (`alarm_review.py`) | the alarm review sent THROUGH PANIC to %STEPHANE, %PAVEL, %JOSE, %DING (English / French, TEST notice; plain text: PyAlarm shows no colours) | srv12 2026-12-16 |
| `test_alarms.sh` (`alarm_check.py`) | the PANIC alarm devices (formulas, receivers, cycle settings, what they send), the PhoneBook, every formula's values; a test email to %DING through PyAlarm (A) and directly (B) | srv12 2026-12-16 |
| `test_servers.sh` (uses `../lib/server_survey.py`) | every host of the Tango database (servers, Starter, ping, ssh), this server's tools and Python environments; a private backup in `~/.antares_backups/` with the whole PANIC alarm configuration (run again for a new backup; `python tools/lib/server_survey.py --show <file> [host]`) | srv12 2026-12-16 |
| `test_recording_config.sh` (`recording_config_test.py`) | RecordingManager's recording lists and the TangoRecorder's schemas (-> `tools/lib/coox_recording.py`, Data format's "COOX's list"), the whole database as a Tango library | srv12 2026-12-07 |
| `test_pi_timing.sh` (uses `../lib/pi_timing_test.py`) | PI X / PI Y settle after a write (can be run again WITH BEAM) | srv12 2026-12-07 |
| `test_beam_down.sh` (`beam_down_check.py`) | front end and ring current at a beam down | srv12 2026-12-07 |
| `tango_scan.sh` (uses `../lib/tango_scan.py`) | the Tango library (Jive / Astor) | srv12 2026-12-07 |
| `test_beamline_energy.sh` (`beamline_energy_check.py`) | ChangeConfiguration numbers HU60 / HU256 | srv12 2026-12-04 |
| `test_one_key.sh` (`one_key_check.py`) | one-key positions and homing | 2026-12 |
| `test_new_scans.sh` (`check_new_scans.py`) | the new scan windows | 2026-11 |
| `test_vacuum_colours.sh` (`check_vacuum_colours.py`) | vacuum colours | 2026-11 |
| `find_tango_trend.sh`, `test_trend_launcher.sh` | the ATK Trend tool | 2026-11 |
