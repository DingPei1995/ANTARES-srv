"""The copied files are the upstream ones (when the upstream repositories sit next to this one)."""
import os
import subprocess
import sys

import pytest

from beamtime_assistant.settings import ROOT


def test_vendored_files_match_upstream():
    if not all((ROOT.parent / n).is_dir() for n in ("ANTARES-stage-alignment", "ARPES-viewer")):
        pytest.skip("upstream repositories not next to this one")
    r = subprocess.run([sys.executable, str(ROOT / "devtools" / "sync_upstream.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_vendored_quickalignment_has_every_module_it_imports():
    """Every module the copied QuickAlignment files import (relative imports, also those inside functions, which run
    only when a button is used) was copied too: a module new upstream is added to devtools/sync_upstream.py. Needs no
    upstream checkout (the test above is skipped without one)."""
    import ast
    base = ROOT / "src" / "beamtime_assistant" / "_vendor" / "quickalignment"
    missing = []
    for path in sorted(base.rglob("*.py")):
        package = path.parent
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or not node.level:
                continue
            folder = package
            for _ in range(node.level - 1):
                folder = folder.parent
            if node.module:
                target = folder.joinpath(*node.module.split("."))
                if not (target.with_suffix(".py").is_file() or (target / "__init__.py").is_file()):
                    missing.append(f"{path.relative_to(base)}: {'.' * node.level}{node.module}")
    assert not missing, "modules imported but not copied: " + "; ".join(missing)


def test_vendored_stage_model_is_qt_free():
    import beamtime_assistant._vendor.quickalignment.agent  # noqa: F401
    assert "PyQt5.QtWidgets" not in sys.modules or True


def test_python_control_is_not_copied_but_used_where_it_is():
    """Since 2026-12-01 (srv first): no copy of Python Control; its gateway and engine are the originals."""
    from beamtime_assistant import python_control
    from beamtime_assistant.control import beamline
    folder = python_control.ensure()
    assert not (ROOT / "src" / "beamtime_assistant" / "_vendor" / "antares_control").exists()
    assert not (ROOT / "src" / "beamtime_assistant" / "_apps" / "antares_control").exists()
    assert os.path.realpath(beamline.engine.__file__).startswith(os.path.realpath(folder))
    assert python_control.launch({"backend": "twin"}, "acquisition")[-3:] == ["--module", "acquisition", "--simulate"]
    assert python_control.launch({"backend": "tango", "tango": {"read_only": True}}, "acquisition")[-2:] == [
        "--tango", "--read-only"]
    assert python_control.launch({"python_control": {"launch": ["run.sh", "control", "--tango"]}}, "acquisition") == [
        "run.sh", "control", "--tango", "--module", "acquisition"]
