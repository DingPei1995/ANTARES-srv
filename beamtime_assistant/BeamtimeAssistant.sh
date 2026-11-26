#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the Beamtime Assistant's main panel, with the Python
# of the beamline servers (python_version/run_python.sh finds it and sets its paths). Options as BeamtimeAssistant.pyw.
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
exec "$HERE/../python_version/run_python.sh" "$HERE/BeamtimeAssistant.pyw" "$@"
