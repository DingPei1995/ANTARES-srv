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
REM JAVA ENV VAR
REM -------------------------------------------------------------
set TANGO_JAVA_ROOT=%TANGO_ROOT%\share\java
set LANG=en_EN.utf8 

if NOT DEFINED JVM_OPTS (
    set JVM_OPTS=-Dlogback.configurationFile=%TANGO_JAVA_ROOT%\logback.xml
)
