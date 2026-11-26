"""Test set-up: the repository root on the path, and a private config
folder so a test run never touches ``~/.arpes_viewer``.

The tests write their synthetic ANTARES files with h5py (as the beamline
servers' Python has it, version 2.8).
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import compat  # noqa: E402
compat.boot()


@pytest.fixture(autouse=True)
def _private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    os.makedirs(str(tmp_path / "home"), exist_ok=True)
