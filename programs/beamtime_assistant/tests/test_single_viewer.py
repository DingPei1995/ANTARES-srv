"""One ARPES viewer per server and user (viewer_side.one_viewer): a second start ends at once (the open one is asked
to come to the front) and the first stays open."""
import os
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.skipif(sys.platform.startswith("win"), reason="local sockets of the servers")
def test_second_arpes_viewer_brings_the_first_forward(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path), PYTHONPATH=os.path.join(ROOT, "src"),
               ARPES_VIEWER_CONFIG_DIR=str(tmp_path / "cfg"))
    first = subprocess.Popen([sys.executable, "-m", "beamtime_assistant.viewer_app"], cwd=ROOT, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from PyQt5.QtCore import QCoreApplication
        QCoreApplication.instance() or QCoreApplication([])
        from beamtime_assistant.ui import single_instance
        os.environ["HOME"] = str(tmp_path)
        deadline = time.time() + 90
        while time.time() < deadline and first.poll() is None:
            if single_instance.show_running("arpes-viewer", 300):
                break
            time.sleep(0.5)
        assert first.poll() is None, first.stderr.read().decode()[-2000:]
        start = time.time()
        second = subprocess.run([sys.executable, "-m", "beamtime_assistant.viewer_app"], cwd=ROOT, env=env,
                                capture_output=True, text=True, timeout=90)
        assert second.returncode == 0, second.stderr[-2000:]
        assert time.time() - start < 60
        assert first.poll() is None                     # the first one is still open
    finally:
        first.kill()
        first.wait(10)
