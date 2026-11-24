@echo off
REM (Tests_done: run on the operation PC on 2026-11-24 during a COOX Map; it still works from this folder.)
REM ONE read-only check for the acquisition update (Analyser page, GenAcqTE.vi interfaces, ScanServer,
REM RecordingManager) + a SNAPSHOT of the real readings of the whole interface (for the simulation).
REM Made so that it does not disturb a measurement in progress:
REM   - writes nothing, sends no Tango command, sends nothing to the TCP server of GenAcqTE.vi
REM   - reads the analyser image once only; reads are spaced (20 per second at most); opens no window
REM   - then watches 5 minutes (only reading) what the users' measurement does
REM Closing this window at any time is harmless. Longer watch: Run_Beamline_Check.bat --watch 900
REM Result: send ONE file, logs\beamline_check\beamline_check_<time>.zip (selected in Explorer at the end)
cd /d "%~dp0.."
call "%~dp0..\tools\find_python.bat"
if not defined ANTARES_PY goto end
echo Python: %ANTARES_PY%
"%ANTARES_PY%" tools\beamline_check.py %*
if exist "logs\beamline_check\beamline_check_latest.zip" explorer /select,"%~dp0..\logs\beamline_check\beamline_check_latest.zip"
:end
echo.
pause
