"""srv12's own files (run on a development machine): python -m pytest tests

The programs themselves are tested upstream; here: the copies are unchanged, site/sitecustomize.py does what it
says, and every launcher reaches run.sh, where the access switch (launchers/Access_switch.sh) decides read or write."""
import json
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
    environ = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "ANTARES_ACCESS")}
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


@pytest.mark.parametrize("access, argv, read_only, unlock", [
    ("", ["--tango"], True, False),               # no switch: locked
    ("read", ["--tango"], True, False),
    ("write", ["--tango"], False, True),          # control enabled, the window can lock it again
    ("write", ["--tango", "--read-only"], True, False),   # --read-only always wins (check.sh)
    ("write", ["--simulate"], True, False),
    ("WRITE", ["--tango"], True, False),          # only the exact word
])
def test_access_switch(tmp_path, access, argv, read_only, unlock):
    out, _ = run_in_control("""
        from config import settings
        s = settings.load(%r)
        print(s["read_only"], s["allow_unlock_in_ui"])
    """ % argv, tmp_path, ANTARES_ACCESS=access)
    assert out.split() == [str(read_only), str(unlock)]


ASSISTANT = os.path.join(REPO, "programs", "beamtime_assistant")


def run_python(code, cwd, extra_path="", **env):
    environ = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "ANTARES_ACCESS", "ANTARES_ERROR_LOGS", "ANTARES_OPERATION_LOGS")}
    environ.update(PYTHONPATH=os.path.join(REPO, "site") + extra_path, **env)
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=cwd, env=environ,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_beamtime_assistant_opens_python_controls_own_program():
    """One window for both programs: the Assistant's Motor positions / Data acquisition = Python Control through
    run.sh; its AI assistant card hidden."""
    out = run_python("""
        from beamtime_assistant import settings
        s = settings.load(None, {"backend": "tango"})
        print(s["python_control"]["launch"]); print(s["ui"]["ai_assistant"])
    """, ASSISTANT, ":" + os.path.join(ASSISTANT, "src"), ANTARES_ACCESS="write")
    launch, shown = out.splitlines()
    assert launch == str(["env", "-u", "ANTARES_DETACHED", "-u", "ANTARES_FOREGROUND", os.path.join(REPO, "run.sh"),
                          "control", "--tango"]) and shown == "False"


@pytest.mark.parametrize("access, backend, open_", [
    ("", "tango", False),                         # no switch: read only, agent control off
    ("read", "tango", False),
    ("write", "tango", True),                     # may act: still the safety checks and the approval queue
    ("WRITE", "tango", False),                    # only the exact word
    ("write", "twin", False),                     # the tango section only matters on Tango
])
def test_access_switch_beamtime_assistant(access, backend, open_):
    out = run_python("""
        from beamtime_assistant import settings
        t = settings.load(None, {"backend": %r})["tango"]
        print(t["read_only"], t["allow_unlock"], t["agent_control_enabled"])
    """ % backend, ASSISTANT, ":" + os.path.join(ASSISTANT, "src"), ANTARES_ACCESS=access)
    assert out.split() == [str(not open_), str(open_), str(open_)]


GATEWAY_TEST = """
    import glob, os, sys
    {imports}
    gw_module.ROOT = os.environ["ANTARES_ERROR_LOGS"]          # its own logs/actions.log: not in the repository
    class Backend:
        name, host = "fake", "nowhere"
        def write_attribute(self, device, attribute, value):
            raise RuntimeError("Tango said no")
        def command(self, device, name, argument=None):
            return None
    gw = Gateway(Backend(), read_only=False, allow_unlock=True)
    gw.command("a/b/c", "Init")                                # in the day file of operation_logs/
    gw.command("a/b/c", "On")                                  # OK: not logged
    try:
        gw.write_attribute("i12-c-cx1/ex/st", "position", 1.5)
    except RuntimeError:
        pass
    try:
        gw.emergency_command("a/b/c", "Stop", "test")          # OK
    except Exception:
        pass
    gw.set_read_only(True)
    try:
        gw.command("a/b/c", "Off")
    except ReadOnlyError:
        pass
    ops = glob.glob(os.path.join(os.environ["ANTARES_OPERATION_LOGS"], "operations_*.log"))
    assert len(ops) == 1 and "OK command a/b/c/Init()" in open(ops[0]).read(), ops
    assert not os.path.exists(os.path.join(gw_module.ROOT, "logs", "operations"))
    print(open(glob.glob(os.path.join(os.environ["ANTARES_ERROR_LOGS"], "write_errors_*.log"))[0]).read())
"""


@pytest.mark.parametrize("where", ["python_control", "assistant"])
def test_write_errors_logged(tmp_path, where):
    if where == "python_control":
        cwd, extra, imports = CONTROL, "", "from tango_access import gateway as gw_module"
    else:                                           # the Beamtime Assistant uses Python Control where it is
        cwd, extra = ASSISTANT, ":" + os.path.join(ASSISTANT, "src")
        imports = ("from beamtime_assistant import python_control\n    python_control.ensure()\n"
                   "    from tango_access import gateway as gw_module")
    imports += "\n    Gateway, ReadOnlyError = gw_module.Gateway, gw_module.ReadOnlyError"
    logs = tmp_path / "error_logs"
    out = run_python(GATEWAY_TEST.format(imports=imports), cwd, extra, ANTARES_ERROR_LOGS=str(logs),
                     ANTARES_OPERATION_LOGS=str(tmp_path / "operation_logs"), ANTARES_ACCESS="write")
    entries = [e for e in out.strip().split("\n\n") if e.strip()]
    assert len(entries) == 2, out
    failed, refused = entries
    assert " FAILED write i12-c-cx1/ex/st/position = 1.5 | RuntimeError: Tango said no" in failed
    assert "where: " in failed and "(write)" in failed
    assert "Traceback" in failed and "    RuntimeError: Tango said no" in failed.splitlines()
    assert " REFUSED command a/b/c/Off() | ReadOnlyError" in refused
    assert "Traceback" not in refused
    for entry in entries:                         # who asked: the line of the test that called the gateway
        assert "called from (innermost last):" in entry and "<string>:" in entry


@pytest.mark.parametrize("path", ["error_logs/write_errors_2026-01-01.log", "operation_logs/operations_2026-01-01.log"])
def test_log_folders(path):
    assert os.path.isfile(os.path.join(REPO, os.path.dirname(path), "README.md"))
    assert subprocess.run(["git", "-C", REPO, "check-ignore", "-q", path]).returncode == 0


SWITCH = os.path.join(REPO, "launchers", "Access_switch.sh")
SERVER_TEST = os.path.join(REPO, "launchers", "Server_test.sh")


