#!/bin/bash
# Double-click (file manager: Run): where the data work is done and what it costs srv11 (memory, CPU, writing speed
# to srv5, the hosts of the data devices, can srv5 run programs). Measures only. Report: reports/resources_<server>_
# <time>.txt (tools/lib/resource_test.sh).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../tools/lib/resource_test.sh" "$@"
