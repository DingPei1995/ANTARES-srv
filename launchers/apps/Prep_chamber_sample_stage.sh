#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Prep_chamber_sample_stage alone, on the real Tango system, READING only.
# To act on the beamline, open it from the main panel of ANTARES_Operate.sh.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../run.sh" control --module prep --tango --read-only "$@"
