@ECHO OFF

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=admin.astor.Astor

set CLASSPATH=%TANGO_ROOT%\share\java\*

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% %1