def launchers():
    for folder, _, files in os.walk(os.path.join(REPO, "launchers")):
        for name in files:
            if name.endswith(".sh") and os.path.join(folder, name) not in (SWITCH, SERVER_TEST):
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
        assert "--read-only" not in line          # the access switch decides (run.sh, sitecustomize)
        assert "--tango" in line
    if program == "assistant":
        assert "--tango" in line


def test_shell_scripts_parse():
    for path in ([os.path.join(REPO, n) for n in ("run.sh", "install.sh", "check.sh", "tools/archive/find_tango_trend.sh",
                                                       "tools/lib/server_test.sh", "tools/archive/test_trend_launcher.sh",
                                                       "tools/archive/test_new_scans.sh", "tools/archive/test_vacuum_colours.sh",
                                                       "tools/lib/scan_test.sh", "tools/lib/data_connection_test.sh",
                                                       "tools/lib/resource_test.sh", "tools/lib/srv5_env_test.sh",
                                                       "tools/lib/ruche_access_test.sh", "tools/archive/test_beamline_energy.sh",
                                                       "tools/archive/test_motor_limits.sh")]
                 + list(launchers()) + [SWITCH, SERVER_TEST]):
        subprocess.run(["bash", "-n", path], check=True)


def test_the_assistant_has_no_copy_of_python_control():
    """Since 2026-12-01 ("srv first"): no copy of Python Control inside the Beamtime Assistant; it imports
    programs/python_control where it is (src/beamtime_assistant/python_control.py)."""
    src = os.path.join(REPO, "programs", "beamtime_assistant", "src", "beamtime_assistant")
    assert not os.path.exists(os.path.join(src, "_vendor", "antares_control"))
    assert not os.path.exists(os.path.join(src, "_apps", "antares_control"))
    assert not os.path.exists(os.path.join(src, "ui", "acquisition.py"))

def test_check_sh_imports_the_readonly_test():
    """Run as a script (python tools/readonly_test.py) the module is __main__ and sitecustomize cannot add
    WARNING_CATEGORIES: the test then stops with a NameError (srv11, 2026-11-29)."""
    text = open(os.path.join(REPO, "check.sh"), encoding="utf-8").read()
    assert "import sys, tools.readonly_test as t; sys.exit(t.main())" in text
    assert '"$PY" tools/readonly_test.py' not in text


