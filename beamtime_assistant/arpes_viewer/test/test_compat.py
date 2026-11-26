"""What has to hold for the program to run on the lab server (srv12):
Python 3.6.13, numpy 1.15, scipy 1.5, matplotlib 3.3, tkinter -- and no
PyQt5, pyqtgraph or h5py. Checked on the source, so it runs on any Python."""
import ast
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAM_DIRS = ("ui", "tools", "loader")

#: Not on srv12, or not for the program itself (h5py is test-only here).
MISSING_ON_SERVER = ("PyQt5", "PyQt6", "PySide2", "pyqtgraph", "h5py", "psutil")

#: The parts of the full ARPES viewer this version deliberately leaves out.
LEFT_OUT = ("tools.process", "tools.volume", "tools.peaks", "tools.dispersion",
            "tools.spin", "tools.cutops", "tools.degrid", "tools.bz2d",
            "tools.bz3d", "tools.moire", "ui.figure", "ui.process", "ui.volume",
            "ui.fit", "ui.cutops", "ui.degrid", "loader.cassiopee",
            "loader.cassiopee_spin", "loader.maestro_loader")


def program_files():
    paths = [os.path.join(ROOT, "ARPES_viewer.py"), os.path.join(ROOT, "version.py")]
    for folder in PROGRAM_DIRS:
        for name in sorted(os.listdir(os.path.join(ROOT, folder))):
            if name.endswith(".py"):
                paths.append(os.path.join(ROOT, folder, name))
    return paths


def imported_modules(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module
            for alias in node.names:
                yield "%s.%s" % (node.module, alias.name)


@pytest.mark.parametrize("path", program_files(), ids=lambda p: os.path.relpath(p, ROOT))
def test_python36_syntax_and_imports(path):
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    kwargs = {}
    if sys.version_info >= (3, 8):
        kwargs["feature_version"] = (3, 7)      # the oldest ast can check
    tree = ast.parse(source, path, **kwargs)
    for node in ast.walk(tree):
        assert type(node).__name__ != "NamedExpr", "walrus operator (3.8+)"
        if isinstance(node, ast.arguments):
            assert not getattr(node, "posonlyargs", []), "positional-only (3.8+)"
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            assert "annotations" not in [a.name for a in node.names], \
                "from __future__ import annotations is 3.7+"
    for module in imported_modules(tree):
        top = module.split(".")[0]
        assert top not in MISSING_ON_SERVER, "%s is not installed on srv12" % module
        assert top != "dataclasses", "use compat.dataclasses (3.6 has none)"
        assert module not in LEFT_OUT, "%s is left out of this version" % module


def test_the_left_out_modules_are_gone():
    for module in LEFT_OUT:
        path = os.path.join(ROOT, *module.split(".")) + ".py"
        assert not os.path.exists(path), path
