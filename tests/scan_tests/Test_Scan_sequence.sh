#!/bin/bash
# Double-click (file manager: Run): scan test of "Scan sequence (combine scans)". Data acquisition opens with that window; set the
# parameters, run the scan(s), then close the program: every real scan writes a NeXus file in test_data/ and the report
# goes to reports/scan_test_sequence_<server>_<time>.txt (tools/lib/scan_test.sh).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/lib/scan_test.sh" sequence "$@"