def test_access_switch_script(tmp_path):
    """Access_switch.sh read|write: the file run.sh reads, the icon's name, the log."""
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    icon = home / "Desktop" / "antares-Access_switch.desktop"
    icon.write_text("[Desktop Entry]\nName=old\n")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "ANTARES_DESKTOP")}
    env["HOME"] = str(home)
    snippet = ["bash", "-c", 'source <(sed -n "/access switch/,/^fi$/p" "$0"); echo $ANTARES_ACCESS',
               os.path.join(REPO, "run.sh")]
    out = subprocess.run(snippet, env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "write"                  # no file: write (the default since 2026-11-30)
    for mode, word in (("write", "WRITE"), ("read", "READ ONLY")):
        subprocess.run([SWITCH, mode], env=env, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        assert (home / ".antares_access").read_text().strip() == mode
        assert "Name=ANTARES access: %s" % word in icon.read_text()
    out = subprocess.run(["bash", "-c", 'source <(sed -n "/access switch/,/^fi$/p" "$0"); echo $ANTARES_ACCESS',
                          os.path.join(REPO, "run.sh")], env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "read"


def test_find_tango_trend(tmp_path):
    """tools/archive/find_tango_trend.sh (read only): finds the ATK Trend class in TangoRoot's jars; without DISPLAY
    it writes the settings file and opens nothing."""
    import zipfile
    root = tmp_path / "TangoRoot"
    (root / "bin" / "linux").mkdir(parents=True)
    (root / "share" / "java").mkdir(parents=True)
    (root / "bin" / "linux" / "atkpanel").write_text("#!/bin/sh\njava -cp x atkpanel.MainPanel \"$@\"\n")
    (root / "bin" / "linux" / "atktrend").write_text("#!/bin/sh\njava fr.esrf.tangoatk.widget.attribute.Trend $1\n")
    with zipfile.ZipFile(root / "share" / "java" / "org.tango-controls.atk-ATKWidget-9.3.31.jar", "w") as z:
        z.writestr("fr/esrf/tangoatk/widget/attribute/Trend.class", b"")
    env = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
    env.update(TANGO_ROOT=str(root), ANTARES_PYTHON=sys.executable)
    env["ANTARES_REPORTS"] = str(tmp_path / "reports")
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "find_tango_trend.sh")], env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert out.returncode == 0, out.stderr
    assert "FOUND fr.esrf.tangoatk.widget.attribute.Trend in " in out.stdout
    assert "RESULT: the ATK Trend class is there" in out.stdout
    assert "DISPLAY is not set: nothing opened" in out.stdout
    assert "bin/linux/atktrend (TangoRoot's own start script of the Trend)" in out.stdout
    assert "ANSWER: not asked" in out.stdout
    reports = list((tmp_path / "reports").glob("trend_*.txt"))
    assert len(reports) == 1 and "FOUND fr.esrf" in reports[0].read_text()
    assert os.access(SERVER_TEST, os.X_OK)
    assert os.access(os.path.join(REPO, "launchers", "Server_test.sh"), os.X_OK)    # started from launchers/
    assert subprocess.run(["git", "-C", REPO, "check-ignore", "-q", "reports/trend_srv12_x.txt"]).returncode == 0
    settings = open(os.path.join(REPO, "logs", "tango_trend_test", "antares_test_trend.txt")).read()
    assert "dv0_name:'ans/ca/machinestatus/current'" in settings and "dv_number:2" in settings


@pytest.mark.skipif(sys.platform == "win32", reason="the servers are Linux")
def test_trend_is_the_atk_trend_on_the_servers(tmp_path):
    """Python Control's Trend on Tango starts TangoRoot's bin/linux/atktrend (found through site/sitecustomize.py's
    TangoRoot search, as on srv11)."""
    out, root = run_in_control("""
        import os
        from runtime import atk, atk_trend
        from config import settings
        script = os.path.join(os.environ["TANGO_ROOT"], "bin", "linux", "atktrend")
        open(script, "w").write("#!/bin/sh\\n")
        os.chmod(script, 0o755)
        print(settings.DEFAULTS["trend_tool"])
        print(atk_trend.command_line(atk.find_tango_root({}), "f.txt"))
    """, tmp_path)
    lines = out.splitlines()
    assert lines[0] == "atk"
    assert lines[1] == str([root + "/bin/linux/atktrend", "f.txt"])


def test_trend_launcher_test_without_display(tmp_path):
    """tools/archive/test_trend_launcher.sh: without DISPLAY it starts nothing and still writes its report."""
    env = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
    env["ANTARES_REPORTS"] = str(tmp_path)
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_trend_launcher.sh")], env=env, capture_output=True,
                         text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert out.returncode == 0, out.stderr
    assert "DISPLAY is not set: nothing started" in out.stdout and '"trend_tool": "atk"' in out.stdout
    assert len(list(tmp_path.glob("trend_launcher_*.txt"))) == 1


def test_the_current_server_tests_and_the_printer_colour_email_review_alarm_servers_stability_motor_limits_archived(
        tmp_path):
    """tools/ keeps only the current tests (owner 2026-12-07): the M1A correction test, the scan timing test and the
    motor DISABLE test (2026-12-16); the double-click runs them, in simulation here (no display: no question), each
    writing its report.
    The printer test, the colour email test, the alarm review, the alarm test and the servers survey (srv12
    2026-12-16), the stability check (2026-12-15), the motor limits test (2026-12-11) and the recording test
    (2026-12-07) were done and archived; they still run without sending or printing anything (no display here)."""
    top = sorted(os.listdir(os.path.join(REPO, "tools")))
    assert [n for n in top if n not in ("lib", "archive", "__pycache__")] == [
        "m1a_lock_check.py", "motor_disable_check.py", "scan_timing_check.py", "test_m1a_lock.sh",
        "test_motor_disable.sh", "test_scan_timing.sh"], top
    assert '"$REPO"/tools/*.sh' in open(os.path.join(REPO, "tools", "lib", "server_test.sh")).read()
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "ANTARES_ACCESS", "ANTARES_TEST_LOGIN")}
    env.update(ANTARES_REPORTS=str(tmp_path), ANTARES_PYTHON=sys.executable, ANTARES_TEST_SIMULATE="1",
               ANTARES_SIM_SNAPSHOT="off", ANTARES_NEXUS_DIR=str(tmp_path / "nexus"),
               ANTARES_SCAN_TIMING_FILE=str(tmp_path / "scan_timing.jsonl"), HOME=str(tmp_path))
    out = subprocess.run([SERVER_TEST], env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    assert out.returncode == 0, out.stdout + out.stderr
    for prefix, says in (("m1a_lock_", "RESULT"), ("scan_timing_", "RESULT Swept fit"),
                         ("motor_disable_", "RESULT summary region")):
        report = list(tmp_path.glob(prefix + "*.txt"))
        assert len(report) == 1, (prefix, out.stdout)
        text = report[0].read_text()
        assert "exit code: 0" in text and says in text, text
        report[0].unlink()
    env["HOME"] = os.environ.get("HOME", str(tmp_path))
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_printers.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=120,
                         stdin=subprocess.DEVNULL)
    report = list(tmp_path.glob("printers_*.txt"))
    assert out.returncode == 0 and len(report) == 1, out.stdout + out.stderr
    assert "test page: not asked" in report[0].read_text()
    for path in list(tmp_path.glob("printers_*")) + list(tmp_path.glob("print_test_*")):
        path.unlink()
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_html_mail.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    report = list(tmp_path.glob("html_mail_*.txt"))
    assert out.returncode == 0 and len(report) == 1, out.stdout + out.stderr
    assert "test email: not asked" in report[0].read_text()
    report[0].unlink()
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "send_alarm_review.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    review = [r for r in tmp_path.glob("alarm_review_*.txt") if "_mail_" not in r.name]
    assert out.returncode == 0 and len(review) == 1, out.stdout + out.stderr
    text = review[0].read_text()
    assert "send: no" in text and "(SendMail), answer" not in text and "exit code (write): 0" in text, text
    for path in tmp_path.glob("alarm_review_*"):
        path.unlink()
    for script, prefix in (("test_alarms.sh", "alarms_"), ("test_servers.sh", "servers_")):
        out = subprocess.run([os.path.join(REPO, "tools", "archive", script)],
                             env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL)
        report = list(tmp_path.glob(prefix + "*.txt"))
        assert out.returncode == 0 and len(report) == 1, out.stdout + out.stderr
        text = report[0].read_text()
        assert "exit code: 0" in text, text
        if script == "test_alarms.sh":
            assert "send a test email to %DING: no" in text, text
            if "PyTango is not available" not in text:
                assert "test email: not asked" in text, text
        report[0].unlink()
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_stability.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=120,
                         stdin=subprocess.DEVNULL)
    report = list(tmp_path.glob("stability_*.txt"))
    assert out.returncode == 0 and len(report) == 1, out.stdout + out.stderr
    text = report[0].read_text()
    assert "Stability check - READ ONLY" in text and "=== 1. What Python Control" in text \
        and "=== 4. Network disks" in text and "rescue folders" in text and "exit code: 0" in text, text
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text), "an IP address in a report of a public repository"
    report[0].unlink()
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_motor_limits.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    report = list(tmp_path.glob("motor_limits_*.txt"))
    assert out.returncode == 0 and len(report) == 1 and "Motor limits in Tango - READ ONLY" in report[0].read_text()
    report[0].unlink()
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_recording_config.sh")],
                         env=dict(env, ANTARES_NO_FINAL_BOX="1"), capture_output=True, text=True, timeout=300,
                         stdin=subprocess.DEVNULL)
    assert out.returncode == 0, out.stderr
    report = list(tmp_path.glob("recording_config_*.txt"))
    lib = list(tmp_path.glob("tango_lib_all_*.json.gz"))
    assert len(report) == 1 and len(lib) == 1
    body = report[0].read_text()
    assert "exit code: 0" in body and "DEVICE storage/management/recordingmanager.1" in body
    for part in ("=== 2. The other devices of the storage domain", "FILES AND FOLDERS NAMED", "THE DATABASE: domains",
                 "=== 5. The Tango library of the whole database", "WRITTEN:"):
        assert part in body, part
    sys.path.insert(0, CONTROL)
    from acquisition import data_format
    assert data_format.library_file(str(tmp_path)) == str(lib[0])


def test_coox_recording_list_is_made_from_the_srv12_report(tmp_path):
    """tools/lib/coox_recording.py turns the srv12 report (RecordingManager's lists, TangoRecorder's schemas) and
    the library into data/coox_recording.json: the committed file is what it makes."""
    report = os.path.join(REPO, "reports", "recording_config_srv12_2026-12-07_160019.txt")
    if not os.path.exists(report):
        pytest.skip("the srv12 report was removed from reports/ (the list stays in data/coox_recording.json)")
    sys.path.insert(0, os.path.join(REPO, "tools", "lib"))
    import coox_recording
    made = coox_recording.build(report,
                                os.path.join(CONTROL, "data", "tango_lib", "tango_lib_all_srv12_2026-12-07_160019.json.gz"))
    with open(coox_recording.OUT, encoding="utf-8") as fh:
        assert json.load(fh) == json.loads(json.dumps(made))
    contexts = {i["context"] for i in made["items"]}
    assert contexts == {"default", "mbsdata", "post_acq"} and not made["devices_without_schema"]
    frame = {(i["device"], i["attribute"]) for i in made["items"] if i["context"] == "mbsdata"}
    assert ("i12-m-cx1/ex/pi", "Xmao") in frame and ("i12-m-c04/op/mono1", "energy") in frame


