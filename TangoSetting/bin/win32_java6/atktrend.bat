@ECHO OFF

GOTO SCRIPT_BEGIN

:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win32_java6\common.bat 

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% fr.esrf.tangoatk.widget.attribute.Trend %1 %2

:SCRIPT_END
