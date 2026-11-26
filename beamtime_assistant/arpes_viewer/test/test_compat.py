"""What has to hold for the program to run on the beamline servers (srv12, srv11): Python 3.6.13,
numpy 1.15, scipy 1.5, matplotlib 3.3, h5py 2.8, tkinter -- and no PyQt5 or pyqtgraph.

``arpes_viewer`` is converted from the Beamtime Assistant's copy by ``devtools/port36.py arpes_viewer``:
every module of it must import here. The Tk windows (``tkviewer``) are written for 3.6."""
import ast
import importlib
import os
import pkgutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MISSING_ON_SERVER = ("PyQt5", "PyQt6", "PySide2", "pyqtgraph", "psutil")


def tk_files():
    paths = [os.path.join(ROOT, "ARPES_viewer.py"), os.path.join(ROOT, "version.py")]
    for name in sorted(os.listdir(os.path.join(ROOT, "tkviewer"))):
        if name.endswith(".py"):
            paths.append(os.path.join(ROOT, "tkviewer", name))
    return paths


def imported_modules(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module


@pytest.mark.parametrize("path", tk_files(), ids=lambda p: os.path.relpath(p, ROOT))
def test_tk_windows_python36_and_no_qt(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    for node in ast.walk(tree):
        assert type(node).__name__ != "NamedExpr", "walrus operator (3.8+)"
        if isinstance(node, ast.arguments):
            assert not getattr(node, "posonlyargs", []), "positional-only (3.8+)"
    for module in imported_modules(tree):
        assert module.split(".")[0] not in MISSING_ON_SERVER, "%s is not on the servers" % module


def test_every_converted_module_imports():
    import arpes_viewer
    failed = []
    for info in pkgutil.walk_packages(arpes_viewer.__path__, "arpes_viewer."):
        try:
            importlib.import_module(info.name)
        except Exception as exc:                        # noqa: BLE001
            failed.append("%s: %s" % (info.name, exc))
    assert not failed, "\n".join(failed)


def test_the_old_srv12_port_is_gone():
    for folder in ("ui", "tools", "loader", os.path.join("compat", "pyfive")):
        assert not os.path.exists(os.path.join(ROOT, folder)), folder
    assert "PyQt5" not in sys.modules
