@ECHO OFF

GOTO SCRIPT_BEGIN

:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=fr.esrf.tangoatk.widget.attribute.Trend

set CLASSPATH=%TANGO_ROOT%\share\java\*

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% %1 %2

:SCRIPT_END