def test_new_scans_and_vacuum_colours_checks(tmp_path):
    """The earlier server tests (new scans, read only, dry runs; vacuum colours). In simulation here: every section
    runs, the gateway is read only, the 2D size check and the rotation trajectory are reported."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "ANTARES_ACCESS")}
    env.update(ANTARES_REPORTS=str(tmp_path), ANTARES_PYTHON=sys.executable, ANTARES_TEST_SIMULATE="1",
               ANTARES_OPTIC="ZP", ANTARES_ORANGE="PI.2 C04")
    out = subprocess.run([os.path.join(REPO, "tools", "archive", "test_new_scans.sh")], env=dict(env, ANTARES_NO_FINAL_BOX="1"),
                         capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    assert out.returncode == 0, out.stderr
    subprocess.run([os.path.join(REPO, "tools", "archive", "test_vacuum_colours.sh")], env=env, capture_output=True, text=True,
                   timeout=600, stdin=subprocess.DEVNULL, check=True)
    text = out.stdout
    assert "READ ONLY: True" in text and "exit code: 0" in text
    for part in ("=== 1.", "=== 2.", "=== 3.", "=== 4.", "=== 5.", "=== 6."):
        assert part in text
    assert "computed to keep the sample point" in text and '"Slices saved in the file" = 20' in text
    assert "Motor scan on S-Rn (keep the sample point), dry run" in text and "REFUSED" not in text.split("=== 4.")[0]
    assert "i12-m-cx1/op/cap-mt-rz" in text
    assert "SigRay vs MCP" in text and "dry run: finished" in text and "[dry run] start the MCP camera" in text
    assert len(list(tmp_path.glob("new_scans_*.txt"))) == 1
    # then the vacuum colours (how COOX decides green / orange): every gauge and pump, the summary, the answer
    report = list(tmp_path.glob("vacuum_colours_*.txt"))
    assert len(report) == 1
    vacuum = report[0].read_text()
    assert "orange on the COOX vacuum screen now (the user): PI.2 C04" in vacuum and "=== Summary" in vacuum
    assert "i12-m-cx1/vi/jpen.2" in vacuum and "Python Control today" in vacuum and "exit code: 0" in vacuum


SCAN_TESTS = os.path.join(REPO, "tests", "scan_tests")


@pytest.mark.parametrize("name", sorted(n for n in os.listdir(SCAN_TESTS) if n.endswith(".sh")))
def test_scan_test_files(name):
    """tests/scan_tests/Test_*.sh: one double-click each; tools/lib/scan_test.sh with a window Data acquisition knows
    (Test_Data_connection.sh: tools/lib/data_connection_test.sh)."""
    path = os.path.join(SCAN_TESTS, name)
    assert os.access(path, os.X_OK)
    subprocess.run(["bash", "-n", path], check=True)
    line = [l for l in open(path, encoding="utf-8").read().splitlines() if l.startswith("exec ")][0]
    tools = {"Test_Data_connection.sh": "data_connection_test.sh", "Test_Resources.sh": "resource_test.sh",
             "Test_srv5_environment.sh": "srv5_env_test.sh", "Test_Ruche_access.sh": "ruche_access_test.sh"}
    if name in tools:
        tool = tools[name]
        rel = re.search(r'\)/(\S*%s)"' % re.escape(tool), line).group(1)
        assert os.path.normpath(os.path.join(SCAN_TESTS, rel)) == os.path.join(REPO, "tools", "lib", tool)
        return
    rel = re.search(r'\)/(\S*scan_test\.sh)"', line).group(1)
    assert os.path.normpath(os.path.join(SCAN_TESTS, rel)) == os.path.join(REPO, "tools", "lib", "scan_test.sh")
    window = line.split('scan_test.sh"')[1].split()[0]
    assert window in ("spem", "focus", "map_cut", "photon_energy", "sequence", "motor_scan", "sigray_mcp")


def test_scan_test_script():
    script = os.path.join(REPO, "tools", "lib", "scan_test.sh")
    assert os.access(script, os.X_OK)
    subprocess.run(["bash", "-n", script], check=True)
    text = open(script, encoding="utf-8").read()
    assert "--module acquisition --tango --open" in text and "ANTARES_SCAN_SESSION" in text
    assert "ANTARES_FOREGROUND=1" in text and "test_data" in text


def test_nexus_fallback_folder_is_test_data(tmp_path):
    """On the servers the NeXus files go to srv5; test_data/ is the local fallback (site/sitecustomize.py)."""
    out, _ = run_in_control("""
        import os
        from acquisition import nexus_file
        print(nexus_file.local_folder({}))
        print(os.environ.get("HDF5_USE_FILE_LOCKING"))
        """, tmp_path)
    assert out.split() == [os.path.join(REPO, "test_data"), "FALSE"]


NEXUS_RUNS = r"""
import json, os, sys, time, warnings
sys.path.insert(0, os.environ["APPS"])
from acquisition import engine, nexus_file
engine.RESULTS = os.path.join(os.environ["TMP"], "res")
engine.LIVE_DIR = os.path.join(engine.RESULTS, "_live")
from tango_access import gateway as gwm
from tango_access.backend_sim import SimBackend
gw = gwm.Gateway(SimBackend(None, snapshot=False), read_only=False, allow_unlock=True, log_read_errors=False)
m = engine.ScanManager(gw)
m.config["energy_dependent_scans"] = {"available": True}   # the files as once calibrated (greyed until then)
m.set_setup("no_beam_no_optic")
REG = {"enabled": True, "mode": "Fixed", "lens_mode": "L4Ang0d8", "pass_energy": "PE050", "fix_energy": 95.0,
       "step_time_ms": 10, "n_scans": 1}
