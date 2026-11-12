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

set CLASSPATH=
CALL %TANGO_ROOT%\bin\win32_java6\common.bat


IF NOT DEFINED TMPLT (
 SET TMPLT=%TANGO_ROOT%\bin\win32_java6\pogo-templates-6.2.0
)

IF NOT DEFINED HTML_DIR (
 SET HTML_DIR=..\doc\doc_html
)

SET JAVA=java
IF "%1"=="" (
 SET JAVA=start javaw
)

%JAVA% %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH%;%TANGO_JAVA_ROOT%\pogo-6.2.2.jar -DHTML_DIR=%HTML_DIR% -DATTR_SOLEIL=TRUE -DTEMPL_HOME=%TMPLT% pogo.appli.PogoAppli %*

:SCRIPT_END
