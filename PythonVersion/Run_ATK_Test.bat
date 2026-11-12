@echo off
REM ATK connection test: ATKPanel (-ro), Jive (-r), Astor (-db_ro). Read-only, nothing is sent to Tango.
REM Result: logs\atk_test\atk_test_latest.log
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\atk_test.py %*
:end
echo.
pause
