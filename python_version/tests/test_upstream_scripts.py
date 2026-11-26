# -*- coding: utf-8 -*-
"""The converted upstream test scripts (they print one line per check and end with a total)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUN = ("import sys; sys.path.insert(0, %r); import conftest; sys.argv = [%r]; "
       "exec(compile(open(%r).read(), %r, 'exec'), {'__name__': '__main__', '__file__': %r})")


def run_script(name):
    path = os.path.join(HERE, name)
    out = subprocess.run([sys.executable, "-c", RUN % (HERE, path, path, path, path)], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=600)
    return out.returncode, out.stdout


@pytest.mark.parametrize("name, done", [("test_presets_interlock.py", "ALL "), ("test_catalog.py", " 0 failed")])
def test_script(name, done):
    code, text = run_script(name)
    assert code == 0 and done in text, text[-2000:]


def test_tango_backend_with_real_pytango():
    pytest.importorskip("tango")
    code, text = run_script("test_tango_backend.py")
    assert code == 0 and "ALL " in text, text[-2000:]
