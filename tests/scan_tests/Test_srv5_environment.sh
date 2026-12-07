#!/bin/bash
# Double-click (file manager: Run): can a program of ours run on srv5 (the data writing moved off srv11)? The data
# recorder there and srv5 through ssh, read only. Report: reports/srv5_environment_<server>_<time>.txt
# (tools/lib/srv5_env_test.sh).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/lib/srv5_env_test.sh" "$@"
