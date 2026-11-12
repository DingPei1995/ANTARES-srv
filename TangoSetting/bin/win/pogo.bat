@ECHO OFF

GOTO SCRIPT_BEGIN
REM **********************************************************************
REM *
REM * Revision: start-pogo.bat
REM * Author:   N.leclercq
REM * Date:     04/25/2003
REM * Purpose:  Launch Pogo
REM *
REM **********************************************************************
:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %TANGO_ROOT%/share/;%TANGO_ROOT%/share/java/pogo/org.tango.tools.pogo.gui-Pogo-9.6.31.jar org.tango.pogo.pogo_gui.Pogo %*

:SCRIPT_END
