#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: ARPES viewer (the Beamtime Assistant's).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" arpes "$@"
