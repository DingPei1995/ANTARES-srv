#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ATK CONNECTION TEST: can this PC open the ATKPanel of a device (the ATK buttons of
the interface), and Jive / Astor (cards of the main panel)? Run it on the operation
PC after tools/readonly_test.py.

    python tools/atk_test.py                          everything, test device i12-m-c00/ex/beamlineenergy
    python tools/atk_test.py --device i12-m-c02/vi/vs.2
    python tools/atk_test.py --tango-host host:port   if TANGO_HOST is not defined on this PC
    python tools/atk_test.py --no-tools               ATKPanel only (no Jive, no Astor)
    python tools/atk_test.py --no-launch              checks only, no Java window is opened
    python tools/atk_test.py --wait 20                seconds to watch each Java program (default 15)

ALWAYS READ-ONLY: ATKPanel is opened with -ro, Jive with -r, Astor with -db_ro.
Nothing is written to Tango and no command is sent by this test.

Steps:
  1. settings: tango_root, java, TANGO_HOST
  2. TangoRoot folder and its jars (ATKPanel, ATKCore, ATKWidget, Jive, Astor, JTango)
  3. Java: found, version (java -version)
  4. Tango database reachable: TCP connection to every host:port of TANGO_HOST
  5. (if PyTango is installed) database answers, the test device is exported and answers a ping
  6. ATKPanel started with the SAME command line as the ATK buttons (runtime/atk.py), output captured;
     still running after --wait seconds = started; exited = failed (exit code + the Java error)
  7. Jive and Astor, same way (runtime/tango_tools.py)
  8. the operator says whether the windows showed values (skipped with --no-ask)

