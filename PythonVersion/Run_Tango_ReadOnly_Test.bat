@echo off
REM Read-only test of the Tango connection. Nothing is written, no command is sent.
REM Result: logs\tango_test\error_log_latest.log
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\readonly_test.py %*
:end
echo.
pause
