#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Beamtime Assistant's main panel on Tango. Read only with agent control
# off, or, with the access switch (Access_switch.sh) on WRITE, able to act: every move and scan through its safety checks and approved in
# its window (site/sitecustomize.py). Failed or refused writes: error_logs/.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" assistant --tango --motors tango "$@"
