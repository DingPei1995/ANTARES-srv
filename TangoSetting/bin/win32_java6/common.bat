REM -------------------------------------------------------------
REM be sure TANGO_HOST is defined
REM -------------------------------------------------------------
IF NOT DEFINED TANGO_HOST (
 ECHO TANGO_HOST is not defined. Aborting!
 ECHO Please define a TANGO_HOST env. var. pointing to your TANGO database.
 ECHO TANGO_HOST syntax is tango_database_host::tango_database_port [e.g. venus::20000].
 PAUSE
 GOTO SCRIPT_END
)

REM -------------------------------------------------------------
REM tango java main paths
REM -------------------------------------------------------------

set CLASSPATH=
set CLASSPATH=%CLASSPATH%;%TANGO_ROOT%\share\java6\*
set CLASSPATH=%CLASSPATH%;%TANGO_ROOT%\share\java6\jtango\*

REM -------------------------------------------------------------
REM JAVA ENV VAR
REM -------------------------------------------------------------
set LANG=en_EN.utf8 
