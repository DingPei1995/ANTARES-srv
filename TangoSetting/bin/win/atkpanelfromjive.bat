@ECHO OFF

GOTO SCRIPT_BEGIN
######################################################################
#
# Author:   G. Viguier
# Date:     07/13/2018
# Purpose:  Launch ATKPanel from JIVE
#           
######################################################################
:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win32\atkpanel.bat %2

:SCRIPT_END