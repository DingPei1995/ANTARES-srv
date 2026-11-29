"""srv12's own files (run on a development machine): python -m pytest tests

The programs themselves are tested upstream; here: the copies are unchanged, site/sitecustomize.py does what it
says, and every launcher reaches run.sh with read-only forced unless it is an *_Operate launcher."""
import os
import re
import subprocess
import sys
import textwrap

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTROL = os.path.join(REPO, "programs", "python_control")


def run_in_control(code, tmp_path, **env):
    """Python in Python Control's folder, with only site/ on PYTHONPATH (as run.sh starts it)."""
    root = tmp_path / "TangoRoot"
    (root / "bin" / "linux").mkdir(parents=True)
    for tool in ("atkpanel", "jive", "astor"):
        script = root / "bin" / "linux" / tool
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
    environ = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "ANTARES_OPERATE")}
    environ.update(PYTHONPATH=os.path.join(REPO, "site"), TANGO_ROOT=str(root), **env)
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=CONTROL, env=environ,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout, str(root)


@pytest.mark.skipif(sys.platform == "win32", reason="the servers are Linux")
def test_tango_tools_through_the_linux_scripts(tmp_path):
    out, root = run_in_control("""
        from runtime import atk, tango_tools
        import tools.readonly_test as rt
        r = atk.find_tango_root({})
        print(r)
        print(atk.command_line("a/b/c", r, True))
        print(tango_tools.command_line("jive", r, True))
        print(tango_tools.command_line("astor", r, False))
        print(rt.WARNING_CATEGORIES)
    """, tmp_path)
    lines = out.splitlines()
    assert lines[0] == root
    assert lines[1] == str([root + "/bin/linux/atkpanel", "-ro", "a/b/c"])
    assert lines[2] == str([root + "/bin/linux/jive", "-r"])
    assert lines[3] == str([root + "/bin/linux/astor"])
    assert "INVALID_QUALITY" in lines[4]


@pytest.mark.parametrize("operate, argv, unlock", [
    ("", ["--tango", "--read-only"], False),
    ("", ["--tango"], False),                     # the settings shipped: read only, locked
    ("1", ["--tango"], True),                     # *_Operate.sh: read only, can be unlocked in the window
    ("1", ["--tango", "--read-only"], False),     # --read-only always wins
    ("1", ["--simulate"], False),
])
def test_operate_only_unlocks_the_switch(tmp_path, operate, argv, unlock):
    out, _ = run_in_control("""
        from config import settings
        s = settings.load(%r)
        print(s["read_only"], s["allow_unlock_in_ui"])
    """ % argv, tmp_path, ANTARES_OPERATE=operate)
    assert out.split() == ["True", str(unlock)]


def launchers():
    for folder, _, files in os.walk(os.path.join(REPO, "launchers")):
        for name in files:
            if name.endswith(".sh"):
                yield os.path.join(folder, name)


@pytest.mark.parametrize("path", sorted(launchers()), ids=os.path.basename)
def test_launchers(path):
    text = open(path, encoding="utf-8").read()
    assert os.access(path, os.X_OK)
    line = [l for l in text.splitlines() if l.startswith("exec ")][0]
    rel = re.search(r'\)/(\S*run\.sh)"', line).group(1)
    assert os.path.normpath(os.path.join(os.path.dirname(path), rel)) == os.path.join(REPO, "run.sh")
    program = line.split('run.sh"')[1].split()[0]
    assert program in ("control", "viewer", "assistant", "arpes")
    if program == "control":
        assert ("--read-only" in line) != path.endswith("_Operate.sh")
        assert "--tango" in line
        assert ("ANTARES_OPERATE=1" in text) == path.endswith("_Operate.sh")
    if program == "assistant":
        assert "--tango" in line


def test_shell_scripts_parse():
    for path in [os.path.join(REPO, n) for n in ("run.sh", "install.sh", "check.sh")] + list(launchers()):
        subprocess.run(["bash", "-n", path], check=True)


def test_copies_are_upstream():
    """programs/ = the upstream commits (only where the upstream checkouts sit next to this repository)."""
    upstream = [os.path.join(os.path.dirname(REPO), n) for n in ("ANTARES-Python-Control", "ANTARES-beamtime-advisor")]
    if not all(os.path.isdir(os.path.join(p, ".git")) for p in upstream):
        pytest.skip("upstream checkouts not next to this repository")
    out = subprocess.run([sys.executable, os.path.join(REPO, "devtools", "sync_programs.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_check_sh_imports_the_readonly_test():
    """Run as a script (python tools/readonly_test.py) the module is __main__ and sitecustomize cannot add
    WARNING_CATEGORIES: the test then stops with a NameError (srv11, 2026-11-29)."""
    text = open(os.path.join(REPO, "check.sh"), encoding="utf-8").read()
    assert "import sys, tools.readonly_test as t; sys.exit(t.main())" in text
    assert '"$PY" tools/readonly_test.py' not in text
