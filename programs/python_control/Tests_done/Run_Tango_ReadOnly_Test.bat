@echo off
REM (Tests_done: this test was run on the operation PC on 2026-11-12; it still works from this folder.)
REM Read-only test of the Tango connection. Nothing is written, no command is sent.
REM Result: logs\tango_test\error_log_latest.log
cd /d "%~dp0.."
call "%~dp0..\tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\readonly_test.py %*
:end
echo.
pause
