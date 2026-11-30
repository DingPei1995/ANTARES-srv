#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Beamtime Assistant's main panel on Tango. With the access switch on WRITE
# (the default) it may act: every move and scan through its safety checks and approved in its window; on READ read only. Its Motor
# positions and Data acquisition cards open Python Control's own program (the same windows as its launchers); the AI assistant card is
# hidden (site/sitecustomize.py). Failed or refused writes: error_logs/.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" assistant --tango --motors tango "$@"
