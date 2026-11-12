@ECHO OFF

GOTO SCRIPT_BEGIN
######################################################################
#
# Revision: start-atktuning.bat
# Author:   A.Buteau
# Date:     14/02/2018
# Purpose:  Launch ATKTuning
#           
######################################################################
:SCRIPT_BEGIN

set TANGO_ROOT=%~dp0\..\..
set FONTNAME="Dialog,0,14"
CALL %TANGO_ROOT%\bin\win\common.bat 

set MAIN_CLASS=atktuning.MainPanel

set CLASSPATH=%TANGO_ROOT%\share\java\*

if "%~1" == "" goto help_usage
if "%~2" == "" goto args_config_file_only
goto args_fontname_and_config_file

:help_usage
echo "Usage : atktuning config_file OR atktuning FontName Config_file "
echo "where  FontName : Font name is specified between quotes as name,style,size (ex Dialog,1,14) where 0=PLAIN 1=BOLD 2=ITALIC"
echo "and where Config_file : ASCII texte file containing list of Tango attributes to display" 
echo "===> For example : atktuning "dialog,1,16" config_file.txt 
exit /b 1

: args_config_file_only
set CONFIG_FILENAME=%1
echo "Starting application with Fontname" = %FONTNAME% " and CONFIG_FILENAME= "%CONFIG_FILENAME%
goto STARTING

: args_fontname_and_config_file
set FONTNAME=%~1
set CONFIG_FILENAME=%2
echo "Starting application with Fontname" = %FONTNAME% " and CONFIG_FILENAME= "%CONFIG_FILENAME%
goto STARTING

:STARTING
start javaw %JVM_OPTS% %EXTRA_JVM_ARGUMENTS% -cp %CLASSPATH% %MAIN_CLASS% -cmd -w -f %FONTNAME% -sb %CONFIG_FILENAME%

:SCRIPT_END