Files in logs/atk_test/ :  atk_test_<time>.log (send this one), atk_test_<time>.json,
java_<tool>_<time>.out (what Java printed), *_latest.* copies.
"""
from __future__ import print_function

import argparse
import glob
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import settings as settings_module      # noqa: E402
from runtime import atk, tango_tools                # noqa: E402

OUT_DIR = os.path.join(ROOT, "logs", "atk_test")
DEFAULT_DEVICE = "i12-m-c00/ex/beamlineenergy"
JARS = [("ATKPanel", "*ATKPanel*.jar"), ("ATKCore", "*ATKCore*.jar"), ("ATKWidget", "*ATKWidget*.jar"),
        ("Jive", "*Jive*.jar"), ("Astor", "*Astor*.jar"), ("JTango (TangORB)", "*TangORB*.jar")]
KNOWN_JAVA_ERRORS = [
    ("UnsupportedClassVersionError", "The Java of this PC is too old for these jars: install a newer Java "
                                     "(or set \"java\" in config/settings.json to a newer javaw.exe)."),
    ("ClassNotFoundException", "A class is missing: tango_root does not point to a complete TangoRoot folder."),
    ("NoClassDefFoundError", "A class is missing: tango_root does not point to a complete TangoRoot folder."),
    ("TANGO_HOST", "Java did not get TANGO_HOST: check the variable / --tango-host."),
    ("API_DeviceNotExported", "The device server of the test device is not running (look at it in Astor)."),
    ("DB_DeviceNotDefined", "The test device is not in the Tango database (name wrong?)."),
    ("API_CantConnectToDatabase", "Java cannot reach the Tango database (host, port, firewall)."),
    ("HeadlessException", "No display available for a Java window (run it from a desktop session)."),
]


class Report(object):
    def __init__(self):
        self.steps, self.lines = [], []

    def add(self, step, result, detail="", hint=""):
        self.steps.append({"step": step, "result": result, "detail": detail, "hint": hint})
        text = "[%-4s] %s%s" % (result, step, (": " + detail) if detail else "")
        if hint and result != "OK":
            text += "\n        -> " + hint
        self.say(text)

    def say(self, text=""):
        print(text)
        sys.stdout.flush()
        self.lines.append(text)

    @property
    def failed(self):
        return [s for s in self.steps if s["result"] == "FAIL"]


def java_version(java):
    try:
        out = subprocess.run([java, "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30,
                             creationflags=0x08000000 if sys.platform == "win32" else 0)
        text = out.stdout.decode("utf-8", "replace").strip()
    except Exception as exc:
        return None, str(exc)
    match = re.search(r'version "([^"]+)"', text)
    if not match:
        return None, text
    raw = match.group(1)
    parts = raw.split(".")
    major = int(parts[1]) if parts[0] == "1" and len(parts) > 1 else int(re.match(r"\d+", parts[0]).group(0))
    line = next((l for l in text.splitlines() if "version" in l), text.splitlines()[0])
    return major, line.strip()


def tango_hosts(value):
    out = []
    for item in str(value or "").split(","):
        item = item.strip()
        if ":" in item:
            host, port = item.rsplit(":", 1)
            try:
                out.append((host, int(port)))
            except ValueError:
                pass
    return out


def watch(name, args, env, wait, stamp, report):
    """Start a Java program with its output captured; OK if it still runs after `wait` s."""
    out_path = os.path.join(OUT_DIR, "java_%s_%s.out" % (name, stamp))
    console = list(args)
    console[0] = atk.find_java(console=True)             # java (not javaw): its errors are captured
    report.say("        command: %s" % " ".join('"%s"' % a if " " in a else a for a in console))
    flags = 0x08000000 if sys.platform == "win32" else 0
    with open(out_path, "wb") as out:
        try:
            proc = subprocess.Popen(console, env=env, stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as exc:
            report.add("%s started" % name, "FAIL", str(exc), "Java could not be started at all.")
            return None
        start = time.time()
        end = start + wait
        while time.time() < end and proc.poll() is None:
            time.sleep(0.5)
        alive_s = time.time() - start
    with open(out_path, "rb") as fh:
        text = fh.read().decode("utf-8", "replace")
    tail = [l for l in text.splitlines() if l.strip()][-12:]
    hints = [h for key, h in KNOWN_JAVA_ERRORS if key in text]
    if proc.poll() is None:
        report.add("%s started" % name, "OK", "still running after %d s (pid %d); output: %s"
                   % (wait, proc.pid, os.path.relpath(out_path, ROOT)))
        if hints:
            report.add("%s output" % name, "WARN", "Java printed known errors", " | ".join(hints))
        return proc
    if proc.returncode == 0 and not hints:
        # a clean exit: usually the window was closed by hand (2026-11-12 on antares-pc6); ask
        report.add("%s started" % name, "WARN", "window closed after %.0f s with exit code 0 (closed by hand?); "
                   "output: %s" % (alive_s, os.path.relpath(out_path, ROOT)),
                   "Not a failure if the window appeared: the operator is asked below.")
        for line in tail:
            report.say("          | " + line)
        return "closed"
    report.add("%s started" % name, "FAIL", "exited with code %s after %.0f s; output: %s"
               % (proc.returncode, alive_s, os.path.relpath(out_path, ROOT)),
               " | ".join(hints) or "Read the output file; the last lines are below.")
    for line in tail:
        report.say("          | " + line)
    return None


def ask(question, enabled):
    if not enabled:
        return None
    try:
        answer = input("\n>>> %s [y/n, Enter = skip] " % question).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    return {"y": True, "yes": True, "o": True, "n": False, "no": False}.get(answer)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ATK connection test (read-only)")
    parser.add_argument("--device", default=DEFAULT_DEVICE)
    parser.add_argument("--tango-host")
    parser.add_argument("--wait", type=int, default=15)
    parser.add_argument("--no-tools", action="store_true", help="ATKPanel only")
    parser.add_argument("--no-launch", action="store_true", help="checks only, no Java window")
    parser.add_argument("--no-ask", action="store_true", help="do not ask whether the windows showed values")
    args = parser.parse_args(argv)
    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    settings = settings_module.load([])
    atk.SETTINGS = settings
    report = Report()
    report.say("ATK connection test  %s   (read-only: ATKPanel -ro, Jive -r, Astor -db_ro)" % time.strftime("%Y-%m-%d %H:%M:%S"))
    report.say("PC: %s   %s   Python %s" % (socket.gethostname(), platform.platform(), platform.python_version()))
    report.say("test device: %s" % args.device)
    report.say()

    # 1-2. settings and TangoRoot
    host = args.tango_host or settings.get("tango_host") or os.environ.get("TANGO_HOST", "")
    source = "--tango-host" if args.tango_host else ("config/settings.json" if settings.get("tango_host") else
                                                     ("TANGO_HOST of this PC" if host else "not defined"))
    report.add("TANGO_HOST", "OK" if host else "FAIL", "%s (%s)" % (host or "-", source),
               "Define TANGO_HOST on this PC (echo %TANGO_HOST% in a cmd window shows it) or use --tango-host.")
    root = None
    try:
        root = atk.find_tango_root(settings)
        report.add("TangoRoot folder", "OK", root)
    except atk.AtkError as exc:
        report.add("TangoRoot folder", "FAIL", str(exc).splitlines()[0],
                   "Set \"tango_root\" in config/settings.json (folder that contains share\\java).")
    jars = {}
    if root:
        for name, pattern in JARS:
            found = glob.glob(os.path.join(root, "share", "java", pattern))
            jars[name] = os.path.basename(found[0]) if found else None
            report.add("jar %s" % name, "OK" if found else ("WARN" if name in ("Jive", "Astor") else "FAIL"),
                       jars[name] or "missing")

    # 3. Java
    java = None
    try:
        java = atk.find_java(console=True)
        major, text = java_version(java)
        if major is None:
            report.add("Java", "FAIL", "%s: %s" % (java, text), "java -version did not answer.")
        else:
            report.add("Java", "OK" if major >= 8 else "FAIL", "%s  (%s)" % (java, text),
                       "JTango 9.7 / ATK 9.3 need Java 8 or newer.")
        gui = atk.find_java()
        report.add("javaw (no console window)", "OK" if os.path.basename(gui).lower().startswith("javaw") else "WARN",
                   gui, "Only java was found: the ATK windows will start with a console window.")
    except atk.AtkError as exc:
        report.add("Java", "FAIL", str(exc))

    # 4. database TCP (TANGO_HOST may list several redundant databases: one answering is enough)
    reachable, tcp = False, []
    for h, port in tango_hosts(host):
        try:
            socket.create_connection((h, port), timeout=3).close()
            tcp.append(("TCP %s:%d" % (h, port), None))
            reachable = True
        except OSError as exc:
            tcp.append(("TCP %s:%d" % (h, port), str(exc)))
    for step, error in tcp:
        if error is None:
            report.add(step, "OK", "the Tango database port answers")
        else:
            report.add(step, "WARN" if reachable else "FAIL", error,
                       "Another database of TANGO_HOST answers: Tango uses it." if reachable
                       else "Host name, port or firewall.")

    # 5. PyTango
    try:
        import tango
        env_before = os.environ.get("TANGO_HOST")
        if host:
            os.environ["TANGO_HOST"] = host
        try:
            db = tango.Database()
            report.add("PyTango database", "OK", "%s (PyTango %s)" % (db.get_db_host(), tango.__version__))
            info = db.get_device_info(args.device)
            report.add("test device in the database", "OK", "server %s, exported=%s" % (info.ds_full_name,
                                                                                   bool(info.exported)),
                       "")
            proxy = tango.DeviceProxy(args.device)
            proxy.set_timeout_millis(3000)
            report.add("test device ping", "OK", "%d us, State %s" % (proxy.ping(), proxy.state()))
        except Exception as exc:
            report.add("PyTango check", "FAIL", " ".join(str(exc).split())[:300],
                       "Same causes as tools/readonly_test.py (see its error log).")
        finally:
            if env_before is None:
                os.environ.pop("TANGO_HOST", None)
            else:
                os.environ["TANGO_HOST"] = env_before
    except ImportError:
        report.add("PyTango", "WARN", "not installed: steps 5 skipped", "pip install pytango")

    # 6-7. Java programs
    windows = []
    if args.no_launch:
        report.add("Java windows", "SKIP", "--no-launch")
    elif not (root and java and host):
        report.add("Java windows", "SKIP", "TangoRoot, Java or TANGO_HOST missing (see above)")
    else:
        if not reachable:
            report.say("        (the database port did not answer: the Java programs will probably fail)")
        env = dict(os.environ, TANGO_HOST=host)
        report.say()
        report.say("Three Java windows will open one after the other (ATKPanel, Jive, Astor), all READ-ONLY.")
        report.say("Look at each one: does it show live values? Do NOT close them: the test watches each for "
                   "%d s and asks you at the end." % args.wait)
        report.say("ATKPanel of %s, read-only (same command line as the ATK buttons):" % args.device)
        proc = watch("atkpanel", atk.command_line(args.device, root, True), env, args.wait, stamp, report)
        if proc:
            windows.append(("ATKPanel", proc))
        if not args.no_tools:
            for tool in ("jive", "astor"):
                report.say()
                report.say("%s, read-only (same command line as the main panel card):" % tango_tools.TOOLS[tool]["title"])
                proc = watch(tool, tango_tools.command_line(tool, root, True), env, args.wait, stamp, report)
                if proc:
                    windows.append((tango_tools.TOOLS[tool]["title"], proc))

    # 8. what the operator sees
    interactive = not args.no_ask and sys.stdin is not None and sys.stdin.isatty()
    for title, proc in windows:
        question = ("Did the %s window appear and show live values (not only errors)?" if proc == "closed"
                    else "Does the %s window show live values (not only errors)?")
        seen = ask(question % title, interactive)
        report.add("%s shows values (operator)" % title, {True: "OK", False: "FAIL", None: "SKIP"}[seen],
                   "" if seen is not None else "not asked", "Note what the window shows (error text) in the log.")
    report.say()
    if any(proc != "closed" for _, proc in windows):
        report.say("The Java windows are left open: close them by hand.")
    report.say("RESULT: %s" % ("PASSED" if not report.failed else "%d step(s) FAILED: %s" % (
        len(report.failed), ", ".join(s["step"] for s in report.failed))))

    text = "\n".join(report.lines) + "\n"
    result = {"time": stamp, "device": args.device, "tango_host": host, "tango_root": root, "jars": jars,
              "steps": report.steps, "passed": not report.failed}
    for name in ("atk_test_%s" % stamp, "atk_test_latest"):
        with open(os.path.join(OUT_DIR, name + ".log"), "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(OUT_DIR, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1)
    print("\nReport: %s" % os.path.join("logs", "atk_test", "atk_test_%s.log" % stamp))
    return 0 if not report.failed else 1


if __name__ == "__main__":
    sys.exit(main())
