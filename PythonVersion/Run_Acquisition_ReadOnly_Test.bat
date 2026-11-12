@echo off
REM Read-only test of everything the Data acquisition program uses: the MBS analyser (every
REM attribute), scan axes, diodes, photon energy, scan server, recording manager and recorder.
REM Nothing is written, no command is sent. GenAcqTE.vi must be running for the analyser part.
REM Result: logs\acquisition_test\readonly_test_latest.log and error_log_latest.log
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\readonly_test.py --acquisition %*
:end
echo.
pause