runs = [("map_cut", {"regions": [dict(REG, position="All", deflx_from=-1.0, deflx_to=1.0, deflx_step=1.0)],
                     "positions": [{"enabled": True}]}),
        ("photon_energy", {"hv_start": 100, "hv_end": 100.5, "hv_step": 0.25, "regions": [REG]}),
        ("spem", {"mode": "fine", "x_from": 100, "x_to": 102, "x_step": 1, "y_from": 100, "y_to": 101, "y_step": 1,
                  "dwell_s": 0.01}),
        ("focus", {"y_axis": "PI X", "x_from": -20, "x_to": -19, "x_step": 1, "y_from": 100, "y_to": 102,
                   "y_step": 1, "dwell_s": 0.01}),
        ("motor_scan", {"x_axis": "S-T", "x_from": 1, "x_to": 2, "x_step": 0.5, "regions": [REG],
                        "keep": "Total intensity"}),
        ("beamline_alignment", {"m1a_from": 0, "m1a_to": 1, "n_steps": 3, "integration_s": 0}),
        ("sigray_mcp", {"x_from": 110, "x_to": 112, "x_step": 1, "y_from": 50, "y_to": 60, "y_step": 10}),
        ("beamline_scan", {"x_axis": "M3Z", "x_from": 0, "x_to": 2, "x_step": 1, "use_mcp": True, "dwell_s": 0.01}),
        ("beamline_scan_2d", {"x_axis": "Grating Rx", "x_from": 0, "x_to": 1, "x_step": 1, "y_axis": "M1 (A+B+C)",
                              "y_from": 0, "y_to": 2, "y_step": 1, "dwell_s": 0.01, "image_of": "Diode C05",
                              "at_end": "Stay at the end"})]
out = {}
for sid, params in runs + [("spem_stopped", None), ("map_spatial", None)]:
    if sid == "map_spatial":                            # a Map in the spatial lens mode L4MSpat5
        params = json.loads(json.dumps(runs[0][1]))
        params["regions"][0]["lens_mode"] = "L4MSpat5"
        m.start("map_cut", params)
        key = sid
    elif params is None:                                # a SPEM image stopped after 3 of 30 points
        sid, params = "spem", dict(runs[2][1], x_to=109, y_to=102)
        m.start(sid, params)
        while len(m.points) < 3:
            time.sleep(0.02)
        m.stop()
        key = "spem_stopped"
    else:
        m.start(sid.replace("_2d", ""), params)
        key = sid
    while m.is_busy():
        time.sleep(0.05)
    path = sorted(os.path.join(os.environ["ANTARES_NEXUS_DIR"], f) for f in os.listdir(os.environ["ANTARES_NEXUS_DIR"]))[-1]
    from arpes_viewer.loader.beamlines import antares
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        scan = antares.load_soleil_nxs(path)
        cube = scan.value4d if scan.value4d is not None else scan.value
        out[key] = {"state": m.status()["state"], "kind": scan.kind, "shape": list(cube.shape),
                    "sum": float(sum(float(abs(v).sum()) for v in [cube[i] for i in range(cube.shape[0])])),
                    "labels": scan.labels, "no_angle": bool(scan.info.get("scan.no_angle_axis")),
                    "channels": scan.info.get("curve.channels"),
                    "rows": [r["title"] for r in antares.list_datasets(path)]}
