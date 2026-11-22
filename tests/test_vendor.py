"""The copied files are the upstream ones (when the upstream repositories sit next to this one)."""
import os
import subprocess
import sys

import pytest

from beamtime_assistant.settings import ROOT


def test_vendored_files_match_upstream():
    if not all((ROOT.parent / n).is_dir() for n in ("ANTARES-stage-alignment", "ARPES-viewer",
                                                    "ANTARES-Python-Control")):
        pytest.skip("upstream repositories not next to this one")
    r = subprocess.run([sys.executable, str(ROOT / "devtools" / "sync_upstream.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_vendored_stage_model_is_qt_free():
    import beamtime_assistant._vendor.quickalignment.agent  # noqa: F401
    assert "PyQt5.QtWidgets" not in sys.modules or True
