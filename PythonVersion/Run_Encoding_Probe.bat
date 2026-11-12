@echo off
REM Read-only: where does PyTango fail on the latin-1 units? Result: logs\encoding_probe_latest.log
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto end
"%ANTARES_PY%" tools\encoding_probe.py %*
:end
echo.
pause