print(json.dumps(out))
"""


@pytest.mark.parametrize("per_point", [False, True])
def test_nexus_files_open_in_arpes_viewer(tmp_path, per_point):
    """Every scan of Data acquisition (simulation) writes a .nxs that ARPES viewer's own ANTARES loader opens, as
    the beamline's files: Map, kz map (photon energy), SPEM (4D), focus, sensor curves and images; also a SPEM
    image stopped after 3 points; a Map in the spatial lens mode L4MSpat5, whose slit axis ARPES viewer labels as a
    position (no k conversion). per_point: the same with the card Data format reading the sample temperature
    and the ring current at every point (scan_data/data_NN): every file opens as before, same kind and shape."""
    apps = os.path.join(REPO, "programs", "beamtime_assistant", "src", "beamtime_assistant", "_apps")
    fmt = tmp_path / "data_format.json"
    if per_point:
        fmt.write_text(json.dumps({"snapshot": [{"device": "i12-m-c04/op/mono1", "attribute": "energy"}],
                                   "per_point": [{"device": "i12-m-cx1/ex/tc.2", "attribute": "temperature"},
                                                 {"device": "ans/ca/machinestatus", "attribute": "current"}]}))
    out, _ = run_in_control(NEXUS_RUNS, tmp_path, APPS=apps, TMP=str(tmp_path),
                            ANTARES_NEXUS_DIR=str(tmp_path / "test_data"), ANTARES_DATA_FORMAT_FILE=str(fmt))
    if per_point:                                       # the values are in the files
        import h5py
        files = sorted((tmp_path / "test_data").glob("*.nxs"))
        with h5py.File(str(files[0]), "r") as fh:       # the Map
            sd = fh["MapCut_0001/scan_data"]
            names = sorted(str(sd[k].attrs.get("long_name", "")) for k in sd if k in ("data_13", "data_14"))
        assert names == ["ans/ca/machinestatus/current", "i12-m-cx1/ex/tc.2/temperature"], names
    r = json.loads(out.strip().splitlines()[-1])
    assert r["map_cut"]["kind"] == "map" and r["map_cut"]["shape"] == [3, 90, 120]
    assert r["map_cut"]["labels"]["k"] == "Angle along slit (\u00b0)" and not r["map_cut"]["no_angle"]
    # the spatial lens mode L4MSpat5 (Python Control writes slit_axis; ARPES viewer >= fee5fec reads it)
    assert r["map_spatial"]["kind"] == "map" and r["map_spatial"]["labels"]["k"] == "Position along slit (mm)"
    assert r["map_spatial"]["no_angle"]
    assert r["photon_energy"]["kind"] == "kz_map" and r["photon_energy"]["shape"][0] == 3
    assert r["spem"]["kind"] == "spem_4d" and r["spem"]["shape"] == [2, 3, 20, 120]   # 20 slices saved (default)
    assert r["spem"]["labels"]["x"] == "PIX (\u00b5m)" and r["spem"]["labels"]["y"] == "PIY (\u00b5m)"
    assert r["focus"]["kind"] == "spem_4d" and r["focus"]["shape"] == [3, 2, 20, 120]
    assert r["motor_scan"]["kind"] == "mdc" and r["beamline_alignment"]["kind"] == "mdc"
    assert r["sigray_mcp"]["kind"] == "cut" and r["sigray_mcp"]["shape"] == [2, 3]
    # the Beamline scan (staff): ARPES viewer titles its motor and detectors as the beamline names them
    assert r["beamline_scan"]["kind"] == "mdc" and r["beamline_scan"]["labels"]["x"] == "M3Z (UU)"
    channels = r["beamline_scan"]["channels"].split("|")    # with Data format's values too when per_point
    assert {"MCP (CX0)", "Diode C05", "Diode CX0"} <= set(channels) and len(channels) == (5 if per_point else 3)
    assert r["beamline_scan_2d"]["kind"] == "cut" and r["beamline_scan_2d"]["shape"] == [3, 2]
    rows = sorted(t.split(" against ")[0] for t in r["beamline_scan_2d"]["rows"])
    assert {"Diode C05", "Diode CX0"} <= set(rows) and len(rows) == (4 if per_point else 2)
    assert r["spem_stopped"]["state"] == "stopped" and r["spem_stopped"]["kind"] == "spem_4d"
    assert r["spem_stopped"]["shape"][:2] == [3, 10] and r["spem_stopped"]["sum"] > 0
    assert all(v["sum"] > 0 for v in r.values())


def test_scan_test_report(tmp_path):
    """tools/lib/scan_test_report.py: the session record, the .nxs files of the test checked, one per real scan."""
    data = tmp_path / "test_data"
    session = tmp_path / "session.log"
    session.write_text("2026-11-30 10:00:01  SPEM\n2026-11-30 10:00:09  FINISHED: 4 points\n"
                       "2026-11-30 [dry run] 10:01:00  DRY RUN: FINISHED: 4 points\n")
    run_in_control("""
        import numpy as np
        from acquisition import nexus_file
        class S(object):
            id, title = "spem", "SPEM"
        w = nexus_file.NexusFile({})
        w.begin(S(), {}, {"setup": "no_beam_no_optic"})
        for k in range(1, 5):
            w.point(k, {"ix": (k - 1) // 2, "iy": (k - 1) % 2, "nx": 2, "ny": 2, "x": 0.0, "y": 0.0, "total": 1.0 * k,
                        "image": np.ones((3, 4), dtype=np.int32), "energies": [90.0, 0.1, 4], "angles": [0.0, 1.0, 3]})
        w.end("finished", "4 points")
        """, tmp_path, ANTARES_NEXUS_DIR=str(data))
    environ = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "scan_test_report.py"), "--session",
                          str(session), "--data", str(data), "--since", "2000-01-01 00:00:00", "--repo", str(tmp_path)],
                         cwd=CONTROL, env=environ, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "FINISHED: 4 points" in out.stdout and "2 scan(s) ended: 1 real, 1 dry run(s)" in out.stdout
    assert "spem, state finished, 4 point(s)" in out.stdout and "scan_data/data_12 [2, 2, 3, 4]" in out.stdout
    assert "1 file(s) (0 moved to Ruche)\n" in out.stdout
    # a proposal's file: written in the srv5 staging folder, checked, then moved to Ruche (not readable here)
    staging = tmp_path / "staging" / "S1_2026-12-01_12-00-00.nxs"
    session.write_text("2026-12-01 12:00:01  SPEM\n"
                       "2026-12-01 12:00:01  NeXus file (written point by point, in the background): %s   [srv5 staging]\n"
                       "2026-12-01 12:00:09  FINISHED: 4 points\n"
                       "2026-12-01 12:00:10  checked before the move to Ruche: S1.nxs: spem, state finished, 4 point(s)\n"
                       "2026-12-01 12:00:12  SAVED on Ruche: /nfs/ruche-antares/antares-users/20260700/A/"
                       "S1_2026-12-01_12-00-00.nxs (checksum OK; staging copy removed)\n" % staging)
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "scan_test_report.py"), "--session",
                          str(session), "--data", str(tmp_path / "empty"), "--since", "2000-01-01 00:00:00"],
                         cwd=CONTROL, env=environ, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "MOVED TO RUCHE: /nfs/ruche-antares/antares-users/20260700/A/S1_2026-12-01_12-00-00.nxs" in out.stdout
    assert "MISSING" not in out.stdout and "1 file(s) (1 moved to Ruche)\n" in out.stdout


def test_data_connection_test(tmp_path):
    """tools/lib/data_connection_test.py (Test_Data_connection.sh, read only): a com-antares scan file on "Ruche" checked,
    a proposal's file still in the staging folder, an old fetched copy, a connection left by a program that ended,
    the scan lock free."""
    soleil, spool = tmp_path / "soleil", tmp_path / "spool"
    for folder in (soleil / "com-antares", spool, tmp_path / "users"):
        folder.mkdir(parents=True)
    state = tmp_path / "link.json"
    run_in_control("""
        import os, time
        import numpy as np
        from acquisition import nexus_file, ruche_link
        link = ruche_link.RucheLink(%r, %r, %r, state_file=%r)
        link.connect("com-antares", sample="S1")
        class S(object):
            id, title = "map_cut", "Map/Cut Scan"
        w = nexus_file.NexusFile({}, link.staging_dir(), "BLS")
        w.begin(S(), {}, {})
        w.point(1, {"x": 0.0, "image": np.ones((3, 4), dtype=np.int32), "energies": [90.0, 0.1, 4],
                    "angles": [0.0, 1.0, 3]})
        w.end("finished", "1 point")
        link.refresh()
        work = os.path.join(%r, "20260700", ".antares")
        for sub in ("writing", "viewer_cache"):
            os.makedirs(os.path.join(work, sub))
        open(os.path.join(work, "writing", "S2.nxs"), "wb").write(b"x" * 1000)
        old = os.path.join(work, "viewer_cache", "old.nxs")
        open(old, "wb").write(b"x")
        os.utime(old, (time.time() - 3 * 86400, time.time() - 3 * 86400))
        """ % (str(tmp_path / "users"), str(soleil), str(spool), str(state), str(spool)), tmp_path)
    environ = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "ANTARES_ACCESS")}
    environ.update(PYTHONPATH=os.path.join(REPO, "site"), ANTARES_SPOOL_ROOT=str(spool),
                   ANTARES_SOLEIL_ROOT=str(soleil), ANTARES_RUCHE_LINK_FILE=str(state),
                   ANTARES_SCAN_LOCK_DIR=str(tmp_path), ANTARES_NEXUS_FALLBACK=str(tmp_path / "test_data"))
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "data_connection_test.py")], cwd=CONTROL,
                         env=environ, capture_output=True, text=True, timeout=120)
    text = out.stdout
    assert out.returncode == 0, text + out.stderr
    assert "project com-antares" in text and "NOT running: left by a crash" in text
    assert "-- project com-antares" in text and "staging: empty" in text and "S1/BLS_" in text
    assert "-- project 20260700" in text and "NOT on Ruche yet" in text and "S2.nxs" in text
    assert "1 older than a day" in text
    assert "map_cut, state finished, 1 point(s)" in text
    assert "=== 4. The scan lock" in text and "  free" in text


def test_resource_test_in_simulation():
    """tools/lib/resource_test.py (Test_Resources.sh) measures only: srv11's memory, the mounts, the writing speed, a
    simulated NeXus writing (memory and time per point)."""
    environ = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "ANTARES_ACCESS")}
    environ.update(PYTHONPATH=os.path.join(REPO, "site"), ANTARES_TEST_SIMULATE="1", ANTARES_RESOURCE_MB="2",
                   QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "resource_test.py")], cwd=CONTROL, env=environ,
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr
    for text in ("=== 1. srv11 now", "=== 4. Writing speed", "20 points: handed to the writer", "peak"):
        assert text in out.stdout, out.stdout


def test_srv5_environment_test_parses_and_reads_nothing_in_simulation():
    """tools/lib/srv5_env_test.py: its remote commands parse as bash; in simulation it reads nothing."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("srv5_env_test", os.path.join(REPO, "tools", "lib", "srv5_env_test.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    subprocess.run(["bash", "-n"], input=module.REMOTE, text=True, check=True)
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "srv5_env_test.py")], capture_output=True,
                         text=True, timeout=60, env=dict(os.environ, ANTARES_TEST_SIMULATE="1"))
    assert out.returncode == 0 and "nothing read" in out.stdout


