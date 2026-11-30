@echo off
REM (Tests_done: this test was run on the operation PC on 2026-11-12; it still works from this folder.)
REM Read-only monitor of the measurement that is running NOW (COOX / LabVIEW):
REM   - reads the analyser image about once a second during each acquisition and after it: the Data viewer
REM     shows the cut growing (right) and the constant-energy map against DeflX (left)
REM   - writes every change of the analyser, scan server, recording manager and storage devices
REM Nothing is written to Tango, no command is sent. Stop earlier with Ctrl+C.
REM Default: 2 minutes. Options: --duration 600   --period 0.5   --no-viewer
REM Result: logs\acquisition_monitor\monitor_latest.log
cd /d "%~dp0.."
call "%~dp0..\tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\acquisition_monitor.py %*
:end
echo.
pause
