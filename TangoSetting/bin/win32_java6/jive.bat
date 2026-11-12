@ECHO OFF

GOTO SCRIPT_BEGIN
######################################################################
#
# Revision: start-jive.bat
# Author:   N.leclercq
# Date:     04/25/2003
# Purpose:  Launch Jive
#           
######################################################################
:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win32_java6\common.bat 

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% jive3.MainPanel -r

:SCRIPT_END
