#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Beamtime Assistant's main panel, reading the beamline through Tango (read only;
# agent control off, as in programs/beamtime_advisor/configs/assistant.json).
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../run.sh" assistant --tango --motors tango "$@"
