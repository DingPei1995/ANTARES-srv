@echo off
REM Read-only monitor of the measurement that is running NOW (COOX / LabVIEW):
REM   - reads the analyser image during and after each acquisition and shows it in the Data viewer
REM   - writes every change of the analyser, scan server, recording manager and storage devices
REM Nothing is written to Tango, no command is sent. Stop earlier with Ctrl+C.
REM Default: 2 minutes. Options: --duration 600   --period 0.5   --no-viewer
REM Result: logs\acquisition_monitor\monitor_latest.log
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\acquisition_monitor.py %*
:end
echo.
pause
