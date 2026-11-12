@echo off
REM Finds a working Python 3 and sets ANTARES_PY (python.exe) and ANTARES_PYW (pythonw.exe).
REM Used by the Run_*.bat files of Tests_done:  call "%~dp0..\tools\find_python.bat"
REM Order: python_path.txt (written by Setup_Python.bat) > variable ANTARES_PYTHON > py launcher >
REM        usual install folders > python on the PATH (the Microsoft Store placeholder is skipped).
set "ANTARES_PY="
set "ANTARES_PYW="
set "_AROOT=%~dp0.."
if not exist "%_AROOT%\python_path.txt" goto _a_env
set "_ACAND="
set /p _ACAND=<"%_AROOT%\python_path.txt"
if defined _ACAND set "_ACAND=%_ACAND:"=%"
call :_atry "%_ACAND%"
if defined ANTARES_PY goto _a_found
:_a_env
if defined ANTARES_PYTHON call :_atry "%ANTARES_PYTHON:"=%"
if defined ANTARES_PY goto _a_found
for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do if not defined ANTARES_PY call :_atry "%%P"
if defined ANTARES_PY goto _a_found
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python314\python.exe" "%ProgramFiles%\Python314\python.exe" "C:\Python314\python.exe" "D:\Python314\python.exe" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%ProgramFiles%\Python313\python.exe" "C:\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python312\python.exe") do if not defined ANTARES_PY call :_atry %%P
if defined ANTARES_PY goto _a_found
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "C:\Python3*") do if not defined ANTARES_PY call :_atry "%%~fD\python.exe"
if defined ANTARES_PY goto _a_found
for /f "delims=" %%P in ('where python 2^>nul') do if not defined ANTARES_PY call :_atry "%%P"
if defined ANTARES_PY goto _a_found
echo.
echo Python 3 was not found on this PC.
echo Run Setup_Python.bat once: it asks for the path of python.exe and remembers it in python_path.txt.
echo.
exit /b 1
:_a_found
for %%D in ("%ANTARES_PY%") do set "ANTARES_PYW=%%~dpDpythonw.exe"
if not exist "%ANTARES_PYW%" set "ANTARES_PYW=%ANTARES_PY%"
exit /b 0

:_atry
if "%~1"=="" exit /b 0
REM a folder is accepted too: its python.exe is used
if exist "%~1\python.exe" call :_atry "%~1\python.exe"
if defined ANTARES_PY exit /b 0
if not exist "%~1" exit /b 0
echo %~1| find /i "WindowsApps" >nul && exit /b 0
"%~1" -c "import sys; sys.exit(0 if sys.version_info[0] == 3 else 1)" >nul 2>&1 && set "ANTARES_PY=%~1"
exit /b 0
