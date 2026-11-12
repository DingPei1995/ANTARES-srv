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

IF {%1} == {} (

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% atktuning.MainPanel -nocmd atktuning_attributes.txt
 
)

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% atktuning.MainPanel %1 %2 

:SCRIPT_END
