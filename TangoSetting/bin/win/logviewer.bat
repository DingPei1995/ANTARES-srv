@ECHO OFF

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=org.tango.log.viewer.LogViewer

set CLASSPATH=%TANGO_ROOT%\share\java\*

rem Add zeromq to classpath that is mandatory for logviwer but exclude from all other applications
set CLASSPATH=%CLASSPATH%;%TANGO_ROOT%\share\java\zeromq\*

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% %1
