@ECHO OFF
REM
REM Define the CLASSPATH
REM

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win32_java6\common.bat 

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% fr.esrf.logviewer.Main %1
