#!/bin/bash
# Double-click (file manager: Run) or start from a terminal: the ARPES viewer, with the Python of
# the beamline servers (python_version/run_python.sh finds it and sets its paths).
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
exec "$HERE/../../python_version/run_python.sh" "$HERE/ARPES_viewer.py" "$@"
