#!/bin/bash
# Double-click (file manager: Run) AFTER the scan tests: the data sync of the NeXus files of test_data/ to the data
# storage (spool /nfs/srv5/spool1/tangorecorder/<project>/python_control), checked, and whether they reach Ruche.
# Report: reports/data_sync_<server>_<time>.txt (tools/data_sync_test.sh). Nothing is sent to Tango.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/data_sync_test.sh" "$@"
