#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: Prep_chamber_sample_stage alone, on the real Tango system, read only, or able to act when the access switch (Access_switch.sh) is on WRITE.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../run.sh" control --module prep --tango "$@"