def test_srv5_environment_test_advice_and_reasons():
    """srv5_env_test.py: a changed ssh host key gets its own explanation (never 'switch off the check'); a Tango
    DevFailed is told by its reason and description, not by the bare 'DevFailed['."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("srv5_env_test", os.path.join(REPO, "tools", "lib", "srv5_env_test.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    changed = module.ssh_advice("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nHost key verification failed.")
    assert "HOST KEY OF srv5 CHANGED" in changed and "ssh-keygen -R srv5" in changed and "Ask IT" in changed
    assert "StrictHostKeyChecking=no" not in changed
    assert "no key accepted" in module.ssh_advice("Permission denied (publickey).")
    assert module.ssh_advice("") == ""

    class Err:
        reason, desc = "API_CantConnectToDevice", "Failed to connect\n to device dserver/TangoTest/1"

    class DevFailed(Exception):
        pass
    assert module.why(DevFailed(Err())) == "API_CantConnectToDevice: Failed to connect to device dserver/TangoTest/1"
    assert module.why(ValueError("first line\nsecond")) == "first line"


def test_srv5_environment_test_nfs_part_reads_a_folder(tmp_path):
    """srv5_env_test.py part 3b: size / free space of the spool folder; a missing folder is said, not a crash."""
    import contextlib
    import importlib.util
    import io
    spec = importlib.util.spec_from_file_location("srv5_env_test", os.path.join(REPO, "tools", "lib", "srv5_env_test.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        module.without_ssh_nfs(str(tmp_path))
        module.without_ssh_nfs(str(tmp_path / "missing"))
    assert "GB free" in buf.getvalue() and "not mounted here" in buf.getvalue()


def test_srv5_environment_test_shows_processes_and_trends():
    """srv5_env_test.py: CompactPCICrate's processesList sorted by memory; a numeric spectrum as min / max / last."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("srv5_env_test", os.path.join(REPO, "tools", "lib", "srv5_env_test.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    lines = module.process_lines(["Processes List :", "PROC PID\tPROC NAME\t\tPPID\tMEM USED",
                                  "1 \tsystemd \t0 \t 43484 kB\t1\troot \t/sbin/init",
                                  "77 \tjava \t1 \t 4194304 kB\t80\tcom \tjava TangoRecorder"])
    assert lines[0].startswith("2 processes, 4.0 GB") and "java TangoRecorder" in lines[1]
    assert module.show_value([0, 3, 1.5]) == "3 values: min 0, max 3, last 1.5"
    assert module.show_value(["a", "b"]) == "['a', 'b']"


def _ruche_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ruche_access_test", os.path.join(REPO, "tools", "lib",
                                                                                     "ruche_access_test.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ruche_access_test_mounts_probe_and_conclusions(tmp_path):
    """tools/lib/ruche_access_test.py: sec= read from the mounts (sys when absent), the write probe leaves nothing, the
    conclusion says what a password can and cannot do."""
    module = _ruche_module()
    found = module.mounts("srv5:/srv/spool1 /nfs/srv5/spool1 nfs rw,vers=3,sec=sys 0 0\n"
                          "ruche:/antares /nfs/ruche-antares nfs4 rw,vers=4.2,sec=krb5p 0 0\n"
                          "/dev/sda1 / ext4 rw 0 0\n")
    assert [m["target"] for m in found] == ["/nfs/srv5/spool1", "/nfs/ruche-antares"]
    assert module.security(found[0]) == "sys" and module.security(found[1]) == "krb5p"
    assert module.security(module.mounts("r:/a /nfs/ruche-antares nfs rw,vers=3 0 0")[0]) == "sys"
    result = module.probe(str(tmp_path), megabytes=1)
    assert result.startswith("YES") and "same (checksum)" in result and os.listdir(tmp_path) == []
    assert module.probe(str(tmp_path / "missing")).startswith("not reachable")
    text = " ".join(module.conclusions({"sec": "sys", "account": "com-antares", "probes": [("x", "YES")]}))
    assert "cannot give this program more rights" in text and "Direct write (as com-antares) to x: YES" in text
    assert "Kerberos ticket" in " ".join(module.conclusions({"sec": "krb5", "account": "a", "probes": []}))
    out = subprocess.run([sys.executable, os.path.join(REPO, "tools", "lib", "ruche_access_test.py")], capture_output=True,
                         text=True, timeout=60, env=dict(os.environ, ANTARES_TEST_SIMULATE="1"))
    assert out.returncode == 0 and "nothing read" in out.stdout


def test_ruche_access_test_su_through_a_pty(tmp_path):
    """ruche_access_test.su_run: the password goes into the pty when asked, the output comes back without it; the
    probe commands run as written (a fake su here)."""
    module = _ruche_module()
    fake = tmp_path / "bin" / "su"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nprintf "Password: "\nread -r pw\n[ "$pw" = "s3cret" ] || { echo "su: Authentication '
                    'failure"; exit 1; }\nexec sh -c "$3"\n')
    fake.chmod(0o755)
    folder = tmp_path / "project"
    folder.mkdir()
    path = os.environ["PATH"]
    os.environ["PATH"] = "%s:%s" % (fake.parent, path)
    try:
        code, text = module.su_run("someone", "s3cret", module.probe_command(str(folder), megabytes=1))
        assert code == 0 and "PROBE_WRITE_OK" in text and "s3cret" not in text and os.listdir(folder) == []
        code, text = module.su_run("someone", "wrong", "id")
        assert code == 1 and "Authentication failure" in text
    finally:
        os.environ["PATH"] = path


def test_ruche_access_test_hides_the_project_members():
    module = _ruche_module()
    log = ["2026-11-26T20:19:53.47 [INFO] Authentication success for project: x.", "2026-11-26T20:19:53.47 [INFO] "
           "Project members:", "2026-11-26T20:19:53.47 [INFO] alice", "2026-11-26T20:19:53.47 [INFO] bob",
           "2026-11-26T20:20:00.00 [INFO] Updating projects list"]
    out = module.without_members(log)
    assert not any("alice" in l or "bob" in l for l in out) and "(2 member login(s) not printed)" in out[2]
    assert out[-1].endswith("Updating projects list")


