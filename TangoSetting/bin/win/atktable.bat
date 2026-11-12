@ECHO OFF

GOTO SCRIPT_BEGIN
######################################################################
#
# Purpose:  Launch atktable
#           
######################################################################
:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=tool_panels.atktable.MainPanel

set CLASSPATH=%TANGO_ROOT%\share\java\*

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% %1

:SCRIPT_END
