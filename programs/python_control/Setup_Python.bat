@echo off
REM Run ONCE on a PC where "python" is not found (e.g. Python installed from an offline kit
REM without the PATH option). It:
REM   1. finds python.exe (or asks for its path) and writes it to python_path.txt,
REM   2. checks that PyQt5, PyTango, numpy and matplotlib can be imported,
REM   3. creates shortcuts in the folder "Shortcuts" (double-click them instead of the .pyw files),
REM   4. only if you answer Y: makes .pyw files open with this pythonw.exe for YOUR Windows user
REM      (HKCU registry, no administrator rights; nothing else is changed).
cd /d "%~dp0"
call "%~dp0tools\find_python.bat"
if defined ANTARES_PY goto have
echo Where is python.exe?  Example: C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python314\python.exe
echo (In PowerShell this finds it:  Get-ChildItem C:\ -Filter python.exe -Recurse -ErrorAction SilentlyContinue ^| Select FullName )
set "ANTARES_PYTHON="
set /p ANTARES_PYTHON=Full path of python.exe, or the folder that contains it: 
call "%~dp0tools\find_python.bat"
if not defined ANTARES_PY goto fail
:have
echo.
echo Python found: %ANTARES_PY%
"%ANTARES_PY%" --version
> python_path.txt echo %ANTARES_PY%
echo Written to python_path.txt (the Run_*.bat files in Tests_done use it).
echo.
"%ANTARES_PY%" -c "import PyQt5.QtCore as q; print('PyQt5   OK', q.PYQT_VERSION_STR, '/ Qt', q.QT_VERSION_STR)" || echo PyQt5   MISSING: the interface cannot start
"%ANTARES_PY%" -c "import tango; print('PyTango OK', tango.__version__)" || echo PyTango MISSING: the real Tango connection cannot work
"%ANTARES_PY%" -c "import numpy; print('numpy   OK', numpy.__version__)" || echo numpy   missing (the Data viewer, the Trend and the scans use it)
"%ANTARES_PY%" -c "import matplotlib; print('matplotlib OK', matplotlib.__version__)" || echo matplotlib missing (only the live stage schematic of Main Chamber Positions uses it)
echo.
if not exist Shortcuts mkdir Shortcuts
for %%F in (ANTARES ANTARES_Tango_ReadOnly Data_Acquisition Data_Acquisition_Tango_ReadOnly) do call :shortcut "%~dp0%%F.pyw" "%~dp0Shortcuts\%%F.lnk"
for %%F in ("%~dp0apps\*.pyw") do call :shortcut "%%~fF" "%~dp0Shortcuts\%%~nF.lnk"
echo Shortcuts created in the folder Shortcuts (they start %ANTARES_PYW%, no console window).
echo.
set "ANSWER=N"
set /p ANSWER=Also open every .pyw file with this Python for your Windows user (HKCU)? [y/N] 
if /i not "%ANSWER%"=="Y" goto done
reg add "HKCU\Software\Classes\.pyw" /ve /d "ANTARES.PythonNoConFile" /f >nul
reg add "HKCU\Software\Classes\ANTARES.PythonNoConFile\shell\open\command" /ve /d "\"%ANTARES_PYW%\" \"%%1\" %%*" /f >nul
echo .pyw files now open with %ANTARES_PYW% (if Windows still asks, choose it once in "Open with").
goto done
:fail
echo That path does not run Python 3. Nothing was changed.
:done
echo.
pause
goto :eof

:shortcut
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%~2'); $s.TargetPath='%ANTARES_PYW%'; $s.Arguments='\"%~1\"'; $s.WorkingDirectory='%~dp1'; $s.Save()" >nul 2>&1
exit /b 0
