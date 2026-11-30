#!/bin/sh
source /etc/bashrc

applet_name=fr.esrf.tangoatk.widget.attribute.Trend
. $TANGO_ROOT/bin/linux/common.sh

export CLASSPATH
java -DTANGO_HOST=$TANGO_HOST $applet_name $1


