#!/bin/bash
# Double-click (file manager: Run) AFTER the scan tests: the folders of the data on srv5 and Ruche and the copies of
# the NeXus files (local fallback -> srv5 -> Ruche), checked with SHA-256.
# Report: reports/data_sync_<server>_<time>.txt (tools/data_sync_test.sh). Nothing is sent to Tango.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/data_sync_test.sh" "$@"