def test_ruche_access_test_programs_as_the_user(tmp_path, capsys):
    """Part 7d with a fake su (same account here): HOME, this Python and its modules, the pipe from this program."""
    module = _ruche_module()
    fake = tmp_path / "bin" / "su"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nprintf "Password: "\nread -r pw\nexec sh -c "$3"\n')
    fake.chmod(0o755)
    path, display = os.environ["PATH"], os.environ.pop("DISPLAY", None)
    os.environ["PATH"] = "%s:%s" % (fake.parent, path)
    try:
        result = module.user_env_part("someone", "pw")
    finally:
        os.environ["PATH"] = path
        if display is not None:
            os.environ["DISPLAY"] = display
    assert "this Python yes" in result and "pipe yes" in result and "repository yes" in result
    assert "NO_DISPLAY_HERE" in capsys.readouterr().out


def test_ruche_access_test_viewer_as_the_user(tmp_path, capsys):
    """Part 7e with a fake su (same account): the cookie goes through the pipe into a private temporary HOME that
    is removed; the cookie is never printed; the home exposure lists readable files, flags the sensitive ones."""
    module = _ruche_module()
    fake = tmp_path / "bin" / "su"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nprintf "Password: "\nread -r pw\nexec sh -c "$3"\n')
    fake.chmod(0o755)
    path = os.environ["PATH"]
    os.environ["PATH"] = "%s:%s" % (fake.parent, path)
    original = module.x_cookie
    module.x_cookie = lambda: (b"SECRET-COOKIE-BYTES", "DISPLAY=:9 (test)")
    try:
        result = module.viewer_as_user_part("someone", "pw")
    finally:
        os.environ["PATH"] = path
        module.x_cookie = original
    out = capsys.readouterr().out
    assert "COOKIE_RECEIVED" in out and "TMP_REMOVED" in out and "SECRET-COOKIE" not in out
    assert "temporary HOME yes" in result
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "known_hosts").write_text("x")
    (home / ".ssh" / "known_hosts").chmod(0o644)
    (home / "notes.txt").write_text("x")
    (home / "notes.txt").chmod(0o600)
    (home / "miniforge3").mkdir()
    (home / "miniforge3" / "lib.py").write_text("x")
    (home / "miniforge3" / "lib.py").chmod(0o644)
    readable, sensitive = module.home_exposure(str(home))
    assert readable == [os.path.join(".ssh", "known_hosts")] and sensitive == readable


def test_ruche_access_test_transfer_helper(tmp_path, capsys, monkeypatch):
    """Part 7f with a fake su (same account): the helper saves into a sample subfolder of the project folder,
    lists, fetches into a private folder, the checksums match, and nothing is left on either side; a path outside
    the project folder is refused."""
    module = _ruche_module()
    fake = tmp_path / "bin" / "su"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nprintf "Password: "\nread -r pw\nexec sh -c "$3"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", "%s:%s" % (fake.parent, os.environ["PATH"]))
    monkeypatch.setenv("ANTARES_TRANSFER_MB", "3")
    monkeypatch.setattr(module, "HELPER_PYTHONS", (sys.executable,))
    project, spool = tmp_path / "users" / "20260700", tmp_path / "spool"
    project.mkdir(parents=True)
    spool.mkdir()
    result = module.transfer_part("20260700", "pw", str(project), fetch_root=str(spool))
    out = capsys.readouterr().out
    assert result.startswith("YES") and "checksum SAME" in out and "probe on Ruche removed: yes" in out
    assert os.listdir(project) == [] and os.listdir(spool) == []
    helper = module.Helper("20260700", "pw", str(project))
    try:
        answer = helper.ask({"op": "mkdir", "path": "../elsewhere"})
        assert not answer["ok"] and "outside the project folder" in answer["error"]
        assert not (tmp_path / "users" / "elsewhere").exists()
    finally:
        helper.ask({"op": "quit"})
        helper.finish()


def test_python_control_data_connection():
    """programs/python_control/tests/test_ruche_link.py: the data connection to the Ruche project folder (helper as
    the proposal account through a fake su, file list, save, fetch for the ARPES viewer, the scan engine)."""
    folder = os.path.join(REPO, "programs", "python_control")
    out = subprocess.run([sys.executable, os.path.join("tests", "test_ruche_link.py")], cwd=folder,
                         capture_output=True, text=True, timeout=300, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    assert out.returncode == 0 and "0 failed" in out.stdout, out.stdout[-3000:] + out.stderr[-2000:]


def test_python_control_scan_lock():
    """programs/python_control/tests/test_scan_lock.py: one scan at a time across Data acquisition programs (srv11,
    srv12, the Assistant), the STOP SCAN of any of them stops it, a crashed program's lock is taken over."""
    folder = os.path.join(REPO, "programs", "python_control")
    out = subprocess.run([sys.executable, os.path.join("tests", "test_scan_lock.py")], cwd=folder,
                         capture_output=True, text=True, timeout=300, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    assert out.returncode == 0 and "0 failed" in out.stdout, out.stdout[-3000:] + out.stderr[-2000:]


def test_install_makes_two_icons_only():
    """install.sh (owner, 2026-12-02): the ANTARES main panel and the Beamtime Assistant, nothing else; the other
    launchers stay in launchers/."""
    import re
    text = open(os.path.join(REPO, "install.sh")).read()
    icons = re.findall(r'^\s*icon (\w+) "([^"]+)" (\S+)', text, re.M)
    assert [(name, title) for name, title, _ in icons] == [("ANTARES", "ANTARES main panel"),
                                                           ("BeamtimeAssistant", "Beamtime Assistant")]
    for _, _, launcher in icons:
        assert os.access(os.path.join(REPO, launcher), os.X_OK)


def test_data_viewer_colour_maps_are_arpes_viewers():
    """Python Control's Data viewer offers ARPES viewer's colour maps (2026-12-03): its ui/arpes_colormaps.py is
    ARPES viewer's tools/output/colormaps.py unchanged, as copied into the Assistant (UPSTREAM.md)."""
    ours = open(os.path.join(REPO, "programs", "python_control", "ui", "arpes_colormaps.py"), encoding="utf-8").read()
    theirs = open(os.path.join(REPO, "programs", "beamtime_assistant", "src", "beamtime_assistant", "_apps",
                               "arpes_viewer", "tools", "output", "colormaps.py"), encoding="utf-8").read()
    assert ours.split("\n", 2)[2] == theirs
