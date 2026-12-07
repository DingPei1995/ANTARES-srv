import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
# the live folder of Python Control's scans (read by its Data viewer): the tests' own, never the real one. Set before
# acquisition/engine.py is imported (it reads it once); the Assistant itself no longer moves it (control/beamline.py)
os.environ.setdefault("ANTARES_LIVE_DIR", __import__("tempfile").mkdtemp(prefix="bta_tests_live_"))

BIG_ENVELOPE = {"max_step": {"st": 50, "sz": 50, "sn": 50, "srn": 90, "srz": 50, "pix": 300, "piy": 300, "optic": 5}}


@pytest.fixture
def make_assistant(tmp_path):
    """An Assistant on the digital twin in a temporary data folder (settings overrides as keywords)."""
    from beamtime_assistant.assistant import Assistant

    def make(**overrides):
        over = {"data_folder": str(tmp_path / "data"), "backend": "twin"}
        over.update(overrides)
        return Assistant(overrides=over, headless=overrides.pop("headless", False) if "headless" in overrides else False)
    return make


@pytest.fixture
def twin_l2(make_assistant):
    """Autonomy L2 with an envelope that lets every step of the loop run without a person."""
    return make_assistant(autonomy="L2", envelope=BIG_ENVELOPE)


@pytest.fixture(autouse=True)
def _own_link_file(tmp_path, monkeypatch):
    """The workbench's link file of a test stays in its own folder (agent/link.py)."""
    monkeypatch.setenv("BTA_LINK_FILE", str(tmp_path / "workbench.json"))
    # Python Control's global optic in use (Current optics) and data connection state: the test's own files
    monkeypatch.setenv("ANTARES_OPTICS_FILE", str(tmp_path / "current_optics.json"))
    monkeypatch.setenv("ANTARES_RUCHE_LINK_FILE", str(tmp_path / "ruche_link.json"))
    monkeypatch.setenv("ANTARES_LAST_PROJECT_FILE", str(tmp_path / "last_project.json"))
