@ECHO OFF

set TANGO_ROOT=%~dp0\..\..

CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=jive3.MainPanel

set CLASSPATH=%TANGO_ROOT%\share\java\*

set %JVM_OPTS%=%JVM_OPTS% -DATKPANEL=%TANGO_ROOT%\bin\win\atkpanelfromjive.bat

start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% %1
