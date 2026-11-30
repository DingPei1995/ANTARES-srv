@echo off
REM (Tests_done: run on 2026-11-12; result: ORBnativeCharCodeSet=UTF-8 fixes the latin-1 units. Kept for a new PC or PyTango version.)
REM Read-only: where does PyTango fail on the latin-1 units? Result: logs\encoding_probe_latest.log
cd /d "%~dp0.."
call "%~dp0..\tools\find_python.bat"
if not defined ANTARES_PY goto end
"%ANTARES_PY%" tools\encoding_probe.py %*
:end
echo.
pause
